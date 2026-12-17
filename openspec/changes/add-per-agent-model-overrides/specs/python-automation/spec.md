## MODIFIED Requirements

### Requirement: Adapter changes are previewed and recoverable

The renderer SHALL validate enabled model mappings and optional per-agent
model overrides, resolve each subagent's effective model through one shared
resolver consumed by every agent template and the generated `MODELS.md`
matrix, validate rendered YAML/TOML, preserve neutral instructions, copy skill
resources, preserve unlisted files and bind the preview token to inputs,
existing outputs, candidate outputs and lock. `MODELS.md` SHALL be a managed
generated output under the same collision, lock and recovery rules as the
router and agent files. Same-ID collisions require explicit authorization.
Apply SHALL reject stale previews, keep backup journals, update the lock last
and roll back caught failures. Crash recovery SHALL refuse subsequent user
edits. Retired outputs SHALL be preserved for reviewed migration.

#### Scenario: Concurrent edit
- **WHEN** a managed file changes after preview
- **THEN** apply fails before replacing it and the user edit is preserved.

#### Scenario: Override changes flow through preview and lock
- **WHEN** a per-agent override is added or changed in `.ai/project.yaml`
- **THEN** preview reports the affected agent files and `MODELS.md` as changes bound to the preview token, and apply records their hashes in the lock