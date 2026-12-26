"""Static per-file facts. No project imports, code execution or network access."""
from __future__ import annotations

import ast
from functools import lru_cache
import posixpath
import re


def empty():
    return dict(defs={}, calls=[], imports=[], bindings={}, types={}, bases={})


def qualify(scope, name):
    return f"{scope}.{name}" if scope else name


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted(node.value)
        return qualify(base, node.attr) if base else None
    if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
        constructor = dotted(node.func)
        if constructor and constructor.rsplit(".", 1)[-1][:1].isupper():
            return constructor
    return None


class PythonFacts(ast.NodeVisitor):
    def __init__(self, path):
        self.data = empty()
        self.path = path
        self.scope = ""
        self.owner = ""

    def definition(self, node):
        previous, parent = self.scope, self.owner
        is_class = isinstance(node, ast.ClassDef)
        self.scope = qualify(previous, node.name)
        self.data["defs"][self.scope] = [node.lineno, node.end_lineno, "class" if is_class else "function"]
        if is_class:
            self.owner = self.scope
            self.data["bases"][self.scope] = [dotted(b) for b in node.bases if dotted(b)]
        else:
            args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            for arg in args:
                key = qualify(self.scope, arg.arg)
                self.data["types"][key] = dotted(arg.annotation) or ""
            if parent and previous == parent and args and args[0].arg in ("self", "cls"):
                self.data["types"][qualify(self.scope, args[0].arg)] = parent
        for child in node.body:
            self.visit(child)
        self.scope, self.owner = previous, parent

    visit_ClassDef = visit_FunctionDef = visit_AsyncFunctionDef = definition

    def bind(self, alias, module, attr=""):
        self.data["imports"].append(module)
        if alias:
            self.data["bindings"][qualify(self.scope, alias)] = [module, attr]

    def visit_Import(self, node):
        for a in node.names:
            self.bind(a.asname or a.name, a.name.replace(".", "/"))

    def visit_ImportFrom(self, node):
        module = (node.module or "").replace(".", "/")
        if node.level:
            parent = posixpath.dirname(self.path)
            module = posixpath.normpath(posixpath.join(parent, "../" * (node.level - 1), module))
        for a in node.names:
            self.bind(a.asname or a.name, module, a.name)
            self.data["imports"].append(posixpath.normpath(posixpath.join(module, a.name)))

    def visit_Assign(self, node):
        if isinstance(node.value, ast.Call):
            for target in node.targets:
                name, value = dotted(target), dotted(node.value.func)
                if name and value:
                    if name.startswith("self.") and self.owner:
                        name = qualify(self.owner, name[5:])
                    else:
                        name = qualify(self.scope, name)
                    self.data["types"][name] = value
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if isinstance(node.target, ast.Name) and dotted(node.annotation):
            self.data["types"][qualify(self.scope, node.target.id)] = dotted(node.annotation)
        self.generic_visit(node)

    def visit_Call(self, node):
        expr = dotted(node.func)
        if expr:
            self.data["calls"].append([self.scope, expr, node.lineno])
        self.generic_visit(node)


@lru_cache(maxsize=4)
def parser(ext):
    """Optional preinstalled wheels only. A missing grammar must not block other languages."""
    try:
        from tree_sitter import Language, Parser
        if ext == "go":
            from tree_sitter_go import language
        elif ext == "tsx":
            from tree_sitter_typescript import language_tsx as language
        elif ext == "ts":
            from tree_sitter_typescript import language_typescript as language
        else:
            from tree_sitter_javascript import language
        return Parser(Language(language()))
    except (ImportError, OSError, TypeError, ValueError):
        return None


def engine(path):
    ext = path.rsplit(".", 1)[-1]
    if ext == "py":
        return "ast"
    if parser(ext):
        return "tree-sitter"
    return "unavailable" if ext == "go" else "imports-only"


def js_module(path, target):
    stem = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
    return re.sub(r"\.[jt]sx?$", "", stem)


def tree_facts(path, source):
    ext = path.rsplit(".", 1)[-1]
    root = parser(ext).parse(source.encode()).root_node
    if root.has_error:
        raise SyntaxError("Incomplete syntax tree")
    data = empty()

    def value(node):
        return node.text.decode() if node else ""

    def visit(node, scope="", owner=""):
        kind = node.type
        field = node.child_by_field_name
        name = value(field("name"))
        if kind == "import_statement":
            target = value(field("source")).strip("'\"")
            if target.startswith("."):
                module = js_module(path, target)
                data["imports"].append(module)
                for clause in node.named_children:
                    if clause.type != "import_clause":
                        continue
                    for item in clause.named_children:
                        if item.type == "identifier":
                            data["bindings"][value(item)] = [module, "default"]
                        elif item.type == "namespace_import":
                            data["bindings"][value(item.named_children[-1])] = [module, ""]
                        elif item.type == "named_imports":
                            for spec in item.named_children:
                                member = value(spec.child_by_field_name("name"))
                                alias = value(spec.child_by_field_name("alias")) or member
                                data["bindings"][alias] = [module, member]
            return
        if kind == "import_spec":
            module = value(field("path")).strip('"').strip(chr(96))
            data["imports"].append(module)
            data["bindings"][name or module.rsplit("/", 1)[-1]] = [module, ""]
            return
        if kind == "variable_declarator" and name and field("value"):
            expr = field("value")
            if expr.type == "new_expression":
                data["types"][qualify(scope, name)] = value(expr.child_by_field_name("constructor"))
            elif expr.type in ("arrow_function", "function_expression"):
                kind = "function_declaration"
        if name and kind in ("class_declaration", "function_declaration", "method_definition", "method_declaration"):
            if kind == "method_declaration" and field("receiver"):
                receiver = re.findall(r"\w+", value(field("receiver")))
                if receiver:
                    owner = scope = receiver[-1]
                    if len(receiver) > 1:
                        data["types"][qualify(qualify(scope, name), receiver[0])] = owner
            scope = qualify(scope, name)
            is_class = kind == "class_declaration"
            if is_class:
                owner = scope
            if node.parent and node.parent.type == "export_statement" and any(
                    c.type == "default" for c in node.parent.children):
                data["default"] = scope
            data["defs"][scope] = [node.start_point.row+1, node.end_point.row+1, "class" if is_class else "function"]
        if kind in ("call_expression", "new_expression"):
            expr = value(field("function") or field("constructor"))
            if expr == "require" and field("arguments"):
                target = value(field("arguments")).strip("() '\"")
                if target.startswith("."):
                    data["imports"].append(js_module(path, target))
            if owner and expr.startswith("this."):
                expr = owner + expr[4:]
            if re.fullmatch(r"[\w$.]+", expr):
                data["calls"].append([scope, expr, node.start_point.row+1])
        for child in node.named_children:
            visit(child, scope, owner)
    visit(root)
    return data


def extract(path, source, backend):
    if backend == "ast":
        collector = PythonFacts(path)
        collector.visit(ast.parse(source))
        return collector.data
    if backend == "tree-sitter":
        return tree_facts(path, source)
    data = empty()
    if backend == "imports-only":
        for target in re.findall(r"""(?:from\s*|import\s*|require\(\s*)['"](\.[^'"]+)['"]""", source):
            data["imports"].append(js_module(path, target))
    return data
