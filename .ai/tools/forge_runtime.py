"""Bounded subprocesses, explicitly scoped check reuse, and local usage records."""
from __future__ import annotations

from contextlib import contextmanager
import json
import math
import re
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid

from forge_core import ForgeError, atomic_replace, canonical, digest, load_yaml, snapshot, text, within

DEFAULT_CHECK_TIMEOUT = 6 * 60 * 60
DEFAULT_ROLE_TIMEOUT = 6 * 60 * 60
PREFLIGHT_TIMEOUT = 120


def _file_identity(info):
    return info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def local_cleanup(root, *, keep_days=7, epic_id=None, apply_token=None, include_logs=False):
    """Prune only disposable Forge files. Never descend into arbitrary local trees."""
    if keep_days < 0:
        raise ForgeError("--keep-days must be non-negative")
    cutoff = time.time_ns() - keep_days * 86400 * 10**9
    rules = [
        ("check-cache", r"[0-9a-f]{64}\.json"),
        ("check-logs", r"[0-9a-f]{32}\.json"),
        ("", r"role-prompt-[0-9a-f]{32}\.md"),
    ]
    if include_logs:
        rules.append(("", r".+\.log"))
    if epic_id is not None:
        if not re.fullmatch(r"EPIC-[0-9]+", epic_id):
            raise ForgeError("Expected an Epic ID for scratch cleanup")
        rules.append((f"scratch/{epic_id}", None))
    candidates = {}
    warnings = []
    for folder, pattern in rules:
        base = Path(".ai/local") / folder
        try:
            directory = within(root, base)
            if not directory.exists():
                continue
            for entry in directory.iterdir():
                if pattern and not re.fullmatch(pattern, entry.name):
                    continue
                relative = (base / entry.name).as_posix()
                try:
                    info = within(root, relative).lstat()
                    if stat.S_ISREG(info.st_mode) and (pattern is None or info.st_mtime_ns <= cutoff):
                        candidates[relative] = _file_identity(info)
                except (OSError, ForgeError) as exc:
                    warnings.append(f"{relative}: {exc}")
        except (OSError, ForgeError) as exc:
            warnings.append(f"{base}: {exc}")

    token = digest(canonical([str(root), keep_days, epic_id, include_logs, candidates]).encode())
    report = {"keep_days": keep_days, "files": len(candidates),
              "bytes": sum(item[1] for item in candidates.values()), "warnings": warnings}
    if apply_token is None:
        return dict(report, preview_token=token, paths=sorted(candidates))
    if apply_token != token:
        raise ForgeError("Local cleanup preview changed; preview again")
    deleted = 0
    for relative, expected in candidates.items():
        try:
            path = within(root, relative)
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or expected != _file_identity(info):
                warnings.append(f"Changed since scan: {relative}")
                continue
            path.unlink()
            deleted += 1
        except (OSError, ForgeError) as exc:
            warnings.append(f"{relative}: {exc}")
    if epic_id and any(name.startswith(f".ai/local/scratch/{epic_id}/") for name in candidates):
        try:
            scratch = within(root, f".ai/local/scratch/{epic_id}")
            if not any(scratch.iterdir()):
                scratch.rmdir()
        except (OSError, ForgeError) as exc:
            warnings.append(str(exc))
    return dict(report, deleted=deleted)


def positive(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ForgeError(f"{name} must be finite and positive")
    return value


def terminate(process):
    """Stop only the process group created by this helper."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True,
                       timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=10)


def executable(command, env=None, cwd=None):
    env = os.environ if env is None else env
    if cwd is not None and not Path(command).is_absolute() and ("/" in command or "\\" in command):
        command = str(Path(cwd) / command)
    search_path = next((value for key, value in env.items() if key.lower() == "path"), "")
    found = shutil.which(command, path=search_path)
    if not found:
        raise ForgeError(f"Executable not found: {command}")
    path = Path(found).resolve()
    if path.suffix.lower() in (".cmd", ".bat"):
        # Avoid shell=True and shell interpolation of user prompts/arguments.
        if path.stem.lower() == "claude":
            native = path.parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
            if native.is_file():
                return [str(native)]
        entries = {"codex": "@openai/codex/bin/codex.js", "claude": "@anthropic-ai/claude-code/cli.js",
                   "opencode": "opencode-ai/bin/opencode",
                   "npm": "npm/bin/npm-cli.js", "npx": "npm/bin/npx-cli.js"}
        entry = entries.get(path.stem.lower())
        if path.stem.lower() in ("codex-acp", "claude-agent-acp"):
            package = "@agentclientprotocol/" + path.stem.lower()
            base = path.parent.parent if path.parent.name == ".bin" else path.parent / "node_modules"
            manifest = base / package / "package.json"
            if manifest.is_file():
                binary = json.loads(manifest.read_text(encoding="utf-8"))["bin"]
                script = (manifest.parent / (binary if isinstance(binary, str) else binary[path.stem.lower()])).resolve()
                if script.is_relative_to(manifest.parent.resolve()) and script.is_file():
                    if script.suffix == ".exe":
                        return [str(script)]
                    return executable("node", env) + [str(script)]
        script = path.parent / "node_modules" / entry if entry else None
        if script is None or not script.is_file():
            raise ForgeError(f"Unsupported command wrapper: {path}; configure a native executable")
        node = shutil.which("node", path=search_path)
        if not node:
            raise ForgeError("Node is required by this installed npm wrapper")
        return [str(Path(node).resolve()), str(script.resolve())]
    return [str(path)]


@contextmanager
def _capture_output(observe):
    if not observe:
        with tempfile.TemporaryFile() as output:
            yield output, None
        return
    # Separate file positions, with shared delete-on-close on Windows. Descendants
    # can release inherited handles after the CLI has already reported a limit.
    with tempfile.NamedTemporaryFile(prefix="forge-pipe-") as output:
        flags = os.O_RDONLY
        if os.name == "nt":
            flags |= os.O_BINARY | os.O_TEMPORARY
        with os.fdopen(os.open(output.name, flags), "rb") as reader:
            yield output, reader


def run(argv, cwd, timeout=DEFAULT_CHECK_TIMEOUT, input_text=None, env=None, max_bytes=8 * 1024 * 1024,
        *, cancelled=None, observe_line=None):
    positive(timeout, "timeout")
    positive(max_bytes, "max_bytes")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and "\0" not in a for a in argv):
        raise ForgeError("argv must be a non-empty string array")
    env = dict(os.environ if env is None else env)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    launch = executable(argv[0], env, cwd) + argv[1:]
    started = time.monotonic()
    with _capture_output(observe_line) as (output, reader), tempfile.TemporaryFile() as error, tempfile.TemporaryFile() as incoming:
        incoming.write((input_text or "").encode())
        incoming.seek(0)
        process = subprocess.Popen(launch, cwd=cwd, env=env, stdin=incoming, stdout=output, stderr=error,
                                   shell=False, start_new_session=os.name != "nt",
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        reason = None
        try:
            next_check = started
            partial = b""
            while process.poll() is None:
                if (cancelled or reader) and time.monotonic() >= next_check:
                    next_check = time.monotonic() + 0.5
                    if cancelled and cancelled():
                        reason = "cancelled"
                    if reader and not reason:
                        chunk = reader.read(max_bytes + 1)
                        if chunk:
                            *lines, partial = (partial + chunk).split(b"\n")
                            for line in lines:
                                observe_line(line)
                if time.monotonic() - started > timeout:
                    reason = "timeout"
                elif os.fstat(output.fileno()).st_size + os.fstat(error.fileno()).st_size > max_bytes:
                    reason = "output_limit"
                if reason:
                    terminate(process)
                    break
                time.sleep(0.02)
        except BaseException:
            if process.poll() is None:
                terminate(process)
            raise
        output.seek(0)
        error.seek(0)
        stdout = output.read(max_bytes + 1)
        stderr = error.read(max_bytes + 1)
        if len(stdout) + len(stderr) > max_bytes:
            reason = reason or "output_limit"
        return {"exit_code": 124 if reason == "timeout" else 125 if reason else process.returncode,
                "failure": reason, "timeout_seconds": timeout, "duration_seconds": round(time.monotonic() - started, 4),
                "stdout": stdout[:max_bytes].decode("utf-8", "replace").replace("\r\n", "\n"),
                "stderr": stderr[:max_bytes].decode("utf-8", "replace").replace("\r\n", "\n")}


def diagnostics(result):
    """Bounded diagnostic hints. Exit codes and intact logs remain authoritative."""
    lines = (result["stdout"] + "\n" + result["stderr"]).splitlines()
    pattern = re.compile(r"AssertionError|Traceback|(?:^|\s)(?:FAILED|FAIL|ERROR|E\s{2,})\b|:\d+:\d+:|^✖", re.I)
    hits = list(dict.fromkeys(line.strip()[:300] for line in lines if pattern.search(line)))
    summaries = [line.strip()[:240] for line in lines if re.search(
        r"Ran \d+ tests?|\d+ (?:failed|passed|skipped)|^ℹ (?:tests|pass|fail|skipped)|no tests ran", line, re.I)]
    warnings = [line.strip()[:240] for line in lines if re.search(r"\bwarn(?:ing)?s?\b", line, re.I)]
    return dict(first_errors=hits[:3], summaries=summaries[-5:], warnings=warnings[:2],
                zero_tests=any(re.search(r"\bRan 0 tests?|no tests ran|ℹ tests 0\b", line, re.I)
                               for line in summaries))


def checks(root, packet, execute=False, reuse=False):
    if not execute:
        raise ForgeError("Use --execute only for commands already authorized in the Verification Plan")
    if packet.get("schema_version") != 1 or packet.get("stage") not in ("task", "epic"):
        raise ForgeError("Check packet requires schema_version: 1 and stage: task|epic")
    commands = packet.get("checks")
    if not isinstance(commands, list) or not commands:
        raise ForgeError("Non-empty checks required")
    scope = packet.get("inputs")
    if not isinstance(scope, list) or not all(isinstance(p, str) for p in scope):
        raise ForgeError("inputs must be explicit file paths, including dependencies and configuration")
    before = snapshot(root, scope)
    env = dict(os.environ)
    extra_env = packet.get("env", {})
    if not isinstance(extra_env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in extra_env.items()):
        raise ForgeError("env must map string names to string values")
    env.update(extra_env)
    keys = []
    for item in commands:
        positive(item.get("timeout_seconds"), "check timeout_seconds")
        argv = item.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise ForgeError("Each check needs argv")
        launch = executable(argv[0], env, within(root, item.get("cwd", ".")))
        keys.append([{ "path": p, "sha256": digest(Path(p).read_bytes())} for p in launch])
        within(root, item.get("cwd", "."))
    key = digest(canonical({"root": str(root), "packet": packet, "fingerprint": before["fingerprint"], "launchers": keys,
                            "environment_hash": digest(canonical(env).encode()), "python": sys.version,
                            "runner_hash": digest(Path(__file__).read_bytes()),
                            "core_hash": digest(Path(__file__).with_name("forge_core.py").read_bytes())}).encode())
    cache = within(root, f".ai/local/check-cache/{key}.json")
    eligible = packet.get("cacheable") is True and packet.get("inputs_complete") is True and packet["stage"] == "task"
    if reuse and eligible and cache.exists():
        saved = json.loads(cache.read_text(encoding="utf-8"))
        intact = all(within(root, r["log"]).is_file() and digest(within(root, r["log"]).read_bytes()) == r.get("log_sha256")
                     for r in saved.get("results", []))
        if saved.get("key") == key and saved.get("passed") is True and len(saved.get("results", [])) == len(commands) and intact:
            saved["reused"] = True
            return saved
    results = []
    for item in commands:
        result = run(item["argv"], within(root, item.get("cwd", ".")), item["timeout_seconds"], env=env)
        log_id = uuid.uuid4().hex
        log_path = within(root, f".ai/local/check-logs/{log_id}.json")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(canonical(result), encoding="utf-8")
        results.append({"id": item.get("id"), "argv": item["argv"], "cwd": item.get("cwd", "."),
                        "exit_code": result["exit_code"], "failure": result["failure"],
                        "timeout_seconds": item["timeout_seconds"],
                        "duration_seconds": result["duration_seconds"], "log": log_path.relative_to(root).as_posix(),
                        "log_sha256": digest(log_path.read_bytes()),
                        "diagnostics": diagnostics(result),
                        "warning_tail": result["stderr"][-500:] or None,
                        "output_tail": (result["stderr"] + result["stdout"])[-800:] if result["exit_code"] else None})
        if result["exit_code"]:
            break  # no retry-until-green and no model invocation to interpret success
    after = snapshot(root, scope)
    report = {"key": key, "passed": len(results) == len(commands) and all(r["exit_code"] == 0 for r in results)
              and not any(r["diagnostics"]["zero_tests"] for r in results)
              and before["fingerprint"] == after["fingerprint"], "reused": False,
              "fingerprint": before["fingerprint"], "inputs_changed": before["fingerprint"] != after["fingerprint"],
              "results": results, "unrun": len(commands) - len(results)}
    if results[-1]["failure"] == "timeout":
        report["action"] = ("Inspect the log, input changes and partial effects. If only a self-imposed timer "
                            "interrupted a safe, repeatable check, raise its timeout_seconds and rerun that "
                            "check alone. Preserve both attempts and respect explicit budgets.")
    if eligible and report["passed"]:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(canonical(report), encoding="utf-8")
    return report


def checks_new(root, output, stage, inputs, check_id, argv, timeout=DEFAULT_CHECK_TIMEOUT, cacheable=False,
               inputs_complete=False, cwd="."):
    """Write (or extend) an approved-checks packet from explicit values; no shell."""
    if stage not in ("task", "epic"):
        raise ForgeError("Check packet stage must be task|epic")
    if not isinstance(check_id, str) or not check_id.strip():
        raise ForgeError("A check id is required")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and "\0" not in a and a.strip() for a in argv):
        raise ForgeError("argv must be a non-empty string array")
    positive(timeout, "check timeout_seconds")
    if not isinstance(inputs, list) or not inputs or not all(isinstance(p, str) and p for p in inputs):
        raise ForgeError("inputs must be explicit non-empty file paths")
    check = {"id": check_id, "argv": argv, "cwd": cwd, "timeout_seconds": timeout}
    path = within(root, output)
    if path.exists():
        packet = json.loads(path.read_text(encoding="utf-8"))
        if packet.get("schema_version") != 1 or packet.get("stage") != stage:
            raise ForgeError("Existing packet schema/stage mismatch")
        if not isinstance(packet.get("checks"), list) or not isinstance(packet.get("inputs"), list):
            raise ForgeError("Existing packet is malformed")
        if any(item.get("id") == check_id for item in packet["checks"]):
            raise ForgeError(f"Check id already present: {check_id}")
        for item in inputs:
            if item not in packet["inputs"]:
                packet["inputs"].append(item)
        packet["checks"].append(check)
    else:
        packet = {"schema_version": 1, "stage": stage, "inputs": list(inputs),
                  "inputs_complete": inputs_complete, "cacheable": cacheable, "checks": [check]}
    atomic_replace(path, (canonical(packet) + "\n").encode())
    report = {"written": path.relative_to(Path(root).resolve()).as_posix(), "checks": len(packet["checks"]),
              "timeout_seconds": timeout}
    if timeout < DEFAULT_CHECK_TIMEOUT:
        report["warning"] = (f"Below the {DEFAULT_CHECK_TIMEOUT}s default. Verify the source of this limit "
                             "before execution. Remove arbitrary caps and preserve explicit budgets.")
    return report


def compose_role_prompt(root, role_name, assignment_path, planner_mode=None):
    """Concatenate the neutral role contract and the assignment into one transient
    prompt file inside the project. The orchestrator never reads the contract."""
    contract_path = f".ai/framework/agents/{role_name}.yaml"
    agent = load_yaml(root, contract_path)
    if agent.get("id") != role_name:
        raise ForgeError(f"Role contract ID mismatch: {contract_path}")
    instructions = agent.get("instructions")
    if not isinstance(instructions, str) or not instructions.strip():
        raise ForgeError(f"Role contract lacks instructions: {contract_path}")
    if planner_mode:
        if role_name != "epic-planner" or planner_mode not in ("roadmap", "decompose", "replan", "detail"):
            raise ForgeError("Expected an epic-planner mode")
        instructions += "\nMode: " + planner_mode
        if planner_mode == "detail":
            instructions += "\n" + text(root, ".ai/framework/skills/forge-prepare-epic/references/planner-detail.md")
    assignment = text(root, assignment_path)
    if not assignment.strip():
        raise ForgeError("Empty assignment")
    prompt = instructions.rstrip() + "\n\n# Assignment\n\n" + assignment
    transient = within(root, f".ai/local/role-prompt-{uuid.uuid4().hex}.md")
    transient.parent.mkdir(parents=True, exist_ok=True)
    transient.write_text(prompt, encoding="utf-8")
    return transient.relative_to(Path(root).resolve()).as_posix()


def metrics_record(root, event):
    labels = {"provider", "route", "effort", "run_id", "parent_id", "operation_id", "retry_reason"}
    counts = {"cache_write_tokens", "cost_usd", "reads", "repeated_reads", "used_sources", "rejected_sources"}
    allowed = labels | counts | {"task", "track", "stage", "model", "duration_seconds", "input_tokens", "output_tokens",
               "cached_input_tokens", "reused_checks", "review_iterations", "escalation_reason", "post_acceptance_fix",
               "waiting_seconds", "first_pass", "role_calls"}
    if set(event) - allowed or event.get("track") not in ("fast", "standard", "unassigned"):
        raise ForgeError("Unknown metrics fields or invalid track")
    for key in labels:
        if key in event and (not isinstance(event[key], str) or not re.fullmatch(r"[\w./:-]{1,128}", event[key])):
            raise ForgeError(f"Expected a compact identifier for {key}")
    for key in (*counts, "duration_seconds", "input_tokens", "output_tokens", "cached_input_tokens", "reused_checks", "review_iterations",
                "waiting_seconds", "role_calls"):
        value = event.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0):
            raise ForgeError(f"Invalid metric: {key}")
    for key in ("first_pass", "post_acceptance_fix"):
        if event.get(key) is not None and not isinstance(event[key], bool):
            raise ForgeError(f"{key} must be boolean or null")
    if event.get("escalation_reason") is not None and not isinstance(event["escalation_reason"], str):
        raise ForgeError("escalation_reason must be a string or null")
    event = dict(event, recorded_at=time.time())
    path = within(root, f".ai/local/metrics/{uuid.uuid4().hex}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical(event), encoding="utf-8")
    return {"recorded": path.relative_to(root).as_posix()}


def search_metrics_record(root, *, workflow, match, duration_seconds, result_count, outcome):
    event = dict(event_type="search_query", recorded_at=time.time(), workflow=workflow, match=match,
                 duration_seconds=duration_seconds, result_count=result_count, outcome=outcome)
    # Older bundles scan only root metric files; keep rollback compatible.
    path = within(root, f".ai/local/metrics/search/{uuid.uuid4().hex}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical(event), encoding="utf-8")


def metrics(root):
    groups, searches, breakdown, operations = {}, {}, {}, set()
    duplicates = 0
    paths = list(within(root, ".ai/local/metrics").glob("*.json"))
    paths.extend(within(root, ".ai/local/metrics/search").glob("*.json"))
    for path in sorted(paths):
        event = json.loads(within(root, path).read_text(encoding="utf-8"))
        if event.get("event_type") == "search_query":
            entry = searches.setdefault(event.get("workflow", "unknown"), dict(
                invocations=0, successes=0, failures=0, zero_results=0, unknown_result_count=0, duration_seconds=0))
            entry["invocations"] += 1
            entry["successes"] += event.get("outcome") == "success"
            entry["failures"] += event.get("outcome") == "error"
            entry["zero_results"] += event.get("result_count") == 0
            entry["unknown_result_count"] += event.get("result_count") is None
            entry["duration_seconds"] += event.get("duration_seconds") or 0
            entry["zero_result_rate"] = entry["zero_results"] / entry["successes"] if entry["successes"] else None
            continue
        operation = event.get("operation_id")
        if operation and operation in operations:
            duplicates += 1
            continue
        if operation:
            operations.add(operation)
        key = event["track"] + ":" + str(event.get("stage", "unknown"))
        label = "|".join(str(event.get(k, "?")) for k in ("task", "stage", "provider", "route", "model", "effort"))
        bucket = breakdown.setdefault(label, {"events": 0, "observed": {}, "totals": {}})
        bucket["events"] += 1
        for field in ("input_tokens", "output_tokens", "cached_input_tokens", "cache_write_tokens",
                      "duration_seconds", "cost_usd", "reads", "repeated_reads", "used_sources", "rejected_sources"):
            if event.get(field) is not None:
                bucket["totals"][field] = bucket["totals"].get(field, 0) + event[field]
                bucket["observed"][field] = bucket["observed"].get(field, 0) + 1
        group = groups.setdefault(key, {"events": 0, "known_input_tokens": 0, "known_output_tokens": 0,
                                        "events_missing_usage": 0, "duration_seconds": 0})
        group["events"] += 1
        group["known_input_tokens"] += event.get("input_tokens") or 0
        group["known_output_tokens"] += event.get("output_tokens") or 0
        group["duration_seconds"] += event.get("duration_seconds") or 0
        group["events_missing_usage"] += event.get("input_tokens") is None or event.get("output_tokens") is None
        for field in ("waiting_seconds", "review_iterations", "role_calls", "reused_checks", "cached_input_tokens"):
            entry = group.setdefault(field, {"known_total": 0, "observations": 0, "missing": 0})
            value = event.get(field)
            entry["missing"] += value is None
            if value is not None:
                entry["known_total"] += value
                entry["observations"] += 1
        for field in ("first_pass", "post_acceptance_fix"):
            entry = group.setdefault(field, {"true": 0, "observations": 0, "missing": 0})
            value = event.get(field)
            entry["missing"] += value is None
            if isinstance(value, bool):
                entry["observations"] += 1
                entry["true"] += value
            entry["rate"] = entry["true"] / entry["observations"] if entry["observations"] else None
        reasons = group.setdefault("escalation_reasons", {})
        if event.get("escalation_reason"):
            reason = event["escalation_reason"]
            reasons[reason] = reasons.get(reason, 0) + 1
    return {"groups": groups, "search": searches, "by_task_stage_provider_route_model_effort": breakdown,
            "duplicate_operations_skipped": duplicates,
            "search_coverage": "CLI query invocations only; not proof of reads, useful reuse or task success. Manual/library search is unmeasured.",
            "note": "Observed usage only; missing usage is unknown, not zero cost. Compare similar tasks."}


def record_observation(root, task, operation, result):
    """Attach measured tool metrics; never infer acceptance or unavailable usage."""
    event = {"task": task["id"], "track": task.get("delivery_track", "standard")}
    if operation == "checks":
        event.update(stage="checks", reused_checks=len(result.get("results", [])) if result.get("reused") else 0,
                     duration_seconds=0 if result.get("reused") else sum(
                         r["duration_seconds"] for r in result.get("results", [])))
    else:
        event.update(stage=result["role"], model=result["model"], role_calls=1,
                     duration_seconds=result.get("duration_seconds"))
        event.update(operation_id=uuid.uuid4().hex)
        for key in ("provider", "route", "effort"):
            if result.get(key):
                event[key] = result[key]
        if result.get("provider") == "codex":
            event.update(result.get("usage", {}))
        if result.get("provider") == "claude":
            try:
                envelope = json.loads(result.get("stdout", ""))
                usage = envelope.get("usage", {})
                cost = envelope.get("total_cost_usd")
                if type(cost) in (float, int) and math.isfinite(cost) and cost >= 0:
                    event["cost_usd"] = cost
                for name in ("input_tokens", "output_tokens"):
                    value = usage.get(name)
                    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                        event[name] = value
                written = usage.get("cache_creation_input_tokens")
                if type(written) is int and written >= 0:
                    event["cache_write_tokens"] = written
                cached = usage.get("cache_read_input_tokens")
                if isinstance(cached, int) and not isinstance(cached, bool) and cached >= 0:
                    event["cached_input_tokens"] = cached
            except (ValueError, AttributeError):
                pass
    try:
        result["metrics"] = metrics_record(root, event)
    except (OSError, ForgeError) as exc:
        # An optional telemetry failure must not hide successful verification/role output.
        result["metrics_warning"] = str(exc)


def codex_events(stream):
    """Keep the final answer and measured turn counters, never expose tool traces."""
    answer, turns = "", []
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            raise ForgeError("Malformed Codex event stream") from None
        if not isinstance(event, dict) or event.get("type") in ("error", "turn.failed"):
            raise ForgeError("Codex event stream failed")
        if event.get("type") == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                answer = item.get("text")
        if event.get("type") == "turn.completed":
            usage = event.get("usage")
            turns.append(usage if isinstance(usage, dict) else {})
    if not turns or not isinstance(answer, str) or not answer.strip():
        raise ForgeError("Incomplete Codex role result")
    totals = {key: sum(t[key] for t in turns)
              for key in ("input_tokens", "output_tokens", "cached_input_tokens")
              if all(type(t.get(key)) is int and t[key] >= 0 for t in turns)}
    return answer, totals


def role(root, provider, role_name, prompt, model, effort, timeout=DEFAULT_ROLE_TIMEOUT, preflight_only=False):
    from forge_adapters import ROUTED_ROLES
    if role_name not in ROUTED_ROLES or provider not in ("codex", "claude"):
        raise ForgeError("Unsupported role/provider")
    if effort not in ("low", "medium", "high", "xhigh", "max") or not model:
        raise ForgeError("Explicit model and supported effort required")
    env = {k: v for k, v in os.environ.items() if k.upper() not in
           {"BASH_ENV", "CLAUDE_PLUGIN_DATA", "CODEX_COMPANION_APP_SERVER_ENDPOINT", "CODEX_COMPANION_SESSION_ID"}}
    override = env.get("FORGE_CODEX_BIN" if provider == "codex" else "FORGE_CLAUDE_EXECUTABLE")
    command = override or (shutil.which(provider + ".exe") if os.name == "nt" else None) or provider
    version = run([command, "--version"], root, PREFLIGHT_TIMEOUT, env=env)
    if version["exit_code"]:
        raise ForgeError(f"{provider} version preflight failed: {version['failure'] or version['stderr']}")
    if provider == "claude":
        import re
        match = re.search(r"(\d+)\.(\d+)\.(\d+)", version["stdout"])
        if not match or tuple(map(int, match.groups())) < (2, 1, 203):
            raise ForgeError("Claude Code 2.1.203+ required")
        auth = run([command, "auth", "status"], root, PREFLIGHT_TIMEOUT, env=env)
        try:
            authenticated = json.loads(auth["stdout"]).get("loggedIn") is True
        except (ValueError, AttributeError):
            authenticated = False
    else:
        help_result = run([command, "exec", "--help"], root, PREFLIGHT_TIMEOUT, env=env)
        if help_result["exit_code"]:
            raise ForgeError("codex exec unavailable")
        auth = run([command, "login", "status"], root, PREFLIGHT_TIMEOUT, env=env)
        authenticated = auth["exit_code"] == 0
    if auth["exit_code"] or not authenticated:
        raise ForgeError(f"{provider} authentication preflight failed")
    if preflight_only:
        return {"available": True, "provider": provider, "version": version["stdout"].strip()}
    if not prompt.strip():
        raise ForgeError("Empty assignment")
    if provider == "codex":
        args = ["exec", "--json", "--ephemeral", "--sandbox", "read-only", "--model", model, "--config",
                f"model_reasoning_effort='{effort}'", "--color", "never", "-"]
    else:
        args = ["-p", "--output-format", "json", "--model", model, "--effort", effort, "--permission-mode", "plan",
                "--no-session-persistence", "--tools", "Read,Grep,Glob,Bash", "--no-chrome", "--disallowedTools",
                "Edit,Write,NotebookEdit,Agent,Task,TeamCreate,TeamDelete,SendMessage,WebFetch,WebSearch,Chrome,mcp__*"]
    result = run([command] + args, root, timeout, input_text=prompt, env=env)
    valid = bool(result["stdout"].strip()) and result["exit_code"] == 0
    if provider == "codex":
        stream = result.pop("stdout")
        result["stdout"] = ""
        if valid:
            result["stdout"], result["usage"] = codex_events(stream)
    if provider == "claude" and valid:
        try:
            parsed = json.loads(result["stdout"])
            valid = isinstance(parsed, dict) and parsed.get("is_error") is not True and isinstance(parsed.get("result"), str) and bool(parsed["result"].strip())
        except ValueError:
            valid = False
    return {"provider": provider, "role": role_name, "model": model, "effort": effort,
            "valid_output": valid, "fallback": "forbidden", **result,
            "exit_code": result["exit_code"] or (0 if valid else 1)}
