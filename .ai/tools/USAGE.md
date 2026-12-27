# Local Python automation

Use the helper without reading its source. Read only the section relevant to the operation. Project paths are relative to `--root` (default current directory). Only explicit `role` and `autonomy run` commands call models. Interactive helpers never infer approval. Live delivery requires a separately reviewed policy and records delegated decisions.

## Autonomous delivery

The foreground runner handles a single Epic, an ordered batch or a continuous Backlog queue. Bootstrap
remains interactive. Run only on a trusted development machine or in a restricted environment with trusted
projects, harnesses and checks. Each invocation gets a separate local Git clone with no origin. The clone
separates working files but cannot isolate credentials, network access or other files accessible to the OS
account. The dispatcher checks the visible diff after each role. Ignored build files are outside that audit.
No automatic commit, push or merge. Changes, journal and completed records stay in the reported checkout.

Create a trusted YAML file outside the repository. Provide an actual decision reference, future UTC deadline,
available provider, exact editable paths, commands for every unfinished TASK and three sets of Epic checks.
Use executable argv arrays. Check commands run as your OS account. Do not include secrets. Edit this example
to match the approved plan, including independent acceptance scenarios and reproducible fuzzing.

```yaml
provider: codex
decision_ref: decision-007
expires_at: "2027-01-03T08:00:00Z"
max_sessions: 30
timeout_seconds: 3600
epics:
  EPIC-007:
    tasks:
      TASK-041:
        production: [src/export.py]
        supporting: [tests/test_export.py]
        checks: [[python, -m, pytest, tests/test_export.py]]
    validation: [[python, -m, pytest], [python, -m, ruff, check, .]]
    fuzzing: [[python, scripts/fuzz_export.py, "--seed", "12"]]
    acceptance: [[python, scripts/check_export_scenarios.py]]
    # Optional permission for one extra Task within the same scope and checks:
    # remediation_from: TASK-041
```

```sh
python .ai/tools/forge.py autonomy preview --policy ../delivery.yaml
python .ai/tools/forge.py autonomy run --policy ../delivery.yaml --bootstrap-confirmed --preview PREVIEW_TOKEN
```

Inspect the *live* preview before running. It binds the source snapshot, selected roles and commands, Epic
order, scope and grants. Use the same policy file for both commands. Review the list of untracked files too.
Tracked files and nonignored untracked changes are copied, excluding disposable Forge files. The clone uses
the working version of staged files and its own index. Ignored local configuration and virtual environments
are not copied. Prepare dependencies in the launching environment. Linked files, submodules, unresolved
conflicts and detached HEADs are unsupported. Use a short local state directory on Windows.

The dispatcher starts a new CLI process per role using `codex exec`, `claude -p` or `opencode run`.
The explicit live policy delegates direct role sessions in place of native nesting. Model tiers and approved
cross-provider routes come from the project. Each client must already be on PATH, authenticated and able
to run noninteractively. There is no automatic fallback or installation. A reported provider limit stops
the whole run. A failed gate without extra repair scope records the proposed correction and stops.
The optional repair inherits a single task's exact paths and checks after an independent scope assessment.
The original accepted task is retained. A second failed Epic check stops for a decision.

From another terminal in the **source project** use `autonomy status`, `autonomy history RUN_ID`,
`autonomy pause RUN_ID`, `autonomy resume RUN_ID` or `autonomy stop RUN_ID` with the same CLI prefix.
Pause waits for a checkpoint. Stop requests cancellation. Use `--after stage`, `--after task` or
`--after epic` for a deferred stop. Keep the foreground process alive while paused. Wait for
`state: stopped` before taking over at `observation.checkout`. Use the usual interactive resume workflow
there. The original repository has not received the clone's changes. Inspect the diff before integrating.

Use `autonomy report RUN_ID` for a compact summary of accepted tasks, completed Epics, retained candidates,
failed checks, role sessions and questions. Reported token counts cover only clients returning usage data.
Inspect the session history and the Epic's autonomous-journal.md before resolving open questions.

If the dispatcher crashed, first verify all child processes have stopped and inspect the checkout.
`autonomy recover RUN_ID --workers-stopped` closes the abandoned record only when the dispatcher no
longer holds its OS lease. It never replays a partially executed command or accepts an unfinished task.

### Preparing a policy

Run `python .ai/tools/forge.py autonomy draft --provider codex --decision-ref decision-007 --output ../delivery.json`.
Repeat `--epic EPIC-007` for each requested Epic. A draft never grants authority. The output must be new
and outside the project. Review `needs_review`, the file classification, all argv arrays, budget and expiry.
The helper uses Review Packet paths or simple paths in Planned Change Map and commands from
`quality.task` and `quality.epic`. Optional project defaults in `autonomy.checks` use the keys `task`,
`validation`, `fuzzing` and `acceptance`. Supply missing checks explicitly. Use argv arrays for Windows
paths, quoted commands and placeholders. Do not select editable files as your only acceptance oracle.

The default track comes from each TASK. Low-risk fast work needs focused checks and fresh orchestrator
assurance. Risk flags, failed checks or loss of eligibility escalate to standard. The default repair budget
is three failed attempts per issue. Set `autonomy.recovery.max_attempts_per_issue` in the project to change it.
Use `takeover: true` only with explicit permission to reopen pending acceptance or restart final Epic
validation. Existing exceptions and unresolved human objections require a manual decision. Paused lifecycle
records require interactive resolution. A dispatcher pause never changes a TASK to PAUSED.

For a PLANNED and READY Epic without a workspace replace its `tasks` mapping with a `planning` list.
Supply one exact scope per planned Task. Independent role sessions propose objective, interfaces, risks,
decomposition and Task details. An independent plan check must approve before Forge writes a plan and TASKs.
The dispatcher allocates Task IDs. Agents cannot expand the approved file list or substitute commands.

For a continuous run add the following to the top-level policy, with `epics: {}` if there is no prepared
work. The optional `backlog` grant applies to **every** eligible unprepared Epic, including future rows.
Use explicit Epic entries when that scope is too wide. For a plan that explicitly excludes fuzzing, use the
approved alternative risk checks in the fuzzing list. A fresh applicability assessment must confirm the
approved rationale, all final impacts of none, current aggregate, unchanged surface and alternative coverage.

```yaml
scope: continuous
on_empty: wait
backlog:
  planning:
    - production: [src/export.py]
      supporting: [tests/test_export.py]
      checks: [[python, -m, pytest, tests/test_export.py]]
  validation: [[python, -m, pytest]]
  fuzzing: [[python, scripts/fuzz_export.py]]
  acceptance: [[python, scripts/check_export_scenarios.py]]
```

In continuous mode the Backlog order and dependencies govern admission. Explicit entries cover active and
prepared Epics. Each newly selected Epic starts in a separate clone of the last successful checkout.
If planning cannot resolve a local question or repair scope runs out, inspect `observation.skipped` for the
retained candidate and reason. Dependents remain blocked. An already active Epic cannot be set aside this
way. Integrity failures, permission errors, critical decisions, budget expiry and provider limits stop the run.
The default `on_empty: stop` exits when the queue drains. With `wait` and a backlog grant the dispatcher
waits without model calls for new rows appended to the Epic Roadmap table of **observation.checkout**.
Append whole rows atomically. Other edits require a stop and a fresh preview. No automatic import from
the original project. An explicit batch always stops on an unavailable entry.

Optional `assessments` lists extra local evidence checks by context-collector, documentation-researcher,
security-auditor, mutation-runner or mutation-analyzer. No extra network, mutation campaign or write rights
are granted. Missing prerequisite work blocks the assessment. Use `transport: acp` for ACP v1 over stdio
with an installed `codex-acp`, `claude-agent-acp` or `opencode acp`. The client creates a new session and
requires the configured model and effort. Unsupported settings or permission prompts stop delivery.
CLI is the default transport. Neither transport retries a provider limit.

Claude Code may ask for approval to run a Task check even when it can edit assigned files. For an explicitly
authorized Claude CLI run, `claude_check_permissions: true` adds [literal Bash rules](https://code.claude.com/docs/en/headless)
only for that role's approved checks. Review `claude_check_rules` in the preview. Each argv element must be
a simple literal word without spaces, shell operators or wildcards. The implementer and Task assurance get
their Task checks. Epic evaluators get only their current stage commands. No shell rule is added for the reviewer.
The option defaults to false and does not change installed client settings or override denials.

## Autonomy shadow pilot

These commands observe one approved Epic in a Git checkout. Interactive Bootstrap must already have passed.
This pilot has no background worker, model calls, automatic acceptance, commits or project writes.
Continue the existing interactive workflow. The observer records recommendations only when explicitly sampled.

```sh
python .ai/tools/forge.py autonomy preview --from current --scope single_epic
python .ai/tools/forge.py autonomy start --shadow --bootstrap-confirmed --preview PREVIEW_TOKEN
python .ai/tools/forge.py autonomy status
python .ai/tools/forge.py autonomy observe RUN_ID
python .ai/tools/forge.py autonomy observe RUN_ID --issue EXPORT --attempt fix1 --failed TC-03
python .ai/tools/forge.py autonomy pause RUN_ID
python .ai/tools/forge.py autonomy resume RUN_ID
python .ai/tools/forge.py autonomy stop RUN_ID
python .ai/tools/forge.py autonomy history RUN_ID
```

Replace PREVIEW_TOKEN and RUN_ID with the returned values. Preview chooses the current active Epic or
the first eligible prepared Epic. Review the selected gate, next step, changed paths and branch. The token
binds this snapshot. It grants no permissions. Start requires confirmation of prior interactive initialization.
After a manual change use observe to take another sample. Status returns the last recorded sample.
Pause suspends sampling. Resume refreshes the same Epic in the original worktree. Stop ends observation,
including from pause. Observing an archived Epic ends that run without following the next Epic.

To report a model limit manually in this pilot, use
`python .ai/tools/forge.py autonomy limit RUN_ID --provider codex --kind subscription`.
The provider is a short harness ID. Supported kinds are `subscription`, `rate_limit` and `billing`.
Each ends the whole run immediately at the last observation. There is no waiting, model fallback,
automatic retry or resume. Continue interactively or start a new run with a fresh preview.

For a failed repair, provide a stable issue ID, a unique attempt ID and one or more failed scenario IDs.
Keep the issue ID across replans. The observer detects repeated failure sets including A → B → A.
The optional positive integer `autonomy.recovery.max_attempts_per_issue` in `.ai/project.yaml` defaults to 3.
The budget applies within the shadow run. A block recommendation prevents further failed retries from being
recorded for that issue. It never prevents manual work.

One open shadow run is shared across worktrees of the same repository and OS user. The SQLite event log is
under `ai-dev-forge/autonomy/<project-id>/runs.sqlite3` in LOCALAPPDATA on Windows or XDG_STATE_HOME
(default `~/.local/state`) elsewhere. Status prints the absolute path. Keep this directory outside the
project. History contains paths, hashes, decisions about the next step and supplied identifiers, so use
short identifiers without secrets. No run files are stored in the checkout or subject to Forge cleanup.

## Local cleanup

Use `.ai/local/scratch/EPIC-001/` for disposable files belonging to EPIC-001. Only direct regular files in that directory expire immediately on successful completion. Keep pending drafts and durable evidence elsewhere. The completion preview lists paths under `local_cleanup`. Use the complete returned token. Cleanup runs after the transaction commits. A changed candidate set skips deletion and locked files produce warnings. Neither rolls back the Epic. Deletion of these disposable files has no undo journal.

By default both completion and manual cleanup expire Forge-generated JSON files in `check-logs/` and `check-cache/` and leftover `role-prompt-<uuid>.md` files after seven days since modification. Metrics, index, transaction journals, links, nested scratch directories and other files are preserved. Removing logs can prevent check reuse.

```sh
python .ai/tools/forge.py local-clean
python .ai/tools/forge.py local-clean --apply PREVIEW_TOKEN
```

Optional flags must match on preview and apply. Use `--epic EPIC-001` to include that archived completed Epic's scratch files, `--include-logs` for top-level `.ai/local/*.log` regardless of origin, and `--keep-days N` to change retention for this run. Zero includes fresh logs, cache and prompts. Avoid zero while commands are running.

## Setup

Python 3.11+ is supported. Create an isolated environment and install pinned dependencies:

```text
python -m venv .forge-venv
.forge-venv/Scripts/python -m pip install -r .ai/tools/requirements.txt
```

On POSIX use `.forge-venv/bin/python`. Commands below use `python` to mean that environment's interpreter. If Python/dependencies are absent, obtain installation authorization or use the manual workflows; Python is not required for native agent execution. Copying `.ai/` includes these tools. No global Forge installation is needed. Ignore `.ai/local/`, `.forge-venv/` and `__pycache__/` in the consuming project's Git configuration.

## Workflow navigation

Use `python .ai/tools/forge.py` from the project root. Each example below shows the remaining arguments. These commands do not grant permission, activate work or interpret natural-language intent.

| Arguments | Result |
| --- | --- |
| `doctor` | Python, FTS5, Git, bootstrap files, adapter drift, declared permissions, expected OpenCode configuration and instruction sizes. Never starts a provider. |
| `next --limit 8` | Scan the live inventory once. Summarize active work, the next task candidate, pending transactions, queued Epic candidates and blockers in roadmap order. Check totals for omitted rows. |
| `context --task TASK-042 --stage start` | Stage-specific TASK sections with plan, Git and requirement pointers. Other stages are implementation, review, testing, acceptance and resume. |
| `context --task TASK-042 --for reviewer --limit 6000` | Choose role sections for orchestrator, implementer, reviewer, tester or epic-planner. Supply the actual diff packet separately. |
| `query FR-012 --also "rounding"` | Run two queries with shared filters and one content reconciliation. Limits apply per query. Counts as two questions and one CLI metrics event. |
| `query FR-012 --kind SPEC,ARCH,ADR` | Find declarations and references. An exact SPEC declaration precedes mentions. Check document status and ambiguity in impact. |
| `query "accrual" --expand` | Opt into project aliases, optional third Glossary column with comma-separated synonyms, and heuristic Cyrillic suffix removal followed by prefix matching. Literal matching remains the default. |
| `section SPEC.md --line 52` | Read the exact heading and its own text up to the next heading. Use the #L line from the search pointer. Check the heading after edits and read children when relevant. |
| `impact FR-012 --depth 3 --code` | Bidirectional reachability including import candidates. Default depth 2, limit 30. Each related node lists the first path found. |
| `impact src/pricing.py::Price.total --code --depth 4` | Trace upstream callers, downstream calls, importers, candidate tests and documents. Qualify ambiguous names using the returned choices. |
| `impact --changed --base HEAD --depth 4` | Inspect tracked changes vs the named commit and non-ignored untracked paths. Defaults to HEAD. Includes staged and unstaged work in its final worktree state. |
| `impact FR-012 --format mermaid` | Print a Mermaid flowchart instead of JSON. Implies code analysis. Check JSON for coverage and diagnostics. |
| `architecture` | Compare local import edges to optional project forbidden_imports globs. Examine errors and findings even on success. Advisory only. |

Use `--offset` with the returned next_offset to page a stage packet. The limit covers section content in characters. Verify task and plan hashes match across calls. Read every required missing section and resolve inconsistencies before acting. A complete page does not certify scope or authorization.

Project navigation settings in `.ai/project.yaml` are optional.

```yaml
navigation:
  documents: [docs/billing.md]
  aliases:
    accrual: [начисление, начисления]
  forbidden_imports:
    - {from: "src/domain/*", to: "src/ui/*"}
```

Only opt in public-to-the-project Markdown under docs/. The disposable SQLite index stores document contents locally. Never include secrets. Search covers SPEC, ARCHITECTURE and explicit docs as separate own-text sections plus existing records. Query result #L fragments address sections. Backlog row fragments identify records. Cache changes rebuild automatically. A missing dependency, malformed input or incomplete index is not evidence that no dependencies exist.

Impact follows ID mentions outside fenced examples, code paths and Epic membership. Add `--history` for IDs from the last 50 non-merge commit subjects. The `related` list shows first paths in both directions. In `analysis`, call and import walks run separately in each direction, retaining the shortest route per node. Depth is 1–12. The limit applies per list. Check `truncated`, `unindexed`, `ambiguous`, `errors` and `code_index.engines`. Calls refer to the first observed line for a pair. Test candidates are ranked by explicit path, call and import evidence. Symbol queries require call evidence for dependent tests. Document pointers include exact file links, unique symbol candidates and related requirements. Review `also_changed` documents too. These hints never replace verification or authorize changes.

The first page of start, implementation, review and testing packets automatically includes compact `navigation` pointers. Missing navigation does not block the rest of the packet. For full reasons run the suggested impact query. No project code or tests are run by analysis.

Code analysis checks up to 2,000 tracked and non-ignored untracked files, 512,000 bytes each, excluding hidden paths, vendor, node_modules, dist, build and venv. Keep private sources outside that scope. SHA-256 and parser identity control reuse of per-file syntax facts in `.ai/local/index.db`. The cache stores names, paths and positions locally. Each scan relinks current facts and removes stale ones. Python uses AST. Without extra packages JS/TS uses relative import patterns and Go is unavailable. To enable Tree-sitter for JS, JSX, TS, TSX and Go in the Forge interpreter run `python -m pip install -r .ai/tools/requirements-graph.txt`. Forge never installs parsers automatically. Check dynamic dispatch, generated code, re-exports, package resolution and runtime contracts manually. The graph can miss dependencies or suggest unrelated files.

## Context and sections

```text
python .ai/tools/forge.py context
python .ai/tools/forge.py context --offset 30 --limit 30
python .ai/tools/forge.py context --task TASK-042
python .ai/tools/forge.py section execution/active/EPIC-001-example/tasks/TASK-001-example.md
python .ai/tools/forge.py section execution/active/EPIC-001-example/tasks/TASK-001-example.md --heading "Verification Plan"
```

For a known TASK, `--task` selects its metadata, goal, acceptance criteria, recorded gate and knowledge references, its plan and matching order/Backlog rows. Git reports changes to recorded implementation and canonical paths plus a count of other changes. Inspect `git status` when those paths may affect the assignment. Use `section` for additional evidence. Use `--include-completed` to include archived workspaces. Identity ambiguity and inventory errors are reported. A focused packet conveys no start or resume authorization.

For work selection, prefer `next` and verify plan order. If a detailed inventory is necessary, ordinary `context` returns paginated inventory and Git status. Read all inventory pages and require the same inventory_fingerprint across them; restart inventory if files changed. Use Backlog priority/row order. Completed work is excluded unless `--include-completed` is supplied. Linked paths are rejected for manual inspection. Git status uses a per-command safe.directory for the explicitly selected root and disables fsmonitor.

Section without `--heading` or `--line` lists headings and line numbers. Selection matches exact ATX headings, includes nested headings and returns all duplicates. Fenced-code headings are ignored. `--offset`/`--limit` paginate characters; continue until `next_offset` is null, verifying source_sha256 remains unchanged. Missing sections fail explicitly. This is a source extractor, not a summary or full Markdown parser.

## Fingerprints

```text
python .ai/tools/forge.py fingerprint src/service.py tests/test_service.py requirements.lock
```

The `forge-files-v1` fingerprint includes sorted normalized paths, exact file bytes, executable flags and explicit missing files (deletions). Inputs must be individual files; include additions and dependency/configuration files. It does not discover dependency closure, classify production paths or replace the base revision and reproducible Git diff. Existing evidence using another algorithm must be refreshed. Compare within the same platform when executable semantics differ. Changes while hashing fail; writes after hashing still require a fresh check before a gate.

## Validation

```text
python .ai/tools/forge.py validate
python .ai/tools/forge.py validate --project --adapters
```

Source mode checks manifest uniqueness, source IDs and YAML/frontmatter syntax. Project mode adds Task/Epic enums, duplicate IDs/workspaces, planned definitions, single-writer state, Backlog/workspace consistency, plus structural conformance: root `AGENTS.md` line budget and exact `CLAUDE.md` import, generated agent files UTF-8 without BOM starting frontmatter at byte zero, `DECISIONS.md`/`decisions/` ADR parity, plan Task order versus workspace TASK files, Workflow State block shape for started Tasks, investigation record structure, mutation-registry structure, and the Backlog archive invariant — no terminal rows in the live `BACKLOG.md`, and `BACKLOG-ARCHIVE.md` (when present) holds only terminal rows under `## <YYYY>` year sections. Adapter mode compares deterministic expected outputs. Inspect coverage and requires_judgment: this is not a complete semantic conformance verdict. Review protocol, test integrity, risk/scope, historical transitions, integration/mutation provenance and evidence applicability still need interpretation.

## Identifier allocation

Optional mutation campaigns are structurally checked by `validate --project`: MTC registry/record identity, monotonic next ID, reciprocal batch/run links, finite budgets, candidate continuation IDs and basic closure consistency. Full scope coverage, fingerprint freshness, user authority, equivalence and verification still require the semantic checks in `.ai/framework/mutation-testing.md`. The helper never schedules batches or runs a mutation backend. Legacy run-only registries remain valid. MTC allocation is orchestrator-owned through the campaign registry; it is not a supported `next-id --kind` option.

Use `python .ai/tools/forge.py mutation-plan quality/mutation-testing/campaigns/MTC-0001.yaml` to inspect a schema-2 plan before discussing it with the user. The command prints the proposed selections, commands, limits and their hash. After the decision is recorded, add `--check-approval` to check the decision reference and hash before dispatch. Project validation also checks current evidence links for repaired findings at hardening closure.

The planner rejects batches that repeat the same production paths, backend selector and effective exclusions, even with different tests. For ordinary schema-2 closure, project validation reads every current MUT record and checks its baseline, run outcome and normalized counts. Audit and hardening also require completed candidate analysis or evidence that no candidates exist. Superseded attempts stay in history. Use `validate --project` to diagnose mutation history. Lifecycle transitions and canonical record writes run their project checks independently of that history.

```text
python .ai/tools/forge.py next-id --kind task|bug|inv|epic|adr|mut
```

Returns the max-plus-one identifier for the kind, the scanned canonical locations, and the current maximum. It never fills numbering gaps and never reuses retired identifiers; `mut` honors the registry's declared `next_id` when it exceeds every retained run. Row-declared kinds (`bug`, `epic`) scan the live `BACKLOG.md` and `BACKLOG-ARCHIVE.md` together, so an archived maximum still bounds allocation.

`--kind int` is also supported. `next-id` does not reserve a number: repeated reads before a write return the same ID. For a related set of new records, use `records-write` below instead of copying numeric identifiers between documents manually. An incomplete TASK inventory fails allocation rather than silently reusing an unseen ID.

## Identity and link integrity

```text
python .ai/tools/forge.py identity-check
python .ai/tools/forge.py identity-check --path BACKLOG.md --path execution/planned/EPIC-001-example/plan.md
python .ai/tools/forge.py links-repair
python .ai/tools/forge.py links-repair --apply PREVIEW_TOKEN
```

`identity-check` returns compact structured findings (`code`, `path`, `field`, `actual`, `expected`) and counts. Use repeated `--path` to include declarations and `file_hashes` (exact byte SHA256) for only the files about to be edited; `--details` returns all maps when necessary. Findings still cover the whole project. It checks filename/frontmatter/heading identity agreement, workspace Epic identity, duplicate declarations and Backlog rows, numeric aliases such as TASK-001/TASK-0001, recorded `blocked_by`/`research_refs`/`promoted_to`, live Backlog dependency/blocker/scheduled-TASK references and local Markdown links into canonical record directories. `validate --project` includes these checks, plus plan-order membership and duplicate rows. Ordered Task cells accept plain IDs, code spans and Markdown links.

These are structural checks, not proof that a dependency is semantically correct. Arbitrary prose, external integration mappings and historical archive references are not rewritten or treated as live references. Missing links in completed records are historical advisories, not blockers for current work. Fenced Markdown examples are ignored. The link parser supports simple inline Markdown links, including angle-wrapped destinations; reference-style links and destinations with spaces/parentheses require manual inspection. No global text replacement or renumbering is performed.

`links-repair` changes only a missing inline Markdown destination whose record ID resolves to one unambiguous declared file; Epic plan paths resolve by their parent Epic ID. Anchors are preserved. Any identity conflict blocks automatic repair. Unresolvable links remain reported and prevent a successful validated apply; resolve their intended target explicitly. Use the existing correction authorization, inspect the diff, then apply. `epic-start` and `epic-complete` update exact inline Markdown targets pointing into the moved workspace in the same rollback-capable transaction. Previously completed records and the append-only archive are preserved.

## Record batches

```text
python .ai/tools/forge.py records-write .ai/local/approved-records.json
python .ai/tools/forge.py records-write .ai/local/approved-records.json --apply PREVIEW_TOKEN
python .ai/tools/forge.py records-recover
```

Use this command to save an already-authorized set of plan/TASK definitions or related intake/Replan edits together. It assigns each requested symbolic ID once across every output path and body. It does not write prose, choose scope, approve definitions or advance lifecycle state. Drafts should live in `.ai/local/` until approval. A packet has this shape:

```json
{
  "schema_version": 1,
  "allocations": {"first": "task", "second": "task"},
  "files": [
    {"path": "execution/planned/EPIC-001-example/plan.md", "source": ".ai/local/plan-draft.md"},
    {"path": "execution/planned/EPIC-001-example/tasks/{{id:first}}.md", "source": ".ai/local/first-draft.md"},
    {"path": "execution/planned/EPIC-001-example/tasks/{{id:second}}.md", "source": ".ai/local/second-draft.md"}
  ]
}
```

Drafts contain the same `{{id:first}}` / `{{id:second}}` placeholders in frontmatter, headings, dependencies, plan rows and links. Each file supplies exactly one of `source` (a project-local draft file) or `content` (the full string). For an existing output, also supply its exact `expected_sha256` from `identity-check.file_hashes`. Aliases accept lowercase letters, digits and underscores and begin with a letter. Allocation kinds: task, epic, bug, adr, inv, int. MUT remains in its separate registry workflow.

Mutable outputs are root SPEC/ARCHITECTURE/BACKLOG/DECISIONS and Markdown records under execution, decisions, investigations and intents; completed work and BACKLOG-ARCHIVE cannot be rewritten. Existing identity and lifecycle status cannot change through this helper; new TASKs must be TODO. Use dedicated lifecycle helpers for transitions and archiving. A new Epic ID must be declared in the supplied Backlog content, and TASK/plan definitions must pass the existing project checks. Content and semantic approval remain the orchestrator's responsibility.

Preview returns the exact rendered diffs, ID mapping and a token bound to all inspected canonical records and rendered outputs. Another session's saved record invalidates the token. Apply uses the shared lifecycle transaction guard, rechecks canonical inputs, validates the resulting project and rolls back all file writes on failure. Concurrent helpers are serialized; direct edits by an unrelated editor are not an OS-wide lock. A failed process leaves a journal; `records-recover` restores it without overwriting later user edits. Recovery is also available for the shared lifecycle journal. Empty directories left by rollback contain no canonical records.

Run `validate --project` after saving related records and before session handoff so mechanical errors are detected in the originating session. An ambiguous old identity requires an explicit mapping and targeted correction, never blanket normalization of all IDs.

## Evidence freshness and gate inputs

```text
python .ai/tools/forge.py evidence-check execution/active/EPIC-001-example/tasks/TASK-001.md
python .ai/tools/forge.py evidence-check --epic EPIC-001
```

Reads the TASK's recorded Workflow State block, recomputes fingerprints for the recorded path sets, and reports mechanical verdicts: review freshness (`fresh`/`stale`/`insufficient`), testing currency, fast-assurance currency, and standard/fast acceptance eligibility; `--epic` aggregates all-DONE coverage, final fuzz evidence presence, and the union aggregate fingerprint. Placeholder values (`<...>`, `pending`, empty) are reported as insufficient, never guessed. Verdicts are computed, not judged: review-protocol completeness, test integrity, coverage quality, and acceptance remain orchestrator work (see `requires_judgment`).

## Review packet assembly

```text
python .ai/tools/forge.py review-packet execution/active/EPIC-001-example/tasks/TASK-001.md
```

The default packet includes both fingerprints, recorded path classification, missing and untracked paths, and a single array of Git patches (`diff_blocks`). Each surface has ordered zero-based `block_ids`, `shown_chars`, `truncated`, and the SHA-256 of its full scoped diff. Joining its blocks and slicing to `shown_chars` reproduces its bounded diff exactly, including when Git detects renames differently across surfaces. Inspect the remaining scoped Git diff when truncated and read untracked additions directly. Select `--format expanded` for the original inline `diffs.<surface>.diff` fields. Missing recorded inputs fail with the field name.

## Writing check packets

```text
python .ai/tools/forge.py checks-new .ai/local/checks-focused.json --stage task \
  --input src/service.py --input tests/test_service.py --cacheable --inputs-complete \
  --id focused -- python -m unittest tests.test_service
```

Writes (or, when the file exists, extends) an approved-checks packet from explicit argv arrays and input paths without shell interpolation. The written packet is accepted by `checks --execute` unchanged; duplicate check ids are rejected.

Leave `--timeout` unset for ordinary checks. The default is 21600 seconds (6 hours) **per command**. For a known long run, allow headroom using e.g. `--timeout 43200` before `--`. Keep child flags after `--`. A shorter limit produces a warning and remains in effect. Check its source and honor explicit user, project and test budgets. Never add a shorter outer timer around a packet. Use a persistent session and continue polling the same job when a wait expires.

## Adapter rendering and recovery

```text
python .ai/tools/forge.py adapters --diff
python .ai/tools/forge.py adapters --apply PREVIEW_TOKEN
python .ai/tools/forge.py adapters --apply PREVIEW_TOKEN --approve-collision AGENTS.md
python .ai/tools/forge.py adapters --recover
```

Preview is read-only and returns exact diffs, collisions and a token bound to current inputs, outputs and lock. Apply only the reviewed token; approve each collision only with existing user authority. Renderer validates YAML/TOML, quotes arbitrary descriptions/instructions safely, copies skill resources, preserves unlisted files and updates `.ai/framework.lock` last. Its namespaced `python_adapter_state` preserves unrelated lock fields. Old/unknown lock formats require collision review rather than guessed ownership. Retired/disabled outputs are reported and preserved for a separately reviewed migration. Adapter sync also regenerates `MODELS.md`, the derived effective-model matrix for every subagent on every platform; it is collision-protected like other generated outputs and never hand-edited.

Writes use per-file atomic replacement and a backup journal at `.ai/local/adapter-transaction/`. A caught failure rolls back written files; a crash can leave a partial set and journal, so consumers must not use adapters until recovery completes. Recovery refuses to overwrite subsequent user edits. Never run two syncs concurrently. No multi-file filesystem transaction is claimed. Do not delete a failure journal to bypass recovery.

## Framework migration

This is the low-level interface used by the migration agent/skill. In the normal user workflow, the user names a local Forge clone (or approves a remote release), and the agent stages `.ai-next/`, runs preview, retains the token, asks for actual decisions and final approval, and invokes apply. Do not require the user to copy `PREVIEW_TOKEN` or assemble these commands.

Run from the staged new bundle against the active one; the command itself performs no staging.

```text
python .ai-next/tools/forge.py migrate
python .ai-next/tools/forge.py migrate --diff
python .ai-next/tools/forge.py migrate --set role_execution.mode=native_subagents
python .ai-next/tools/forge.py migrate --router-shared extracted-router.md
python .ai-next/tools/forge.py migrate --apply PREVIEW_TOKEN --set role_execution.mode=native_subagents
python .ai-next/tools/forge.py migrate --apply PREVIEW_TOKEN --approve-collision AGENTS.md
python .ai-next/tools/forge.py migrate --recover
```

Preview is read-only and computes the complete result as a pure function of repository state: framework replacements, provenance-proven deletions, preserved unknown files, rendered routers and adapters, the version bump and explicit configuration decisions in `.ai/project.yaml`, the offline integration matrix, blocking and advisory findings, and a protected-path fingerprint — all bound to one `preview_token`. Exit code 1 with `passed: false` means blocking findings; inspect `findings.blocking` before applying.

Finding glossary: `router_extraction_required` (no `.ai/custom/router-shared.md`; extract preserved project router content once and pass it via `--router-shared`), `legacy_overlay_present` (reconcile platform-specific overlays first), `config_decision_required` (pass each listed key via `--set`; suggestions are informational), `already_current`/`downgrade_refused`, `unexpected_staged_file`, `render_validation`, `integration_ownership_collision`. Advisory findings include `preserved_unknown` files, `backfill_available` commands (quoted, never executed), `version_note`, `breaking_change`, `terminal_backlog_rows`, `dirty_git_tree`, and isolated integration classes.

Apply executes one guarded transaction over the exact approved scope: bundle replacement, deletions (`--approve-collision` may additionally remove listed `preserved_unknown` files and overwrite manually edited generated outputs listed as `collisions`), router/adapter rendering, and `.ai/framework.lock` written last with the new `bundle_state`. It then validates the result, re-hashes protected paths, and removes `.ai-next/` only on success. Any failure rolls everything back and keeps the staged bundle. `--set` accepts only keys the crossed version range declares as decisions (plus `documentation_language`); approved configuration values are never overwritten silently. The backup journal lives at `.ai/local/migrate-transaction/`; `--recover` restores an interrupted transaction and refuses to overwrite subsequent user edits. A dirty Git tree is reported as a warning — the recoverable baseline remains the user's responsibility.

## Approved checks and reuse

The check packet is an explicit execution request, not proof of user authorization. Use only exact commands already approved in the Verification Plan. Commands use argument arrays, never an implicit shell. They retain the caller's OS permissions; this helper is not a sandbox. Network and writes still require applicable authority.

```json
{
  "schema_version": 1,
  "stage": "task",
  "inputs": ["src/service.py", "tests/test_service.py", "requirements.lock"],
  "inputs_complete": false,
  "cacheable": false,
  "checks": [
    {"id": "focused", "argv": ["python", "-m", "unittest", "tests.test_service"], "cwd": ".", "timeout_seconds": 21600}
  ]
}
```

```text
python .ai/tools/forge.py checks approved-checks.json --execute
python .ai/tools/forge.py checks approved-checks.json --execute --reuse
```

Existing packets retain their explicit `timeout_seconds`. Check for obsolete agent-chosen limits before running. For `failure: "timeout"` inspect the local log, elapsed time, limit and partial effects. Exit 124 alone can come from the child. If only your own timer interrupted a safe, repeatable check, raise it autonomously and run just that check in a fresh local packet with the same inputs, argv, cwd, stage and environment. Preserve the interrupted attempt, verify input freshness and complete any unrun checks. Never relax a timeout under test, replay side effects or raise an approved resource cap. Diagnose repeated interruptions before further action.

Reuse requires both cacheable and inputs_complete explicitly true. Approve that only for deterministic checks whose complete dependencies, test discovery inputs, tool environment, lockfiles and configuration are covered. New discovered files must enter the path set. Disable reuse for external services, mutable databases, nondeterminism, incomplete dependency knowledge or side-effect validation. The key covers packet, input fingerprints, launch executables, helper code and environment hash (not exposed values). Integrity of retained logs is checked before reuse. Changes to the scoped files during execution invalidate the result. Failures are not cached, checks stop on first failure and no automatic retries occur. `stage: epic` always executes, ignoring reuse.

Success returns compact evidence and log references. Inspect warning tails and required log content; raw logs can contain project data and remain local. Failed output is bounded. Copy exact commands/results/fingerprints into the canonical TASK/plan; disposable local logs alone cannot satisfy a durable gate. Reuse only command evidence: reviewer/tester judgment, current fast assurance, acceptance and Epic Validation are unchanged. Never reuse a GREEN result as RED evidence.

## External roles

Add `--task <canonical-TASK-path>` to `role` or `checks` to record measured metrics without a separate model-authored packet. Checks record actual execution duration and the number of reused checks (reused execution duration is zero); roles record call count, duration and model. Claude usage is copied only from numeric provider-returned usage fields. Codex text output does not provide a reliable usage contract here, so its missing token counts stay unknown. Preflight-only calls do not count as role executions. Telemetry write failures are reported without hiding the tool result.

`metrics-record` also accepts `waiting_seconds`, `role_calls`, boolean-or-null `first_pass` and `post_acceptance_fix`. `metrics` aggregates review iterations, calls, reuse, waiting and escalation reasons; rate fields include their known observation count and missing count. Rates describe supplied observations, not an inferred project-wide acceptance or task-success rate. Record a per-task outcome once when known; do not manufacture first-pass or acceptance facts from a process exit code. Native subagents and work outside these helpers still need explicit measured records.

```text
python .ai/tools/forge.py role --orchestrator claude --role reviewer --prompt-file .ai/local/review-prompt.md
```

Valid roles are investigator, solution-architect, epic-planner and reviewer. Pass the stage or mode and pointers to relevant evidence in the assignment. The external runner resolves the target provider's agent model and effort from the same mappings as adapter sync. Sync after changing settings to refresh native agents and legacy launchers.

The existing approved role_execution.mode determines provider. Native mode stays native. The call performs one bounded preflight (120 seconds per probe). Use `--preflight` separately only for diagnosis. External assignments default to 21600 seconds (6 hours), adjustable with `role --timeout SECONDS` or, for legacy Node launchers, `FORGE_ROLE_TIMEOUT_MS` in milliseconds. Size the outer wait for the full assignment including preflight. A terminated role still blocks the stage. Set FORGE_CODEX_BIN or FORGE_CLAUDE_EXECUTABLE for an explicit installed executable. Windows native executables are preferred. Known npm wrappers run through their Node entrypoint, never shell interpolation. No installation, authentication, provider fallback or persisted model session is performed.

Read the full neutral role contract and supply it with the exact assignment. With `--assignment-file <path>` the helper reads the complete neutral contract from `.ai/framework/agents/<role>.yaml` itself and concatenates it with the assignment exactly once into a transient prompt file that is removed after use — the contract never needs to pass through orchestrator context. `--prompt-file` remains for full manual prompts. A missing, malformed, or ID-mismatched contract fails before any model invocation. Keep prompt and assignment files private, in the project, and remove them after use. Output is bounded; empty/error/malformed Claude results fail. The orchestrator still validates protocol completeness and packet integrity. Legacy `.mjs` launchers remain supported for projects without Python; new helper logic lives in Python.

## Record scaffolding and Backlog rows

```text
python .ai/tools/forge.py inv-create --subject "Slow login" --area auth --paths src/login.py
python .ai/tools/forge.py backlog add-bug --problem "Crash on save" --severity high --priority P0
python .ai/tools/forge.py backlog update-row --id BUG-001 --set Status=SCHEDULED --set "Scheduled TASK=TASK-001"
python .ai/tools/forge.py backlog update-row --id EPIC-002 --set Priority=P0 --move-before EPIC-001
python .ai/tools/forge.py backlog archive-row --id EPIC-003
python .ai/tools/forge.py backlog archive-all
python .ai/tools/forge.py backlog stale-rows --older-than 90
```

`inv-create` allocates the next `INV-NNN`, instantiates the canonical template, and records the baseline revision and dirty working-tree disposition; pass `--name` when the subject has no ASCII slug. `backlog add-bug` inserts exactly one `OPEN` Defect Queue row from the approved fields (the next `BUG-NNN` is allocated automatically; pass `--id` to use an explicit approved identifier). `backlog update-row` changes only the named cells (`--set Column=Value`, repeatable) and optionally moves one row before another; header, separator, and unrelated rows stay byte-identical, and `|` in values round-trips through escaping. A `--set` that leaves the row in a terminal status archives the row in the same mutation — apply the other cell edits first, then set the terminal Status alone. `backlog archive-row` moves one legacy terminal row verbatim to `BACKLOG-ARCHIVE.md` (one-time backfill; refuses non-terminal rows); `backlog archive-all` moves every legacy terminal row in one preview/apply transaction and reports without a mutation when none qualify. All mutating commands default to a preview; apply only the reviewed `--apply TOKEN`. The user owns priority and row order — never reorder without an explicit decision.

`backlog stale-rows` is read-only: it reports live non-terminal rows whose last change in the Git history of `BACKLOG.md` is older than `--older-than` days, keyed by the exact padded row identity so one ID never matches another's history; rows without Git history are listed under `unknown` instead of being guessed. The report is suggestion-only mechanical evidence — closing any row stays an explicit approved user transition.

## Lifecycle transitions and acceptance

```text
python .ai/tools/forge.py transition task execution/active/EPIC-001-example/tasks/TASK-001.md --to "IN PROGRESS"
python .ai/tools/forge.py transition epic EPIC-001 --to VALIDATING
python .ai/tools/forge.py epic-start EPIC-001
python .ai/tools/forge.py epic-start EPIC-001 --branch epic/EPIC-001-login
python .ai/tools/forge.py epic-complete EPIC-001
python .ai/tools/forge.py accept-record execution/active/EPIC-001-example/tasks/TASK-001.md \
  --by user --decision-ref "chat decision 2026-09-10" --notes "verified manually" --resolve-bug BUG-001
```

Every mutating command defaults to a preview (exact diffs, preconditions, a token bound to current inputs) and executes only with `--apply TOKEN`; a changed input invalidates the token. `transition task` rewrites only the frontmatter status and Workflow State `current_gate`/timestamps; it validates enums, transition legality per `contracts.yaml`, the single-writer invariant, and project consistency, and refuses `DONE` (use `accept-record`). `transition epic` edits exactly one Backlog row; terminal targets (`COMPLETED`, `CANCELLED`) move the row to `BACKLOG-ARCHIVE.md` in the same mutation. `epic-start`/`epic-complete` move the workspace directory and update the Backlog as one logical transition with rollback, including the move-back; completion archives the Epic's row atomically with the workspace move, so the live Backlog never retains a terminal row. `accept-record` appends only the explicitly supplied acceptance facts and refuses missing decision inputs; `--resolve-bug` resolves exactly one named `SCHEDULED` Bug as an explicit input and archives its row in the same transaction. Backups live under `.ai/local/lifecycle-transaction/`; a caught failure restores everything, an interrupted operation leaves the journal, and recovery never overwrites later user edits. The helpers execute decisions; authorization, semantic gates, and acceptance remain with the user and orchestrator.

## Search index

```text
python .ai/tools/forge.py query "auth token latency" --kind INV,ADR --area auth --since 2026-06
python .ai/tools/forge.py index rebuild
python .ai/tools/forge.py index status
```

`query` returns ranked pointers — identifier, kind, canonical path, BM25 score, and a short snippet — never record bodies. It searches one derived index over all durable records (ADR, INT, INV, TASK, plan, plus live and archived Backlog rows, including `execution/completed/`), so results rank against each other across kinds. Filters: `--kind` (comma-separated `TASK,INV,INT,ADR,PLAN,EPIC,BUG`), `--area` (exact recorded area), `--since` (`YYYY-MM` or `YYYY-MM-DD` floor on recorded dates; undated records drop out only when the filter is set). The index lives at `.ai/local/index.db`, is rebuilt automatically whenever missing, stale, or corrupt, and hashes every discovered source before each query. Changed files are reindexed even when timestamps are preserved. Discovery, read or parse errors set `freshness.status` to `incomplete` and appear in `freshness.errors`. The results cover only successfully verified sources. It is a cache, never evidence: read the canonical file behind a result before relying on it. Results are fully offline, standard-library only, and deterministic; a Python build without SQLite FTS5 reports search as unavailable and nothing else breaks. Read explicit references first; query only surfaces mechanical matches.

## Scoped commits

```text
python .ai/tools/forge.py commit-scoped execution/active/EPIC-001-example/tasks/TASK-001.md --authorized
```

Stages exactly the TASK's recorded `review_packet.changed_paths` plus the TASK file (or an explicit `--paths` list), reports unrelated working-tree changes it excludes, and proposes the commit message. Under `manual` policy or without `--authorized` it stages and commits nothing and reports what it would stage. Under `auto_commit_after_acceptance` with `--authorized` it requires the TASK to be `DONE`. Unrelated staged paths cause refusal before staging or committing; their index contents remain untouched and must be handled separately. Tracked deletions are supported, including already staged deletions; missing unknown paths are rejected. Directory scope includes descendants, and paths are literal, including spaces and non-ASCII names. The staged set is checked again before commit. Run without concurrent Git writers; the helper does not hold the index lock across separate Git commands.

## Bounded authorization

Strict mode is the default. To avoid repeating Task Start questions, a user may explicitly authorize exact approved definitions in `.ai/project.yaml`:

```yaml
automation:
  authorization:
    mode: bounded_task_starts
    decision_ref: "plan.md#recorded-user-decision"
    approved_by: "user"
    expires_at: "2026-12-31T23:59:00+03:00"
    task_starts:
      - task_path: execution/active/EPIC-001-example/tasks/TASK-001-example.md
        definition_fingerprint: "<forge-files-v1 fingerprint of this exact TASK file>"
```

Do not invent or auto-enable this grant. `task-start-check <path>` checks definition identity and expiration; the orchestrator still verifies actual user authorization, dependencies, blockers, scope and track eligibility. Changing the definition invalidates it. It grants only Task Start, never acceptance, commit, Replan or Epic Start. The script does not transition state.

## Budgets and metrics

`budget <files...>` reports bytes, lines and a characters/4 token estimate, explicitly not a model tokenizer or billed usage. Use it to keep shared routers compact and detect prompt growth. Do not discard required evidence merely to hit a budget.

`metrics-record <event.json>` stores only supplied metrics under `.ai/local/metrics/`; `metrics` aggregates by track/stage without a model. Supported fields: task, track, stage, model, duration_seconds, input_tokens, output_tokens, cached_input_tokens, reused_checks, review_iterations, escalation_reason, post_acceptance_fix. Missing usage stays unknown, never estimated as zero cost. Do not put prompts, credentials or repository content in metrics. Compare similar task classes and quality outcomes before changing role policies.

## Evidence-backed knowledge and search measurements

### Knowledge navigation in 4.23

| Command | Result |
|---|---|
| `query "INV-0001#RF-01"` | Exact owner before consumers and corrections, with resolution across the full corpus before result filters. Check `resolution` and `via`. |
| `knowledge-check "INV-0001#RF-01"` | Resolve from canonical files without SQLite. Missing or ambiguous references fail explicitly. Use a path and `--finding` as before for direct inspection. |
| `impact src/config.txt` | `knowledge` includes explicit file dependencies and their consumers, evidence and corrections. Check `contracts`, coverage and truncation. |
| `query "login expired" --hybrid --expand --contracts "session"` | Two questions, one reconciliation. The second searches SPEC and ADR across dates and areas. Check status and actual authority. Mutually exclusive with `--also`. |
| `knowledge-health [--base HEAD] [--limit 50]` | Advisory issues. Git comparison reports new and resolved issue identities. A failed comparison is unknown. No checkout or changes to sources. |
| `knowledge-map [ID-or-path] [--depth 3] [--limit 300]` | Replaces the disposable offline snapshot `.ai/local/knowledge-map.html`. Contains IDs and paths. No source bodies or remote requests. |
| `navigation-suggest [--limit 30]` | Inspect Git-visible docs/ paths and explicit aliases. No automatic registration. |

Hybrid mode uses reciprocal rank fusion per logical record. Sections and metadata use the selected term mode. Substrings and approximate candidates broaden recall when SQLite provides trigram. The first eligible query creates a local trigram cache. Inspect `via` and `trigram`. Scores only compare within the same engine. Identifiers and qualified symbols bypass approximate matching. Correct spelling is still required for short words. With incomplete coverage inspect the errors before relying on an empty result.

Optional finding fields are documented in CONVENTIONS.md. Verification metadata is reported, never inferred. A digest covers the finding and declared evidence references. File contents must be listed in dependencies to be checked. A matching digest does not authenticate a verifier.

In the framework repository run `python tests/benchmark_search.py` for the synthetic pilot. For a held-out project use `--root PROJECT --questions FILE` with a UTF-8 JSON array of triples such as `[["topic", "rounding", ["FR-012"]], ["absent", "unrelated", []]]`. Gold IDs are logical record owners. Compare recall, first hits, false positives and index size separately. Latency includes reconciliation and first-use costs. This script uses the project's disposable index. It does not measure agent quality or billed tokens.

```text
python .ai/tools/forge.py knowledge-check execution/active/EPIC-001-example/tasks/TASK-001.md --finding RF-01
python .ai/tools/forge.py query "migration rollback" --kind INV,ADR,TASK,PLAN,BUG --match any --workflow forge-prepare-epic
python .ai/tools/forge.py metrics
```

`knowledge-check` is read-only and requires a canonical TASK/INV. It returns declared-input `unchanged`, `changed` or `unknown` verdicts, reasons, optional-field problems and additive correction pointers. It runs no stored commands. An unchanged verified finding is only a candidate: the orchestrator must assess evidence, assumptions and scope. Missing dependencies, unreadable sources and unobserved environment inputs remain unknown; unsupported findings are advisory and cannot become factual premises. See CONVENTIONS.md for `reusable_findings`, `knowledge_refs` and `correction_of` examples/ownership. Source identity survives Epic directory moves.

Search defaults to literal all-term matching; `--match any` uses literal OR. Filters and exact BM25 ordering apply before limits. No embeddings or semantic recall are implied. CLI query attempts best-effort record isolated `search_query` events under `.ai/local/metrics/search/` with timestamp, known workflow ID (or unknown), matching mode, duration, known result count and success/error. No query text, source content, snippets, prompts or raw exceptions are stored. A telemetry failure warns on stderr and preserves the query outcome. `metrics.search` aggregates separately from role/task metrics, reporting unknown counts and zero-result rates. Manual searches and direct library calls are not measured; invocation counts do not establish reads, reuse or task quality. The index and metrics are disposable caches, never lifecycle evidence.

For agent trials prepare fresh workspaces via `tests/evaluate_agent_knowledge.py --case moved-source --prepare DIR --variant B --navigation links`. Navigation is a manifest label. Run the matching tool revision and mode in independent sessions. Keep A/B/C fixed while varying legacy, links and hybrid. Pass the JSON array of measured trial manifests to `--compare-navigation FILE`. Pair cases, models, settings and repeat numbers. Include failures, cost of consolidation, tokens to first correct source read and harmful reuse. Missing metrics stay unknown. Neither harness launches models.

## Delivery checks and usage in 4.20

Complete the Review Packet before entering review. Changed paths must be partitioned into production and supporting paths. Check outside_packet against the approved scope without staging unrelated work. Standard delivery requires fresh CLEAN review before testing. Before acceptance, standard requires fresh passing tests or `PASSED WITH ACCEPTED EXCEPTIONS` with a `testing.exception` mapping containing scope, risk and decision_ref. Only an expressly accepted, objectively unavailable check qualifies. Never relabel a failed test. Fast requires a current PASSED and eligibility_revalidated true. A changed implementation invalidates the corresponding evidence. Rerun missing legacy evidence on open work. Never backfill completed history. User acceptance and independent protocol checks remain required.

Checks expose diagnostics, including early errors, warnings and recognized empty runs. A recognized zero-test execution fails the check report even with exit code zero. Read the bounded local log on failure, material warning, ambiguous or incomplete output. Do not retry the same failure without a new hypothesis or changed inputs.

Use `role --compact` for answer-only provider output with bounded stderr, plus the usual orchestrator, role, assignment file and applicable TASK. Use `--planner-mode roadmap|decompose|detail|replan` for epic-planner assignments. Detail embeds the linked instructions. Native roles load them directly. Codex requires JSONL events from exec. Claude usage includes separate cache reads and writes where available. Do not add cached tokens twice or infer missing costs. Pre-task role events use unassigned. Optional metrics-record fields include provider, route, effort, run_id, parent_id, operation_id, retry_reason, cache_write_tokens, cost_usd, reads, repeated_reads, used_sources and rejected_sources. Record leaf operations only. Repeating an operation_id deduplicates its contribution. Use opaque IDs and counts only.

`evaluate` prints twelve cases and a blank trial. `evaluate .ai/local/trials.json` compares a JSON array with one row per independently graded fresh session, including failures and retries in the totals. Use the same input revision and repeat number for paired variants. Vary one factor, record failures and critical violations separately, and cite evidence without secrets. Unsupported metrics stay null. Only paired, completely priced variants without failures qualify for cost comparison. This never changes models or triggers paid calls.
