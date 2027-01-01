"""Behavior tests using isolated consumer projects; no external model calls."""
import contextlib
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".ai/tools"))
import forge
import forge_adapters as adapters
import forge_core as core
import forge_index as index
import forge_lifecycle as lifecycle
import forge_runtime as runtime

forge_index_sqlite = index.sqlite3  # patched in the FTS5-unavailability test


class Repository(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="forge-python-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def write(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def consumer(self, opencode=True):
        shutil.copytree(ROOT / ".ai", self.root / ".ai", ignore=shutil.ignore_patterns("local", "__pycache__"))
        config = core.load_yaml(self.root, ".ai/templates/project.yaml")
        config["role_execution"]["mode"] = "native_subagents"
        config["platforms"]["opencode"]["enabled"] = opencode
        for tier in ("strong", "balanced", "fast"):
            config["models"]["opencode"][tier]["model"] = "example/" + tier
        self.write(".ai/project.yaml", core.canonical(config))
        return config


class CoreTests(Repository):
    def test_shared_router_has_explicit_context_budget(self):
        # A byte budget catches long-line prompt growth that a 150-line limit misses.
        router = (ROOT / ".ai/templates/adapters/codex/AGENTS.md").read_bytes()
        self.assertLessEqual(len(router), 9500)

    def test_duplicate_yaml_and_unsafe_tags_fail(self):
        for source in ("id: one\nid: two", "a: !!python/object/apply:os.system ['exit']"):
            with self.assertRaises(core.ForgeError):
                core.yaml_value(source)

    def test_fingerprint_order_unicode_deletion_addition_and_renaming(self):
        self.write("файл.txt", "α\n")
        first = core.snapshot(self.root, ["файл.txt", "missing.txt"])
        self.assertEqual(first, core.snapshot(self.root, ["missing.txt", "файл.txt", "файл.txt"]))
        self.write("missing.txt", "")
        self.assertNotEqual(first["fingerprint"], core.snapshot(self.root, ["файл.txt", "missing.txt"])["fingerprint"])
        (self.root / "файл.txt").rename(self.root / "new.txt")
        self.assertNotEqual(first["fingerprint"], core.snapshot(self.root, ["new.txt", "missing.txt"])["fingerprint"])

    def test_fingerprint_refuses_directory_escape_and_empty_scope(self):
        for paths in ([], ["."], ["../outside"]):
            with self.assertRaises(core.ForgeError):
                core.snapshot(self.root, paths)

    def test_symlink_never_follows_outside_scope(self):
        try:
            (self.root / "linked").symlink_to(ROOT / "README.md")
        except OSError:
            self.skipTest("OS does not permit creating symlinks")
        with self.assertRaises(core.ForgeError):
            core.snapshot(self.root, ["linked"])

    def test_sections_ignore_fences_preserve_nested_and_duplicate_headings(self):
        self.write("task.md", "# Task\n## Scope\nfirst\n```md\n## Fake\n```\n### Detail\nx\n## Other\ny\n## Scope\nsecond\n")
        headings = core.section(self.root, "task.md")["sections"]
        self.assertNotIn("Fake", [h["heading"] for h in headings])
        result = core.section(self.root, "task.md", "Scope")
        self.assertEqual(result["matches"], 2)
        self.assertIn("### Detail", result["content"])
        self.assertNotIn("## Other", result["content"])
        page = core.section(self.root, "task.md", "Scope", limit=10)
        self.assertFalse(page["complete"])
        self.assertEqual(page["next_offset"], 10)
        with self.assertRaises(core.ForgeError):
            core.section(self.root, "task.md", "missing")

    def test_metadata_inventory_does_not_return_task_bodies(self):
        self.write("execution/planned/EPIC-001/tasks/TASK-001.md", "---\nid: TASK-001\nstatus: TODO\n---\n" + "large implementation plan\n" * 500)
        self.write("execution/completed/EPIC-002/tasks/TASK-002.md", "---\nid: TASK-002\nstatus: DONE\n---\n")
        records, errors = core.inventory(self.root)
        self.assertEqual(len(records), 1)
        self.assertFalse(errors)
        self.assertNotIn("large implementation", core.canonical(records))
        self.assertEqual(len(core.inventory(self.root, True)[0]), 2)

    def test_malformed_record_is_visible_not_silently_skipped(self):
        self.write("investigations/INV-0001.md", "no frontmatter")
        self.assertIn("Missing YAML", core.inventory(self.root)[1][0])

    def test_context_pages_detect_inventory_changes(self):
        for n in range(3):
            self.write(f"investigations/INV-{n:04d}.md", f"---\nid: INV-{n:04d}\noutcome: unresolved\n---\n")
        first = core.context(self.root, limit=1)
        second = core.context(self.root, offset=1, limit=1)
        self.assertEqual(first["inventory_fingerprint"], second["inventory_fingerprint"])
        self.assertEqual(first["next_offset"], 1)
        self.write("investigations/INV-0000.md", "---\nid: INV-0000\noutcome: no_action\n---\n")
        self.assertNotEqual(first["inventory_fingerprint"], core.context(self.root)["inventory_fingerprint"])

    def test_git_status_preserves_unicode_and_spaces(self):
        subprocess.run(["git", "init", "--quiet"], cwd=self.root, check=True, capture_output=True)
        self.write("unicode имя with spaces.txt", "data")
        status = core.git_status(self.root)
        self.assertTrue(status["available"])
        self.assertEqual(status["changes"], [{"status": "??", "path": "unicode имя with spaces.txt"}])

    def test_named_task_cli_limits_context_and_reports_ambiguity(self):
        subprocess.run(["git", "init", "--quiet"], cwd=self.root, check=True)
        task = "execution/active/EPIC-001-one/tasks/TASK-042-fix.md"
        body = ("---\ndocument_type: task\nid: TASK-042\nepic_id: EPIC-001\nstatus: TODO\n"
                "blocked_by: [TASK-041]\nknowledge_refs: [{ref: 'INV-0001#RF-01'}]\n---\n"
                "## Goal\nRepair\n## Acceptance Criteria\nPass on retry.\n## Test Summary\nLarge report omitted.\n")
        self.write(task, body)
        self.write("execution/active/EPIC-001-one/plan.md",
                   "---\ndocument_type: epic_plan\nepic_id: EPIC-001\n---\n## Ordered Task Sequence\n"
                   "| Order | Task | Depends on |\n| --- | --- | --- |\n| 2 | `TASK-042` | TASK-041 |\n")
        self.write("BACKLOG.md", "## Epic Roadmap\n| ID | Priority | Readiness | Status | Dependencies | Blocked by |\n"
                   "| --- | --- | --- | --- | --- | --- |\n| EPIC-001 | P0 | READY | ACTIVE | — | — |\n")
        self.write("investigations/INV-0002.md", "---\nid: INV-0002\nsubject: unrelated history\n---\n")
        args = ["--root", str(self.root), "context", "--task", "TASK-042"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(forge.main(args), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["task"]["path"], task)
        self.assertEqual(result["task_order"][0]["Depends on"], "TASK-041")
        self.assertEqual(result["epic_rows"][0]["Status"], "ACTIVE")
        self.assertEqual(result["knowledge_refs"][0]["ref"], "INV-0001#RF-01")
        self.assertEqual(result["git"]["other_change_count"], 1)
        self.assertIn("Pass on retry.", out.getvalue())
        for unrelated in ("INV-0002", "Large report omitted", "next_offset"):
            self.assertNotIn(unrelated, out.getvalue())
        with self.assertRaisesRegex(core.ForgeError, "paginated"):
            forge.main(args + ["--offset", "0"])
        self.assertTrue(core.task_context(self.root, "TASK-404")["errors"])
        archived = task.replace("/active/", "/completed/")
        self.write(archived, body)
        ambiguous = core.task_context(self.root, "TASK-042", include_completed=True)
        self.assertEqual(set(ambiguous["candidates"]), {task, archived})
        self.assertTrue(ambiguous["errors"])

    def test_source_validation_and_actual_task_states(self):
        self.consumer(False)
        self.assertTrue(core.validate(self.root)["passed"])
        self.write("BACKLOG.md", "## Epic Roadmap\n| ID | Priority | Readiness | Status | Dependencies | Blocked by |\n| --- | --- | --- | --- | --- | --- |\n| EPIC-001 | P0 | READY | PLANNED | — | — |\n")
        self.write("execution/planned/EPIC-001-example/plan.md", "---\ndocument_type: epic_plan\nepic_id: EPIC-001\ndocument_status: approved\n---\n")
        task_path = "execution/planned/EPIC-001-example/tasks/TASK-001.md"
        task = "---\ndocument_type: task\nid: TASK-001\nepic_id: EPIC-001\ndefinition_status: approved\nstatus: TODO\n---\n"
        self.write(task_path, task)
        self.assertTrue(core.validate(self.root, True)["passed"])
        self.write(task_path, task.replace("TODO", "IN PROGRESS"))
        self.assertFalse(core.validate(self.root, True)["passed"])

    def test_cli_json_failure_and_invalid_pagination(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = forge.main(["--root", str(ROOT), "validate"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(output.getvalue())["passed"])
        with self.assertRaises(core.ForgeError):
            forge.main(["--root", str(self.root), "context", "--limit", "0"])


class AdapterTests(Repository):
    def test_all_platforms_roundtrip_quotes_permissions_and_idempotence(self):
        self.consumer()
        source = self.root / ".ai/framework/agents/reviewer.yaml"
        agent = core.load_yaml(self.root, source)
        agent["description"] = 'A "quote" and \\ slash: тест'
        agent["instructions"] += '\nLiteral """ and \\ backslash.'
        source.write_text(core.canonical(agent), encoding="utf-8")
        self.write(".codex/config.toml", "user setting")
        self.write(".opencode/agents/custom.md", "user agent")
        preview = adapters.preview(self.root)[0]
        self.assertFalse(preview["collisions"])
        adapters.apply(self.root, preview["preview_token"])
        import tomllib
        emitted = tomllib.loads(core.text(self.root, ".codex/agents/reviewer.toml"))
        self.assertEqual(emitted["description"], agent["description"])
        self.assertEqual(emitted["developer_instructions"], agent["instructions"])
        self.assertEqual(core.frontmatter(core.text(self.root, ".claude/agents/reviewer.md"))["effort"], "high")
        self.assertEqual(core.frontmatter(core.text(self.root, ".claude/agents/reviewer.md"))["tools"], ", ".join(agent["claude_tools"]))
        router = core.text(self.root, "AGENTS.md")
        self.assertIn("## Command timeouts", router)
        self.assertIn("poll the same job", router)
        for identity in core.load_yaml(self.root, ".ai/framework/manifest.yaml")["subagents"]:
            if "Bash" in core.load_yaml(self.root, f".ai/framework/agents/{identity}.yaml")["claude_tools"]:
                for platform, extension in (("codex", "toml"), ("claude", "md"), ("opencode", "md")):
                    emitted_role = core.text(self.root, f".{platform}/agents/{identity}.{extension}")
                    self.assertIn("AGENTS.md#command-timeouts", emitted_role)
                    self.assertIn("Even a configured timeout never authorizes stopping", emitted_role)
            permissions = core.frontmatter(core.text(self.root, f".opencode/agents/{identity}.md"))["permission"]
            self.assertEqual(permissions["edit"], "allow" if identity == "implementer" else "deny")
            self.assertEqual(permissions["task"], "deny")
        self.assertEqual(core.text(self.root, ".codex/config.toml"), "user setting")
        self.assertEqual(core.text(self.root, ".opencode/agents/custom.md"), "user agent")
        self.assertEqual(adapters.preview(self.root)[0]["changes"], [])
        self.assertEqual(adapters.apply(self.root, adapters.preview(self.root)[0]["preview_token"])["applied"], [])

    def test_collision_and_stale_preview_never_overwrite(self):
        self.consumer(False)
        self.write("AGENTS.md", "manual content")
        preview = adapters.preview(self.root)[0]
        with self.assertRaisesRegex(core.ForgeError, "Unapproved"):
            adapters.apply(self.root, preview["preview_token"])
        self.assertEqual(core.text(self.root, "AGENTS.md"), "manual content")
        self.write("AGENTS.md", "new content")
        with self.assertRaisesRegex(core.ForgeError, "Stale"):
            adapters.apply(self.root, preview["preview_token"], ["AGENTS.md"])

    def test_source_change_invalidates_preview(self):
        self.consumer(False)
        preview = adapters.preview(self.root)[0]
        self.write(".ai/custom/router-shared.md", "New project rule")
        with self.assertRaisesRegex(core.ForgeError, "Stale"):
            adapters.apply(self.root, preview["preview_token"])

    def test_write_failure_rolls_back_and_recovery_clears_journal(self):
        self.consumer(False)
        before = adapters.preview(self.root)[0]
        original = adapters._replace
        count = 0
        def fail_second(path, data):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError("injected disk failure")
            original(path, data)
        with patch.object(adapters, "_replace", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "injected"):
                adapters.apply(self.root, before["preview_token"])
        self.assertFalse((self.root / "AGENTS.md").exists())
        self.assertFalse((self.root / ".ai/framework.lock").exists())
        self.assertTrue((self.root / ".ai/local/adapter-transaction/journal.json").exists())
        adapters.recover(self.root)
        self.assertFalse((self.root / ".ai/local/adapter-transaction").exists())

    def test_invalid_enabled_model_blocks_all_output(self):
        config = self.consumer()
        config["models"]["opencode"]["fast"]["model"] = None
        self.write(".ai/project.yaml", core.canonical(config))
        with self.assertRaises(core.ForgeError):
            adapters.preview(self.root)
        self.assertFalse((self.root / "AGENTS.md").exists())

    def test_skill_resources_and_unrelated_lock_fields_survive(self):
        self.consumer(False)
        self.write(".ai/framework/skills/forge-run-task/references/example.md", "detail")
        self.write(".ai/framework.lock", '{"project_field": "preserve"}')
        preview = adapters.preview(self.root)[0]
        adapters.apply(self.root, preview["preview_token"])
        self.assertEqual(core.text(self.root, ".agents/skills/forge-run-task/references/example.md"), "detail")
        self.assertEqual(core.load_yaml(self.root, ".ai/framework.lock")["project_field"], "preserve")

    def test_apply_records_bundle_state_for_framework_files(self):
        self.consumer(False)
        adapters.apply(self.root, adapters.preview(self.root)[0]["preview_token"])
        lock = core.load_yaml(self.root, ".ai/framework.lock")
        state = lock["bundle_state"]
        self.assertEqual(state["schema_version"], 1)
        self.assertIn(".ai/framework/manifest.yaml", state["files"])
        self.assertIn(".ai/tools/forge.py", state["files"])
        self.assertNotIn(".ai/project.yaml", state["files"])
        self.assertEqual(state["files"][".ai/framework/manifest.yaml"],
                         core.digest((self.root / ".ai/framework/manifest.yaml").read_bytes()))

    def test_render_splits_bundle_sources_from_project_state(self):
        self.consumer(False)
        self.write(".ai/custom/router-shared.md", "Project router rule\n")
        staged = self.root / ".ai-next"
        shutil.copytree(self.root / ".ai", staged, ignore=shutil.ignore_patterns("__pycache__"))
        template = staged / "templates/adapters/codex/AGENTS.md"
        template.write_text(template.read_text(encoding="utf-8").replace(
            "# AI Development Forge — Project Router", "# AI Development Forge — Project Router (staged)"),
            encoding="utf-8")
        staged_outputs, staged_inputs = adapters.render(staged, self.root)
        active_outputs, _ = adapters.render(self.root / ".ai", self.root)
        self.assertEqual(set(staged_outputs), set(active_outputs))
        differing = [name for name, data in staged_outputs.items() if active_outputs[name] != data]
        self.assertEqual(differing, ["AGENTS.md"])
        self.assertIn(b"(staged)", staged_outputs["AGENTS.md"])
        self.assertNotIn(b"(staged)", active_outputs["AGENTS.md"])
        # Project state flows from root in both renders; bundle sources carry the staged label.
        for outputs in (staged_outputs, active_outputs):
            self.assertIn(b"Project router rule", outputs["AGENTS.md"])
        labels = [item["path"] for item in staged_inputs["files"]]
        self.assertTrue(any(label.startswith(".ai-next/") for label in labels))
        self.assertIn(".ai/custom/router-shared.md", labels)


class AdapterModelResolution(Repository):
    def resolved(self, config):
        manifest = core.load_yaml(self.root, ".ai/framework/manifest.yaml")
        tiers = {identity: core.load_yaml(self.root, f".ai/framework/agents/{identity}.yaml")["model_tier"]
                 for identity in manifest["subagents"]}
        return adapters.resolve_models(config, tiers)

    def test_rendered_codex_agents_use_bundled_defaults(self):
        self.consumer()
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        expected = {
            ("gpt-6.3-astra", "high"): ("investigator", "solution-architect", "epic-planner", "security-auditor"),
            ("gpt-6.3-astra", "medium"): ("reviewer",),
            ("gpt-6.2-sol", "high"): ("mutation-analyzer",),
            ("gpt-6.2-sol", "low"): ("implementer", "epic-validator", "fuzzer"),
            ("gpt-6-luna", "medium"): ("context-collector", "documentation-researcher", "mutation-runner", "tester"),
        }
        actual = {}
        for path, content in outputs.items():
            if path.startswith(".codex/agents/") and path.endswith(".toml"):
                agent = tomllib.loads(content.decode())
                actual[Path(path).stem] = (agent["model"], agent["model_reasoning_effort"])
        self.assertEqual(actual, {identity: settings for settings, identities in expected.items() for identity in identities})

    def test_planning_group_and_legacy_inheritance(self):
        config = self.consumer()
        codex = config["models"]["codex"]
        del codex["groups"]
        codex["agents"]["epic-planner"] = {"model": "legacy", "reasoning_effort": "xhigh"}
        legacy = self.resolved(config)["codex"]
        for name in adapters.PLANNING_ROLES:
            self.assertEqual(legacy[name], legacy["epic-planner"])
        codex["groups"] = {"planning": {"model": "plan", "reasoning_effort": "medium"}}
        codex["agents"]["investigator"] = {"reasoning_effort": "high"}
        config["models"]["opencode"]["groups"] = {"planning": {"model": "local/plan"}}
        config["models"]["claude"]["groups"] = {"planning": {"model": "custom"}}
        resolved = self.resolved(config)
        self.assertEqual(resolved["codex"]["investigator"], {"model": "plan", "effort": "high", "override": True})
        self.assertEqual(resolved["codex"]["epic-planner"], legacy["epic-planner"])
        self.assertEqual(resolved["codex"]["solution-architect"]["effort"], "medium")
        for name in adapters.PLANNING_ROLES:
            self.assertEqual(resolved["opencode"][name]["model"], "local/plan")
            self.assertEqual(resolved["claude"][name]["model"], "custom")
        for bad in [None, {"other": {}}, {"planning": {}}, {"planning": {"reasoning_effort": "unknown"}}]:
            codex["groups"] = bad
            with self.assertRaises(core.ForgeError):
                self.resolved(config)

    def test_runners_match_provider_agents(self):
        config = self.consumer()
        config["models"]["codex"]["agents"]["reviewer"] = {"model": "custom-review", "reasoning_effort": "xhigh"}
        config["models"]["claude"]["groups"] = {"planning": {"model": "custom-plan", "effort": "medium"}}
        for host, provider in [("claude", "codex"), ("codex", "claude")]:
            config["role_execution"]["mode"] = host + "_with_" + provider
            outputs, _ = adapters.render(self.root / ".ai", self.root, config=config)
            runner = outputs[f".{host}/forge/{provider}-role-runner.mjs"].decode()
            mapping = json.loads(re.search(r"const ROLE_MODELS = (.*);", runner)[1])
            for role in adapters.ROUTED_ROLES:
                self.assertEqual(mapping[role], adapters.project_role_model(self.root, config, provider, role))
            if provider == "codex":
                self.assertEqual(mapping["reviewer"], {"model": "custom-review", "effort": "xhigh", "override": True})
            else:
                self.assertEqual(mapping["solution-architect"]["effort"], "medium")

    def test_partial_override_inherits_tier_fields(self):
        config = self.consumer()
        config["models"]["codex"]["agents"] = {"tester": {"model": "gpt-6-luna"}}
        self.assertEqual(self.resolved(config)["codex"]["tester"],
                         {"model": "gpt-6-luna", "effort": "medium", "override": True})
        config["models"]["codex"]["agents"] = {"tester": {"reasoning_effort": "xhigh"}}
        self.assertEqual(self.resolved(config)["codex"]["tester"],
                         {"model": "gpt-6-luna", "effort": "xhigh", "override": True})

    def test_full_override_and_untouched_agents(self):
        config = self.consumer()
        config["models"]["codex"]["agents"] = {
            "reviewer": {"model": "gpt-6.2-sol", "reasoning_effort": "xhigh"}}
        resolved = self.resolved(config)["codex"]
        self.assertEqual(resolved["reviewer"],
                         {"model": "gpt-6.2-sol", "effort": "xhigh", "override": True})
        self.assertEqual(resolved["implementer"],
                         {"model": "gpt-6.2-sol", "effort": "low", "override": False})

    def test_absent_agents_key_preserves_tier_mapping(self):
        config = self.consumer()
        del config["models"]["codex"]["agents"]
        del config["models"]["codex"]["groups"]
        resolved = self.resolved(config)
        for platform in ("codex", "claude", "opencode"):
            for agent_id, entry in resolved[platform].items():
                self.assertFalse(entry["override"])
                tier = core.load_yaml(self.root, f".ai/framework/agents/{agent_id}.yaml")["model_tier"]
                mapping = config["models"][platform][tier]
                self.assertEqual(entry["model"], mapping["model"])
                if platform == "opencode":
                    self.assertIsNone(entry["effort"])
                elif platform == "claude":
                    self.assertEqual(entry["effort"], "high")  # consumer mode is native_subagents
                else:
                    self.assertEqual(entry["effort"], mapping["reasoning_effort"])

    def test_unknown_override_id_fails(self):
        config = self.consumer()
        config["models"]["codex"]["agents"] = {"no-such-agent": {"model": "gpt-6-luna"}}
        with self.assertRaisesRegex(core.ForgeError, "codex.*no-such-agent"):
            self.resolved(config)

    def test_empty_or_unknown_field_override_fails(self):
        config = self.consumer()
        for override in ({}, {"effort": "high"}):
            config["models"]["codex"]["agents"] = {"tester": override}
            with self.assertRaises(core.ForgeError):
                self.resolved(config)
        del config["models"]["codex"]["agents"]
        config["models"]["opencode"]["agents"] = {"implementer": {"reasoning_effort": "high"}}
        with self.assertRaises(core.ForgeError):
            self.resolved(config)

    def test_claude_agents_key_fails(self):
        config = self.consumer()
        config["models"]["claude"]["agents"] = {}
        with self.assertRaises(core.ForgeError):
            self.resolved(config)

    def test_codex_override_effort_enum(self):
        config = self.consumer()
        config["models"]["codex"]["agents"] = {"tester": {"reasoning_effort": "minimal"}}
        with self.assertRaises(core.ForgeError):
            self.resolved(config)
        for effort in ("low", "medium", "high", "xhigh", "max"):
            config["models"]["codex"]["agents"] = {"tester": {"reasoning_effort": effort}}
            self.assertEqual(self.resolved(config)["codex"]["tester"]["effort"], effort)

    def test_opencode_override_requires_provider_form(self):
        config = self.consumer()
        config["models"]["opencode"]["agents"] = {"implementer": {"model": "opus"}}
        with self.assertRaises(core.ForgeError):
            self.resolved(config)
        config["models"]["opencode"]["agents"] = {"implementer": {"model": "anthropic/claude-opus-4-6"}}
        entry = self.resolved(config)["opencode"]["implementer"]
        self.assertEqual(entry, {"model": "anthropic/claude-opus-4-6", "effort": None, "override": True})

    def test_disabled_opencode_override_shape_validated_without_tier_resolution(self):
        config = self.consumer(opencode=False)
        config["models"]["opencode"]["agents"] = {"implementer": {"model": "anthropic/claude-opus-4-6"}}
        resolved = self.resolved(config)
        self.assertNotIn("opencode", resolved)
        config["models"]["opencode"]["agents"] = {"no-such-agent": {"model": "anthropic/claude-opus-4-6"}}
        with self.assertRaises(core.ForgeError):
            self.resolved(config)

    def test_claude_native_mode_forces_high_effort(self):
        config = self.consumer()
        for entry in self.resolved(config)["claude"].values():
            self.assertEqual(entry["effort"], "high")
        config["role_execution"]["mode"] = "claude_with_codex"
        config["models"]["claude"]["fast"]["effort"] = "medium"
        self.assertEqual(self.resolved(config)["claude"]["tester"]["effort"], "medium")

    def test_rendered_agents_use_overrides(self):
        config = self.consumer()
        config["models"]["codex"]["agents"] = {
            "reviewer": {"model": "gpt-6.2-sol", "reasoning_effort": "xhigh"}}
        config["models"]["opencode"]["agents"] = {"implementer": {"model": "anthropic/claude-opus-4-6"}}
        self.write(".ai/project.yaml", core.canonical(config))
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        reviewer = tomllib.loads(outputs[".codex/agents/reviewer.toml"].decode())
        self.assertEqual(reviewer["model"], "gpt-6.2-sol")
        self.assertEqual(reviewer["model_reasoning_effort"], "xhigh")
        implementer = tomllib.loads(outputs[".codex/agents/implementer.toml"].decode())
        self.assertEqual((implementer["model"], implementer["model_reasoning_effort"]),
                         ("gpt-6.2-sol", "low"))
        self.assertIn('model: "anthropic/claude-opus-4-6"',
                      outputs[".opencode/agents/implementer.md"].decode())

    def test_claude_render_preserves_tier_behavior(self):
        config = self.consumer()
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        manifest = core.load_yaml(self.root, ".ai/framework/manifest.yaml")
        for identity in manifest["subagents"]:
            content = outputs[f".claude/agents/{identity}.md"].decode()
            tier = core.load_yaml(self.root, f".ai/framework/agents/{identity}.yaml")["model_tier"]
            self.assertIn(f'model: "{config["models"]["claude"][tier]["model"]}"', content)
            self.assertIn('effort: "high"', content)
        config["role_execution"]["mode"] = "claude_with_codex"
        config["models"]["claude"]["fast"]["effort"] = "medium"
        self.write(".ai/project.yaml", core.canonical(config))
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        self.assertIn('effort: "medium"', outputs[".claude/agents/tester.md"].decode())
        self.assertIn('effort: "high"', outputs[".claude/agents/reviewer.md"].decode())

    def matrix_row(self, matrix, agent_id):
        row = next(line for line in matrix.splitlines() if line.startswith(f"| {agent_id} "))
        return [cell.strip() for cell in re.split(r"(?<!\\)\|", row.strip("|"))]

    def test_null_disabled_platform_mapping_still_renders(self):
        config = self.consumer(opencode=False)
        config["models"]["opencode"] = None
        self.write(".ai/project.yaml", core.canonical(config))
        resolved = self.resolved(config)
        self.assertNotIn("opencode", resolved)
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        self.assertNotIn(".opencode/agents/reviewer.md", outputs)
        self.assertIn("MODELS.md", outputs)
        config["platforms"]["opencode"]["enabled"] = True
        with self.assertRaises(core.ForgeError):
            self.resolved(config)

    def test_non_dict_model_mappings_fail_cleanly(self):
        config = self.consumer()
        config["models"]["codex"] = ["oops"]
        with self.assertRaises(core.ForgeError):
            self.resolved(config)
        config["models"]["codex"] = {"strong": None, "balanced": {"model": "m", "reasoning_effort": "high"},
                                     "fast": {"model": "m", "reasoning_effort": "medium"}}
        with self.assertRaises(core.ForgeError):
            self.resolved(config)
        config["models"] = None
        with self.assertRaises(core.ForgeError):
            self.resolved(config)

    def test_explicit_null_agents_mapping_fails(self):
        config = self.consumer()
        config["models"]["codex"]["agents"] = None
        with self.assertRaises(core.ForgeError):
            self.resolved(config)
        del config["models"]["codex"]["agents"]
        config["models"]["opencode"]["agents"] = None
        with self.assertRaises(core.ForgeError):
            self.resolved(config)

    def test_matrix_aligns_columns_and_escapes_pipe_in_model_ids(self):
        config = self.consumer()
        config["models"]["codex"]["agents"] = {"tester": {"model": "foo|bar"}}
        self.write(".ai/project.yaml", core.canonical(config))
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        matrix = outputs["MODELS.md"].decode()
        rows = [line for line in matrix.splitlines() if line.startswith("| ")]
        row = next(line for line in rows if line.split("|")[1].strip() == "tester")
        self.assertIn("foo\\|bar / medium*", row)
        separators = [match.start() for match in re.finditer(r"(?<!\\)\|", rows[0])]
        self.assertEqual(len(separators), 6)
        self.assertRegex(rows[1], r"^(?:\| -{3,} ){5}\|$")
        for line in rows[1:]:
            self.assertEqual([match.start() for match in re.finditer(r"(?<!\\)\|", line)], separators)

    def test_override_change_flows_through_preview_and_lock(self):
        config = self.consumer()
        baseline = adapters.preview(self.root)[0]
        adapters.apply(self.root, baseline["preview_token"])
        config["models"]["codex"]["agents"]["reviewer"] = {
            "model": "gpt-6.2-sol", "reasoning_effort": "xhigh"}
        self.write(".ai/project.yaml", core.canonical(config))
        fresh = adapters.preview(self.root)[0]
        self.assertNotEqual(fresh["preview_token"], baseline["preview_token"])
        changed = {change["path"] for change in fresh["changes"]}
        self.assertIn(".codex/agents/reviewer.toml", changed)
        self.assertIn("MODELS.md", changed)
        self.assertNotIn(".codex/agents/implementer.toml", changed)
        adapters.apply(self.root, fresh["preview_token"])
        lock = core.load_yaml(self.root, ".ai/framework.lock")
        self.assertEqual(lock["python_adapter_state"]["outputs"]["MODELS.md"],
                         core.digest((self.root / "MODELS.md").read_bytes()))
        self.assertEqual(adapters.preview(self.root)[0]["changes"], [])

    def test_matrix_lists_every_subagent_and_platform(self):
        self.consumer()
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        matrix = outputs["MODELS.md"].decode()
        manifest = core.load_yaml(self.root, ".ai/framework/manifest.yaml")
        rows = [line for line in matrix.splitlines()
                if line.startswith("| ") and not line.startswith(("| Agent", "| ---"))]
        self.assertEqual(len(rows), len(manifest["subagents"]))
        cells = self.matrix_row(matrix, "reviewer")
        self.assertEqual(cells[1], "strong")
        self.assertIn("gpt-6.3-astra / medium", cells[2])
        self.assertIn("opus / high", cells[3])
        self.assertIn("example/strong", cells[4])

    def test_matrix_marks_overrides_and_disabled_platforms(self):
        config = self.consumer()
        config["models"]["codex"]["agents"] = {"tester": {"reasoning_effort": "xhigh"}}
        config["models"]["opencode"]["agents"] = {"implementer": {"model": "anthropic/claude-opus-4-6"}}
        self.write(".ai/project.yaml", core.canonical(config))
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        matrix = outputs["MODELS.md"].decode()
        tester = self.matrix_row(matrix, "tester")
        self.assertTrue(tester[2].endswith("*"))
        self.assertFalse(tester[3].endswith("*"))
        self.assertFalse(tester[4].endswith("*"))
        implementer = self.matrix_row(matrix, "implementer")
        self.assertTrue(implementer[4].endswith("*"))
        self.assertFalse(implementer[2].endswith("*"))
        config["platforms"]["opencode"]["enabled"] = False
        self.write(".ai/project.yaml", core.canonical(config))
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        matrix = outputs["MODELS.md"].decode()
        for identity in core.load_yaml(self.root, ".ai/framework/manifest.yaml")["subagents"]:
            self.assertEqual(self.matrix_row(matrix, identity)[4], "disabled")

    def test_matrix_claude_effort_follows_native_mode(self):
        config = self.consumer()
        config["models"]["claude"]["fast"]["effort"] = "medium"
        self.write(".ai/project.yaml", core.canonical(config))
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        self.assertEqual(self.matrix_row(outputs["MODELS.md"].decode(), "tester")[3], "haiku / high")
        config["role_execution"]["mode"] = "claude_with_codex"
        self.write(".ai/project.yaml", core.canonical(config))
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        self.assertEqual(self.matrix_row(outputs["MODELS.md"].decode(), "tester")[3], "haiku / medium")

    def test_matrix_collision_requires_approval(self):
        self.consumer()
        preview = adapters.preview(self.root)[0]
        adapters.apply(self.root, preview["preview_token"])
        self.write("MODELS.md", "manual edit\n")
        preview = adapters.preview(self.root)[0]
        self.assertIn("MODELS.md", preview["collisions"])
        with self.assertRaises(core.ForgeError):
            adapters.apply(self.root, preview["preview_token"])
        adapters.apply(self.root, preview["preview_token"], ["MODELS.md"])
        self.assertNotIn("manual edit", core.text(self.root, "MODELS.md"))

    def test_lock_and_preview_cover_matrix(self):
        self.consumer()
        preview = adapters.preview(self.root)[0]
        adapters.apply(self.root, preview["preview_token"])
        lock = core.load_yaml(self.root, ".ai/framework.lock")
        self.assertIn("MODELS.md", lock["python_adapter_state"]["outputs"])
        self.assertEqual(adapters.preview(self.root)[0]["changes"], [])


class RuntimeTests(Repository):
    def test_local_cleanup_age_scope_and_stale_preview(self):
        names = ["check-logs/" + "a"*32 + ".json", "check-cache/" + "b"*64 + ".json",
                 "role-prompt-" + "c"*32 + ".md", "old.log", "assignment.md",
                 "metrics/" + "d"*32 + ".json", "adapter-transaction/journal.json",
                 "index.db", "check-logs/custom.json", "scratch/EPIC-002/data.txt"]
        paths = [self.write(".ai/local/" + name, "old") for name in names]
        for path in paths:
            os.utime(path, (100000, 100000))
        fresh = self.write(".ai/local/check-logs/" + "e"*32 + ".json", "recent")
        preview = runtime.local_cleanup(self.root)
        self.assertEqual(preview["files"], 3)
        self.assertEqual(runtime.local_cleanup(self.root, include_logs=True)["files"], 4)
        with self.assertRaises(core.ForgeError):
            runtime.local_cleanup(self.root, keep_days=-1)
        paths[0].write_text("changed")
        with self.assertRaises(core.ForgeError):
            runtime.local_cleanup(self.root, apply_token=preview["preview_token"])
        self.assertTrue(all(path.exists() for path in paths))
        token = runtime.local_cleanup(self.root)["preview_token"]
        with patch.object(Path, "unlink", autospec=True, side_effect=PermissionError("busy")):
            self.assertEqual(len(runtime.local_cleanup(self.root, apply_token=token)["warnings"]), 2)
        self.assertEqual(runtime.local_cleanup(self.root, apply_token=token)["deleted"], 2)
        self.assertTrue(all(path.exists() for path in [fresh, paths[0], *paths[3:]]))
        self.assertEqual(runtime.local_cleanup(self.root)["files"], 0)

    def test_checks_new_cli_defaults_and_explicit_limit(self):
        self.write("check.py", "print('ok')")
        args = ["--root", str(self.root), "checks-new", "checks.json", "--stage", "task",
                "--input", "check.py"]
        command = [sys.executable, "check.py", "--timeout", "2"]
        with contextlib.redirect_stdout(io.StringIO()):
            for name, options in [("default", []), ("long", ["--timeout", "43200"])]:
                self.assertEqual(forge.main(args + ["--id", name] + options + ["--"] + command), 0)
        packet = json.loads(core.text(self.root, "checks.json"))
        self.assertEqual([c["timeout_seconds"] for c in packet["checks"]], [None, 43200])
        self.assertTrue(all(c["argv"] == command for c in packet["checks"]))
        report = runtime.checks(self.root, packet, execute=True)
        self.assertTrue(report["passed"])
        self.assertEqual([r["timeout_seconds"] for r in report["results"]], [None, 43200])

    def test_long_check_keeps_one_process_through_multiple_waits(self):
        packet = self.packet("import time\nprint('80%', flush=True)\ntime.sleep(.2)\nprint('100%')")
        packet["checks"][0]["timeout_seconds"] = 1800
        # Cross 30 minutes and the former six-hour default on the runner clock only.
        ticks = iter([0, 1801, 21601])
        progress = io.StringIO()
        with patch.object(runtime, "time", wraps=runtime.time) as clock, \
                patch.object(subprocess, "Popen", wraps=subprocess.Popen) as launch, \
                contextlib.redirect_stderr(progress):
            clock.monotonic.side_effect = lambda: next(ticks, 21602)
            report = runtime.checks(self.root, packet, execute=True)
        self.assertTrue(report["passed"])
        self.assertEqual(launch.call_count, 1)
        self.assertIn("1801s", progress.getvalue())
        self.assertIn("21601s", progress.getvalue())
        result = report["results"][0]
        self.assertEqual(result["duration_seconds"], 21602)
        log = json.loads(core.text(self.root, result["log"]))
        self.assertEqual(log["timeout_seconds"], 1800)
        self.assertTrue(log["threshold_reached"])
        self.assertEqual(progress.getvalue().count("Advisory threshold"), 1)
        self.assertEqual(log["stdout"].splitlines(), ["80%", "100%"])

    def test_child_timeout_is_never_consumed_as_a_forge_option(self):
        args = ["checks-new", "--id", "legacy", "--stage", "task", "--input", "check.py",
                "packet.json", "python", "check.py", "--timeout", "30"]
        with contextlib.redirect_stdout(io.StringIO()):
            forge.main(["--root", str(self.root)] + args)
        check = json.loads(core.text(self.root, "packet.json"))["checks"][0]
        self.assertIsNone(check["timeout_seconds"])
        self.assertEqual(check["argv"], args[-4:])

    def test_timeout_reminder_does_not_skip_or_replay_checks(self):
        self.write("check.py", "import time; time.sleep(.15); print('completed')")
        created = runtime.checks_new(self.root, "packet.json", "task", ["check.py"], "slow",
                                     [sys.executable, "check.py"], timeout=.05)
        self.assertIn("Advisory", created["warning"])
        packet = json.loads(core.text(self.root, "packet.json"))
        packet["checks"].append(dict(packet["checks"][0], id="later", timeout_seconds=None))
        with patch.object(runtime, "run", wraps=runtime.run) as launch, contextlib.redirect_stderr(io.StringIO()):
            report = runtime.checks(self.root, packet, execute=True)
        self.assertEqual(launch.call_count, 2)
        self.assertTrue(report["passed"])
        self.assertEqual(report["unrun"], 0)
        self.assertEqual([r["id"] for r in report["results"]], ["slow", "later"])
        self.assertEqual([r["threshold_reached"] for r in report["results"]], [True, False])
        slow = report["results"][0]
        self.assertIsNone(slow["failure"])
        self.assertEqual(json.loads(core.text(self.root, slow["log"]))["stdout"], "completed\n")

    def test_git_and_hooks_have_no_execution_deadline(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"", b"")) as git:
            core.git_status(self.root)
            core.git_capture(self.root, ["commit", "-m", "example"])
        self.assertGreaterEqual(git.call_count, 2)
        for call in git.call_args_list:
            self.assertIsNone(call.kwargs.get("timeout"))

    def test_windows_npm_wrapper_uses_entrypoint_and_preserves_prompt(self):
        if not shutil.which("node"):
            self.skipTest("Node compatibility runtime unavailable")
        wrapper = self.write("runtime with spaces/claude.cmd", "@echo off\nexit /b 99\n")
        wrapper.chmod(0o755)
        self.write("runtime with spaces/node_modules/@anthropic-ai/claude-code/cli.js", """
const fs = require('node:fs');
const args = process.argv.slice(2);
if (args[0] === '--version') console.log('2.1.203');
else if (args[0] === 'auth') console.log(JSON.stringify({loggedIn: true}));
else console.log(JSON.stringify({result: fs.readFileSync(0, 'utf8'), args}));
""")
        prompt = 'Quoted " & $(literal)\n日本語\n' + 'x' * 100000
        with patch.dict(os.environ, {"FORGE_CLAUDE_EXECUTABLE": str(wrapper)}):
            result = runtime.role(self.root, "claude", "reviewer", prompt, "opus", "medium")
        self.assertIsNone(result["timeout_seconds"])
        self.assertTrue(result["valid_output"])
        self.assertEqual(json.loads(result["stdout"])["result"], prompt)
        self.assertIn("plan", json.loads(result["stdout"])["args"])

    def packet(self, body="print('ok')"):
        self.write("check.py", body)
        return {"schema_version": 1, "stage": "task", "inputs": ["check.py"], "inputs_complete": True,
                "cacheable": True, "checks": [{"id": "test", "argv": [sys.executable, "check.py"], "timeout_seconds": 5}]}

    def test_checks_require_explicit_execute(self):
        with self.assertRaises(core.ForgeError):
            runtime.checks(self.root, self.packet())

    def test_success_cache_and_input_invalidation(self):
        packet = self.packet()
        self.assertTrue(runtime.checks(self.root, packet, True)["passed"])
        self.assertTrue(runtime.checks(self.root, packet, True, True)["reused"])
        self.write("check.py", "raise SystemExit(7)")
        result = runtime.checks(self.root, packet, True, True)
        self.assertFalse(result["passed"])
        self.assertFalse(result["reused"])
        self.assertEqual(result["results"][0]["exit_code"], 7)

    def test_epic_and_incomplete_inputs_never_reuse(self):
        packet = self.packet()
        for field, value in (("stage", "epic"), ("inputs_complete", False)):
            candidate = dict(packet, **{field: value})
            runtime.checks(self.root, candidate, True)
            self.assertFalse(runtime.checks(self.root, candidate, True, True)["reused"])

    def test_tampered_log_forces_execution(self):
        packet = self.packet()
        result = runtime.checks(self.root, packet, True)
        self.write(result["results"][0]["log"], "tampered")
        self.assertFalse(runtime.checks(self.root, packet, True, True)["reused"])

    def test_environment_change_invalidates_cache(self):
        packet = self.packet()
        runtime.checks(self.root, packet, True)
        with patch.dict(os.environ, {"FORGE_TEST_ENV": "changed"}):
            self.assertFalse(runtime.checks(self.root, packet, True, True)["reused"])

    def test_input_mutation_fails_successful_command(self):
        packet = self.packet("from pathlib import Path\nPath('check.py').write_text('changed')")
        result = runtime.checks(self.root, packet, True)
        self.assertFalse(result["passed"])
        self.assertTrue(result["inputs_changed"])

    def test_real_child_failure_after_reminder_is_preserved(self):
        with contextlib.redirect_stderr(io.StringIO()):
            result = runtime.run([sys.executable, "-c", "import time; time.sleep(.15); raise SystemExit(7)"],
                                 self.root, timeout=.05)
        self.assertTrue(result["threshold_reached"])
        self.assertEqual(result["exit_code"], 7)
        self.assertIsNone(result["failure"])

    def test_output_limit_and_shell_metacharacters(self):
        result = runtime.run([sys.executable, "-c", "print('x'*10000)"], self.root, max_bytes=100)
        self.assertEqual(result["exit_code"], 125)
        literal = "quoted & $(echo unsafe) \" 日本語\nline"
        result = runtime.run([sys.executable, "-c", "import sys; print(sys.argv[1])", literal], self.root)
        self.assertEqual(result["stdout"].strip(), literal)

    def test_zero_negative_nan_timeouts_rejected(self):
        for timeout in (0, -1, float("nan"), float("inf"), True):
            with self.assertRaises(core.ForgeError):
                runtime.run([sys.executable, "--version"], self.root, timeout)

    def test_warning_output_is_visible_on_success(self):
        packet = self.packet("import sys; print('warning: investigate', file=sys.stderr)")
        result = runtime.checks(self.root, packet, True)
        self.assertIn("warning", result["results"][0]["warning_tail"])

    def test_missing_metrics_are_not_zero_cost_claims(self):
        runtime.metrics_record(self.root, {"track": "fast", "stage": "implementation"})
        group = runtime.metrics(self.root)["groups"]["fast:implementation"]
        self.assertEqual(group["events_missing_usage"], 1)
        with self.assertRaises(core.ForgeError):
            runtime.metrics_record(self.root, {"track": "fast", "input_tokens": -1})

    def test_role_rejects_error_json_empty_result_and_unauthenticated(self):
        for final in ('{"is_error":true,"result":"failed"}', '{}', 'not json', '{"result":""}'):
            outputs = ["2.1.203", '{"loggedIn":true}', final]
            def fake_run(*args, **kwargs):
                return {"exit_code": 0, "stdout": outputs.pop(0), "stderr": "", "failure": None}
            with patch.object(runtime, "run", side_effect=fake_run):
                result = runtime.role(self.root, "claude", "reviewer", "packet", "opus", "medium")
            self.assertEqual(result["exit_code"], 1)
        with patch.object(runtime, "run", side_effect=[{"exit_code": 0, "stdout": "2.1.203"}, {"exit_code": 0, "stdout": '{"loggedIn":false}'}]):
            with self.assertRaisesRegex(core.ForgeError, "authentication"):
                runtime.role(self.root, "claude", "reviewer", "packet", "opus", "medium")


class TransactionTests(Repository):
    def test_none_value_deletes_and_rollback_recovers(self):
        self.write("keep.txt", "kept")
        self.write("drop.txt", "dropped")
        transaction = core.Transaction(self.root, "test").claim()
        transaction.write({"keep.txt": b"updated", "drop.txt": None})
        self.assertEqual(core.text(self.root, "keep.txt"), "updated")
        self.assertFalse((self.root / "drop.txt").exists())
        transaction.rollback()
        self.assertEqual(core.text(self.root, "keep.txt"), "kept")
        self.assertEqual(core.text(self.root, "drop.txt"), "dropped")

    def test_delete_recovery_refuses_recreated_content(self):
        self.write("drop.txt", "original")
        transaction = core.Transaction(self.root, "test").claim()
        transaction.write({"drop.txt": None})
        self.write("drop.txt", "recreated differently")
        with self.assertRaisesRegex(core.ForgeError, "later edit"):
            core.Transaction(self.root, "test").restore()
        self.write("drop.txt", "original")
        core.Transaction(self.root, "test").restore()
        self.assertEqual(core.text(self.root, "drop.txt"), "original")

    def test_rollback_on_caught_failure_keeps_journal_for_recovery(self):
        self.write("a.txt", "old-a")
        self.write("b.txt", "old-b")
        transaction = core.Transaction(self.root, "test").claim()
        updates = {"a.txt": b"new-a", "b.txt": b"new-b"}
        original = core.atomic_replace
        count = 0

        def fail_second(path, data):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError("injected disk failure")
            original(path, data)

        with self.assertRaisesRegex(OSError, "injected"):
            transaction.write(updates, replace=fail_second)
        self.assertEqual(core.text(self.root, "a.txt"), "old-a")
        self.assertEqual(core.text(self.root, "b.txt"), "old-b")
        self.assertTrue((self.root / ".ai/local/test-transaction/journal.json").exists())
        transaction.finish(False)
        self.assertTrue((self.root / ".ai/local/test-transaction/journal.json").exists())
        self.assertEqual(core.Transaction(self.root, "test").restore()["restored"], ["b.txt", "a.txt"])
        self.assertFalse((self.root / ".ai/local/test-transaction").exists())

    def test_recovery_refuses_later_user_edits(self):
        self.write("a.txt", "old-a")
        transaction = core.Transaction(self.root, "test").claim()
        transaction.write({"a.txt": b"new-a"})
        # Simulate a crash leftover: journal exists, file already written, then the user edits it.
        self.write("a.txt", "user edit after crash")
        with self.assertRaisesRegex(core.ForgeError, "later edit"):
            core.Transaction(self.root, "test").restore()
        self.assertEqual(core.text(self.root, "a.txt"), "user edit after crash")
        self.write("a.txt", "new-a")
        core.Transaction(self.root, "test").restore()
        self.assertEqual(core.text(self.root, "a.txt"), "old-a")

    def test_guard_name_is_parameterized_and_claims_are_exclusive(self):
        first = core.Transaction(self.root, "adapter").claim()
        self.assertTrue((self.root / ".ai/local/adapter-transaction").exists())
        with self.assertRaisesRegex(core.ForgeError, "exists"):
            core.Transaction(self.root, "adapter").claim()
        second = core.Transaction(self.root, "lifecycle").claim()
        self.assertTrue((self.root / ".ai/local/lifecycle-transaction").exists())
        first.finish(False)
        second.finish(False)
        self.assertFalse((self.root / ".ai/local/adapter-transaction").exists())
        self.assertFalse((self.root / ".ai/local/lifecycle-transaction").exists())

    def test_write_rejects_unclaimed_transaction_and_concurrent_edits(self):
        with self.assertRaisesRegex(core.ForgeError, "Claim"):
            core.Transaction(self.root, "test").write({"a.txt": b"x"})
        transaction = core.Transaction(self.root, "test").claim()
        self.write("a.txt", "old")
        transaction.write({"a.txt": b"new"})
        self.assertEqual(core.text(self.root, "a.txt"), "new")

    def test_write_detects_concurrent_edit_during_transaction(self):
        self.write("a.txt", "old")
        transaction = core.Transaction(self.root, "test").claim()

        def concurrent_touch():
            self.write("a.txt", "user edit mid-transaction")

        with self.assertRaisesRegex(core.ForgeError, "Concurrent edit"):
            transaction.write({"a.txt": b"new"}, recheck=concurrent_touch)
        self.assertEqual(core.text(self.root, "a.txt"), "user edit mid-transaction")

    def test_unmanaged_recovery_target_is_rejected(self):
        self.write("a.txt", "old-a")
        transaction = core.Transaction(self.root, "test").claim()
        transaction.write({"a.txt": b"new-a"})
        with self.assertRaisesRegex(core.ForgeError, "Unmanaged target"):
            core.Transaction(self.root, "test").restore(allowed={"other.txt"})
        core.Transaction(self.root, "test").restore(allowed={"a.txt"})


class LifecycleTests(Repository):
    def seed_backlog(self):
        self.write("BACKLOG.md", "## Epic Roadmap\n"
                  "| ID | Epic and intended outcome | Requirements | Sources | Research | Priority | Readiness | Dependencies | Status | Blocked by |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | ACTIVE | — |\n\n"
                  "## Defect Queue\n"
                  "| ID | Problem | Severity | User priority | Related requirement | Sources | Research | Status | Scheduled TASK |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  "| BUG-001 | Broken behavior | medium | P1 | — | — | — | OPEN | — |\n")

    def write_task(self, path, identity, status, track="standard", review_fp=None, testing_fp=None,
                   fast_fp=None, review_outcome="CLEAN", impact="none", smoke="not applicable, no fuzzable boundary"):
        if review_fp is None and testing_fp is None and fast_fp is None:
            review_fp = core.snapshot(self.root, ["src/service.py"])["fingerprint"]
            testing_fp = core.snapshot(self.root, ["src/service.py", "tests/test_service.py"])["fingerprint"]
        changed = ["src/service.py", "tests/test_service.py"]
        content = (f"---\ndocument_type: task\nid: {identity}\nepic_id: EPIC-001\ndefinition_status: approved\n"
                   f"status: {status}\ndelivery_track: {track}\n---\n\n# {identity} — Example\n\n"
                   "## Workflow State\n\n```yaml\n"
                   "current_gate: testing\n"
                   "implementation_revision: 2\n"
                   "review_packet:\n"
                   "  changed_paths: [src/service.py, tests/test_service.py]\n"
                   "  production_review_paths: [src/service.py]\n"
                   "  supporting_evidence_paths: [tests/test_service.py]\n"
                   "  ambiguous_path_classification: []\n"
                   "review:\n"
                   f"  production_fingerprint: {review_fp or 'pending'}\n"
                   f"  outcome: {review_outcome}\n"
                   "testing:\n"
                   f"  implementation_fingerprint: {testing_fp or 'pending'}\n"
                   "  outcome: passed\n"
                   "fast_assurance:\n"
                   f"  implementation_fingerprint: {fast_fp or 'pending'}\n"
                   "  outcome: pending\n"
                   "```\n\n"
                   "## Verification Plan\n\n"
                   "- **Approach:** TDD\n"
                   f"- **Fuzzing impact:** {impact}\n"
                   f"- **Task fuzz smoke:** {smoke}\n\n"
                   "## Implementation Summary\n\n"
                   "- **Base revision:** BASE\n"
                   "- **Revision:** 2\n")
        self.write(path, content)
        return path

    def test_next_id_inv_does_not_fill_gaps(self):
        self.write("investigations/INV-0001.md", "---\nid: INV-0001\noutcome: unresolved\n---\n")
        self.write("investigations/INV-0003-slow-start.md", "---\nid: INV-0003\noutcome: no_action\n---\n")
        result = lifecycle.next_id(self.root, "inv")
        self.assertEqual(result["next_id"], "INV-0004")
        self.assertEqual(result["current_max"], "INV-0003")

    def test_next_id_empty_locations_return_first_identifier(self):
        self.assertEqual(lifecycle.next_id(self.root, "task")["next_id"], "TASK-001")
        self.assertEqual(lifecycle.next_id(self.root, "bug")["next_id"], "BUG-001")
        self.assertEqual(lifecycle.next_id(self.root, "mut")["next_id"], "MUT-0001")

    def test_next_id_mut_honors_declared_registry_next_id(self):
        self.write("quality/mutation-testing/registry.yaml",
                   "schema_version: 1\nnext_id: MUT-0005\nruns: [MUT-0002]\n")
        self.assertEqual(lifecycle.next_id(self.root, "mut")["next_id"], "MUT-0005")
        self.write("quality/mutation-testing/registry.yaml",
                   "schema_version: 1\nnext_id: MUT-0005\nruns: [{id: MUT-0007}]\n")
        self.assertEqual(lifecycle.next_id(self.root, "mut")["next_id"], "MUT-0008")

    def test_next_id_int_monotonic_and_never_reused(self):
        self.assertEqual(lifecycle.next_id(self.root, "int")["next_id"], "INT-0001")
        self.write("intents/INT-0001-exports.md", "---\ndocument_type: intent\nid: INT-0001\noutcome: draft\n---\n# INT\n")
        self.assertEqual(lifecycle.next_id(self.root, "int")["next_id"], "INT-0002")
        self.write("intents/INT-0004-archived-idea.md", "---\ndocument_type: intent\nid: INT-0004\noutcome: rejected\n---\n# INT\n")
        result = lifecycle.next_id(self.root, "int")
        self.assertEqual(result["next_id"], "INT-0005")
        self.assertEqual(result["current_max"], "INT-0004")

    def test_evidence_check_supporting_only_change_keeps_review_fresh(self):
        self.seed_backlog()
        self.write("src/service.py", "def run():\n    return 1\n")
        self.write("tests/test_service.py", "def test_run():\n    assert run() == 1\n")
        task = self.write_task("execution/active/EPIC-001-example/tasks/TASK-001.md", "TASK-001", "IN TESTING")
        self.write("tests/test_service.py", "def test_run():\n    assert run() == 2\n")
        result = lifecycle.evidence_check(self.root, task)
        self.assertEqual(result["review_freshness"]["verdict"], "fresh")
        self.assertEqual(result["testing_currency"]["verdict"], "stale")
        self.assertEqual(result["current"]["whole_implementation"]["fingerprint"],
                         core.snapshot(self.root, ["src/service.py", "tests/test_service.py"])["fingerprint"])

    def test_evidence_check_production_change_makes_review_stale(self):
        self.seed_backlog()
        self.write("src/service.py", "def run():\n    return 1\n")
        self.write("tests/test_service.py", "def test_run():\n    assert run() == 1\n")
        task = self.write_task("execution/active/EPIC-001-example/tasks/TASK-001.md", "TASK-001", "IN TESTING")
        self.write("src/service.py", "def run():\n    return 3\n")
        result = lifecycle.evidence_check(self.root, task)
        self.assertEqual(result["review_freshness"]["verdict"], "stale")
        self.assertIn("reason", result["review_freshness"])

    def test_evidence_check_legacy_missing_fingerprints_stay_insufficient(self):
        self.seed_backlog()
        self.write("src/service.py", "def run():\n    return 1\n")
        self.write("tests/test_service.py", "def test_run():\n    assert run() == 1\n")
        task = self.write_task("execution/active/EPIC-001-example/tasks/TASK-001.md", "TASK-001",
                               "AWAITING USER ACCEPTANCE", review_fp="", testing_fp="")
        result = lifecycle.evidence_check(self.root, task)
        self.assertEqual(result["review_freshness"]["verdict"], "insufficient")
        self.assertEqual(result["testing_currency"]["verdict"], "insufficient")
        self.assertEqual(result["acceptance_eligibility"]["verdict"], "not_eligible")

    def test_evidence_check_standard_acceptance_eligibility(self):
        self.seed_backlog()
        self.write("src/service.py", "def run():\n    return 1\n")
        self.write("tests/test_service.py", "def test_run():\n    assert run() == 1\n")
        task = self.write_task("execution/active/EPIC-001-example/tasks/TASK-001.md", "TASK-001",
                               "AWAITING USER ACCEPTANCE")
        result = lifecycle.evidence_check(self.root, task)
        self.assertEqual(result["acceptance_eligibility"]["verdict"], "mechanically_eligible")
        self.assertIn("explicit user acceptance", result["requires_judgment"])

    def test_evidence_check_epic_gate_aggregation(self):
        self.seed_backlog()
        self.write("src/service.py", "def run():\n    return 1\n")
        self.write("tests/test_service.py", "def test_run():\n    assert run() == 1\n")
        self.write_task("execution/active/EPIC-001-example/tasks/TASK-001.md", "TASK-001", "IN TESTING",
                        impact="<pending>", smoke="<pending>")
        partial = lifecycle.evidence_check_epic(self.root, "EPIC-001")
        self.assertFalse(partial["all_done"])
        self.assertFalse(partial["fuzz_evidence_complete"])
        self.write_task("execution/active/EPIC-001-example/tasks/TASK-001.md", "TASK-001", "DONE")
        self.write_task("execution/active/EPIC-001-example/tasks/TASK-002.md", "TASK-002", "DONE")
        complete = lifecycle.evidence_check_epic(self.root, "EPIC-001")
        self.assertTrue(complete["all_done"])
        self.assertTrue(complete["fuzz_evidence_complete"])
        self.assertEqual(complete["aggregate"]["verdict"], "current")
        with self.assertRaises(core.ForgeError):
            lifecycle.evidence_check_epic(self.root, "EPIC-999")

    def test_review_packet_assembly_and_missing_inputs(self):
        subprocess.run(["git", "init", "--quiet"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.root, check=True, capture_output=True)
        self.write("src/service.py", "def run():\n    return 1\n")
        self.write("tests/test_service.py", "def test_run():\n    assert run() == 1\n")
        subprocess.run(["git", "add", "."], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "commit", "--quiet", "-m", "base"], cwd=self.root, check=True, capture_output=True)
        base = core.git_capture(self.root, ["rev-parse", "HEAD"])["stdout"].strip()
        self.write("src/service.py", "def run():\n    return 2\n")
        task = self.write_task("execution/active/EPIC-001-example/tasks/TASK-001.md", "TASK-001", "IN REVIEW")
        self.write(task, core.text(self.root, task).replace("BASE", base))
        self.write("tests/test_service.py", "def test_run():\n    assert run() == 2\n")
        result = lifecycle.review_packet(self.root, task)
        self.assertEqual(result["fingerprints"]["whole_implementation"],
                         core.snapshot(self.root, ["src/service.py", "tests/test_service.py"])["fingerprint"])
        self.assertIn("return 2", result["diffs"]["whole_implementation"]["diff"])
        self.assertEqual(result["diffs"]["production_surface"]["paths"], 1)
        args = ["--root", str(self.root), "review-packet", task]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(forge.main(args), 0)
        compact = json.loads(out.getvalue())
        self.assertEqual(out.getvalue().count("+    return 2"), 1)
        self.assertEqual(len(compact["diff_blocks"]), 2)
        self.assertEqual(result["fingerprints"], compact["fingerprints"])
        for surface, view in compact["diffs"].items():
            reconstructed = "".join(compact["diff_blocks"][i] for i in view["block_ids"])[:view["shown_chars"]]
            self.assertEqual(reconstructed, result["diffs"][surface]["diff"])
            self.assertEqual(view["diff_sha256"], core.digest(reconstructed.encode()))
        expanded = io.StringIO()
        with contextlib.redirect_stdout(expanded):
            self.assertEqual(forge.main(args + ["--format", "expanded"]), 0)
        self.assertEqual(json.loads(expanded.getvalue()), result)

        # The whole surface can cut the same patch earlier than the production view.
        changed = ["src/service.py", "tests/test_service.py"]
        production = ["tests/test_service.py"]
        limit = len(compact["diff_blocks"][0]) + 32
        shared = lifecycle._review_diffs(self.root, base, changed, production, True, limit)
        inline = lifecycle._review_diffs(self.root, base, changed, production, False, limit)
        self.assertTrue(shared["diffs"]["whole_implementation"]["truncated"])
        self.assertEqual(len(shared["diff_blocks"]), 2)
        for surface, view in shared["diffs"].items():
            shown = "".join(shared["diff_blocks"][i] for i in view["block_ids"])[:view["shown_chars"]]
            self.assertEqual(shown, inline["diffs"][surface]["diff"])
        content = core.text(self.root, task).replace("production_review_paths: [src/service.py]",
                                                     "production_review_paths: []")
        self.write(task, content)
        with self.assertRaisesRegex(core.ForgeError, "All changed paths must be supporting paths"):
            lifecycle.review_packet(self.root, task)
        content = content.replace("changed_paths: [src/service.py, tests/test_service.py]",
                                  "changed_paths: [tests/test_service.py]")
        self.write(task, content)
        packet = lifecycle.review_packet(self.root, task)
        production = packet["diffs"]["production_surface"]
        self.assertEqual(production["paths"], 0)
        self.assertEqual(production["diff"], "")
        self.assertEqual(production["untracked"], [])
        self.assertIn("assert run() == 2", packet["diffs"]["whole_implementation"]["diff"])
        evidence = lifecycle.evidence_check(self.root, task)
        surface = evidence["current"]["production_surface"]
        self.assertEqual(surface["verdict"], "current")
        self.assertEqual(surface["fingerprint"], packet["fingerprints"]["production_surface"])
        self.write(task, content.replace("  production_review_paths: []\n", ""))
        self.assertEqual(lifecycle.evidence_check(self.root, task)["current"]["production_surface"]["verdict"],
                         "insufficient")
        with self.assertRaisesRegex(core.ForgeError, "Missing recorded input"):
            lifecycle.review_packet(self.root, task)

    def test_documentation_only_review_packet_and_evidence_use_the_same_classification(self):
        subprocess.run(["git", "init", "--quiet"], cwd=self.root, check=True, capture_output=True)
        self.write("docs/guide.md", "# Guide\n")
        subprocess.run(["git", "add", "docs/guide.md"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t",
                        "commit", "--quiet", "-m", "base"], cwd=self.root, check=True, capture_output=True)
        base = core.git_capture(self.root, ["rev-parse", "HEAD"])["stdout"].strip()
        self.write("docs/guide.md", "# Updated guide\n")
        empty_fingerprint = core.digest(b"[]")
        whole_fingerprint = core.snapshot(self.root, ["docs/guide.md"])["fingerprint"]
        task = self.write_task("execution/active/EPIC-001-example/tasks/TASK-001.md", "TASK-001",
                               "AWAITING USER ACCEPTANCE", review_fp=empty_fingerprint,
                               testing_fp=whole_fingerprint)
        content = core.text(self.root, task).replace("BASE", base).replace(
            "changed_paths: [src/service.py, tests/test_service.py]", "changed_paths: [docs/guide.md]"
        ).replace(
            "production_review_paths: [src/service.py]", "production_review_paths: []"
        ).replace(
            "supporting_evidence_paths: [tests/test_service.py]", "supporting_evidence_paths: [docs/guide.md]"
        )
        self.write(task, content)

        packet = lifecycle.review_packet(self.root, task, compact=True)
        self.assertEqual(packet["fingerprints"]["production_surface"], empty_fingerprint)
        self.assertEqual(packet["diffs"]["production_surface"]["block_ids"], [])
        self.assertIn("+# Updated guide", packet["diff_blocks"][0])
        evidence = lifecycle.evidence_check(self.root, task)
        self.assertEqual(evidence["review_freshness"]["verdict"], "fresh")
        self.assertEqual(evidence["testing_currency"]["verdict"], "fresh")

        self.write("docs/guide.md", "# Revised guide\n")
        evidence = lifecycle.evidence_check(self.root, task)
        self.assertEqual(evidence["review_freshness"]["verdict"], "fresh")
        self.assertEqual(evidence["testing_currency"]["verdict"], "stale")

        self.write(task, content.replace("supporting_evidence_paths: [docs/guide.md]",
                                         "supporting_evidence_paths: {docs/guide.md: true}"))
        with self.assertRaisesRegex(core.ForgeError, "review_packet.supporting_evidence_paths"):
            lifecycle.review_packet(self.root, task)
        evidence = lifecycle.evidence_check(self.root, task)
        self.assertEqual(evidence["review_freshness"]["verdict"], "insufficient")

    def test_shared_diff_preserves_surface_specific_renames_and_literal_untracked_paths(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

        git("init", "--quiet")
        git("config", "diff.renames", "true")
        self.write("old.txt", "unchanged contents\n")
        git("add", "old.txt")
        git("-c", "user.name=fixture", "-c", "user.email=fixture@example.org", "commit", "-qm", "base")
        git("mv", "old.txt", "new.txt")
        self.write("untracked [1].txt", "selected")
        self.write("untracked 1.txt", "outside scope")
        changed = ["old.txt", "new.txt", "untracked [1].txt"]
        packet = lifecycle._review_diffs(self.root, "HEAD", changed, ["new.txt"], True)
        views = packet["diffs"]
        whole = "".join(packet["diff_blocks"][i] for i in views["whole_implementation"]["block_ids"])
        production = "".join(packet["diff_blocks"][i] for i in views["production_surface"]["block_ids"])
        self.assertIn("rename from old.txt", whole)
        self.assertIn("new file mode", production)
        self.assertEqual(views["whole_implementation"]["untracked"], ["untracked [1].txt"])
        self.assertEqual(core.digest(whole.encode()), views["whole_implementation"]["diff_sha256"])
        self.assertEqual(core.digest(production.encode()), views["production_surface"]["diff_sha256"])

    def test_checks_new_packet_is_accepted_by_executor(self):
        self.write("check.py", "print('ok')")
        output = ".ai/local/checks-focused.json"
        result = runtime.checks_new(self.root, output, "task", ["check.py"], "focused",
                                    [sys.executable, "check.py"], 10, cacheable=True, inputs_complete=True)
        self.assertEqual(result["checks"], 1)
        packet = json.loads((self.root / output).read_text(encoding="utf-8"))
        self.assertTrue(runtime.checks(self.root, packet, True)["passed"])
        runtime.checks_new(self.root, output, "task", ["check.py"], "second", [sys.executable, "check.py"], 10)
        with self.assertRaisesRegex(core.ForgeError, "already present"):
            runtime.checks_new(self.root, output, "task", ["check.py"], "focused", [sys.executable, "check.py"], 10)

    def test_role_assignment_embeds_contract_once_without_echo(self):
        self.consumer()
        self.write(".ai/local/assignment.md", "Review TASK-001 against its acceptance criteria.")
        instructions = core.load_yaml(self.root, ".ai/framework/agents/reviewer.yaml")["instructions"]
        relative = runtime.compose_role_prompt(self.root, "reviewer", ".ai/local/assignment.md")
        composed = core.text(self.root, relative)
        self.assertEqual(composed.count(instructions), 1)
        self.assertIn("# Assignment", composed)
        self.assertIn("Review TASK-001", composed)
        (self.root / relative).unlink()
        self.write(".ai/framework/agents/reviewer.yaml", "schema_version: 1\nid: reviewer\n")
        with self.assertRaisesRegex(core.ForgeError, "instructions"):
            runtime.compose_role_prompt(self.root, "reviewer", ".ai/local/assignment.md")

    def test_cli_role_assignment_removes_transient_prompt(self):
        config = self.consumer()
        config["role_execution"]["mode"] = "claude_with_codex"
        config["models"]["codex"]["agents"]["reviewer"] = {"model": "project-review", "reasoning_effort": "xhigh"}
        self.write(".ai/project.yaml", core.canonical(config))
        self.write(".ai/local/assignment.md", "Assignment text")
        instructions = core.load_yaml(self.root, ".ai/framework/agents/reviewer.yaml")["instructions"]
        with patch.object(runtime, "role", return_value={"valid_output": True, "exit_code": 0}) as fake:
            code = forge.main(["--root", str(self.root), "role", "--orchestrator", "claude",
                               "--role", "reviewer", "--assignment-file", ".ai/local/assignment.md"])
        self.assertEqual(code, 0)
        prompt = fake.call_args[0][3]
        self.assertEqual(prompt.count(instructions), 1)
        self.assertIn("Assignment text", prompt)
        self.assertEqual(fake.call_args[0][4:6], ("project-review", "xhigh"))
        self.assertIsNone(fake.call_args[0][6])
        self.assertEqual(list((self.root / ".ai/local").glob("role-prompt-*.md")), [])

    def test_cli_next_id_json(self):
        self.seed_backlog()
        self.write("investigations/INV-0002.md", "---\nid: INV-0002\noutcome: unresolved\n---\n")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = forge.main(["--root", str(self.root), "next-id", "--kind", "inv"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["next_id"], "INV-0003")


class ConformanceTests(Repository):
    def consumer_errors(self, seed_backlog=True):
        if seed_backlog and not (self.root / "BACKLOG.md").exists():
            self.write("BACKLOG.md", "## Epic Roadmap\n"
                       "| ID | Priority | Readiness | Status | Dependencies | Blocked by |\n"
                       "| --- | --- | --- | --- | --- | --- |\n")
        return core.validate(self.root, True)["errors"]

    def test_clean_project_without_consumer_artifacts_is_silent(self):
        self.consumer(False)
        self.assertEqual(self.consumer_errors(), [])

    def test_router_budget_and_claude_import(self):
        self.consumer(False)
        self.write("AGENTS.md", "\n".join(f"line {i}" for i in range(151)) + "\n")
        self.write("CLAUDE.md", "extra router copy\n")
        errors = " ".join(self.consumer_errors())
        self.assertIn("150-line router budget", errors)
        self.assertIn("exactly @AGENTS.md", errors)

    def test_generated_agent_bom_and_missing_frontmatter(self):
        self.consumer(False)
        (self.root / ".claude/agents").mkdir(parents=True, exist_ok=True)
        (self.root / ".claude/agents/bom.md").write_bytes(b"\xef\xbb\xbf---\nid: x\n---\nbody\n")
        (self.root / ".opencode/agents").mkdir(parents=True, exist_ok=True)
        (self.root / ".opencode/agents/plain.md").write_bytes(b"no frontmatter\n")
        errors = " ".join(self.consumer_errors())
        self.assertIn("UTF-8 BOM", errors)
        self.assertIn("frontmatter at byte zero", errors)

    def test_adr_index_parity_both_directions(self):
        self.consumer(False)
        self.write("decisions/ADR-001-cache.md", "---\nid: ADR-001\nstatus: ACCEPTED\n---\nUse a cache.\n")
        self.write("DECISIONS.md", "| ID | Status | Title |\n| --- | --- | --- |\n| ADR-009 | ACCEPTED | Ghost |\n")
        errors = " ".join(self.consumer_errors())
        self.assertIn("Unindexed ADR", errors)
        self.assertIn("Dangling ADR index entry: ADR-009", errors)

    def test_mutation_registry_structure(self):
        self.consumer(False)
        self.write("quality/mutation-testing/registry.yaml",
                   "schema_version: 1\nnext_id: MUT-0002\nruns: [MUT-0003]\n")
        errors = " ".join(self.consumer_errors())
        self.assertIn("next_id must exceed", errors)
        self.assertIn("Missing mutation run record: MUT-0003", errors)
        self.write("quality/mutation-testing/runs/MUT-0009.yaml", "schema_version: 1\nid: MUT-0009\n")
        errors = " ".join(self.consumer_errors())
        self.assertIn("Unregistered mutation run record: MUT-0009", errors)

    def test_plan_order_and_workflow_state_enforced(self):
        self.consumer(False)
        self.write("BACKLOG.md", "## Epic Roadmap\n| ID | Priority | Readiness | Status | Dependencies | Blocked by |\n| --- | --- | --- | --- | --- | --- |\n| EPIC-001 | P0 | READY | ACTIVE | — | — |\n")
        self.write("execution/active/EPIC-001-example/plan.md",
                   "---\ndocument_type: epic_plan\nepic_id: EPIC-001\ndocument_status: approved\n---\n"
                   "## Ordered Task Sequence\n| Order | Task |\n| --- | --- |\n| 1 | TASK-001 — First |\n")
        self.write("execution/active/EPIC-001-example/tasks/TASK-002.md",
                   "---\ndocument_type: task\nid: TASK-002\nepic_id: EPIC-001\nstatus: IN REVIEW\n---\nbody\n")
        errors = " ".join(self.consumer_errors())
        self.assertIn("Task absent from plan order: TASK-002", errors)
        self.assertIn("record the Workflow State block first", errors)

    def test_investigation_required_fields_and_sections(self):
        self.consumer(False)
        self.write("investigations/INV-0001.md", "---\ndocument_type: investigation\nid: INV-0001\noutcome: unresolved\n---\n# INV\n")
        errors = " ".join(self.consumer_errors())
        self.assertIn("missing frontmatter field subject", errors)
        self.assertIn("missing frontmatter field baseline_revision", errors)
        self.assertIn("Investigation missing section Question", errors)

    def write_intent(self, path="intents/INT-0001-exports.md", **overrides):
        front = {"document_type": "intent", "id": "INT-0001", "subject": "Data export",
                 "area": "backend", "origin": "conversation", "outcome": "accepted",
                 "created_at": "2026-09-12", "updated_at": "2026-09-12", "author": "user",
                 "promoted_to": None, "sources": [], "research_refs": []}
        front.update(overrides)
        headings = ["Problem and Motivation", "Proposed Outcome", "Affected Users and Systems",
                    "Constraints", "Considered Alternatives", "Open Questions", "Outcome History"]
        body = "---\n" + yaml.safe_dump(front, sort_keys=True).rstrip("\n") + "\n---\n\n# INT — Data export\n\n"
        body += "".join(f"## {heading}\n\ncontent\n\n" for heading in headings)
        return self.write(path, body)

    def test_intent_required_fields_sections_and_enums(self):
        self.consumer(False)
        self.write("intents/INT-0001-broken.md",
                   "---\ndocument_type: intent\nid: INT-0001\noutcome: discarded\norigin: email\n---\n# INT\n")
        errors = " ".join(self.consumer_errors())
        self.assertIn("missing frontmatter field subject", errors)
        self.assertIn("missing frontmatter field author", errors)
        self.assertIn("Intent missing section Problem and Motivation", errors)
        self.assertIn("Invalid intent outcome", errors)
        self.assertIn("Invalid intent origin", errors)

    def test_intent_valid_record_with_resolvable_references_passes(self):
        self.consumer(False)
        self.write("BACKLOG.md", "## Epic Roadmap\n| ID | Priority | Readiness | Status | Dependencies | Blocked by |\n| --- | --- | --- | --- | --- | --- |\n| EPIC-001 | P0 | READY | PLANNED | — | — |\n")
        self.write("investigations/INV-0001-slow-export.md",
                   "---\ndocument_type: investigation\nid: INV-0001\nsubject: Slow export\narea: backend\n"
                   "outcome: unresolved\ncreated_at: 2026-09-12\nupdated_at: 2026-09-12\n"
                   "baseline_revision: HEAD\nrelevant_paths: []\nresearch_refs: []\n---\n# INV\n\n"
                   + "".join(f"## {heading}\n\ncontent\n\n" for heading in [
                       "Question", "Scope", "Investigation", "Evidence", "Causes",
                       "Conclusion", "Next Action", "Linked Work", "Outcome History"]))
        self.write_intent(promoted_to="EPIC-001", research_refs=["INV-0001"])
        self.assertEqual(self.consumer_errors(), [])

    def test_intent_promoted_to_and_research_refs_must_resolve(self):
        self.consumer(False)
        self.write_intent(promoted_to="EPIC-009", research_refs=["INV-0007"])
        errors = " ".join(self.consumer_errors())
        self.assertIn("Intent promoted_to target missing", errors)
        self.assertIn("Intent research_refs target missing: INV-0007", errors)

    def test_intent_oversized_record_is_advisory_only(self):
        self.consumer(False)
        path = self.write_intent()
        self.consumer_errors()
        path.write_text(path.read_text(encoding="utf-8") + "x" * 6500, encoding="utf-8")
        result = core.validate(self.root, True)
        self.assertTrue(result["passed"])
        self.assertIn("one-page bound", " ".join(result["advisory"]))


class MutationTests(Repository):
    def seeded(self, plan_status="approved", backlog_rows_extra="", task_status="TODO", active=False):
        if not (self.root / ".ai").exists():
            self.consumer(False)
        epic_status = "ACTIVE" if active else "PLANNED"
        workspace = "execution/active" if active else "execution/planned"
        self.write("BACKLOG.md", "## Epic Roadmap\n"
                  "| ID | Epic and intended outcome | Requirements | Sources | Research | Priority | Readiness | Dependencies | Status | Blocked by |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  f"| EPIC-001 | Example | TBD | — | — | P0 | READY | — | {epic_status} | — |\n"
                  f"{backlog_rows_extra}\n"
                  "## Defect Queue\n"
                  "| ID | Problem | Severity | User priority | Related requirement | Sources | Research | Status | Scheduled TASK |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  "| BUG-001 | Broken | medium | P1 | — | — | — | OPEN | — |\n")
        self.write(f"{workspace}/EPIC-001-example/plan.md",
                   f"---\ndocument_type: epic_plan\nepic_id: EPIC-001\ndocument_status: {plan_status}\n---\n# Plan\n")
        return self.write_task_with_state(f"{workspace}/EPIC-001-example/tasks/TASK-001.md", "TASK-001", task_status)

    def write_task_with_state(self, path, identity, status):
        self.write("service.txt", "checked implementation")
        fp = core.snapshot(self.root, ["service.txt"])["fingerprint"]
        content = (f"---\ndocument_type: task\nid: {identity}\nepic_id: EPIC-001\ndefinition_status: approved\n"
                   f"status: {status}\ndelivery_track: standard\nstarted_at:\n---\n\n# {identity} — Example\n\n"
                   "## Workflow State\n\n```yaml\ncurrent_gate: task_start\nimplementation_revision: 0\n"
                   "review_packet:\n  changed_paths: [service.txt]\n  production_review_paths: [service.txt]\n"
                   f"review:\n  outcome: CLEAN\n  production_fingerprint: {fp}\n"
                   f"testing:\n  outcome: passed\n  implementation_fingerprint: {fp}\n"
                   "```\n\n## Verification Plan\n\n- **Approach:** TDD\n"
                   "- **Fuzzing impact:** none\n- **Task fuzz smoke:** none\n\n"
                   "## Implementation Summary\n\n- **Base revision:** BASE\n- **Revision:** 0\n\n"
                   "## Iteration History\n\n| Revision | Date | Trigger | Summary | Evidence invalidated |\n"
                   "| --- | --- | --- | --- | --- |\n| 0 | 2026-01-01 | Task definition approved | Initial | — |\n\n"
                   "## User Acceptance\n\n- **Decision:** pending\n- **Accepted by:** <User or role>\n"
                   "- **Accepted at:** pending\n- **Notes:** <Compact acceptance note>\n")
        self.write(path, content)
        return path

    def test_inv_create_scaffolds_and_rejects_duplicate_path(self):
        self.seeded()
        preview = lifecycle.inv_create(self.root, "Slow login", "auth", ["src/login.py"])
        self.assertTrue(preview["changes"][0]["new_file"])
        applied = lifecycle.inv_create(self.root, "Slow login", "auth", ["src/login.py"],
                                       apply_token=preview["preview_token"])
        self.assertEqual(applied["applied"], ["investigations/INV-0001-slow-login.md"])
        content = core.text(self.root, "investigations/INV-0001-slow-login.md")
        self.assertIn("id: INV-0001", content)
        self.assertIn('subject: "Slow login"', content)
        self.assertIn("src/login.py", content)
        self.assertIn("no Git repository; working tree only", content)
        second = lifecycle.inv_create(self.root, "Slow login", "auth")
        self.assertTrue(second["changes"][0]["new_file"])
        self.assertIn("INV-0002", second["changes"][0]["path"])
        with patch.object(lifecycle, "next_id", return_value={"next_id": "INV-0001"}):
            with self.assertRaisesRegex(core.ForgeError, "already exists"):
                lifecycle.inv_create(self.root, "Slow login", "auth")

    def test_backlog_add_bug_preserves_unrelated_bytes_and_escapes_pipes(self):
        self.seeded(backlog_rows_extra="| EPIC-002 | Other | TBD | — | — | P1 | OUTLINE | — | PLANNED | — |")
        before_epic_section = core.text(self.root, "BACKLOG.md").split("## Defect Queue")[0]
        preview = lifecycle.backlog_add_bug(self.root, "Crash on | pipe", "high", "P0", research="INV-0001")
        token = preview["preview_token"]
        lifecycle.backlog_add_bug(self.root, "Crash on | pipe", "high", "P0", research="INV-0001", apply_token=token)
        after = core.text(self.root, "BACKLOG.md")
        self.assertIn("| BUG-002 | Crash on \\| pipe | high | P0 | — | — | INV-0001 | OPEN | — |", after)
        self.assertEqual(after.split("## Defect Queue")[0], before_epic_section)
        row = next(r for r in core.defect_rows(self.root) if r["ID"] == "BUG-002")
        self.assertEqual(row["Problem"], "Crash on | pipe")
        self.assertEqual(row["Status"], "OPEN")

    def test_backlog_update_row_changes_only_named_cells(self):
        self.seeded()
        before = core.text(self.root, "BACKLOG.md")
        preview = lifecycle.backlog_update_row(self.root, "BUG-001", {"Status": "SCHEDULED", "Scheduled TASK": "TASK-001"})
        lifecycle.backlog_update_row(self.root, "BUG-001", {"Status": "SCHEDULED", "Scheduled TASK": "TASK-001"},
                                     apply_token=preview["preview_token"])
        after = core.text(self.root, "BACKLOG.md")
        row = core.defect_rows(self.root)[0]
        self.assertEqual((row["Status"], row["Scheduled TASK"]), ("SCHEDULED", "TASK-001"))
        self.assertEqual(row["Problem"], "Broken")
        original_lines = before.splitlines()
        updated_lines = after.splitlines()
        changed = [i for i, (a, b) in enumerate(zip(original_lines, updated_lines)) if a != b]
        self.assertEqual(len(changed), 1)

    def test_backlog_update_row_moves_row_before_target(self):
        self.seeded(backlog_rows_extra="| EPIC-002 | Other | TBD | — | — | P1 | OUTLINE | — | PLANNED | — |\n| EPIC-003 | Third | TBD | — | — | P2 | OUTLINE | — | PLANNED | — |")
        preview = lifecycle.backlog_update_row(self.root, "EPIC-003", {}, move_before="EPIC-001")
        lifecycle.backlog_update_row(self.root, "EPIC-003", {}, move_before="EPIC-001",
                                     apply_token=preview["preview_token"])
        order = [row["ID"] for row in core.backlog_rows(self.root)]
        self.assertEqual(order, ["EPIC-003", "EPIC-001", "EPIC-002"])

    def test_transition_task_legal_and_mechanical_preconditions(self):
        task = self.seeded(active=True)
        with self.assertRaisesRegex(core.ForgeError, "Invalid target status"):
            lifecycle.transition_task(self.root, task, "FINISHED")
        with self.assertRaisesRegex(core.ForgeError, "Forbidden transition"):
            lifecycle.transition_task(self.root, task, "IN TESTING")
        preview = lifecycle.transition_task(self.root, task, "IN PROGRESS")
        lifecycle.transition_task(self.root, task, "IN PROGRESS", apply_token=preview["preview_token"])
        content = core.text(self.root, task)
        self.assertIn("status: IN PROGRESS", content)
        self.assertIn("current_gate: implementation", content)
        self.assertTrue(core.frontmatter(content)["started_at"])
        other = self.write_task_with_state("execution/active/EPIC-001-example/tasks/TASK-002.md", "TASK-002", "TODO")
        with self.assertRaisesRegex(core.ForgeError, "Single-writer"):
            lifecycle.transition_task(self.root, other, "IN PROGRESS")

    def test_unrelated_task_transition_preserves_diagnosable_mutation_registry_error(self):
        task = self.seeded(active=True)
        registry = self.write("quality/mutation-testing/registry.yaml",
                              "schema_version: 1\nnext_id: MUT-0002\nruns: [MUT-0001]\n")
        before = registry.read_bytes()
        preview = lifecycle.transition_task(self.root, task, "IN PROGRESS")
        lifecycle.transition_task(self.root, task, "IN PROGRESS", apply_token=preview["preview_token"])
        self.assertEqual(core.frontmatter(core.text(self.root, task))["status"], "IN PROGRESS")
        self.assertEqual(registry.read_bytes(), before)
        self.assertEqual(core.validate(self.root, project=True)["errors"], ["Missing mutation run record: MUT-0001"])

    def test_transition_epic_rolls_back_row_byte_identically_on_validation_failure(self):
        extra = "| EPIC-002 | Busy | TBD | — | — | P1 | READY | — | ACTIVE | — |"
        self.seeded(backlog_rows_extra=extra)
        before = core.text(self.root, "BACKLOG.md")
        preview = lifecycle.transition_epic(self.root, "EPIC-001", "ACTIVE")
        with self.assertRaisesRegex(core.ForgeError, "validation failed"):
            lifecycle.transition_epic(self.root, "EPIC-001", "ACTIVE", apply_token=preview["preview_token"])
        self.assertEqual(core.text(self.root, "BACKLOG.md"), before)

    def test_epic_start_happy_path_and_rollback(self):
        self.seeded()
        preview = lifecycle.epic_start(self.root, "EPIC-001")
        result = lifecycle.epic_start(self.root, "EPIC-001", apply_token=preview["preview_token"])
        self.assertTrue((self.root / "execution/active/EPIC-001-example").is_dir())
        self.assertFalse((self.root / "execution/planned/EPIC-001-example").exists())
        self.assertEqual(next(r for r in core.backlog_rows(self.root) if r["ID"] == "EPIC-001")["Status"], "ACTIVE")
        self.assertEqual(result["moved"], ["execution/active/EPIC-001-example"])

        # Failure case: an orphan planned workspace fails post-move validation and rolls everything back.
        shutil.rmtree(self.root / "execution/active/EPIC-001-example")
        self.seeded()
        self.write("execution/planned/EPIC-009-orphan/plan.md",
                   "---\ndocument_type: epic_plan\nepic_id: EPIC-009\ndocument_status: approved\n---\n# Orphan\n")
        before_backlog = core.text(self.root, "BACKLOG.md")
        preview = lifecycle.epic_start(self.root, "EPIC-001")
        with self.assertRaisesRegex(core.ForgeError, "validation failed"):
            lifecycle.epic_start(self.root, "EPIC-001", apply_token=preview["preview_token"])
        self.assertTrue((self.root / "execution/planned/EPIC-001-example").is_dir())
        self.assertFalse((self.root / "execution/active/EPIC-001-example").exists())
        self.assertEqual(core.text(self.root, "BACKLOG.md"), before_backlog)

    def test_epic_branch_is_bound_at_start_and_checked_after_switch(self):
        self.seeded()
        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True)

        git("init", "--quiet", "-b", "main")
        git("-c", "user.name=Forge Test", "-c", "user.email=t@example.com",
            "commit", "--allow-empty", "-m", "Base")
        branch = "epic/EPIC-001-example"
        git("switch", "-c", branch)
        preview = lifecycle.epic_start(self.root, "EPIC-001", branch=branch)
        git("switch", "main")
        with self.assertRaisesRegex(core.ForgeError, "expects Git branch"):
            lifecycle.epic_start(self.root, "EPIC-001", preview["preview_token"], branch=branch)
        git("switch", branch)
        lifecycle.epic_start(self.root, "EPIC-001", preview["preview_token"], branch=branch)
        task = "execution/active/EPIC-001-example/tasks/TASK-001.md"
        ctx = core.task_context(self.root, "TASK-001")
        self.assertEqual(ctx["plan"]["metadata"]["git_branch"], branch)
        self.assertEqual(ctx["git"]["branch"], branch)
        self.assertFalse(ctx["errors"])
        for checkout in (["main"], ["--detach", "HEAD"]):
            git("switch", *checkout)
            self.assertIn("expects Git branch", " ".join(core.task_context(self.root, "TASK-001")["errors"]))
            with self.assertRaisesRegex(core.ForgeError, "expects Git branch"):
                lifecycle.transition_task(self.root, task, "IN PROGRESS")
            with self.assertRaisesRegex(core.ForgeError, "expects Git branch"):
                lifecycle.commit_scoped(self.root, task, authorized=True)
            self.assertEqual(core.git_capture(self.root, ["diff", "--cached", "--name-only"])["stdout"], "")
        git("switch", branch)
        self.assertIn("preview_token", lifecycle.transition_task(self.root, task, "IN PROGRESS"))

    def test_epic_start_preconditions(self):
        extra = "| EPIC-002 | Dep | TBD | — | — | P1 | READY | — | PLANNED | — |"
        task = self.seeded(backlog_rows_extra=extra)
        original = core.text(self.root, "BACKLOG.md")
        blocked = original.replace("| EPIC-001 | Example | TBD | — | — | P0 | READY | — | PLANNED | — |",
                                   "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | PLANNED | EPIC-002 |")
        self.write("BACKLOG.md", blocked)
        with self.assertRaisesRegex(core.ForgeError, "blocked"):
            lifecycle.epic_start(self.root, "EPIC-001")
        with_dependency = original.replace("| EPIC-001 | Example | TBD | — | — | P0 | READY | — | PLANNED | — |",
                                           "| EPIC-001 | Example | TBD | — | — | P0 | READY | EPIC-002 | PLANNED | — |")
        self.write("BACKLOG.md", with_dependency)
        with self.assertRaisesRegex(core.ForgeError, "Dependency not satisfied"):
            lifecycle.epic_start(self.root, "EPIC-001")

    def test_epic_complete_moves_to_completed(self):
        self.seeded()
        start = lifecycle.epic_start(self.root, "EPIC-001")
        lifecycle.epic_start(self.root, "EPIC-001", apply_token=start["preview_token"])
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace(
            "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | ACTIVE | — |",
            "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | AWAITING EPIC ACCEPTANCE | — |"))
        scratch = self.write(".ai/local/scratch/EPIC-001/output.txt", "temporary")
        other = self.write(".ai/local/scratch/EPIC-002/output.txt", "active")
        preview = lifecycle.epic_complete(self.root, "EPIC-001")
        self.assertTrue(scratch.exists())
        self.assertEqual(preview["local_cleanup"]["files"], 1)
        result = lifecycle.epic_complete(self.root, "EPIC-001", apply_token=preview["preview_token"])
        self.assertEqual(result["local_cleanup"]["deleted"], 1)
        self.assertFalse(scratch.exists())
        self.assertFalse(scratch.parent.exists())
        self.assertTrue(other.exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(forge.main(["--root", str(self.root), "local-clean", "--epic", "EPIC-001"]), 0)
            with self.assertRaises(core.ForgeError):
                forge.main(["--root", str(self.root), "local-clean", "--epic", "EPIC-002"])
        self.assertTrue((self.root / "execution/completed/EPIC-001-example").is_dir())
        # Terminal row leaves the live Backlog and lands verbatim in the archive.
        self.assertFalse(any(r["ID"] == "EPIC-001" for r in core.backlog_rows(self.root)))
        archived = core.archived_backlog_rows(self.root, "Epic Roadmap")
        self.assertEqual(archived[0]["cells"]["Status"], "COMPLETED")
        self.assertEqual(archived[0]["cells"]["ID"], "EPIC-001")
        self.assertEqual(len(preview["changes"]), 2)

    def test_accept_record_appends_history_and_resolves_scheduled_bug(self):
        task = self.seeded(active=True)
        self._to_acceptance(task)
        with self.assertRaisesRegex(core.ForgeError, "accepting user"):
            lifecycle.accept_record(self.root, task, "", "decision")
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace(
            "| BUG-001 | Broken | medium | P1 | — | — | — | OPEN | — |",
            "| BUG-001 | Broken | medium | P1 | — | — | — | SCHEDULED | TASK-001 |\n| BUG-002 | Other | low | P2 | — | — | — | OPEN | — |"))
        preview = lifecycle.accept_record(self.root, task, "user", "chat decision 2026-09-09", notes="looks good",
                                          resolve_bug="BUG-001")
        lifecycle.accept_record(self.root, task, "user", "chat decision 2026-09-09", notes="looks good",
                                resolve_bug="BUG-001", apply_token=preview["preview_token"])
        content = core.text(self.root, task)
        self.assertIn("status: DONE", content)
        self.assertIn("**Decision:** accepted", content)
        self.assertIn("chat decision 2026-09-09; looks good", content)
        self.assertIn("accepted by user (chat decision 2026-09-09)", content)
        # Resolution archives BUG-001; the unrelated OPEN bug stays live.
        bugs = {row["ID"]: row["Status"] for row in core.defect_rows(self.root)}
        self.assertEqual(bugs, {"BUG-002": "OPEN"})
        archived = {row["cells"]["ID"]: row["cells"]["Status"] for row in core.archived_backlog_rows(self.root, "Defect Queue")}
        self.assertEqual(archived, {"BUG-001": "RESOLVED"})

    def test_accept_record_requires_awaiting_status(self):
        task = self.seeded()
        with self.assertRaisesRegex(core.ForgeError, "AWAITING USER ACCEPTANCE"):
            lifecycle.accept_record(self.root, task, "user", "decision")

    def _to_acceptance(self, task):
        for target in ("IN PROGRESS", "IN REVIEW", "IN TESTING", "AWAITING USER ACCEPTANCE"):
            lifecycle.transition_task(self.root, task, target,
                                      apply_token=lifecycle.transition_task(self.root, task, target)["preview_token"])

    def test_accept_record_rejected_delivery_requires_recorded_followup(self):
        task = self.seeded(active=True)
        self._to_acceptance(task)
        self.write(task, core.text(self.root, task).replace("## Iteration History",
                   "## User Validation\n\n| Date | Scope | Result | Feedback and disposition |\n"
                   "| --- | --- | --- | --- |\n"
                   "| 2026-01-02 | behavior | changes requested | wrong output despite green tests |\n\n"
                   "## Process Follow-up\n\n"
                   "- **Root cause:** <task_ambiguity/missing_repo_context/missing_acceptance_criterion/weak_test_oracle/rule_drift/other, or —>\n"
                   "- **Fix target:** <skill/template_field/contract/neutral_instruction/regression_test/no_process_change, or —>\n"
                   "- **Disposition:** <pending/applied/declined, or —>\n"
                   "- **Rationale:** <Why this cause and target; a decline records its rationale; or —>\n\n"
                   "## Iteration History"))
        with self.assertRaisesRegex(core.ForgeError, "rejected or corrected delivery requires a recorded Process Follow-up"):
            lifecycle.accept_record(self.root, task, "user", "decision")
        for kwargs, message in (
            ({"followup_root_cause": "bogus", "followup_fix_target": "regression_test"}, "Invalid process follow-up root cause"),
            ({"followup_fix_target": "regression_test"}, "requires a root cause"),
            ({"followup_root_cause": "weak_test_oracle", "followup_fix_target": "bogus"}, "Invalid process follow-up fix target"),
            ({"followup_root_cause": "weak_test_oracle", "followup_disposition": "pending"}, "requires a fix target"),
        ):
            with self.assertRaisesRegex(core.ForgeError, message):
                lifecycle.accept_record(self.root, task, "user", "decision", **kwargs)
        inputs = {"followup_root_cause": "weak_test_oracle", "followup_fix_target": "regression_test",
                  "followup_rationale": "oracle accepted wrong output"}
        preview = lifecycle.accept_record(self.root, task, "user", "decision", **inputs)
        lifecycle.accept_record(self.root, task, "user", "decision", apply_token=preview["preview_token"], **inputs)
        updated = core.text(self.root, task)
        self.assertIn("status: DONE", updated)
        self.assertIn("**Root cause:** weak_test_oracle", updated)
        self.assertIn("**Fix target:** regression_test", updated)
        self.assertIn("**Disposition:** pending", updated)
        self.assertIn("**Rationale:** oracle accepted wrong output", updated)

    def test_accept_record_clean_and_legacy_followup_paths(self):
        task = self.seeded(active=True)
        self._to_acceptance(task)
        preview = lifecycle.accept_record(self.root, task, "user", "decision")
        lifecycle.accept_record(self.root, task, "user", "decision", apply_token=preview["preview_token"])
        self.assertIn("status: DONE", core.text(self.root, task))
        self.assertNotIn("Process Follow-up", core.text(self.root, task))

        task2 = self.write_task_with_state("execution/active/EPIC-001-example/tasks/TASK-002.md",
                                           "TASK-002", "AWAITING USER ACCEPTANCE")
        clean = {"followup_fix_target": "no_process_change", "followup_rationale": "clean acceptance"}
        preview = lifecycle.accept_record(self.root, task2, "user", "decision", **clean)
        lifecycle.accept_record(self.root, task2, "user", "decision", apply_token=preview["preview_token"], **clean)
        updated = core.text(self.root, task2)
        self.assertIn("status: DONE", updated)
        self.assertIn("**Root cause:** —", updated)
        self.assertIn("**Fix target:** no_process_change", updated)
        self.assertIn("**Rationale:** clean acceptance", updated)

        task3 = self.write_task_with_state("execution/active/EPIC-001-example/tasks/TASK-003.md",
                                           "TASK-003", "AWAITING USER ACCEPTANCE")
        self.write(task3, core.text(self.root, task3).replace("## Iteration History",
                   "## User Validation\n\n| Date | Scope | Result | Feedback and disposition |\n"
                   "| --- | --- | --- | --- |\n"
                   "| 2026-01-02 | behavior | changes requested | wrong output |\n\n"
                   "## Iteration History"))
        preview = lifecycle.accept_record(self.root, task3, "user", "decision")
        lifecycle.accept_record(self.root, task3, "user", "decision", apply_token=preview["preview_token"])
        self.assertIn("status: DONE", core.text(self.root, task3))

    def test_commit_scoped_policy_and_exclusions(self):
        self.consumer(False)
        subprocess.run(["git", "init", "--quiet"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.root, check=True, capture_output=True)
        config = core.load_yaml(self.root, ".ai/templates/project.yaml")
        config["role_execution"]["mode"] = "native_subagents"
        task = self.write_task_with_state("execution/active/EPIC-001-example/tasks/TASK-001.md", "TASK-001",
                                          "AWAITING USER ACCEPTANCE")
        content = core.text(self.root, task).replace("[service.txt]", "[src/a.py]")
        self.write(task, content)
        self.write("src/a.py", "print('a')\n")
        self.write("unrelated.txt", "user work\n")
        self.write(".ai/project.yaml", core.canonical(config))
        report = lifecycle.commit_scoped(self.root, task, authorized=True)
        self.assertFalse(report["committed"])
        self.assertIn("manual policy", report["reason"])
        config["git"] = {"policy": "auto_commit_after_acceptance"}
        self.write(".ai/project.yaml", core.canonical(config))
        with self.assertRaisesRegex(core.ForgeError, "DONE"):
            lifecycle.commit_scoped(self.root, task, authorized=True)
        content = _set_status(core.text(self.root, task), "DONE")
        self.write(task, content)
        report = lifecycle.commit_scoped(self.root, task, authorized=True)
        self.assertTrue(report["committed"])
        self.assertIn("src/a.py", report["scoped"])
        self.assertIn("unrelated.txt", report["excluded_unrelated"])
        committed_files = core.git_capture(self.root, ["show", "--name-only", "--pretty=format:", "HEAD"])["stdout"]
        self.assertIn("src/a.py", committed_files)
        self.assertNotIn("unrelated.txt", committed_files)
        unstaged = core.git_capture(self.root, ["status", "--porcelain"])["stdout"]
        self.assertIn("unrelated.txt", unstaged)


class ArchiveTests(Repository):
    def seeded(self, epic_status="PLANNED", bugs="| BUG-001 | Broken | medium | P1 | — | — | — | OPEN | — |",
               active=False):
        if not (self.root / ".ai").exists():
            self.consumer(False)
        status = "ACTIVE" if active else epic_status
        self.write("BACKLOG.md", "## Epic Roadmap\n"
                  "| ID | Epic and intended outcome | Requirements | Sources | Research | Priority | Readiness | Dependencies | Status | Blocked by |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  f"| EPIC-001 | Example | TBD | — | — | P0 | READY | — | {status} | — |\n"
                  "## Defect Queue\n"
                  "| ID | Problem | Severity | User priority | Related requirement | Sources | Research | Status | Scheduled TASK |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  f"{bugs}\n")
        if active:
            self.write("execution/active/EPIC-001-example/plan.md",
                       "---\ndocument_type: epic_plan\nepic_id: EPIC-001\ndocument_status: approved\n---\n# Plan\n")
            self.write("execution/active/EPIC-001-example/tasks/TASK-001.md",
                       "---\ndocument_type: task\nid: TASK-001\nepic_id: EPIC-001\nstatus: DONE\n"
                       "delivery_track: standard\n---\n# TASK-001 — Example\n\n## Workflow State\n\n```yaml\n"
                       "current_gate: done\nimplementation_revision: 1\nreview_packet:\n  changed_paths: [src/a.py]\n"
                       "  production_review_paths: [src/a.py]\n  supporting_evidence_paths: [tests/a.py]\n"
                       "```\n\n## Verification Plan\n\n- **Fuzzing impact:** none\n"
                       "- **Task fuzz smoke:** not applicable, no fuzzable boundary\n\n"
                       "## Implementation Summary\n\n- **Base revision:** BASE\n- **Revision:** 1\n")

    def test_archive_append_creates_and_extends_year_sections(self):
        header = "| ID | Problem | Status |\n| --- | --- | --- |\n"
        first = core.archive_append(None, "2026", "Defect Queue", header.splitlines()[0] + "\n",
                                    header.splitlines()[1] + "\n", "| BUG-001 | Broken | RESOLVED |")
        self.assertIn("# Backlog Archive", first)
        self.assertIn("## 2026", first)
        self.assertIn("### Defect Queue", first)
        second = core.archive_append(first, "2026", "Defect Queue", header.splitlines()[0] + "\n",
                                     header.splitlines()[1] + "\n", "| BUG-002 | Crash | RESOLVED |")
        self.assertIn("### Epic Roadmap", core.archive_append(
            second, "2026", "Epic Roadmap", "| ID | Status |\n", "| --- | --- |\n", "| EPIC-001 | COMPLETED |"))
        cross_year = core.archive_append(second, "2027", "Defect Queue", header.splitlines()[0] + "\n",
                                         header.splitlines()[1] + "\n", "| BUG-003 | Hang | RESOLVED |")
        years = [line for line in cross_year.splitlines() if line.startswith("## ")]
        self.assertEqual(years, ["## 2026", "## 2027"])
        records = core.archive_records(cross_year)
        self.assertEqual([r["cells"]["ID"] for r in records], ["BUG-001", "BUG-002", "BUG-003"])
        self.assertEqual(records[-1]["year"], "2027")

    def test_next_id_archive_bounds_bug_and_epic_allocation(self):
        self.seeded(bugs="| BUG-003 | Broken | medium | P1 | — | — | — | OPEN | — |")
        core.archive_append  # documented helper used below through the file write
        self.write("BACKLOG-ARCHIVE.md", "# Backlog Archive\n\n## 2026\n\n### Defect Queue\n"
                  "| ID | Problem | Severity | User priority | Related requirement | Sources | Research | Status | Scheduled TASK |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  "| BUG-0010 | Old | low | P2 | — | — | — | RESOLVED | — |\n")
        result = lifecycle.next_id(self.root, "bug")
        self.assertEqual(result["next_id"], "BUG-0011")
        self.assertIn("BACKLOG.md", result["scanned"])
        self.assertIn("BACKLOG-ARCHIVE.md", result["scanned"])
        epic = lifecycle.next_id(self.root, "epic")
        self.assertEqual(epic["next_id"], "EPIC-002")

    def test_validate_flags_terminal_live_rows_and_archive_shape(self):
        self.seeded(epic_status="COMPLETED",
                    bugs="| BUG-001 | Broken | medium | P1 | — | — | — | RESOLVED | — |")
        errors = core.conformance_errors(self.root, {})
        self.assertTrue(any("Terminal Epic row in live Backlog: EPIC-001" in error for error in errors))
        self.assertTrue(any("Terminal Bug row in live Backlog: BUG-001" in error for error in errors))
        self.assertTrue(any("archive-row --id EPIC-001" in error for error in errors))
        self.write("BACKLOG-ARCHIVE.md", "# Backlog Archive\n\n## twenty26\n\n### Defect Queue\n"
                  "| ID | Status |\n| --- | --- |\n| BUG-001 | OPEN |\n")
        errors = core.conformance_errors(self.root, {})
        self.assertTrue(any("Archive year section" in error for error in errors))
        self.assertTrue(any("Non-terminal archived row: BUG-001 is OPEN" in error for error in errors))

    def test_backlog_archive_row_backfills_legacy_and_refuses_nonterminal(self):
        self.seeded(epic_status="COMPLETED")
        preview = lifecycle.backlog_archive_row(self.root, "EPIC-001")
        self.assertEqual([change["path"] for change in preview["changes"]], ["BACKLOG.md", "BACKLOG-ARCHIVE.md"])
        lifecycle.backlog_archive_row(self.root, "EPIC-001", apply_token=preview["preview_token"])
        self.assertFalse(any(row["ID"] == "EPIC-001" for row in core.backlog_rows(self.root)))
        archived = core.archived_backlog_rows(self.root, "Epic Roadmap")
        self.assertEqual(archived[0]["cells"]["ID"], "EPIC-001")
        self.assertEqual(archived[0]["cells"]["Status"], "COMPLETED")
        with self.assertRaisesRegex(core.ForgeError, "Only terminal rows"):
            lifecycle.backlog_archive_row(self.root, "BUG-001")  # OPEN stays live
        with self.assertRaisesRegex(core.ForgeError, "Row not found"):
            lifecycle.backlog_archive_row(self.root, "BUG-999")

    def test_update_row_terminal_status_archives_and_rejects_extra_sets(self):
        self.seeded(bugs="| BUG-001 | Broken | medium | P1 | — | — | — | SCHEDULED | TASK-001 |")
        with self.assertRaisesRegex(core.ForgeError, "archives the row"):
            lifecycle.backlog_update_row(self.root, "BUG-001", {"Status": "RESOLVED", "Problem": "Worse"})
        preview = lifecycle.backlog_update_row(self.root, "BUG-001", {"Status": "RESOLVED"})
        lifecycle.backlog_update_row(self.root, "BUG-001", {"Status": "RESOLVED"}, apply_token=preview["preview_token"])
        self.assertEqual(core.defect_rows(self.root), [])
        self.assertEqual(core.archived_backlog_rows(self.root, "Defect Queue")[0]["cells"]["Status"], "RESOLVED")

    def test_stale_preview_rejected_when_archive_changes(self):
        self.seeded(bugs="| BUG-001 | Broken | medium | P1 | — | — | — | SCHEDULED | TASK-001 |")
        preview = lifecycle.backlog_update_row(self.root, "BUG-001", {"Status": "RESOLVED"})
        self.write("BACKLOG-ARCHIVE.md", "# Backlog Archive\n\n## 2026\n")
        with self.assertRaisesRegex(core.ForgeError, "Stale preview"):
            lifecycle.backlog_update_row(self.root, "BUG-001", {"Status": "RESOLVED"},
                                         apply_token=preview["preview_token"])
        self.assertEqual(len(core.defect_rows(self.root)), 1)

    def test_transition_epic_cancelled_archives_row(self):
        self.seeded(epic_status="PLANNED")
        preview = lifecycle.transition_epic(self.root, "EPIC-001", "CANCELLED")
        lifecycle.transition_epic(self.root, "EPIC-001", "CANCELLED", apply_token=preview["preview_token"])
        self.assertEqual(core.backlog_rows(self.root), [])
        self.assertEqual(core.archived_backlog_rows(self.root, "Epic Roadmap")[0]["cells"]["Status"], "CANCELLED")

    def test_epic_completion_skips_changed_cleanup_without_losing_acceptance(self):
        self.seeded(active=True)
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace(
            "| ACTIVE |", "| AWAITING EPIC ACCEPTANCE |"))
        preview = lifecycle.epic_complete(self.root, "EPIC-001")
        late = self.write(".ai/local/scratch/EPIC-001/late.txt", "new")
        result = lifecycle.epic_complete(self.root, "EPIC-001", preview["preview_token"])
        self.assertTrue(result["local_cleanup"]["warnings"])
        self.assertTrue(late.exists())
        self.assertTrue((self.root / "execution/completed/EPIC-001-example").is_dir())

    def test_epic_rollback_restores_backlog_and_removes_new_archive(self):
        task = self.seeded(active=True)
        # An orphan planned workspace fails post-write validation, forcing full rollback.
        self.write("execution/planned/EPIC-009-orphan/plan.md",
                   "---\ndocument_type: epic_plan\nepic_id: EPIC-009\ndocument_status: approved\n---\n# Orphan\n")
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace(
            "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | ACTIVE | — |",
            "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | AWAITING EPIC ACCEPTANCE | — |"))
        before = core.text(self.root, "BACKLOG.md")
        scratch = self.write(".ai/local/scratch/EPIC-001/output.txt", "temporary")
        preview = lifecycle.epic_complete(self.root, "EPIC-001")
        with self.assertRaisesRegex(core.ForgeError, "validation failed"):
            lifecycle.epic_complete(self.root, "EPIC-001", apply_token=preview["preview_token"])
        self.assertTrue(scratch.exists())
        self.assertEqual(core.text(self.root, "BACKLOG.md"), before)
        self.assertFalse((self.root / "BACKLOG-ARCHIVE.md").exists())
        self.assertTrue((self.root / "execution/active/EPIC-001-example").is_dir())

    def test_epic_start_dependency_satisfied_from_archive(self):
        self.seeded(epic_status="PLANNED",
                    bugs="| BUG-001 | Broken | medium | P1 | — | — | — | OPEN | — |")
        self.write("execution/planned/EPIC-001-example/plan.md",
                   "---\ndocument_type: epic_plan\nepic_id: EPIC-001\ndocument_status: approved\n---\n# Plan\n")
        self.write("BACKLOG-ARCHIVE.md", "# Backlog Archive\n\n## 2025\n\n### Epic Roadmap\n"
                  "| ID | Epic and intended outcome | Requirements | Sources | Research | Priority | Readiness | Dependencies | Status | Blocked by |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  "| EPIC-000 | Prior | TBD | — | — | P0 | READY | — | COMPLETED | — |\n")
        blocked = core.text(self.root, "BACKLOG.md").replace(
            "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | PLANNED | — |",
            "| EPIC-001 | Example | TBD | — | — | P0 | READY | EPIC-000 | PLANNED | — |")
        self.write("BACKLOG.md", blocked)
        preview = lifecycle.epic_start(self.root, "EPIC-001")  # Archived COMPLETED dependency satisfies the gate.
        lifecycle.epic_start(self.root, "EPIC-001", apply_token=preview["preview_token"])
        self.assertEqual(next(row for row in core.backlog_rows(self.root) if row["ID"] == "EPIC-001")["Status"], "ACTIVE")

    def test_archive_all_moves_every_legacy_terminal_row_in_one_transaction(self):
        self.seeded(epic_status="COMPLETED",
                    bugs="| BUG-001 | Broken | medium | P1 | — | — | — | RESOLVED | — |\n"
                         "| BUG-002 | Open | low | P2 | — | — | — | OPEN | — |")
        self.write("BACKLOG.md", core.text(self.root, "BACKLOG.md").replace(
            "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | COMPLETED | — |",
            "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | COMPLETED | — |\n"
            "| EPIC-002 | Old thing | TBD | — | — | P2 | READY | — | CANCELLED | — |"))
        preview = lifecycle.backlog_archive_all(self.root)
        self.assertEqual([change["path"] for change in preview["changes"]], ["BACKLOG.md", "BACKLOG-ARCHIVE.md"])
        result = lifecycle.backlog_archive_all(self.root, apply_token=preview["preview_token"])
        self.assertEqual(result["operation"], "backlog-archive-all")
        self.assertEqual([row["ID"] for row in core.backlog_rows(self.root)], [])
        self.assertEqual([row["ID"] for row in core.defect_rows(self.root)], ["BUG-002"])
        archived_epics = {row["cells"]["ID"]: row["cells"]["Status"]
                          for row in core.archived_backlog_rows(self.root, "Epic Roadmap")}
        self.assertEqual(archived_epics, {"EPIC-001": "COMPLETED", "EPIC-002": "CANCELLED"})
        self.assertEqual([row["cells"]["ID"] for row in core.archived_backlog_rows(self.root, "Defect Queue")],
                         ["BUG-001"])

    def test_archive_all_reports_when_nothing_to_archive(self):
        self.seeded()
        report = lifecycle.backlog_archive_all(self.root)
        self.assertNotIn("preview_token", report)
        self.assertEqual(report["terminal_rows"], [])
        self.assertIn("nothing to archive", report["note"])
        self.assertFalse((self.root / "BACKLOG-ARCHIVE.md").exists())

    def test_archive_all_stale_preview_rejected(self):
        self.seeded(epic_status="COMPLETED")
        preview = lifecycle.backlog_archive_all(self.root)
        self.write("BACKLOG-ARCHIVE.md", "# Backlog Archive\n\n## 2026\n")
        with self.assertRaisesRegex(core.ForgeError, "Stale preview"):
            lifecycle.backlog_archive_all(self.root, apply_token=preview["preview_token"])
        self.assertEqual(len(core.backlog_rows(self.root)), 1)

    def _git_commit(self, message, dates=None):
        environment = dict(os.environ, **dates) if dates else dict(os.environ)
        for command in (["git", "add", "BACKLOG.md"],
                        ["git", "commit", "-m", message]):
            completed = subprocess.run(command, cwd=self.root, capture_output=True, env=environment)
            self.assertEqual(completed.returncode, 0, completed.stderr.decode("utf-8", "replace"))

    def test_stale_rows_report_is_mechanical_and_read_only(self):
        self.seeded()
        subprocess.run(["git", "init", "--quiet"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.root, check=True, capture_output=True)
        old = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00"}
        before = core.text(self.root, "BACKLOG.md")
        self._git_commit("legacy rows", old)
        self.write("BACKLOG.md", before.replace(
            "| BUG-001 | Broken | medium | P1 | — | — | — | OPEN | — |",
            "| BUG-001 | Broken | medium | P1 | — | — | — | OPEN | — |\n"
            "| BUG-002 | Fresh | low | P3 | — | — | — | OPEN | — |"))
        self._git_commit("fresh row")
        report = lifecycle.backlog_stale_rows(self.root, older_than=30)
        # Both rows from the old commit are mechanically stale; only the fresh row is not.
        self.assertEqual([item["id"] for item in report["stale"]], ["EPIC-001", "BUG-001"])
        self.assertTrue(all(item["age_days"] > 30 for item in report["stale"]))
        self.assertTrue(all(item["last_changed"].startswith("2026-01-01") for item in report["stale"]))
        self.assertEqual(report["fresh"], 1)  # BUG-002 changed now
        self.assertEqual(report["unknown"], [])
        self.assertEqual(core.text(self.root, "BACKLOG.md").splitlines(), before.replace(
            "| BUG-001 | Broken | medium | P1 | — | — | — | OPEN | — |",
            "| BUG-001 | Broken | medium | P1 | — | — | — | OPEN | — |\n"
            "| BUG-002 | Fresh | low | P3 | — | — | — | OPEN | — |").splitlines())

    def test_stale_rows_without_git_history_reports_unknown(self):
        self.seeded()
        report = lifecycle.backlog_stale_rows(self.root, older_than=90)
        self.assertEqual(report["stale"], [])
        self.assertEqual({item["id"] for item in report["unknown"]}, {"EPIC-001", "BUG-001"})
        self.assertEqual(report["fresh"], 0)
        with self.assertRaisesRegex(core.ForgeError, "non-negative"):
            lifecycle.backlog_stale_rows(self.root, older_than=-1)


class SearchIndexTests(Repository):
    def seeded(self):
        self.write("investigations/INV-0001-auth-latency.md",
                   "---\ndocument_type: investigation\nid: INV-0001\nsubject: Auth latency spikes\narea: auth\n"
                   "outcome: unresolved\ncreated_at: \"2026-08-01\"\nupdated_at: \"2026-08-02\"\n---\n"
                   "# INV-0001 — Auth latency spikes\n\nLogin latency spikes traced to token refresh storms.\n")
        self.write("intents/INT-0001-faster-login.md",
                   "---\ndocument_type: intent\nid: INT-0001\nsubject: Faster login\narea: auth\noutcome: promoted\n"
                   "created_at: \"2026-07-01\"\npromoted_to: EPIC-002\n---\n# INT-0001 — Faster login\n\n")
        self.write("decisions/ADR-001-token-cache.md",
                   "---\nid: ADR-001\ntitle: Cache auth tokens\nstatus: ACCEPTED\ncreated_at: \"2026-06-01\"\n---\n"
                   "# ADR-001 — Cache auth tokens\n\nDecision: cache tokens to cut latency.\n")
        self.write("execution/completed/EPIC-002-login/tasks/TASK-003.md",
                   "---\ndocument_type: task\nid: TASK-003\nepic_id: EPIC-002\nstatus: DONE\n---\n"
                   "# TASK-003 — Token cache\n\nImplemented the token cache; latency dropped.\n")
        self.write("BACKLOG.md", "## Epic Roadmap\n"
                  "| ID | Epic and intended outcome | Requirements | Sources | Research | Priority | Readiness | Dependencies | Status | Blocked by |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  "| EPIC-002 | Login latency fix | TBD | — | — | P0 | READY | — | PLANNED | — |\n\n"
                  "## Defect Queue\n"
                  "| ID | Problem | Severity | User priority | Related requirement | Sources | Research | Status | Scheduled TASK |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  "| BUG-007 | Login latency warning | low | P2 | — | — | — | OPEN | — |\n")
        self.write("BACKLOG-ARCHIVE.md", "# Backlog Archive\n\n## 2026\n\n### Defect Queue\n"
                  "| ID | Problem | Severity | User priority | Related requirement | Sources | Research | Status | Scheduled TASK |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                  "| BUG-003 | Stale latency alert | low | P3 | — | — | — | RESOLVED | — |\n")

    def _dump(self):
        import forge_index
        conn = forge_index._connect(self.root)
        try:
            return conn.execute("SELECT path, id, kind, sha256 FROM records ORDER BY path").fetchall()
        finally:
            conn.close()

    def test_query_ranks_pointers_across_kinds_without_bodies(self):
        self.seeded()
        result = index.query(self.root, "latency")
        kinds = {item["kind"] for item in result["results"]}
        self.assertTrue({"INV", "BUG", "TASK"} <= kinds)
        for item in result["results"]:
            self.assertTrue(item["id"] and item["path"])
            self.assertIsInstance(item["score"], float)
            self.assertTrue(item["snippet"] is None or len(item["snippet"]) < 400)
        self.assertIn("read the canonical file", result["note"])
        paths = {item["path"] for item in result["results"]}
        self.assertIn("investigations/INV-0001-auth-latency.md", paths)

    def test_query_filters_kind_area_and_since(self):
        self.seeded()
        only_auth = index.query(self.root, "latency auth", area="auth")
        self.assertTrue(only_auth["results"])
        self.assertTrue(all(("INV" == item["kind"]) or ("INT" == item["kind"]) for item in only_auth["results"]))
        archived_bug = index.query(self.root, "stale latency", kinds=["BUG"])
        self.assertEqual([item["id"] for item in archived_bug["results"]], ["BUG-003"])
        recent = index.query(self.root, "latency", since="2026-08-01")
        self.assertTrue(all(item["id"] != "ADR-001" for item in recent["results"]))

    def test_reconcile_picks_up_edits_and_removals(self):
        self.seeded()
        index.reconcile(self.root)
        self.write("investigations/INV-0001-auth-latency.md",
                   core.text(self.root, "investigations/INV-0001-auth-latency.md")
                   .replace("token refresh storms", "database connection pool exhaustion"))
        hit = index.query(self.root, "connection pool")
        self.assertTrue(any(item["id"] == "INV-0001" for item in hit["results"]))
        (self.root / "investigations/INV-0001-auth-latency.md").unlink()
        gone = index.query(self.root, "refresh storms")
        self.assertFalse(any(item["id"] == "INV-0001" for item in gone["results"]))
        self.assertLess(len(self._dump()), 7)

    def test_rebuild_is_deterministic_and_recovers_from_loss_and_corruption(self):
        self.seeded()
        first = index.rebuild(self.root)
        dump_one = self._dump()
        second = index.rebuild(self.root)
        self.assertEqual(dump_one, self._dump())
        self.assertEqual(first["total"], second["total"])
        (self.root / ".ai/local/index.db").unlink()
        recovered = index.query(self.root, "latency")
        self.assertEqual(recovered["freshness"]["status"], "current")
        self.assertEqual(self._dump(), dump_one)
        (self.root / ".ai/local/index.db").write_bytes(b"not a database at all")
        again = index.query(self.root, "latency")
        self.assertEqual(again["freshness"]["status"], "current")
        self.assertTrue(again["results"])

    def test_equal_size_edit_with_preserved_mtime_refreshes_every_source_shape(self):
        self.seeded()
        index.reconcile(self.root)
        expected = {"ADR-001", "EPIC-002", "BUG-007", "BUG-003"}
        for name in ("decisions/ADR-001-token-cache.md", "BACKLOG.md", "BACKLOG-ARCHIVE.md"):
            path = self.root / name
            stamp = path.stat()
            path.write_bytes(path.read_bytes().replace(b"latency", b"refresh"))
            os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertFalse(index.status(self.root)["fresh"])
        hit = index.query(self.root, "refresh", kinds=["ADR", "EPIC", "BUG"])
        self.assertEqual({row["id"] for row in hit["results"]}, expected)
        old = index.query(self.root, "latency", kinds=["ADR", "EPIC", "BUG"])
        self.assertEqual(old["results"], [])
        self.assertEqual(old["freshness"]["updated"], 0)

    def test_unreadable_source_excluded_until_it_can_be_verified_again(self):
        self.seeded()
        index.reconcile(self.root)
        path = self.root / "BACKLOG.md"
        original = path.read_bytes()
        path.write_bytes(b"\xff")
        hit = index.query(self.root, "latency", kinds=["BUG"])
        self.assertEqual([row["id"] for row in hit["results"]], ["BUG-003"])
        self.assertEqual(hit["freshness"]["status"], "incomplete")
        self.assertIn("BACKLOG.md", hit["freshness"]["errors"][0])
        self.assertFalse(index.status(self.root)["fresh"])
        path.write_bytes(original)
        recovered = index.query(self.root, "latency", kinds=["BUG"])
        self.assertEqual(recovered["freshness"]["status"], "current")
        self.assertEqual({row["id"] for row in recovered["results"]}, {"BUG-003", "BUG-007"})

    def test_fts5_unavailability_is_reported_not_swallowed(self):
        self.seeded()

        class RefusingConnection:
            def __init__(self, inner):
                self._inner = inner

            def execute(self, sql, *args):
                if "fts5" in sql.lower():
                    raise sqlite3.OperationalError("no such module: fts5")
                return self._inner.execute(sql, *args)

            def close(self):
                self._inner.close()

            def commit(self):
                self._inner.commit()

        original_connect = forge_index_sqlite.connect

        def refusing_connect(*args, **kwargs):
            return RefusingConnection(original_connect(*args, **kwargs))

        with patch.object(forge_index_sqlite, "connect", refusing_connect):
            with self.assertRaisesRegex(core.ForgeError, "FTS5"):
                index.reconcile(self.root)
        report = index.status(self.root)
        self.assertIsNotNone(report)

    def test_cli_query_and_index_subcommands(self):
        self.seeded()
        tools = ROOT / ".ai" / "tools" / "forge.py"
        environment = dict(os.environ, PYTHONPATH=str(ROOT / ".ai" / "tools"))
        for arguments in (["index", "rebuild"], ["query", "latency", "--kind", "INV,BUG", "--limit", "5"],
                          ["index", "status"]):
            completed = subprocess.run([sys.executable, str(tools), *arguments],
                                       cwd=self.root, capture_output=True, timeout=120, env=environment)
            self.assertEqual(completed.returncode, 0, completed.stderr.decode("utf-8", "replace"))
            payload = json.loads(completed.stdout.decode("utf-8"))
            self.assertNotIn("error", payload)
            if arguments[0] == "query":
                self.assertTrue(payload["results"])


def _set_status(content, status):
    return re.sub(r"^status: .*$", f"status: {status}", content, count=1, flags=re.MULTILINE)


class AuthorizationTests(Repository):
    def test_grant_only_covers_unchanged_approved_task_before_expiry(self):
        task = "execution/active/EPIC-001/tasks/TASK-001.md"
        self.write(task, "---\nid: TASK-001\nstatus: TODO\ndefinition_status: approved\n---\nDo it\n")
        policy = {"mode": "bounded_task_starts", "decision_ref": "explicit decision", "approved_by": "user",
                  "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                  "task_starts": [{"task_path": task, "definition_fingerprint": core.snapshot(self.root, [task])["fingerprint"]}]}
        self.write(".ai/project.yaml", core.canonical({"automation": {"authorization": policy}}))
        result = forge.authorization(self.root, task)
        self.assertTrue(result["authorized"])
        self.assertEqual(result["grants"], ["Task Start only"])
        self.write(task, core.text(self.root, task) + "Scope changed\n")
        self.assertFalse(forge.authorization(self.root, task)["authorized"])
        policy["expires_at"] = "2020-01-01T00:00:00Z"
        self.write(".ai/project.yaml", core.canonical({"automation": {"authorization": policy}}))
        with self.assertRaises(core.ForgeError):
            forge.authorization(self.root, task)


class ProjectRulesTests(Repository):
    def declare(self, body):
        self.write(".ai/custom/rules.yaml", body)

    def test_validate_accepts_project_carrying_rules_template(self):
        self.consumer(False)
        self.declare(core.text(ROOT, ".ai/templates/rules.yaml"))
        self.write("BACKLOG.md", "## Epic Roadmap\n"
                   "| ID | Epic and intended outcome | Requirements | Sources | Research | Priority | Readiness | Dependencies | Status | Blocked by |\n"
                   "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                   "## Defect Queue\n"
                   "| ID | Problem | Severity | User priority | Related requirement | Sources | Research | Status | Scheduled TASK |\n"
                   "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")
        result = core.validate(self.root, True)
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual(core.rules_check(self.root)["summary"]["declared"], 0)

    def test_rules_check_reports_violations_judgment_and_exclusions(self):
        self.consumer(False)
        self.declare(
            "schema_version: 1\nrules:\n"
            "  - id: no-any\n    statement: Never use any type.\n    kind: code\n"
            "    pattern: 'any'\n    scope: ['src/**']\n    exclusions: ['src/generated/**']\n"
            "  - id: short-notes\n    statement: Keep notes short.\n    kind: process\n    scope: ['.ai/**']\n")
        self.write("src/app.py", "first: any = None\nsecond: any = None\n")
        self.write("src/generated/api.py", "generated: any = None\n")
        self.write("src/util.py", "ok: int = 1\n")
        scope = ["src/app.py", "src/generated/api.py", "src/util.py", ".ai/custom/rules.yaml"]
        before = core.snapshot(self.root, scope)
        report = core.rules_check(self.root)
        self.assertEqual(before, core.snapshot(self.root, scope), "the drift check must write nothing")
        self.assertTrue(report["passed"], "raw pattern matches never fail the report")
        by_id = {entry["id"]: entry for entry in report["rules"]}
        self.assertEqual(by_id["no-any"]["status"], "violated")
        self.assertEqual(by_id["no-any"]["violation_count"], 2)
        self.assertEqual(by_id["no-any"]["violating_paths"], [{"path": "src/app.py", "violations": 2}])
        self.assertEqual(by_id["short-notes"]["status"], "judgment")
        self.assertEqual(by_id["short-notes"]["reason"], "no checkable pattern")
        self.assertEqual(report["requires_judgment"], ["short-notes"])
        self.assertEqual(report["summary"], {"declared": 2, "violated": 1, "clean": 0, "judgment": 1})

    def test_clean_scope_and_no_declared_rules(self):
        self.consumer(False)
        report = core.rules_check(self.root)
        self.assertEqual(report["note"], "no declared rules")
        self.assertEqual(report["rules"], [])
        self.declare("schema_version: 1\nrules:\n"
                     "  - id: no-any\n    statement: Never use any type.\n    kind: code\n"
                     "    pattern: 'any'\n    scope: ['src/**']\n")
        self.write("src/app.py", "ok: int = 1\n")
        entry = core.rules_check(self.root)["rules"][0]
        self.assertEqual(entry["status"], "clean")
        self.assertEqual(entry["violating_paths"], [])

    def test_rules_declaration_rejects_malformed_input(self):
        self.consumer(False)
        cases = [
            ("schema_version: 2\nrules: []\n", "schema_version 1"),
            ("schema_version: 1\nrules:\n  - id: 'bad id'\n    statement: x\n    kind: code\n    scope: ['src']\n", "stable id"),
            ("schema_version: 1\nrules:\n  - id: a\n    statement: x\n    kind: code\n    scope: ['src']\n"
             "  - id: a\n    statement: y\n    kind: code\n    scope: ['src']\n", "Duplicate rule id"),
            ("schema_version: 1\nrules:\n  - id: a\n    statement: x\n    kind: magic\n    scope: ['src']\n", "requires kind"),
            ("schema_version: 1\nrules:\n  - id: a\n    statement: x\n    kind: code\n    scope: []\n", "scope"),
            ("schema_version: 1\nrules:\n  - id: a\n    statement: x\n    kind: code\n    scope: ['../outside']\n", "traversal"),
            ("schema_version: 1\nrules:\n  - id: a\n    statement: x\n    kind: code\n    scope: ['src']\n    pattern: '('\n", "Invalid pattern"),
        ]
        for body, message in cases:
            self.declare(body)
            with self.assertRaisesRegex(core.ForgeError, message):
                core.rules_check(self.root)

    def test_statement_block_round_trips_and_keeps_patterns_out(self):
        rules = [{"id": "no-any", "statement": "Never use any type.", "kind": "code",
                  "pattern": "zz-internal-never", "scope": ["src"], "exclusions": []}]
        block = core.rules_statement_block(rules)
        self.assertEqual(block, "## Project Rules\n\n- no-any: Never use any type.\n")
        self.assertNotIn("zz-internal-never", block)
        self.assertEqual(core.router_rule_statements("# Router\n" + block + "## Other\n"),
                         {"no-any": "Never use any type."})
        self.assertEqual(core.rules_statement_block([]), "")

    def test_adapter_render_carries_statements_without_patterns(self):
        self.consumer(False)
        self.declare("schema_version: 1\nrules:\n"
                     "  - id: no-any\n    statement: Never use any type.\n    kind: code\n"
                     "    pattern: 'zz-internal-never'\n    scope: ['src/**']\n")
        self.write(".ai/custom/router-shared.md", "# Project rules\n\nKeep examples in Russian.\n")
        outputs, inputs = adapters.render(self.root / ".ai", self.root)
        router = outputs["AGENTS.md"].decode()
        self.assertIn("## Project Rules", router)
        self.assertIn("- no-any: Never use any type.", router)
        self.assertNotIn("zz-internal-never", router)
        self.assertIn("Keep examples in Russian.", router)
        self.assertIn(".ai/custom/rules.yaml", [item["path"] for item in inputs["files"]])
        self.declare("schema_version: 1\nrules: []\n")
        outputs, _ = adapters.render(self.root / ".ai", self.root)
        self.assertNotIn("## Project Rules", outputs["AGENTS.md"].decode())

    def test_validate_reports_drift_and_router_divergence(self):
        self.consumer(False)
        self.write("BACKLOG.md", "## Epic Roadmap\n"
                   "| ID | Epic and intended outcome | Requirements | Sources | Research | Priority | Readiness | Dependencies | Status | Blocked by |\n"
                   "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")
        self.declare("schema_version: 1\nrules:\n"
                     "  - id: no-any\n    statement: Never use any type.\n    kind: code\n"
                     "    pattern: 'any'\n    scope: ['src/**']\n")
        self.write("src/app.py", "first: any = None\n")
        result = core.validate(self.root, True)
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual(result["rule_drift"]["summary"]["violated"], 1)
        self.assertIn("project rule drift", result["coverage"])
        adapters.apply(self.root, adapters.preview(self.root)[0]["preview_token"])
        result = core.validate(self.root, True)
        self.assertTrue(result["passed"], result["errors"])
        self.declare("schema_version: 1\nrules:\n"
                     "  - id: no-any\n    statement: A different statement.\n    kind: code\n"
                     "    pattern: 'any'\n    scope: ['src/**']\n")
        result = core.validate(self.root, True)
        self.assertFalse(result["passed"])
        self.assertTrue(any("diverges" in error for error in result["errors"]), result["errors"])
        self.declare("schema_version: 1\nrules:\n"
                     "  - id: other-rule\n    statement: Something else.\n    kind: process\n    scope: ['.ai']\n")
        result = core.validate(self.root, True)
        self.assertTrue(any("missing from the router block" in error for error in result["errors"]), result["errors"])

    def test_cli_rules_subcommand_is_report_only(self):
        self.consumer(False)
        self.declare("schema_version: 1\nrules:\n"
                     "  - id: short-notes\n    statement: Keep notes short.\n    kind: process\n    scope: ['.ai']\n"
                     "  - id: no-any\n    statement: Never use any type.\n    kind: code\n"
                     "    pattern: 'any'\n    scope: ['src/**']\n")
        self.write("src/app.py", "first: any = None\n")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = forge.main(["--root", str(self.root), "rules"])
        self.assertEqual(code, 0, "raw pattern matches never block a gate")
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["summary"], {"declared": 2, "violated": 1, "clean": 0, "judgment": 1})


class ProcessFollowupTests(Repository):
    def backlog_active_epic(self):
        self.write("BACKLOG.md", "## Epic Roadmap\n"
                   "| ID | Epic and intended outcome | Requirements | Sources | Research | Priority | Readiness | Dependencies | Status | Blocked by |\n"
                   "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                   "| EPIC-001 | Example | TBD | — | — | P0 | READY | — | ACTIVE | — |\n")

    def followup_task(self, root_cause="weak_test_oracle", fix_target="regression_test",
                      disposition="pending", rationale="—"):
        self.write("execution/active/EPIC-001-example/tasks/TASK-001.md",
                   "---\ndocument_type: task\nid: TASK-001\nepic_id: EPIC-001\ndefinition_status: approved\n"
                   "status: DONE\ndelivery_track: standard\nstarted_at: 2026-01-01\n---\n\n# TASK-001 — Example\n\n"
                   "## Workflow State\n\n```yaml\ncurrent_gate: done\nimplementation_revision: 1\n"
                   "review_packet:\n  changed_paths: []\n  production_review_paths: []\n```\n\n"
                   "## Process Follow-up\n\n"
                   f"- **Root cause:** {root_cause}\n- **Fix target:** {fix_target}\n"
                   f"- **Disposition:** {disposition}\n- **Rationale:** {rationale}\n")

    def unapplied(self, result):
        return [note for note in result["advisory"] if "Unapplied process follow-up" in note]

    def test_unapplied_followup_is_advisory_and_never_blocks(self):
        self.consumer(False)
        self.write("BACKLOG.md", "## Epic Roadmap\n"
                   "| ID | Epic and intended outcome | Requirements | Sources | Research | Priority | Readiness | Dependencies | Status | Blocked by |\n"
                   "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")
        self.followup_task()
        result = core.validate(self.root, True)
        self.assertTrue(result["passed"], result["errors"])
        self.assertTrue(any("TASK-001" in note for note in self.unapplied(result)), result["advisory"])
        self.followup_task(disposition="applied", rationale="fix shipped in a separate change")
        self.assertFalse(self.unapplied(core.validate(self.root, True)))
        self.followup_task(disposition="declined", rationale="one-off mistake, no process change")
        self.assertFalse(self.unapplied(core.validate(self.root, True)))
        self.followup_task(fix_target="no_process_change", rationale="clean acceptance")
        self.assertFalse(self.unapplied(core.validate(self.root, True)))
        self.followup_task(root_cause="—", fix_target="—", disposition="—", rationale="—")
        self.assertFalse(self.unapplied(core.validate(self.root, True)))

    def test_epic_plan_followup_is_surfaced_too(self):
        self.consumer(False)
        self.backlog_active_epic()
        self.write("execution/active/EPIC-001-example/plan.md",
                   "---\ndocument_type: epic_plan\nepic_id: EPIC-001\ndocument_status: approved\n---\n# Plan\n\n"
                   "## Epic User Validation History\n\n"
                   "| Date | Validator | Scope | Result | Feedback or follow-up |\n"
                   "| --- | --- | --- | --- | --- |\n"
                   "| 2026-01-02 | user | epic acceptance | changes requested | wrong output |\n\n"
                   "### Process Follow-up\n\n"
                   "- **Root cause:** task_ambiguity\n- **Fix target:** template_field\n"
                   "- **Disposition:** pending\n- **Rationale:** —\n")
        result = core.validate(self.root, True)
        self.assertTrue(result["passed"], result["errors"])
        self.assertTrue(any("plan.md" in note for note in self.unapplied(result)), result["advisory"])


if __name__ == "__main__":
    unittest.main()
