---
name: forge-run-task
description: Execute one approved Forge TASK through its fast or standard delivery track and hand it off for manual user acceptance. Use only after the user authorizes that TASK's separate Task Start gate.
---

# Run One TASK

Follow .ai/CONVENTIONS.md#planning. Delegate substantive verification planning, change map revisions and Replan to epic-planner in replan mode. Use solution-architect for design changes and investigator for unresolved causes. Mechanical checks stay local.

Before editing or delegating writes, compare the Epic plan's optional `git_branch` with the checkout in `context --task`. Use that branch for every Task. If a bound Epic has a branch mismatch or detached HEAD, locate the agreed checkout before continuing. Plans without a branch follow the project's existing Git policy.

## Mechanical work and compact evidence

For the assigned TASK, run `python .ai/tools/forge.py context --task TASK-ID`. Follow its research and knowledge references. If a decision, failure mode or prior fix is still unclear, search before repeating the investigation: `python .ai/tools/forge.py query "<component or symptom>" --kind INV,ADR,TASK,PLAN,BUG --workflow forge-run-task`. Open the relevant canonical section and check applicability before passing it to the implementer.

Pass `--task <TASK-path>` to Python `checks` and external `role` calls so the helpers record measured duration, reused checks, role calls and available provider usage automatically. Do not estimate missing tokens or infer user acceptance from telemetry. Persist related canonical record edits through `records-write` (preview/apply) using existing authorization; status transitions still use the dedicated lifecycle commands. Before session handoff, run `validate --project` and resolve newly introduced mechanical inconsistencies at their source.

Use `python .ai/tools/forge.py fingerprint <explicit-files>` for whole/production surfaces, and `section` to read only the selected TASK/plan sections. Include additions/deletions and relevant dependencies; a file hash is not proof that scope is complete. Preserve base revision and reproducible Git diffs separately. New fingerprint algorithms invalidate incompatible old evidence.

Assemble the Review Packet with `review-packet <TASK-path>`. Pass its shared `diff_blocks` once with both surfaces' ordered `block_ids`, hashes and recorded path classification. Open the remaining scoped diff when truncated and inspect untracked additions directly. Verify freshness and mechanical eligibility with `evidence-check <TASK-path>`; independent review, test integrity and acceptance require judgment. Write approved check packets with `checks-new`.

Execute approved command packets through `checks <packet.json> --execute`; use `--reuse` only for approved deterministic Task checks with complete input closure, matching runtime/environment/commands and no external mutable state. Reuse revalidates command evidence, never the independent fast assurance, standard review/test-integrity judgment, RED failure requirement or acceptance. Epic Validation always executes afresh. Do not call a model just to run commands or summarize success. Persist compact command results/fingerprints in TASK; raw logs remain local. Read `.ai/tools/USAGE.md` for packet fields. Record available actual usage via `metrics-record`; missing token counts remain unknown.

For external planner/reviewer transport prefer `forge.py role` with the active orchestrator, role and `--assignment-file <path>`; the helper embeds the complete neutral role contract itself, so only the assignment passes through orchestrator context. It resolves the existing route and performs one bounded preflight internally. Do not execute a separate preflight and then repeat it inside the launcher. Legacy launcher paths below remain the compatibility transport if Python is unavailable. A started failure never changes provider or transport automatically.

Status transitions are mechanical edits: after each gate decision, execute it through `transition task <TASK-path> --to <status>` (preview first, then apply the reviewed token) instead of editing frontmatter or the Workflow State block by hand. The helper checks enums, transition legality and single-writer invariants; it never decides the gate.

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

1. Invoke `implementer` for this TASK only and pass the approved delivery track, its constraints, the approved Contract Sketch as a boundary constraint on contract shape, and the current Planned Change Map. Require production changes and necessary tests on both tracks. A contract shape change away from the approved sketch is routed through the Replan gate before implementation adopts the new shape. Reconcile returned actual paths and indirect impact with the map in Implementation Summary, recording unused planned paths, justified refinements and any Replan reference; a planned path alone never proves actual scope coverage.
2. For each bug fix or meaningful business behavior, require this test-driven cycle:
   - derive the expected outcome independently from acceptance criteria, public contracts, domain invariants, approved examples, or a simpler independent oracle; never use output captured from the current implementation as the expectation;
   - identify the smallest observable behavior required by an acceptance criterion;
   - add or adjust one focused test and run it to confirm an expected failure caused by the missing behavior, not by a test error;
   - implement the smallest in-scope production change that makes the focused test pass;
   - rerun the focused tests and selected affected checks;
   - refactor only while tests remain green, then repeat for the next behavior.
3. Documentation-only changes, generated artifacts, and simple configuration may record a concise TDD-not-applicable rationale instead. Exploration code is not completion evidence until the final implementation satisfies this contract.
4. Require test integrity, not test count alone. Within scope, trace every acceptance criterion and affected risk to the strongest practical behavioral evidence, including applicable normal, boundary, invalid-input, error/recovery, state-transition and side-effect cases. Tests must execute real production logic through the lowest stable public boundary, mock only true external or nondeterministic dependencies, never mock the subject under test or its decision logic, and contain assertions that fail for plausible wrong implementations. Reject tests that mirror production algorithms, test mocks or private call structure instead of behavior, assert only execution or non-null output, or accept self-generated snapshots as an oracle.
5. A production edit does not by itself authorize a test edit. Classify each changed test, fixture, snapshot, golden file, baseline or metric as a behavior-contract change, demonstrably defective-test correction, or coverage extension, and record the independent source of the new expectation. Any removed case, weaker assertion, broader tolerance, new skip, or increased mocking requires explicit orchestrator disposition. If the approved contract is unchanged, require production code to be fixed instead of adapting the test.
6. Run applicable scoped quality checks and the bounded `Task fuzz smoke` when the actual fuzzing impact identifies an existing or new target or a completed harness. For impact `none`, verify the approved rationale still matches the actual changed and affected surfaces. Do not require the full project suite or unscoped project-wide checks; those belong to Epic Validation. An early full run requires the user's explicit request.
7. If the actual changed or affected surface exceeds the approved Verification Plan, correct the implementation scope or update the in-scope verification selection with an explicit rationale. Removing or weakening an approved check requires orchestrator disposition; changed Task scope still requires Replan.
8. Record a compact Implementation Summary, including base revision, affected-surface or risk changes, acceptance/risk-to-test traceability, independent test oracles, test-change classifications, RED/GREEN evidence or the not-applicable rationale, selected command evidence, incremented revision, reproducible whole-implementation fingerprint, and reproducible production-surface fingerprint in the TASK. Classify every review-relevant changed path by production effect:
   - `production_review_paths` contains executable production code and runtime configuration, schemas, migrations, generated runtime assets, packaging, production build, or deployment artifacts whose contents can change shipped behavior;
   - `supporting_evidence_paths` contains tests, fixtures, snapshots, golden files, test-only configuration, development tooling, examples, non-canonical documentation, and other files that cannot change shipped behavior;
   - record a rationale for every ambiguous path. Canonical and lifecycle records remain context only and belong to neither list.
9. Build a Review Packet containing:
   - TASK and Epic-plan paths;
   - base and whole-implementation fingerprints, production-surface fingerprint, and implementation revision;
   - production review paths, supporting evidence paths, ambiguous-path classification rationale, and reproducible diffs for both surfaces;
   - acceptance criteria, affected components and contracts, risk level and flags, and review focus;
   - the approved Contract Sketch rows for each changed public contract — contract and approved shape — or the explicit none;
   - implementation summary, acceptance/risk-to-test traceability, independent test oracles, test-change classifications, tests added or changed, RED/GREEN evidence, selected checks, and known limitations.
   - linked external source keys and the approved source intent covered by this TASK, when applicable.
   Exclude canonical documents, ADRs, Epic plans, TASK files, lifecycle metadata, and review-record edits from both path lists and diffs. They remain reference inputs for interpreting the acceptance criteria. Before invocation, the orchestrator independently validates and, within its existing authority, corrects its canonical records.

   For an implementation that changes only supporting files, record `production_review_paths: []` and list the same nonempty set of paths in `changed_paths` and `supporting_evidence_paths`. Use the empty production diff and its production-surface fingerprint from `review-packet` (SHA-256 of the UTF-8 bytes of `[]`). Keep the supporting diff and whole-implementation fingerprint. For example, a test-only fix or an edit to a user guide that cannot change shipped behavior can use this form.

## Fast track

Use this branch only while `delivery_track: fast` remains eligible. Do not invoke `reviewer` or `tester` for a fast TASK.

1. Reproduce the whole-implementation fingerprint and exact scoped diff; do not accept the implementer's fingerprint or command claims on assertion alone.
2. Revalidate every positive fast criterion and every disqualifier against the actual changed and affected surfaces. Inspect all production and supporting paths, their callers and consumers as needed, and trace every acceptance criterion and affected risk to the diff and evidence.
3. Audit test integrity independently: verify oracles, test-change classifications, discriminating assertions, and applicable normal, boundary, invalid-input, error/recovery, state-transition, and side-effect coverage.
4. Execute or reproduce every selected focused behavior test, affected-component check, applicable scoped quality check, and bounded Task fuzz smoke. For any not-applicable item, verify its rationale against the actual surface. The orchestrator may not silently skip, weaken, substitute, or expand to the full project suite.
5. If scope, risk, eligibility, path classification, test integrity, command selection, fingerprint, or verification is missing, stale, contradictory, unexpectedly failing, or disqualified, record the trigger, invalidate fast assurance, escalate monotonically from fast to standard, and continue through the complete Standard track. Unchanged-scope safety escalation does not require Replan; an actual scope change still does. Standard to fast after Task Start is forbidden.
6. Otherwise record a `PASSED` Fast Assurance Summary bound to the exact whole-implementation fingerprint, including eligibility revalidation, diff inspection, acceptance/risk traceability, path classification, test integrity, commands and results, and not-applicable rationales. Fast assurance never claims independent `CLEAN` review or separate tester evidence.
7. Transition directly from `IN PROGRESS` to `AWAITING USER ACCEPTANCE`, report the delivered behavior, assurance evidence, limitations and manual steps, then wait without timeout for user validation.

Any implementation change after fast assurance invalidates the whole assurance result. User-requested in-scope fixes return the TASK to `IN PROGRESS` and require renewed fast eligibility plus the entire assurance procedure; any eligibility failure escalates to standard.

## Standard track

Use this branch for `delivery_track: standard`, every legacy TASK without a track, and every TASK escalated from fast. It preserves the independent reviewer and tester gates.

An empty production surface still requires a current Review Packet, clean review evidence for that surface, and selected Task testing. Run the initial structured review when there is no matching clean review. For a supporting-only continuation with matching clean review evidence, reuse it and run the selected verification, including applicable documentation checks.

10. Transition to `IN REVIEW` and determine review freshness from the production fingerprint:
   - if no prior clean review has the same production fingerprint, or legacy evidence lacks a production fingerprint, read `.ai/project.yaml`, require a valid `role_execution.mode`, and build one prompt from the complete neutral `.ai/framework/agents/reviewer.yaml` contract plus the exact Review Packet. Route it exactly as configured: `native_subagents` invokes the active Codex, Claude Code, or OpenCode platform's generated reviewer with no external preflight; `claude_with_codex` requires Claude Code and uses `.claude/forge/codex-role-runner.mjs`; `codex_with_claude` requires Codex and uses `.codex/forge/claude-role-runner.mjs` with `resolved.claude[role].model` and effort. OpenCode-led setup proposes the existing `native_subagents` value by default only when no approved route exists; it adds no mode and does not silently rewrite an approved value. For either external route, run preflight, block on unavailability or active-orchestrator mismatch, pass the prompt through a secure temporary file, and always remove the file. All routes use the same production-only blocking boundary. There is no fallback before or after execution; a non-zero exit, timeout, permission failure, runtime mismatch, packet-integrity failure, or malformed output blocks review;
   - if a protocol-complete `CLEAN` review has the same production fingerprint and packet integrity remains complete, preserve that review, record the current implementation revision as a supporting-only continuation, and do not invoke the strong reviewer. A changed whole-implementation fingerprint alone never invalidates clean production review.
11. If review finds any production finding in a production review path:
   - let the orchestrator return the TASK to `IN PROGRESS`;
   - route only production findings to `implementer`;
   - invalidate prior review and testing evidence;
   - record both new fingerprints after fixes;
   - repeat independent review because the production fingerprint changed.
   A defect confined to tests or another supporting evidence path is a non-production observation: record it separately, preserve `CLEAN`, do not return the TASK to `IN PROGRESS`, and do not invoke the reviewer again for its correction. A supporting artifact may justify a production finding only when the finding identifies a concrete failure and exact location in a production review path. A canonical-only issue remains out of contract and is handled by the orchestrator without affecting review.
12. After a new or preserved clean, protocol-complete production review, transition to `IN TESTING` and invoke `tester` for the current implementation revision and whole-implementation fingerprint, the matching reviewed production fingerprint, both classified surfaces, the Verification Plan, test-integrity evidence, review evidence, and all non-production observations.
13. Require tests added or changed by the TASK, selected affected-component tests, the applicable bounded Task fuzz smoke, and configured scoped quality checks. Record the final fuzzing impact and smoke result or current not-applicable rationale. Do not require the full project suite or unscoped project-wide checks.
14. If testing fails, test integrity, coverage or selection is missing, or the plan is stale, route evidence through the orchestrator to `implementer` and return the TASK to `IN PROGRESS`. After remediation, recompute both fingerprints. If the production fingerprint changed, invalidate review and testing evidence and repeat strong review plus selected testing. If only supporting evidence changed, preserve the clean production review, invalidate affected testing evidence, pass through `IN REVIEW` without invoking the reviewer, and rerun selected testing directly.

The tester never writes tests or fixes code. The reviewer and tester report only to the orchestrator. Agents never invoke one another.

## Handle execution limits and full-suite requests

The full project suite is not a Task gate. It runs during Epic Validation after all planned Tasks are DONE. If the user explicitly requests an early full run, record the authorization, exact command and result; that result is supplementary and does not replace the later fingerprint-bound Epic Validation.

If a required selected Task check is objectively impossible, explain the exact missing capability and risk, then obtain explicit user acceptance of the Task-level exception. Do not silently skip, substitute, remove, or weaken checks.

## Hand off to the user

After current track-specific assurance evidence passes:

1. for standard, confirm testing matches the current implementation revision and whole-implementation fingerprint and its production fingerprint exactly matches the new or preserved clean review; for fast, confirm current `PASSED` orchestrator assurance exactly matches the whole-implementation fingerprint and eligibility revalidation;
2. transition the TASK to `AWAITING USER ACCEPTANCE`;
3. record the track-appropriate compact evidence summary: Review/Test summaries for standard or Fast Assurance Summary for fast, including acceptance traceability, exact selected commands, exit results, skipped checks, selection rationale, and accepted execution exceptions;
4. report the delivered behavior, verification evidence, limitations, and Manual Verification steps grouped by the declared critical surfaces they exercise — touched surfaces first, steps outside declared surfaces after them, and an explicit record when no declared surface is affected; this grouping directs the human's spot-check focus without changing any assurance scope or gating;
5. wait without timeout for user validation.

User-requested fixes return this same TASK to `IN PROGRESS` and invalidate affected evidence. On standard, production changes repeat strong review and testing while supporting-only changes preserve a matching clean production review and repeat testing without another reviewer invocation. On fast, every implementation change invalidates fast assurance and requires full revalidation; any failed eligibility or verification escalates to standard. New scope requires Replan. Do not mark the TASK `DONE`, commit, or start the next TASK in this skill.

## Prior experience and reusable knowledge

Follow CONVENTIONS.md, Evidence-backed knowledge and Prior-experience check, at this workflow's relevant boundary (accepted-code defects for bug intake; a concrete unresolved question for resume). Explicit references that answer the unchanged-scope question satisfy the check. Otherwise search relevant completed TASK/PLAN and historical BUG records as well as INV/ADR; add INT/EPIC when comparing requests. Pass `--workflow forge-run-task` to `query`; use `--match any` only when broader lexical discovery is needed. Default budget: two queries, 20 pointers each, five additional source records/sections; disclose justified finite expansions without truncating mandatory evidence. Empty history skips search; missing Python/FTS5 uses local discovery with disclosed limits.

Read candidate sources before reliance. Run `knowledge-check` for selected structured findings; changed/unknown dependencies require focused revalidation and unchanged inputs still require semantic judgment. Hypotheses guide experiments only; obsolete findings are not premises. Report canonical conflicts, preserve uncertain-INV confirmation and independent assurance. Hand off applicable claims with source references and uncertainty. Store only materially used `knowledge_refs` and rationale in the current owned record under existing write authority, retaining reciprocal research_refs. Capture a reusable finding only when a material success, constraint or failed approach merits retention; no routine lesson or new gate is required. Corrections preserve history and use the additive mechanism in Conventions.
