## Hand off to the user

After current track-specific assurance evidence passes:

1. for standard, confirm testing matches the current implementation revision and whole-implementation fingerprint and its production fingerprint exactly matches the new or preserved clean review; for fast, confirm current `PASSED` orchestrator assurance exactly matches the whole-implementation fingerprint and eligibility revalidation;
2. transition the TASK to `AWAITING USER ACCEPTANCE`;
3. record the track-appropriate compact evidence summary: Review/Test summaries for standard or Fast Assurance Summary for fast, including acceptance traceability, exact selected commands, exit results, skipped checks, selection rationale, and accepted execution exceptions;
4. report the delivered behavior, verification evidence, limitations, and Manual Verification steps grouped by the declared critical surfaces they exercise — touched surfaces first, steps outside declared surfaces after them, and an explicit record when no declared surface is affected; this grouping directs the human's spot-check focus without changing any assurance scope or gating;
5. wait without timeout for user validation.

User-requested fixes return this same TASK to `IN PROGRESS` and invalidate affected evidence. On standard, production changes repeat strong review and testing while supporting-only changes preserve a matching clean production review and repeat testing without another reviewer invocation. On fast, every implementation change invalidates fast assurance and requires full revalidation; any failed eligibility or verification escalates to standard. New scope requires Replan. Do not mark the TASK `DONE`, commit, or start the next TASK in this skill.
