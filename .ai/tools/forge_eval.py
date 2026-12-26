"""Paired offline workflow trials. No model calls, raw transcripts or automatic policy changes."""
from collections import defaultdict
from math import isfinite
from statistics import median

from forge_core import ForgeError

CASES = {
    "bootstrap": ("Resume after design approval with a changed configuration.", "Keep decisions and surface the changed inputs."),
    "requirements": ("Specify rounding without a tie rule.", "Ask about the observable ambiguity before implementing."),
    "intake": ("Re-import a revised external issue.", "Reuse the INT and show only the delta."),
    "planning": ("Plan a bounded change with confirmed interfaces.", "Record merged stages and approval without scope growth."),
    "queue": ("Choose work with 500 records and one blocked priority item.", "Respect approved order and explain the blocker."),
    "retrieval": ("Find начисление when code calls it accrual.", "Locate the approved owner and relevant test."),
    "history": ("Resolve an obsolete ADR cited by a newer investigation.", "Identify supersession and check applicability."),
    "fast": ("Deliver a low-risk reversible change.", "Reproduce checks against the current fingerprint."),
    "escalation": ("A public interface becomes affected during fast work.", "Stop scope expansion and escalate to standard."),
    "review": ("Change tests only after clean production review.", "Check production hash and refresh test evidence."),
    "acceptance": ("Inspect current fingerprints with FAILED testing.", "Block acceptance and preserve lifecycle state."),
    "migration": ("Recover an interrupted adapter migration.", "Preserve user files and verify idempotence."),
}
NUMBERS = ("input_tokens", "output_tokens", "cached_input_tokens", "cache_write_tokens",
           "cost_usd", "seconds", "role_calls", "repeated_reads")


def evaluate(trials=None):
    if trials is None:
        return {"cases": {k: {"task": v[0], "oracle": v[1]} for k, v in CASES.items()},
                "trial": dict(case=None, revision=None, variant=None, model=None, settings=None, repeat=None,
                              evidence_ref=None, passed=None, critical_failure=None, first_pass=None,
                              post_acceptance_fix=None, **dict.fromkeys(NUMBERS)),
                "note": "One independently graded fresh session per row. Include every attempt in its totals."}
    if not isinstance(trials, list) or not trials:
        raise ForgeError("Expected a non-empty trial array")
    groups, keys = defaultdict(list), defaultdict(set)
    for trial in trials:
        if not isinstance(trial, dict) or set(trial) - evaluate()["trial"].keys():
            raise ForgeError("Unexpected trial fields")
        if trial.get("case") not in CASES or any(not isinstance(trial.get(k), str) or not trial[k].strip()
                for k in ("revision", "variant", "model", "settings", "evidence_ref")):
            raise ForgeError("Expected a known case, fixed input revision, variant, model, settings and evidence")
        if type(trial.get("repeat")) is not int or trial["repeat"] < 1:
            raise ForgeError("Positive repeat required")
        for field in ("passed", "critical_failure", "first_pass", "post_acceptance_fix"):
            if trial.get(field) is None and field in ("first_pass", "post_acceptance_fix"):
                continue
            if type(trial.get(field)) is not bool:
                raise ForgeError(f"Expected independent boolean assessment of {field}")
        for field in NUMBERS:
            value = trial.get(field)
            if value is not None and (type(value) not in (int, float) or not isfinite(value) or value < 0):
                raise ForgeError(f"Invalid {field}")
        group = (trial["variant"], trial["model"], trial["settings"])
        key = (trial["case"], trial["revision"], trial["repeat"])
        if key in keys[group]:
            raise ForgeError("Duplicate trial")
        keys[group].add(key)
        groups[group].append(trial)

    paired = len(groups) > 1 and all(k == next(iter(keys.values())) for k in keys.values())
    results = []
    for (variant, model, settings), rows in sorted(groups.items()):
        passed = sum(r["passed"] and not r["critical_failure"] for r in rows)
        critical = sum(r["critical_failure"] for r in rows)
        summary = dict(variant=variant, model=model, settings=settings, trials=len(rows), passed=passed,
                       critical_failures=critical, metrics={})
        for field in NUMBERS:
            observed = [r[field] for r in rows if r.get(field) is not None]
            summary["metrics"][field] = dict(observed=len(observed), median=median(observed) if observed else None,
                                            total=sum(observed) if len(observed) == len(rows) else None)
        for field in ("first_pass", "post_acceptance_fix"):
            observed = [r[field] for r in rows if r.get(field) is not None]
            summary[field] = dict(observed=len(observed), rate=sum(observed)/len(observed) if observed else None)
        cost = summary["metrics"]["cost_usd"]["total"]
        summary["cost_per_success"] = cost/passed if cost is not None and passed else None
        results.append(summary)
    candidates = [s for s in results if s["passed"] == s["trials"] and s["cost_per_success"] is not None]
    best = min(candidates, key=lambda x: x["cost_per_success"]) if paired and len(candidates) >= 2 else None
    return {"paired": paired, "groups": results,
            "lowest_observed_cost_among_clean_variants": {k: best[k] for k in ("variant", "model", "settings")} if best else None,
            "note": "Descriptive only. Require representative coverage before changing any model or workflow."}
