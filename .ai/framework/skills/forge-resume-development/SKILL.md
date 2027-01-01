---
name: forge-resume-development
description: Recover planned, active, or paused Forge development state after interruption or in a new session, including the queued planned workspaces, current gate, evidence, and uncommitted changes.
---

# Resume Development

Follow .ai/CONVENTIONS.md#planning. Route unresolved research to investigator, system design to solution-architect and plan revisions to epic-planner in replan mode.

Read the plan's optional `git_branch` and compare it with the current checkout before resuming writes. A mismatch or detached HEAD calls for locating the agreed checkout while preserving local changes. For a queued Epic, use the branch offer in `forge-prepare-epic` at Epic Start.

## Reconstruct state from durable evidence

Before rerunning interrupted work, check the original session, job status and logs per AGENTS.md#command-timeouts. Reattach to a live job. A lost handle alone does not establish that the job stopped.

Use `context --task TASK-ID --stage resume` for bounded recovery. Compare the recorded and expected gates, branch, pending transactions and changed evidence. Continue from the earliest invalidated prerequisite. A selected candidate never overrides the approved plan order or user authority.

1. Run `validate --project`. For a named TASK, run `python .ai/tools/forge.py context --task TASK-ID` and read its selected plan/TASK sections, dependencies, relevant Git diff and linked ADR/INV evidence. For project-wide recovery or work selection, run `next` and inspect the selected plan, its dependency rows and applicable Backlog decisions. For errors, incomplete coverage or detailed inventory use `context`, consume every metadata page and read `BACKLOG.md` in priority order. For the active/paused TASK and Epic check freshness with `evidence-check <TASK-path>` and `evidence-check --epic <EPIC-ID>`; rerun stale or insufficient evidence. For unresolved history questions run `python .ai/tools/forge.py query "<terms>" --workflow forge-resume-development` and read the relevant canonical sources. Limit integrations to relevant consumers and context-collector to unresolved interpretation. If Python is unavailable, collect equivalent evidence locally.
2. Treat session history as optional context, never as the source of truth.
3. Determine:
   - for project-wide recovery or work selection, every queued planned workspace in Backlog priority and row order, its `PLANNED + READY` eligibility, dependencies and blockers;
   - the active or paused Epic and whether its Backlog status matches its directory;
   - ordered Tasks and their sole lifecycle statuses;
   - each approved delivery track, rationale, fast eligibility/disqualifier evidence, escalation history, and legacy missing-track interpretation as standard;
   - dependencies and blockers;
   - the current gate from TASK Workflow State and Epic state;
   - implementation revision, whole-implementation fingerprint, production-surface fingerprint, path classification, and any ambiguous-path rationale;
   - current Fast Assurance Summary or standard Review Packet, structured review and selected Task-testing, plus Epic Validation, fuzzing, and user-validation evidence;
   - selected quality profiles, Task verification selections, Epic Verification Plan, Epic Fuzzing Plan, every final Task fuzzing impact and smoke result, and any unresolved command configuration;
   - staged, unstaged, and untracked changes relevant to the work;
   - unfinished or unresolved investigations, reciprocal `research_refs`, and any direct-fix paths that make existing TASK or Epic evidence stale;
   - for configured `work_source` integrations, linked source keys, per-TASK coverage, uncovered source slices, last reviewed source versions, and forward/reverse mapping integrity.
4. Report duplicate Epic workspaces, planned directories without `PLANNED + READY` Backlog entries, planned workspaces with non-approved definitions, duplicate active Epics, invalid transitions, mismatched directories, stale fingerprints, broken links, contradictory source mappings, or conflicting canonical facts before continuing. An unavailable or invalid integration blocks only work that consumes it; absence of `.ai/integrations/` is the clean baseline.

## Determine the safe continuation point

For work explicitly linked to mutation findings, read the linked `MTC-NNNN` campaign checkpoint and MUT dispositions. Report pending fix work, verification and the first unfinished/stale batch. Canonical Task/Epic records determine work status; campaign records determine only audit progress. When relevant fixes have completed, surface the return to `forge-mutation-test <MTC-ID>` under `.ai/framework/mutation-testing.md`. Do not run a backend from this skill, create a campaign for unrelated work, or treat accepted fixes as verified mutants. Existing bounded mutation authority remains valid for its recorded unchanged scope/budget; otherwise report the missing decision. Mutation history never blocks ordinary development resume.

- For identity/link failures, use `python .ai/tools/forge.py identity-check` for exact fields, declarations and byte hashes. Do not reread every document to reconstruct the same inventory. `links-repair` previews only uniquely resolvable Markdown target repairs; apply within existing correction authority. Conflicting IDs require an explicit authoritative mapping, not automatic renumbering. Historical archive references are preserved. Re-run `validate --project` after an authorized repair.

- Treat an agent stage as incomplete when its result was not persisted into the applicable TASK or Epic plan.
- Treat a legacy TASK without `delivery_track` as standard. Never synthesize fast eligibility or assurance from prior implementation, review, testing, risk labels, or session history.
- Treat an approved `execution/planned/` workspace as pending Epic Start, not as active work. Never start its first Task directly.
- Re-evaluate dependencies and `Blocked by` before offering Epic Start; Backlog order, not filesystem order, determines the next queued candidate.
- Rerun structured review when it is missing, packet integrity is incomplete, legacy evidence lacks a production fingerprint, or the production-surface fingerprint changed. Preserve a protocol-complete clean review across supporting-only revisions with the same production fingerprint; invalidate affected testing and rerun selected Task testing without another strong-review invocation. Testing must always match the current implementation revision and whole-implementation fingerprint.
- For fast, repeat eligibility validation and orchestrator assurance when either is missing, stale, incomplete, or bound to another whole-implementation fingerprint. Any disqualifier, unexpected affected surface, unexplained check failure, missing test integrity, or unresolved verification escalates fast to standard and invalidates fast assurance. Unchanged-scope escalation needs no Replan; scope changes do. Standard to fast after Task Start is forbidden.
- Rerun Epic Validation when aggregate evidence is missing, commands or profile gates are unresolved, the fingerprint changed, or a migrated legacy plan lacks the required verification contract.
- Never enter or resume the fuzzing gate without current passing Epic Validation evidence on the same aggregate fingerprint. For approved `not applicable`, reconstruct the skip conditions from final Task impacts, actual affected surfaces, alternative coverage, and fingerprint; invoke the fuzzer if any condition is missing, stale, unresolved, applicable, or contradictory. Rerun Epic Validation and the fuzzing gate when Epic code changed after either result.
- Keep a TASK at `AWAITING USER ACCEPTANCE` while the user is still validating only while its track-specific evidence remains current; no timeout applies.
- Require explicit user authorization before resuming a `PAUSED` Epic or TASK, starting a `TODO` TASK, accepting work, replanning, or crossing another gate.
- Do not infer acceptance or completion from a clean Git tree, a prior chat message, or an agent invocation alone.
- Do not infer Forge lifecycle state from an external item. Canonical Backlog, plan, and TASK state wins; relationship repair or changed source coverage requires an explicit intake/Replan reconciliation.
- Treat INV records as canonical research evidence, never as lifecycle authority. Report broken reciprocal references and re-evaluate affected TASK/Epic evidence when `fixed_directly` paths changed after that evidence was recorded.

Present the selected work's canonical paths, state, inconsistencies, unfinished changes, evidence freshness and next required decision. Include the ordered planned queue and eligibility for project-wide recovery.

Do not modify canonical status merely to make files consistent. Apply corrections only through the appropriate lifecycle or Replan gate. Create no recovery or progress report file.

## Prior experience and reusable knowledge

Follow CONVENTIONS.md, Evidence-backed knowledge and Prior-experience check, at this workflow's relevant boundary (accepted-code defects for bug intake; a concrete unresolved question for resume). Explicit references that answer the unchanged-scope question satisfy the check. Otherwise search relevant completed TASK/PLAN and historical BUG records as well as INV/ADR; add INT/EPIC when comparing requests. Pass `--workflow forge-resume-development` to `query`; use `--match any` only when broader lexical discovery is needed. Default budget: two queries, 20 pointers each, five additional source records/sections; disclose justified finite expansions without truncating mandatory evidence. Empty history skips search; missing Python/FTS5 uses local discovery with disclosed limits.

Read candidate sources before reliance. Run `knowledge-check` for selected structured findings; changed/unknown dependencies require focused revalidation and unchanged inputs still require semantic judgment. Hypotheses guide experiments only; obsolete findings are not premises. Report canonical conflicts, preserve uncertain-INV confirmation and independent assurance. Hand off applicable claims with source references and uncertainty. Store only materially used `knowledge_refs` and rationale in the current owned record under existing write authority, retaining reciprocal research_refs. Capture a reusable finding only when a material success, constraint or failed approach merits retention; no routine lesson or new gate is required. Corrections preserve history and use the additive mechanism in Conventions.
