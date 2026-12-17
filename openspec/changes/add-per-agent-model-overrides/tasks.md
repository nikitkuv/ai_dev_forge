# Per-Agent Model Overrides + MODELS.md — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Optional per-subagent model/reasoning overrides for the Codex and OpenCode adapters (tier defaults preserved) plus a generated root `MODELS.md` showing the effective model matrix for every subagent on every platform.

**Architecture:** One resolver in `forge_adapters.py` validates tier mappings + optional `models.<platform>.agents.<id>` overrides and computes effective `{model, effort, override}` per (platform, agent). All three agent templates and the matrix consume that resolver output. `MODELS.md` becomes a managed generated output under the existing preview/apply/lock/collision machinery.

**Tech Stack:** Python 3.11+ (stdlib, PyYAML, Jinja2 — existing pinned deps), Node `node --test` contract suites, OpenSpec.

**Spec:** `openspec/changes/add-per-agent-model-overrides/design.md` (approved 2026-12-17); delta specs in `specs/` of this change.

## Global Constraints

- Effort enum exactly: `low`, `medium`, `high`, `xhigh`, `max`. OpenCode model form regex exactly `[^/\s]+/[^\s]+` (provider/model-id).
- Codex tier defaults stay byte-identical in `templates/project.yaml`: `strong: {model: gpt-6.2-sol, reasoning_effort: high}`, `balanced: {model: gpt-6.1-terra, reasoning_effort: high}`, `fast: {model: gpt-6-luna, reasoning_effort: medium}` (Node regexes: `tests/framework-route-contract.test.mjs:23-25`, `tests/opencode-platform-adapter.test.mjs:27`).
- Router budget: ≤150 lines (`forge_core.py:815`) and ≤9,500 bytes (`tests/test_python_tools.py:56-59`).
- Generated `.claude/agents/*.md` and `.opencode/agents/*.md`: UTF-8 without BOM, `---` at byte zero.
- No silent ignoring: unknown override IDs/fields, empty overrides, `models.claude.agents`, malformed values → `ForgeError` blocking the whole render.
- Claude rendered agent bytes unchanged when no overrides exist; `native_subagents` still forces Claude effort `high`. External role routes (`forge_runtime.py`, manifest `role_execution.routes`) untouched.
- Framework version `4.17.0` in `framework/manifest.yaml` and `templates/project.yaml`; migration is additive notes only (no `config_decisions`).
- English for all generated/control text. No new dependencies.
- Commit messages end with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- Test commands (repo CI form): `python -m unittest discover -s tests -p 'test_*.py' -v` and `node --test tests/*.test.mjs`. Focused Python: `python -m unittest discover -s tests -p 'test_python_tools.py' -k <ClassName> -v`.

## Review Focus

1. Effort-only Codex override (no `model`) — model must come from the tier, not fail or go null → Task 1 test.
2. Disabled OpenCode with null tier models but a well-formed override — render must succeed → Task 1 test.
3. `native_subagents` + a non-high configured Claude tier effort (e.g. fast → medium) — agent file AND matrix must still show `high` (Claude overrides are rejected, so the tier is the only input) → Tasks 2–3 tests.
4. Manually edited `MODELS.md` — preview must report a collision; apply must refuse without approval → Task 3 test.
5. 4.16.0 project without `agents` keys migrating to 4.17.0 — every existing generated agent byte-identical, only `MODELS.md` added, no `--set` decisions required → Task 5 test.

---

### Task 1: Model resolver with override validation

**Files:**
- Modify: `.ai/tools/forge_adapters.py` (move tier validation out of `render()` lines 53-66 into the new resolver; `render()` keeps mode/platform-enabled checks)
- Test: `tests/test_python_tools.py` (new class after the existing adapter tests)

**Interfaces:**
- Produces: `resolve_models(config, identities) -> {platform: {agent_id: {"model": str, "effort": str | None, "override": bool}}}`. `config` is the parsed project.yaml dict; `identities` is `manifest["subagents"]`. Only enabled platforms appear; disabled platforms are absent. `effort` is the unified key (Codex `reasoning_effort`, Claude `effort`; OpenCode `None`). Claude effort is `"high"` when `config["role_execution"]["mode"] == "native_subagents"`, else the resolved tier/override effort. `override` is True iff an `agents` entry exists for that agent on that platform. Raises `ForgeError` on any malformed tier or override.
- Consumes: existing `ForgeError` from `forge_core`.

- [x] **Step 1: Write the failing tests** — class `AdapterModelResolution(Repository)` in `tests/test_python_tools.py`. Helper:

```python
def resolved(self, config):
    manifest = core.load_yaml(self.root, ".ai/framework/manifest.yaml")
    return adapters.resolve_models(config, manifest["subagents"])
```

Tests (each builds on `self.consumer()`, which enables all platforms and sets OpenCode tiers to `example/<tier>`):
- `test_partial_override_inherits_tier_fields`: `config["models"]["codex"]["agents"] = {"tester": {"model": "gpt-6-luna"}}` → `resolved["codex"]["tester"] == {"model": "gpt-6-luna", "effort": "medium", "override": True}` (tester tier is fast). Also `{"tester": {"reasoning_effort": "xhigh"}}` → model `gpt-6-luna`, effort `xhigh`.
- `test_full_override_and_untouched_agents`: reviewer `{model: gpt-6.2-sol, reasoning_effort: xhigh}` → those values, `override True`; implementer entry stays `{"model": "gpt-6.1-terra", "effort": "high", "override": False}`.
- `test_absent_agents_key_preserves_tier_mapping`: no `agents` keys → every entry `override False`, values equal tier mappings; OpenCode entries have `effort None`.
- `test_unknown_override_id_fails`: `{"no-such-agent": {"model": "gpt-6-luna"}}` → `ForgeError` naming platform and ID.
- `test_empty_or_unknown_field_override_fails`: `{}` and `{"effort": "high"}` for codex tester, `{"reasoning_effort": "high"}` for opencode implementer → `ForgeError`.
- `test_claude_agents_key_fails`: `config["models"]["claude"]["agents"] = {}` → `ForgeError` (presence alone, even empty).
- `test_codex_override_effort_enum`: `"minimal"` → `ForgeError`; each of low/medium/high/xhigh/max accepted.
- `test_opencode_override_requires_provider_form`: `{"implementer": {"model": "opus"}}` → `ForgeError`; `{"implementer": {"model": "anthropic/claude-opus-4-6"}}` → resolved with `effort None`.
- `test_disabled_opencode_override_shape_validated_without_tier_resolution`: `self.consumer(opencode=False)`, OpenCode tiers stay null, add well-formed opencode override → no error, `"opencode" not in resolved`; malformed override (unknown ID) still raises.
- `test_claude_native_mode_forces_high_effort`: consumer default mode is `native_subagents` → every claude entry effort `"high"`; set mode `claude_with_codex` and a claude tier effort `medium` → resolved effort `medium`.

- [x] **Step 2: Run to verify failure** — `python -m unittest discover -s tests -p 'test_python_tools.py' -k AdapterModelResolution -v` → FAIL/ERROR (`resolve_models` missing).
- [x] **Step 3: Implement `resolve_models`** in `forge_adapters.py` with the exact signature above. Move the existing tier loop (current `render()` lines 53-66) into it unchanged in behavior; then validate optional `agents` mappings per platform (claude presence → error; codex/opencode: dict shape, keys ⊆ identities, non-empty entries, allowed fields `{model, reasoning_effort}` / `{model}`, same model charset checks, effort enum, OpenCode provider regex), and merge override fields over the normalized tier mapping. Disabled platforms: shape-validate `agents` if present, skip tier resolution, omit from result.
- [x] **Step 4: Run to verify pass** — same command → OK; then `python -m unittest discover -s tests -p 'test_python_tools.py' -v` → OK (existing render tests still pass; `render()` still has its own tier validation until Task 2).
- [x] **Step 5: Commit** — `git add .ai/tools/forge_adapters.py tests/test_python_tools.py && git commit -m "Add per-agent model override resolver with tier inheritance"` (+ attribution trailer).

### Task 2: Wire render and templates through the resolver

**Files:**
- Modify: `.ai/tools/forge_adapters.py` (`render()`: replace inline tier validation with `resolved = resolve_models(config, manifest["subagents"])`; pass `resolved=resolved` into every agent template render)
- Modify: `.ai/templates/adapters/codex/agent.toml:3-4`, `.ai/templates/adapters/opencode/agent.md:4`, `.ai/templates/adapters/claude/agent.md:4-5`
- Test: `tests/test_python_tools.py` (extend `AdapterModelResolution` or add render tests), `tests/opencode-platform-adapter.test.mjs:52`

**Interfaces:**
- Consumes: `resolve_models` from Task 1.
- Produces: Jinja context key `resolved` available in all three agent templates; rendered outputs unchanged when no overrides exist.

- [x] **Step 1: Write failing tests** — Python: `test_rendered_agents_use_overrides`: consumer + codex reviewer override `{model: gpt-6.2-sol, reasoning_effort: xhigh}` + opencode implementer override `{model: anthropic/claude-opus-4-6}`; `outputs, _ = adapters.render(self.root / ".ai", self.root)`; `tomllib.loads(outputs[".codex/agents/reviewer.toml"].decode())` has those values; opencode implementer frontmatter `model:` line contains the override; `.codex/agents/implementer.toml` keeps tier values. `test_claude_render_preserves_tier_behavior`: render with no overrides; every `.claude/agents/*.md` contains `effort: "high"` (native mode) and tier models; with mode `claude_with_codex`, efforts equal configured tier efforts. Node: update `tests/opencode-platform-adapter.test.mjs:52` to `assert.match(template, /resolved\.opencode\[agent\.id\]\.model/);`.
- [x] **Step 2: Run to verify failure** — focused Python class run → new render test FAIL; `node --test tests/opencode-platform-adapter.test.mjs` → FAIL on the updated assertion.
- [x] **Step 3: Implement** — template lines exactly:
  - codex: `model = {{ resolved.codex[agent.id].model | tojson }}` / `model_reasoning_effort = {{ resolved.codex[agent.id].effort | tojson }}`
  - opencode: `model: {{ resolved.opencode[agent.id].model | tojson }}`
  - claude: `model: {{ resolved.claude[agent.id].model | tojson }}` / `effort: {{ resolved.claude[agent.id].effort | tojson }}` (native-high rule now lives in the resolver; output bytes must stay identical).
  In `render()`, delete the moved tier-validation loop, call the resolver after platform checks, add `resolved=resolved` to the template `.render(...)` call.
- [x] **Step 4: Run to verify pass** — focused Python run, `node --test tests/opencode-platform-adapter.test.mjs`, then full `node --test tests/*.test.mjs` → all pass (fix any other stale template-lookup assertions the same way).
- [x] **Step 5: Commit** — `git commit -m "Render adapter agents from resolved per-agent models"` (+ trailer).

### Task 3: Generated MODELS.md matrix

**Files:**
- Modify: `.ai/tools/forge_adapters.py` (new `render_matrix`; `render()` emits `outputs["MODELS.md"]`), `.ai/framework/manifest.yaml` (`ownership.generated_adapter_outputs`: add `- MODELS.md` after `- CLAUDE.md`)
- Test: `tests/test_python_tools.py`

**Interfaces:**
- Consumes: `resolve_models` output; `config["platforms"]`; `tiers` — `{agent_id: model_tier}` collected in manifest order during the existing agent loop.
- Produces: `render_matrix(resolved, platforms, tiers) -> str` (Markdown, trailing newline). Fixed header copy:

```markdown
# Subagent model matrix

Generated from `.ai/project.yaml` by adapter sync — do not edit.
`*` marks a per-agent override; unmarked values come from the agent's tier default.

| Agent | Tier | Codex | Claude | OpenCode |
| --- | --- | --- | --- | --- |
```

Rows in `tiers` insertion order. Cells: Codex/Claude `"<model> / <effort>"`, OpenCode `"<model>"`; append `*` when `override` is True; platform absent from `resolved` (disabled) → `disabled`.

- [x] **Step 1: Write failing tests** —
  - `test_matrix_lists_every_subagent_and_platform`: consumer render → `MODELS.md` in outputs; one row per manifest subagent (11); reviewer row contains `gpt-6.2-sol / high`, `opus / high`, `example/strong`.
  - `test_matrix_marks_overrides_and_disabled_platforms`: codex tester override + opencode implementer override → tester Codex cell ends `*`, implementer OpenCode cell ends `*`, unmarked cells have no `*`; `self.consumer(opencode=False)` → every OpenCode cell `disabled`.
  - `test_matrix_claude_effort_follows_native_mode`: native mode with claude fast effort changed to `medium` → fast-tier Claude cells still `/ high`; mode `claude_with_codex` with the same config → fast-tier Claude cells `/ medium`.
  - `test_matrix_collision_requires_approval`: apply once; `self.write("MODELS.md", "manual edit\n")`; `adapters.preview(self.root)[0]["collisions"]` contains `"MODELS.md"`; `adapters.apply(root, token)` raises `ForgeError`; apply with `approved_collisions=["MODELS.md"]` succeeds.
  - `test_lock_and_preview_cover_matrix`: after apply, `.ai/framework.lock` `python_adapter_state.outputs` contains `"MODELS.md"`; immediate re-preview `changes == []`.
- [x] **Step 2: Run to verify failure** — focused run → FAIL (`MODELS.md` missing).
- [x] **Step 3: Implement** `render_matrix` with the exact copy/format above; in `render()` collect `tiers[identity] = agent["model_tier"]` in the agent loop and set `outputs["MODELS.md"] = render_matrix(resolved, platforms, tiers).encode()`; add the manifest entry.
- [x] **Step 4: Run to verify pass** — focused run + full `python -m unittest discover -s tests -p 'test_python_tools.py' -v` → OK.
- [x] **Step 5: Commit** — `git commit -m "Generate MODELS.md effective subagent model matrix"` (+ trailer).

### Task 4: Configuration template, contracts, docs, router

**Files:**
- Modify: `.ai/templates/project.yaml` (commented `agents` examples under codex and opencode; tier lines byte-identical), `.ai/framework/contracts.yaml` (invariants list containing `delivery_track_is_independent_from_model_tier_and_risk_level`, ~line 645), `.ai/04-create-platform-adapters.md`, `.ai/templates/adapters/codex/AGENTS.md`, `.ai/tools/USAGE.md`
- Test: `tests/opencode-platform-adapter.test.mjs`, `tests/framework-route-contract.test.mjs`, `tests/test_python_tools.py`

**Interfaces:**
- Consumes: resolver semantics from Tasks 1-3 (documented behavior must match: per-field inheritance, claude rejection, disabled-platform shape validation, matrix markers).

- [x] **Step 1: Write failing doc/contract assertions** — Node: in `opencode-platform-adapter.test.mjs` assert the 04 doc matches `/agents\.<id>|agents:` override documentation and `/MODELS\.md/`; in `framework-route-contract.test.mjs` assert contracts contain `per_agent_model_overrides_are_optional_and_inherit_tier_fields` and `models_matrix_matches_rendered_adapters`, and the router template matches `/MODELS\.md/`. Python (in `CoreTests`): `test_project_template_documents_optional_agents`: parsed template has no `agents` key under any platform (comments only) and raw text contains `# agents:`.
- [x] **Step 2: Run to verify failure** — `node --test tests/opencode-platform-adapter.test.mjs tests/framework-route-contract.test.mjs` → FAIL; focused Python → FAIL.
- [x] **Step 3: Implement edits** —
  - `templates/project.yaml`: under codex tiers add commented example `# agents:` / `#   reviewer: {model: gpt-6.2-sol, reasoning_effort: xhigh}` with a one-line inheritance note; under opencode `# agents:` / `#   implementer: {model: provider/model-id}`. Do not touch tier lines.
  - `contracts.yaml`: append the two invariant lines named above to that invariants list.
  - `04-create-platform-adapters.md`: document `agents` shape, per-field inheritance, claude rejection, validation errors, disabled-platform rule; codex/opencode render bullets say "resolved model (override or tier)"; validation checklist adds MODELS.md parity/collision checks.
  - Router `AGENTS.md`: extend the "Resolve model tiers from `.ai/project.yaml`…" sentence to mention optional per-agent overrides and `MODELS.md`; keep ≤150 lines and ≤9,500 bytes.
  - `USAGE.md` adapter section: one sentence — sync also generates `MODELS.md`, derived and collision-protected.
- [x] **Step 4: Run to verify pass** — both Node files + focused Python + `python -m unittest discover -s tests -p 'test_python_tools.py' -k CoreTests -v` (router byte budget) → pass.
- [x] **Step 5: Commit** — `git commit -m "Document per-agent model overrides and the model matrix"` (+ trailer).

### Task 5: Version 4.17.0 and additive migration

**Files:**
- Modify: `.ai/framework/manifest.yaml:3` (`version: 4.17.0`), `.ai/templates/project.yaml:4` (`version: 4.17.0`), `.ai/framework/migrations.yaml` (append `"4.17.0"` notes), `MIGRATION.md`, `CHANGELOG.md`
- Test: `tests/test_forge_migrate.py`

**Interfaces:**
- Consumes: everything from Tasks 1-4 (migration renders adapters through the same `render()`).

- [x] **Step 1: Write the failing migration test** — `test_migration_4_17_adds_matrix_without_decisions`, following the existing staged-bundle fixture pattern in `tests/test_forge_migrate.py` (the test asserting `"AGENTS.md" in changed` near line 292): start from a 4.16.0 consumer with no `agents` keys; stage the current bundle; preview → `passed`, no blocking findings, no required `--set`; apply → every previously generated agent file byte-identical to its pre-migration content, `MODELS.md` exists, config contains no `agents` keys.
- [x] **Step 2: Run to verify failure** — `python -m unittest discover -s tests -p 'test_forge_migrate.py' -k test_migration_4_17 -v` → FAIL (version mismatch).
- [x] **Step 3: Implement** — bump both version fields; `migrations.yaml` entry:

```yaml
  "4.17.0":
    notes:
      - Optional per-agent model overrides for Codex and OpenCode resolve before tier defaults; absent agents keys preserve existing mappings and behavior.
      - Adapter sync and migration now generate MODELS.md, the effective subagent model matrix; it is derived output with the usual collision protection.
```

  Add matching `MIGRATION.md` 4.17.0 section and `CHANGELOG.md` entry (follow existing entry style).
- [x] **Step 4: Run to verify pass** — focused migration test, then full `python -m unittest discover -s tests -p 'test_forge_migrate.py' -v` → OK.
- [x] **Step 5: Commit** — `git commit -m "Release Forge 4.17.0 with per-agent model overrides"` (+ trailer).

### Task 6: Full verification and change validation

**Files:**
- Modify: `openspec/changes/add-per-agent-model-overrides/tasks.md` (check off boxes, add Verification evidence section)

- [x] **Step 1: Full Python suite** — `python -m unittest discover -s tests -p 'test_*.py' -v` → all pass (record counts; OS symlink skip allowed).
- [x] **Step 2: Full Node suite** — `node --test tests/*.test.mjs` → all pass (record count).
- [x] **Step 3: OpenSpec validation** — `openspec validate add-per-agent-model-overrides --strict` → valid.
- [x] **Step 4: Record evidence** — fill tasks.md checkboxes and a `## Verification evidence` section with the exact counts/outputs; commit (`git commit -m "Record verification evidence for per-agent model overrides"` + trailer).

## Verification evidence

- Full Python suite: `python -m unittest discover -s tests -p 'test_*.py'` — 218 tests, OK (skipped=1, OS symlink permission), 190.8s. Baseline before the change: 199 tests.
- Full Node suite: `node --test tests/*.test.mjs` — 108 tests, 108 pass, 0 fail. Baseline before the change: 106 tests.
- `openspec validate add-per-agent-model-overrides --strict` — valid.
- `python .ai/tools/forge.py validate` — passed: true, no errors, no advisory findings.
- Migration fixture: 4.16.0 consumer without `agents` keys migrates to 4.17.0 with no blocking findings and no `--set` decisions; every generated agent file byte-identical; `MODELS.md` added (test_migration_4_17_adds_matrix_without_decisions).
- Scope addition approved by user mid-execution: `scenarios/` retired; scenario paths removed from three Node contract tests, all remaining doc assertions kept green (commit 31ea917).
- Rulings recorded in the execution ledger: resolver second parameter is a `{id: model_tier}` mapping (brief's ID list could not carry tiers); Claude template consumes the resolver with byte-identical output; MIGRATION.md stays version-free per its contract test, version notes live in migrations.yaml/CHANGELOG.md.