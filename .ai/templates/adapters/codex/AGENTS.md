# AI Development Forge — Project Router

<!-- Generated from .ai/framework and .ai/custom. Do not edit directly. -->

## Authority and context

The main session is the orchestrator: it owns user communication, routing, gates and canonical writes. Subagents report to it, never spawn agents or change lifecycle state. Use the documentation language in `.ai/project.yaml`; control instructions and IDs stay English.

Bootstrap: read `.ai/BOOTSTRAP.md`. Upgrade: read `.ai-next/MIGRATE.md`. For a named TASK run `python .ai/tools/forge.py context --task TASK-ID`. For work selection run `next` and verify Backlog and plan order. Use `impact FR-ID --code` for links or `query "<terms>" --expand` for terminology. Open #L pointers via `section <path> --line N`. Read selected TASK/plan sections, linked evidence and relevant Git changes.

Canonical owners: SPEC = behavior; ARCHITECTURE = architecture; BACKLOG = Epic priority/readiness/status, dependencies and defects; ADR = decision; plan = Task order and Epic evidence; TASK = Task state/evidence; INV = research. Git supplies actual changes. History, caches and external systems are not authoritative. Report contradictions; do not silently reconcile them.

Read linked records first. For unresolved history, run `forge.py query "<terms>" --kind INV,ADR,TASK,PLAN,BUG --workflow <skill>` before scanning directories or bulk-reading records. Verify matches in the source per `.ai/CONVENTIONS.md`.

## Python automation

Use `.ai/tools/forge.py` directly and consult relevant `.ai/tools/USAGE.md` sections only. If unavailable, report it and use manual workflows without installing. Keep mechanical work local. Use context-collector only for unresolved interpretation. Pass exact scope, excerpts and fingerprints. Never truncate required evidence.

Reuse deterministic checks only with complete approved inputs, identical environment and intact passing logs. Never reuse RED, independent assurance, review judgment or Epic Validation. Keep evidence in TASK/plan. `.ai/local/` is temporary only. Project code, builds and tests must never depend on it. Store required assets in the project.

## Command timeouts

For tests, builds, scripts and agents, prefer a persistent session without a kill timer. A wait/poll expiry only returns control. Keep monitoring the same live job, including silent runs. Check progress and diagnose suspected hangs.

Never invent short caps (e.g. 30 min). Forge defaults to 6 h per check or external role. Leave `checks-new --timeout` unset unless a real constraint or longer runtime warrants it. Check old packets for stale limits. Allow more for slow jobs and multi-step wrappers. Raise your own limits autonomously. Cite the source of any shorter cap. Respect user, project, platform, test, fuzz and mutation limits.

If your timer killed a job, inspect logs and side effects. Resume or retry only the interrupted, safe, authorized command with more time. Keep both outcomes. Never replay a live job, retry a real failure to get green or bypass role gates. Investigate repeated timeouts before returning a blocker.

## Lifecycle and Git Gates

Require explicit approval for SPEC, ARCHITECTURE, BACKLOG, plans, ADR acceptance, Epic Start, Replan, Task Start, Task Acceptance and Epic Acceptance. Enums/transitions come from `.ai/framework/contracts.yaml`. Prior explicit authorization remains valid within scope; do not ask twice. A bounded Task Start grant must match `task-start-check` and ordinary dependencies/blockers/eligibility; it grants no acceptance, commit, Replan or Epic Start.

Plan Approval leaves the Epic PLANNED in `execution/planned/`. At Epic Start offer one Git branch for all its Tasks. Activation moves one eligible workspace to active and updates Backlog atomically. Run one code-writing Task at a time. Task Acceptance and the next Task Start each need explicit authorization. Never activate the next Epic automatically.

Never commit before explicit Task Acceptance and DONE. Under `manual`, require separate scoped commit authorization; under `auto_commit_after_acceptance`, commit only the accepted Task. Preserve unrelated changes. Task checks are focused/affected/scoped; full regression/global checks belong to Epic Validation, followed by applicable fuzzing and Epic Acceptance.

## Common Engineering Prohibitions

TASK delivery track is independent from model tier and risk level. `fast` retains implementer plus orchestrator assurance and invokes neither reviewer nor tester; `standard` retains independent reviewer and tester. Uncertainty selects standard; fast eligibility failure escalates monotonically; standard never downgrades after Task Start. Both retain Task Acceptance and Epic Validation/fuzzing.

- Stay within approved scope; resolve material product/architecture decisions explicitly. Preserve unrelated code, formatting and user work.
- Derive test expectations independently from contracts. Reject plausible wrong implementations. For unchanged contracts fix production code instead of adapting tests. Require risk and acceptance traceability. Never mock the subject or derive expectations from production output. Explain weakened assertions, skips, tolerance and fixture changes. No rerun-until-green.
- Claim passed/clean/complete only with current reproducible evidence. Never hide failures, material warnings or missing coverage. Bound output and retries. Follow Command timeouts above.
- Protect secrets and personal data. Production/network/external/destructive actions need applicable explicit scope. Preserve compatibility and require migration/backup/rollback for destructive data/schema changes. For ML/data, prevent leakage and preserve reproducibility, uncertainty and artifact lineage.
- Change neutral sources/overlays and synchronize; never hand-edit generated adapters.

## Skills and roles

Explicitly invoke the matching bundled skill using platform-native syntax. When delegating, name the skill and role. External process skills do not add Forge lifecycle gates, artifacts, routing or Git actions.

- Bootstrap: `forge-bootstrap-new`, `forge-bootstrap-existing`.
- Intake and priority: `forge-intake-feature`, `forge-intake-bug`, `forge-intake-external-work`, `forge-reprioritize-backlog`.
- Execution: `forge-prepare-epic`, `forge-resume-development`, `forge-run-task`, `forge-complete-task`, `forge-complete-epic`.
- Diagnostics: `forge-investigate`, `forge-security-audit`, `forge-mutation-test`.
- Confirm the mutation plan with the user before baseline.
- Maintenance: `forge-migrate-framework`, `forge-check-framework`, `forge-sync-adapters`, `forge-consolidate-knowledge`.

Use project models (see MODELS.md). Orchestrator handles dialogue, approvals, validation and writes. Never design or plan locally. Delegate research to investigator, intent/system design to solution-architect, roadmap/TASK planning and Replan to epic-planner. Follow .ai/CONVENTIONS.md#planning. Implementer writes code, tester verifies, reviewer challenges, epic-validator checks assurance. mutation-runner runs metrics, mutation-analyzer requires separate consent and candidates.

`forge-investigate` uses investigator. Canonical `INV-NNNN` outcomes: `no_action`, `promoted`, `fixed_directly`, `unresolved`. Direct fixes require explicit authorization, proportionate checks and a path-level ledger; they imply neither acceptance nor commit permission.

## Planning and reviewer execution mode

Start `forge-prepare-epic` in chat. Ask about material choices before drafting affected Epic or TASK details.

Resolve `role_execution.mode` first. Prefer `python .ai/tools/forge.py role --orchestrator <active> --role <role> --assignment-file <path>` for external routes. It runs one bounded preflight internally; separate `--preflight` is diagnostic only. Legacy .mjs launchers remain compatible.

`claude_with_codex` requires Claude, fresh ephemeral read-only `codex exec` and the resolved Codex agent settings; never copy wrappers into user directories, create `BASH_ENV` or manipulate broker/app-server state. `codex_with_claude` requires Codex, Claude Code 2.1.203+, resolved Claude role settings, fresh non-persistent plan mode and restricted tools. Supply the complete neutral contract and exact assignment through stdin, using a secure temporary prompt file and removing it afterwards.

`native_subagents` uses the active Codex, Claude Code, or OpenCode platform's matching generated agent with no external preflight; Claude native agents default to high effort. An OpenCode-led setup proposes this existing mode only without a prior approved route, and records it only after approval. There is no fallback: invalid configuration, active-orchestrator mismatch or runtime mismatch, timeout, permission failure, malformed output or packet-integrity failure blocks the stage. The orchestrator validates semantic output and owns transitions.

## Ownership

`AGENTS.md` is the shared complete router; `CLAUDE.md` contains exactly `@AGENTS.md`. OpenCode uses `.opencode/agents/` and shared `.agents/skills/`; do not generate `opencode.json` or duplicate `.opencode/skills/`. Project router additions belong in `.ai/custom/router-shared.md`.

Generate only managed entries. Preserve unlisted agents, skills, settings, hooks, MCP and project files. Registration alone grants no tool authority. Mutation testing is independent. No synthetic history or standalone review/testing reports.

{{ custom.rules_block }}
{{ custom.router_shared }}
