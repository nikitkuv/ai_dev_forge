"""Explicitly delegated delivery in a private local checkout."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
import time

import forge_lifecycle as life
import forge_runtime as runtime
import forge_sessions as sessions
from forge_adapters import project_role_model
from forge_autonomy import _git, _workspace, preview, repair_advice
from forge_autonomy_store import Halt, LiveRun, registry
from forge_core import (ForgeError, atomic_replace, backlog_rows, canonical, digest, frontmatter, inventory,
                        load_yaml, sections, snapshot, table_rows, text, validate, within, workflow_state, yaml_value)

PROTECTED = {".git", ".ai", ".github", ".codex", ".claude", ".opencode", ".agents", "execution",
             "decisions", "intents", "investigations", "agents.md", "claude.md", "spec.md",
             "architecture.md", "decisions.md", "backlog.md", "backlog-archive.md", ".gitignore",
             ".gitattributes", "opencode.json", "opencode.jsonc"}


def _commands(commands):
    if not isinstance(commands, list) or not commands:
        raise ForgeError("A nonempty list of trusted argv checks is required for every stage")
    for argv in commands:
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a and "\0" not in a for a in argv):
            raise ForgeError("Each approved command must be a nonempty string array")


def _files(spec):
    result = []
    for group in ("production", "supporting"):
        values = spec.get(group, [])
        if not isinstance(values, list):
            raise ForgeError("Expected arrays of exact production/supporting paths")
        for value in values:
            if (not isinstance(value, str) or not value or value != Path(value).as_posix()
                    or Path(value).is_absolute() or ":" in value or "\\" in value
                    or any(p in {"", ".", ".."} or p.endswith((" ", "."))
                           or p.lower() in PROTECTED for p in value.split("/"))):
                raise ForgeError(f"Invalid or protected task path: {value}")
            result.append(value)
    if not result or len(set(p.casefold() for p in result)) != len(result):
        raise ForgeError("Expected unique, classified task paths")
    return result


def _check_deadline(policy):
    expires = datetime.fromisoformat(str(policy["expires_at"]))
    if expires.tzinfo is None or expires <= datetime.now(timezone.utc):
        raise ForgeError("A future expires_at with timezone is required")


def _configured_provider(config, primary, role):
    route = config["role_execution"]["mode"]
    if route == "native_subagents":
        return primary
    target = {"claude_with_codex": ("claude", "codex"), "codex_with_claude": ("codex", "claude")}.get(route)
    if not target or target[0] != primary:
        raise ForgeError("Provider does not match approved role routing")
    return target[1] if role in {"reviewer", "epic-planner", "solution-architect", "investigator"} else primary


class BlockedWork(ForgeError):
    """Local scope exhausted. Isolated continuous runs may retain this candidate and move on."""


def _validate_specs(root, specs):
    for spec in specs:
        if not isinstance(spec, dict) or set(spec) != {"production", "supporting", "checks"}:
            raise ForgeError("Expected production, supporting and checks for each assignment")
        _commands(spec["checks"])
        for name in _files(spec):
            within(root, name)


def _policy(root, path):
    policy = yaml_value(path.read_text(encoding="utf-8-sig"))
    required = {"provider", "decision_ref", "expires_at", "max_sessions", "timeout_seconds", "epics"}
    optional = {"takeover", "transport", "scope", "on_empty", "backlog", "assessments", "claude_check_permissions"}
    if not isinstance(policy, dict) or set(policy) - optional != required:
        raise ForgeError("Invalid policy keys. Required: " + ", ".join(sorted(required)))
    if type(policy.get("takeover", False)) is not bool or policy.get("transport", "cli") not in ("cli", "acp"):
        raise ForgeError("Expected boolean takeover and cli or acp transport")
    if (type(policy.get("claude_check_permissions", False)) is not bool or
            (policy.get("claude_check_permissions") and
             (policy["provider"] != "claude" or policy.get("transport", "cli") != "cli"))):
        raise ForgeError("claude_check_permissions is available only for Claude CLI as the primary harness")
    if (policy["provider"] not in sessions.PROVIDERS or not isinstance(policy["decision_ref"], str)
            or not re.fullmatch(r"[\w./:-]{1,140}", policy["decision_ref"])):
        raise ForgeError("Expected a supported provider and a decision reference")
    for key in ("max_sessions", "timeout_seconds"):
        if type(policy[key]) is not int or policy[key] <= 0:
            raise ForgeError(f"Expected positive integer {key}")
    _check_deadline(policy)
    epics = policy["epics"]
    if not isinstance(epics, dict) or not (epics or policy.get("backlog")):
        raise ForgeError("Select an Epic or supply a continuous Backlog scope")
    scope = policy.setdefault("scope", "single_epic" if len(epics) == 1 else "batch")
    if scope not in ("single_epic", "batch", "continuous") or (scope == "single_epic" and len(epics) != 1):
        raise ForgeError("Expected single_epic, batch or continuous scope")
    if (scope != "continuous" and ("on_empty" in policy or "backlog" in policy)
            or policy.get("on_empty", "stop") not in ("stop", "wait")
            or (policy.get("on_empty") == "wait" and "backlog" not in policy)):
        raise ForgeError("Waiting requires continuous mode and an explicit backlog grant")
    assessments = policy.get("assessments", [])
    if (not isinstance(assessments, list) or not all(role in (
            "context-collector", "documentation-researcher", "security-auditor", "mutation-runner",
            "mutation-analyzer") for role in assessments) or len(assessments) != len(set(assessments))):
        raise ForgeError("Invalid optional assessments")
    records, errors = inventory(root)
    if errors:
        raise ForgeError("; ".join(errors))
    extra = [(None, policy["backlog"])] if "backlog" in policy else []
    for epic, grant in [*epics.items(), *extra]:
        if not isinstance(grant, dict) or not ({"validation", "fuzzing", "acceptance"} <= set(grant)):
            raise ForgeError("Supply all Epic gates")
        for name in ("validation", "fuzzing", "acceptance"):
            _commands(grant[name])
        if epic is not None and (not isinstance(epic, str) or not re.fullmatch(r"EPIC-\d+", epic)):
            raise ForgeError("Invalid Epic ID")
        members = [r for r in records if r["metadata"].get("epic_id") == epic and
                   r["path"].startswith(("execution/active/", "execution/planned/"))]
        if epic is None or "planning" in grant:
            if (set(grant) != {"planning", "validation", "fuzzing", "acceptance"}
                    or not isinstance(grant["planning"], list) or not grant["planning"]):
                raise ForgeError("Planning requires a nonempty ordered list of bounded assignments")
            if epic is not None:
                row = life._epic_row(root, epic)
                if members or row["Status"] != "PLANNED" or row["Readiness"] != "READY":
                    raise ForgeError("Planning requires an unprepared PLANNED + READY Epic")
            _validate_specs(root, grant["planning"])
            continue
        plans = [r for r in members if r["metadata"].get("document_type") == "epic_plan"]
        if len(plans) != 1 or plans[0]["metadata"].get("document_status") != "approved":
            raise ForgeError(f"Expected an approved Epic plan: {epic}")
        tasks = {r["metadata"]["id"]: r["metadata"] for r in members
                 if r["metadata"].get("document_type") == "task" and r["metadata"]["status"] != "DONE"}
        if (not isinstance(grant, dict) or set(grant) - {"remediation_from"} != {"tasks", "validation", "fuzzing", "acceptance"}
                or not isinstance(grant["tasks"], dict) or set(grant["tasks"]) != set(tasks)):
            raise ForgeError(f"{epic}: cover each unfinished TASK exactly and supply all three Epic gates")
        if "remediation_from" in grant and grant["remediation_from"] not in tasks:
            raise ForgeError("One optional repair must inherit an authorized Task")
        _validate_specs(root, grant["tasks"].values())
        for identity, spec in grant["tasks"].items():
            if tasks[identity].get("delivery_track", "standard") not in ("standard", "fast"):
                raise ForgeError(f"Unsupported delivery track: {identity}")
    return policy


def _manifest(root):
    paths = _git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0")
    visible = [p for p in paths if p and not p.startswith((".ai/local/", ".ai/tools/__pycache__/"))]
    return {entry["path"]: entry for entry in snapshot(root, visible)["files"]}


def _changed(before, after):
    return {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}


def _copy_checkout(source, target, original):
    if target.exists():
        raise ForgeError("Checkout destination already exists")
    _git(source, "clone", "--no-checkout", "--no-hardlinks", "--single-branch", "--no-tags",
         "--", str(source), str(target))
    _git(target, "remote", "remove", "origin")
    _git(target, "read-tree", "HEAD")
    if _git(target, "rev-parse", "HEAD").strip() != original["head"]:
        raise ForgeError("Source moved during checkout")
    files = _manifest(source)
    for name, info in files.items():
        if info["kind"] == "file":
            dest = within(target, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(within(source, name), dest)
    if _manifest(target) != files or _workspace(source) != original:
        raise ForgeError("Checkout does not match preview. Inspect ignored files and pending changes")


def _apply(function, *args, **kw):
    token = function(*args, **kw)["preview_token"]
    return function(*args, **kw, apply_token=token)


def _line(value):
    return " ".join(str(value).split()).replace("|", "¦")[:1800]


def _coverage(content, headings, prefix):
    source = "\n".join(s["content"] for s in sections(content) if s["heading"] in headings)
    identities = sorted(set(re.findall(r"\b(?:" + prefix + r")-\d+\b", source)))
    return {"required_artifact": {key: "<observed result, executed test and independent oracle>"
                                  for key in identities}} if identities else {}


def _fuzz_alternative(plan, proof):
    section = next((s["content"] for s in sections(plan) if s["heading"] == "Epic Fuzzing Plan"), "")
    def field(name):
        found = re.findall(r"^- \*\*" + name + r":\*\*[ \t]*([^\r\n]+)", section, re.MULTILINE)
        return life.recorded(found[0]) if len(found) == 1 else None
    if (str(field("Applicability")).strip(" .").lower() != "not applicable"
            or any(t["fuzzing_impact"].strip(" .").lower() != "none" for t in proof["tasks"])):
        return None
    rationale, coverage = field("Not-applicable rationale"), field("Alternative risk coverage")
    if not rationale or not coverage:
        raise ForgeError("Missing approved rationale or alternative coverage for fuzzing")
    return {"rationale": rationale, "alternative_risk_coverage": coverage}


def _write(root, path, value):
    atomic_replace(within(root, path), value.encode("utf-8"))


class Delivery:
    def __init__(self, owner, policy, models):
        self.run = owner
        self.root = owner.workspace
        self.policy = policy
        self.models = models
        self.identities = set()
        self.repaired = set()
        self.remaining = policy["max_sessions"]
        self.limit = owner.data["max_attempts_per_issue"]
        self.active = None

    def cancelled(self):
        return self.run.cancelled() or datetime.now(timezone.utc) >= datetime.fromisoformat(str(self.policy["expires_at"]))

    def guard(self):
        if self.run.cancelled():
            raise Halt("Stop requested")
        _check_deadline(self.policy)

    def journal(self, subject, summary):
        if self.active is None:
            self.run.checkpoint("planning_note", result={"subject": subject, "summary": _line(summary)})
            return
        path = (self.active / "autonomous-journal.md").as_posix()
        file = within(self.root, path)
        body = text(self.root, path) if file.exists() else (
            "---\ndocument_type: autonomy_journal\nepic_id: " + self.run.data["epic"]
            + "\n---\n# Autonomous delivery journal\n")
        _write(self.root, path, body + f"\n- {life._today()} · {self.run.id} · {_line(subject)} — {_line(summary)}\n")

    def snapshot(self):
        return (_manifest(self.root), _git(self.root, "rev-parse", "HEAD").strip(),
                _git(self.root, "symbolic-ref", "HEAD"), digest(_git(self.root, "ls-files", "-s", "-z").encode()))

    def check_guard(self, before, allowed=()):
        after = self.snapshot()
        unexpected = _changed(before[0], after[0]) - set(allowed)
        if unexpected or before[1:] != after[1:]:
            raise ForgeError(f"Workspace changed outside assignment or Git state drifted: {sorted(unexpected)[:10]}")
        return after[0]

    def session(self, role, assignment, allowed, writable=()):
        if self.remaining <= 0:
            raise ForgeError("Session budget exhausted")
        self.remaining -= 1
        self.run.checkpoint("dispatch", role=role, stage=role, remaining=self.remaining)
        self.guard()
        before = self.snapshot()
        provider, settings, instructions = self.models[role]
        approved_checks = ()
        if provider == "claude" and self.policy.get("claude_check_permissions"):
            if role in ("implementer", "tester", "fast-assurance"):
                approved_checks = assignment["classification"]["checks"]
            elif role in ("epic-validator", "fuzzer", "fuzz-applicability", "acceptance"):
                approved_checks = assignment["authorized_commands"]
        report = sessions.invoke(self.root, provider, settings, role, instructions,
                                 {"plan": (self.active / "plan.md").as_posix() if self.active else None, **assignment},
                                 allowed, self.policy["timeout_seconds"], self.cancelled,
                                 approved_checks=approved_checks)
        self.guard()
        self.check_guard(before, writable)
        identity = (provider, report["session_id"])
        if identity in self.identities:
            raise ForgeError("Reused provider session ID")
        self.identities.add(identity)
        self.run.checkpoint("session", result=report)
        for note in report["notes"]:
            self.journal(role, note)
        if report["outcome"] == "BLOCKED":
            self.journal(role, "Decision required: " + report["summary"])
            if self.active is None:
                raise BlockedWork("Planning requires a decision: " + _line(report["summary"]))
            if role in ("epic-validator", "fuzzer", "fuzz-applicability", "acceptance"):
                self.guard()
                _apply(life.transition_epic, self.root, self.run.data["epic"], "ACTIVE")
                self.run.checkpoint("epic_blocked", stage="needs_decision", result=report)
            raise ForgeError("Decision required: " + _line(report["summary"]))
        return report

    def checks(self, stage, commands):
        self.run.checkpoint("checks", role=None, stage=stage)
        before = self.snapshot()
        evidence = []
        for argv in commands:
            self.guard()
            result = runtime.run(argv, self.root, timeout=self.policy["timeout_seconds"],
                                 cancelled=self.cancelled)
            self.guard()
            self.check_guard(before)
            item = {"argv": argv, "exit_code": result["exit_code"], "failure": result["failure"],
                    "output_digest": digest(canonical([result["stdout"], result["stderr"]]).encode())}
            evidence.append(item)
            self.run.checkpoint("check", result=item)
            if result["failure"]:
                raise ForgeError("Interrupted check: " + result["failure"])
            if result["exit_code"]:
                return evidence, (result["stderr"] or result["stdout"] or "Nonzero exit")[-2000:]
        return evidence, None


    def task(self, path, spec):
        def read():
            return text(self.root, path)

        meta = frontmatter(read())
        identity = meta["id"]
        decisions = table_rows(read(), "User Validation", {"Result"}, optional=True)
        if decisions and decisions[-1]["Result"].strip().lower() == "changes requested":
            raise ForgeError("Resolve the pending human objection before delegation")
        changed = _files(spec)
        base = self.run.data["git"]["head"]
        context = {"task": path, "allowed_paths": changed, "classification": spec,
                   "base_revision": base, "instructions": "Follow this TASK's approved track and ACs."}
        coverage = _coverage(read(), {"Acceptance Criteria", "Planned Test Cases"}, "AC|TC")
        self.run.checkpoint("task", task=identity, stage="task_start", task_path=path)
        self.guard()
        if meta["status"] == "TODO":
            _apply(life.transition_task, self.root, path, "IN PROGRESS")
        elif meta["status"] != "IN PROGRESS":
            state = workflow_state(read())
            packet = state.get("review_packet") or {}
            if (set(packet.get("changed_paths", [])) != set(changed)
                    or set(packet.get("production_review_paths", [])) != set(spec["production"])
                    or set(packet.get("supporting_evidence_paths") or []) != set(spec["supporting"])):
                raise ForgeError("Existing Review Packet does not match approved paths")
            if meta["status"] == "AWAITING USER ACCEPTANCE":
                if not self.policy.get("takeover") or (state.get("testing") or {}).get("exception"):
                    raise ForgeError("Pending acceptance needs explicit takeover without exceptions")
                self.journal(identity, "Reopening pending acceptance for independent revalidation")
                _apply(life.transition_task, self.root, path, "IN PROGRESS")
                if meta.get("delivery_track") != "fast":
                    _apply(life.transition_task, self.root, path, "IN REVIEW")
        feedback = None
        failures = []
        recheck = meta["status"] == "AWAITING USER ACCEPTANCE"
        while True:
            self.guard()
            status = frontmatter(read())["status"]
            if status == "IN PROGRESS" and not recheck:
                before = _manifest(self.root)
                response = self.session("implementer", {**context, "feedback": feedback, "required_artifact": {
                    "tests": "<added or changed tests, or rationale>", "red_green": "<observed RED/GREEN or rationale>",
                    "checks": "<selected checks and results>", "limitations": "<known limitations or none>"}},
                    ["IMPLEMENTED"], changed)
                current = _manifest(self.root)
                delta = _changed(before, current) & set(changed)
                if not delta and not (meta["status"] == "IN PROGRESS" and not failures and
                                      set(changed) & {c["path"] for c in self.run.data["git"]["changes"]}):
                    raise ForgeError("No implementation changes for assigned task")
                if any(name not in current for name in changed):
                    raise ForgeError("Assigned file missing or ignored by Git")
                content = read()
                rev = workflow_state(content).get("implementation_revision", 0) + 1
                whole = snapshot(self.root, changed)["fingerprint"]
                prod = life._fingerprint_report(self.root, spec["production"], allow_empty=True)["fingerprint"]
                packet = {"changed_paths": changed, "production_review_paths": spec["production"],
                          "supporting_evidence_paths": spec["supporting"], "implementation_revision": rev,
                          "base_fingerprint": base, "implementation_fingerprint": whole,
                          "production_fingerprint": prod, "ambiguous_path_classification": []}
                content = life._replace_bullet(content, "Implementation Summary", "Base revision", base)
                content = life._replace_bullet(content, "Implementation Summary", "Revision", str(rev))
                for key, value in (("Fingerprint", whole), ("Production fingerprint", prod),
                                   ("Files changed", ", ".join(sorted(delta))),
                                   ("Production review paths", ", ".join(spec["production"]) or "none"),
                                   ("Supporting evidence paths", ", ".join(spec["supporting"]) or "none")):
                    if f"- **{key}:**" in content:
                        content = life._replace_bullet(content, "Implementation Summary", key, value)
                previous = workflow_state(content).get("review") or {}
                reusable = (previous.get("outcome") == "CLEAN"
                            and previous.get("production_fingerprint") == prod
                            and not (delta & set(spec["production"])))
                content = life._with_workflow_state(content, {"implementation_revision": rev,
                        "current_fingerprint": whole, "production_fingerprint": prod, "review_packet": packet,
                        "review": previous if reusable else {}, "testing": {}, "implementation": response})
                content = life._append_table_row(content, "Iteration History",
                    f"| {rev} | {life._today()} | Implementation | {_line(response['summary'])} | testing |")
                _write(self.root, path, content)
                if frontmatter(content).get("delivery_track") != "fast":
                    _apply(life.transition_task, self.root, path, "IN REVIEW")
                self.run.checkpoint("implementation_done", "stage", stage="assurance")
            recheck = False
            evidence = life.review_packet(self.root, path, compact=True)
            if any(d["truncated"] for d in evidence["diffs"].values()):
                raise ForgeError("Review Packet exceeds the scoped review window")
            whole = evidence["fingerprints"]["whole_implementation"]
            prod = evidence["fingerprints"]["production_surface"]
            rev = evidence["implementation_revision"]
            common = {"revision": rev, "implementation_fingerprint": whole,
                      "production_fingerprint": prod, "completed_at": life._today()}
            state = workflow_state(read())
            evidence.update(plan=(self.active / "plan.md").as_posix(),
                risk_level=meta.get("risk_level", "standard"), risk_flags=meta.get("risk_flags", []),
                implementation=state.get("implementation"), selected_checks=spec["checks"],
                task_sections={section["heading"]: section["content"] for section in sections(read())
                    if section["heading"] in ("Acceptance Criteria", "Affected Surface and Risk", "Contract Sketch",
                                              "Scope", "Verification Plan", "Implementation Summary", "Review Focus")})
            if frontmatter(read()).get("delivery_track") == "fast":
                if self.fast(path, {**context, **coverage}, evidence, common, spec):
                    return
                _apply(life.transition_task, self.root, path, "IN REVIEW")
            old = state.get("review") or {}
            if frontmatter(read())["status"] == "IN TESTING" and (
                    old.get("production_fingerprint") != prod or old.get("outcome") != "CLEAN"):
                _apply(life.transition_task, self.root, path, "IN PROGRESS")
                feedback = "Review stale; reconcile the approved changes before resubmission."
                continue
            if (frontmatter(read())["status"] == "IN REVIEW" and old.get("outcome") == "CLEAN"
                    and old.get("production_fingerprint") == prod and old.get("session_id")
                    and (old.get("provider"), old["session_id"]) in self.identities):
                _apply(life.transition_task, self.root, path, "IN TESTING")
            elif frontmatter(read())["status"] == "IN REVIEW":
                report = self.session("reviewer", {**context, "packet": evidence}, ["CLEAN", "FINDINGS"])
                record = {**common, **report}
                _write(self.root, path, life._with_workflow_state(read(), {"review": record}))
                if report["outcome"] == "CLEAN":
                    _apply(life.transition_task, self.root, path, "IN TESTING")
                    self.run.checkpoint("review_done", "stage", stage="testing")
            if frontmatter(read())["status"] == "IN TESTING":
                checks, error = self.checks("testing", spec["checks"])
                report = ({"outcome": "FAILED", "summary": error, "checks": checks} if error else
                          self.session("tester", {**context, **coverage, "checks": checks, "packet": evidence,
                                       "review": workflow_state(read())["review"]}, ["PASSED", "FAILED"]))
                record = {**common, **report, "checks": checks}
                _write(self.root, path, life._with_workflow_state(read(), {"testing": record}))
                if report["outcome"] == "PASSED":
                    self.guard()
                    _apply(life.transition_task, self.root, path, "AWAITING USER ACCEPTANCE")
                    self.accept(path, whole)
                    self.run.checkpoint("task_done", "task", stage="done", role=None)
                    return
            _apply(life.transition_task, self.root, path, "IN PROGRESS")
            failure = report["outcome"]
            failed = re.findall(r"\b(?:TC|AC|ES|BUG|INV|FR|NFR)-\d+\b", report["summary"])
            if error_checks := [c for c in report.get("checks", []) if c["exit_code"]]:
                failed += [digest(canonical(c["argv"]).encode()) for c in error_checks]
            advice = repair_advice(failures, identity, str(len(failures) + 1), failed or [failure], self.limit)
            failures.append(advice)
            self.journal(identity, f"{failure}: {report['summary']}")
            self.run.checkpoint("repair", "stage", result=advice)
            if advice["recommendation"] == "block":
                raise BlockedWork("Repair budget exhausted for " + identity)
            feedback = self.session(advice["recommendation"], {**context, "failures": failures,
                                    "diagnostic": report["summary"], "previous": feedback},
                                    ["DIAGNOSED"])["summary"]

    def fast(self, path, context, evidence, common, spec):
        content = text(self.root, path)
        meta = frontmatter(content)
        why = "Risk level or flags exclude fast assurance"
        if meta.get("risk_level") == "low" and not meta.get("risk_flags"):
            checks, error = self.checks("fast_assurance", spec["checks"])
            why = error
            if not error:
                report = self.session("fast-assurance", {**context, "packet": evidence, "checks": checks},
                                      ["PASSED", "ESCALATE"])
                if report["outcome"] == "PASSED":
                    result = {**common, **report, "checks": checks, "eligibility_revalidated": True}
                    _write(self.root, path, life._with_workflow_state(content, {"fast_assurance": result}))
                    _apply(life.transition_task, self.root, path, "AWAITING USER ACCEPTANCE")
                    self.accept(path, common["implementation_fingerprint"])
                    self.run.checkpoint("task_done", "task", stage="done", role=None)
                    return True
                why = report["summary"]
        self.guard()
        content = life._with_frontmatter(content, {"delivery_track": "standard"})
        _write(self.root, path, life._with_workflow_state(content, {"fast_assurance": {}, "review": {}, "testing": {}}))
        self.journal(meta["id"], "Escalated to standard: " + why)
        return False

    def accept(self, path, fingerprint):
        report = life.evidence_check(self.root, path)
        state = workflow_state(text(self.root, path))
        key = "fast_assurance" if report["delivery_track"] == "fast" else "testing"
        if (report["acceptance_eligibility"]["verdict"] != "mechanically_eligible"
                or state[key]["outcome"] != "PASSED"
                or report["current"]["whole_implementation"]["fingerprint"] != fingerprint):
            raise ForgeError("Acceptance evidence is incomplete or stale")
        reference = f"{self.policy['decision_ref']} / {self.run.id}"
        self.guard()
        _apply(life.accept_record, self.root, path, "Forge (delegated)", reference,
               notes="acceptance_kind=delegated; implementation=" + fingerprint)
        self.journal(self.run.data["task"], f"Delegated acceptance {reference}, {fingerprint}")

    def epic(self, identity, grant):
        self.guard()
        status = life._epic_row(self.root, identity)["Status"]
        self.run.checkpoint("epic", epic=identity, stage="epic_start", task=None, task_path=None)
        if status == "PLANNED":
            _apply(life.epic_start, self.root, identity)
            status = "ACTIVE"
        self.active = Path(life._workspace_directory(self.root, "execution/active", identity))
        plan = (self.active / "plan.md").as_posix()
        history = table_rows(text(self.root, plan), "Epic User Validation History", {"Result"}, optional=True)
        if history and history[-1]["Result"].strip().lower() in ("changes requested", "rejected"):
            raise ForgeError("Resolve the pending human Epic objection before delegation")
        self.journal(identity, "Started under " + str(self.policy["decision_ref"]))
        if status in ("FUZZING", "AWAITING EPIC ACCEPTANCE") and self.policy.get("takeover"):
            _apply(life.transition_epic, self.root, identity, "ACTIVE")
            self.journal(identity, "Explicit takeover. Repeating all Epic gates.")
            status = "ACTIVE"
        if status == "ACTIVE":
            for name, _ in life.task_sequence(self.root, plan):
                if name not in grant["tasks"]:
                    continue
                point = preview(self.root, identity)
                if point.get("task") != name:
                    raise ForgeError(f"Unexpected Task order: {name}")
                self.task(point["task_path"], grant["tasks"][name])
            self.guard()
            if preview(self.root, identity)["next_step"] != "epic_validation":
                raise ForgeError("Incomplete task or missing final fuzz evidence")
            _apply(life.transition_epic, self.root, identity, "VALIDATING")
        elif status in ("FUZZING", "AWAITING EPIC ACCEPTANCE"):
            raise ForgeError("Existing final Epic evidence needs interactive handoff")
        proof = life.evidence_check_epic(self.root, identity)
        if not proof["all_done"] or not proof["fuzz_evidence_complete"]:
            raise ForgeError("Incomplete Epic evidence")
        for role in self.policy.get("assessments", []):
            assessment = self.session(role, {"epic": identity, "coverage": proof,
                "instructions": "Inspect existing local evidence only. No writes or external access. "
                                "Return BLOCKED for missing evidence or a required operation beyond these rights."},
                                      ["PASSED", "FINDINGS"])
            self.journal(role, assessment["summary"])
            if assessment["outcome"] != "PASSED":
                return self.remediation(identity, role, assessment["summary"], grant)
            self.run.checkpoint("assessment", "stage", stage=role)
        for stage, role, target in (("validation", "epic-validator", "FUZZING"),
                                     ("fuzzing", "fuzzer", "AWAITING EPIC ACCEPTANCE"),
                                     ("acceptance", "acceptance", "COMPLETED")):
            self.guard()
            evidence, error = self.checks(stage, grant[stage])
            if error:
                return self.remediation(identity, stage, error, grant)
            assignment = {"stage": stage, "epic": identity, "evidence": evidence, "coverage": proof,
                          "epic_status": life._epic_row(self.root, identity)["Status"],
                          "timeout_seconds_per_check": self.policy["timeout_seconds"],
                          "authorized_commands": grant[stage],
                          "completed_prerequisites": {"tasks": "DONE", "validation": stage != "validation",
                                                      "fuzzing": stage == "acceptance"},
                          "instructions": "Independently verify all relevant requirements, critical paths, "
                          "scenarios, test integrity and quality gates. Compare actual results against the "
                          "approved plan. Report FAILED for a demonstrated coverage gap or other defect. "
                          "Use BLOCKED for missing authority, evidence, services or necessary human judgment."}
            if stage in ("validation", "acceptance"):
                assignment.update(_coverage(text(self.root, plan),
                    {"Epic Verification Plan", "Planned Epic Scenarios", "Epic Acceptance Criteria"}, "ES"))
            alternative = _fuzz_alternative(text(self.root, plan), proof) if stage == "fuzzing" else None
            if alternative:
                report = self.session("fuzz-applicability", {**assignment, **alternative},
                                      ["NOT APPLICABLE", "FAILED"])
                report.update(alternative)
            else:
                report = self.session(role, assignment, ["PASSED", "FAILED", "FINDINGS", "HARNESS REQUIRED"])
            if report["outcome"] not in ("PASSED", "NOT APPLICABLE"):
                return self.remediation(identity, stage, report["summary"], grant)
            self.guard()
            if life.evidence_check_epic(self.root, identity) != proof:
                raise ForgeError("Epic implementation changed during validation")
            summary = {"run": self.run.id, "stage": stage, "checks": evidence,
                       "fingerprint": proof["aggregate"]["fingerprint"], **report}
            if target == "COMPLETED":
                summary.update(acceptance_kind="delegated", decision_ref=self.policy["decision_ref"])
            _write(self.root, plan, text(self.root, plan).rstrip() +
                   f"\n\n## Forge {stage} evidence\n\n    {canonical(summary)}\n")
            self.journal(identity, f"{stage} {report['outcome']}, session {report['session_id']}")
            self.guard()
            if target != "COMPLETED":
                _apply(life.transition_epic, self.root, identity, target)
                self.run.checkpoint("stage_done", "stage", stage=stage)
            else:
                _apply(life.epic_complete, self.root, identity)
                self.run.checkpoint("epic_done", "epic", stage="completed", role=None)

    def remediation(self, epic, stage, failure, grant):
        self.guard()
        _apply(life.transition_epic, self.root, epic, "ACTIVE")
        self.journal(epic, f"{stage} failed: {failure}")
        if epic in self.repaired:
            raise BlockedWork("Epic repair budget exhausted. Inspect autonomous-journal.md")
        diagnosis = self.session("investigator", {"stage": stage, "failure": failure}, ["DIAGNOSED"])
        proposal = self.session("epic-planner", {"mode": "replan", "diagnosis": diagnosis,
                                "only_allowed_scope": grant.get("remediation_from"),
                                "instructions": "Propose the smallest corrective Task and reproducible checks. "
                                "Preserve accepted history and do not write files."}, ["PROPOSED"])
        self.journal(epic, "Replan proposal: " + proposal["summary"])
        source = grant.get("remediation_from")
        if not source:
            raise BlockedWork("Replan proposed in autonomous-journal.md. Further scope requires a new decision")
        assessment = self.session("solution-architect", {
            "proposal": proposal, "diagnosis": diagnosis, "original_task": source,
            "limits": grant["tasks"][source],
            "instructions": "Verify this fix is strictly inside the original task's requirements, "
                            "file scope and test plan. Any new AC, ADR, external source, interface or "
                            "test weakening must return BLOCKED."}, ["IN_SCOPE"])
        self.guard()
        task_id = _append_repair(self.root, self.active, source, proposal["summary"], self.run.id)
        self.repaired.add(epic)
        self.journal(task_id, "Bounded repair of " + source + ": " + assessment["summary"])
        retry = {**grant, "tasks": {task_id: grant["tasks"][source]}}
        return self.epic(epic, retry)


def _append_repair(root, active, original, proposal, run_id):
    """Append one separately tracked correction. Preserve every accepted task verbatim."""
    plan = (active / "plan.md").as_posix()
    members, errors = inventory(root)
    if errors:
        raise ForgeError("; ".join(errors))
    previous = next(r for r in members if r["metadata"].get("id") == original)
    content = text(root, previous["path"])
    meta = frontmatter(content)
    if meta["status"] != "DONE" or meta.get("external_sources") or meta.get("mutation_findings"):
        raise ForgeError("Repair requires an unlinked accepted source task")
    current = life.next_id(root, "task")["next_id"]
    task_path = (active / "tasks" / (current + ".md")).as_posix()
    if within(root, task_path).exists():
        raise ForgeError("Repair task already exists")
    template = text(root, ".ai/templates/TASK.md")
    suffix = template.split("## Workflow State", 1)[1]
    original_body = life._split_frontmatter(content)[1].split("## Workflow State", 1)[0]
    title = re.search(r"^# .+$", original_body, re.MULTILINE)
    if not title or any(f"## {section}\n" not in original_body
                        for section in ("Goal", "Acceptance Criteria", "Verification Plan")):
        raise ForgeError("Cannot safely inherit the Task definition. Inspect the Replan proposal.")
    definition = original_body[title.end():].lstrip()
    task = life._with_frontmatter(template, {
        "id": current, "epic_id": meta["epic_id"], "definition_status": "approved",
        "definition_approved_at": life._today(), "created_at": life._today(),
        "risk_flags": meta.get("risk_flags", []), "risk_level": meta.get("risk_level", "standard"),
        "repair_of": original, "authorization_run": run_id})
    header = task.split("\n# ", 1)[0]
    task = (header + f"\n# {current} — Correction for {original}\n\n"
            f"Only repair the demonstrated defect within the inherited scope. {_line(proposal)}\n\n"
            + definition + "\n## Workflow State" + suffix)
    lines = text(root, plan).splitlines(keepends=True)
    header_index, _, last = life._table_bounds(lines, "Ordered Task Sequence")
    if last is None:
        raise ForgeError("Cannot locate the approved order")
    ordered = life.task_sequence(root, plan)
    values = {"Order": str(len(ordered) + 1), "Task": current, "Depends on": ordered[-1][0],
              "Intended outcome": f"Correct {original} within its existing ACs", "Track": "standard"}
    columns = [v.strip() for v in lines[header_index].strip().split("|")[1:-1]]
    lines.insert(last + 1, "| " + " | ".join(values.get(c, "—") for c in columns) + " |\n")
    updates = {plan: "".join(lines).encode(), task_path: task.encode()}
    token = life.mutation_preview(root, "bounded-replan", updates)[0]["preview_token"]
    life.mutation_apply(root, "bounded-replan", updates, token, validator=life._validate_project)
    return current


def _next(root, policy, excluded=()):
    return preview(root, grants=policy["epics"], continuous=policy["scope"] == "continuous",
                   backlog="backlog" in policy, excluded=excluded)


def _idle(executor, blocked):
    """Keep the CLI responsive without dispatching a model or writing idle heartbeats."""
    root = executor.root
    before = executor.snapshot()
    original = text(root, "BACKLOG.md")
    rows = backlog_rows(root)
    executor.run.checkpoint("idle", stage="waiting", task=None, epic=None, role=None, blocked=blocked)
    while True:
        executor.guard()
        if executor.run.db.execute("SELECT state FROM events ORDER BY id DESC LIMIT 1").fetchone()[0] != "running":
            executor.run.checkpoint("idle_control")
        executor.guard()
        content = text(root, "BACKLOG.md")
        if content != original:
            executor.check_guard(before, ["BACKLOG.md"])
            updated = backlog_rows(root)
            if len(updated) <= len(rows) or updated[:len(rows)] != rows:
                raise ForgeError("Waiting accepts only appended Backlog rows")
            lines = content.splitlines(keepends=True)
            _, _, last = life._table_bounds(lines, "Epic Roadmap")
            if last is None or "".join(lines[:last + 1 - len(updated) + len(rows)] + lines[last + 1:]) != original:
                raise ForgeError("Unexpected edit outside appended Backlog rows")
            return
        time.sleep(1)


def _dispatch(executor, order):
    from forge_planning import prepare
    policy, owner = executor.policy, executor.run
    continuous = policy["scope"] == "continuous"
    skipped, completed = {}, []
    while continuous or len(completed) < len(order):
        executor.guard()
        point = _next(executor.root, policy, skipped)
        identity = point["epic"]
        if not identity:
            if policy.get("on_empty") == "wait":
                _idle(executor, point["blocked"])
                continue
            owner.checkpoint("queue_empty", stage="empty", blocked=point["blocked"])
            if skipped or any(i not in completed for i in order):
                raise BlockedWork("Queue exhausted with blocked work. Inspect skipped and blocked entries")
            break
        if not continuous and identity != order[len(completed)]:
            raise ForgeError(f"Next eligible Epic does not match the authorized batch: {identity}")
        grant = policy["epics"].get(identity)
        if not grant and point["gate"] == "planning":
            grant = policy.get("backlog")
        if not grant:
            raise ForgeError(f"Missing explicit scope for {identity}")
        previous = executor.root
        # A blocked candidate must never contaminate the base of an independent Epic.
        fork = continuous and point["gate"] in ("epic_start", "planning")
        if fork:
            candidate = owner.workspace.parent / identity
            _copy_checkout(previous, candidate, point["git"])
            executor.root = candidate
            owner.checkpoint("candidate", epic=identity, checkout=str(candidate))
        try:
            if "planning" in grant:
                grant = prepare(executor, identity, grant)
            executor.epic(identity, grant)
        except BlockedWork as exc:
            if not fork:
                raise
            executor.guard()
            skipped[identity] = {"checkout": str(executor.root), "reason": str(exc)}
            executor.root = previous
            owner.checkpoint("skipped", "epic", checkout=str(previous), skipped=skipped, role=None)
            continue
        completed.append(identity)
        owner.checkpoint("advance", completed=completed, checkout=str(executor.root))


def delivery(root, args):
    policy = _policy(root, args.policy)
    context = _next(root, policy)
    config = load_yaml(root, ".ai/project.yaml")
    order = list(policy["epics"])
    if policy["scope"] != "continuous" and context["epic"] != order[0]:
        raise ForgeError("Start with the selected active or first eligible Epic")
    if context["gate"] not in ("empty", "planning") and context["epic"] not in order:
        raise ForgeError("Continuous mode requires explicit coverage of the active Epic")
    if context["gate"] in ("fuzzing", "epic_acceptance", "user_acceptance", "paused") and not policy.get("takeover"):
        raise ForgeError("Finish the pending human decision or existing final evidence review first")
    models = {}
    for role in ("implementer", "reviewer", "tester", "investigator", "solution-architect",
                 "epic-planner", "epic-validator", "fuzzer", *policy.get("assessments", [])):
        provider = _configured_provider(config, policy["provider"], role)
        settings = project_role_model(root, config, provider, role)
        contract = load_yaml(root, f".ai/framework/agents/{role}.yaml")
        if contract["id"] != role or contract["spawn_policy"] != "forbidden":
            raise ForgeError("Invalid role contract " + role)
        models[role] = provider, {**settings, "transport": policy.get("transport", "cli")}, contract["instructions"]
    models["plan-check"] = (*models["epic-validator"][:2],
        "Independently verify the proposed plan against all approved sources, scenarios and risks. "
        "Approve only complete, unambiguous requirements, sufficient and independent test oracles, "
        "coverage of critical paths, reversible scope, unchanged public contracts, and exact file and "
        "check grants. BLOCKED on any gap or necessary human decision.")
    models["fast-assurance"] = (*models["implementer"][:2],
        "You own Fast Assurance as the Forge orchestrator. Read the fast contract in .ai/framework/contracts.yaml. "
        "Independently revalidate every eligibility rule, scoped diff, risks, ACs, path classification, "
        "test integrity and check results. Cite each result. ESCALATE on any doubt. Never edit files.")
    models["fuzz-applicability"] = (*models["epic-validator"][:2],
        "Check whether the approved not-applicable Epic Fuzzing Plan still matches every actual affected "
        "surface, final Task impact and current validated fingerprint. Verify each alternative risk check. "
        "Only return NOT APPLICABLE if every requirement in the Forge fuzzing contract holds. "
        "Any contradiction, missing evidence or need for a real fuzz campaign blocks this waiver.")
    models["acceptance"] = (*models["epic-validator"][:2],
        "You are a fresh, read-only evaluator for Epic Acceptance. Do not edit or approve anything. "
        "Read the actual approved requirements, every mandatory scenario and the code, validation and "
        "fuzzing records. Check independent oracles, coverage, skipped cases and unresolved decisions. "
        "Reconcile every scenario ID to its observed result in the summary. Report FAILED for a defect, "
        "BLOCKED for missing evidence or a required human judgment. PASSED requires every criterion.")
    context.update(scope=policy["scope"], shadow_only=False,
                   grants=["epic_start", "task_start", "task_acceptance", "epic_acceptance"],
                   delivery="isolated_checkout", epic_order=order, policy=policy,
                   roles={role: [p, settings, digest(prompt.encode())] for role, (p, settings, prompt) in models.items()})
    if any("remediation_from" in g for g in policy["epics"].values()):
        context["grants"].append("one_bounded_replan_per_selected_epic")
    if policy.get("takeover"):
        context["grants"].append("reopen_pending_acceptance_and_revalidate")
    if policy.get("claude_check_permissions"):
        context["grants"].append("claude_stage_specific_bash_checks")
        grants = list(policy["epics"].values()) + ([policy["backlog"]] if "backlog" in policy else [])
        context["claude_check_rules"] = sorted({rule for grant in grants
            for checks in ([grant[k] for k in ("validation", "fuzzing", "acceptance")] +
                           [spec["checks"] for spec in grant.get("planning", grant.get("tasks", {}).values())])
            for rule in sessions.claude_check_rules(checks)})
    if "backlog" in policy or any("planning" in g for g in policy["epics"].values()):
        context["grants"].append("prepare_and_approve_within_file_and_check_limits")
    if "backlog" in policy:
        context["grants"].append("eligible_unprepared_backlog_including_new_rows")
    context["preview_token"] = digest(canonical(context).encode())
    if args.operation == "preview":
        return context
    if context["preview_token"] != args.preview:
        raise ForgeError("Stale delivery preview; inspect the plan, policy, branch and working tree")
    for provider in {m[0] for m in models.values()}:
        from forge_acp import COMMANDS
        runtime.executable(COMMANDS[provider][0] if policy.get("transport") == "acp" else provider)
    owner = LiveRun(registry(root), context)
    with owner:
        owner.workspace.parent.mkdir(parents=True, mode=0o700, exist_ok=False)
        (owner.workspace.parent / "registry-id").write_text(owner.path.parent.name, encoding="ascii")
        _copy_checkout(root, owner.workspace, context["git"])
        executor = Delivery(owner, policy, models)
        _dispatch(executor, order)
        errors = validate(executor.root, project=True)["errors"]
        if errors:
            raise ForgeError("; ".join(errors))
    return owner.status
