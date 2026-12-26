# Mutation campaigns

This is the normative process for `forge-mutation-test`. A campaign coordinates independent audit runs and their follow-up; it does not own development lifecycle state. The orchestrator writes records, the fast runner executes, the strong analyzer classifies, and ordinary Forge development workflows implement separately authorized changes.

## 1. Establish scope, objective and authority

Record the user's request, exact production/test paths, exclusions, backend/version/commands, dependency inputs and resource limits before execution. Missing setup produces `SETUP REQUIRED`; installation remains a separately authorized repository change. A campaign request may authorize all listed batches and verification rounds within a finite total budget: do not ask again at each unchanged batch. Analysis and remediation still need their own explicit authority; record existing grants rather than requiring repeated permission.

Choose the objective from the actual request:

- `metrics_only` (default): collect results; do not invoke analysis or create fixes.
- `audit`: collect results and explicitly authorized analysis; deliver classified findings, without requiring implementation.
- `hardening`: audit plus separately authorized development follow-up and mutation verification. A campaign request alone does not approve a new Epic, Replan, Task Start, acceptance or commit.

Choose `audit_first` by default: measure and analyze all batches before consolidating fixes. Choose `batch_then_fix` when the user requests incremental remediation: finish the current batch's analysis and disposition, handle approved fixes and verify them before moving to the next batch. Record any policy change and its reason. In metrics-only mode both policies just collect the ordered batches; there is no implied remediation.

## 2. Plan batches before running

A mutant is a generated code change, not a test case. Two thousand ordinary tests do not imply two thousand mutants or a particular number of batches.

Use one batch when the approved scope fits the per-run time budget and approximately 200 generated mutants. Otherwise partition production scope deterministically by component/file, critical paths first, aiming for at most 200 mutants per batch where the backend can enumerate or estimate them. This is a planning target, not a universal backend limit. With an estimated 2000 mutants, expect roughly ten batches, not 2000 model calls. Record the estimate, evidence and reason for the chosen partition.

If size/cost is unknown, start with a small explicit component as a pilot; keep the rest in the durable queue and refine estimates from its duration. Never silently run the entire unknown repository as a pilot. Use only backend-supported file/operator/ID selectors. If one file exceeds the target and cannot be split by the backend, retain it as a documented oversized batch under a finite time budget; do not invent sharding commands. Selected tests may overlap across batches, but production mutation selections must cover the declared scope with no unexplained gaps or duplicate counting. Test selection must exercise each batch's dependencies, not merely tests in the same folder.

Persist ordered batch IDs, exact selections, exclusions and reasons before execution. New batches append stable IDs; do not renumber old ones. A changed partition preserves previous attempts and records replaced/remaining selections. Scope expansion or a budget increase requires authority beyond the original grant. Record finite campaign execution time, per-run timeout/workers, analysis candidate budget and maximum verification rounds. Exhaustion pauses the campaign with exact remaining work; it never means completion.

### Verify test selection before approval

For each batch expand directory selectors into a file inventory. Trace public entry points, callers, re-exports, shared fixtures, integration/contract suites and CI filters across the repository. Compare the proposed tests with all relevant suites, including tests outside the component. Record every production selector in `selection.test_mapping` with selected `test_paths` and `evidence` explaining the exercised behaviors, discovery sources and any omissions. For directory keys retain the file-level comparison in the evidence. A green baseline alone cannot establish completeness.

Distinguish a missing test in the repository from an existing test omitted by the selector. Record genuine gaps even when the broadest relevant suite leaves code uncovered. If a relevant suite is omitted or applicability is unknown, revise the plan within authority or pause for a scope decision. Never quietly widen the selection. Repeat the comparison after test, fixture, dependency or selector changes.

### Pilot checkpoint

Set `scope.pilot_required` for every new plan. Use `true` for multiple batches, unknown cost, a new or changed execution setup, or a costly run (above the 200-mutant target or projected to consume most of the budget). Use `false` only for a small, known-cost single batch with demonstrated setup. Plan a small representative first batch using the real commands, isolation, test selection and operators. Split off a disjoint remainder before approval. If there is no supported bounded selector, stop and discuss a smaller scope or a bounded feasibility check. A truncated run cannot substitute for a completed pilot.

Charge the pilot to the budget. Before dispatching the rest, persist `pilot_review.run_id`, `decision` and `evidence`. Check actual collection, import path, clean control, failure samples, suspicious outcomes and elapsed time. Project remaining runtime from observed throughput, setup overhead and remaining mutants, with uncertainty for different suites. Choose `proceed` only for representative evidence within budget, `revise` for selection, setup or estimate changes, or `stop` for a blocker. Persist the checkpoint even across sessions. A pass needs no additional authorization under an unchanged approved plan. Repeat after material setup changes. Include the pilot once if still current.

### Discuss the proposed files with the user

The orchestrator presents the proposed plan in chat before starting even the baseline. Explain why each production selection and test suite belongs in scope, which shared inputs affect freshness, what is excluded, the backend version and commands, batch order, objective, policy and cumulative limits. Ask for corrections or approval and wait. A request to investigate or to choose files opens this discussion. If the user already approved this exact plan in the conversation, use that decision once for all its batches.

For new campaigns use the schema-2 template. Run `python .ai/tools/forge.py mutation-plan quality/mutation-testing/campaigns/MTC-NNNN.yaml` to see the exact plan and hash. After agreement, store the user's decision reference in `authorization.execution_ref` and its matching hash in `authorization.plan_hash`. Before each baseline/backend dispatch, run the same command with `--check-approval`, check remaining budget and match the packet to the approved batch. When the plan changes, present the changes and bind the next decision to the revised hash. Execution counters, findings and checkpoint updates leave approval intact. With missing setup, record the blocker and resume planning when the commands are known.

Existing standalone runs and completed schema-1 campaigns retain their history. Before a new execution in an open schema-1 campaign, preserve its IDs and progress, populate the schema-2 plan and bind approval for the remaining execution. Deferred analysis of prior evidence needs only the existing analysis authorization and freshness checks.

For dispatch add `--batch B001` (substitute the actual ID) to `--check-approval`. This checks the selected ID and the pilot decision for subsequent batches. Existing schema-2 history retains its approval projection. Before further execution with an older plan, record the mapping and pilot requirement and bind the revised plan. Never invent retrospective measurements.

## 3. Durable records and checkpoints

Use `quality/mutation-testing/registry.yaml` with optional `next_campaign_id` and `campaigns`, plus `campaigns/MTC-NNNN.yaml` from the campaign template. Allocate MTC identities monotonically, independently of MUT identities. Existing schema-1 registries with only runs and standalone MUT records remain valid; do not invent campaigns for historical runs. On first campaign creation initialize the optional keys from the largest retained identity.

Every actual execution attempt, including retry and verification, gets a fresh `MUT-NNNN`. Its optional `campaign` block names campaign, batch, purpose (`initial`, `retry`, `verification`, `refresh`) and predecessor runs. Deferred or continued analysis updates the same MUT record. Campaign and run links are reciprocal; the orchestrator persists related registry/record changes together and checks them on recovery. No history is created by bootstrap, adapter synchronization or migration.

Before and after every run, analysis slice, disposition, development handoff and verification, persist a checkpoint: state, batch, remaining candidate IDs/selections, last evidence, budget consumed, blockers and the exact next action. `next_action` is a recovery hint, never execution permission. Session history is unnecessary for continuation. Interrupted running attempts are reconciled from artifacts and fingerprints; unknown outcomes stay inconclusive, never assumed successful. Never allocate a second attempt merely to recover a known persisted result.

Campaign states:

| State | Meaning / next action |
| --- | --- |
| `planned` | Scope, ordered batches and authority recorded; execution has not started. |
| `running` | Execute the next authorized initial/retry/refresh batch. |
| `awaiting_analysis` | Resume the persisted unanalyzed candidate IDs within remaining analysis authority/budget. |
| `awaiting_decision` | A disposition, additional authority or explicit exception is required. |
| `waiting_for_fixes` | Approved development work is pending; retain return point and canonical work links. |
| `verifying` | Run authorized fresh mutation checks against changed inputs. |
| `paused` | User pause or exhausted budget; retain reason and resume state. |
| `blocked` | Missing backend/artifacts, failed baseline or unresolvable evidence; retain exact blocker. |
| `completed` | The objective-specific closure checks below passed. |
| `cancelled` | User stopped the campaign; retain unfinished scope and findings. |

Only explicit user direction resumes a user-paused campaign. A cancelled/completed campaign is retained as terminal history and later execution uses a new linked campaign. A budget pause may resume under a recorded extension. Other transitions follow the next eligible action, never a development Task/Epic status copied into the campaign.

## 4. Execute and analyze a batch

Run the ordinary baseline first. Check the exact scoped fingerprint before baseline, before mutation and after mutation. A failure blocks the batch; changed inputs make the attempt inconclusive. The runner never edits tracked tests or production code and does not stop just because it encounters its first survivor. Finish the authorized batch unless time, cancellation or another execution failure stops it. Partial output is retained with completed and unexecuted selections; it never counts as full batch coverage. Resume remaining selections only if the backend proves what is left; otherwise rerun the batch and supersede overlapping results in aggregation.

### Establish what ran

Compare collected test IDs, counts, skips and deselections against the mapping. Run the unmutated control in the same isolated layout, interpreter, environment, working directory and command as the mutants. Verify the resolved module points to the intended copy (watch for installed packages, caches and worker reuse). Check target execution with traces, coverage or a known exercised control. Save compact evidence in `quality.selection_evidence`. Empty collection, wrong imports, baseline instability or unexplained differences block execution. A genuine lack of coverage with correct selection is a finding.

### Classify using execution evidence

Preserve raw backend statuses, exit codes, test IDs, failure phase and diagnostic samples. Record the adapter mapping and control comparisons in `quality.classification_evidence`. Assign each generated mutant once. A nonzero process exit or a backend label alone cannot establish a kill.

| Outcome | Required evidence |
| --- | --- |
| `killed` | A selected test detects a behavioral change by assertion or a reproducible exception caused by the mutant. The same test passes on the clean control. A setup/import exception qualifies only when that behavior is explicitly tested and the mutant causes the tested failure. |
| `survived` | The intended suite passed against the active mutant and there is no positive evidence of non-execution. Without coverage instrumentation, reachability remains unknown. |
| `no_coverage` | Instrumentation demonstrates that the mutated location was not executed. Separate these mutants from survivors. Never infer this from a pass. |
| `timeout` | The individual mutant exceeded its limit. A timeout is not proof of a killed mutant. A campaign deadline leaves unfinished work. |
| `invalid_or_error` | Invalid mutation, harness crash, collection/configuration failure, missing dependency, worker/resource error or ambiguous failure without causal evidence. |

Replay ambiguous cases on clean and mutated copies under the same conditions within budget. A shared failure, flaky result or unresolved attribution cannot count as a kill. Stop on repeated unrelated tracebacks across mutants, including implausibly fast mass kills. Preserve the affected IDs and reclassify from evidence or mark the attempt `INCONCLUSIVE`.

### Decide whether the result is representative

Set `quality.representative` explicitly. Reject a strength claim for stale, partial or mismatched inputs, omitted relevant suites, unexplained zero mutants, no decisive outcomes, systematic harness failures, irreconcilable counts or evidence that timeout/error exclusions bias a component or operator. Inspect extreme scores, uniform failure signatures, clustered errors and anomalous durations against controls before accepting them. Document isolated exclusions and their impact in `quality.limitations`. If bias cannot be ruled out, set false, retain diagnostics and pause for correction or explicit exceptions. Never rank suites or report a representative score from such evidence. Unknown coverage alone limits coverage claims and need not invalidate observed test outcomes.

### Normalize and report

Record `results.no_coverage: null` with a nonblank `results.no_coverage_reason` when unavailable (for example, a Cosmic Ray adapter without per-mutant coverage). Only a measured absence is zero. Keep all other counts as nonnegative integers. With unknown coverage, passes stay in survived and the other outcomes must still account for every generated mutant. Analyze known survivors and explicit candidate IDs, without synthesizing uncovered candidates or claiming none exist.

Use `python .ai/tools/forge.py mutation-metrics <run.yaml> [<run.yaml> ...]` for ratios. Supply one current completed run per distinct batch after verifying disjoint selections, comparable inputs and identical semantics. For split evidence reconcile disjoint mutant IDs first. Sum counts before division. With G generated, K killed, S survived, N uncovered, T timeout and E invalid/error, require G = K + S + N + T + E when measured. Report:

- `kill_rate` = K/(K+S), `survival_rate` = S/(K+S).
- Forge `mutation_score` = K/(K+S+N), `no_coverage_rate` = N/G.
- `timeout_rate` = T/G and `error_rate` = E/G.

Zero denominators yield null. If any N is unknown, pooled N and both N-dependent ratios are null. Return fractions, display percentages rounded only at presentation, show counts and limitations alongside scores. Preserve `backend_reported_score` and its definition separately. Never silently remove likely-equivalent candidates.

### Analyze current candidates

For authorized analysis, select only current surviving/no-coverage/configured candidates. Use `(run_id, candidate_id)` identities; never assume backend IDs remain stable across revisions. Prioritize critical paths, then mutation classes. Record analyzed IDs and exact remaining IDs, plus each analysis slice and consumed budget, in the same run. Subsequent slices exclude already analyzed candidates. Missing retained normalized evidence or a changed scoped fingerprint blocks reuse. Do not restart the backend just to analyze another slice of current evidence.

If analysis discovers `wrong_test_selection`, mark the affected result nonrepresentative, inspect other batches sharing that selector and return to selection review. Correct the measurement before ordinary closure. Do not propose new tests until existing relevant suites have been accounted for.

Classify candidates using the existing analyzer classes. Group related actionable gaps into behavioral scenarios; do not create one Task per mutant. `likely_equivalent` remains a reasoned hypothesis; `unresolved` needs investigation or an explicit deferred/accepted-risk decision. A surviving mutant is not automatically a product defect. Analysis-budget exhaustion retains the exact queue and pauses; do not silently skip candidates to claim a complete audit.

## 5. Decide and hand off fixes

In `audit_first`, continue remaining audit batches after recording findings; consolidate related findings across batches before proposing development work. In `batch_then_fix`, the first batch with actionable findings enters `awaiting_decision` after its analysis, rather than moving silently to the next batch. Critical suspected product defects may justify offering an earlier policy change; do not silently change policy or development priority.

Record a disposition for each finding: `pending`, `no_change`, `deferred`, `fix_requested`, `verified`, or `accepted_risk`, including reason and decision reference. Classification alone is not authorization or a disposition. Follow-up uses current unaccepted Task feedback, compatible Replan, new test-hardening Epic, or bug intake for an observable defect in accepted code. One Epic may cover several batches; no automatic new Epic per batch. Preserve normal planning, Task Start, assurance, acceptance and commit rules.

After identities are approved, link campaign/batch/run/candidate IDs and the expected behavioral scenario in the owning Task/plan's existing context or verification section. Record those work references and the return action in the campaign and run disposition. Never preallocate invented TASK/Epic IDs. `waiting_for_fixes` observes the canonical work records; a completed Task does not prove a mutant killed. Declined or deferred work needs an explicit disposition and remains visible in the final limitations.

## 6. Return from development and verify

`forge-resume-development`, `forge-complete-task` and `forge-complete-epic` surface linked campaign return points, without making mutation a lifecycle gate or automatically running a backend. Finishing an Epic does not finish its mutation campaign. After the relevant fix work is accepted (or a separately authorized in-progress check), route back to `forge-mutation-test` with campaign ID. Existing bounded mutation authority may cover this return; otherwise record the missing authority. Mutation success never supplies Task/Epic acceptance.

First compare current production, test and declared dependency inputs against ALL completed batches. Mark affected batches stale, including batches affected by shared tests, fixtures or configuration. Preserve their history. Reuse unaffected results only with demonstrated unchanged scoped inputs; unknown dependency impact requires refreshing the potentially affected scope. Different base commits alone need not stale a batch if its complete scoped inputs demonstrably match. Never add metrics across incomparable scopes/backends or call historical evidence current.

Create a new MUT verification attempt for the repaired batch with a fresh baseline and fingerprint. Prefer full affected-batch verification. A targeted mutant/scenario rerun may give early feedback, but cannot replace full affected-batch coverage for final closure. Map old findings to new mutations by location/operator/behavior and evidence, not numeric ID alone. A disappeared mutant is `unresolved` until the behavioral change/exclusion is explained; it is not automatically killed. New survivors re-enter analysis and disposition. A surviving actionable finding returns to approved development feedback/Replan as needed. Count every verification round; stop at the recorded limit or budget and report what remains instead of looping indefinitely.

Under `batch_then_fix`, once the batch has current verification and every finding is verified or explicitly dispositioned, return to the FIRST unfinished batch in persisted order (or a stale earlier batch), not to the start of the whole campaign. Under `audit_first`, verify affected batches after the consolidated fixes. Prior fixes do not erase the queue in either policy.

## 7. Close honestly

For plans with `scope.pilot_required` (including false), retain the executed commands and version in each run. After proving full execution, copy the approved selection including test_mapping into `campaign.full_batch_selection` for every complete batch, including the pilot. For disjoint completed parts instead, leave this field null and record `batch.split_evidence` with the exact IDs, union and overlap checks. Never combine a full attempt with a retry. Predecessors must be earlier runs of the same campaign and batch. On plan changes keep historical links and supersede obsolete evidence explicitly.

For audit and hardening the analyzed ID set must exactly match unique normalized candidate IDs. Store one compact `analysis.findings` entry per candidate with candidate_id and classification, even when grouping the follow-up work. An all-uncovered batch with verified selection is informative. A batch consisting only of timeouts and errors is not. Project conformance validates the recorded structure. The orchestrator must inspect the evidence itself for completeness, cause, freshness and disjointness.

For schema-2 hardening, record each analyzed test gap under the same run and candidate identity in the campaign findings. For each approved repair, retain the behavioral verification mapping and current verification run IDs. The successful verification/refresh run names the original run among its predecessors and records the exact completed batch selection in `campaign.full_batch_selection`. Populate this field only after the runner demonstrates full coverage. Check the persisted records through project conformance before reporting verified closure.

Before closure, reconcile the full scope/partition, run coverage, current fingerprints, candidate ledger, findings, exceptions and remaining budgets. Select current non-overlapping evidence per batch; retain superseded attempts in history and never count retries twice. Report per-batch revisions if no single snapshot was tested. Summed counts require compatible backend semantics and disjoint mutation selections; do not average percentages. Missing, timed-out, invalid or unexecuted selections remain explicit limitations.

- `metrics_only`: all planned batches have complete current measurement evidence. Outcome `metrics_collected`; surviving candidates are allowed, analysis is explicitly not performed, and there is no claim of test hardening.
- `audit`: all planned measurements and candidate analyses are complete/current, with classified findings delivered. Outcome `analyzed`; unresolved classifications and unimplemented fixes remain visible. Audit completion does not mean findings were fixed.
- `hardening`: all planned measurements/analyses and affected full-batch verification are current, every actionable finding is verified, and no promised fix remains open. Outcome `verified`. Nonactionable findings require reasoned dispositions; 100% mutation score is not mandatory.
- Any objective with omitted scope, incomplete analysis, deferred/unresolved risks, unexplained error results or unverified promised fixes can close only with an explicit user decision naming those exact exceptions; outcome `accepted_exceptions`. Preserve residual scope/findings/work links and the decision. Do not present this outcome as fully verified. In an audit, an explicitly classified unresolved finding can be delivered as uncertainty without claiming resolution; missing analysis still needs an exception.

Otherwise retain the appropriate nonterminal state. User cancellation records `cancelled` and remaining work, not success. Closure records timestamp, outcome, evidence references, exceptions and a compact final summary in the campaign. No separate report Markdown is created for a run. Closed records remain available for later review; a changed repository or a new audit scope starts a new campaign linked by `previous_campaign_id`.

## Example: 2000 mutants with incremental remediation

Create MTC-0001 with about ten explicit batches and `batch_then_fix`, analysis authority and finite budgets. MUT-0001 measures B001; two analysis slices classify its survivors. Link several related gaps to one approved test-hardening Epic/Task set and persist `waiting_for_fixes`, B001, and the return action. After accepted fixes, MUT-0002 verifies B001 against the changed tests. Reconcile other batch fingerprints, then run B002 as MUT-0003. If B001 verification still has actionable survivors, return to its findings within the round limit; do not lose B002-B010. Close only when the selected objective's coverage and evidence conditions hold, or record user-accepted exceptions/cancellation. Under default `audit_first`, B002-B010 run before the consolidated repair work instead.
