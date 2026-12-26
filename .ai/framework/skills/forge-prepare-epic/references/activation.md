## Optionally activate atomically

Epic Start may occur immediately or later. Before requesting it, require satisfied dependencies, empty `Blocked by`, no other nonterminal active-work Epic, and an unchanged approved planned workspace.

In a Git checkout, offer one local branch for all Tasks in this Epic as part of the Epic Start question. Inspect the current branch, base revision, worktree status and existing branches. Use the project's naming and integration conventions, or suggest `epic/EPIC-NNN-<short-name>`. Show the proposed base and branch. The user can choose a new branch, reuse an existing branch, or decline and continue their current workflow. If Git is unavailable, explain this and keep the ordinary Epic Start available.

When approved, create and switch from the agreed base with `git switch -c <branch> <base>`, or use the agreed existing checkout. Preserve staged, unstaged and untracked work. If switching would mix unrelated work, or an existing branch or worktree conflicts, resolve the checkout with the user. On the chosen branch recheck the approved workspace and run the preview and apply below with the same `--branch <branch>`. This records `git_branch` in the Epic plan. Omit the option when the user declines. If activation fails after a switch, report the actual branch and retry from there after resolving the cause.

After explicit Epic Start authorization, execute the whole transition through `python .ai/tools/forge.py epic-start <EPIC-ID>` (preview, then apply the reviewed token). The helper:

1. moves `execution/planned/EPIC-NNN-<short-name>/` to `execution/active/`;
2. transitions only that Epic from `PLANNED` to `ACTIVE` in `BACKLOG.md`;
3. validates the Backlog and execution tree as one logical state transition;
4. on failure, restores the complete workspace under `execution/planned/` and the Backlog status to `PLANNED`.

Plan Approval and Epic Start are separate gates. One user message may grant both only when it clearly states both decisions.

The first TASK remains `TODO`. Do not implement it until its separate Task Start gate.

Any later Task scope, order, composition, or external-source coverage change requires a displayed diff and the Replan gate in planned, active, or paused workspaces. A contract shape change away from an approved contract sketch also requires Replan. Apply TASK source references, plan coverage, and `.ai/integrations/work-items.yaml` reverse mappings as one validated logical transition. Re-read versioned source items before approval; stale material content invalidates the proposal. Replan approval does not activate an Epic or start a TASK.

Weakening an approved delivery track from standard to fast before Task Start also requires Replan. Standard-to-fast is forbidden after Task Start. A recorded fast-to-standard safety escalation with unchanged scope does not require Replan; any accompanying scope change still does.

Return the planned or active workspace, validation result, queue position from Backlog, and the pending Epic Start or first Task Start decision.
