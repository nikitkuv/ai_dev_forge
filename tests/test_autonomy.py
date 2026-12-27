"""Shadow-only autonomous development pilot in disposable Git consumers."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

import test_python_tools as fixtures
from test_python_tools import Repository

import forge
import forge_core as core
import forge_lifecycle as lifecycle
import forge_runtime as runtime
from forge_autonomy import preview
from forge_autonomy_store import registry


class AutonomyProject(Repository):
    seeded = fixtures.MutationTests.seeded
    write_task_with_state = fixtures.MutationTests.write_task_with_state

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                               "-c", "core.autocrlf=false", *args], cwd=self.root, text=True,
                              capture_output=True, check=True).stdout.strip()

    def setUp(self):
        super().setUp()
        state = self.enterContext(tempfile.TemporaryDirectory(prefix="forge-state-"))
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": state, "XDG_STATE_HOME": state}))
        self.task = self.seeded(active=True)
        self.plan = "execution/active/EPIC-001-example/plan.md"
        self.write(self.plan, core.text(self.root, self.plan) + "\n## Ordered Task Sequence\n\n"
                   "| Order | Task | Depends on |\n| --- | --- | --- |\n| 1 | TASK-001 | — |\n")
        self.write("SPEC.md", "# Requirements\n")
        self.write("ARCHITECTURE.md", "# Design\n")
        self.write(".ai/framework.lock", "version: 1\n")
        self.write(".gitignore", ".ai/local/\n")
        self.git("init", "-q", "-b", "feature")
        self.git("add", "-A")
        self.git("commit", "-qm", "Initial")

    def cli(self, *args, root=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(forge.main(["--root", str(root or self.root), "autonomy", *args]), 0)
        return json.loads(output.getvalue())

    def start(self, token=None):
        return self.cli("start", "--shadow", "--bootstrap-confirmed",
                        "--preview", token or self.cli("preview")["preview_token"])["run_id"]

    def stage(self, status, gate):
        self.write_task_with_state(self.task, "TASK-001", status)
        self.write(self.task, core.text(self.root, self.task).replace("current_gate: task_start",
                                                                       f"current_gate: {gate}"))


class Shadow(AutonomyProject):
    def test_idle_preview_and_interactive_bootstrap(self):
        self.assertEqual(self.cli("status")["state"], "idle")
        report = self.cli("preview", "--from", "current", "--scope", "single_epic")
        self.assertEqual(report["next_step"], "task_start")
        self.assertEqual(report["grants"], [])
        self.assertFalse(registry(self.root).exists())
        (self.root / ".ai/framework.lock").unlink()
        with self.assertRaisesRegex(core.ForgeError, "interactive Bootstrap"):
            self.cli("preview")
        self.assertFalse(registry(self.root).exists())

    def test_stale_preview_and_uncommitted_work(self):
        self.write("draft.txt", "a")
        token = self.cli("preview")["preview_token"]
        self.write("draft.txt", "b")
        with self.assertRaisesRegex(core.ForgeError, "Stale"):
            self.start(token)
        self.assertEqual(self.cli("status")["state"], "idle")
        self.stage("IN PROGRESS", "implementation")
        self.git("add", self.task)
        self.write("service.txt", "work in progress")
        before = self.git("status", "--porcelain")
        run = self.start()
        self.assertEqual(self.cli("status")["observation"]["gate"], "implementation")
        self.cli("stop", run)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(core.text(self.root, "service.txt"), "work in progress")

    def test_handoff_survives_cleanup_and_another_worktree(self):
        run = self.start()
        store = registry(self.root)
        self.assertTrue(store.exists())
        self.assertFalse(store.is_relative_to(self.root))
        self.assertFalse((self.root / ".ai/local").exists())
        self.write(".ai/local/scratch/EPIC-001/example", "scratch")
        token = runtime.local_cleanup(self.root, keep_days=0, epic_id="EPIC-001")["preview_token"]
        runtime.local_cleanup(self.root, keep_days=0, epic_id="EPIC-001", apply_token=token)
        other = Path(self.enterContext(tempfile.TemporaryDirectory())) / "other"
        self.git("worktree", "add", "-q", "-b", "second", str(other))
        self.assertEqual(self.cli("status", root=other)["run_id"], run)
        with self.assertRaisesRegex(core.ForgeError, "original worktree"):
            self.cli("observe", run, root=other)
        with self.assertRaisesRegex(core.ForgeError, "already open"):
            self.start()
        self.cli("pause", run)
        with self.assertRaisesRegex(core.ForgeError, "observing"):
            self.cli("observe", run)
        self.assertEqual(self.cli("resume", run)["state"], "observing")
        self.cli("pause", run)
        self.assertEqual(self.cli("stop", run)["state"], "stopped")
        with self.assertRaisesRegex(core.ForgeError, "open shadow"):
            self.cli("resume", run)
        history = self.cli("history", run)["events"]
        self.assertEqual([e["operation"] for e in history], ["start", "pause", "resume", "pause", "stop"])
        self.assertTrue(all(e["mode"] == "interactive" and e["manual_writes_allowed"] for e in history))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_review_and_acceptance_recheck_production(self):
        self.stage("IN TESTING", "testing")
        run = self.start()
        self.assertEqual(self.cli("status")["observation"]["next_step"], "testing")
        self.stage("AWAITING USER ACCEPTANCE", "user_acceptance")
        self.assertEqual(self.cli("observe", run)["observation"]["next_step"], "user_acceptance")
        self.write("service.txt", "different")
        self.assertEqual(self.cli("observe", run)["observation"]["next_step"], "review")
        self.assertIn("status: AWAITING USER ACCEPTANCE", core.text(self.root, self.task))

    def test_repair_cycle_survives_pause_and_replan(self):
        run = self.start()

        def failure(attempt, scenario):
            return self.cli("observe", run, "--issue", "EXPORT", "--attempt", attempt,
                            "--failed", scenario)["repair"]

        self.assertEqual(failure("1", "A")["recommendation"], "investigator")
        with self.assertRaisesRegex(core.ForgeError, "Duplicate"):
            failure("1", "A")
        self.cli("pause", run)
        self.cli("resume", run)
        self.assertEqual(failure("2", "B")["recommendation"], "solution-architect")
        self.stage("DONE", "done")
        self.write(self.plan, core.text(self.root, self.plan) + "| 2 | TASK-002 | TASK-001 |\n")
        self.write_task_with_state(self.task.replace("001.md", "002.md"), "TASK-002", "TODO")
        blocked = failure("3", "A")
        self.assertTrue(blocked["cycle"])
        self.assertEqual(blocked["recommendation"], "block")
        self.assertEqual(self.cli("status")["observation"]["task"], "TASK-002")
        with self.assertRaisesRegex(core.ForgeError, "exhausted"):
            failure("4", "A")

    def test_epic_gates_and_inconsistent_inventory(self):
        self.stage("DONE", "done")
        self.assertEqual(preview(self.root)["next_step"], "epic_validation")
        original = core.text(self.root, "BACKLOG.md")
        for status, gate in (("VALIDATING", "epic_validation"), ("FUZZING", "fuzzing"),
                             ("AWAITING EPIC ACCEPTANCE", "epic_acceptance")):
            self.write("BACKLOG.md", original.replace("ACTIVE", status))
            self.assertEqual(preview(self.root)["gate"], gate)
        (self.root / self.task).unlink()
        with self.assertRaisesRegex(core.ForgeError, "missing"):
            preview(self.root)

    def test_prevent_registry_inside_project(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root), "XDG_STATE_HOME": str(self.root)}):
            with self.assertRaisesRegex(core.ForgeError, "outside"):
                self.cli("status")

    def test_prepared_epic_observed_across_real_cli_processes(self):
        (self.root / "execution/active").rename(self.root / "execution/planned")
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace("ACTIVE", "PLANNED"))

        def invoke(*args):
            result = subprocess.run([sys.executable, ".ai/tools/forge.py", "autonomy", *args],
                                    cwd=self.root, encoding="utf-8", capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        report = invoke("preview")
        self.assertEqual(report["gate"], "epic_start")
        run = invoke("start", "--shadow", "--bootstrap-confirmed", "--preview", report["preview_token"])
        self.assertEqual(invoke("status")["run_id"], run["run_id"])
        self.assertEqual(invoke("stop", run["run_id"])["state"], "stopped")
        self.assertIn("PLANNED", core.text(self.root, "BACKLOG.md"))

    def test_manual_epic_completion_ends_shadow_without_starting_next(self):
        self.stage("DONE", "done")
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace("ACTIVE", "AWAITING EPIC ACCEPTANCE"))
        run = self.start()
        token = lifecycle.epic_complete(self.root, "EPIC-001")["preview_token"]
        lifecycle.epic_complete(self.root, "EPIC-001", apply_token=token)
        observation = self.cli("observe", run)
        self.assertEqual(observation["state"], "stopped")
        self.assertEqual(observation["observation"]["gate"], "completed")

    def test_blocked_task_cannot_be_skipped(self):
        self.write(self.task, core.text(self.root, self.task).replace("status: TODO", "status: TODO\nblocked_by: [D-05]"))
        self.write(self.plan, core.text(self.root, self.plan) + "| 2 | TASK-002 | — |\n")
        self.write_task_with_state(self.task.replace("001.md", "002.md"), "TASK-002", "TODO")
        with self.assertRaisesRegex(core.ForgeError, "plan order"):
            self.cli("preview")

    def test_limit_stops_whole_run_even_when_project_is_mid_edit(self):
        run = self.start()
        self.write(self.task, "unfinished edits")
        result = self.cli("limit", run, "--provider", "claude", "--kind", "subscription")
        self.assertEqual(result["state"], "stopped")
        self.assertEqual(result["quota"], {"provider": "claude", "kind": "subscription"})
        self.assertEqual(result["observation"]["task"], "TASK-001")
        self.assertEqual(result, self.cli("status"))
        with self.assertRaisesRegex(core.ForgeError, "open shadow"):
            self.cli("resume", run)
        with self.assertRaisesRegex(core.ForgeError, "open shadow"):
            self.cli("observe", run)
        self.assertEqual(core.text(self.root, self.task), "unfinished edits")
        self.assertEqual([e["operation"] for e in self.cli("history", run)["events"]], ["start", "limit"])
        self.stage("IN PROGRESS", "implementation")
        self.assertNotEqual(run, self.start())
