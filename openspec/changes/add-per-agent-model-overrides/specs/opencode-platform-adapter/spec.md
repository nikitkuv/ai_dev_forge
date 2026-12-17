## MODIFIED Requirements

### Requirement: Every neutral subagent has a native OpenCode definition
For every subagent ID declared by the framework manifest, Forge SHALL generate `.opencode/agents/<id>.md` as UTF-8 without BOM. Each definition SHALL begin with valid YAML frontmatter containing the neutral description, `mode: subagent`, a resolved model (the optional per-agent override or the agent's tier default), and permissions that do not exceed the neutral write, network, execution, or spawn policies. The body SHALL contain the same English role contract rendered for the other platforms.

#### Scenario: Read-only reviewer is rendered
- **WHEN** Forge renders the `reviewer` OpenCode agent
- **THEN** the definition denies editing, network access, external-directory access, and nested task invocation while retaining only the local read and command capabilities required by the neutral reviewer contract

#### Scenario: Implementer is rendered
- **WHEN** Forge renders the `implementer` OpenCode agent
- **THEN** the definition allows local editing and required local command execution, denies unassigned network and nested task invocation, and retains the neutral assigned-scope constraints in its body

#### Scenario: Documentation researcher is rendered
- **WHEN** Forge renders the `documentation-researcher` OpenCode agent
- **THEN** the definition denies editing and nested task invocation, permits documentation research tools, and retains the neutral assigned-research and primary-source restrictions

#### Scenario: Agent file has a BOM
- **WHEN** a generated OpenCode agent does not start at byte zero with the first `-` of `---`
- **THEN** adapter validation fails before any enabled adapter output is replaced

#### Scenario: Per-agent override is rendered
- **WHEN** `models.opencode.agents.implementer` sets a provider-qualified model
- **THEN** the implementer definition uses that model and every other OpenCode agent keeps its tier model

### Requirement: OpenCode model tiers are explicit and provider-qualified
An enabled OpenCode platform SHALL have non-empty `strong`, `balanced`, and `fast` model mappings in `.ai/project.yaml`. Every mapping SHALL use OpenCode's `provider/model-id` form and SHALL be selected from local evidence or explicit user input. Optional `models.opencode.agents.<id>` overrides SHALL also be provider-qualified, SHALL name manifest-declared subagent IDs, and SHALL set only `model`; an omitted override leaves the tier mapping in force. Forge SHALL NOT invent a provider or model, silently inherit the orchestrator model for all tiers, install a provider, authenticate an account, or store credentials.

#### Scenario: Model mappings are resolved
- **WHEN** all three OpenCode tiers contain explicit provider-qualified model IDs
- **THEN** every generated OpenCode agent receives the concrete model for its neutral tier unless a valid per-agent override replaces it

#### Scenario: A tier is unresolved or malformed
- **WHEN** OpenCode is enabled and any tier is null, empty, or lacks the provider/model separator
- **THEN** OpenCode adapter generation is blocked with the exact unresolved tier and no adapter set is replaced

#### Scenario: An override is malformed
- **WHEN** an OpenCode override lacks the provider/model separator, names an unknown subagent, or sets a field other than `model`
- **THEN** OpenCode adapter generation is blocked with the exact platform, agent and field and no adapter set is replaced

#### Scenario: OpenCode is disabled during migration
- **WHEN** an existing project explicitly keeps OpenCode disabled
- **THEN** migration preserves that decision, does not require OpenCode model resolution, and does not create Forge-managed OpenCode agents

### Requirement: Cross-platform parity includes OpenCode
Forge validation SHALL compare every manifest-declared Codex, Claude, and enabled OpenCode agent for ID, description, model tier, neutral role body, write/network/spawn boundary, and effective tool permissions. Platform syntax differences SHALL NOT weaken a neutral policy. Root router and portable skill validation SHALL account for their intentional sharing by Codex and OpenCode. The generated `MODELS.md` matrix SHALL match the resolved models and efforts actually rendered into every enabled platform's agent files, including override markers and disabled-platform cells.

#### Scenario: OpenCode permission exceeds the neutral policy
- **WHEN** a generated OpenCode subagent permits editing, network access, external-directory access, or nested task invocation beyond its neutral definition
- **THEN** parity validation fails and reports the agent, permission, and neutral policy mismatch

#### Scenario: All three adapters are equivalent
- **WHEN** every platform-specific representation preserves the same neutral agent contracts and resolved tier mappings
- **THEN** parity validation passes despite TOML, Claude Markdown, and OpenCode Markdown syntax differences

#### Scenario: Matrix agrees with rendered agents
- **WHEN** every enabled platform's agent files are rendered with the same resolver output as `MODELS.md`
- **THEN** each matrix cell equals the model and effort in the corresponding agent file, with overrides marked and disabled platforms shown as disabled