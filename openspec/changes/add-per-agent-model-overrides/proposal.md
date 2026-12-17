# Proposal: per-agent model overrides + resolved model matrix

## Why

A subagent's concrete model is currently selected only through its fixed
neutral `model_tier` mapped per platform in `.ai/project.yaml`. Giving one
subagent a different model requires changing the whole tier for every agent
that shares it. Projects want arbitrary per-subagent models in the Codex and
OpenCode adapters while keeping strong/balanced/fast as the default, and one
file that always shows the effective model and reasoning effort of every
subagent on every platform at a glance.

## What Changes

- Add optional `models.codex.agents.<id>` (`model` and/or `reasoning_effort`)
  and `models.opencode.agents.<id>` (`model` only) overrides to project-owned
  configuration; missing fields inherit from the agent's tier mapping.
- Keep tier mappings, neutral `model_tier` assignments, the Claude adapter
  behavior, and external role-execution routes unchanged. `models.claude.agents`
  is rejected explicitly.
- Resolve effective models through one resolver consumed by all agent
  templates and the new matrix; validate unknown IDs, empty/unknown-field
  overrides, effort enums and provider-qualified OpenCode models.
- Generate root `MODELS.md`: one row per declared subagent, one column per
  platform, override markers, disabled-platform markers, Claude effective
  effort including the `native_subagents` high rule. Registered as a managed
  generated output with the existing collision/lock/preview machinery.
- Update adapter documentation, contracts invariants, router pointer, tools
  usage, project template comments; bump framework to 4.17.0 with an additive
  migration entry (no config decisions; absent `agents` keys preserve
  behavior).

## Capabilities

### New Capabilities

- `per-agent-model-overrides`: Optional project-owned per-subagent model and
  reasoning overrides for Codex and OpenCode, per-field tier inheritance,
  explicit validation, and the generated effective-model matrix `MODELS.md`.

### Modified Capabilities

- `python-automation`: Adapter rendering validates overrides and emits
  `MODELS.md` within the existing preview/apply/lock/recovery guarantees.
- `opencode-platform-adapter`: OpenCode agent definitions render the resolved
  model (override or tier default); tier requirements extend to overrides;
  cross-platform parity includes the matrix.

## Impact

- `.ai/tools/forge_adapters.py` (resolver, render, matrix), adapter templates
  (`codex/agent.toml`, `opencode/agent.md`, `claude/agent.md` — Claude output
  byte-identical), `framework/manifest.yaml` (generated outputs, version),
  `framework/contracts.yaml` (invariants), `framework/migrations.yaml`,
  `templates/project.yaml` (commented examples, version).
- Docs: `04-create-platform-adapters.md`, router `AGENTS.md` (one line, within
  the 150-line/9,500-byte budget), `tools/USAGE.md`, `MIGRATION.md`,
  `CHANGELOG.md`.
- Tests: Python adapter/migration suites and Node adapter/route contract
  suites. No new dependencies, no lifecycle gates, no canonical-record
  changes; consumer projects without `agents` keys behave exactly as before
  except for the additional generated `MODELS.md`.