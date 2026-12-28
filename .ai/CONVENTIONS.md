# AI Development Forge Conventions

## Purpose

This document is the human-readable companion to the machine-readable framework contracts. `.ai/framework/contracts.yaml` is the single source of truth for lifecycle enums, transitions, gates, Task/Epic quality policy, quality profiles, Epic Validation and fuzzing outcomes, and invariants. Do not duplicate or locally redefine lifecycle status lists.

## Naming and global identifiers

Identifiers are globally unique within a project. Epic, Task, Bug, and Decision IDs are zero-padded to three digits; investigation, intent, and independent mutation-run IDs are zero-padded to at least four digits. Allocate each entity type independently by taking its maximum existing ID and adding one; do not fill gaps. Task numbering is project-global and never restarts for an Epic. Never reuse an ID that was deleted, cancelled, skipped, or otherwise retired:

| Entity | Identifier | Canonical location |
| --- | --- | --- |
| Epic | `EPIC-001` | `execution/<state>/EPIC-001-<short-name>/` |
| Task | `TASK-001` | `execution/<state>/EPIC-001-<short-name>/tasks/TASK-001-<short-name>.md` |
| Bug | `BUG-001` | `BACKLOG.md` |
| Decision | `ADR-001` | `decisions/ADR-001-<short-name>.md` |
| Investigation | `INV-0001` | `investigations/INV-0001-<short-name>.md` |
| Intent | `INT-0001` | `intents/INT-0001-<short-name>.md` |
| Mutation run | `MUT-0001` | `quality/mutation-testing/runs/MUT-0001.yaml` |
| Mutation campaign | `MTC-0001` | `quality/mutation-testing/campaigns/MTC-0001.yaml` |

`<short-name>` is stable, lowercase kebab-case, and one to four words. An Epic folder name must match its Epic name in `BACKLOG.md`; each Task belongs to exactly one Epic.

## Canonical project paths

```text
project/
|- README.md
|- AGENTS.md
|- CLAUDE.md
|- SPEC.md
|- ARCHITECTURE.md
|- BACKLOG.md
|- DECISIONS.md
|- decisions/
|- execution/{planned,active,paused,completed}/
|- investigations/                 # optional project-owned ad hoc research history
|- intents/                        # optional project-owned product request history
|- .ai/{project.yaml,framework.lock,custom/}
|- .ai/integrations/                 # optional, project-owned, absent by default
|- quality/mutation-testing/         # optional, project-owned, created on first requested run
|- .codex/
|- .claude/
|- .agents/
`- .opencode/agents/
```

`execution/planned/EPIC-*` stores approved detailed plans and `TODO` TASK definitions for `PLANNED + READY` Epics that have not passed Epic Start. Multiple planned workspaces may coexist; their directory order has no priority meaning because Backlog row order remains authoritative.

`execution/active`, `execution/paused`, and `execution/completed` are structural representations of non-planned Epic status. Epic Start atomically moves one approved directory from `execution/planned/` to `execution/active/` and changes only that Backlog Epic from `PLANNED` to `ACTIVE`. The same Epic may exist in at most one execution state directory; a mismatch is invalid.

## Ownership and generated files

Ownership is defined by `.ai/framework/manifest.yaml`.

- Framework-owned: bootstrap control documents, `CONVENTIONS.md`, `.ai/templates/`, and `.ai/framework/`.
- Project-owned state and customizations: `.ai/project.yaml`, `.ai/framework.lock`, `.ai/custom/`, optional `.ai/integrations/`, canonical documents, decisions, execution state, and project-specific hooks, MCP, APIs, or CLIs.
- Independent mutation history under `quality/mutation-testing/` is optional project-owned state. Bootstrap and adapter synchronization do not create or overwrite it.
- Ad hoc investigation history under `investigations/` is optional project-owned canonical evidence. Framework installation provides only the template and never creates synthetic `INV-*` records.
- Product request history under `intents/` is optional project-owned canonical evidence. Framework installation provides only the template and never creates synthetic `INT-*` records.
- Project rule declarations at `.ai/custom/rules.yaml` (derived from `.ai/templates/rules.yaml`) are project-owned. Framework updates preserve them; rule statements render into the generated router while patterns and scopes stay in the declaration.
- Generated adapter outputs: `AGENTS.md`, `CLAUDE.md`, and manifest-declared Forge entries under `.codex/`, `.claude/`, `.agents/`, and `.opencode/agents/`. Unlisted entries remain project-owned; `opencode.json` and `.opencode/commands/`, `plugins/`, and `skills/` are never generated.

Generated Forge adapter entries are derived files, not project-owned files. `AGENTS.md` is the single full router shared by Codex and OpenCode; `CLAUDE.md` contains only `@AGENTS.md`. OpenCode discovers Forge skills from `.agents/skills/`, so Forge creates no duplicate `.opencode/skills/`. Do not edit managed outputs manually; put project-specific router additions only in `.ai/custom/router-shared.md`. Adapter synchronization detects manual edits, shows the regeneration diff, and requires explicit confirmation before overwriting a managed collision. The framework provides no default hooks, MCP server, CLI, or external lifecycle layer.

## Disposable files

`.ai/local/` is temporary Forge storage only. Project code, builds, packaging, deployment, tests and scripts must work with this directory absent. Never import, read, link to or copy required inputs from it, even through configuration, environment variables or fallback paths. Forge may recreate its own local state on demand.

Store required artifacts in the project's established directories (for example `src/`, `assets/`, `config/` or `tests/fixtures/`). Track safe source inputs in version control or provide a documented reproducible generation or retrieval step targeting a project-owned path. Keep secrets in the project's secret store. If an artifact becomes a dependency, move it and update all consumers before relying on it. Verify affected commands in a clean checkout without pre-existing local files. Never delete a user's local state to simulate this check.

Put disposable Epic outputs (temporary scripts, command packets, diagnostic logs) directly in `.ai/local/scratch/<EPIC-ID>/`. Use the exact Epic ID and a flat directory. Keep pending drafts, reusable inputs and recovery data outside scratch. Record durable evidence in TASK/plan before acceptance. Successful `epic-complete --apply` removes the previewed scratch files and expired Forge logs, cache and transient prompts. See `.ai/tools/USAGE.md` for retention and manual cleanup.

## Project-local integrations

`.ai/integrations/` is an optional project-owned registry. A clean Forge project does not contain it and runs bootstrap, migration, adapter synchronization, validation, and the complete development lifecycle without connector discovery or integration-specific blockers.

Definitions use `.ai/framework/integrations/contracts.yaml`. They describe provider-neutral capability profiles, semantic operations, resource scope, access/data policy, allowed consumer skills, and platform-local bindings. Registration never grants implicit tool authority: a selected framework-owned or project-owned skill must explicitly consume a compatible profile, and effective access is the intersection of both contracts. Credentials and raw MCP/API/CLI configuration stay outside the registry.

`work_source` is one optional profile. Only it uses `.ai/integrations/work-items.yaml`, Backlog `Sources`, TASK `external_sources`, and an Epic source-coverage matrix. Knowledge, data, analysis, and custom profiles do not receive synthetic Epic or Task links.

Framework upgrades preserve unknown profiles, definitions, state, and project-owned consumers. Unsupported or malformed integrations block only their consumers unless they collide with a framework-owned path or violate repository safety. Local integration content is not a managed adapter input and its normal changes are not framework drift.

Forge lifecycle behavior comes only from bundled Forge skills, `.ai/framework/contracts.yaml`, and generated agent definitions. External process skills may not introduce additional lifecycle gates, canonical or report artifacts, status transitions, agent routing, or Git actions.

## Intent records

Material feature, product-change, and external-work requests are captured as one `intents/INT-NNNN-<short-name>.md` record derived from `.ai/templates/INTENT.md`. Intake reserves the identifier as its first durable action, fills the bounded template through a proportionate interview, and confirms the assembled record with the user before Backlog retention. Approved criteria exist only in `SPEC.md`; implementation strategy exists only in the Epic plan.

Every INT records exactly one current outcome: `draft`, `accepted`, `promoted`, `rejected`, `deferred`, or `superseded`, with transitions kept in outcome history. Rejected and deferred requests are retained with rationale and create no Backlog row; a repeat request surfaces the prior record before a new one is created. Records are never deleted.

Intent records are evidence history, not target product truth and not lifecycle state: they never control priority, readiness, status, acceptance, or commit permission. Epic preparation reads a linked INT as a primary input alongside `SPEC.md`, and material open questions block `OUTLINE → READY`.

## Planning

The orchestrator relays the original request, collects facts mechanically, asks questions, checks evidence and permissions, records approvals and applies approved edits. Never select architecture, formulate requirements, diagnose causes, decompose work or plan locally. This applies to every workflow including bootstrap, resume and scope changes. Use the configured role_execution mode for all four routed roles. Native calls use the generated agent. External calls use `python .ai/tools/forge.py role --orchestrator <active> --role <id> --assignment-file <path>` with a private temporary assignment removed afterwards. Block on mismatch, unavailable roles or invalid results. No fallback.

- Send unresolved technical questions to investigator. Only explicit ad hoc investigation creates INV. For authorized experiments execute the requested bounded procedure and return observations.
- Send intent, requirements, system design, architecture changes, ADRs, interfaces and risks to solution-architect. Send release ordering, decomposition, verification plans and Replan to epic-planner with mode roadmap, decompose, detail or replan.
- Skip calls for mechanical edits and already confirmed, still applicable outputs. Use one role per required stage. Batch related questions within that stage. Pass original user wording once per assignment, constraints, compact confirmed deltas and exact path/section pointers. Avoid transcripts, whole workspaces and duplicate role prompts. Reuse findings across stages after checking baseline, paths and assumptions. Request only missing evidence or changed rows. No speculative next stages.
- Relay Decision needed to the user. On revision_required return evidence to the responsible role and reconfirm from the earliest changed stage. Never let a role approve its own proposal.

## Ad hoc investigations

`forge-investigate` lets the main orchestrator investigate a material codebase question without creating or advancing Bug, Epic, or TASK work and with research delegated to the strong investigator. Each material investigation is stored as one `investigations/INV-NNNN-<short-name>.md` record derived from `.ai/templates/INVESTIGATION.md`.

Every INV records exactly one current outcome: `no_action`, `promoted`, `fixed_directly`, or `unresolved`. Promotion uses the existing intake or Replan approval and writes reciprocal `research_refs`. A direct fix requires explicit user authorization and records added, modified, and removed paths, per-path intent, material effects, verification results, remaining risks, and a final commit/revision or scoped-diff reference. The INV explains the change; Git remains authoritative for the exact diff.

Investigations are evidence history, not target product or architecture truth and not lifecycle gates. Planning may reuse a referenced or obviously relevant INV after checking its baseline, relevant paths, and assumptions. Creating or completing an INV never implies acceptance or commit authorization.

## Independent mutation testing

New plans map every production selection to relevant tests. Review a bounded pilot before costly, uncertain or multi-batch execution. Ordinary closure requires representative measurements. Use `mutation-metrics` for derived ratios. An unmeasured `no_coverage` stays null with `no_coverage_reason`.

The complete campaign process is defined in `.ai/framework/mutation-testing.md`. New audits use `MTC-NNNN` campaigns containing ordered, exact batches and durable return points; actual executions retain separate `MUT-NNNN` IDs. Default policy is `audit_first`; `batch_then_fix` supports incremental approved remediation. The planning target is 200 mutants per batch where backend selection permits, with one batch for small scopes and explicit finite budgets. A campaign grant can cover its remaining unchanged batches without repeated permission.

Campaign registry keys are optional for existing run-only history. Campaign state, analyzed/remaining candidate identities, approved work links, verification attempts and objective-specific closure survive new sessions. Completed development work returns to fresh mutation verification and then the remaining queue; it does not close the campaign. Default metrics-only, explicit analysis/remediation authority, and lifecycle independence remain unchanged. See the campaign template for fields and the process for stale inputs, partial results, exceptions and cancellation.

`quality/mutation-testing/registry.yaml` indexes monotonically allocated `MUT-NNNN` records under `quality/mutation-testing/runs/`. These records own mutation scope, exact fingerprints, backend commands and versions, budgets, baseline evidence, normalized metrics, optional strong-model analysis, artifact retention, and informational disposition references.

Mutation testing is invoked only by an explicit user request and is independent of Backlog, Epic, TASK, review, testing, validation, fuzzing, acceptance, and commit state. A run or finding never changes lifecycle status, satisfies a quality gate, invalidates development evidence, or creates remediation automatically. The bare workflow is metrics-only; strong analysis requires separate explicit authorization and current candidates. Tool installation or configuration is a separate repository change.

## Test integrity

Tests are executable evidence of approved behavior, not a description of the current implementation. Derive their oracles from acceptance criteria, public contracts, domain invariants, architecture and independently calculated expectations before using production output. Never copy current output into an expectation, reproduce the production algorithm inside the test, assert private call structure as a substitute for behavior, or weaken an assertion merely because the implementation fails it.

Within the approved Task scope, cover every acceptance criterion and affected risk with the strongest practical evidence: successful behavior, boundaries, invalid input, failure and recovery paths, relevant state transitions and side effects, and regression cases. Prefer the lowest stable public boundary that executes real production code. Mock only true external or nondeterministic boundaries; do not mock the subject under test or the decision logic being verified. Assertions must discriminate correct behavior from plausible wrong implementations, not merely prove that code ran, returned a value, or matched a self-generated snapshot.

A production behavior change does not automatically authorize a test change. Every changed test, fixture, snapshot, golden file, baseline or expected metric must be classified as a behavior-contract change, correction of a demonstrably defective test, or coverage extension. Record the independent source of the new expectation and obtain orchestrator disposition for any removed case, reduced assertion strength, broader tolerance, new skip, or increased mocking. When the contract has not changed, fix production code rather than adapting the test to current behavior.

## Language rules

Framework control text, technical identifiers, statuses, paths, and commands are English. Canonical project documents (`README`, `SPEC`, `ARCHITECTURE`, `BACKLOG`, `DECISIONS`, ADRs, plans, and Tasks) use the user communication language recorded in `.ai/project.yaml`.

## One source of truth

Each kind of information has one canonical owner:

- Product behavior: `SPEC.md`; architecture: `ARCHITECTURE.md`.
- Project rules and their checkable patterns: optional `.ai/custom/rules.yaml`; the Project Rules block in the generated router is a rendered view of its statements, never a second source.
- Epic priority, readiness, and lifecycle status, plus bug lifecycle state: `BACKLOG.md`; Epic strategy, Task order, requirement coverage, quality profiles, Epic Verification Plan, Epic Fuzzing Plan, Epic Validation, fuzzing outcome, and Epic user-validation summaries: its `plan.md`.
- Task scope, acceptance criteria, affected surface, risk flags, approved delivery track and rationale, review focus, Verification Plan including fuzzing impact and Task smoke, lifecycle state, and implementation/fast-assurance-or-standard-review-testing/user-validation summaries: the Task file.
- Architectural decision content: its ADR; ADR navigation: `DECISIONS.md`.
- File history: Git.
- Local integration definitions and reverse source mappings: optional `.ai/integrations/`; Forge lifecycle and acceptance remain owned by Backlog, plans, and TASK files.
- Independent mutation-test history: optional `quality/mutation-testing/`; it may reference later approved work but never owns or changes that work's state.
- Product request history and outcomes: optional `intents/`; it links to approved work but never owns requirement criteria, lifecycle state, or acceptance.

Do not create separate progress, report, checkpoint, user-validation, security, research, or fuzzing Markdown files. Keep document approval status separate from lifecycle status. If source documents disagree, report the inconsistency instead of silently reconciling it.

Generated root `AGENTS.md` contains the Common Engineering Prohibitions once, and `CLAUDE.md` imports them through `@AGENTS.md`. Project overlays may add stricter rules but may not remove or weaken those framework prohibitions.

## Evidence-backed knowledge

Resolve a logical reference with `knowledge-check TASK-123#RF-01` or inspect `impact TASK-123#RF-01`. Read the canonical owner, any corrections and current SPEC/ADR. A task may reference a finding without owning it. Missing, ambiguous or incomplete results need source inspection. For a changed dependency inspect `impact --changed` or the explicit file path, including non-code inputs. Use only relevant first-page navigation pointers. Search an independent contract topic with `query "<symptom>" --hybrid --contracts "<component>"` if needed. This counts as two questions. Approximate hits never resolve IDs or prove a conflict.

Optional finding fields are `generated_by`, `verified_by` (human:, agent: or process: plus identity), `verified_sha256` and timezone-qualified `stale_after`. Record only an actual verifier. Never infer human verification from acceptance. After checking the specific claim and evidence, bind its revision with the reported `verification.content_sha256` in the same authorized record workflow. Never refresh a digest just to clear a warning. A changed binding or expired or malformed date requires renewed verification. Preserve historical evidence. Omit expiry when no known review time exists. Legacy entries remain usable under their existing rules.

Optional `reusable_findings` belong only to TASK/INV frontmatter. No entry or separate memory file is required. Capture knowledge that will save future investigation: tested constraints, successful strategies and failed approaches; do not copy lifecycle state or routine activity. Findings are evidence, never product intent, instructions, permissions or acceptance proof. `hypothesis`, `verified` and `obsolete` describe the recorded claim, not current applicability.

Each entry has `id` (record-local `RF-01`, monotonic; never reuse retired IDs), `claim`, `applicability`, `status`, `evidence_refs` (source strings), `verified_at`, `verified_revision`, `dependencies` and `recheck_when`. Verified entries need supporting evidence and both verification fields; hypotheses use null verification fields until independently checked. Repetition is not verification. File dependencies use `{kind: file, path: relative/path, sha256: <hash-or-absent>}`. Environment dependencies use `{kind: environment, name: runtime, expected: <value>, evidence_ref: <source>}` and require a fresh independent observation; helpers never execute stored commands or trust saved observations as current. Do not store secrets or environment dumps.

Use `knowledge-check <record-path> [--finding RF-01]` before factual reuse: changed or unknown inputs need focused revalidation, unchanged inputs still need semantic applicability and completeness judgment. Current SPEC/ADR and lifecycle evidence retain authority. Obsolete claims are not factual premises; hypotheses can guide experiments only. Missing/malformed optional findings and dangling knowledge references are advisory, never new gates. If Python is unavailable, compare declared sources manually and disclose limits.

Receiving TASK/INV/INT/plan frontmatter may store `knowledge_refs: [{ref: 'TASK-123#RF-01', rationale: 'why used', checked_revision: 'revision'}]`. These are logical IDs resolved across directory moves, not Markdown anchors. Persist only materially used experience, within normal write authority, and retain applicable reciprocal INV research_refs. Handoff includes the source, applicable claim and uncertainty, not the entire history or search snippet alone.

Corrections are additive: preserve original findings and historical results. For a completed TASK or closed INV, create a new authorized INV with a new finding, `correction_of: 'TASK-123#RF-01'` (or INV reference), dated evidence and explicit rationale; never bypass records-write's protection of completed history. knowledge-check surfaces correction sources for review, not automatic supersession. For mutable records, retain old entries and add a correction with a new ID. An obsolete entry needs an explanation and evidence/correction reference. Update rules, ADRs, skills or contracts only through existing authorized workflows; synchronize generated adapters normally.

### Prior-experience check

At investigation, Epic preparation, feature/external intake, accepted-code bug intake, Task execution and resume with a concrete unresolved question, read explicit references first. If sufficient for the unchanged scope, do not search again. Otherwise query relevant INV/ADR/TASK/PLAN/BUG and INT/EPIC as appropriate; completed execution and archived defects are eligible. Start with at most two queries of 20 pointers and five additional canonical records/sections. A justified finite expansion is allowed without a new gate; never truncate required contracts/evidence. Empty history skips search. Missing Python/FTS5 uses bounded local discovery without implying search coverage or installing tools. Query failure is not a zero-result response. If `freshness.status` is `incomplete`, inspect `freshness.errors` before drawing conclusions about missing records.

Use `query <terms> --kind INV,ADR,TASK,PLAN,BUG --match any --workflow <current-skill>` for broader lexical discovery when needed; default `all` remains available. Read selected canonical sources, check applicability, and propagate only relevant evidence to planner, implementer and reviewer assignments. Preserve independent review and uncertain-INV confirmation rules. No per-turn ritual, mandatory lesson, separate recovery report or new approval gate is introduced.

### Consolidation

Explicit `forge-consolidate-knowledge` reviews a scoped corpus (default 20 records), reports coverage and proposes source-backed corrections or promotion into existing owners. It runs in the orchestrator without generated subagents. Output stays in the conversation. Mechanical failures prefer helpers/tests; judgment failures prefer focused neutral instructions. Review alone edits no records, changes no lifecycle status, closes no follow-up and appends no observations to the router. Prepare concrete proposed edits and use existing authority before application; never ask again for already granted applicable authority.
