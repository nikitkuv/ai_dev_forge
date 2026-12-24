---
name: forge-intake-bug
description: Classify and record a reported defect in an initialized Forge project. Use when a user finds incorrect behavior and the workflow must distinguish an unaccepted TASK regression from a new BUG in previously accepted code.
---

# Intake a Bug

Follow .ai/CONVENTIONS.md#planning. Delegate diagnosis and reproduction analysis to investigator. The orchestrator runs authorized experiments and records results. Send ambiguous requirements to solution-architect and remediation planning to epic-planner.

## Establish the affected state

1. Read the reported behavior, relevant requirements, affected planned workspaces, active Epic and TASK files, user-validation history, accepted code history, explicitly referenced `INV-NNNN` records, obviously relevant investigations by subject, area, or relevant paths, and Git state. Confirm uncertain investigation matches with the user. Check their baseline and relevant paths, reuse applicable evidence and causes, and repeat only what changed or remains unsupported.
2. Clarify reproduction conditions, expected behavior, actual behavior, impact, affected versions or environments, and available evidence.
3. Reproduce the problem consistently when local evidence permits. Capture exact commands, inputs, outputs, error messages, and environmental differences; if it is not reproducible, state the evidence gap instead of guessing.
4. Inspect relevant recent changes, data flow, component boundaries, dependencies, and similar working behavior. Trace the first point where observed behavior diverges from expected behavior.
5. Separate observations from hypotheses. Test one minimal root-cause hypothesis at a time using read-only inspection or reversible diagnostics, and record what supports or rejects it.
6. State the supported root cause, or the narrowest unresolved evidence gap, before proposing remediation.
7. Do not change product requirements merely to match the defect. If expected behavior is genuinely undecided, pause bug intake and use the product-change workflow.

Investigation before scheduling is read-only with respect to production code and tests. Any diagnostic instrumentation that changes tracked files requires an approved TASK and separate Task Start gate.

## Classify before allocating an ID

### Defect inside an unaccepted TASK

- Do not create a `BUG-ID`.
- Record the feedback in that TASK's User Validation and Iteration History.
- Return the TASK to `IN PROGRESS` through the orchestrator.
- Invalidate prior review and testing evidence after code changes.
- Repeat implementation, the TASK's selected fast orchestrator assurance or standard independent review/testing route, and user acceptance. Full regression remains the Epic Validation gate.

### Defect in previously accepted code

1. Present the defect candidate and request explicit user approval to track it.
2. Allocate the next global `BUG-NNN` with `next-id --kind bug` and insert the row through `backlog add-bug` (preview, then apply the reviewed token) as `OPEN` with exactly the approved fields.
3. Add it to the Backlog Defect Queue as `OPEN`.
4. Record observable problem, impact severity, user-defined priority, related requirement, compact `Research` references for investigations actually used, and no Scheduled TASK yet.
5. When invoked from approved external-work intake, record compact provider-neutral `Sources` keys and stage reverse provenance; otherwise use `—` and create no integration state.

Severity describes consequences; priority belongs to the user.

When a Bug is promoted from an investigation, update the INV to `outcome: promoted`, add the Bug under Linked Work and Outcome History, and store reciprocal research references as one logical canonical update. Investigation evidence supports classification but does not approve or schedule the Bug.

## Decide scheduling without side effects

Present the available paths:

- add a repair TASK to the active Epic through the Replan gate;
- add a repair TASK to an existing compatible planned workspace through the Replan gate without activating it;
- create a separate `PLANNED/OUTLINE` Bugfix Epic;
- leave the Bug `OPEN`;
- reject, deduplicate, or mark it `WONT_FIX` after the user's decision.

Set the Bug to `SCHEDULED` only after a repair TASK is actually approved. Set it to `RESOLVED` only after that repair is explicitly accepted by the user. Terminal resolutions (`RESOLVED`, `REJECTED`, `DUPLICATE`, `WONT_FIX`) archive the row to `BACKLOG-ARCHIVE.md` in the same reviewed mutation — set the terminal Status alone after any other cell edits; the live Defect Queue never retains a terminal row.

Do not pause an active Epic, change priority, create a TASK, start work, or invoke external security scanning without explicit authorization. Return the recorded classification, evidence gaps, and next gate to the orchestrator.

## Prior experience and reusable knowledge

Follow CONVENTIONS.md, Evidence-backed knowledge and Prior-experience check, at this workflow's relevant boundary (accepted-code defects for bug intake; a concrete unresolved question for resume). Explicit references that answer the unchanged-scope question satisfy the check. Otherwise search relevant completed TASK/PLAN and historical BUG records as well as INV/ADR; add INT/EPIC when comparing requests. Pass `--workflow forge-intake-bug` to `query`; use `--match any` only when broader lexical discovery is needed. Default budget: two queries, 20 pointers each, five additional source records/sections; disclose justified finite expansions without truncating mandatory evidence. Empty history skips search; missing Python/FTS5 uses local discovery with disclosed limits.

Read candidate sources before reliance. Run `knowledge-check` for selected structured findings; changed/unknown dependencies require focused revalidation and unchanged inputs still require semantic judgment. Hypotheses guide experiments only; obsolete findings are not premises. Report canonical conflicts, preserve uncertain-INV confirmation and independent assurance. Hand off applicable claims with source references and uncertainty. Store only materially used `knowledge_refs` and rationale in the current owned record under existing write authority, retaining reciprocal research_refs. Capture a reusable finding only when a material success, constraint or failed approach merits retention; no routine lesson or new gate is required. Corrections preserve history and use the additive mechanism in Conventions.
