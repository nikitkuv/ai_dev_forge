"""Campaign recovery/closure checks against temporary project records."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".ai/tools"))
from forge_core import ForgeError, conformance_errors
from forge_mutation import campaign_errors, dispatch_plan, mutation_metrics, mutation_plan, run_metrics


class CampaignTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="forge-campaign-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.registry = {"schema_version": 1, "next_id": "MUT-0002", "runs": ["MUT-0001"],
                         "next_campaign_id": "MTC-0002", "campaigns": ["MTC-0001"]}
        self.campaign = {
            "schema_version": 1, "id": "MTC-0001", "status": "awaiting_analysis",
            "objective": "audit", "policy": "audit_first",
            "budget": {"execution_seconds": 300, "consumed_execution_seconds": 50,
                       "analysis_candidates": 10, "consumed_analysis_candidates": 1,
                       "per_run_timeout_seconds": 60, "workers": 2, "maximum_verification_rounds": 2},
            "batches": [{"id": "B001", "status": "measured", "stale": False,
                         "run_ids": ["MUT-0001"], "current_run_ids": ["MUT-0001"],
                         "remaining_selection": []},
                        {"id": "B002", "status": "pending", "stale": False,
                         "run_ids": [], "current_run_ids": [], "remaining_selection": ["src/b.py"]}],
            "checkpoint": {"batch_id": "B001", "next_action": "analyze remaining candidates"}}
        self.run = {"id": "MUT-0001", "campaign": {"id": "MTC-0001", "batch_id": "B001", "purpose": "initial"},
                    "analysis": {"analyzed_candidates": 1, "remaining_candidates": 2,
                                 "analyzed_candidate_ids": ["m1"], "remaining_candidate_ids": ["m2", "m3"]}}

    def write(self, name, data):
        path = self.root / "quality/mutation-testing" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data), encoding="utf-8")

    def check(self):
        self.write("campaigns/MTC-0001.yaml", self.campaign)
        self.write("runs/MUT-0001.yaml", self.run)
        self.write("registry.yaml", self.registry)
        return campaign_errors(self.root, self.registry)

    def test_partial_analysis_survives_reload_with_second_batch_pending(self):
        self.assertEqual(self.check(), [])
        loaded = yaml.safe_load((self.root / "quality/mutation-testing/campaigns/MTC-0001.yaml").read_text())
        self.assertEqual(loaded["checkpoint"]["batch_id"], "B001")
        self.assertEqual(loaded["batches"][1]["id"], "B002")
        self.run["analysis"]["remaining_candidate_ids"].append("m1")
        self.assertIn("inconsistent candidate continuation ledger", " ".join(self.check()))

    def test_accepting_work_does_not_complete_pending_batches(self):
        self.campaign["status"] = "completed"
        self.campaign["closure"] = {"outcome": "analyzed", "completed_at": "2026-11-15",
                                    "evidence_refs": ["MUT-0001"]}
        self.assertIn("current closed batches", " ".join(self.check()))

    def test_explicit_residual_exceptions_are_distinct_from_full_completion(self):
        self.campaign["status"] = "completed"
        self.campaign["closure"] = {"outcome": "accepted_exceptions", "completed_at": "2026-11-15",
                                    "evidence_refs": ["MUT-0001"], "exceptions": ["B002 omitted"]}
        self.assertIn("explicit decision", " ".join(self.check()))
        self.campaign["closure"]["decision_ref"] = "user-decision-1"
        self.assertEqual(self.check(), [])

    def test_new_verification_run_links_to_same_batch_without_losing_next(self):
        self.campaign.update(status="verifying", policy="batch_then_fix", objective="hardening")
        self.registry.update(next_id="MUT-0003", runs=["MUT-0001", "MUT-0002"])
        verify = copy.deepcopy(self.run)
        verify.update(id="MUT-0002", analysis={})
        verify["campaign"].update(purpose="verification", predecessor_run_ids=["MUT-0001"])
        self.write("runs/MUT-0002.yaml", verify)
        self.campaign["batches"][0]["run_ids"].append("MUT-0002")
        self.campaign["batches"][0]["current_run_ids"] = ["MUT-0002"]
        self.assertEqual(self.check(), [])
        verify["campaign"]["batch_id"] = "B002"
        self.write("runs/MUT-0002.yaml", verify)
        self.assertIn("nonreciprocal", " ".join(self.check()))

    def test_stale_batch_prevents_ordinary_closure(self):
        self.campaign["batches"] = self.campaign["batches"][:1]
        self.campaign["batches"][0].update(status="closed", stale=True)
        self.campaign.update(status="completed", objective="metrics_only")
        self.campaign["closure"] = {"outcome": "metrics_collected", "completed_at": "2026-11-15",
                                    "evidence_refs": ["MUT-0001"]}
        self.assertIn("current closed batches", " ".join(self.check()))
        self.campaign["batches"][0]["stale"] = False
        self.assertEqual(self.check(), [])

    def test_budget_overrun_requires_pause(self):
        self.campaign["budget"]["consumed_execution_seconds"] = 301
        self.assertIn("exhausted budget", " ".join(self.check()))
        self.campaign["status"] = "paused"
        self.assertEqual(self.check(), [])

    def test_duplicate_and_dangling_campaigns_fail_without_changing_files(self):
        self.registry["campaigns"].extend(["MTC-0001", "MTC-0003"])
        errors = " ".join(self.check())
        self.assertIn("unique MTC", errors)
        self.assertIn("Missing mutation campaign", errors)
        self.assertIn("must exceed", errors)
        before = {p: p.read_bytes() for p in self.root.rglob("*.yaml")}
        campaign_errors(self.root, self.registry)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*.yaml")})

    def test_project_conformance_calls_campaign_validation(self):
        self.campaign["checkpoint"]["batch_id"] = "B099"
        self.check()
        self.assertIn("checkpoint references unknown batch", " ".join(conformance_errors(self.root, {})))

    def test_legacy_run_registry_needs_no_campaign(self):
        self.write("runs/MUT-0001.yaml", {"id": "MUT-0001", "analysis": {"remaining_candidates": 7}})
        self.assertEqual(campaign_errors(self.root, {"runs": ["MUT-0001"]}), [])

    def prepare_plan(self):
        tests = ["tests/test_ab.py"]
        self.campaign.update(schema_version=2, objective="hardening", findings=[],
                             tool=dict(backend="fixture", version="1", baseline_command="test",
                                       mutation_command="mutate"),
                             scope=dict(production_paths=["a.py", "b.py"], test_paths=tests,
                                        exclusions=[], dependency_inputs=["shared.py"]))
        for batch, path in zip(self.campaign["batches"], ["a.py", "b.py"]):
            batch["selection"] = dict(production_paths=[path], test_paths=tests, backend_selector=path)
        self.campaign["authorization"] = {"execution_ref": "user-plan-1",
                                          "plan_hash": mutation_plan(self.campaign)["plan_hash"]}

    def test_approval_covers_files_commands_order_and_limits_across_resume(self):
        self.prepare_plan()
        self.campaign["budget"]["consumed_execution_seconds"] += 5
        self.assertEqual(self.check(), [])
        for key, value in (("tool", {"version": "2"}), ("budget", {"workers": 3}),
                           ("scope", {"dependency_inputs": ["other.py"]}),
                           ("authorization", {"execution_ref": ""})):
            changed = copy.deepcopy(self.campaign)
            changed[key].update(value)
            with self.subTest(key=key), self.assertRaises(ForgeError):
                mutation_plan(changed, require_approval=True)
        self.campaign["batches"].reverse()
        self.assertIn("matching the current plan", " ".join(self.check()))

    def test_duplicate_mutation_selection_is_independent_of_test_selection_and_path_order(self):
        self.prepare_plan()
        first, second = (b["selection"] for b in self.campaign["batches"])
        self.campaign["scope"]["test_paths"].append("tests/extra.py")
        first.update(production_paths=["a.py", "b.py"], backend_selector={"operator": "eq"})
        second.update(production_paths=["b.py", "a.py"], test_paths=["tests/extra.py"],
                      backend_selector={"operator": "eq"}, exclusions=[])
        with self.assertRaisesRegex(ForgeError, "Duplicate mutation selection"):
            mutation_plan(self.campaign)
        second["backend_selector"] = {"operator": "lt"}
        self.campaign["authorization"]["plan_hash"] = mutation_plan(self.campaign)["plan_hash"]
        mutation_plan(self.campaign, require_approval=True)

    def prepare_closure(self, objective, outcome):
        self.prepare_plan()
        batch = self.campaign["batches"][0]
        batch["status"] = "closed"
        self.campaign["scope"]["production_paths"] = batch["selection"]["production_paths"]
        self.campaign.update(objective=objective, batches=[batch], status="completed",
                             closure=dict(outcome=outcome, evidence_refs=[self.run["id"]], completed_at="2026-11-30"))
        self.campaign["authorization"]["plan_hash"] = mutation_plan(self.campaign)["plan_hash"]
        self.run.update(baseline={"outcome": "passed"}, run={"outcome": "COMPLETED"},
                        results=dict(generated=1, killed=0, survived=1, no_coverage=0,
                                     timeout=0, invalid_or_error=0, candidates=["m1"]),
                        analysis={"status": "not_requested"})

    def test_unknown_coverage_preserves_known_candidates_for_all_objectives(self):
        original = copy.deepcopy(self.campaign)
        for objective, outcome in (("metrics_only", "metrics_collected"), ("audit", "analyzed"),
                                   ("hardening", "verified")):
            with self.subTest(objective=objective):
                self.campaign = copy.deepcopy(original)
                self.prepare_closure(objective, outcome)
                self.run["results"].update(no_coverage=None, no_coverage_reason="Cosmic Ray did not measure")
                if objective != "metrics_only":
                    self.run["analysis"].update(status="skipped_no_candidates", authorized=True)
                    self.assertIn("skipped despite", " ".join(self.check()))
                    self.run["analysis"].update(status="completed", analyzed_candidates=1,
                                                analyzed_candidate_ids=["m1"])
                self.assertEqual(self.check(), [])
                self.run["results"].update(killed=1, survived=0, candidates=[])
                if objective != "metrics_only":
                    self.run["analysis"] = dict(authorized=True, status="skipped_no_candidates")
                self.assertEqual(self.check(), [])

    def test_invalid_or_unexplained_counts(self):
        self.prepare_closure("metrics_only", "metrics_collected")
        for change in (dict(no_coverage=None), dict(no_coverage=None, no_coverage_reason=" "),
                       dict(no_coverage_reason="not measured"), dict(no_coverage=False),
                       dict(no_coverage=-1), dict(timeout=None), dict(generated=2), dict(killed=True)):
            with self.subTest(change=change), self.assertRaises(ForgeError):
                mutation_metrics([dict(self.run["results"], **change)])
        del self.run["results"]["no_coverage"]
        self.assertIn("Missing no_coverage", " ".join(self.check()))

    def test_ratios_pool_counts_and_propagate_unknowns(self):
        self.prepare_closure("metrics_only", "metrics_collected")
        first = self.run["results"]
        other = dict(generated=7, killed=3, survived=0, timeout=1, invalid_or_error=1, no_coverage=2)
        pooled = mutation_metrics([first, other])
        self.assertEqual((pooled["kill_rate"], pooled["survival_rate"], pooled["mutation_score"]),
                         (0.75, 0.25, 0.5))
        self.assertEqual((pooled["no_coverage_rate"], pooled["timeout_rate"], pooled["error_rate"]),
                         (0.25, 0.125, 0.125))
        first.update(no_coverage=None, no_coverage_reason="unavailable")
        pooled = mutation_metrics([first, other])
        self.assertEqual(pooled["kill_rate"], 0.75)
        for key in ("no_coverage", "mutation_score", "no_coverage_rate"):
            self.assertIsNone(pooled[key])
        empty = mutation_metrics([dict(first, generated=0, survived=0)])
        self.assertIsNone(empty["kill_rate"])
        self.assertIsNone(empty["timeout_rate"])
        self.run["tool"] = self.campaign["tool"]
        retry = dict(self.run, id="MUT-0002")
        with self.assertRaisesRegex(ForgeError, "distinct batches"):
            run_metrics([self.run, retry])

    def add_mapping(self):
        self.campaign["scope"]["pilot_required"] = len(self.campaign["batches"]) > 1
        for batch in self.campaign["batches"]:
            selection = batch["selection"]
            selection["test_mapping"] = {
                path: dict(test_paths=selection["test_paths"], evidence="caller and CI inventory")
                for path in selection["production_paths"]}
        self.campaign["authorization"]["plan_hash"] = mutation_plan(self.campaign)["plan_hash"]

    def test_mapping_and_pilot_before_dispatch(self):
        self.prepare_plan()
        self.add_mapping()
        self.campaign["status"] = "running"
        dispatch_plan(self.root, self.campaign, "B001")
        with self.assertRaisesRegex(ForgeError, "Pilot"):
            dispatch_plan(self.root, self.campaign, "B002")
        self.campaign["pilot_review"] = dict(run_id=self.run["id"], decision="proceed", evidence="controls OK")
        self.run["campaign"]["full_batch_selection"] = self.campaign["batches"][0]["selection"]
        self.run.update(tool=self.campaign["tool"], baseline={"outcome": "passed"}, run={"outcome": "BLOCKED"},
                        quality=dict(representative=True, selection_evidence="trace", classification_evidence="logs"),
                        results=dict(generated=1, killed=1, survived=0, no_coverage=0, timeout=0, invalid_or_error=0))
        self.write("runs/MUT-0001.yaml", self.run)
        with self.assertRaisesRegex(ForgeError, "completed current run"):
            dispatch_plan(self.root, self.campaign, "B002")
        self.run["run"]["outcome"] = "COMPLETED"
        self.write("runs/MUT-0001.yaml", self.run)
        dispatch_plan(self.root, self.campaign, "B002")
        self.campaign["budget"]["consumed_execution_seconds"] = 300
        with self.assertRaisesRegex(ForgeError, "exhausted"):
            dispatch_plan(self.root, self.campaign, "B002")
        mapping = self.campaign["batches"][0]["selection"]["test_mapping"]
        mapping["a.py"]["test_paths"] = ["outside.py"]
        with self.assertRaisesRegex(ForgeError, "test_mapping"):
            mutation_plan(self.campaign)
        mapping.clear()
        with self.assertRaisesRegex(ForgeError, "test_mapping"):
            mutation_plan(self.campaign)

    def test_representative_measurement_required_for_new_plans(self):
        self.prepare_closure("metrics_only", "metrics_collected")
        self.add_mapping()
        self.run["tool"] = self.campaign["tool"]
        self.run["campaign"]["full_batch_selection"] = self.campaign["batches"][0]["selection"]
        self.assertIn("representative", " ".join(self.check()))
        self.run["quality"] = dict(representative=False, selection_evidence="trace", classification_evidence="logs")
        self.assertIn("representative", " ".join(self.check()))
        self.run["quality"]["representative"] = True
        self.run["results"].update(generated=2, timeout=1)
        self.assertIn("limitations", " ".join(self.check()))
        self.run["quality"]["limitations"] = "One isolated timeout"
        self.assertEqual(self.check(), [])
        self.run["tool"] = dict(self.campaign["tool"], version="other")
        self.assertIn("differ from the approved plan", " ".join(self.check()))
        self.run["tool"] = self.campaign["tool"]
        self.run["campaign"]["full_batch_selection"] = None
        self.assertIn("full approved batch", " ".join(self.check()))

    def test_analysis_cannot_substitute_or_pad_candidate_ids(self):
        self.prepare_closure("audit", "analyzed")
        self.run["analysis"].update(status="completed", authorized=True, analyzed_candidates=2,
                                    analyzed_candidate_ids=["m1", "extra"])
        self.assertIn("unrecorded candidates", " ".join(self.check()))
        self.run["results"].update(generated=2, no_coverage=1, candidates=["m1", {"id": "extra"}])
        self.assertEqual(self.check(), [])
        self.run["results"]["candidates"] = ["m1", "m1"]
        self.assertIn("missing from", " ".join(self.check()))

    def test_new_audit_unknown_coverage_cli_and_classification(self):
        self.prepare_closure("audit", "analyzed")
        self.add_mapping()
        self.run["tool"] = self.campaign["tool"]
        self.run["campaign"]["full_batch_selection"] = self.campaign["batches"][0]["selection"]
        self.run["quality"] = dict(representative=True, selection_evidence="trace", classification_evidence="logs")
        self.run["results"].update(generated=5, killed=4, no_coverage=None, no_coverage_reason="not instrumented")
        self.run["analysis"].update(status="completed", authorized=True, analyzed_candidates=1,
                                    analyzed_candidate_ids=["m1"])
        self.assertIn("classified finding", " ".join(self.check()))
        self.run["analysis"]["findings"] = [dict(candidate_id="m1", classification="wrong_test_selection")]
        self.assertIn("corrected measurement", " ".join(self.check()))
        self.run["analysis"]["findings"] = [dict(candidate_id="m1", classification="likely_equivalent")]
        self.assertEqual(self.check(), [])
        output = subprocess.check_output([sys.executable, str(ROOT / ".ai/tools/forge.py"), "--root",
                                          str(self.root), "mutation-metrics",
                                          "quality/mutation-testing/runs/MUT-0001.yaml"])
        summary = json.loads(output)
        self.assertEqual(summary["kill_rate"], 0.8)
        self.assertIsNone(summary["no_coverage"])
        self.assertIsNone(summary["mutation_score"])

    def test_retries_cannot_inflate_current_measurements(self):
        self.prepare_closure("metrics_only", "metrics_collected")
        self.add_mapping()
        batch = self.campaign["batches"][0]
        self.run["tool"] = self.campaign["tool"]
        self.run["campaign"]["full_batch_selection"] = batch["selection"]
        self.run["quality"] = dict(representative=True, selection_evidence="trace", classification_evidence="logs")
        retry = dict(self.run, id="MUT-0002", campaign=dict(self.run["campaign"], purpose="retry",
                     predecessor_run_ids=[self.run["id"]]))
        self.registry.update(next_id="MUT-0003", runs=[self.run["id"], retry["id"]])
        self.write("runs/MUT-0002.yaml", retry)
        batch["run_ids"].append(retry["id"])
        batch["current_run_ids"].append(retry["id"])
        self.assertIn("disjoint split evidence", " ".join(self.check()))
        batch["current_run_ids"] = [retry["id"]]
        self.campaign["closure"]["evidence_refs"] = [retry["id"]]
        self.assertEqual(self.check(), [])

    def test_predecessors_cannot_cross_batches_or_point_forward(self):
        self.registry.update(next_id="MUT-0003", runs=["MUT-0001", "MUT-0002"])
        self.campaign["batches"][1]["run_ids"] = ["MUT-0002"]
        other = dict(self.run, id="MUT-0002", campaign=dict(self.run["campaign"], batch_id="B002",
                     purpose="retry", predecessor_run_ids=["MUT-0001"]))
        self.write("runs/MUT-0002.yaml", other)
        self.assertIn("MUT-0002: invalid predecessor", " ".join(self.check()))
        self.campaign["batches"][1]["run_ids"] = []
        self.campaign["batches"][0]["run_ids"].append("MUT-0002")
        other["campaign"]["batch_id"] = "B001"
        self.write("runs/MUT-0002.yaml", other)
        self.run["campaign"]["predecessor_run_ids"] = ["MUT-0002"]
        self.assertIn("MUT-0001: invalid predecessor", " ".join(self.check()))

    def test_malformed_registry_ids_report_errors_without_crashing(self):
        self.registry["runs"].extend([None, {"id": []}, "BAD"])
        self.check()
        self.assertIn("MUT identities", " ".join(conformance_errors(self.root, {})))

    def test_metrics_closure_requires_successful_current_measurements(self):
        self.prepare_closure("metrics_only", "metrics_collected")
        self.assertEqual(self.check(), [])
        self.run["baseline"]["outcome"] = "failed"
        self.assertIn("passing baseline", " ".join(self.check()))
        self.run["baseline"]["outcome"] = "passed"
        self.run["run"]["outcome"] = "BLOCKED"
        self.assertIn("completed current run", " ".join(self.check()))
        self.run["run"]["outcome"] = "COMPLETED"
        del self.run["results"]
        self.assertIn("normalized measurement counts", " ".join(self.check()))

    def test_audit_closure_checks_each_current_run_and_candidate_evidence(self):
        self.prepare_closure("audit", "analyzed")
        self.run["analysis"].update(status="partial", authorized=True, remaining_candidates=1,
                                    remaining_candidate_ids=["m1"])
        self.assertIn("complete analysis", " ".join(self.check()))
        self.run["analysis"].update(status="completed", remaining_candidates=0, remaining_candidate_ids=[],
                                    analyzed_candidates=1, analyzed_candidate_ids=["wrong-id"])
        self.assertIn("missing from the completed analysis", " ".join(self.check()))
        self.run["analysis"]["analyzed_candidate_ids"] = ["m1"]
        self.assertEqual(self.check(), [])
        retry = copy.deepcopy(self.run)
        retry.update(id="MUT-0002", run={"outcome": "BLOCKED"})
        retry["campaign"].update(purpose="retry", predecessor_run_ids=["MUT-0001"])
        self.write("runs/MUT-0002.yaml", retry)
        batch = self.campaign["batches"][0]
        self.registry.update(next_id="MUT-0003", runs=["MUT-0001", retry["id"]])
        batch["run_ids"].append(retry["id"])
        batch["current_run_ids"].append(retry["id"])
        self.assertIn("MUT-0002: closure requires", " ".join(self.check()))
        batch["current_run_ids"].remove(retry["id"])
        self.assertEqual(self.check(), [])
        self.run["analysis"] = {"status": "skipped_no_candidates", "authorized": True}
        self.assertIn("skipped despite recorded candidates", " ".join(self.check()))
        self.run["results"].update(survived=0, killed=1)
        self.assertIn("skipped despite recorded candidates", " ".join(self.check()))
        self.run["results"]["candidates"] = []
        self.assertEqual(self.check(), [])

    def test_fix_returns_to_verification_then_next_batch(self):
        self.prepare_plan()
        first, second = self.campaign["batches"]
        finding = dict(run_id=self.run["id"], candidate_id="m1", batch_id=first["id"],
                       classification="actionable_test_gap", disposition="fix_requested",
                       work_refs=["TASK-001"])
        self.campaign.update(status="waiting_for_fixes", findings=[finding])
        self.assertEqual(self.check(), [])
        verify = copy.deepcopy(self.run)
        verify.update(id="MUT-0002", analysis={"status": "skipped_no_candidates", "authorized": True},
                      results=dict(generated=1, killed=1, survived=0, no_coverage=0,
                                   timeout=0, invalid_or_error=0, candidates=[]),
                      run={"outcome": "COMPLETED"}, baseline={"outcome": "passed"})
        verify["campaign"].update(purpose="verification", predecessor_run_ids=[self.run["id"]],
                                  full_batch_selection=first["selection"])
        self.registry.update(next_id="MUT-0004", runs=[self.run["id"], verify["id"], "MUT-0003"])
        self.write("runs/MUT-0002.yaml", verify)
        first.update(status="closed", current_run_ids=[verify["id"]])
        first["run_ids"].append(verify["id"])
        self.campaign["checkpoint"]["batch_id"] = second["id"]
        self.campaign["status"] = "running"
        self.assertEqual(self.check(), [])
        second.update(status="closed", run_ids=["MUT-0003"], current_run_ids=["MUT-0003"], remaining_selection=[])
        self.write("runs/MUT-0003.yaml", dict(verify, id="MUT-0003", campaign=dict(self.run["campaign"], batch_id="B002")))
        self.campaign.update(status="completed", closure=dict(completed_at="2026-11-20", outcome="verified",
                                                             evidence_refs=["MUT-0002", "MUT-0003"]))
        self.assertIn("mapped verification", " ".join(self.check()))
        finding.update(disposition="verified", verification_mapping="Boundary assertion killed the mapped mutant",
                       verification_run_ids=[verify["id"]])
        self.assertEqual(self.check(), [])
        verify["campaign"]["full_batch_selection"] = {"backend_selector": "one mutant"}
        self.write("runs/MUT-0002.yaml", verify)
        self.assertIn("full-batch verification", " ".join(self.check()))

    def test_malformed_campaign_and_nested_fields_report_errors(self):
        self.campaign["budget"] = "not a mapping"
        self.assertIn("budget must be a mapping", " ".join(self.check()))
        self.write("campaigns/MTC-0001.yaml", ["not a record"])
        self.assertIn("Expected mapping", " ".join(campaign_errors(self.root, self.registry)))


if __name__ == "__main__":
    unittest.main()
