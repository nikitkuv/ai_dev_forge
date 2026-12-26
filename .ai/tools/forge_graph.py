"""Derived navigation. No lifecycle decision or execution of indexed content."""
from __future__ import annotations

import ast
import posixpath
from collections import defaultdict, deque
from pathlib import Path, PurePosixPath
import re

from forge_core import ForgeError, git_capture, load_yaml, sections, text, within, workflow_state
from forge_records import IDENTITY, metadata, unfenced

REQUIREMENT = r"(?:NFR|FR|BR|UJ)-\d+"
IDENT = re.compile(rf"(?<![\w-])(?:{REQUIREMENT}|{IDENTITY}|TC-\d+)(?!\w)")
FILE = re.compile(r"(?<![\w./-])(?:[\w.-]+/)*[\w-]+\.(?:py|tsx?|jsx?|go|rs|java|cs|sql|ya?ml|toml|vue|css|html|json)\b")
ROOT_DOCS = {"SPEC.md": "SPEC", "ARCHITECTURE.md": "ARCH"}
SKIP = {".git", ".ai", ".agents", ".claude", ".opencode", ".codex", "node_modules", "vendor", "dist", "build", "venv"}


def project_settings(root):
    if not within(root, ".ai/project.yaml").is_file():
        return {}
    settings = load_yaml(root, ".ai/project.yaml").get("navigation", {})
    if not isinstance(settings, dict):
        raise ForgeError("navigation must be a mapping")
    return settings


def extra_docs(root):
    files = project_settings(root).get("documents", [])
    if not isinstance(files, list):
        raise ForgeError("navigation.documents requires an explicit list of Markdown files")
    for item in files:
        if not isinstance(item, str) or not item.startswith("docs/") or not item.endswith(".md"):
            raise ForgeError("Only explicit docs/*.md paths can be indexed")
        if "\\" in item or any(p.startswith(".") or p in SKIP for p in item.split("/")):
            raise ForgeError(f"Excluded document: {item}")
        yield within(root, item).relative_to(Path(root).resolve()).as_posix()


def document_records(name, content, make):
    meta = metadata(content)
    kind = ROOT_DOCS.get(name, "DOC")
    lines = content.splitlines(keepends=True)
    headings = sections(content)
    if not headings or headings[0]["line"] > 1:
        headings.insert(0, {"heading": name, "line": 1, "level": 0})
    stack, records = [], {}
    for i, section in enumerate(headings):
        title, line, level = section["heading"], section["line"], section["level"]
        while stack and stack[-1][0] >= level:
            stack.pop()
        if level:
            stack.append((level, title))
        end = headings[i + 1]["line"] - 1 if i + 1 < len(headings) else len(lines)
        body = "".join(lines[line-1:end])
        if not level and meta:
            body = body.split("\n---", 1)[-1]
        if not body.strip():
            continue
        declaration = re.match(rf"^({REQUIREMENT})\b", title) if kind == "SPEC" else None
        key = f"{name}#L{line}"
        ident = declaration[1] if declaration else key
        record = make(key, ident, kind, body, subject=" / ".join(t for _, t in stack) or name,
                      status=meta.get("document_status"), updated_at=meta.get("updated_at"))
        records[key] = record
    return records


def links(record):
    body = unfenced(record["text"])
    refs = {(m[0], "mentions") for m in IDENT.finditer(body)}
    refs.update((m[0], "path") for m in FILE.finditer(body) if ".." not in m[0].split("/"))
    if record["kind"] == "TASK" and "## Workflow State" in record["text"]:
        try:
            packet = workflow_state(record["text"]).get("review_packet")
        except ForgeError:
            packet = None
        if isinstance(packet, dict) and isinstance(packet.get("changed_paths"), list):
            refs.update((p, "recorded_change") for p in packet["changed_paths"]
                        if isinstance(p, str) and p.strip() and ".." not in p.split("/"))
    if record.get("epic_id"):
        refs.add((record["epic_id"], "epic"))
    return sorted((target, kind) for target, kind in refs if target != record["id"])


def expanded_expression(root, terms, match):
    """Conservative opt-in Russian suffix expansion, plus project terminology."""
    glossary = project_settings(root).get("aliases", {})
    if not isinstance(glossary, dict):
        raise ForgeError("navigation.aliases must map terms to lists of synonyms")
    aliases = defaultdict(set)
    if within(root, "SPEC.md").is_file():
        for section in sections(text(root, "SPEC.md")):
            if section["heading"].casefold() not in ("glossary", "глоссарий"):
                continue
            for line in section["content"].splitlines():
                if not line.startswith("|"):
                    continue
                cells = [x.strip() for x in line.strip("|").split("|")]
                if len(cells) >= 3 and cells[-1].casefold() not in ("aliases", "синонимы"):
                    group = {v.casefold().strip() for v in [cells[0], *cells[-1].split(",")] if v.strip()}
                    for item in group:
                        aliases[item].update(group)

    for term, items in glossary.items():
        if not isinstance(items, list) or not all(isinstance(s, str) and s.strip() for s in [term, *items]):
            raise ForgeError("Expected non-empty alias strings")
        group = {s.casefold() for s in [term, *items]}
        for key in group:
            aliases[key].update(group)
    groups = []
    for token in terms.replace('"', " ").casefold().split():
        choices = set()
        for value in aliases[token] | {token}:
            choices.add('"' + value.replace('"', '""') + '"')
            stem = re.sub(r"(иями|ием|иях|иям|ами|ого|ему|ому|ыми|ими|ий|ие|ия|ию|ии|ей|ов|ам|ах|ая|ой|ы|и|а|у|е|о)$", "", value)
            if stem != value and re.fullmatch("[а-яё]{4,}", stem):
                choices.add('"' + stem + '"*')
        groups.append("(" + " OR ".join(sorted(choices)) + ")")
    return (" AND " if match == "all" else " OR ").join(groups)


def dependencies(root, limit=2000, symbols=False):
    """Read tracked Python/JS sources only. Import candidates are advisory."""
    git = git_capture(root, ["ls-files", "-z", "--", "*.py", "*.js", "*.ts", "*.jsx", "*.tsx"])
    if git["exit_code"]:
        return [], ["Tracked code unavailable"]
    names = sorted(p for p in git["stdout"].split("\0") if p and not any(
        part.startswith(".") or part in SKIP for part in p.split("/")))
    errors = ["Code file limit reached"] if len(names) > limit else []
    modules = defaultdict(set)
    for name in names:
        stem = PurePosixPath(name).with_suffix("").as_posix().removesuffix("/__init__")
        modules[stem].add(name)
        modules[stem.removeprefix("src/")].add(name)
    edges, calls = set(), set()
    for name in names[:limit]:
        try:
            if within(root, name).stat().st_size > 512000:
                errors.append(f"Large file skipped: {name}")
                continue
            body = text(root, name)
            parent = PurePosixPath(name).parent
            imports = set()
            if name.endswith(".py"):
                tree = ast.parse(body)
                if symbols:
                    for node in tree.body:
                        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                            edges.add((name, node.name, "defines"))
                for node in ast.walk(tree):
                    if symbols and isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                        calls.add((name, node.func.id))
                    if isinstance(node, ast.Import):
                        imports.update(a.name.replace(".", "/") for a in node.names)
                    elif isinstance(node, ast.ImportFrom):
                        base = PurePosixPath((node.module or "").replace(".", "/"))
                        if node.level:
                            base = PurePosixPath(*parent.parts[:max(0, len(parent.parts)+1-node.level)]) / base
                        imports.add(base.as_posix())
                        imports.update((base / a.name).as_posix() for a in node.names)
            else:
                for target in re.findall(r"""(?:from\s*|import\s*|require\(\s*)['"](\.[^'"]+)['"]""", body):
                    stem = posixpath.normpath(posixpath.join(str(parent), target))
                    imports.update((re.sub(r"\.[jt]sx?$", "", stem), stem + "/index"))
            for key in imports:
                edges.update((name, p, "import") for p in modules.get(key, ()) if p != name)
        except (OSError, UnicodeError, SyntaxError, ForgeError) as exc:
            errors.append(f"{name}: {type(exc).__name__}")
    if symbols:
        defined = {dst for _, dst, relation in edges if relation == "defines"}
        edges.update((path, symbol, "call_candidate") for path, symbol in calls if symbol in defined)
    return sorted(edges), errors


def history_edges(root):
    """Retain only record IDs and paths from recent non-merge commit subjects and changes."""
    history = git_capture(root, ["log", "--no-merges", "-50", "--format=%x00%H%x00%s%x00",
                                 "--no-renames", "--name-only", "-z", "--"])
    if history["exit_code"]:
        return [], ["Git history unavailable"]
    chunks = re.split(r"\0([a-f0-9]{40,64})\0([^\0]*)\0", history["stdout"])
    edges = set()
    for i in range(1, len(chunks), 3):
        commit, title, paths = chunks[i:i+3]
        refs = {m[0] for m in IDENT.finditer(title)}
        for path in paths.lstrip("\n\0").split("\0"):
            if not FILE.fullmatch(path) or any(p.startswith(".") or p in SKIP for p in path.split("/")):
                continue
            edges.update((key, path, "commit:" + commit[:12]) for key in refs)
    return sorted(edges), []


def impact(root, target, depth=2, limit=30, code=False, history=False):
    from forge_index import _reconciled
    if not target.strip() or depth not in range(1, 6) or not 1 <= limit <= 500:
        raise ForgeError("Provide ID or path, depth 1..5 and limit 1..500")
    if IDENT.fullmatch(target.upper()):
        target = target.upper()
    with _reconciled(root) as (conn, freshness):
        rows = conn.execute("SELECT id, path, kind, subject, status FROM records ORDER BY path").fetchall()
        edges = conn.execute("SELECT source, target, relation FROM links ORDER BY source, target, relation").fetchall()
    errors = list(freshness["errors"])
    if code:
        extra, problems = dependencies(root, symbols=True)
        errors.extend(problems)
        edges.extend(extra)
    if history:
        changes, problems = history_edges(root)
        errors.extend(problems)
        edges.extend(changes)
    adjacency, declarations = defaultdict(list), defaultdict(list)
    for ident, path, kind, title, status in rows:
        declarations[ident].append(dict(path=path, kind=kind, subject=(title or "")[:160], status=status))
    if code:
        # Keep paths and symbols distinct. Equal names can be ambiguous.
        names = {node for _, node, rel in extra if rel == "defines"}
        for ident, path, kind, title, status in rows:
            if kind == "ARCH":
                for token in set(re.findall(r"\b[A-Za-z_]\w*\b", title or "")) & names:
                    edges.append((ident, token, "heading_candidate"))
    for src, dst, label in edges:
        adjacency[src].append((dst, label, "out"))
        adjacency[dst].append((src, label, "in"))
    pending, seen, result = deque([(target, 0)]), {target}, []
    while pending and len(result) < limit:
        node, distance = pending.popleft()
        if distance >= depth:
            continue
        for other, label, direction in sorted(adjacency[node], key=lambda item: (item[1] == "defines", item)):
            if label in ("defines", "call_candidate") and direction == "out" and node != target:
                continue
            if other in seen:
                continue
            seen.add(other)
            pending.append((other, distance+1))
            result.append(dict(id=other, via=node, relation=label, direction=direction, depth=distance+1,
                               records=declarations[other]))
            if len(result) >= limit:
                break
    return dict(target=target, records=declarations[target], related=result, limit_reached=len(result) == limit,
                errors=errors, freshness=freshness, code=code, history=history, ambiguous=[i for i in sorted(seen)
                if re.fullmatch(REQUIREMENT, i) and len(declarations[i]) > 1],
                note="Advisory paths only. Check status and source. Missing links never prove absence of impact.")
