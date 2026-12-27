"""End-to-end offline knowledge navigation in disposable repositories."""
import contextlib
import io
import json
import subprocess
from unittest.mock import patch

from test_python_tools import Repository
from evaluate_agent_knowledge import record
import forge
import forge_context as context
import forge_core as core
import forge_graph as graph
import forge_health as diagnostics
import forge_index as index
import forge_knowledge as knowledge
import forge_map
import forge_search


class KnowledgeNavigation(Repository):
    def setUp(self):
        super().setUp()
        self.path = "execution/active/EPIC-001-test/tasks/TASK-001.md"
        self.ref = "TASK-001#RF-01"
        self.finding = dict(id="RF-01", claim="Use the strict parser", applicability="config",
                            dependencies=[dict(path="config/file.txt", sha256=core.digest(b"v2"))],
                            status="verified", verified_at="2026-01-03", verified_revision="rev1",
                            evidence_refs=["tests/test_config.py"], recheck_when="format changes")
        self.save(self.finding)
        record(self.root, "intents/INT-0001.md", dict(id="INT-0001", document_type="intent",
               knowledge_refs=[dict(ref=self.ref, checked_revision="base", rationale="reuse")]), "# Use")
        self.write("config/file.txt", "v2")

    def save(self, *items):
        record(self.root, self.path, dict(document_type="task", id="TASK-001", epic_id="EPIC-001",
                                         reusable_findings=list(items)), "# Task\nFR-001")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=Tester", "-c", "user.email=t@example.org", *args],
                       cwd=self.root, capture_output=True, check=True)

    def cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(forge.main(["--root", str(self.root), *args]), 0)
        return json.loads(out.getvalue())

    def check(self):
        return knowledge.knowledge_check(self.root, self.ref)["findings"][0]

    def test_move_rebuild_delete_and_consumer(self):
        self.assertEqual(self.check()["verdict"], "unchanged")
        self.assertFalse((self.root / index.INDEX_PATH).exists())
        first = self.cli("query", self.ref)
        self.assertEqual([x["via"] for x in first["results"]], [["declares"], ["uses"]])
        self.assertEqual(first["results"][0]["line"], 2)
        (self.root / "execution/active").rename(self.root / "execution/completed")
        self.assertIn("completed", self.cli("knowledge-check", self.ref)["source"])
        current = index.query(self.root, self.ref, kinds=["TASK"])
        self.assertEqual(current["returned"], 1)
        self.assertIn("completed", current["results"][0]["path"])
        index.rebuild(self.root)
        self.assertEqual(current["results"], index.query(self.root, self.ref, kinds=["TASK"])["results"])
        (self.root / current["results"][0]["path"]).unlink()
        self.assertEqual(index.query(self.root, self.ref)["resolution"], "missing")
        self.assertEqual(graph.impact(self.root, self.ref)["records"], [])
        self.assertEqual(graph.impact(self.root, "config/file.txt")["knowledge"], [])

    def test_ambiguity_and_incomplete_coverage(self):
        self.save(self.finding, self.finding)
        with self.assertRaisesRegex(core.ForgeError, "Ambiguous"):
            self.check()
        self.assertEqual(index.query(self.root, self.ref)["resolution"], "ambiguous")
        self.assertIn(self.ref, graph.impact(self.root, self.ref)["ambiguous"])
        self.save(self.finding)
        self.write("investigations/INV-0002.md", "---\nbroken")
        self.assertEqual(index.query(self.root, self.ref)["resolution"], "incomplete")
        with self.assertRaisesRegex(core.ForgeError, "Incomplete"):
            self.check()

    def test_changed_files_reverse_links_and_roles(self):
        self.save(self.finding, dict(self.finding, id="RF-02"))
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        (self.root / "config/file.txt").unlink()
        report = graph.impact(self.root, changed=True)
        self.assertEqual(len(report["knowledge"]), 2)
        for stage, key, expected in (("review", "consumers", "INT-0001"),
                                     ("implementation", "inputs", "config/file.txt"),
                                     ("testing", "evidence", "tests/test_config.py")):
            pointers = context.knowledge_pointers(report, stage)
            self.assertIn(expected, pointers["findings"][0][key])
            self.assertNotIn(self.finding["claim"], core.canonical(pointers))
        self.assertEqual(self.check()["verdict"], "changed")
        self.assertTrue(graph.impact(self.root, "config/file.txt", limit=1)["knowledge_truncated"])

    def test_correction_chain_and_adr_direction(self):
        record(self.root, "investigations/INV-0001.md", dict(id="INV-0001", document_type="investigation",
               reusable_findings=[dict(self.finding, correction_of=self.ref)]), "# Correction")
        self.write("SPEC.md", "## FR-001\nConfig")
        self.write("decisions/ADR-001.md", "---\nid: ADR-001\nsuperseded_by: ADR-002\n---\n# Earlier")
        self.write("decisions/ADR-002.md", "---\nid: ADR-002\nsupersedes: [ADR-001]\nrelated_requirements: [FR-001]\n---\n# New")
        report = graph.impact(self.root, self.ref)
        self.assertEqual(report["knowledge"][0]["corrections"], ["INV-0001#RF-01"])
        self.assertIn("ADR-002", [r["id"] for r in report["contracts"]])
        self.assertEqual(self.check()["correction_refs"], ["INV-0001#RF-01"])
        self.assertEqual(self.check()["verdict"], "unknown")
        relation = graph.impact(self.root, "ADR-001")["related"][0]
        self.assertEqual((relation["relation"], relation["direction"]), ("supersedes", "in"))
        self.save(dict(self.finding, correction_of="INV-0001#RF-01"))
        self.assertIn("cycle", {r["code"] for r in diagnostics.health(self.root)["issues"]})

    def test_verification_binding_and_expiry(self):
        self.finding.update(generated_by="agent:writer", verified_by="process:ci", stale_after="2099-01-01T00:00:00Z")
        self.save(self.finding)
        fingerprint = self.check()["verification"]["content_sha256"]
        self.save(dict(self.finding, verified_sha256=fingerprint))
        self.assertTrue(self.check()["verification"]["bound"])
        self.assertTrue(self.check()["factual_reuse_candidate"])
        self.save(dict(self.finding, verified_sha256=fingerprint, claim="changed"))
        self.assertFalse(self.check()["factual_reuse_candidate"])
        for expiry in ("2001-01-01T00:00:00Z", "bad", "2029-01-01"):
            self.save(dict(self.finding, stale_after=expiry))
            self.assertEqual(self.check()["verdict"], "unknown")

    def test_health_compares_issue_identity_not_total(self):
        self.git("init", "-q")
        self.write("SPEC.md", "# Spec\n[Broken](old.md)")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.write("SPEC.md", "# Spec\n[Broken](new.md)")
        delta = self.cli("knowledge-health", "--base", "HEAD")
        self.assertEqual(delta["new"][0]["target"], "new.md")
        self.assertEqual(delta["resolved"][0]["target"], "old.md")
        self.assertEqual(diagnostics.health(self.root, "missing")["comparison"], "unknown")
        self.save(dict(self.finding, dependencies=[dict(path="missing.txt", sha256="absent")]))
        self.assertNotIn("missing_dependency", {r["code"] for r in diagnostics.health(self.root)["issues"]})

    def test_map_is_local_and_inert(self):
        self.save(dict(self.finding, dependencies=[dict(path="config/</script><img>.txt", sha256="absent")]))
        outcome = self.cli("knowledge-map", self.ref)
        html = core.text(self.root, outcome["path"])
        self.assertNotIn("</script><img>", html)
        self.assertNotIn("innerHTML", html)
        self.assertNotIn(self.finding["claim"], html)
        self.assertIn("INT-0001", html)
        self.assertIn("default-src 'none'", html)
        self.assertTrue(forge_map.export(self.root, self.ref, limit=1)["truncated"])

    def test_navigation_survey_is_only_a_suggestion(self):
        self.git("init", "-q")
        self.write("docs/guide.md", "---\ntitle: accrual\naliases: [начисление]\n---\n# Guide\nsrc/rules.py")
        self.write("src/rules.py", "pass")
        self.write(".gitignore", "docs/private.md\n")
        self.write("docs/private.md", "hidden")
        result = self.cli("navigation-suggest")
        self.assertEqual(result["navigation"], dict(documents=["docs/guide.md"], aliases={"accrual": ["начисление"]}))
        self.assertEqual(result["evidence"][0]["code"], ["src/rules.py"])
        self.assertFalse(index.query(self.root, "accrual", hybrid=True)["returned"])


class Retrieval(Repository):
    def setUp(self):
        super().setUp()
        self.write("SPEC.md", "## FR-101 First\npricingRule\n## FR-102 Second\npricingRule\n")
        self.write("docs/guide.md", "---\ndescription: миграция данных\n---\n# Guide\nconfigurationMigration")
        self.write(".ai/project.yaml", "navigation:\n  documents: [docs/guide.md]\n")

    def test_section_identity_metadata_and_filters(self):
        result = index.query(self.root, "pricingRule", hybrid=True)
        self.assertEqual([r["id"] for r in result["results"]], ["FR-101", "FR-102"])
        self.assertEqual([r["line"] for r in result["results"]], [1, 3])
        self.assertEqual(index.query(self.root, "миграция", hybrid=True)["results"][0]["via"], ["metadata"])
        self.assertFalse(index.query(self.root, "FR-103", hybrid=True)["returned"])
        self.assertFalse(index.query(self.root, "pricingRule", kinds=["ADR"], hybrid=True)["returned"])
        index.rebuild(self.root)
        self.assertEqual(result["results"], index.query(self.root, "pricingRule", hybrid=True)["results"])

    def test_fuzzy_incremental_cleanup_and_fallback(self):
        hit = index.query(self.root, "configuratoinMigration", hybrid=True)
        if hit["trigram"]:
            self.assertIn("fuzzy", hit["results"][0]["via"])
        self.write("docs/guide.md", "# Guide\nsomethingelse")
        self.assertFalse(index.query(self.root, "configuratoinMigration", hybrid=True)["returned"])
        with patch.object(forge_search, "enable_tri", return_value=False):
            self.assertEqual(index.query(self.root, "somethingelse", hybrid=True)["returned"], 1)

    def test_contracts_use_their_own_filters(self):
        result = index.query_observed(self.root, "strict", kinds=["INV"], area="x", since="2026-01",
                                      contracts="pricingRule", hybrid=True)
        self.assertFalse(result["answers"][0]["results"])
        self.assertEqual(len(result["answers"][1]["results"]), 2)

    def test_relative_code_links_and_health(self):
        self.write("docs/guide.md", "# Setup\n[Implementation](../src/main.py#L12)")
        hit = graph.impact(self.root, "src/main.py")
        self.assertEqual(hit["related"][0]["relation"], "documents")
        self.assertEqual(diagnostics.health(self.root)["issues"][0]["code"], "missing_code_link")
        self.write("src/main.py", "pass")
        self.assertEqual(diagnostics.health(self.root)["issues"], [])
