---
name: forge-run-task
description: Execute one approved Forge TASK through its fast or standard delivery track and hand it off for manual user acceptance. Use only after the user authorizes that TASK's separate Task Start gate.
---

# Run One TASK

Follow .ai/CONVENTIONS.md#planning. Delegate substantive verification planning, change map revisions and Replan to epic-planner in replan mode. Use solution-architect for design changes and investigator for unresolved causes. Mechanical checks stay local.

Before editing or delegating writes, compare the Epic plan's optional `git_branch` with the checkout in `context --task`. Use that branch for every Task. If a bound Epic has a branch mismatch or detached HEAD, locate the agreed checkout before continuing. Plans without a branch follow the project's existing Git policy.

## Mechanical work and compact evidence

Follow AGENTS.md#command-timeouts for direct shell commands, check packets and roles. Use a persistent job and keep its handle. Poll it until exit, even past a configured timeout. If concerned, ask asynchronously while monitoring the live job. Never wrap the job in an agent-chosen deadline.

For the assigned TASK, run `python .ai/tools/forge.py context --task TASK-ID --stage start`. Follow its research and knowledge references. If a decision, failure mode or prior fix is still unclear, search before repeating the investigation: `python .ai/tools/forge.py query "<component or symptom>" --kind INV,ADR,TASK,PLAN,BUG --workflow forge-run-task`. Open the relevant canonical section and check applicability before passing it to the implementer.

Pass `--task <TASK-path>` to Python `checks` and external `role` calls so the helpers record measured duration, reused checks, role calls and available provider usage automatically. Do not estimate missing tokens or infer user acceptance from telemetry. Persist related canonical record edits through `records-write` (preview/apply) using existing authorization; status transitions still use the dedicated lifecycle commands. Before session handoff, run `validate --project` and resolve newly introduced mechanical inconsistencies at their source.

Use `python .ai/tools/forge.py fingerprint <explicit-files>` for whole/production surfaces, and `section` to read only the selected TASK/plan sections. Include additions/deletions and relevant dependencies; a file hash is not proof that scope is complete. Preserve base revision and reproducible Git diffs separately. New fingerprint algorithms invalidate incompatible old evidence.

Assemble the Review Packet with `review-packet <TASK-path>`. Pass its shared `diff_blocks` once with both surfaces' ordered `block_ids`, hashes and recorded path classification. Inspect outside_packet for missed or unrelated paths. Open the remaining scoped diff when truncated and inspect untracked additions directly. Verify freshness and mechanical eligibility with `evidence-check <TASK-path>`; independent review, test integrity and acceptance require judgment. Write approved check packets with `checks-new`.

Execute approved command packets through `checks <packet.json> --execute`; use `--reuse` only for approved deterministic Task checks with complete input closure, matching runtime/environment/commands and no external mutable state. Reuse revalidates command evidence, never the independent fast assurance, standard review/test-integrity judgment, RED failure requirement or acceptance. Epic Validation always executes afresh. Do not call a model just to run commands or summarize success. Persist compact command results/fingerprints in TASK; raw logs remain local. Read `.ai/tools/USAGE.md` for packet fields. Record available actual usage via `metrics-record`; missing token counts remain unknown.

For external planner/reviewer transport prefer `forge.py role --compact` with the active orchestrator, role and `--assignment-file <path>`. The helper embeds the complete neutral role contract itself, so only the assignment passes through orchestrator context. It resolves the existing route and performs one preflight internally. Do not execute a separate preflight and then repeat it inside the launcher. Legacy launcher paths below remain the compatibility transport if Python is unavailable. A started failure never changes provider or transport automatically.

Status transitions are mechanical edits: after each gate decision, execute it through `transition task <TASK-path> --to <status>` (preview first, then apply the reviewed token) instead of editing frontmatter or the Workflow State block by hand. The helper checks enums, transition legality and single-writer invariants; it never decides the gate.

Use `context --task TASK-ID --for implementer|reviewer|tester` when assembling the corresponding assignment. Use first-page `navigation` pointers to select relevant callers, tests and docs. Inspect `navigation.knowledge` for dependencies, consumers, corrections and evidence. Resolve selected findings by full ID with `knowledge-check` and check current contracts independently. For review check `impact --changed` against the approved diff baseline and exclude unrelated changes. Verify candidates against source and keep all required checks. Page with `--offset` until complete, check absent sections, and pass linked evidence and Review Packet separately. For any recorded FAILED or insufficient result stop and resolve it.

## Start the TASK

Native generated agents already receive their neutral instructions; do not duplicate the role contract in their assignment. External role prompts include that contract exactly once. This preserves identical effective instructions while avoiding repeated input tokens.

1. Require `definition_status: approved`, lifecycle `status: TODO`, satisfied dependencies, no unresolved blocker, and no other code-writing TASK in progress.
2. Resolve the delivery track. Treat a legacy TASK without `delivery_track` as `standard`. Require an approved track and rationale; for `fast`, revalidate bounded scope, reversibility, low risk, unambiguous expected behavior, deterministic focused verification, and absence of every disqualifier in `.ai/framework/contracts.yaml`. Missing, uncertain, stale, or contradictory evidence selects or escalates to `standard` rather than guessing.
3. Recheck the TASK's `Planned Change Map` against current code and completed dependencies, then show it with the TASK goal, scope, acceptance criteria, affected surface, risk flags, delivery track and rationale, Verification Plan, review focus, constraints, and any `external_sources` with their source intent. Record justified file-level refinements within approved boundaries; scope, component or contract expansion requires Replan. For a legacy TASK without a map, assess and record its paths and indirect impact before execution under the same rule; do not bulk-rewrite accepted history. Do not require connector access for an unlinked TASK.
4. Obtain explicit Task Start authorization, or verify an existing user-approved bounded grant using `task-start-check <TASK-path>`. A matching grant covers only this unchanged approved definition and never bypasses dependencies, blockers, eligibility or single-writer checks. Do not ask again for authorization already granted within those boundaries.
5. Let only the orchestrator transition the TASK to `IN PROGRESS`, record the gate, establish the next implementation revision, and record the track used at start. Bind the approved Contract Sketch, when present, as a boundary constraint on contract shape for this TASK; a legacy TASK without a sketch follows the existing affected-contracts flow and is never blocked by the sketch requirement. Standard to fast is forbidden after Task Start.

## Run common implementation

Before execution, revalidate Planned Test Cases under `test_planning` against current requirements, code and completed dependencies. Fill missing cases for a legacy TASK within its existing approved boundaries before execution, without bulk-rewriting accepted history. Resolve unknown expected behavior and material coverage gaps; show relevant case refinements with the Task Start context. In-scope refinements need recorded reasons; scope or behavior-contract changes require Replan. A grant remains valid only under its existing unchanged-definition rules.

Pass the cases to the implementer and reconcile case IDs with actual test references, commands and observed results in Implementation Summary. Both standard tester verification and fast orchestrator assurance check this reconciliation, including dispositions for changed, removed or unexecuted cases. Planned expectations are not RED/GREEN evidence. Reuse existing regression tests without forcing artificial RED; implement new behavior one case at a time, not by writing the entire planned suite upfront.

After Task Start and before delegating any edits, read [the implementation instructions](references/implementation.md). Complete all applicable steps there.

Only for eligible fast work, read [the fast instructions](references/fast.md). Complete all applicable steps there.

For standard, legacy and escalated work, read [the standard instructions](references/standard.md). Complete all applicable steps there.

## Handle execution limits and full-suite requests

The full project suite is not a Task gate. It runs during Epic Validation after all planned Tasks are DONE. If the user explicitly requests an early full run, record the authorization, exact command and result; that result is supplementary and does not replace the later fingerprint-bound Epic Validation.

If a required selected Task check is objectively impossible, explain the exact missing capability and risk, then obtain explicit user acceptance of the Task-level exception. Do not silently skip, substitute, remove, or weaken checks.

Before user validation, read [the handoff instructions](references/handoff.md). Complete all applicable steps there.

## Prior experience and reusable knowledge

Follow CONVENTIONS.md, Evidence-backed knowledge and Prior-experience check, at this workflow's relevant boundary (accepted-code defects for bug intake; a concrete unresolved question for resume). Explicit references that answer the unchanged-scope question satisfy the check. Otherwise search relevant completed TASK/PLAN and historical BUG records as well as INV/ADR; add INT/EPIC when comparing requests. Pass `--workflow forge-run-task` to `query`; use `--match any` only when broader lexical discovery is needed. Default budget: two queries, 20 pointers each, five additional source records/sections; disclose justified finite expansions without truncating mandatory evidence. Empty history skips search; missing Python/FTS5 uses local discovery with disclosed limits.

Read candidate sources before reliance. Run `knowledge-check` for selected structured findings; changed/unknown dependencies require focused revalidation and unchanged inputs still require semantic judgment. Hypotheses guide experiments only; obsolete findings are not premises. Report canonical conflicts, preserve uncertain-INV confirmation and independent assurance. Hand off applicable claims with source references and uncertainty. Store only materially used `knowledge_refs` and rationale in the current owned record under existing write authority, retaining reciprocal research_refs. Capture a reusable finding only when a material success, constraint or failed approach merits retention; no routine lesson or new gate is required. Corrections preserve history and use the additive mechanism in Conventions.
