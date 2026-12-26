## Fast track

Use this branch only while `delivery_track: fast` remains eligible. Do not invoke `reviewer` or `tester` for a fast TASK.

1. Reproduce the whole-implementation fingerprint and exact scoped diff; do not accept the implementer's fingerprint or command claims on assertion alone.
2. Revalidate every positive fast criterion and every disqualifier against the actual changed and affected surfaces. Inspect all production and supporting paths, their callers and consumers as needed, and trace every acceptance criterion and affected risk to the diff and evidence.
3. Audit test integrity independently: verify oracles, test-change classifications, discriminating assertions, and applicable normal, boundary, invalid-input, error/recovery, state-transition, and side-effect coverage.
4. Execute or reproduce every selected focused behavior test, affected-component check, applicable scoped quality check, and bounded Task fuzz smoke. For any not-applicable item, verify its rationale against the actual surface. The orchestrator may not silently skip, weaken, substitute, or expand to the full project suite.
5. If scope, risk, eligibility, path classification, test integrity, command selection, fingerprint, or verification is missing, stale, contradictory, unexpectedly failing, or disqualified, record the trigger, invalidate fast assurance, escalate monotonically from fast to standard, and continue through the complete Standard track. Unchanged-scope safety escalation does not require Replan; an actual scope change still does. Standard to fast after Task Start is forbidden.
6. Otherwise record a `PASSED` Fast Assurance Summary bound to the exact whole-implementation fingerprint, including eligibility revalidation, diff inspection, acceptance/risk traceability, path classification, test integrity, commands and results, and not-applicable rationales. Fast assurance never claims independent `CLEAN` review or separate tester evidence.
7. Transition directly from `IN PROGRESS` to `AWAITING USER ACCEPTANCE`, report the delivered behavior, assurance evidence, limitations and manual steps, then wait without timeout for user validation.

Any implementation change after fast assurance invalidates the whole assurance result. User-requested in-scope fixes return the TASK to `IN PROGRESS` and require renewed fast eligibility plus the entire assurance procedure; any eligibility failure escalates to standard.
