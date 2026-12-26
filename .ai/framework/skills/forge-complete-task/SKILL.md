---
name: forge-complete-task
description: Record explicit user acceptance for a verified Forge TASK, close any linked scheduled Bug when appropriate, and apply the configured Git policy. Use when a TASK is awaiting user acceptance and must become DONE without automatically starting the next TASK.
---

# Complete a TASK

Follow .ai/CONVENTIONS.md#planning. Send substantive plan changes to epic-planner in replan mode and design issues to solution-architect.

## Verify acceptance eligibility

Run `python .ai/tools/forge.py evidence-check <TASK-path>` for the mechanical part: status, delivery track, recorded fingerprints versus the current whole/production sets, and Epic gate inputs. Treat `insufficient`/`stale` verdicts as blockers; `mechanically_eligible` still requires the judgment checks below.

Resolve every `blocking_reasons` entry before recording acceptance. A testing exception requires scope, risk and the actual decision reference.

1. Require lifecycle `status: AWAITING USER ACCEPTANCE`.
2. Resolve the recorded delivery track, treating a legacy TASK without the field as `standard`.
3. For `fast`, require a current `PASSED` Fast Assurance Summary whose assurance fingerprint exactly matches the current whole implementation; confirm eligibility was revalidated against the actual surface and the orchestrator executed or reproduced every selected check. Stale, incomplete, failed, or disqualified fast evidence is ineligible for acceptance and escalates to standard.
4. For `standard`, confirm testing matches the current implementation revision and whole-implementation fingerprint, and confirm its production fingerprint matches current clean production-review evidence. A clean review may belong to an earlier implementation revision only when every intervening change was supporting-only and the production fingerprint stayed unchanged.
5. Confirm the track-specific evidence contains exact commands, selection rationale, and current results for focused, affected-component, and scoped quality checks, or an explicitly accepted Task-level exception with its risk. For standard also confirm Review Packet integrity, acceptance traceability and protocol coverage; for fast confirm diff inspection, test integrity and eligibility traceability. Confirm required manual verification was presented for both tracks.
6. Ask for explicit Task Acceptance. Verification evidence proves eligibility for explicit Task Acceptance; it never constitutes acceptance. Do not infer acceptance from passing checks or positive feedback that does not clearly accept the TASK.

Present the acceptance evidence with the Manual Verification steps grouped by the declared critical surfaces they exercise — touched surfaces first, steps outside declared surfaces after them, and an explicit record when no declared surface is affected. This grouping directs the human's spot-check focus without changing any assurance scope or gating.

If the user requests changes, record the feedback and return the TASK to `IN PROGRESS`. For standard, repeat strong review plus selected testing after a production change; after a supporting-only change, preserve a matching clean production review and repeat selected testing without another reviewer invocation. For fast, invalidate assurance after any implementation change, repeat the entire fast procedure, and escalate to standard on any eligibility or verification failure. Standard to fast is forbidden after Task Start.

## Record completion

After explicit acceptance, record it through `accept-record <TASK-path> --by <user> --decision-ref <decision> [--notes ...] [--resolve-bug BUG-NNN]` (preview, then apply the reviewed token): it appends the acceptance facts, transitions only that TASK to `DONE`, and resolves the linked `SCHEDULED` Bug only as an explicit input. It refuses missing decision facts and never infers acceptance. Equivalent manual edits remain the fallback.

When the user rejected or corrected the delivery despite green checks, record the `Process Follow-up` facts before `DONE`: root cause, fix target, disposition, and rationale per `process_followup` in `.ai/framework/contracts.yaml`. Record them in the same acceptance mutation with `--follow-up-root-cause <cause> --follow-up-fix-target <target> --follow-up-rationale <why> [--follow-up-disposition <pending/applied/declined>]`; `accept-record` refuses the `DONE` transition until they are recorded. Route mechanical error classes to a deterministic helper plus a regression test and judgment error classes to a focused neutral-instruction correction. A clean acceptance may record `no_process_change`. Applying the routed fix is always a separate authorized change that never happens during acceptance, and a Task whose template predates the block proceeds without one.

1. record the user decision, accepting user or role, date, notes, and final revision/fingerprint in the TASK's User Acceptance and Iteration History;
2. transition only that TASK to `DONE`;
3. if the accepted TASK is the approved repair for a `SCHEDULED` Bug, transition that Bug to `RESOLVED`;
4. leave unrelated Bugs unchanged;
5. verify plan order and remaining TASK dependencies without copying TASK status into the plan.
6. preserve `external_sources` and reverse mappings unchanged; Task Acceptance does not mutate or close an external item and does not make the external system authoritative.

## Apply Git policy

Verify the checkout matches the plan's `git_branch` when recorded, including immediately before an authorized manual commit. Keep each accepted Task's changes and tests together with a descriptive commit message.

Read `git.policy` from `.ai/project.yaml`. Execute the commit through `commit-scoped <TASK-path>`: it stages exactly the recorded scope, reports unrelated changes it excludes, and commits only under `auto_commit_after_acceptance` with explicit authorization and a `DONE` status. Under `manual` it prints the exact staged set and proposed message and performs no commit.

The commit gate follows Task Acceptance; it never precedes or constitutes user acceptance. Do not commit the TASK while it is awaiting acceptance.

- `manual`: after explicit Task Acceptance and transition to `DONE`, show the exact scoped files and proposed commit message, then wait for separate explicit commit authorization.
- `auto_commit_after_acceptance`: commit only the accepted TASK's scoped changes after current track-specific evidence (passing fast assurance or clean standard review plus selected testing, including any accepted exception), explicit Task Acceptance, and transition to `DONE`.

Never include unrelated user changes in the commit. If `commit-scoped` reports unrelated staged paths, leave their index contents untouched and resolve their disposition separately; never bypass the refusal with an unscoped commit. Tracked deletions in the accepted scope are supported.

## Preserve the next gate

If this Task carries approved mutation-finding references, include the campaign ID, repaired finding IDs and return action in the completion summary. Point back to `forge-mutation-test` for fresh affected-batch verification under `.ai/framework/mutation-testing.md`; when a batch depends on other repair Tasks, identify the remaining work first. Do not mark findings verified, close the campaign, or invoke a mutation backend during acceptance. This return point does not replace normal Task/Epic gates or authorize new work.

Task Acceptance and permission to start the next TASK are separate decisions. An existing user-approved bounded Task Start grant may satisfy the latter for an exact unchanged definition: run `task-start-check` and verify remaining preconditions. Otherwise obtain explicit authorization. Never infer acceptance, scope expansion, commit or Epic Start from that grant.

If accepted work was the final TASK in the Epic, hand control to `forge-complete-epic` for automatic Epic Validation followed by the fuzzing gate; the fuzzer is invoked only for planned `applicable`, `unresolved`, or contradictory final evidence. Otherwise continue the next eligible TASK when its explicit authorization is already valid, or report the next required decision.
