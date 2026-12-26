"""Static analysis in isolated projects, with and without optional grammars."""
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_python_tools as fixtures
import forge_code as code
import forge_context as context
import forge_graph as graph
import forge_symbols as symbols


class Calls(fixtures.Repository):
    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=Forge", "-c", "user.email=forge@example.invalid",
                               *args], cwd=self.root, capture_output=True, check=True)

    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        self.write("src/app/pricing.py", "class Price:\n def fee(self): return 1\n def total(self): return self.fee()\n")
        self.write("src/app/service.py", "from .pricing import Price as P\ndef bill():\n p = P()\n return p.total()\n")
        self.write("src/other.py", "def fee(): pass\n")
        self.write("tests/test_price.py", "import app.service as svc\ndef test_bill(): svc.bill()\n")
        self.write("tests/test_other.py", "from other import fee\nfee()\n")
        self.write("SPEC.md", "# Billing\n## FR-012 Totals\nCheck " + chr(96) + "Price.fee" + chr(96))
        self.write("ARCHITECTURE.md", "# Pricing\nSee src/app/pricing.py and FR-012\n")
        self.git("add", "src", "tests", "SPEC.md", "ARCHITECTURE.md")
        self.git("commit", "-qm", "initial")

    def query(self, target, depth=4):
        return graph.impact(self.root, target, depth=depth, code=True)

    def test_scoped_calls_and_transitive_test(self):
        self.assertEqual(len(self.query("fee")["ambiguous"]), 2)
        self.assertFalse(self.query("fee")["analysis"]["callers"])
        result = self.query("src/app/pricing.py::Price.fee")["analysis"]
        self.assertEqual([r["id"] for r in result["callers"]], [
            "src/app/pricing.py::Price.total", "src/app/service.py::bill", "tests/test_price.py::test_bill"])
        self.assertEqual([r["call_line"] for r in result["callers"]], [3, 4, 2])
        self.assertEqual([t["path"] for t in result["tests"]], ["tests/test_price.py"])
        self.assertEqual(self.query("Price.fee", 2)["analysis"]["tests"], [])
        self.assertEqual(self.query("bill")["analysis"]["callees"][-1]["id"], "src/app/pricing.py::Price.fee")
        self.assertIn("FR-012", [d["id"] for d in result["documents"]])
        self.assertEqual(self.query("FR-012")["analysis"]["tests"][0]["path"], "tests/test_price.py")

    def test_symbol_only_document_and_cached_reference(self):
        self.write("ARCHITECTURE.md", "# Pricing")
        self.assertIn("tests/test_price.py", str(self.query("FR-012")["analysis"]["tests"]))
        self.write("SPEC.md", "## FR-012 Totals\nSee " + chr(96) + "src/other.py::fee" + chr(96))
        result = self.query("FR-012")
        self.assertEqual(result["code_index"]["parsed"], 0)
        self.assertEqual([r["path"] for r in result["analysis"]["tests"]], ["tests/test_other.py"])

    def test_file_preserves_internal_calls_and_qualified_constructors(self):
        self.write("src/client.py", "import app.pricing as api\ndef run(): return api.Price().fee()")
        report = self.query("src/app/pricing.py")
        self.assertIn("src/client.py::run", [r["id"] for r in report["analysis"]["callers"]])
        self.assertEqual(report["analysis"]["internal_calls"], [
            dict(id="src/app/pricing.py::Price.fee", via="src/app/pricing.py::Price.total", call_line=3)])
        self.assertIn("|calls|", code.mermaid(report))

    def test_cycles_and_parameter_shadowing(self):
        self.write("src/cycle.py", "def a(): b()\ndef b(): a()\ndef shadow(a): a()\n")
        result = self.query("a", 12)["analysis"]
        for key in ["callers", "callees"]:
            self.assertEqual([r["id"] for r in result[key]], ["src/cycle.py::b"])

    def test_types_inheritance_reexports_and_nested_imports(self):
        self.write("src/app/__init__.py", "from .pricing import Price\n")
        self.write("src/view.py", """from app import Price
class View(Price):
 def run(self): self.total()
def present(arg: Price): arg.total()
def render():
 from app import pricing as cost
 return cost.Price.total(None)
""")
        callers = self.query("Price.total")["analysis"]["callers"]
        self.assertTrue({"src/view.py::View.run", "src/view.py::present", "src/view.py::render"}
                        <= {r["id"] for r in callers})

    def test_cache_by_bytes_relinks_and_invalidates(self):
        self.assertEqual(self.query("bill")["code_index"]["parsed"], 5)
        with patch.object(symbols, "extract", side_effect=AssertionError):
            self.assertEqual(self.query("bill")["code_index"]["reused"], 5)
        path = self.root / "src/app/pricing.py"
        previous = path.stat()
        path.write_text(path.read_text().replace("total", "gross"), encoding="utf8")
        os.utime(path, (previous.st_atime, previous.st_mtime))
        result = self.query("Price.gross")
        self.assertEqual(result["code_index"]["parsed"], 1)
        self.assertEqual(result["analysis"]["callers"], [])
        self.write("src/app/pricing.py", "class Broken(")
        result = self.query("Price.gross")
        self.assertEqual(result["code_index"]["removed"], 1)
        self.assertIn("SyntaxError", str(result["errors"]))
        self.assertFalse(result["analysis"]["definitions"])

    def test_changed_including_deleted_and_new(self):
        self.write(".gitignore", ".ai/local/\nignored.py\n")
        self.write("ignored.py", "raise Exception()")
        self.write("src/new.py", "def new(): pass")
        self.write("SPEC.md", "# Billing\n## FR-012 Totals\nUpdate")
        self.git("add", "SPEC.md")
        (self.root / "src/app/pricing.py").unlink()
        result = graph.impact(self.root, changed=True, base="HEAD")
        self.assertIn("src/new.py", result["changed"])
        self.assertNotIn("ignored.py", result["changed"])
        self.assertIn("src/app/pricing.py", result["analysis"]["unindexed"])
        self.assertIn("tests/test_price.py", str(result["analysis"]["tests"]))
        self.assertEqual({d["action"] for d in result["analysis"]["documents"]}, {"also_changed", "review"})
        with self.assertRaises(code.ForgeError):
            graph.impact(self.root, changed=True, base="--help")

    def test_mermaid_cli_and_label_safety(self):
        report = self.query("Price.fee")
        report["analysis"]["files"].append('X"]\nclick n0 "foo')
        self.assertNotIn("\nclick", code.mermaid(report))
        proc = subprocess.run([sys.executable, str(fixtures.ROOT / ".ai/tools/forge.py"), "--root", str(self.root),
                               "impact", "Price.fee", "--format", "mermaid"], capture_output=True, check=True)
        self.assertIn(b"flowchart LR", proc.stdout)
        self.assertIn(b" -->|calls| ", proc.stdout)

    def test_fallback_is_visible_and_avoids_false_calls(self):
        self.write("src/x.ts", "export function total() {}")
        self.write("src/y.ts", "import {total} from './x'; total()")
        self.write("src/main.go", "package main")
        with patch.object(symbols, "parser", return_value=None):
            result = self.query("src/x.ts")
        self.assertEqual(result["code_index"]["engines"]["imports-only"], 2)
        self.assertEqual(result["code_index"]["engines"]["unavailable"], 1)
        self.assertEqual(result["analysis"]["importers"][0]["id"], "src/y.ts")
        self.assertFalse(result["analysis"]["callers"])

    @unittest.skipUnless(all(symbols.parser(t) for t in ("go", "ts", "tsx", "js")), "optional Tree-sitter")
    def test_real_grammars(self):
        self.write("src/calc.ts", "export const total = () => 1;")
        self.write("src/view.tsx", "import {total as sum} from './calc'; export function View(){return <i>{sum()}</i>}")
        self.write("src/page.js", "import {View} from './view'; export function render(){return View()}")
        self.write("go/calcs/fee.go", "package calcs\nfunc Cost() int {return 1}\n")
        self.write("go/view.go", 'package main\nimport c "example/go/calcs"\nfunc Display(){c.Cost()}\n')
        self.write("go/view_test.go", "package main\nfunc TestView(){Display()}\n")
        result = self.query("src/calc.ts::total")
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["analysis"]["callers"][-1]["id"], "src/page.js::render")
        self.assertEqual(self.query("Cost")["analysis"]["tests"][0]["id"], "go/view_test.go::TestView")


class Packet(fixtures.Repository):
    seeded = fixtures.MutationTests.seeded
    write_task_with_state = fixtures.MutationTests.write_task_with_state

    def test_first_page_includes_task_scoped_navigation(self):
        task = self.seeded(active=True)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        self.write(task, fixtures.core.text(self.root, task) + "\n## Goal\nImplement src/price.py for FR-007\n")
        self.write("src/price.py", "def total(): return 1")
        self.write("tests/test_total.py", "from price import total\ntotal()")
        self.write("SPEC.md", "## FR-007 Billing\n")
        result = context.packet(self.root, "TASK-001", role="implementer", budget=5)
        self.assertIn("src/price.py::total#L1", result["navigation"]["functions"])
        self.assertIn("tests/test_total.py", result["navigation"]["tests"])
        self.assertEqual(result["requirement_sections"][0]["id"], "FR-007")
        self.assertNotIn("navigation", context.packet(self.root, "TASK-001", role="implementer", offset=5))
