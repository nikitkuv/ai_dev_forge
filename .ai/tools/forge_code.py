"""Incremental static navigation. Cache syntax facts, resolve cross-file links afresh."""
from __future__ import annotations

from collections import defaultdict, deque
import json
from pathlib import PurePosixPath
import posixpath
import re

from forge_core import ForgeError, digest, git_capture, within
import forge_symbols as symbols

SKIP = {".git", ".ai", ".agents", ".claude", ".opencode", ".codex", "node_modules", "vendor", "dist", "build", "venv"}
EXTENSIONS = ("py", "js", "ts", "jsx", "tsx", "go")
CACHE_VERSION = "2:"


def included(path):
    return bool(path) and not any(p.startswith(".") or p in SKIP for p in path.split("/"))


def changed_paths(root, base=None):
    def git(*args):
        result = git_capture(root, list(args))
        if result["exit_code"]:
            raise ForgeError("Cannot determine Git changes")
        return set(result["stdout"].split("\0"))

    ref = git_capture(root, ["rev-parse", "--verify", "--end-of-options", (base or "HEAD") + "^{commit}"])
    if not ref["exit_code"]:
        paths = git("diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", ref["stdout"].strip(), "--")
    elif base or git_capture(root, ["symbolic-ref", "-q", "HEAD"])["exit_code"]:
        raise ForgeError("Invalid impact base")
    else:
        paths = git("ls-files", "-z", "--cached")
    paths.update(git("ls-files", "-z", "--others", "--exclude-standard"))
    return sorted(p for p in paths if included(p))


def scan(root, conn, limit=2000):
    stats = dict(parsed=0, reused=0, removed=0, engines={}, skipped=0)
    git = git_capture(root, ["ls-files", "-z", "--cached", "--others", "--exclude-standard",
                             "--", *("*." + ext for ext in EXTENSIONS)])
    if git["exit_code"]:
        return {}, stats, ["Code inventory unavailable"]
    names = sorted({p for p in git["stdout"].split("\0") if included(p)})
    stats["skipped"] = max(0, len(names) - limit)
    errors = ["Code file limit reached"] if stats["skipped"] else []
    conn.execute("""CREATE TABLE IF NOT EXISTS code_facts(
                 path TEXT PRIMARY KEY, sha TEXT, engine TEXT, facts TEXT)""")
    cached = {p: (sha, engine) for p, sha, engine in conn.execute("SELECT path,sha,engine FROM code_facts")}
    facts = {}
    for name in names[:limit]:
        try:
            path = within(root, name)
            if not path.exists():  # unstaged deletion
                continue
            if not path.is_file() or path.stat().st_size > 512000:
                raise ValueError("Unsupported or large file")
            raw = path.read_bytes()
            backend = symbols.engine(name)
            counts = stats["engines"]
            counts[backend] = counts.get(backend, 0) + 1
            key = digest(raw), CACHE_VERSION + backend
            if cached.get(name) == key:
                try:
                    data = json.loads(conn.execute("SELECT facts FROM code_facts WHERE path=?", (name,)).fetchone()[0])
                    if isinstance(data, dict) and symbols.empty().keys() <= data.keys():
                        facts[name] = data
                        stats["reused"] += 1
                        continue
                except (ValueError, TypeError):
                    pass
            data = symbols.extract(name, raw.decode("utf-8-sig"), backend)
            conn.execute("INSERT OR REPLACE INTO code_facts VALUES(?,?,?,?)",
                         (name, *key, json.dumps(data, ensure_ascii=False, separators=(",", ":"))))
            facts[name] = data
            stats["parsed"] += 1
        except (OSError, ValueError, SyntaxError, RecursionError, ForgeError) as exc:
            stats["skipped"] += 1
            errors.append(f"{name}: {type(exc).__name__}")
    removed = cached.keys() - facts.keys()
    conn.executemany("DELETE FROM code_facts WHERE path=?", ((p,) for p in removed))
    stats["removed"] = len(removed)
    return facts, stats, errors


def language(path):
    return "py" if path.endswith(".py") else "go" if path.endswith(".go") else "js"


def qualified(path, name):
    return path + "::" + name if name else path


def file_of(node):
    return node.partition("::")[0]


class CodeGraph:
    def __init__(self, facts, missing=()):
        self.facts = facts
        self.modules = defaultdict(set)
        self.names = defaultdict(set)
        self.definitions = {}
        self.imports = set()
        self.calls = {}
        for path in sorted(facts.keys() | set(missing)):
            lang = language(path)
            stem = PurePosixPath(path).with_suffix("").as_posix()
            if lang == "go":
                stem = posixpath.dirname(path)
            elif lang == "py":
                stem = stem.removesuffix("/__init__")
                self.modules[lang, stem.removeprefix("src/")].add(path)
            elif stem.endswith("/index"):
                self.modules[lang, stem[:-6]].add(path)
            self.modules[lang, stem].add(path)
            for name, info in facts.get(path, {}).get("defs", {}).items():
                node = qualified(path, name)
                self.definitions[node] = info
                self.names[name].add(node)
                self.names[name.rsplit(".", 1)[-1]].add(node)
        for path, data in facts.items():
            for module in set(data["imports"]):
                for other in self.files(path, module):
                    if other != path:
                        self.imports.add((path, other))
            for scope, expr, line in data["calls"]:
                target = self.resolve(path, scope, expr)
                if target:
                    self.calls.setdefault((qualified(path, scope), target), line)

    def files(self, path, module):
        lang = language(path)
        matches = self.modules.get((lang, module), ())
        if not matches and lang == "go":
            # Imports generally include the module prefix from go.mod.
            parts = module.split("/")
            for i in range(1, len(parts)):
                matches = self.modules.get((lang, "/".join(parts[i:])), ())
                if matches:
                    break
        return matches

    def resolve(self, path, scope, expr, hops=0):
        """Resolve only local declarations, known receivers and explicit imports."""
        if hops > 8 or not expr:
            return None
        data = self.facts[path]
        parts = expr.split(".")
        while True:
            key = symbols.qualify(scope, expr)
            if key in data["defs"]:
                return qualified(path, key)
            for end in range(len(parts), 0, -1):
                prefix = symbols.qualify(scope, ".".join(parts[:end]))
                tail = ".".join(parts[end:])
                if prefix in data["types"]:
                    receiver = data["types"][prefix]
                    if not receiver or not tail:
                        return None
                    return self.resolve(path, scope, receiver + "." + tail, hops+1)
                if prefix in data["bindings"]:
                    module, attr = data["bindings"][prefix]
                    candidates = set()
                    for other in self.files(path, module):
                        if other not in self.facts:
                            continue
                        member = self.facts[other].get("default", "") if attr == "default" else attr
                        name = symbols.qualify(member, tail) if tail else member
                        if name in self.facts[other]["defs"]:
                            candidates.add(qualified(other, name))
                        elif name and language(path) != "go":
                            found = self.resolve(other, "", name, hops+1)
                            if found:
                                candidates.add(found)
                    if attr and tail:
                        submodule = posixpath.normpath(posixpath.join(module, attr))
                        for other in self.files(path, submodule):
                            if qualified(other, tail) in self.definitions:
                                candidates.add(qualified(other, tail))
                    return next(iter(candidates)) if len(candidates) == 1 else None
                if tail and prefix in data["bases"]:
                    for base in data["bases"][prefix]:
                        found = self.resolve(path, "", base + "." + tail, hops+1)
                        if found:
                            return found
                    return None
            if not scope:
                break
            scope = scope.rpartition(".")[0]
        if language(path) == "go":
            matches = [qualified(p, expr) for p in self.files(path, posixpath.dirname(path))
                       if qualified(p, expr) in self.definitions]
            if len(matches) == 1:
                return matches[0]
        return None

    def edges(self, with_symbols=True):
        edges = [(a, b, "import") for a, b in self.imports]
        if with_symbols:
            edges.extend((file_of(node), node, "defines") for node in self.definitions)
            edges.extend((file_of(src), dst, "call_candidate") for src, dst in self.calls)
        return sorted(set(edges))


def walk(edges, seeds, depth, reverse=False):
    """Shortest directed paths. Never alternate forward and reverse edges."""
    adjacency = defaultdict(set)
    for a, b in edges:
        if reverse:
            a, b = b, a
        adjacency[a].add(b)
    queue = deque((node, 0) for node in sorted(seeds))
    seen = set(seeds)
    result = []
    while queue:
        node, distance = queue.popleft()
        if distance >= depth:
            continue
        for other in sorted(adjacency[node]):
            if other in seen:
                continue
            seen.add(other)
            result.append(dict(id=other, via=node, depth=distance+1))
            queue.append((other, distance+1))
    return result


def is_test(path):
    name = posixpath.basename(path)
    return ("tests" in path.split("/") or "test" in path.split("/") or "__tests__" in path.split("/")
            or name.startswith("test_") or re.search(r"(?:_test|\.test|\.spec)\.[^.]+$", name) is not None)


def analyze(graph, paths, targets, depth, limit):
    """Keep the caller cone independent from broad file-import hints."""
    seeds = set(targets)
    files = set(paths)
    if targets:
        files.update(map(file_of, targets))
    else:
        seeds.update(node for node in graph.definitions if file_of(node) in files)
        seeds.update(files)
    callers = walk(graph.calls, seeds, depth, True)
    callees = walk(graph.calls, seeds, depth)
    importers = walk(graph.imports, files, depth, True)
    dependencies = walk(graph.imports, files, depth)
    affected = files | {file_of(row["id"]) for row in callers}
    if not targets:
        affected.update(row["id"] for row in importers)
    tests = {}
    for path in sorted(files):
        if is_test(path):
            tests[path] = dict(path=path, reason="target")
    for row in callers:
        path = file_of(row["id"])
        if is_test(path):
            tests.setdefault(path, dict(path=path, reason="call", **row))
    if not targets:
        for row in importers:
            if is_test(row["id"]):
                tests.setdefault(row["id"], dict(path=row["id"], reason="import", via=row["via"], depth=row["depth"]))
    for rows, reverse in ((callers, True), (callees, False)):
        for row in rows[:limit]:
            pair = (row["id"], row["via"]) if reverse else (row["via"], row["id"])
            row["call_line"] = graph.calls[pair]
    definitions = [dict(id=node, line=graph.definitions[node][0], end_line=graph.definitions[node][1])
                   for node in sorted(seeds) if node in graph.definitions]
    internal = [dict(id=b, via=a, call_line=line) for (a, b), line in graph.calls.items()
                if a in seeds and b in seeds]
    groups = dict(files=sorted(files), definitions=definitions, internal_calls=internal, callers=callers, callees=callees,
                  importers=importers, dependencies=dependencies, tests=list(tests.values()))
    report = {key: items[:limit] for key, items in groups.items()}
    report["truncated"] = [key for key, items in groups.items() if len(items) > limit]
    return report, affected


def mermaid(report):
    """Generate an inert flowchart using synthetic IDs and plain labels only."""
    lines = ["flowchart LR"]
    nodes = {}

    def node(value):
        if value not in nodes:
            key = "n" + str(len(nodes))
            label = re.sub(r"[^\w .:/-]", "_", value)[:180]
            lines.append(f'  {key}["{label}"]')
            nodes[value] = key
        return nodes[value]

    for candidate in report["analysis"]["definitions"]:
        node(candidate["id"])
    seen = set()
    for group, relation in (("callers", "calls"), ("callees", "calls"), ("internal_calls", "calls"),
                            ("importers", "imports"), ("dependencies", "imports")):
        for row in report["analysis"][group]:
            a, b = row["id"], row["via"]
            if group in ("callees", "dependencies", "internal_calls"):
                a, b = b, a
            edge = f"  {node(a)} -->|{relation}| {node(b)}"
            if edge not in seen:
                lines.append(edge)
                seen.add(edge)
    for row in report["related"]:
        if row["relation"] in ("import", "call_candidate"):
            continue
        a, b = row["id"], row["via"]
        if row["direction"] == "out":
            a, b = b, a
        relation = re.sub(r"\W", "_", row["relation"])
        lines.append(f"  {node(a)} -->|{relation}| {node(b)}")
    for path in report["analysis"]["files"]:
        node(path)
    return "\n".join(lines)
