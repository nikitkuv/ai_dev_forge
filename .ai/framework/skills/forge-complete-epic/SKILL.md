---
name: forge-complete-epic
description: Complete a Forge Epic after its final TASK is accepted by running mandatory Epic Validation and the fuzzing gate, invoking the fuzzer when required, handling failures through new TASK work, and requesting the separate Epic Acceptance gate.
---

# Complete an Epic

Follow .ai/CONVENTIONS.md#planning. Send scope and design changes to solution-architect and dependent plan changes to epic-planner in replan mode.

For an Epic linked to a mutation campaign, preserve its campaign/batch/finding references through completion and show the return action to `forge-mutation-test` in the final summary. Epic acceptance does not close the campaign or prove repaired mutants killed. Fresh verification and remaining batches follow `.ai/framework/mutation-testing.md` within their own recorded authority; they are not an additional Epic acceptance gate.

Use Python fingerprints and `checks` with `stage: epic` to execute the approved aggregate commands and return compact evidence. Epic command reuse is disabled even with `--reuse`. Gather gate inputs mechanically: `evidence-check --epic <EPIC-ID>` reports all-DONE coverage, final fuzz evidence presence, and the aggregate fingerprint; `transition epic <EPIC-ID> --to <status>` executes each approved Backlog status edit (preview, then apply); `epic-complete <EPIC-ID>` performs the final atomic move to `execution/completed/` plus the Backlog row's archival to `BACKLOG-ARCHIVE.md`, with rollback. The epic-validator still independently assesses requirement/critical-path coverage and profile gates; a mechanical pass alone cannot complete this skill.

Review `local_cleanup.paths` in the completion preview. Preserve anything still needed outside scratch and preview again after changes. Report cleanup warnings separately from Epic acceptance. Retry skipped housekeeping with `local-clean --epic <EPIC-ID>` using preview/apply, never by deleting the entire local directory.

## Enter Epic Validation

Follow AGENTS.md#command-timeouts. Keep monitoring the same aggregate run across wait expiries, including configured thresholds. Check budgets before starting additional work. Never interrupt the live run solely because time elapsed.

Follow the approved quality profile. Exercise a critical user journey in an isolated app instance for UI changes, a consumer contract for API changes, and unit, reproducibility and leakage invariants for data or ML changes when applicable. Use recorded commands and safe fixtures only. Capture the minimal reproducer and observable outcome. Resolve unavailable capabilities under existing gates. Review configured `architecture` findings and check runtime dependencies manually.

When the Epic plan records `git_branch`, validate and complete the Epic on that branch.

1. Verify every planned TASK is `DONE`; every accepted implementation has current track-specific evidence (fast orchestrator assurance or standard structured review plus selected Task testing); requirement coverage is complete; any work-source coverage matrix has no unexplained gaps or contradictory reverse mappings; the approved Epic Verification Plan contains evidenced commands or explicit blockers; and the approved Epic Fuzzing Plan contains a valid applicability assessment and required evidence.
2. Establish one reproducible aggregate commit, tree, or scoped-diff fingerprint covering the Epic implementation and accepted Task evidence.
3. Transition the Epic from `ACTIVE` to `VALIDATING` in `BACKLOG.md`.
4. Invoke `epic-validator` automatically for the exact fingerprint. No extra confirmation is required because the role makes no source changes.
5. Require the configured full project test suite; project-wide lint, typecheck and build or package checks; cross-component integration and end-to-end checks; requirement and critical-path coverage; and applicable quality-profile gates.
6. Record the compact reproducible Epic Validation Summary in `plan.md`, including Planned Epic Scenarios reconciled by ID to actual checks/results and linked Task evidence, with explicit dispositions for gaps or changes. Legacy plans without scenario IDs still require requirement and critical-path coverage without fabricated historical evidence. Never create a separate validation report.

## Handle Epic Validation outcome

- `PASSED`: transition from `VALIDATING` to `FUZZING`.
- `PASSED WITH ACCEPTED EXCEPTIONS`: require the user's explicit acceptance of every exact exception and recorded risk, then transition to `FUZZING`.
- `FAILED`: preserve commands and failure evidence, transition back to `ACTIVE`, show a Replan diff for remediation work, obtain Replan approval and a separate Task Start authorization, run the full Task lifecycle, then repeat Epic Validation.
- `BLOCKED`: record the exact missing capability, configuration, service, dataset, environment or authorization and its risk; transition back to `ACTIVE` and obtain Replan or user direction. Never reinterpret a blocker as a passing result.

Any implementation change invalidates prior track-specific Task assurance evidence where affected, the entire Epic Validation result, and prior fuzzing evidence. The Epic cannot enter `FUZZING` without current passing Epic Validation evidence.

## Enter fuzzing

Link applicable properties to the protected requirement or invariant. Preserve the seed, bounded reproduction command and minimal failing example for meaningful failures.

1. Confirm the Epic is `FUZZING` and the current aggregate fingerprint exactly matches passing Epic Validation evidence.
2. Read the approved Epic Fuzzing Plan and final `Fuzzing impact` plus `Task fuzz smoke` evidence from every TASK.
3. When applicability is `not applicable`, skip the fuzzer only if every final Task fuzzing impact is `none`, the actual affected surface still matches the approved plan, the alternative risk coverage passed, and all evidence matches the current aggregate fingerprint. Record `NOT APPLICABLE`, the approved rationale, alternative coverage, freshness checks, and fingerprint in the Fuzzing Summary.
4. When applicability is `applicable` or `unresolved`, or any final evidence contradicts planned `not applicable`, invoke `fuzzer` automatically with the approved plan and final Task evidence. No extra confirmation is required because the role makes no source changes.
5. Record the reproducible fuzzing summary in the Epic plan; never create a separate fuzzing report.

## Handle the outcome

- `PASSED`: transition to `AWAITING EPIC ACCEPTANCE`.
- `NOT APPLICABLE`: require both a rationale for no suitable target and passing alternative risk coverage on the current fingerprint. The outcome may be recorded by the orchestrator under the skip conditions above or returned by an invoked fuzzer; then transition to `AWAITING EPIC ACCEPTANCE`.
- `HARNESS REQUIRED`: transition back to `ACTIVE`; show a Replan diff for a new harness TASK, obtain Replan approval and a separate Task Start authorization, run its full lifecycle, then repeat Epic Validation before re-entering `FUZZING`.
- `FINDINGS`: preserve reproduction evidence, transition back to `ACTIVE`, show remediation TASK changes through Replan, require separate Task Start, full implementation, the remediation TASK's selected fast or standard assurance route, and Task Acceptance, then repeat Epic Validation and fuzzing.

Any code change invalidates the prior Epic Validation and fuzzing results. Repeat both after every harness or remediation change.

## Run Epic user validation

When fuzzing permits progression:

1. record the Epic-level validation scope and result in `plan.md`;
2. present the outcome, acceptance criteria, Epic Validation evidence, quality-profile gates, fuzzing evidence, accepted exceptions, and known limitations;
3. request explicit **Epic Acceptance**.

If the user finds a problem, return the Epic to `ACTIVE`, propose a Replan diff, create a new TASK only after approval, run the full TASK lifecycle, and repeat Epic Validation and fuzzing.

When the user rejects or corrects the Epic delivery despite green checks, record the `Process Follow-up` facts — root cause, fix target, disposition, and rationale per `process_followup` in `.ai/framework/contracts.yaml` — in the plan's Epic User Validation History before `COMPLETED`. A clean Epic Acceptance may record `no_process_change`. Applying the routed fix is a separate authorized change that never happens during acceptance, and a plan whose template predates the block proceeds without one.

## Complete atomically

After explicit Epic Acceptance:

1. transition the Epic to `COMPLETED` and archive its row to `BACKLOG-ARCHIVE.md` — the live `BACKLOG.md` never retains a terminal row;
2. record acceptance in `plan.md`;
3. move its directory from `execution/active/` to `execution/completed/`;
4. validate Backlog, archive, and directory state as one logical transition and roll back partial changes on failure.

Preserve external source identities and canonical mappings throughout completion. Do not move, edit, comment on, or close an external item; bidirectional write-back requires a separate capability and explicit authorization.

Do not activate the next Epic automatically. Report queued `execution/planned/` candidates in Backlog order, identify the first eligible one and its blockers, and wait for its separate Epic Start gate. An unprepared `PLANNED + READY` Epic requires Plan Approval before Epic Start.

For an Epic branch, summarize the diff against the intended integration branch, outstanding local changes, and validation results. Offer to prepare or update a pull/merge request according to the project's workflow. Push, publish, merge and branch cleanup each require applicable user authorization; follow repository review and CI requirements.
