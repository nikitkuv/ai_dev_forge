"""Behavior checks over isolated consumer projects. No model or network."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".ai/tools"))
import forge_adapters as adapters
import forge_context as context
import forge_core as core
import forge_eval
import forge_graph as graph
import forge_index as index
import forge_lifecycle as lifecycle
import forge_runtime as runtime
import test_python_tools as fixtures
from test_python_tools import Repository


class Navigation(Repository):
    def setUp(self):
        super().setUp()
        self.write("SPEC.md", "# Цель\n## FR-012 — Начисления\nОкруглять сумму\n## Пример\nДва\n## Пример\nТри\n")
        self.write("ARCHITECTURE.md", "# Billing\n## Округление\nFR-012 см. src/pricing.py\n")
        self.write("decisions/ADR-005-round.md", "---\nid: ADR-005\nstatus: ACCEPTED\n---\n# ADR-005\nFR-012\n")
        self.write("execution/active/EPIC-001-test/tasks/TASK-015.md",
                   "---\nid: TASK-015\nepic_id: EPIC-001\n---\nFR-012\nsrc/pricing.py tests/test_price.py TC-03\n"
                   + chr(96)*3 + "\nBUG-002\n" + chr(96)*3 + "\n")

    def test_query_pair_reconciles_once(self):
        from unittest.mock import patch
        with patch.object(index, "_plan", wraps=index._plan) as scan:
            report = index.query_observed(self.root, "FR-012", also="начисление", expand=True, limit=1)
        self.assertEqual(scan.call_count, 1)
        self.assertEqual(report["returned"], 2)
        self.assertEqual(report["answers"][0]["results"][0]["kind"], "SPEC")

    def test_owner_first_duplicates_and_remove(self):
        rows = index.query(self.root, "FR-012")["results"]
        self.assertEqual(rows[0]["id"], "FR-012")
        self.assertEqual(rows[0]["path"], "SPEC.md#L2")
        self.assertEqual(index.query(self.root, "Три")["results"][0]["path"], "SPEC.md#L6")
        self.assertNotIn("Два", core.section(self.root, "SPEC.md", line=6)["content"])
        self.assertNotIn("Пример", core.section(self.root, "SPEC.md", line=2)["content"])
        self.write("SPEC.md", "## FR-012 A\n## FR-012 B\n")
        self.assertIn("FR-012", graph.impact(self.root, "FR-012")["ambiguous"])
        self.write("SPEC.md", "## FR-013\n")
        self.assertEqual(graph.impact(self.root, "FR-012")["records"], [])
        self.assertEqual(index.query(self.root, "Три")["returned"], 0)

    def test_graph_paths_and_reverse_move(self):
        result = graph.impact(self.root, "FR-012", depth=2)
        related = {r["id"] for r in result["related"]}
        self.assertTrue({"ARCHITECTURE.md#L2", "ADR-005", "TASK-015", "src/pricing.py",
                         "tests/test_price.py", "TC-03", "EPIC-001"} <= related, related)
        self.assertNotIn("BUG-002", related)
        self.assertTrue(graph.impact(self.root, "FR-012", limit=1)["limit_reached"])
        (self.root / "execution/active").rename(self.root / "execution/completed")
        item = graph.impact(self.root, "tests/test_price.py")["related"][0]
        self.assertIn("completed", item["records"][0]["path"])
        self.write("execution/completed/EPIC-001-test/tasks/TASK-015.md", "---\nid: TASK-015\n---\n# Replaced")
        self.assertFalse(graph.impact(self.root, "tests/test_price.py")["related"])

    def test_synonyms_are_opt_in_and_explicit_docs_only(self):
        self.write("docs/one.md", "# Справка\nwidget\n")
        self.write("docs/secret.md", "# Unselected\nwidget\n")
        self.write(".ai/project.yaml", "navigation:\n  documents: [docs/one.md]\n  aliases: {accrual: [начисление]}\n")
        self.assertFalse(index.query(self.root, "начисление")["returned"])
        for term in ("accrual", "начисление"):
            self.assertEqual(index.query(self.root, term, expand=True)["results"][0]["id"], "FR-012")
        self.assertEqual(index.query(self.root, "widget")["returned"], 1)
        self.write(".ai/project.yaml", "navigation: {documents: [docs/../secret.md]}")
        result = index.query(self.root, "widget")
        self.assertEqual(result["freshness"]["status"], "incomplete")
        self.assertEqual(result["returned"], 0)

    def test_history_is_opt_in_and_does_not_store_commit_text(self):
        self.write("src/other.py", "def something(): pass")
        for args in (["init", "-q"], ["add", "src"], ["-c", "user.name=Tester", "-c", "user.email=t@example.org",
                     "commit", "-q", "-m", "FR-012 example subject"]):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)
        self.assertNotIn("src/other.py", str(graph.impact(self.root, "FR-012")))
        result = graph.impact(self.root, "fr-012", history=True)
        self.assertIn("src/other.py", str(result))
        self.assertNotIn("example subject", str(result))

    def test_architecture_and_reverse_imports(self):
        self.write("src/pricing.py", "def round_price(): pass")
        self.write("tests/check.py", "from pricing import round_price\nround_price()")
        self.write("src/ui.ts", "import { x } from './lib';")
        self.write("src/lib.ts", "export const x = 1")
        self.write(".ai/project.yaml", "navigation:\n  forbidden_imports: [{from: 'tests/*', to: 'src/*'}]")
        for args in (["init", "-q"], ["add", "src", "tests"]):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)
        result = context.architecture(self.root)
        self.assertEqual(result["checked_edges"], 2)
        symbol = graph.impact(self.root, "round_price", code=True)
        self.assertTrue({"defines", "call_candidate"} <= {r["relation"] for r in symbol["related"]})
        self.assertEqual(result["findings"][0]["target"], "src/pricing.py")
        related = graph.impact(self.root, "FR-012", 3, code=True)["related"]
        self.assertIn("tests/check.py", [r["id"] for r in related])


class Gates(Repository):
    seeded = fixtures.MutationTests.seeded
    write_task_with_state = fixtures.MutationTests.write_task_with_state

    def test_outcome_and_stale_apply(self):
        task = self.seeded(active=True, task_status="AWAITING USER ACCEPTANCE")
        original = core.text(self.root, task)
        for old, new in (("CLEAN", "FINDINGS"), ("passed", "FAILED"), ("passed", "null"),
                         ("CLEAN", "pending"), ("passed", "passed\n  revision: 6")):
            self.write(task, original.replace("outcome: " + old, "outcome: " + new))
            verdict = lifecycle.evidence_check(self.root, task)["acceptance_eligibility"]
            self.assertEqual(verdict["verdict"], "not_eligible")
            with self.assertRaises(core.ForgeError):
                lifecycle.accept_record(self.root, task, "user", "decision")
        self.write(task, original)
        token = lifecycle.accept_record(self.root, task, "user", "decision")["preview_token"]
        self.write("service.txt", "modified after preview")
        with self.assertRaises(core.ForgeError):
            lifecycle.accept_record(self.root, task, "user", "decision", apply_token=token)
        self.assertEqual(core.text(self.root, task), original)

    def test_fast_transition_and_standard_shortcut(self):
        task = self.seeded(active=True, task_status="IN PROGRESS")
        with self.assertRaises(core.ForgeError):
            lifecycle.transition_task(self.root, task, "AWAITING USER ACCEPTANCE")
        original = core.text(self.root, task).replace("delivery_track: standard", "delivery_track: fast")
        self.write(task, original)
        with self.assertRaises(core.ForgeError):
            lifecycle.transition_task(self.root, task, "AWAITING USER ACCEPTANCE")
        self.write(task, original.replace("testing:", "fast_assurance:\n  eligibility_revalidated: true"))
        self.assertIn("preview_token", lifecycle.transition_task(self.root, task, "AWAITING USER ACCEPTANCE"))

    def test_accepted_exception_needs_all_fields(self):
        task = self.seeded(active=True, task_status="AWAITING USER ACCEPTANCE")
        data = core.text(self.root, task).replace("outcome: passed", "outcome: PASSED WITH ACCEPTED EXCEPTIONS")
        self.write(task, data)
        with self.assertRaises(core.ForgeError):
            lifecycle.accept_record(self.root, task, "user", "decision")
        self.write(task, data.replace("testing:", "testing:\n  exception: {scope: cli, risk: missing runner, decision_ref: abc}"))
        self.assertIn("preview_token", lifecycle.accept_record(self.root, task, "user", "decision"))

    def test_task_stage_pagination_and_queue(self):
        task = self.seeded(active=True)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        self.write(task, core.text(self.root, task) + "\n## Goal\nGoal text\n## Review Summary\nsecret review\n")
        packet = context.packet(self.root, "TASK-001", role="implementer", budget=10)
        self.assertNotIn("secret review", packet["content"])
        self.assertEqual(packet["next_offset"], 10)
        rest = context.packet(self.root, "TASK-001", role="implementer", offset=10)
        self.assertTrue(rest["complete"])
        self.assertIn("Goal text", rest["content"])
        self.assertNotIn("secret review", rest["content"])
        self.assertEqual(context.queue(self.root)["action"], "resume")
        self.assertIn("task_start", str(context.queue(self.root)["tasks"]))
        with self.assertRaises(core.ForgeError):
            context.packet(self.root, "TASK-001", "testing", "implementer")

    def test_native_v2_and_explicit_planner_modes(self):
        config = self.consumer()
        config["platforms"]["opencode"]["format"] = "v2"
        self.write(".ai/project.yaml", core.canonical(config))
        outputs = adapters.preview(self.root)[1]
        review = core.frontmatter(outputs[".opencode/agents/reviewer.md"].decode())
        self.assertNotIn("permission", review)
        rules = {x["action"]: x["effect"] for x in review["permissions"]}
        for action in ("edit", "shell", "external_directory", "subagent"):
            self.assertEqual(rules[action], "deny")
        self.assertIn("reviewer", context.doctor(self.root)["opencode_expected"])
        self.write("brief.md", "One assignment")
        for mode in ("roadmap", "decompose", "replan", "detail"):
            filename = runtime.compose_role_prompt(self.root, "epic-planner", "brief.md", mode)
            data = core.text(self.root, filename)
            self.assertEqual("Produce a planning proposal" in data, mode == "detail")
            self.assertEqual(data.count("One assignment"), 1)


class Measurements(Repository):
    def test_codex_usage_and_privacy(self):
        events = [{"type": "item.completed", "item": {"type": "command_execution", "text": "private"}},
                  {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}},
                  {"type": "turn.completed", "usage": {"input_tokens": 55, "cached_input_tokens": 5, "output_tokens": 7}}]
        answer, usage = runtime.codex_events("\n".join(map(json.dumps, events)))
        self.assertEqual(answer, "done")
        self.assertEqual(usage["cached_input_tokens"], 5)
        with self.assertRaises(core.ForgeError):
            runtime.codex_events('{"type":"turn.failed"}')
        for _ in range(2):
            runtime.metrics_record(self.root, dict(track="standard", provider="codex", model="test",
                                                  operation_id="u1", stage="review", **usage))
        metrics = runtime.metrics(self.root)
        self.assertEqual(metrics["duplicate_operations_skipped"], 1)
        self.assertEqual(metrics["groups"]["standard:review"]["known_input_tokens"], 55)

    def test_zero_tests_and_first_error(self):
        packet = dict(schema_version=1, stage="task", inputs=["check.py"], checks=[
            dict(id="test", argv=[sys.executable, "check.py"], timeout_seconds=10)])
        self.write("check.py", "print('Ran 0 tests in 0s')")
        result = runtime.checks(self.root, packet, execute=True)
        self.assertFalse(result["passed"])
        self.write("check.py", "print('AssertionError: expected 3'); print('x'*5000); raise SystemExit(1)")
        result = runtime.checks(self.root, packet, execute=True)
        self.assertIn("expected 3", result["results"][0]["diagnostics"]["first_errors"][0])


    def test_paired_model_comparison_does_not_invent_cost(self):
        self.assertEqual(len(forge_eval.evaluate()["cases"]), 12)
        trial = dict(case="queue", revision="v1", variant="base", model="A", settings="low",
                     repeat=1, passed=True, critical_failure=False, evidence_ref="result-1", cost_usd=1)
        cheaper = dict(trial, model="B", cost_usd=0.5)
        key = "lowest_observed_cost_among_clean_variants"
        self.assertEqual(forge_eval.evaluate([trial, cheaper])[key]["model"], "B")
        for change in (dict(cost_usd=None), dict(critical_failure=True), dict(repeat=2), dict(passed=False)):
            self.assertIsNone(forge_eval.evaluate([trial, dict(cheaper, **change)])[key])
        with self.assertRaises(core.ForgeError):
            forge_eval.evaluate([trial, trial])

    def test_workflow_budgets_and_complete_phase_links(self):
        import re
        root = fixtures.ROOT
        for skill, cap in [("forge-run-task", 12000), ("forge-prepare-epic", 10500)]:
            folder = root / ".ai/framework/skills" / skill
            source = (folder/"SKILL.md").read_text(encoding="utf-8")
            self.assertLessEqual(len(source.encode()), cap)
            for name in re.findall(r"\]\((references/.*?\.md)\)", source):
                self.assertTrue((folder/name).is_file())
        planner = core.load_yaml(root, ".ai/framework/agents/epic-planner.yaml")
        self.assertLessEqual(len(planner["instructions"]), 2400)
        manifest = core.load_yaml(root, ".ai/framework/manifest.yaml")
        self.assertEqual({p.parent.name for p in (root/".ai/framework/skills").glob("*/SKILL.md")},
                         set(manifest["skills"]))
        self.assertIn("## " + manifest["framework"]["version"], core.text(root, "CHANGELOG.md"))

    def test_cache_counters_are_distinct(self):
        envelope = {"result": "ok", "total_cost_usd": 1.25, "usage": {
            "input_tokens": 10, "output_tokens": 3, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20}}
        result = dict(provider="claude", model="m", role="reviewer", effort="high", stdout=json.dumps(envelope))
        runtime.record_observation(self.root, {"id": "TASK-001"}, "role", result)
        entries = runtime.metrics(self.root)["by_task_stage_provider_route_model_effort"]
        totals = next(iter(entries.values()))["totals"]
        self.assertEqual(totals["input_tokens"], 10)
        self.assertEqual(totals["cached_input_tokens"], 100)
        self.assertEqual(totals["cache_write_tokens"], 20)
        self.assertEqual(totals["cost_usd"], 1.25)


class Planning(Repository):
    seeded = fixtures.MutationTests.seeded
    write_task_with_state = fixtures.MutationTests.write_task_with_state

    def test_pending_dependencies_and_stable_order(self):
        task = self.seeded(active=True)
        other = self.write_task_with_state(task.replace("TASK-001", "TASK-002"), "TASK-002", "TODO")
        plan = "execution/active/EPIC-001-example/plan.md"
        self.write(plan, core.text(self.root, plan) +
                   "\n## Ordered Task Sequence\n| Order | Task | Depends on |\n| --- | --- | --- |\n"
                   "| 1 | TASK-002 | — |\n| 2 | TASK-001 | TASK-002 |\n")
        report = context.queue(self.root)
        self.assertEqual(report["next_task"]["id"], "TASK-002")
        with self.assertRaisesRegex(core.ForgeError, "dependencies"):
            lifecycle.transition_task(self.root, task, "IN PROGRESS")
        self.assertIn("preview_token", lifecycle.transition_task(self.root, other, "IN PROGRESS"))

    def test_cycle_is_not_a_start_candidate(self):
        self.seeded()
        self.assertEqual(context.queue(self.root)["action"], "request_epic_start")
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace("READY | —", "READY | EPIC-001"))
        report = context.queue(self.root)
        self.assertIn("cycle", str(report["errors"]))
        self.assertEqual(report["action"], "inspect_errors")
