#!/usr/bin/env python3
"""Forge local automation. Run with --help; successful commands print compact JSON."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from forge_core import ForgeError, budget, canonical, context, frontmatter, load_yaml, rules_check, section, snapshot, task_context, text, validate, within


def authorization(root, task_path):
    config = load_yaml(root, ".ai/project.yaml")
    policy = config.get("automation", {}).get("authorization", {})
    if policy.get("mode", "strict") != "bounded_task_starts":
        return {"authorized": False, "reason": "Separate Task Start required by strict policy"}
    if not policy.get("decision_ref") or not policy.get("approved_by"):
        raise ForgeError("Bounded authorization requires a recorded user decision and approver")
    try:
        expiry = datetime.fromisoformat(policy["expires_at"].replace("Z", "+00:00"))
        if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
            raise ForgeError("Bounded authorization expired or lacks timezone")
    except (KeyError, TypeError, ValueError) as exc:
        raise ForgeError("A future ISO expires_at with timezone is required") from exc
    task = frontmatter(text(root, task_path))
    if task.get("status") != "TODO" or task.get("definition_status") != "approved":
        return {"authorized": False, "reason": "Task is not approved TODO"}
    current = snapshot(root, [task_path])["fingerprint"]
    entries = policy.get("task_starts", [])
    match = next((e for e in entries if e.get("task_path") == task_path and e.get("definition_fingerprint") == current), None)
    return {"authorized": match is not None, "decision_ref": policy["decision_ref"],
            "reason": "Exact approved definition matches" if match else "Task absent or definition changed",
            "remaining_checks": ["dependencies", "blockers", "no other code-writing task", "delivery-track eligibility"],
            "grants": ["Task Start only"] if match else []}


def parser():
    from forge_runtime import DEFAULT_CHECK_TIMEOUT, DEFAULT_ROLE_TIMEOUT

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", default=".", help="Target project root; never bootstraps it")
    sub = p.add_subparsers(dest="command", required=True)
    from forge_autonomy import register as register_autonomy
    register_autonomy(sub)
    c = sub.add_parser("mutation-plan", help="Show the planned selection and check recorded user approval")
    c.add_argument("campaign", help="Campaign YAML path relative to the project root")
    c.add_argument("--check-approval", action="store_true")
    c.add_argument("--batch", help="Check pilot readiness before dispatching this approved batch")
    c = sub.add_parser("mutation-metrics", help="Compute ratios for compatible disjoint completed runs")
    c.add_argument("runs", nargs="+", help="Project-relative MUT YAML paths")
    c = sub.add_parser("context", help="Compact metadata inventory; no model invocation")
    c.add_argument("--task", metavar="TASK-ID", help="Return the named TASK, its Epic and acceptance criteria")
    c.add_argument("--offset", type=int)
    c.add_argument("--limit", type=int)
    c.add_argument("--include-completed", action="store_true")
    c.add_argument("--stage", choices=["start", "implementation", "review", "testing", "acceptance", "resume"])
    c.add_argument("--for", dest="audience", choices=["orchestrator", "implementer", "tester", "reviewer", "epic-planner"])
    c = sub.add_parser("next", help="Single-pass work selection and blockers, no authorization")
    c.add_argument("--limit", type=int, default=8)
    sub.add_parser("doctor", help="Inspect effective templates, permissions, drift and prompt budgets")
    sub.add_parser("architecture", help="Check configured import boundaries on tracked files")
    c = sub.add_parser("section", help="List headings or extract exact ATX section(s)")
    c.add_argument("path")
    c.add_argument("--heading")
    c.add_argument("--line", type=int, help="Exact heading line, own text only")
    c.add_argument("--offset", type=int, default=0)
    c.add_argument("--limit", type=int, default=12000)
    for name in ("fingerprint", "budget"):
        c = sub.add_parser(name)
        c.add_argument("paths", nargs="+")
    sub.add_parser("rules", help="Read-only project rule drift report; no writes and no model calls")
    c = sub.add_parser("validate")
    c.add_argument("--project", action="store_true")
    c.add_argument("--adapters", action="store_true")
    c = sub.add_parser("adapters", help="Preview by default; apply exact reviewed preview token")
    c.add_argument("--diff", action="store_true")
    c.add_argument("--apply", metavar="PREVIEW_TOKEN")
    c.add_argument("--approve-collision", action="append", default=[])
    c.add_argument("--recover", action="store_true")
    migrate = sub.add_parser("migrate", help="Deterministic framework migration; stage .ai-next/ and run from the staged bundle")
    migrate.add_argument("--diff", action="store_true")
    migrate.add_argument("--apply", metavar="PREVIEW_TOKEN")
    migrate.add_argument("--set", dest="sets", action="append", default=[])
    migrate.add_argument("--router-shared")
    migrate.add_argument("--approve-collision", action="append", default=[])
    migrate.add_argument("--recover", action="store_true")
    c = sub.add_parser("checks", help="Execute only an approved JSON check packet")
    c.add_argument("packet")
    c.add_argument("--execute", action="store_true")
    c.add_argument("--reuse", action="store_true")
    c.add_argument("--task", help="Record observed check metrics for this canonical TASK")
    sub.add_parser("metrics")
    c = sub.add_parser("evaluate", help="List control tasks or compare independently measured trial cohorts")
    c.add_argument("trials", nargs="?")
    c = sub.add_parser("knowledge-check", help="Read-only finding applicability; never proof of truth")
    c.add_argument("path")
    c.add_argument("--finding")
    c = sub.add_parser("knowledge-health", help="Review knowledge issues and optional Git baseline")
    c.add_argument("--base")
    c.add_argument("--limit", type=int, default=50)
    c = sub.add_parser("navigation-suggest", help="Survey Git-visible docs without registering them")
    c.add_argument("--limit", type=int, default=30)
    c = sub.add_parser("knowledge-map", help="Build an offline HTML graph under .ai/local")
    c.add_argument("target", nargs="?", help="Optional ID or path for a focused map")
    c.add_argument("--depth", type=int, default=3)
    c.add_argument("--limit", type=int, default=300)
    c = sub.add_parser("metrics-record")
    c.add_argument("packet")
    c = sub.add_parser("task-start-check")
    c.add_argument("task")
    c = sub.add_parser("next-id", help="Monotonic max-plus-one identifier allocation")
    c.add_argument("--kind", required=True, choices=["task", "bug", "inv", "int", "epic", "adr", "mut"])
    c = sub.add_parser("identity-check", help="Compact canonical identity and link diagnostics")
    c.add_argument("--path", action="append", default=[], help="Include hashes/declarations for these canonical files")
    c.add_argument("--details", action="store_true", help="Include the full declaration and file-hash maps")
    c = sub.add_parser("records-write", help="Render ID aliases and write a validated canonical batch")
    c.add_argument("packet")
    c.add_argument("--apply", metavar="PREVIEW_TOKEN")
    c = sub.add_parser("links-repair", help="Preview repairs of uniquely resolvable record links")
    c.add_argument("--apply", metavar="PREVIEW_TOKEN")
    sub.add_parser("records-recover", help="Recover the shared lifecycle record transaction")
    c = sub.add_parser("evidence-check", help="Recompute recorded evidence fingerprints; verdicts, not judgments")
    c.add_argument("task", nargs="?")
    c.add_argument("--epic")
    c = sub.add_parser("review-packet", help="Assemble the compact Review Packet from recorded TASK data")
    c.add_argument("path")
    c.add_argument("--format", choices=["compact", "expanded"], default="compact",
                   help="Share Git patches between surfaces, or emit the original inline diffs")
    c = sub.add_parser("checks-new", help="Write or extend an approved-checks packet; explicit argv only")
    c.add_argument("output")
    c.add_argument("--stage", required=True, choices=["task", "epic"])
    c.add_argument("--input", dest="inputs", action="append", default=[])
    c.add_argument("--cacheable", action="store_true")
    c.add_argument("--inputs-complete", action="store_true")
    c.add_argument("--id", required=True)
    c.add_argument("--timeout", type=float, default=DEFAULT_CHECK_TIMEOUT,
                   help="Command limit in seconds (default: %(default)s). Increase for long checks.")
    c.add_argument("--cwd", default=".")
    # Consume the executable first so Forge options can follow the output path,
    # while all later flags (even --timeout) belong to the child.
    c.add_argument("executable", help="Use -- before the command and its arguments")
    c.add_argument("argv", nargs=argparse.REMAINDER)
    c = sub.add_parser("inv-create", help="Allocate the next INV and scaffold the canonical record")
    c.add_argument("--subject", required=True)
    c.add_argument("--area", required=True)
    c.add_argument("--paths", nargs="*", default=[])
    c.add_argument("--name")
    c.add_argument("--apply", metavar="PREVIEW_TOKEN")
    backlog = sub.add_parser("backlog", help="Exact-row Backlog edits through preview/apply")
    backlog_sub = backlog.add_subparsers(dest="backlog_command", required=True)
    add_bug = backlog_sub.add_parser("add-bug")
    add_bug.add_argument("--problem", required=True)
    add_bug.add_argument("--severity", required=True)
    add_bug.add_argument("--priority", required=True)
    add_bug.add_argument("--requirement", default="—")
    add_bug.add_argument("--sources", default="—")
    add_bug.add_argument("--research", default="—")
    add_bug.add_argument("--id")
    add_bug.add_argument("--apply", metavar="PREVIEW_TOKEN")
    update_row = backlog_sub.add_parser("update-row")
    update_row.add_argument("--id", required=True)
    update_row.add_argument("--set", dest="sets", action="append", required=True)
    update_row.add_argument("--move-before")
    update_row.add_argument("--apply", metavar="PREVIEW_TOKEN")
    archive_row = backlog_sub.add_parser("archive-row", help="Move one terminal row to BACKLOG-ARCHIVE.md")
    archive_row.add_argument("--id", required=True)
    archive_row.add_argument("--apply", metavar="PREVIEW_TOKEN")
    archive_all = backlog_sub.add_parser("archive-all", help="Backfill every legacy terminal row in one transaction")
    archive_all.add_argument("--apply", metavar="PREVIEW_TOKEN")
    stale_rows = backlog_sub.add_parser("stale-rows", help="Read-only staleness report from Git row history")
    stale_rows.add_argument("--older-than", type=int, default=90)
    c = sub.add_parser("query", help="Ranked record pointers from the derived local search index")
    c.add_argument("text")
    c.add_argument("--kind", help="Comma-separated filter: SPEC,ARCH,DOC,TASK,INV,INT,ADR,PLAN,EPIC,BUG")
    c.add_argument("--area")
    c.add_argument("--since", help="YYYY-MM or YYYY-MM-DD floor on recorded dates")
    c.add_argument("--limit", type=int, default=20)
    c.add_argument("--match", default="all", help="Literal term matching: all (default) or any")
    c.add_argument("--workflow", help="Known Forge skill ID for local search telemetry")
    second = c.add_mutually_exclusive_group()
    second.add_argument("--also", help="Second query against the same reconciled corpus")
    second.add_argument("--contracts", help="Second topic query over SPEC/ADR without area or date restrictions")
    c.add_argument("--expand", action="store_true", help="Include project aliases and Russian word stems")
    c.add_argument("--hybrid", action="store_true", help="Fuse sections, metadata, substrings and typo candidates")
    c = sub.add_parser("impact", help="Navigate requirements, records, files and optional import candidates")
    selection = c.add_mutually_exclusive_group(required=True)
    selection.add_argument("target", nargs="?")
    selection.add_argument("--changed", action="store_true", help="Inspect Git changes including untracked files")
    c.add_argument("--base", help="Compare worktree to this commit with --changed (default HEAD)")
    c.add_argument("--format", choices=("json", "mermaid"), default="json")
    c.add_argument("--depth", type=int, default=2)
    c.add_argument("--limit", type=int, default=30)
    c.add_argument("--code", action="store_true")
    c.add_argument("--history", action="store_true", help="Include ID mentions in the last 50 non-merge commit subjects")
    index = sub.add_parser("index", help="Derived search index maintenance")
    index_sub = index.add_subparsers(dest="index_command", required=True)
    index_sub.add_parser("rebuild")
    index_sub.add_parser("status")
    transition = sub.add_parser("transition", help="Execute one approved status transition")
    transition_sub = transition.add_subparsers(dest="transition_command", required=True)
    transition_task = transition_sub.add_parser("task")
    transition_task.add_argument("path")
    transition_task.add_argument("--to", required=True)
    transition_task.add_argument("--apply", metavar="PREVIEW_TOKEN")
    transition_epic = transition_sub.add_parser("epic")
    transition_epic.add_argument("epic_id")
    transition_epic.add_argument("--to", required=True)
    transition_epic.add_argument("--apply", metavar="PREVIEW_TOKEN")
    c = sub.add_parser("epic-start", help="Atomic planned-to-active workspace move plus Backlog transition")
    c.add_argument("epic_id")
    c.add_argument("--branch", help="Record the agreed local branch; it must already be checked out")
    c.add_argument("--apply", metavar="PREVIEW_TOKEN")
    c = sub.add_parser("epic-complete", help="Atomic active-to-completed workspace move plus Backlog transition")
    c.add_argument("epic_id")
    c.add_argument("--apply", metavar="PREVIEW_TOKEN")
    c = sub.add_parser("local-clean", help="Preview or remove expired Forge logs, cache and transient prompts")
    c.add_argument("--keep-days", type=int, default=7)
    c.add_argument("--include-logs", action="store_true", help="Also consider top-level .ai/local/*.log")
    c.add_argument("--epic", help="Also clear disposable scratch files for an archived completed Epic")
    c.add_argument("--apply", metavar="PREVIEW_TOKEN")
    c = sub.add_parser("accept-record", help="Record explicit acceptance facts and set one TASK DONE")
    c.add_argument("path")
    c.add_argument("--by", required=True)
    c.add_argument("--decision-ref", required=True)
    c.add_argument("--notes")
    c.add_argument("--resolve-bug")
    c.add_argument("--follow-up-root-cause", dest="followup_root_cause")
    c.add_argument("--follow-up-fix-target", dest="followup_fix_target")
    c.add_argument("--follow-up-rationale", dest="followup_rationale")
    c.add_argument("--follow-up-disposition", dest="followup_disposition")
    c.add_argument("--apply", metavar="PREVIEW_TOKEN")
    c = sub.add_parser("commit-scoped", help="Stage exactly the recorded TASK scope under the Git policy")
    c.add_argument("path")
    c.add_argument("--message")
    c.add_argument("--paths", nargs="*", default=[])
    c.add_argument("--authorized", action="store_true")
    c = sub.add_parser("role", help="Bounded external planner/reviewer transport; no automatic fallback")
    c.add_argument("--orchestrator", required=True, choices=["codex", "claude"])
    from forge_adapters import ROUTED_ROLES
    c.add_argument("--role", required=True, choices=ROUTED_ROLES)
    c.add_argument("--compact", action="store_true", help="Return role answer without provider envelope")
    c.add_argument("--planner-mode", choices=["roadmap", "decompose", "replan", "detail"])
    c.add_argument("--prompt-file")
    c.add_argument("--assignment-file", help="Assignment only; the helper embeds the neutral contract itself")
    c.add_argument("--preflight", action="store_true")
    c.add_argument("--timeout", type=float, default=DEFAULT_ROLE_TIMEOUT,
                   help="External role limit in seconds (default: %(default)s), excluding preflight")
    c.add_argument("--task", help="Record observed role duration, calls and available usage for this TASK")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    root = Path(args.root).resolve()
    metric_task = None
    if args.command in ("role", "checks") and args.task:
        metric_task = frontmatter(text(root, args.task))
        if metric_task.get("document_type") != "task" or not metric_task.get("id"):
            raise ForgeError("--task must identify a canonical TASK")
        if metric_task.get("delivery_track", "standard") not in ("fast", "standard"):
            raise ForgeError("Invalid metric TASK delivery track")
    if (getattr(args, "offset", None) is not None and args.offset < 0 or
            getattr(args, "limit", None) is not None and args.limit <= 0):
        raise ForgeError("offset must be non-negative and limit positive")
    if args.command == "autonomy":
        from forge_autonomy import execute
        result = execute(root, args)
    elif args.command in ("next", "architecture", "doctor"):
        from forge_context import architecture, doctor, queue
        result = queue(root, args.limit) if args.command == "next" else (doctor(root) if args.command == "doctor" else architecture(root))
    elif args.command == "context":
        if args.stage or args.audience:
            from forge_context import packet
            if not args.task:
                raise ForgeError("--stage/--for require --task")
            result = packet(root, args.task, args.stage, args.audience or "orchestrator",
                            args.limit or 9000, args.offset or 0, args.include_completed)
        elif args.task is not None:
            if args.offset is not None or args.limit is not None:
                raise ForgeError("--task cannot be paginated; omit --offset and --limit")
            result = task_context(root, args.task, args.include_completed)
        else:
            result = context(root, args.offset or 0, args.limit or 30, args.include_completed)
    elif args.command == "section":
        result = section(root, args.path, args.heading, args.offset, args.limit, args.line)
    elif args.command == "fingerprint":
        result = snapshot(root, args.paths)
    elif args.command == "budget":
        result = budget(root, args.paths)
    elif args.command == "task-start-check":
        result = authorization(root, args.task)
    elif args.command == "next-id":
        from forge_lifecycle import next_id
        result = next_id(root, args.kind)
    elif args.command == "identity-check":
        from forge_records import identity_check
        result = identity_check(root)
        result["identity_count"] = len(result["declarations"])
        if args.path:
            selected = {within(root, name).relative_to(root).as_posix() for name in args.path}
            unknown = selected - set(result["file_hashes"])
            if unknown:
                raise ForgeError("Not an existing canonical record: " + ", ".join(sorted(unknown)))
            result["file_hashes"] = {p: h for p, h in result["file_hashes"].items() if p in selected}
            result["declarations"] = {i: paths for i, paths in result["declarations"].items()
                                      if any(p in selected for p in paths)}
        elif not args.details:
            result.pop("file_hashes")
            result.pop("declarations")
    elif args.command == "records-write":
        from forge_records import records_write
        result = records_write(root, json.loads(text(root, args.packet)), args.apply)
    elif args.command == "links-repair":
        from forge_records import links_repair
        result = links_repair(root, args.apply)
    elif args.command == "records-recover":
        from forge_core import Transaction
        result = Transaction(root, "lifecycle").restore()
    elif args.command == "evidence-check":
        from forge_lifecycle import evidence_check, evidence_check_epic
        if bool(args.task) == bool(args.epic):
            raise ForgeError("Pass either a TASK path or --epic <EPIC-ID>")
        result = evidence_check_epic(root, args.epic) if args.epic else evidence_check(root, args.task)
    elif args.command == "review-packet":
        from forge_lifecycle import review_packet
        result = review_packet(root, args.path, compact=args.format == "compact")
    elif args.command == "checks-new":
        from forge_runtime import checks_new
        argv = [args.executable, *args.argv]
        result = checks_new(root, args.output, args.stage, args.inputs, args.id, argv, args.timeout,
                            args.cacheable, args.inputs_complete, args.cwd)
    elif args.command == "inv-create":
        from forge_lifecycle import inv_create
        result = inv_create(root, args.subject, args.area, args.paths, args.name, args.apply)
    elif args.command == "backlog":
        from forge_lifecycle import backlog_add_bug, backlog_update_row
        sets = {}
        for item in args.sets if args.backlog_command == "update-row" else []:
            if "=" not in item:
                raise ForgeError("--set expects Column=Value")
            column, value = item.split("=", 1)
            sets[column.strip()] = value
        if args.backlog_command == "add-bug":
            result = backlog_add_bug(root, args.problem, args.severity, args.priority, args.requirement,
                                     args.sources, args.research, args.id, args.apply)
        elif args.backlog_command == "archive-row":
            from forge_lifecycle import backlog_archive_row
            result = backlog_archive_row(root, args.id, args.apply)
        elif args.backlog_command == "archive-all":
            from forge_lifecycle import backlog_archive_all
            result = backlog_archive_all(root, args.apply)
        elif args.backlog_command == "stale-rows":
            from forge_lifecycle import backlog_stale_rows
            result = backlog_stale_rows(root, args.older_than)
        else:
            result = backlog_update_row(root, args.id, sets, args.move_before, args.apply)
    elif args.command == "transition":
        from forge_lifecycle import transition_epic, transition_task
        if args.transition_command == "task":
            result = transition_task(root, args.path, args.to, args.apply)
        else:
            result = transition_epic(root, args.epic_id, args.to, args.apply)
    elif args.command == "epic-start":
        from forge_lifecycle import epic_start
        result = epic_start(root, args.epic_id, args.apply, branch=args.branch)
    elif args.command == "local-clean":
        from forge_core import archived_backlog_rows
        from forge_runtime import local_cleanup
        if args.epic is not None and not any(
                row["cells"]["ID"].strip("`") == args.epic and row["cells"]["Status"] == "COMPLETED"
                for row in archived_backlog_rows(root, "Epic Roadmap")):
            raise ForgeError("Scratch cleanup requires a completed Epic in the archive")
        result = local_cleanup(root, keep_days=args.keep_days, epic_id=args.epic, apply_token=args.apply,
                               include_logs=args.include_logs)
    elif args.command == "epic-complete":
        from forge_lifecycle import epic_complete
        result = epic_complete(root, args.epic_id, args.apply)
    elif args.command == "accept-record":
        from forge_lifecycle import accept_record
        result = accept_record(root, args.path, args.by, args.decision_ref, notes=args.notes,
                               resolve_bug=args.resolve_bug, followup_root_cause=args.followup_root_cause,
                               followup_fix_target=args.followup_fix_target,
                               followup_rationale=args.followup_rationale,
                               followup_disposition=args.followup_disposition, apply_token=args.apply)
    elif args.command == "commit-scoped":
        from forge_lifecycle import commit_scoped
        result = commit_scoped(root, args.path, args.message, args.paths, args.authorized)
    elif args.command == "query":
        from forge_index import query_observed
        kinds = ([value.strip().upper() for value in args.kind.split(",") if value.strip()]
                 if args.kind else None)
        result = query_observed(root, args.text, kinds, args.area, args.since, args.limit, args.match, args.workflow,
                                args.expand, args.also, args.hybrid, args.contracts)
    elif args.command == "impact":
        from forge_graph import impact
        result = impact(root, args.target, args.depth, args.limit, args.code or args.format == "mermaid",
                        args.history, changed=args.changed, base=args.base)
        if args.format == "mermaid":
            from forge_code import mermaid
            print(mermaid(result))
            if result["errors"] or result["ambiguous"]:
                print(canonical(dict(errors=result["errors"], ambiguous=result["ambiguous"])), file=sys.stderr)
                return 1
            return 0
    elif args.command == "knowledge-check":
        from forge_knowledge import knowledge_check
        result = knowledge_check(root, args.path, args.finding)
    elif args.command == "knowledge-health":
        from forge_health import health
        result = health(root, args.base, args.limit)
    elif args.command == "navigation-suggest":
        from forge_health import survey
        result = survey(root, args.limit)
    elif args.command == "knowledge-map":
        from forge_map import export
        result = export(root, args.target, args.depth, args.limit)
    elif args.command == "index":
        from forge_index import rebuild as index_rebuild, status as index_status
        result = index_rebuild(root) if args.index_command == "rebuild" else index_status(root)
    elif args.command == "rules":
        result = rules_check(root)
    elif args.command == "mutation-plan":
        from forge_mutation import dispatch_plan, mutation_plan
        campaign = load_yaml(root, args.campaign)
        if args.batch and not args.check_approval:
            raise ForgeError("--batch requires --check-approval")
        result = dispatch_plan(root, campaign, args.batch) if args.batch else mutation_plan(campaign, args.check_approval)
    elif args.command == "mutation-metrics":
        from forge_mutation import run_metrics
        result = run_metrics([load_yaml(root, path) for path in args.runs])
    elif args.command == "validate":
        result = validate(root, args.project)
        if args.adapters:
            from forge_adapters import preview
            inspection = preview(root)[0]
            result["adapter_drift"] = [c["path"] for c in inspection["changes"]]
            result["passed"] = result["passed"] and not inspection["changes"]
    elif args.command == "adapters":
        from forge_adapters import apply, preview, recover
        if args.recover and args.apply:
            raise ForgeError("Choose apply or recovery")
        result = recover(root) if args.recover else apply(root, args.apply, args.approve_collision) if args.apply else preview(root, args.diff)[0]
    elif args.command == "migrate":
        from forge_migration import apply_migrate, preview_migrate, recover_migrate
        if args.recover and (args.apply or args.sets or args.router_shared):
            raise ForgeError("Choose recovery or a migration operation")
        sets = {}
        for item in args.sets:
            if "=" not in item:
                raise ForgeError("--set expects key=value")
            key, value = item.split("=", 1)
            sets[key.strip()] = value
        if args.recover:
            result = recover_migrate(root)
        elif args.apply:
            result = apply_migrate(root, args.apply, sets, args.router_shared, args.approve_collision)
        else:
            result = preview_migrate(root, args.router_shared, args.diff, sets)[0]
    elif args.command == "evaluate":
        from forge_eval import evaluate
        result = evaluate(json.loads(text(root, args.trials))) if args.trials else evaluate()
    elif args.command in ("checks", "metrics", "metrics-record"):
        from forge_runtime import checks, metrics, metrics_record
        if args.command == "metrics":
            result = metrics(root)
        else:
            packet = json.loads(text(root, args.packet))
            result = checks(root, packet, args.execute, args.reuse) if args.command == "checks" else metrics_record(root, packet)
    else:
        from forge_runtime import compose_role_prompt, role
        config = load_yaml(root, ".ai/project.yaml")
        mode = config.get("role_execution", {}).get("mode")
        expected = "claude_with_codex" if args.orchestrator == "claude" else "codex_with_claude"
        if mode != expected:
            raise ForgeError("Active-orchestrator/route mismatch; native mode must use native subagents")
        provider = "codex" if args.orchestrator == "claude" else "claude"
        from forge_adapters import project_role_model
        mapping = project_role_model(root, config, provider, args.role)
        transient = None
        if args.planner_mode and (not args.assignment_file or args.prompt_file):
            raise ForgeError("Use --planner-mode with --assignment-file only")
        if args.assignment_file:
            transient = compose_role_prompt(root, args.role, args.assignment_file, args.planner_mode)
        elif not args.prompt_file and not args.preflight:
            raise ForgeError("--prompt-file or --assignment-file required")
        try:
            source = args.prompt_file if args.prompt_file else transient
            prompt = text(root, source) if source else ""
            result = role(root, provider, args.role, prompt, mapping["model"], mapping["effort"], args.timeout, args.preflight)
        finally:
            if transient:
                within(root, transient).unlink(missing_ok=True)
    if args.command == "role" and not args.preflight and "role" in result:
        result["route"] = mode
        if metric_task is None:
            metric_task = {"id": "pre-task", "delivery_track": "unassigned"}
    if metric_task and not getattr(args, "preflight", False):
        from forge_runtime import record_observation
        record_observation(root, metric_task, args.command, result)
    if args.command == "role" and args.compact and not args.preflight:
        if result.get("provider") == "claude" and result.get("valid_output"):
            result["stdout"] = json.loads(result["stdout"])["result"]
        result["stderr"] = result.get("stderr", "")[-800:]
    print(canonical(result))
    if result.get("errors") or result.get("passed") is False or result.get("authorized") is False:
        return 1
    return result.get("exit_code", 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (ForgeError, OSError, ValueError, KeyError, TypeError) as exc:
        print(canonical({"error": str(exc), "action": "Inspect the reported input; no model fallback or lifecycle transition was performed"}))
        sys.exit(2)
