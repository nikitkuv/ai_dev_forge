"""Opt-in smoke test of one standard Epic with six fresh real model sessions."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from test_autonomy import AutonomyProject
import forge_core as core
import forge_delivery as delivery
import forge_lifecycle as life
from forge_autonomy_store import LiveRun


class Synthetic(AutonomyProject):
    def smoke(self, provider, model):
        cfg = core.load_yaml(self.root, ".ai/project.yaml")
        cfg["documentation_language"] = "en"
        cfg["quality"].update(profiles=["library_cli"], selection_rules=[
            "The complete approved suite is python -B verify.py full. The acceptance oracle is python -B verify.py accept.",
            "This single local function has no external interfaces, build, distribution or integration dependencies."])
        cfg["quality"]["task"]["focused_test_commands"] = ["python -B verify.py"]
        cfg["quality"]["epic"]["full_test_suite_commands"] = ["python -B verify.py full"]
        cfg["quality"]["epic"]["e2e_commands"] = ["python -B verify.py accept"]
        cfg["platforms"] = {key: {"enabled": key == provider} for key in cfg["platforms"]}
        cfg["models"][provider] = {tier: {"model": model, **(
            {"reasoning_effort": "low"} if provider == "codex" else {"effort": "low"} if provider == "claude" else {})}
            for tier in ("fast", "balanced", "strong")}
        self.write(".ai/project.yaml", core.canonical(cfg))
        self.write("AGENTS.md", """# Local integer classifier
The independent signed-integer oracle in verify.py is immutable. Use Python 3.13 without optimizations.
The approved local project needs no package, CI, extra services or distribution artifacts.
The complete gate list and applicability decisions are in the approved Epic plan and .ai/project.yaml.
Only the assigned role may perform its named task. The dispatcher alone writes canonical records.

## Command timeouts
Each listed Python command has an explicit 300 second budget. Run from the checkout root.
""")
        self.write("SPEC.md", "# FR-1\nFor each Python integer n, badge(n) returns the string 'red' for n < 0, "
                   "'amber' for zero, and 'green' for n > 0. No other inputs are in scope.\n")
        self.write("ARCHITECTURE.md", "# Design\nPure Python local library. Preserve badge(n). No dependencies.\n")
        self.write("badge.py", "def badge(n):\n    return 'amber'\n")
        self.write("verify.py", """from badge import badge
import random, sys
if not __debug__:
    raise SystemExit('verification requires normal Python mode')
cases = {0:'amber', 1:'green', -1:'red'}
if 'full' in sys.argv:
    cases.update({-99:'red', 200:'green'})
if 'fuzz' in sys.argv:
    rng = random.Random(17)
    for i in range(500):
        v = rng.randrange(1, 10**20)
        cases[v], cases[-v] = 'green', 'red'
if 'accept' in sys.argv:
    cases.update({10**100:'green', -(10**100):'red'})
for value, expected in cases.items():
    actual = badge(value)
    if type(actual) is not str or actual != expected:
        raise AssertionError((value, expected, actual))
print(len(cases), 'passed')
""")
        self.write(".gitignore", ".ai/local/\n__pycache__/\n")
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace("Example | TBD", "Badge | FR-1"))
        self.write(self.plan, core.text(self.root, self.plan) + """
## Epic Objective
Correct badge.py per SPEC.md FR-1. Only TASK-001. No contract or dependencies change.
## Epic Acceptance Criteria
All FR-1 cases, including huge integers, work. No unrelated changes.
## Requirement Coverage
FR-1 -> TASK-001 AC-1 and TC-1 -> ES-1. Critical path is badge(n).
## Quality Profiles and Risk Strategy
library_cli. Internal single-file Python 3.13 module on Windows. Public signature and return type unchanged.
No packaging, distribution, CLI, services, integration suite, dependencies or other supported runtimes.
The complete mandatory quality gates are listed below. No separate lint, type, build or documentation gates.
## Epic Verification Plan
### Planned Epic Scenarios
| Scenario | Requirement or risk | Cross-Task scenario | Expected observable result and source | Owning Tasks / case references | Check and execution gate |
| --- | --- | --- | --- | --- | --- |
| ES-1 | FR-1 | integers -99, -1, 0, 1, 200 | red, red, amber, green, green per FR-1 | TASK-001 TC-1 | python -B verify.py full at Validation |
| ES-2 | FR-1 | negative and positive 10**100 | red, green per FR-1 | TASK-001 TC-1 | python -B verify.py accept at Validation and Acceptance |
## Mandatory Quality Gates
Run the full suite and the independent end-to-end check at Validation. Repeat the end-to-end check at Acceptance.
All approved commands run from project root, Python 3.13, 300 seconds per command. No external or manual gates.
Zero exit with no mismatches is required. No warnings, skips or known exceptions are accepted.
## Epic Fuzzing Plan
- **Applicability:** applicable
Use python -B verify.py fuzz. Seed 17, 500 pairs of large signed inputs. Check sign invariants against FR-1.
Harness already present. Budget 300 seconds, no external targets. No artifacts required unless a crash occurs.
Any mismatch or exception fails. Both sign boundaries must conform exactly to FR-1.
""")
        template = core.text(self.root, ".ai/templates/TASK.md")
        head = life._with_frontmatter(template, dict(id="TASK-001", epic_id="EPIC-001",
            definition_status="approved", definition_approved_at=life._today(), created_at=life._today()))
        self.write(self.task, head.split("\n# ", 1)[0] + """
# TASK-001 — Correct sign classification
## Goal
Implement SPEC.md FR-1 in badge.py. See ARCHITECTURE.md and parent plan.
## Scope
Only badge.py. Pre-existing frozen oracle verify.py covers the full behavior. Do not edit checks.
## Affected Surface and Risk
One pure function. Risk of an incorrect zero boundary.
## Contract Sketch
No contract change. Preserve badge(n).
## Planned Change Map
| System part | Repository path and symbol or section | Action | Planned change and reason |
| --- | --- | --- | --- |
| library | badge.py | modify | Return the badge named by FR-1 |
## Delivery Track
standard
## Acceptance Criteria
AC-1 — correct label for every positive, zero and negative integer per FR-1.
## Verification Plan
- **Approach:** test-first with existing frozen regressions
- **Fuzzing impact:** changed sign boundary
- **Task fuzz smoke:** bounded cases in verify.py
### Planned Test Cases
TC-1 — AC-1, reuse python -B verify.py. Inputs -1, 0, 1 map to red, amber, green by FR-1.
Expected RED at positive and negative values. Run before and after the edit. No other Task gates.
## Review Focus
Correct labels and exact zero handling, especially big integers.
## Workflow State""" + template.split("## Workflow State", 1)[1])
        self.git("add", "-A")
        self.git("commit", "-qm", "Synthetic approved project")
        checks = ["python", "-B", "verify.py"]
        grant = {"tasks": {"TASK-001": {"production": ["badge.py"], "supporting": [], "checks": [checks]}},
                 "validation": [[*checks, "full"], [*checks, "accept"]], "fuzzing": [[*checks, "fuzz"]],
                 "acceptance": [[*checks, "accept"]]}
        policy = {"provider": provider, "decision_ref": "synthetic-only", "epics": {"EPIC-001": grant},
                  "claude_check_permissions": provider == "claude",
                  "timeout_seconds": 300, "max_sessions": 6,
                  "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
        with tempfile.TemporaryDirectory(prefix="forge-live-") as folder:
            policy_path = Path(folder) / "policy.json"
            policy_path.write_text(json.dumps(policy), encoding="utf-8")
            args = argparse.Namespace(policy=policy_path, operation="preview", bootstrap_confirmed=True)
            args.preview = delivery.delivery(self.root, args)["preview_token"]
            args.operation = "run"
            def progress(owner, operation, *pos, **kw):
                if operation == "session":
                    report = kw["result"]
                    print(report["role"], report["outcome"], flush=True)
                    if report["outcome"] not in ("IMPLEMENTED", "CLEAN", "PASSED"):
                        print(report["summary"], flush=True)
                return original(owner, operation, *pos, **kw)
            original = LiveRun.checkpoint
            with patch.object(LiveRun, "checkpoint", progress):
                result = delivery.delivery(self.root, args)
            obs = result["observation"]
            self.assertEqual(obs["reason"], "completed", obs["reason"])
            self.assertIn("EPIC-001", core.text(Path(obs["checkout"]), "BACKLOG-ARCHIVE.md"))
            self.assertEqual(obs["remaining"], 0)
            self.assertEqual(self.git("status", "--porcelain"), "")
            print(provider, "completed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("codex", "claude", "opencode"))
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    project = Synthetic()
    previous = Path.cwd()
    try:
        project.setUp()
        os.chdir(project.root)
        project.smoke(args.provider, args.model)
    finally:
        os.chdir(previous)
        project.doCleanups()
