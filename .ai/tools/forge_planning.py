"""Derive reviewable grants and prepare only explicitly bounded Backlog work."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shlex

import forge_lifecycle as life
from forge_core import ForgeError, canonical, inventory, load_yaml, table_rows, text, workflow_state


def _argv(values, gaps, name):
    result = []
    for value in values:
        if isinstance(value, str) and not re.search(r'[&|;<>$\x60\\\n\r{}]', value):
            try:
                value = shlex.split(value)
            except ValueError:
                pass
        if isinstance(value, list) and value and all(isinstance(part, str) and part for part in value):
            result.append(value)
        else:
            gaps.append(f"{name}: supply a trusted argv array for an unresolved command")
    if not result:
        gaps.append(f"{name}: missing commands")
    return result


def draft(root, args):
    from forge_autonomy import preview
    from forge_delivery import _files
    from forge_sessions import PROVIDERS

    if args.provider not in PROVIDERS:
        raise ForgeError("Unknown provider")
    selected = args.epic or [preview(root)["epic"]]
    if len(set(selected)) != len(selected):
        raise ForgeError("Duplicate Epic in draft")
    config = load_yaml(root, ".ai/project.yaml")
    defaults = config.get("autonomy", {}).get("checks", {})
    quality = config.get("quality", {})
    records, errors = inventory(root)
    if errors:
        raise ForgeError("; ".join(errors))
    gaps = []

    def commands(stage, fallback=None):
        items = defaults.get(stage)
        if items is None:
            items = [item for key, values in quality.get(fallback, {}).items()
                     if key.endswith("_commands") and isinstance(values, list) for item in values] if fallback else []
        return _argv(items if isinstance(items, list) else [], gaps, stage)

    task_checks = commands("task", "task")
    gates = {key: commands(key, source) for key, source in (
        ("validation", "epic"), ("fuzzing", None), ("acceptance", None))}
    epics = {}
    for epic in selected:
        row = life._epic_row(root, epic)
        members = [r for r in records if r["metadata"].get("epic_id") == epic and
                   r["path"].startswith(("execution/active/", "execution/planned/"))]
        if not members:
            if row["Status"] != "PLANNED" or row["Readiness"] != "READY":
                raise ForgeError("Draft requires a prepared or READY Epic")
            gaps.append(f"{epic}: define one exact file scope and checks per planning slot")
            epics[epic] = {"planning": [{"production": [], "supporting": [], "checks": task_checks}], **gates}
            continue
        tasks = {}
        for record in members:
            meta = record["metadata"]
            if meta.get("document_type") != "task" or meta.get("status") == "DONE":
                continue
            body = text(root, record["path"])
            packet = workflow_state(body).get("review_packet") or {}
            spec = {"production": packet.get("production_review_paths") or [],
                    "supporting": packet.get("supporting_evidence_paths") or [], "checks": task_checks}
            if not spec["production"] and not spec["supporting"]:
                column = "Repository path and symbol or section"
                for item in table_rows(body, "Planned Change Map", {column}, optional=True):
                    path = item[column].strip().strip(chr(96))
                    if re.fullmatch(r"[\w./-]+", path):
                        spec["production"].append(path)
                    else:
                        gaps.append(f"{meta['id']}: resolve {item[column]}")
                if spec["production"]:
                    gaps.append(f"{meta['id']}: confirm production/supporting classification")
            try:
                _files(spec)
            except ForgeError as error:
                gaps.append(f"{meta['id']}: {error}")
            tasks[meta["id"]] = spec
        epics[epic] = {"tasks": tasks, **gates}
    policy = dict(provider=args.provider, decision_ref=args.decision_ref,
                  expires_at=(datetime.now(timezone.utc) + timedelta(hours=8)).isoformat(timespec="seconds"),
                  max_sessions=60, timeout_seconds=21600, epics=epics)
    if args.output:
        target = args.output.resolve()
        if target.is_relative_to(root):
            raise ForgeError("Store the policy outside the repository")
        with target.open("x", encoding="utf-8") as file:
            json.dump(policy, file, ensure_ascii=False, indent=2)
    return {"draft": policy, "needs_review": gaps, "output": str(args.output) if args.output else None}


def _field(value):
    return " ".join(value.split()).replace("|", "¦")


def _header(template, fields):
    return life._with_frontmatter(template, fields).split("\n# ", 1)[0].rstrip()


def _task(template, epic, identity, detail, scope, run_id):
    header = _header(template, dict(id=identity, epic_id=epic, definition_status="approved",
        created_at=life._today(), definition_approved_at=life._today(), authorization_run=run_id,
        risk_flags=["delegated_planning"]))
    paths = "\n".join(f"| {kind} | {path} | modify/create | {detail['scope']} |"
                      for kind in ("production", "supporting") for path in scope[kind])
    tail = template.split("## Workflow State", 1)[1]
    return f"""{header}

# {identity} — {detail['title']}

## Goal

{detail['goal']}

## Context

See ../plan.md and {detail['references']}

## Scope

{detail['scope']}

## Out of Scope

All other files, public contract changes and unapproved requirements.

## Constraints

Keep the approved interfaces and checks. No external actions.

## Affected Surface and Risk

{detail['risk']}

## Contract Sketch

No public interface change. {detail['contract']}

## Planned Change Map

| System part | Repository path and symbol or section | Action | Planned change and reason |
| --- | --- | --- | --- |
{paths}

## Delivery Track

standard

## Acceptance Criteria

- AC-1 — {detail['acceptance']}

## Verification Plan

- **Approach:** {detail['approach']}
- **Fuzzing impact:** {detail['fuzzing']}
- **Task fuzz smoke:** {detail['smoke']}

### Planned Test Cases

| Case | AC or risk | Scenario and inputs/preconditions | Expected observable result and independent source | Level and target | Existing or new | Expected RED or rationale |
| --- | --- | --- | --- | --- | --- | --- |
| TC-1 | AC-1 | {detail['scenario']} | {detail['oracle']} | {detail['target']} | {detail['reuse']} | {detail['red']} |

### Check Selection and Execution

    {canonical(scope['checks'])}

## Review Focus

{detail['review']}

## Manual Verification

{detail['verification']}

## References

{detail['references']}

## Workflow State{tail}"""


def prepare(executor, epic, grant):
    root, owner = executor.root, executor.run
    row = life._epic_row(root, epic)
    if row["Status"] != "PLANNED" or row["Readiness"] != "READY":
        raise ForgeError("Planning requires a READY Backlog entry")
    folder = Path("execution/planned") / (epic + "-delegated")
    if any((root / "execution/planned").glob(epic + "-*")):
        raise ForgeError("Refusing to overwrite an existing workspace")
    executor.active = None
    owner.checkpoint("preparation", epic=epic, task=None, task_path=None, stage="planning")
    slots = grant["planning"]
    first = life.next_id(root, "task")["next_id"].split("-")[1]
    ids = ["TASK-" + str(int(first) + i).zfill(len(first)) for i in range(len(slots))]
    context = {"backlog": row, "authorized_tasks": dict(zip(ids, slots)),
               "checks": {gate: grant[gate] for gate in ("validation", "fuzzing", "acceptance")},
               "instructions": "Follow Forge Epic preparation. Use approved SPEC, ARCHITECTURE, ADR and Backlog "
               "only. Cite sources. Never invent business decisions. BLOCKED on missing evidence, external "
               "requirements, public interface changes, additional files, weak checks or unresolvable ambiguity. "
               "Fill each artifact field with concrete project-specific evidence. No writes."}
    evidence = {}
    notes = []

    def stage(role, name, fields, **extra):
        result = executor.session(role, {**context, "stage": name, "prior": evidence,
                                "required_artifact": {k: "<" + k + ">" for k in fields}, **extra}, ["PROPOSED"])
        evidence[name] = {k: _field(v) for k, v in result["artifact"].items()}
        notes.extend(result["notes"])
        owner.checkpoint("planning_stage", "stage", stage=name, result=result)
        return evidence[name]

    goal = stage("solution-architect", "objective", ["objective", "outcome", "requirements", "sources"])
    api = stage("solution-architect", "interfaces", ["interfaces", "dependencies", "constraints"])
    risk = stage("solution-architect", "critical_paths",
                 ["risks", "profiles", "acceptance", "scenario", "oracle", "fuzzing", "gates"])
    split = stage("epic-planner", "decomposition", ["strategy", *ids], mode="decompose")
    template = text(root, ".ai/templates/TASK.md")
    order, updates = [], {}
    for i, identity in enumerate(ids):
        detail = stage("epic-planner", identity, [
            "title", "goal", "references", "scope", "risk", "contract", "acceptance", "approach", "fuzzing",
            "smoke", "scenario", "oracle", "target", "reuse", "red", "review", "verification"],
            mode="detail", task=identity)
        order.append(f"| {i+1} | {identity} | {split[identity]} | {ids[i-1] if i else '—'} |")
        updates[(folder / "tasks" / (identity + ".md")).as_posix()] = _task(
            template, epic, identity, detail, slots[i], owner.id).encode()
    review = executor.session("plan-check", {**context, "proposal": evidence}, ["APPROVED"])
    notes.extend(review["notes"])
    verdict = {"decision_ref": executor.policy["decision_ref"], "run": owner.id,
               "kind": "delegated", "review": review}
    header = _header(text(root, ".ai/templates/plan.md"), dict(epic_id=epic, document_status="approved",
        created_at=life._today(), approved_at=life._today(), authorization_run=owner.id,
        language=load_yaml(root, ".ai/project.yaml").get("documentation_language") or "en"))
    sections = {"Epic Objective": goal["objective"], "Expected Outcome": goal["outcome"],
                "Dependencies": api["dependencies"], "Risks": risk["risks"],
                "Implementation Strategy": split["strategy"] + "\n\n" + api["interfaces"] + "\n\n" + api["constraints"],
                "Research Context": goal["sources"], "Requirement Coverage": goal["requirements"],
                "External Source Coverage": "None", "Quality Profiles and Risk Strategy": risk["profiles"],
                "Ordered Task Sequence": "| Order | Task | Intended outcome | Depends on |\n| --- | --- | --- | --- |\n"
                                         + "\n".join(order),
                "Epic Acceptance Criteria": risk["acceptance"],
                "Epic Verification Plan": "| Scenario | Requirement or risk | Cross-Task scenario | Expected observable result and source | Owning Tasks / case references | Check and execution gate |\n"
                 "| --- | --- | --- | --- | --- | --- |\n"
                 f"| ES-1 | {risk['risks']} | {risk['scenario']} | {risk['oracle']} | {', '.join(ids)} | {risk['gates']} |",
                "Epic Fuzzing Plan": risk["fuzzing"], "Mandatory Quality Gates": "    " + canonical(context["checks"]),
                "Plan Approval": "    " + canonical(verdict), "Epic Validation Summary": "Pending",
                "Fuzzing Summary": "Pending", "Epic User Validation History": "No human decision recorded."}
    body = header + f"\n\n# {epic} — Execution Plan\n"
    for title, value in sections.items():
        body += f"\n## {title}\n\n{value}\n"
    updates[(folder / "plan.md").as_posix()] = body.encode()
    executor.guard()
    token = life.mutation_preview(root, "delegated-planning", updates)[0]["preview_token"]
    life.mutation_apply(root, "delegated-planning", updates, token, validator=life._validate_project)
    executor.active = folder
    executor.journal(epic, "Delegated plan approval " + review["summary"])
    for note in notes:
        executor.journal("Planning", note)
    owner.checkpoint("plan_approved", "stage", stage="plan_approved", result=verdict)
    return {"tasks": dict(zip(ids, slots)), **context["checks"]}
