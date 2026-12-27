"""Derived navigation. No lifecycle decision or execution of indexed content."""
from __future__ import annotations

import forge_code
from forge_code import SKIP
from collections import defaultdict, deque
from pathlib import Path
import re

from forge_core import ForgeError, git_capture, load_yaml, sections, text, within, workflow_state
from forge_records import IDENTITY, link_matches, metadata, reference_target, unfenced
from forge_knowledge import REFERENCE, finding_items

REQUIREMENT = r"(?:NFR|FR|BR|UJ)-\d+"
IDENT = re.compile(rf"(?<![\w-])(?:{REQUIREMENT}|{IDENTITY}|TC-\d+)(?!\w)")
FILE = re.compile(r"(?<![\w./-])(?:[\w.-]+/)*[\w-]+\.(?:py|tsx?|jsx?|go|rs|java|cs|sql|ya?ml|toml|vue|css|html|json)\b")
ROOT_DOCS = {"SPEC.md": "SPEC", "ARCHITECTURE.md": "ARCH"}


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
        record["meta"] = meta
        record["line"] = line
        records[key] = record
    return records


def local_target(value):
    """A graph label only. Never dereference a citation or infer a shell command."""
    if not isinstance(value, str) or not value.strip() or re.search(r"[:\x00-\x1f]", value):
        return None
    parts = value.strip().replace("\\", "/").split("/")
    if "" in parts or ".." in parts:
        return None
    return "/".join(p for p in parts if p != ".") or None


def typed_links(ident, meta):
    def values(key):
        value = meta.get(key)
        return value if isinstance(value, list) else [value]

    for item in values("knowledge_refs"):
        if isinstance(item, dict) and re.fullmatch(REFERENCE, str(item.get("ref"))):
            yield ident, item["ref"], "uses"
    for ref, finding in finding_items(meta):
        yield ident, ref, "declares"
        if re.fullmatch(REFERENCE, str(finding.get("correction_of"))):
            yield ref, finding["correction_of"], "corrects"
        deps = finding.get("dependencies")
        for dep in deps if isinstance(deps, list) else []:
            if isinstance(dep, dict) and dep.get("kind", "file") == "file":
                path = local_target(dep.get("path"))
                if path:
                    yield ref, path, "depends_on"
        evidence = finding.get("evidence_refs")
        for item in evidence if isinstance(evidence, list) else []:
            target = local_target(item)
            if target and ("/" in target or re.fullmatch(r"[\w.-]+\.\w+|" + IDENTITY, target)):
                yield ref, target, "supported_by"
    if ident.startswith("ADR-"):
        for key in ("supersedes", "superseded_by", "related_requirements", "related_components"):
            for value in values(key):
                if not isinstance(value, str) or not value.strip():
                    continue
                if key.startswith("related"):
                    yield ident, value, "related_to"
                elif re.fullmatch(r"ADR-\d+", value):
                    src, dst = (value, ident) if key == "superseded_by" else (ident, value)
                    yield src, dst, "supersedes"


def links(record):
    body = unfenced(record["text"])
    refs = {(m[0], "mentions") for m in IDENT.finditer(body)}
    refs.update((m[0], "path") for m in FILE.finditer(body) if ".." not in m[0].split("/"))
    if record["kind"] in ("ARCH", "SPEC", "DOC", "ADR"):
        for match in link_matches(record["body"]):
            dst = reference_target(record["path"].split("#")[0], match[2])
            if dst and FILE.fullmatch(dst) and local_target(dst):
                refs.add((dst, "documents"))
    if record["kind"] in ("ARCH", "SPEC", "DOC", "ADR", "TASK", "PLAN"):
        # Persist only explicit code references. Resolve them against current definitions at query time.
        refs.update((name, "symbol_ref") for name in re.findall(
            r"\x60((?:[\w./-]+::)?[^\W\d]\w*(?:\.[^\W\d]\w*)*)(?:\(\))?\x60", body))
        refs.update((name, "symbol_ref") for name in re.findall(r"(?<![\w.])([^\W\d]\w*(?:\.\w+)*)\(", body))
        if record["kind"] == "ARCH":
            refs.update((name, "heading_ref") for name in re.findall(r"\b[A-Za-z_]\w*\b", record["subject"] or ""))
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
    from forge_index import _reconciled
    with _reconciled(root) as (conn, _):
        facts, stats, errors = forge_code.scan(root, conn, limit)
    if stats["engines"].get("unavailable"):
        errors.append("Go imports unavailable without optional Tree-sitter")
    return forge_code.CodeGraph(facts).edges(symbols), errors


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


def seed_paths(target, edges, depth, relations=("recorded_change", "path", "documents")):
    """Follow explicit task references. Do not fan out through an entire Epic."""
    ids = {target}
    if depth > 1:
        for src, dst, rel in edges:
            if rel == "mentions" and ((src == target and re.fullmatch(REQUIREMENT, dst))
                                     or (dst == target and re.fullmatch(REQUIREMENT, target))):
                ids.add(dst if src == target else src)
    return {dst for src, dst, rel in edges if src in ids and
            (rel in relations or ("path" in relations and rel.startswith("commit:")))}


def review_docs(rows, edges, files, changed, limit):
    """Find direct evidence first, then one hop to/from related requirements."""
    reasons = {}
    for src, dst, rel in edges:
        if dst in files and rel in ("path", "documents", "recorded_change", "symbol_candidate", "heading_candidate"):
            reasons.setdefault(src, (dst, rel))
    direct = set(reasons)
    for src, dst, rel in edges:
        if rel == "mentions" and re.fullmatch(REQUIREMENT, dst):
            if src in direct:
                reasons.setdefault(dst, (src, rel))
            if dst in direct:
                reasons.setdefault(src, (dst, rel))
    result = []
    for ident, path, kind, _, status in rows:
        if ident not in reasons:
            continue
        via, relation = reasons[ident]
        result.append(dict(id=ident, path=path, status=status, via=via, relation=relation,
                           action="also_changed" if path.split("#")[0] in changed else "review"))
    result.sort(key=lambda r: (r["relation"] == "mentions", r["path"]))
    return result[:limit], len(result) > limit


def impact(root, target=None, depth=2, limit=30, code=False, history=False, *, changed=False, base=None):
    from forge_index import _reconciled
    if changed == (target is not None) or (base is not None and not changed):
        raise ForgeError("Specify a target or --changed [--base REF]")
    if depth not in range(1, 13) or not 1 <= limit <= 500 or (not changed and not target.strip()):
        raise ForgeError("Provide ID, symbol or path, depth 1..12 and limit 1..500")
    changes = forge_code.changed_paths(root, base) if changed else []
    code = code or changed
    if target and (IDENT.fullmatch(target.upper()) or re.fullmatch(REFERENCE, target.upper())):
        target = target.upper()
    if target:
        target = target.replace("\\", "/")
    extra = {}
    with _reconciled(root) as (conn, freshness):
        rows = conn.execute("SELECT id, path, kind, subject, status FROM records ORDER BY path").fetchall()
        findings = conn.execute("SELECT ref,path,status,line,copies FROM findings ORDER BY ref,path").fetchall()
        edges = conn.execute("""SELECT source, target, relation FROM links
                              WHERE relation NOT IN ('symbol_ref','heading_ref')
                              ORDER BY source, target, relation""").fetchall()
        errors = list(freshness["errors"])
        if code:
            facts, stats, problems = forge_code.scan(root, conn)
            errors.extend(problems)
            extra["code_index"] = stats
            refs = conn.execute("""SELECT source, target, relation FROM links
                                 WHERE relation IN ('symbol_ref','heading_ref')
                                 ORDER BY source, target, relation""").fetchall()
    if history:
        commits, problems = history_edges(root)
        errors.extend(problems)
        edges.extend(commits)
    adjacency, declarations = defaultdict(list), defaultdict(list)
    for ident, path, kind, title, status in rows:
        declarations[ident].append(dict(path=path, kind=kind, subject=(title or "")[:160], status=status))
    for ref, path, status, line, copies in findings:
        declarations[ref].append(dict(path=path, kind="RF", status=status, line=line, copies=copies))
    def duplicate(node):
        return len(declarations[node]) > 1 or (re.fullmatch(REFERENCE, node) and
                (len(declarations[node.split("#")[0]]) > 1 or any(r["copies"] > 1 for r in declarations[node])))
    roots = changes if changed else [target]
    ambiguous = []
    if code:
        if changed:
            extra.update(changed=changes[:limit], base=base or "HEAD", changed_count=len(changes))
        paths = {p for p in roots if FILE.fullmatch(p) or p in facts}
        if target:
            paths.update(seed_paths(target, edges, depth))
        missing = {p for p in paths if p not in facts and p.rsplit(".", 1)[-1] in forge_code.EXTENSIONS}
        graph = forge_code.CodeGraph(facts, missing)
        matches = set()
        if target and not paths and target not in declarations:
            matches = {target} if target in graph.definitions else graph.names.get(target, set())
            if len(matches) > 1:
                ambiguous = sorted(matches)
                matches = set()
            elif matches:
                roots = sorted(matches)
        for ident, token, relation in refs:
            choices = {token} if token in graph.definitions else graph.names.get(token, ())
            if len(choices) == 1:
                edges.append((ident, next(iter(choices)), relation.replace("_ref", "_candidate")))
        if target and target in declarations:
            paths.update(forge_code.file_of(node) for node in seed_paths(
                target, edges, depth, ("symbol_candidate", "heading_candidate")))
        analysis, affected = forge_code.analyze(graph, paths, matches, depth, limit)
        relevant = matches or {n for n in graph.definitions if forge_code.file_of(n) in paths}
        docs, more = review_docs(rows, edges, affected | relevant, changes, limit)
        if more:
            analysis["truncated"].append("documents")
        analysis.update(documents=docs, unindexed=sorted(missing)[:limit])
        extra["analysis"] = analysis
        edges.extend(graph.edges())
    for src, dst, label in edges:
        adjacency[src].append((dst, label, "out"))
        adjacency[dst].append((src, label, "in"))
    # Keep direct knowledge links visible even when high-fanout code exhausts the BFS limit.
    root_set = set(roots)
    selected = set(root_set)
    if not changed:
        selected.update(dst for src, dst, rel in edges if src == target and rel in ("path", "documents", "recorded_change"))
    refs = {node for node in selected if re.fullmatch(REFERENCE, node)}
    for node in selected:
        refs.update(other for other, rel, _ in adjacency[node]
                    if rel in ("declares", "uses", "corrects", "depends_on", "supported_by")
                    and re.fullmatch(REFERENCE, other))
    knowledge = []
    def priority(ref):
        used = any(n in root_set and rel == "uses" for n, rel, _ in adjacency[ref])
        return ref not in root_set, not used, ref

    for ref in sorted(refs, key=priority)[:limit]:
        neighbors = sorted(set(adjacency[ref]))
        reasons = [(rel, n) for n, rel, _ in neighbors if n in selected and rel != "mentions"]
        details = {key: sorted({n for n, rel, direction in neighbors if rel == label and direction == way})
                   for key, label, way in (("corrections", "corrects", "in"), ("consumers", "uses", "in"),
                                           ("inputs", "depends_on", "out"), ("evidence", "supported_by", "out"))}
        state = ("ambiguous" if duplicate(ref) else "incomplete" if freshness["errors"] else
                 "resolved" if declarations[ref] else "missing")
        knowledge.append(dict(ref=ref, resolution=state, sources=declarations[ref][:limit],
                              via=[dict(relation=k, id=v) for k, v in reasons[:limit]],
                              truncated=len(reasons) > limit or any(len(v) > limit for v in details.values()),
                              **{k: v[:limit] for k, v in details.items()}))
    extra.update(knowledge=knowledge, knowledge_truncated=len(refs) > limit)
    # Only declared/mentioned contracts, never an inference from lexical similarity.
    origins = selected | {ref.split("#")[0] for ref in refs}
    contracts = {}
    def collect(nodes):
        for node in sorted(nodes):
            for other, relation, direction in sorted(adjacency[node]):
                if re.fullmatch(r"ADR-\d+|" + REQUIREMENT, other) and other not in contracts:
                    contracts[other] = dict(id=other, via=node, relation=relation, direction=direction,
                                            records=declarations[other][:2])
    collect(origins)
    collect(list(contracts))
    extra.update(contracts=list(contracts.values())[:limit], contracts_truncated=len(contracts) > limit)
    pending, seen, result = deque((node, 0) for node in roots), set(roots), []
    while pending and len(result) < limit:
        node, distance = pending.popleft()
        if distance >= depth:
            continue
        for other, label, direction in sorted(adjacency[node], key=lambda item: (item[1] in ("mentions", "defines", "path"), item)):
            if label in ("defines", "call_candidate") and direction == "out" and node not in roots:
                continue
            if other in seen:
                continue
            seen.add(other)
            pending.append((other, distance+1))
            result.append(dict(id=other, via=node, relation=label, direction=direction, depth=distance+1,
                               records=declarations[other]))
            if len(result) >= limit:
                break
    ambiguous.extend(i for i in sorted(seen | refs) if (re.fullmatch(REQUIREMENT, i) or re.fullmatch(REFERENCE, i)) and duplicate(i))
    return dict(target=target, records=declarations[target], related=result, limit_reached=len(result) == limit,
                errors=errors, freshness=freshness, code=code, history=history, ambiguous=ambiguous[:limit],
                note="Advisory paths only. Check status and source. Missing links never prove absence of impact.", **extra)
