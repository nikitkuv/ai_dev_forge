---
name: forge-autonomy
description: Preview, start, observe, pause or stop delegated Forge work, inspect model limits and hand off to manual development. Use for explicit autonomous delivery requests, including mid-Epic and continuous Backlog runs.
---

# Autonomous delivery

Only with explicit authorization for exact commands, a Claude CLI policy can set `claude_check_permissions: true`. Show the resulting stage-specific rules from preview. Do not broaden them or override denials.

Use the shared Python CLI from the project root. Read the Autonomous delivery section of .ai/tools/USAGE.md and autonomous_delivery in .ai/framework/contracts.yaml. Bootstrap always requires the user. An ordinary request to continue work keeps the interactive workflow.

1. For status or before changing modes, run `python .ai/tools/forge.py autonomy status`. Use `autonomy report RUN_ID` for questions, checks and accepted work. Report mode, state, run ID, checkout, current Epic and Task, last stage, pending decisions and quota if present. A shadow run observes only. A paused live run still owns the checkout.
2. For a dry run, use `autonomy preview`. Only on an explicit request to observe use `autonomy start --shadow --bootstrap-confirmed --preview TOKEN`. Never use a shadow token for delivery.
3. For an explicit autonomous run, reuse user-approved scope and commands. Generate a draft with `autonomy draft --provider PROVIDER --decision-ref REF --output PATH` outside the repository when needed. Resolve missing checks, classify exact paths, and surface all grants, costs, deadlines, affected work and stop conditions. Never grant takeover, planning, repair or continuous scope implicitly. Confirm any missing decisions with the user. Run `autonomy preview --policy PATH` and inspect the actual preview.
4. Only after interactive Bootstrap and authorization for this exact scope run `autonomy run --policy PATH --bootstrap-confirmed --preview TOKEN` in a persistent terminal. The local dispatcher starts fresh sessions and owns lifecycle writes. No concurrent manual delivery, nested agents, commits, publication, retries of a failed transport or implicit provider switches.
5. For pause or resume use `autonomy pause RUN_ID` or `autonomy resume RUN_ID`. For manual handoff use `autonomy stop RUN_ID` with optional `--after stage|task|epic`. Wait for stopped, inspect the reported checkout and its Git diff, read `autonomy history RUN_ID` and autonomous-journal.md, then continue there through forge-resume-development. When the dispatcher crashed verify every worker has exited before `autonomy recover RUN_ID --workers-stopped`.
6. A billing, rate or subscription limit ends the whole run. If only visible to the outer agent, use `autonomy limit RUN_ID --provider PROVIDER --kind subscription|rate_limit|billing`. Never wait for reset or try another account. A stopped run requires a fresh preview and new explicit launch.
