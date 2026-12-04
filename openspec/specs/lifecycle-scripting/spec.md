# Lifecycle Scripting Specification

## Purpose

Deterministic local execution of already-approved Forge lifecycle mutations: status transitions in TASK files and the Backlog, Epic workspace moves, acceptance recording, and scoped commits. Scripts execute explicit user/orchestrator decisions through preview/apply; they never authorize, infer, or decide a transition.

## Requirements

### Requirement: Lifecycle mutations execute only reviewed previews

Every mutating helper command SHALL first produce a preview containing the exact planned file edits, the mechanically checked preconditions, and a token bound to the current inputs and planned outputs. Applying SHALL require that exact token. A change to any referenced input after preview SHALL invalidate the token and fail the apply before any write. Previews SHALL perform no writes.

#### Scenario: Task transition applied
- **WHEN** the orchestrator previews a TASK transition to `IN PROGRESS` and applies the returned token
- **THEN** only that TASK's frontmatter and recorded gate fields change, and the result reports the new status and recorded fields

#### Scenario: Stale preview rejected
- **WHEN** the TASK file changes between preview and apply
- **THEN** apply fails without writing and reports which input changed

### Requirement: Transition preconditions are checked mechanically

The helper SHALL verify, before applying a transition: the target status is a legal enum value, the current status matches the transition's declared source, single-writer invariants hold (at most one code-writing TASK `IN PROGRESS`, at most one nonterminal active-work Epic), and Backlog/workspace consistency remains valid after the edit. Violations SHALL fail the preview with the exact violated invariant. The helper SHALL NOT evaluate semantic gates — review protocol completeness, test integrity, evidence quality, or user authorization — which remain orchestrator and user judgments.

#### Scenario: Illegal target rejected
- **WHEN** a transition requests a status outside the contract enums
- **THEN** the preview fails and names the invalid status

#### Scenario: Second concurrent writer rejected
- **WHEN** a Task transition to `IN PROGRESS` is requested while another code-writing TASK is already `IN PROGRESS`
- **THEN** the preview fails with the single-writer invariant and the conflicting TASK path

### Requirement: Epic workspace moves are atomic logical transitions

Epic activation and completion SHALL execute as one logical operation: move the workspace directory between `execution/` states, update the Epic's Backlog row, and re-run structural validation. Epic completion and cancellation SHALL additionally move the Backlog row into `BACKLOG-ARCHIVE.md` — creating the archive file if absent — inside the same logical operation, so the live Backlog never retains a terminal Epic row after apply. Any failure during the operation SHALL restore the complete prior state — directory location, Backlog row, and archive file. A crashed partial operation SHALL be recoverable and recovery SHALL refuse to overwrite subsequent user edits.

In a Git checkout, the orchestrator SHALL offer a dedicated branch for the Epic, reuse of an existing branch, or continuation without binding. For a selected branch, Epic Start preview and apply SHALL verify the checkout and persist the branch in the moved plan. Task transitions and scoped commits on a different branch or detached HEAD SHALL report the mismatch before writing. Legacy plans without a branch remain usable.

#### Scenario: Epic Start happy path
- **WHEN** Epic Start is applied for an eligible `PLANNED + READY` Epic with satisfied dependencies
- **THEN** the workspace moves to `execution/active/`, the Backlog row becomes `ACTIVE`, and validation passes as one reported transition

#### Scenario: Completion archives the row as part of the transition
- **WHEN** Epic Acceptance is applied and the Epic becomes `COMPLETED`
- **THEN** the workspace moves to `execution/completed/` and the Backlog row moves to `BACKLOG-ARCHIVE.md` in one reported transition
- **AND** the live `BACKLOG.md` contains no `COMPLETED` row for that Epic

#### Scenario: Validation failure rolls back
- **WHEN** structural validation fails after the directory move and archive append
- **THEN** the workspace returns to its prior `execution/` location, the Backlog row returns to its prior live state, and the archive returns to its prior content

### Requirement: Acceptance recording never infers the decision

The acceptance helper SHALL append the user-supplied acceptance record — accepting user or role, decision reference, date, notes, final revision/fingerprint — to the TASK's acceptance history and transition only that TASK to `DONE`. It SHALL accept these facts as explicit inputs and SHALL NOT derive acceptance from passing checks, fingerprints, or evidence. Resolving a linked `SCHEDULED` Bug SHALL be an explicit input, never a side effect.

#### Scenario: Acceptance recorded from explicit decision
- **WHEN** the user explicitly accepts a TASK and the orchestrator passes the decision facts to the helper
- **THEN** the TASK records the acceptance and becomes `DONE`, and unrelated Bugs are unchanged

#### Scenario: Missing explicit decision facts rejected
- **WHEN** acceptance inputs lack an accepting user or decision reference
- **THEN** the helper refuses to record acceptance and reports the missing fields

### Requirement: Scoped commits exclude unrelated changes

The scoped-commit helper SHALL stage exactly the paths recorded as the accepted TASK's scope (or an explicit path list for a direct-fix investigation), verify the staged set contains no unrelated tracked changes, and commit only under the configured Git policy with its required preconditions. Under a `manual` policy or without the required authorization inputs it SHALL perform no commit and report the exact staged set it would have committed.

#### Scenario: Unrelated dirty file excluded
- **WHEN** the working tree contains an unrelated modified file outside the TASK's recorded scope
- **THEN** the commit includes only the recorded scoped paths and reports the excluded change

#### Scenario: Manual policy performs no commit
- **WHEN** the configured Git policy is `manual`
- **THEN** the helper stages nothing, commits nothing, and reports the scoped paths for the user's separate commit decision

### Requirement: Every mutation leaves a recovery journal

Each applied mutation SHALL write a backup journal under `.ai/local/` before editing and clear it after a fully confirmed transition. A caught failure SHALL roll back written files from the journal. An interrupted operation SHALL leave the journal for explicit recovery, and recovery SHALL refuse to overwrite files modified after the crash.

#### Scenario: Rollback on caught failure
- **WHEN** a mutation fails partway through its planned writes
- **THEN** already written files are restored from the journal and the failure names the failed step

#### Scenario: Recovery respects later edits
- **WHEN** recovery finds a file changed after a crash
- **THEN** recovery stops and reports the conflict instead of overwriting the newer content

### Requirement: Terminal Backlog transitions archive their row in the same mutation

Any reviewed mutation that sets a Backlog row to a terminal status — any terminal Bug status, Epic `CANCELLED` without a workspace move — SHALL include the row's move to `BACKLOG-ARCHIVE.md` in the same preview and apply. The preview SHALL show the exact live Backlog and archive edits together; the apply token SHALL bind to both files, so a change to either after preview invalidates the token before any write. Rollback and journal rules apply to both files as one unit.

#### Scenario: Bug resolution archives atomically
- **WHEN** an approved edit sets `BUG-012` to a terminal status and the token is applied
- **THEN** the live Defect Queue loses the row and the archive gains it in one applied mutation

#### Scenario: Archive change invalidates a pending preview
- **WHEN** `BACKLOG-ARCHIVE.md` changes between preview and apply of a Bug resolution
- **THEN** apply fails without writing and reports the changed input

### Requirement: Scoped commits refuse unrelated staged work without mutation

Before staging an authorized automatic commit, the helper SHALL inspect the Git index and refuse unrelated staged paths, preserving HEAD, index, and working files. It SHALL report the offending paths and SHALL NOT unstage user work. Successful commits SHALL contain only scoped changes, including paths with spaces or non-ASCII characters. Git read failures SHALL prevent mutation.

#### Scenario: Unrelated staged modification
- **WHEN** a file outside the accepted TASK scope is already staged
- **THEN** the helper refuses before staging or committing and the unrelated staged content remains intact

#### Scenario: Unrelated staged rename
- **WHEN** an unrelated rename is staged
- **THEN** both rename endpoints are considered and the helper refuses without modifying the index

### Requirement: Scoped commits recognize tracked deletions

An absent scoped path SHALL be permitted when tracked in the index or HEAD, including an already staged deletion. An absent path unknown to both SHALL be rejected before mutation. Existing manual-policy and DONE/authorization requirements SHALL continue to apply.

#### Scenario: Accepted deletion is committed
- **WHEN** an accepted TASK deletes a tracked file and includes that path in its scope
- **THEN** the automatic commit records its deletion whether staged already or not

#### Scenario: Misspelled absent path is refused
- **WHEN** a scoped absent path is tracked in neither the index nor HEAD
- **THEN** the helper rejects that path without staging or committing
