"""Model-free subprocess fixtures exercise the actual foreground runner and provider JSON."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import test_autonomy as shadow

import forge
import forge_core as core
import forge_delivery as delivery
import forge_lifecycle as life
import forge_runtime as runtime
import forge_sessions as sessions
from forge_autonomy_store import LiveRun, registry


FAKE = r'''
import json, os, sys, uuid
from pathlib import Path

prompt = sys.stdin.read()
data = json.loads(prompt.split("Required response: ")[-1])
allowed = json.loads(prompt.split("Allowed outcomes: ")[-1].split(". Required response:")[0])
outcome = allowed[0]
if outcome == "IMPLEMENTED":
    Path("service.txt").write_text("repaired" if "tasks/TASK-002.md" in prompt else "delivered")
    if os.environ.get("TEST_REPEAT"):
        Path("service.txt").write_text(uuid.uuid4().hex)
    if os.environ.get("TEST_DRIFT"):
        Path("SPEC.md").write_text("unexpected")
if os.environ.get("TEST_LIMIT") == outcome:
    print(json.dumps({"type":"error","message":"usage_limit_reached"}))
    sys.exit(1)
session = os.environ.get("TEST_SESSION", uuid.uuid4().hex)
if os.environ.get("TEST_BLOCK_PLANNING") and '"ID":"EPIC-001"' in prompt:
    outcome = "BLOCKED"
if os.environ.get("TEST_BLOCK_VALIDATION") and '"stage":"validation"' in prompt:
    outcome = "BLOCKED"
if os.environ.get("TEST_REPEAT") and outcome == "CLEAN":
    outcome = "FINDINGS"
answer = json.dumps(dict(request=data["request"], outcome=outcome, summary="verified", notes=["tradeoff"],
                         artifact={key: "verified " + key for key in data.get("artifact", {})}))
if sys.argv[1] == "codex":
    print(json.dumps({"type":"thread.started", "thread_id":session}))
    print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":answer}}))
    print(json.dumps({"type":"turn.completed","usage":{}}))
elif sys.argv[1] == "claude":
    print(json.dumps({"type":"result","subtype":"success","session_id":session,"result":answer}))
else:
    print(json.dumps({"type":"text","sessionID":session,"part":{"text":answer}}))
'''


class Delivery(shadow.AutonomyProject):
    def setUp(self):
        super().setUp()
        # Live repair inherits the approved definition before the Workflow State block.
        task = core.text(self.root, self.task)
        start = task.index("## Verification Plan")
        end = task.index("## Implementation Summary")
        task = (task[:start] + task[end:]).replace("## Workflow State",
            "## Goal\n\nDeliver service.txt\n\n## Acceptance Criteria\n\n- AC-01: delivery\n\n" +
            task[start:end] + "## Workflow State")
        self.write(self.task, task)
        self.git("add", self.task)
        self.git("commit", "-qm", "Approved task definition")
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.policy = state / "policy.json"
        fake = state / "mock.py"
        fake.write_text(FAKE, encoding="utf-8")
        original = runtime.executable

        def executable(cmd, *args, **kwargs):
            if Path(cmd).stem in sessions.PROVIDERS:
                return [sys.executable, str(fake), Path(cmd).stem]
            return original(cmd, *args, **kwargs)

        self.enterContext(patch.object(runtime, "executable", executable))
        checks = [[sys.executable, "-c", "assert open('service.txt').read() == 'delivered'"]]
        self.grant = {"tasks": {"TASK-001": {"production": ["service.txt"], "supporting": [], "checks": checks}},
                      "validation": checks, "fuzzing": checks, "acceptance": checks}
        self.settings = {"provider": "codex", "epics": {"EPIC-001": self.grant},
                         "decision_ref": "approved-12", "expires_at": "2099-01-01T00:00:00Z",
                         "max_sessions": 12, "timeout_seconds": 30}

    def plan_run(self):
        self.policy.write_text(json.dumps(self.settings), encoding="utf-8")
        return self.cli("preview", "--policy", str(self.policy))["preview_token"]

    def deliver(self, code=0):
        token = self.plan_run()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            value = forge.main(["--root", str(self.root), "autonomy", "run", "--policy", str(self.policy),
                                "--bootstrap-confirmed", "--preview", token])
        result = json.loads(output.getvalue())
        self.assertEqual(value, code, result.get("observation", {}).get("reason"))
        self.assertEqual(result["state"], "stopped")
        self.assertEqual(core.text(self.root, "service.txt"), "checked implementation")
        self.assertEqual(self.git("status", "--porcelain"), "")
        return result

    def test_delivery_end_to_end(self):
        result = self.deliver()
        target = Path(result["observation"]["checkout"])
        self.assertEqual(core.text(target, "service.txt"), "delivered")
        self.assertEqual(result["observation"]["reason"], "completed")
        completed = target / "execution/completed/EPIC-001-example"
        self.assertIn("delegated", core.text(completed, "tasks/TASK-001.md"))
        self.assertIn("tradeoff", core.text(completed, "autonomous-journal.md"))
        self.assertIn("COMPLETED", core.text(target, "BACKLOG-ARCHIVE.md"))
        events = self.cli("history", result["run_id"])["events"]
        ids = [e["observation"]["result"]["session_id"] for e in events if e["operation"] == "session"]
        self.assertEqual(len(set(ids)), 6)
        report = self.cli("report", result["run_id"])
        self.assertEqual(report["completed_epics"], ["EPIC-001"])
        self.assertEqual(report["accepted_tasks"][0]["task"], "TASK-001")
        self.assertEqual(report["sessions"], {"codex": 6})
        self.assertEqual(report["checks"], 4)
        self.assertEqual(len(report["questions"]), 6)

    def test_provider_limit_stops_before_next_session(self):
        with patch.dict(os.environ, {"TEST_LIMIT": "CLEAN"}):
            result = self.deliver(1)
        self.assertEqual(result["quota"]["kind"], "subscription")
        self.assertEqual(result["observation"]["role"], "reviewer")
        with self.assertRaises(core.ForgeError):
            self.cli("resume", result["run_id"])

    def test_fast_assurance_uses_no_reviewer_or_tester(self):
        self.write(self.task, core.text(self.root, self.task).replace("delivery_track: standard",
                   "delivery_track: fast\nrisk_level: low"))
        self.git("commit", "-qam", "Approve low risk task")
        result = self.deliver()
        events = self.cli("history", result["run_id"])["events"]
        roles = [e["observation"]["role"] for e in events if e["operation"] == "session"]
        self.assertEqual(roles[:2], ["implementer", "fast-assurance"])
        self.assertTrue({"reviewer", "tester"}.isdisjoint(roles))

    def test_late_task_takeover_repeats_assurance_without_new_implementation(self):
        body = core.text(self.root, self.task).replace("status: TODO", "status: AWAITING USER ACCEPTANCE")
        body = body.replace("current_gate: task_start", "current_gate: user_acceptance")
        body = body.replace("**Base revision:** BASE", "**Base revision:** " + self.git("rev-parse", "HEAD"))
        packet = core.workflow_state(body)["review_packet"]
        packet.update(supporting_evidence_paths=[])
        self.write(self.task, life._with_workflow_state(body, {"review_packet": packet}))
        self.git("commit", "-qam", "Pending acceptance")
        self.grant["tasks"]["TASK-001"]["checks"][0][-1] = "assert open('service.txt').read() == 'checked implementation'"
        self.settings["takeover"] = True
        result = self.deliver()
        events = self.cli("history", result["run_id"])["events"]
        roles = [e["observation"]["role"] for e in events if e["operation"] == "session"]
        self.assertEqual(roles[:2], ["reviewer", "tester"])
        self.assertNotIn("implementer", roles)

    def test_repeat_finding_budget_does_not_reset_after_new_revision(self):
        with patch.dict(os.environ, {"TEST_REPEAT": "1"}):
            result = self.deliver(1)
        self.assertIn("Repair budget exhausted", result["observation"]["reason"])
        events = self.cli("history", result["run_id"])["events"]
        actions = [e["observation"]["result"]["recommendation"] for e in events if e["operation"] == "repair"]
        self.assertEqual(actions, ["investigator", "solution-architect", "block"])

    def test_wait_for_new_work_never_polls_a_model(self):
        self.unprepared()
        run = LiveRun(registry(self.root), {"shadow_only": False, "max_attempts_per_issue": 3})
        with run:
            run.workspace = self.root
            executor = delivery.Delivery(run, self.settings, {})
            second = "| EPIC-002 | Next | TBD | — | — | P1 | READY | — | PLANNED | — |\n"
            original = core.text(self.root, "BACKLOG.md")
            def append(_):
                self.write("BACKLOG.md", original.replace("\n\n## Defect Queue", "\n" + second + "\n## Defect Queue"))
            with patch.object(delivery.time, "sleep", side_effect=append):
                delivery._idle(executor, [])
        self.assertEqual(run.status["observation"]["reason"], "completed")
        self.assertEqual(executor.remaining, self.settings["max_sessions"])

    def test_alternative_coverage_requires_approved_plan_and_final_impacts(self):
        body = ("## Epic Fuzzing Plan\n\n- **Applicability:** not applicable.\n"
                "- **Not-applicable rationale:** no input\n- **Alternative risk coverage:** snapshots\n")
        proof = {"tasks": [{"fuzzing_impact": "none"}]}
        self.assertEqual(delivery._fuzz_alternative(body, proof)["alternative_risk_coverage"], "snapshots")
        proof["tasks"].append({"fuzzing_impact": "changed parser"})
        self.assertIsNone(delivery._fuzz_alternative(body, proof))

    def test_pause_resume_rejects_checkout_drift(self):
        run = LiveRun(registry(self.root), {"shadow_only": False})
        with run:
            self.cli("pause", run.id)
            def edit():
                for _ in range(100):
                    if self.cli("status")["state"] == "paused":
                        self.write("service.txt", "someone else changed this")
                        self.cli("resume", run.id)
                        return
                    time.sleep(.1)
                self.cli("stop", run.id)
            thread = threading.Thread(target=edit)
            thread.start()
            run.checkpoint("stage", checkout=str(self.root))
        thread.join(timeout=15)
        self.assertIn("changed during pause", run.status["observation"]["reason"])

    def test_fast_escalates_when_risk_changes(self):
        self.write(self.task, core.text(self.root, self.task).replace("delivery_track: standard",
                   "delivery_track: fast\nrisk_level: low\nrisk_flags: [security]"))
        self.git("commit", "-qam", "Risk discovered")
        result = self.deliver()
        events = self.cli("history", result["run_id"])["events"]
        roles = [e["observation"]["role"] for e in events if e["operation"] == "session"]
        self.assertEqual(roles[:3], ["implementer", "reviewer", "tester"])

    def test_late_epic_takeover_requires_authorization_and_revalidation(self):
        self.stage("DONE", "done")
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace("ACTIVE", "AWAITING EPIC ACCEPTANCE"))
        self.git("commit", "-qam", "Pending Epic acceptance")
        self.grant["tasks"] = {}
        for gate in ("validation", "fuzzing", "acceptance"):
            self.grant[gate] = [[sys.executable, "-c", "assert open('service.txt').read() == 'checked implementation'"]]
        with self.assertRaisesRegex(core.ForgeError, "pending human"):
            self.plan_run()
        self.settings["takeover"] = True
        result = self.deliver()
        events = self.cli("history", result["run_id"])["events"]
        roles = [e["observation"]["role"] for e in events if e["operation"] == "session"]
        self.assertEqual(roles, ["epic-validator", "fuzzer", "acceptance"])

    def test_epic_blocker_preserves_done_task_and_returns_to_active(self):
        with patch.dict(os.environ, {"TEST_BLOCK_VALIDATION": "1"}):
            result = self.deliver(1)
        obs = result["observation"]
        self.assertEqual(obs["stage"], "needs_decision")
        checkout = Path(obs["checkout"])
        self.assertEqual(life._epic_row(checkout, "EPIC-001")["Status"], "ACTIVE")
        self.assertEqual(core.frontmatter(core.text(checkout, self.task))["status"], "DONE")
        self.assertIn("Decision required", core.text(checkout, Path(self.plan).parent / "autonomous-journal.md"))
        self.assertFalse((checkout / "BACKLOG-ARCHIVE.md").exists())

    def test_epic_failure_replans_once_and_reruns_validation(self):
        self.settings["max_sessions"] = 16
        self.grant["remediation_from"] = "TASK-001"
        checks = [[sys.executable, "-c", "assert open('service.txt').read() == 'repaired'"]]
        self.grant["tasks"]["TASK-001"]["checks"] = [
            [sys.executable, "-c", "assert open('service.txt').read() in ('delivered', 'repaired')"]]
        for gate in ("validation", "fuzzing", "acceptance"):
            self.grant[gate] = checks
        result = self.deliver()
        completed = Path(result["observation"]["checkout"]) / "execution/completed/EPIC-001-example"
        self.assertIn("repair_of: TASK-001", core.text(completed, "tasks/TASK-002.md"))
        self.assertIn("TASK-002", core.text(completed, "plan.md"))
        events = self.cli("history", result["run_id"])["events"]
        self.assertEqual(len([e for e in events if e["operation"] == "checks"
                              and e["observation"]["stage"] == "validation"]), 2)

    def test_reused_session_id_blocks_progress(self):
        with patch.dict(os.environ, {"TEST_SESSION": "duplicate"}):
            result = self.deliver(1)
        self.assertIn("Reused provider session", result["observation"]["reason"])

    def test_batch_advances_after_dependency_is_archived(self):
        project = core.load_yaml(self.root, ".ai/project.yaml")
        project["platforms"]["opencode"]["enabled"] = True
        self.write(".ai/project.yaml", core.canonical(project))
        self.settings["provider"] = "opencode"
        backlog = core.text(self.root, "BACKLOG.md")
        second = ("| EPIC-002 | Next | TBD | — | — | P1 | READY | EPIC-001 | PLANNED | — |\n")
        self.write("BACKLOG.md", backlog.replace("\n\n## Defect Queue", "\n" + second + "\n## Defect Queue"))
        for path in (self.task, self.plan):
            name = path.replace("active/", "planned/").replace("001", "002")
            self.write(name, core.text(self.root, path).replace("001", "002"))
        self.git("add", "-A")
        self.git("commit", "-qm", "Second prepared Epic")
        checks = [[sys.executable, "-c", "assert open('service.txt').read() == 'repaired'"]]
        self.settings["epics"]["EPIC-002"] = {
            "tasks": {"TASK-002": {"production": ["service.txt"], "supporting": [], "checks": checks}},
            "validation": checks, "fuzzing": checks, "acceptance": checks}
        result = self.deliver()
        completed = Path(result["observation"]["checkout"]) / "execution/completed"
        self.assertEqual(len(list(completed.glob("EPIC-*"))), 2)

    def test_unauthorized_edits_stop_without_acceptance(self):
        self.settings["provider"] = "claude"
        with patch.dict(os.environ, {"TEST_DRIFT": "1"}):
            result = self.deliver(1)
        self.assertIn("SPEC.md", result["observation"]["reason"])
        self.assertIn("IN PROGRESS", core.text(result["observation"]["checkout"], self.task))

    def test_preview_binds_approved_commands(self):
        token = self.plan_run()
        self.grant["validation"] = [["false"]]
        self.policy.write_text(json.dumps(self.settings))
        with self.assertRaisesRegex(core.ForgeError, "Stale delivery"):
            self.cli("run", "--policy", str(self.policy), "--bootstrap-confirmed", "--preview", token)

    def unprepared(self):
        for path in (self.plan, self.task):
            (self.root / path).unlink()
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace("ACTIVE", "PLANNED"))
        self.grant["planning"] = [self.grant.pop("tasks")["TASK-001"]]
        self.git("commit", "-qam", "Ready for planning")

    def test_continuous_prepares_new_epic_and_skips_blocked(self):
        self.unprepared()
        second = "| EPIC-002 | Next | TBD | — | — | P1 | READY | — | PLANNED | — |\n"
        third = "| EPIC-003 | Pending | TBD | — | — | P2 | READY | EPIC-001 | PLANNED | — |\n"
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace("\n\n## Defect Queue",
                    "\n" + second + third + "\n## Defect Queue"))
        self.git("commit", "-qam", "Independent Epic")
        self.settings.update(scope="continuous", epics={}, backlog=self.grant, max_sessions=20)
        with patch.dict(os.environ, {"TEST_BLOCK_PLANNING": "1"}):
            result = self.deliver(1)
        obs = result["observation"]
        self.assertIn("EPIC-001", obs["skipped"], obs.get("reason"))
        self.assertEqual(obs["completed"], ["EPIC-002"])
        self.assertIn("EPIC-003", [x["epic"] for x in obs["blocked"]])
        target = Path(obs["checkout"]) / "execution/completed/EPIC-002-delegated"
        self.assertIn("Plan Approval", core.text(target, "plan.md"))
        self.assertIn("TC-1", core.text(target, "tasks/TASK-001.md"))
        self.assertEqual(self.cli("status", root=Path(obs["checkout"]))["state"], "stopped")

    def test_draft_prefills_checks_but_never_invents_or_overwrites(self):
        cfg = core.load_yaml(self.root, ".ai/project.yaml")
        cfg["quality"]["task"]["focused_test_commands"] = ["pytest -q", "echo a && echo b"]
        self.write(".ai/project.yaml", core.canonical(cfg))
        args = ("draft", "--provider", "codex", "--decision-ref", "test", "--output", str(self.policy))
        result = self.cli(*args)
        task = result["draft"]["epics"]["EPIC-001"]["tasks"]["TASK-001"]
        self.assertEqual(task["checks"], [["pytest", "-q"]])
        self.assertEqual(task["production"], ["service.txt"])
        self.assertTrue(result["needs_review"])
        self.assertTrue(self.policy.exists())
        with self.assertRaises(FileExistsError):
            self.cli(*args)

    def test_policy_rejects_protected_paths(self):
        self.grant["tasks"]["TASK-001"]["production"] = [".ai/tools/forge.py"]
        with self.assertRaisesRegex(core.ForgeError, "protected"):
            self.plan_run()

    def test_controller_acknowledges_pause_then_stop_after_task(self):
        run = LiveRun(registry(self.root), {"shadow_only": False})
        with run:
            with self.assertRaisesRegex(core.ForgeError, "lease"):
                self.cli("recover", run.id, "--workers-stopped")
            self.assertEqual(self.cli("pause", run.id)["state"], "pausing")
            worker = threading.Thread(target=self.wake_run, args=(run.id,))
            worker.start()
            run.checkpoint("stage")
            worker.join(timeout=10)
            self.assertEqual(self.cli("status")["state"], "running")
            self.cli("stop", run.id, "--after", "task")
            run.checkpoint("review", "stage")
            run.checkpoint("task_done", "task")
            self.fail("deferred stop did not fire")
        self.assertEqual(run.status["observation"]["reason"], "Stopped after task")
        self.assertTrue(run.status["manual_writes_allowed"])

    def test_recover_lost_dispatcher_does_not_resume_or_accept(self):
        run = LiveRun(registry(self.root), {"shadow_only": False})
        run.__enter__()
        run.db.close()
        run.lease.close()
        result = self.cli("recover", run.id, "--workers-stopped")
        self.assertEqual(result["state"], "stopped")
        self.assertEqual(result["observation"]["reason"], "manual_recovery")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def wake_run(self, identity):
        for _ in range(50):
            if self.cli("status")["state"] == "paused":
                self.cli("resume", identity)
                return
            time.sleep(.1)
        self.cli("stop", identity)


class SessionProtocol(unittest.TestCase):
    def test_claude_rules_are_exact_per_role_and_explicit(self):
        cfg = {"model": "sonnet", "effort": "low"}
        self.assertNotIn("--allowedTools", sessions.command("claude", cfg, True))
        allowed = sessions.command("claude", cfg, False, [["python", "-B", "verify.py", "full"]])
        self.assertEqual(allowed[allowed.index("--allowedTools") + 1:], ["Bash(python -B verify.py full)"])
        self.assertNotIn("Edit", allowed[allowed.index("--tools") + 1])
        for value in ("*", "x y", "foo)", "$VAR", "x;pwd", "x&&pwd", "a,b"):
            with self.assertRaises(core.ForgeError):
                sessions.claude_check_rules([["python", value]])

    def test_limit_interrupts_a_cli_waiting_for_its_own_retry(self):
        script = ("import time; print('{\"type\":\"error\",\"message\":\"usage_limit_reached\"}', "
                  "flush=True); time.sleep(60)")
        with self.assertRaises(sessions.ProviderLimit):
            runtime.run([sys.executable, "-c", script], Path.cwd(), timeout=10,
                        observe_line=lambda line: sessions._early_limit("codex", line))
        sessions._early_limit("codex", b'{"type":"item.completed","text":"429 usage_limit_reached"}')

    def test_opencode_uses_fresh_session(self):
        data = {"type": "text", "sessionID": "ses_1", "part": {"text": '{"ok":true}'}}
        result = dict(exit_code=0, stdout=json.dumps(data), stderr="")
        self.assertEqual(sessions.decode("opencode", result), ("ses_1", {"ok": True}))
        result["stdout"] += "\n" + json.dumps(dict(data, sessionID="ses_2"))
        with self.assertRaises(core.ForgeError):
            sessions.decode("opencode", result)

    def test_typed_quota_error_and_normal_result(self):
        result = dict(exit_code=1, stderr="", stdout='{"is_error":true,"result":"rate_limit_error"}')
        with self.assertRaises(sessions.ProviderLimit):
            sessions.decode("claude", result)
        result = dict(exit_code=0, stderr="", stdout=json.dumps(dict(subtype="success", session_id="abc",
                      result=json.dumps({"summary": "tests fixed usage_limit_reached"}))))
        self.assertEqual(sessions.decode("claude", result)[0], "abc")
