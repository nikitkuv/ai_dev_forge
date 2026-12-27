"""Advisory checkpoints and explicit execution entry points."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re

from forge_core import (ForgeError, backlog_rows, canonical, digest, git_capture, git_status,
                        inventory, load_yaml, snapshot, text, validate, within, workflow_state)

REQUIRED = (".ai/project.yaml", ".ai/framework.lock", "SPEC.md", "ARCHITECTURE.md", "BACKLOG.md")
EPIC_GATES = {"ACTIVE": "epic_validation", "VALIDATING": "epic_validation",
              "FUZZING": "fuzzing", "AWAITING EPIC ACCEPTANCE": "epic_acceptance"}


def register(commands):
    cli = commands.add_parser("autonomy", help="Observe gates or run an explicitly delegated local delivery")
    ops = cli.add_subparsers(dest="operation", required=True)
    ops.add_parser("status", help="Show the last recorded observation and external registry path")
    draft = ops.add_parser("draft", help="Derive an unapproved policy from Forge records and project checks")
    draft.add_argument("--provider", choices=("codex", "claude", "opencode"), required=True)
    draft.add_argument("--decision-ref", required=True)
    draft.add_argument("--epic", action="append", help="Epic ID in requested order, repeatable")
    draft.add_argument("--output", type=Path, help="Create a new policy file outside the repository")
    plan = ops.add_parser("preview", help="Recover the current single-epic gate without writing")
    plan.add_argument("--from", choices=["current"], default="current")
    plan.add_argument("--scope", choices=["single_epic"], default="single_epic")
    plan.add_argument("--policy", type=Path, help="Preview live execution policy and exact commands")
    live = ops.add_parser("run", help="Run in an isolated checkout in the foreground")
    live.add_argument("--policy", type=Path, required=True)
    live.add_argument("--preview", required=True)
    live.add_argument("--bootstrap-confirmed", action="store_true", required=True)
    start = ops.add_parser("start", help="Begin shadow observation of one approved Epic")
    start.add_argument("--preview", required=True)
    start.add_argument("--shadow", action="store_true", required=True)
    start.add_argument("--bootstrap-confirmed", action="store_true", required=True,
                       help="Confirm that interactive Bootstrap has already passed")
    operations = {
        "observe": "Record a fresh checkpoint and optionally assess a failed repair",
        "pause": "Suspend observations without changing the project's lifecycle",
        "limit": "Report a model limit and permanently stop this run",
        "resume": "Refresh the original checkout and continue a paused run",
        "recover": "End an abandoned live run after confirming that its workers stopped",
        "stop": "End observation or request a live stop now or at a boundary",
        "history": "Show recorded events for one run",
        "report": "Summarize sessions, checks, decisions and pending questions",
    }
    for action, description in operations.items():
        sub = ops.add_parser(action, help=description)
        sub.add_argument("run_id")
        if action == "observe":
            sub.add_argument("--issue", help="Stable issue ID across retries and replans")
            sub.add_argument("--attempt", help="Unique ID of an observed repair attempt")
            sub.add_argument("--failed", action="append", help="Failed check/scenario ID (repeatable)")
        elif action == "limit":
            sub.add_argument("--provider", required=True, help="Harness ID, e.g. codex, claude or opencode")
            sub.add_argument("--kind", choices=("subscription", "rate_limit", "billing"), required=True)
        elif action == "stop":
            sub.add_argument("--after", choices=("stage", "task", "epic"))
        elif action == "recover":
            sub.add_argument("--workers-stopped", action="store_true", required=True)


def _git(root, *args):
    result = git_capture(root, list(args))
    if result["exit_code"]:
        raise ForgeError(f"Git {' '.join(args)} failed: {result['stderr'].strip()}")
    return result["stdout"]


def _workspace(root):
    git = git_status(root)
    if not git["available"] or not git["branch"]:
        raise ForgeError("Shadow pilot requires an attached Git branch")
    if Path(_git(root, "rev-parse", "--show-toplevel").strip()).resolve() != root:
        raise ForgeError("Use the checkout root for the shadow pilot")
    # Different CLI operations import different helpers. A newly generated .pyc
    # must not invalidate an otherwise identical preview in a fresh checkout.
    changes = [item for item in git["changes"]
               if not (item["status"] == "??" and
                       re.fullmatch(r"\.ai/tools/__pycache__/[^/]+\.pyc", item["path"]))]
    if any(change["status"] in {"DD", "AU", "UD", "UA", "DU", "AA", "UU"} for change in changes):
        raise ForgeError("Resolve Git conflicts before taking a checkpoint")
    paths = set(REQUIRED)
    for change in changes:
        paths.add(change["path"])
        if "from" in change:
            paths.add(change["from"])
    return {"branch": git["branch"], "head": _git(root, "rev-parse", "--verify", "HEAD").strip(),
            "index": digest(_git(root, "ls-files", "--stage", "-z").encode()),
            "changes": changes, "files": snapshot(root, sorted(paths))["fingerprint"]}


def _task_gate(root, record):
    from forge_lifecycle import GATE_BY_STATUS, evidence_check

    path, meta = record["path"], record["metadata"]
    gate = GATE_BY_STATUS[meta["status"]]
    state = workflow_state(text(root, path))
    if state.get("current_gate") != gate:
        raise ForgeError(f"Workflow State does not match {meta['status']}: {path}")
    result = {"task": meta["id"], "task_path": path, "gate": gate, "next_step": gate}
    if gate in ("task_start", "implementation"):
        return result
    evidence = evidence_check(root, path)
    checks = evidence["acceptance_eligibility"]
    result["evidence_blockers"] = checks["evidence_blockers"]
    result["fingerprints"] = evidence["current"]
    if checks["packet_errors"]:
        result["next_step"] = "repair_packet"
    elif evidence["delivery_track"] == "fast":
        if checks["evidence_blockers"]:
            result["next_step"] = "recheck_fast_eligibility"
    elif evidence["review_freshness"]["verdict"] != "fresh":
        result["next_step"] = "review"
    elif checks["outcomes"]["review"] != "CLEAN":
        result["next_step"] = "review" if checks["outcomes"]["review"] != "FINDINGS" else "remediation"
    elif gate == "review":
        result["next_step"] = "testing"
    elif evidence["testing_currency"]["verdict"] != "fresh":
        result["next_step"] = "testing"
    elif checks["outcomes"]["testing"] == "FAILED":
        result["next_step"] = "remediation"
    elif checks["outcomes"]["testing"] == "PASSED WITH ACCEPTED EXCEPTIONS":
        result["next_step"] = "inspect_exception"
    elif checks["evidence_blockers"]:
        result["next_step"] = "testing"
    return result


def _selection(root, selection, records, epic):
    from forge_lifecycle import evidence_check_epic, task_sequence
    from forge_records import cell_id

    row = next((r for r in backlog_rows(root) if cell_id(r["ID"]) == epic), None)
    if not row:
        raise ForgeError(f"Missing Backlog row: {epic}")
    if row["Blocked by"].strip(" -–—"):
        raise ForgeError(f"Blocked Epic: {epic}")
    members = [r for r in records if r["metadata"].get("epic_id") == epic]
    plan = next((r for r in members if r["metadata"].get("document_type") == "epic_plan"), None)
    if not plan:
        raise ForgeError(f"Missing Epic plan: {epic}")
    tasks = {r["metadata"]["id"]: r for r in members if r["metadata"].get("document_type") == "task"}
    sequence = task_sequence(root, plan["path"])
    if not sequence or Counter(t for t, _ in sequence) != Counter(tasks.keys()):
        raise ForgeError("Ordered Task Sequence must match all TASK records exactly")
    if any(t["metadata"].get("definition_status") != "approved" for t in tasks.values()):
        raise ForgeError("Unapproved TASK definition")
    done = {r["metadata"]["id"] for r in records if r["metadata"].get("document_type") == "task"
            and r["metadata"].get("status") == "DONE"}
    for task_id, needs in sequence:
        if tasks[task_id]["metadata"]["status"] != "TODO" and set(needs) - done:
            raise ForgeError(f"Unsatisfied dependencies for {task_id}")
    pending = [t for t, _ in sequence if tasks[t]["metadata"]["status"] != "DONE"]
    if row["Status"] == "ACTIVE" and pending:
        task = selection["next_task"]
        if not task or task["id"] != pending[0] or task["gate"] == "paused":
            raise ForgeError(f"Cannot advance in plan order at {pending[0]}; inspect blockers or pause")
        if any(tasks[other]["metadata"]["status"] != "TODO" for other in pending[1:]):
            raise ForgeError("Multiple or out-of-order unfinished TASKs")
        return _task_gate(root, tasks[task["id"]])
    if row["Status"] == "PLANNED":
        return {"gate": "epic_start", "next_step": "epic_start"}
    if pending:
        raise ForgeError(f"Epic stage requires all tasks DONE: {pending}")
    gate = EPIC_GATES[row["Status"]]
    proof = evidence_check_epic(root, epic)
    return {"gate": gate, "next_step": gate if proof["fuzz_evidence_complete"] else "inspect_fuzz_evidence",
            "aggregate": proof["aggregate"], "requires_judgment": proof["requires_judgment"]}


def preview(root, expected_epic=None, *, grants=None, continuous=False, backlog=False, excluded=()):
    """Observe canonical state only. The token binds a snapshot, never a permission."""
    from forge_context import queue

    missing = [name for name in REQUIRED if not within(root, name).is_file()]
    if missing:
        raise ForgeError(f"Finish interactive Bootstrap first. Missing: {', '.join(missing)}")
    config = load_yaml(root, ".ai/project.yaml")
    if (not isinstance(config, dict) or not isinstance(config.get("framework"), dict)
            or config["framework"].get("name") != "ai-dev-forge"):
        raise ForgeError("Invalid Forge project configuration")
    options = config.get("autonomy", {})
    if not isinstance(options, dict) or not isinstance(options.get("recovery", {}), dict):
        raise ForgeError("autonomy and autonomy.recovery must be mappings")
    limit = options.get("recovery", {}).get("max_attempts_per_issue", 3)
    if type(limit) is not int or limit < 1:
        raise ForgeError("max_attempts_per_issue must be a positive integer")
    workspace = _workspace(root)
    validation = validate(root, project=True)
    selection = queue(root, limit=2**31)
    errors = validation["errors"] + selection["errors"]
    if errors:
        raise ForgeError("; ".join(errors))
    records, errors = inventory(root, include_completed=True)
    if errors:
        raise ForgeError("; ".join(errors))
    available = selection["active_epics"] or selection["candidates"]
    planning = set()
    if grants is not None and not selection["active_epics"]:
        from forge_records import cell_id
        planning = {item["epic"] for item in selection["blocked"]
                    if item["reasons"] == ["missing approved planned workspace"]
                    and ("planning" in grants.get(item["epic"], {}) or
                         (backlog and item["epic"] not in grants))}
        eligible = set(available) | planning
        available = [cell_id(row["ID"]) for row in backlog_rows(root)
                     if cell_id(row["ID"]) in eligible and cell_id(row["ID"]) not in excluded
                     and (not continuous or cell_id(row["ID"]) in grants or cell_id(row["ID"]) in planning)]
    if expected_epic and any(r["path"].startswith("execution/completed/") and
                             r["metadata"].get("epic_id") == expected_epic and
                             r["metadata"].get("document_type") == "epic_plan" for r in records):
        epic, step = expected_epic, {"gate": "completed", "next_step": "stop"}
    elif continuous and not available:
        epic, step = None, {"gate": "empty", "next_step": "inspect_queue", "blocked": selection["blocked"]}
    else:
        if not available or (expected_epic and available[0] != expected_epic):
            raise ForgeError("No matching active or eligible prepared Epic. Inspect next and paused work.")
        epic = available[0]
        step = ({"gate": "planning", "next_step": "objective"} if epic in planning
                else _selection(root, selection, records, epic))
    if _workspace(root) != workspace:
        raise ForgeError("Workspace changed during observation; preview again")
    result = {"scope": "single_epic", "workspace": str(root), "epic": epic, **step,
              "git": workspace, "inventory": selection["fingerprint"], "max_attempts_per_issue": limit,
              "grants": [], "shadow_only": True}
    return {**result, "preview_token": digest(canonical(result).encode())}


def repair_advice(previous, issue, attempt, failed, limit):
    """Compare stable scenario IDs, independent of worktree hashes and TASK numbers."""
    if not all(re.fullmatch(r"[\w.:\-/#]{1,160}", value or "") for value in [issue, attempt, *failed]):
        raise ForgeError("Supply --issue, --attempt and repeatable --failed identifiers together")
    attempts = [item for item in previous if item["issue"] == issue]
    if any(item["attempt"] == attempt for item in attempts):
        raise ForgeError("Duplicate attempt for this issue")
    if len(attempts) >= limit:
        raise ForgeError("Repair budget exhausted for this issue")
    current = sorted(set(failed))
    cycle = bool(attempts and current != attempts[-1]["failed"] and
                 any(item["failed"] == current for item in attempts[:-1]))
    count = len(attempts) + 1
    if count >= limit:
        action = "block"
    elif cycle or count >= 2:
        action = "solution-architect"
    else:
        action = "investigator"
    return {"issue": issue, "attempt": attempt, "failed": current, "count": count,
            "cycle": cycle, "recommendation": action}


def execute(root, args):
    if args.operation == "draft":
        from forge_planning import draft
        return draft(root, args)
    if getattr(args, "policy", None):
        from forge_delivery import delivery
        return delivery(root, args)
    if args.operation == "preview":
        return preview(root)
    from forge_autonomy_store import control
    return control(root, args)
