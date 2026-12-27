"""Advisory knowledge diagnostics. Compare logical issues, never check out the baseline."""
from collections import Counter, defaultdict
import re

from forge_core import ForgeError, git_capture, sections, text, within, yaml_value
from forge_graph import FILE, ROOT_DOCS, local_target, typed_links
from forge_index import INVENTORY_ROOTS, _discover
from forge_knowledge import REFERENCE, finding_errors, finding_items, verification
from forge_records import metadata, link_matches, reference_target, target_identity
from forge_code import included


def git(root, *args):
    result = git_capture(root, list(args))
    if result["exit_code"]:
        raise ForgeError("Git history or requested object unavailable")
    return result["stdout"]


def baseline(root, ref):
    rev = git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    blobs = {}
    for entry in git(root, "ls-tree", "-rz", rev).split("\0"):
        if entry:
            header, name = entry.split("\t", 1)
            mode, kind, oid = header.split()
            if kind == "blob" and mode in ("100644", "100755"):
                blobs[name] = oid

    def read(name):
        return git(root, "cat-file", "blob", blobs[name]).lstrip("\ufeff")

    paths = {p for p in blobs if p in ROOT_DOCS or p in ("BACKLOG.md", "BACKLOG-ARCHIVE.md")
             or re.fullmatch("decisions/ADR-[^/]+\\.md", p)
             or (p.endswith(".md") and p.startswith(tuple(d + "/" for d in INVENTORY_ROOTS)))}
    if ".ai/project.yaml" in blobs:
        config = yaml_value(read(".ai/project.yaml"))
        if not isinstance(config, dict) or not isinstance(config.get("navigation", {}), dict):
            raise ForgeError("Malformed baseline project settings")
        docs = config.get("navigation", {}).get("documents", [])
        if not isinstance(docs, list):
            raise ForgeError("Malformed baseline documents")
        for p in docs:
            if not isinstance(p, str) or not p.startswith("docs/") or not p.endswith(".md") or not included(p) or p not in blobs:
                raise ForgeError("Invalid or missing baseline document")
            paths.add(p)
    return inspect(sorted(paths), read, blobs.__contains__)


def inspect(paths, read, exists):
    issues, edges, requirements = set(), set(), set()
    counts, ids, statuses = Counter(), Counter(), {}
    claims = defaultdict(list)
    errors = []
    for path in paths:
        try:
            content = read(path)
            if path == "SPEC.md":
                requirements.update(m[0] for s in sections(content)
                                    if (m := re.match(r"(?:FR|BR|NFR|UJ)-\d+\b", s["heading"])))
            meta = metadata(content)
            owner = meta.get("id") or meta.get("epic_id") or target_identity(path) or path
            if not isinstance(owner, str):
                raise ForgeError("Invalid identity")
            ids[owner] += 1
            if owner.startswith("ADR-"):
                statuses[owner] = str(meta.get("status", "")).upper()
            for match in link_matches(content):
                dst = reference_target(path, match[2])
                if dst and (dst.endswith(".md") or FILE.fullmatch(dst)) and local_target(dst) and not exists(dst):
                    issues.add(("broken_link" if dst.endswith(".md") else "missing_code_link", owner, dst))
            if not path.startswith(("execution/", "investigations/", "intents/", "decisions/")):
                continue
            refs = meta.get("knowledge_refs", [])
            if not isinstance(refs, list) or any(not isinstance(item, dict) or
                                                 not re.fullmatch(REFERENCE, str(item.get("ref"))) for item in refs):
                issues.add(("invalid_reference", owner, "knowledge_refs"))
            edges.update(typed_links(owner, meta))
            raw = meta.get("reusable_findings", [])
            items = list(finding_items(meta))
            if not isinstance(raw, list) or len(raw) != len(items):
                issues.add(("invalid_findings", owner, path))
            for ref, item in items:
                counts[ref] += 1
                for problem in finding_errors(item) + verification(item)["problems"]:
                    issues.add(("recheck", ref, problem))
                claim = " ".join(str(item.get("claim", "")).casefold().split())
                if claim:
                    claims[claim].append((ref, str(item.get("status"))))
                if item.get("correction_of") and item.get("status") != "verified":
                    issues.add(("unverified_correction", ref, str(item["correction_of"])))
                deps = item.get("dependencies")
                for dep in deps if isinstance(deps, list) else []:
                    if not isinstance(dep, dict) or dep.get("kind", "file") != "file":
                        continue
                    target = local_target(dep.get("path"))
                    if not target:
                        issues.add(("invalid_dependency", ref, "path"))
                    elif dep.get("sha256") == "absent":
                        if exists(target):
                            issues.add(("unexpected_file", ref, target))
                    elif not exists(target):
                        issues.add(("missing_dependency", ref, target))
        except (OSError, ValueError, UnicodeError) as exc:
            errors.append(f"{path}: {exc}")

    for ref, count in counts.items():
        if count > 1 or ids[ref.split("#")[0]] > 1:
            issues.add(("ambiguous_finding", ref, "owner"))
    for group in claims.values():
        group.sort()
        for ref, status in group[1:]:
            issues.add(("duplicate_claim" if group[0][1] == status else "status_conflict", ref, group[0][0]))
    graph = defaultdict(set)
    for src, dst, rel in sorted(edges):
        if rel in ("uses", "corrects") and not counts[dst]:
            issues.add(("missing_finding", src, dst))
        if rel == "supersedes":
            if src not in statuses or dst not in statuses:
                issues.add(("missing_decision", src, dst))
            elif statuses[src] == statuses[dst] == "ACCEPTED":
                issues.add(("review_superseded_decision", dst, src))
        if rel == "related_to" and re.fullmatch(r"(?:FR|BR|NFR|UJ)-\d+", dst) and dst not in requirements:
            issues.add(("missing_requirement", src, dst))
        if rel in ("corrects", "supersedes"):
            graph[src].add(dst)
    for src in sorted(graph):
        pending, seen = list(graph[src]), set()
        while pending:
            node = pending.pop()
            if node == src:
                issues.add(("cycle", src, "correction" if "#" in src else "decision"))
                break
            if node not in seen:
                pending.extend(graph.get(node, ()))
                seen.add(node)
    return issues, errors, len(counts)


def health(root, base=None, limit=50):
    paths, errors = _discover(root)
    current, problems, count = inspect(paths, lambda p: text(root, p), lambda p: within(root, p).is_file())
    errors.extend(problems)

    def rows(values):
        return [dict(code=code, source=source, target=target) for code, source, target in sorted(values)[:limit]]

    result = dict(checked=len(paths), findings=count, issues=rows(current), total=len(current),
                  truncated=len(current) > limit, errors=errors, base=base, comparison="not_requested",
                  note="Advisory only. Review sources and scope. No automatic changes.")
    if base:
        result.update(comparison="unknown", new=None, resolved=None)
        try:
            previous, problems, _ = baseline(root, base)
            errors.extend(problems)
            if not errors:
                added, removed = current - previous, previous - current
                result.update(comparison="complete", new=rows(added), resolved=rows(removed),
                              new_count=len(added), resolved_count=len(removed),
                              truncated=max(len(added), len(removed), len(current)) > limit)
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
    return result


def survey(root, limit=30):
    """Suggest, never register, Git-visible documentation and its explicit aliases."""
    names = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "docs/")
    candidates = sorted({p for p in names.split("\0") if p.endswith(".md") and included(p)})
    docs, aliases, evidence, errors = [], {}, [], []
    for name in candidates[:limit]:
        try:
            body = text(root, name)
            meta = metadata(body)
            title = meta.get("title") or next((l[2:] for l in body.splitlines() if l.startswith("# ")), None)
            terms = meta.get("aliases")
            if isinstance(title, str) and title.strip() and isinstance(terms, list):
                clean = {a.strip() for a in terms if isinstance(a, str) and a.strip()}
                if clean:
                    aliases[title] = sorted(clean.union(aliases.get(title, [])))
            docs.append(name)
            evidence.append(dict(path=name, title=str(title or "")[:120],
                                 description=str(meta.get("description") or meta.get("summary") or "")[:200],
                                 code=sorted({p for p in re.findall(r"[\w./-]+\.(?:py|js|ts|go|rs|java)\b", body)
                                              if local_target(p) and included(p) and within(root, p).is_file()})[:5]))
        except (OSError, ValueError) as exc:
            errors.append(f"{name}: {exc}")
    return dict(navigation=dict(documents=docs, aliases=aliases), evidence=evidence, errors=errors,
                truncated=len(candidates) > limit, note="Candidates only. Preserve existing settings and review scope.")
