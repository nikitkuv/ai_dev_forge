"""Read-only, task-scoped context and deterministic navigation."""
import fnmatch
from pathlib import Path
import re
import sqlite3

from forge_core import (ForgeError, archived_backlog_rows, backlog_rows, canonical, digest,
                        git_status, inventory, load_yaml, sections, task_context, text, within)
from forge_graph import IDENT, REQUIREMENT, dependencies, impact, project_settings
from forge_lifecycle import ACTIVE_STATES, GATE_BY_STATUS, evidence_check, task_sequence
from forge_records import cell_id

BASE = ["Goal", "Scope", "Out of Scope", "Constraints", "Acceptance Criteria", "References"]
RISK = ["Affected Surface and Risk", "Contract Sketch", "Planned Change Map", "Delivery Track"]
STAGES = {
    "start": RISK + ["Verification Plan", "Review Focus"],
    "implementation": RISK + ["Context", "Verification Plan"],
    "review": RISK + ["Review Focus", "Verification Plan", "Implementation Summary"],
    "testing": RISK + ["Verification Plan", "Review Summary", "Manual Verification"],
    "acceptance": ["Manual Verification", "User Validation", "Implementation Summary"],
    "resume": ["Delivery Track", "Implementation Summary", "Iteration History"],
}
ROLE = {"implementer": "implementation", "reviewer": "review", "tester": "testing",
        "epic-planner": "start", "orchestrator": None}


def knowledge_pointers(report, stage):
    """Reserve a small, separate first-page budget. Never transmit finding bodies."""
    focus = {"review": "consumers", "testing": "evidence", "implementation": "inputs"}.get(stage, "corrections")
    items = []
    truncated = report["knowledge_truncated"] or len(report["knowledge"]) > 3
    for row in report["knowledge"][:3]:
        pointers = dict(ref=row["ref"], resolution=row["resolution"],
                        via=[v["relation"] for v in row["via"][:2]],
                        corrections=row["corrections"][:2])
        pointers[focus] = [v[:160] for v in row[focus][:2]]
        if row["sources"] and row["resolution"] == "resolved":
            pointers["status"] = row["sources"][0]["status"]
        items.append(pointers)
        truncated |= (row["truncated"] or len(row[focus]) > 2 or len(row["corrections"]) > 2
                      or any(len(v) > 160 for v in row[focus][:2]))
    contracts = [dict(id=c["id"], status=[r["status"] for r in c["records"]], via=c["relation"])
                 for c in report["contracts"][:3]]
    return dict(findings=items, contracts=contracts,
                truncated=truncated or report["contracts_truncated"] or len(report["contracts"]) > 3,
                follow_up="knowledge-check <ref> and read current SPEC/ADR before reuse")


def packet(root, task, stage=None, role="orchestrator", budget=9000, offset=0, completed=False):
    base = task_context(root, task, completed)
    if "task" not in base:
        return base
    name = base["task"]["path"]
    meta = base["task"]["metadata"]
    expected = GATE_BY_STATUS.get(meta.get("status"))
    stage = stage or ROLE[role] or {"task_start": "start", "user_acceptance": "acceptance"}.get(
        expected, expected if expected in STAGES else "resume")
    if ROLE[role] and ROLE[role] != stage:
        raise ForgeError("Stage incompatible with role")
    if budget < 1 or offset < 0:
        raise ForgeError("Invalid packet window")
    headings = BASE + STAGES[stage]
    if stage == "acceptance":
        headings += ["Fast Assurance Summary"] if meta.get("delivery_track") == "fast" else ["Review Summary", "Test Summary"]
    data = text(root, name)
    if digest(data.encode()) != base["task"]["sha256"]:
        raise ForgeError("TASK changed during assembly")
    excerpts = [s for s in sections(data) if s["heading"] in headings and s["level"] == 2]
    selected = "".join(s["content"] for s in excerpts)
    if offset > len(selected):
        raise ForgeError("Offset beyond packet")
    end = min(offset + budget, len(selected))
    base.pop("task_sections")
    missing = sorted(set(headings) - {s["heading"] for s in excerpts})
    if expected != base["current_gate"]:
        base["errors"].append("Recorded gate disagrees with status")
    refs = set(IDENT.findall(selected))
    sources = []
    if within(root, "SPEC.md").is_file():
        spec = text(root, "SPEC.md")
        for item in sections(spec):
            match = re.match(rf"^({REQUIREMENT})\b", item["heading"])
            if match and match[1] in refs:
                sources.append({"id": match[1], "path": "SPEC.md", "line": item["line"],
                                "end_line": item["end_line"], "heading": item["heading"]})
    result = dict(base, stage=stage, role=role, expected_gate=expected,
                  references=sorted(refs), requirement_sections=sources,
                  section_lines=[[s["heading"], s["line"], s["end_line"]] for s in excerpts],
                  absent_sections=missing, content=selected[offset:end], total_chars=len(selected),
                  next_offset=end if end < len(selected) else None,
                  complete=end == len(selected), offset=offset,
                  follow_up=["Check absent/legacy sections and required linked contracts before acting"])
    if stage in ("resume", "acceptance", "review", "testing"):
        result["evidence"] = evidence_check(root, name)["acceptance_eligibility"]
    if stage in ("review", "testing"):
        result["follow_up"].append("review-packet " + name)
    if stage == "start" and role == "orchestrator":
        result["follow_up"].append("task-start-check " + name)
    if not offset and stage in ("start", "implementation", "review", "testing"):
        try:
            report = impact(root, task, depth=3, limit=6, code=True)
            hints = report["analysis"]
            engines = report["code_index"]["engines"]
            result["navigation"] = dict(
                knowledge=knowledge_pointers(report, stage),
                files=hints["files"], functions=[f'{r["id"]}#L{r["line"]}' for r in hints["definitions"]],
                callers=[row["id"] for row in hints["callers"]], tests=[row["path"] for row in hints["tests"]],
                documents=[r["path"] for r in hints["documents"] if r["path"] != name],
                incomplete=bool(report["errors"] or hints["truncated"] or hints["unindexed"]
                                or engines.get("unavailable") or engines.get("imports-only")),
                follow_up=f"impact {task} --code --depth 3")
        except (ForgeError, OSError, sqlite3.Error, ValueError) as exc:
            result["navigation"] = {"incomplete": True, "error": str(exc)[:200]}
    return result


def queue(root, limit=8):
    """Scan once, use roadmap order and resolve archive dependencies."""
    records, errors = inventory(root)
    rows = backlog_rows(root)
    archived = [entry["cells"] for entry in archived_backlog_rows(root, "Epic Roadmap")]
    statuses = {cell_id(r["ID"]): r["Status"] for r in archived + rows}
    if None in statuses:
        errors.append("Unrecognized Epic ID")
    if len(statuses) != len(archived) + len(rows):
        errors.append("Duplicate Epic IDs")
    work = [k for k, v in statuses.items() if v in ACTIVE_STATES]
    if len(work) > 1:
        errors.append("Conflicting active Epics")
    plans = {r["metadata"].get("epic_id"): r for r in records if r["metadata"].get("document_type") == "epic_plan"}
    deps = {cell_id(r["ID"]): re.findall(r"EPIC-\d+", r["Dependencies"]) for r in rows}
    visiting, seen = set(), set()

    def visit(key):
        if key in visiting:
            errors.append(f"Dependency cycle at {key}")
        elif key not in seen:
            visiting.add(key)
            for dep in deps.get(key, ()):
                visit(dep)
            visiting.remove(key)
            seen.add(key)

    candidates, blocked = [], []
    for row in rows:
        key = cell_id(row["ID"])
        visit(key)
        if row["Status"] != "PLANNED":
            continue
        reasons = [d for d in deps[key] if statuses.get(d) != "COMPLETED"]
        if row["Dependencies"].strip(" -–—") and not deps[key]:
            reasons.append("unresolved dependency")
        if row["Blocked by"].strip(" -–—"):
            reasons.append("blocked")
        if row["Readiness"] != "READY":
            reasons.append("outline")
        plan = plans.get(key)
        if not plan or plan["metadata"].get("document_status") != "approved" or not plan["path"].startswith("execution/planned/"):
            reasons.append("missing approved planned workspace")
        if reasons:
            blocked.append({"epic": key, "reasons": reasons})
        else:
            candidates.append(key)
    active = [r for r in records if r["path"].startswith(("execution/active/", "execution/paused/"))
              and r["metadata"].get("document_type") == "task"
              and r["metadata"].get("status") not in ("DONE", "CANCELLED")]
    if len(plans) != sum(r["metadata"].get("document_type") == "epic_plan" for r in records):
        errors.append("Duplicate Epic workspace")
    if len({r["metadata"].get("id") for r in active}) < len(active):
        errors.append("Duplicate active TASK ID")
    order = {}
    for key in work:
        if key in plans:
            for i, (ident, needs) in enumerate(task_sequence(root, plans[key]["path"])):
                order[ident] = (i, needs)
    done = {r["metadata"].get("id") for r in records if r["metadata"].get("status") == "DONE"}
    active.sort(key=lambda r: (r["metadata"].get("epic_id") not in work, r["metadata"].get("status") == "TODO",
                               order.get(r["metadata"].get("id"), (len(records), []))[0], r["path"]))
    task_rows = []
    for record in active:
        meta = record["metadata"]
        ident = meta.get("id")
        blockers = list(meta.get("blocked_by") or [])
        if meta.get("epic_id") not in work:
            blockers.append("inactive Epic")
        if meta.get("status") == "TODO":
            if ident not in order:
                blockers.append("verify plan order")
            if meta.get("definition_status") != "approved":
                blockers.append("unapproved definition")
            blockers.extend(sorted(set(order.get(ident, (0, []))[1]) - done))
        task_rows.append(dict(id=ident, gate=GATE_BY_STATUS.get(meta.get("status")), path=record["path"], blockers=blockers))
    git = git_status(root)
    for key in work:
        if key not in plans or not plans[key]["path"].startswith("execution/active/"):
            errors.append(f"Missing active workspace: {key}")
        elif plans[key]["metadata"].get("document_status") != "approved":
            errors.append(f"Unapproved active workspace: {key}")
        elif plans[key]["metadata"].get("git_branch") not in (None, git.get("branch")):
            errors.append(f"Branch mismatch: {key}")
    local = within(root, ".ai/local")
    for journal in local.glob("*-transaction"):
        errors.append(f"Check pending transaction: {journal.name}")
    action = "inspect_errors" if errors else "resume" if work else "request_epic_start" if candidates else "inspect_backlog"
    if work and not errors and statuses[work[0]] == "ACTIVE":
        underway = [t for t in task_rows if t["gate"] != "task_start" and "inactive Epic" not in t["blockers"]]
        selectable = underway or task_rows
        selected = next((t for t in selectable if not t["blockers"]), None)
    else:
        selected = None
    return dict(action=action, git_available=git["available"], active_epics=work, candidates=candidates[:limit], blocked=blocked[:limit],
                tasks=task_rows[:limit], next_task=selected,
                totals=dict(records=len(records), candidates=len(candidates), blocked=len(blocked), tasks=len(active)),
                fingerprint=digest(canonical([rows, archived, records]).encode()), errors=errors,
                scope="Advisory only. Check approved task order, blockers and user decisions. No auto-start.")


def architecture(root):
    rules = project_settings(root).get("forbidden_imports", [])
    if not isinstance(rules, list):
        raise ForgeError("forbidden_imports requires a list")
    edges, errors = dependencies(root)
    findings = []
    for rule in rules:
        if not isinstance(rule, dict) or not all(isinstance(rule.get(k), str) and rule[k] for k in ("from", "to")):
            raise ForgeError("Each forbidden import needs from/to globs")
        for src, dst, _ in edges:
            if fnmatch.fnmatchcase(src, rule["from"]) and fnmatch.fnmatchcase(dst, rule["to"]):
                findings.append({"source": src, "target": dst, "rule": rule})
    return dict(errors=errors, findings=findings, checked_edges=len(edges), rules=len(rules),
                scope="Advisory local Python, relative JS/TS and optional Go imports. Dynamic imports may be missing.")


def doctor(root):
    """No provider processes, network, persistent database or workspace writes."""
    import sys
    from forge_adapters import preview
    from forge_core import budget
    manifest = load_yaml(root, ".ai/framework/manifest.yaml")
    issues, roles = [], {}
    db = sqlite3.connect(":memory:")
    try:
        db.execute("CREATE VIRTUAL TABLE probe USING fts5(body)")
    except sqlite3.Error:
        issues.append("SQLite FTS5 unavailable")
    finally:
        db.close()
    for agent in manifest["subagents"]:
        a = load_yaml(root, f".ai/framework/agents/{agent}.yaml")
        roles[agent] = dict(write=a["write_policy"]["mode"], network=a["network_policy"]["mode"],
                            codex_sandbox=a["codex_sandbox_mode"], claude_tools=a["claude_tools"],
                            delegate=a["spawn_policy"])
    installed = within(root, ".ai/project.yaml").is_file()
    drift, permissions = [], {}
    if installed:
        try:
            report, outputs, *_ = preview(root)
            drift = [item["path"] for item in report["changes"]]
            from forge_core import frontmatter
            for name in roles:
                file = f".opencode/agents/{name}.md"
                if file in outputs:
                    meta = frontmatter(outputs[file].decode())
                    permissions[name] = meta.get("permissions", meta.get("permission"))
        except (OSError, ForgeError, KeyError, ValueError) as exc:
            issues.append(str(exc))
    paths = [p for p in ("AGENTS.md", ".ai/templates/adapters/codex/AGENTS.md") if within(root, p).is_file()]
    paths += [f".ai/framework/skills/{s}/SKILL.md" for s in manifest["skills"]]
    docs = {name: within(root, name).is_file() for name in
            ("SPEC.md", "ARCHITECTURE.md", "BACKLOG.md", ".ai/project.yaml", ".ai/framework.lock")}
    return dict(bootstrap_files=docs, python=sys.version.split()[0], git=git_status(root).get("available"), installed=installed,
                roles=roles, opencode_expected=permissions, adapter_drift=drift, errors=issues,
                budgets=budget(root, paths), runtime_isolation="unverified; declarations are not OS enforcement")
