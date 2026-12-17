# Design: per-agent model overrides + resolved model matrix

## Intent

Today a subagent's concrete model is chosen only through its fixed neutral
`model_tier` (strong/balanced/fast) mapped per platform in `.ai/project.yaml`.
Projects cannot give one specific subagent a different model without changing
the whole tier. The user wants to keep the tier system as the default while
allowing an arbitrary model (and, for Codex, reasoning effort) per subagent in
the Codex and OpenCode adapters — and wants one file that always shows the
effective model/effort of every subagent on every platform at a glance.

## Goals

- Optional per-agent overrides in project-owned `.ai/project.yaml` for Codex
  (model and/or reasoning_effort) and OpenCode (model only).
- Tier mappings remain the default; resolution is per-field: override → tier.
- A generated, human-readable matrix file showing the resolved model/effort
  for every declared subagent on every platform, regenerated with adapters.
- Validation parity with existing tier rules (effort enum, provider-qualified
  OpenCode models, no unresolved values for enabled platforms).

## Non-goals / anti-goals

- Claude adapter behavior is unchanged (tier mapping only, native_subagents
  high-effort override stays as is).
- External role-execution routes (`claude_with_codex` pinned model,
  `codex_with_claude` → `models.claude.strong`) are unchanged.
- Neutral agent contracts keep their fixed `model_tier`; overrides never
  change tier assignment, delivery tracks, or any lifecycle semantics.
- No per-agent reasoning effort for OpenCode (its agent frontmatter carries
  only `model` today); adding one would be a separate change.
- The matrix is derived output, never hand-edited and never canonical.

## Approaches considered

1. **Per-agent overrides in `project.yaml` (chosen).** Optional
   `models.<platform>.agents.<agent-id>` mappings; generator resolves
   override → tier per field. Project-owned, no framework-contract changes,
   fits existing validation/render/lock machinery.
2. Per-agent tier reassignment (`agent_tiers: {reviewer: fast}`). Rejected:
   selects only among the three tier models, not "any model".
3. Editing `model_tier`/model in neutral `.ai/framework/agents/*.yaml`.
   Rejected: framework-owned, breaks cross-platform parity and ownership.

## Design

### Configuration (`.ai/templates/project.yaml`, schema_version unchanged)

```yaml
models:
  codex:
    strong: {model: gpt-6.2-sol, reasoning_effort: high}
    balanced: {model: gpt-6.1-terra, reasoning_effort: high}
    fast: {model: gpt-6-luna, reasoning_effort: medium}
    agents:                      # optional; absent = current behavior
      reviewer: {model: gpt-6.2-sol, reasoning_effort: xhigh}
      tester: {model: gpt-6-luna}            # effort inherits from tier
  opencode:
    strong: {model: null}
    balanced: {model: null}
    fast: {model: null}
    agents:
      implementer: {model: anthropic/claude-opus-4-6}
```

- `models.claude.agents` is not supported; its presence is a validation error
  (explicit, not silently ignored).
- Override keys must be declared subagent IDs from the manifest; unknown IDs
  are a validation error.
- Codex override fields: `model` (non-empty string, same charset rules) and
  `reasoning_effort` (low/medium/high/xhigh/max). Each optional; missing
  fields inherit from the agent's tier mapping. An override must not be an
  empty mapping.
- OpenCode override: `model` only, provider-qualified `provider/model-id`.
- Overrides for a disabled platform are validated for shape but do not block
  rendering on unresolved tier defaults (same rule as today's tier maps).

### Resolution and rendering (`forge_adapters.py`, templates)

- One resolver computes the effective `{model, effort}` per (platform, agent):
  tier mapping merged with the optional override. Both agent templates and
  the matrix consume this resolver output — no duplicated lookup logic.
- `templates/adapters/codex/agent.toml` and
  `templates/adapters/opencode/agent.md` render resolved values instead of
  `models.<platform>[agent.model_tier]` directly. Claude template unchanged.
- All existing render guarantees stay: instruction parity, frontmatter
  checks, preview/apply tokens, collision protection, lock fingerprints
  (project.yaml is already a fingerprinted render input).

### Matrix file: root `MODELS.md` (my call)

- New generated adapter output, registered in
  `manifest.yaml:ownership.generated_adapter_outputs`; same regeneration and
  manual-edit collision policy as AGENTS.md. Root placement keeps it one open
  away from AGENTS.md; English (framework language).
- One row per declared subagent, one column group per platform; disabled
  platforms shown as `disabled`. Cells show `model` plus effort for
  Codex/Claude; an override-sourced value is marked (e.g. `*` with a legend).
- Sketch:

  ```markdown
  # Subagent model matrix
  Generated from .ai/project.yaml by adapter sync — do not edit.
  `*` = per-agent override; otherwise the agent's tier default.

  | Agent | Tier | Codex | Claude | OpenCode |
  |---|---|---|---|---|
  | reviewer | strong | gpt-6.2-sol / xhigh* | opus / high | anthropic/claude-opus-4-6 |
  | tester | fast | gpt-6-luna / medium* | haiku / high | disabled |
  ```

- Claude cells reflect the effective effort including the
  `native_subagents` high-effort rule, so the matrix matches what is actually
  rendered into `.claude/agents/`.
- Role-execution routes are out of scope for the matrix (subagents only).

### Docs, contracts, tests, version

- `04-create-platform-adapters.md`: document `agents` overrides, resolution
  order, validation rules, and MODELS.md generation/parity checks.
- `contracts.yaml`: `model_tiers` enum unchanged; add override/matrix
  invariants where the contract file already states model-mapping rules.
- Router template (`AGENTS.md`): one line noting per-agent overrides resolve
  from project.yaml (keep ≤150-line budget).
- Tests: extend adapter/route contract tests (override resolution, per-field
  inheritance, unknown-ID and claude-agents errors, opencode provider form,
  matrix content/parity, lock/preview behavior with overrides).
- Version 4.16.0 → 4.17.0; `migrations.yaml` entry with notes (optional
  feature, no config decisions required — absent `agents` keys preserve
  behavior); MIGRATION.md / CHANGELOG.md updates.

## Left to the builder

- Exact resolver placement/signature inside `forge_adapters.py` and how the
  resolved structure is passed to Jinja (context key naming).
- Exact matrix wording/legend and test file organization, consistent with
  existing contract-test style.