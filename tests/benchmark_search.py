"""Offline retrieval pilot. Optional --root and --questions JSON allow held-out project suites."""
import argparse
import json
from math import ceil
from pathlib import Path
import tempfile
from time import perf_counter

from evaluate_agent_knowledge import FIXTURE, prepare, write
import forge_index as index


def sample(root):
    case = next(c for c in json.loads(FIXTURE.read_text())["cases"] if c.get("moved"))
    prepare(root, case, "B")
    write(root, "SPEC.md", "## FR-012 Округление\naccrual precision\n## FR-013 Лимит\naccrual ceiling\n")
    write(root, "decisions/ADR-001.md", "---\nid: ADR-001\nstatus: ACCEPTED\n---\n# Config\nReject version one.\n")
    write(root, "docs/recovery.md", "---\ndescription: Восстановление сессии после сбоя\n---\n# Recovery\nsessionRecoveryHandler\n")
    write(root, ".ai/project.yaml", "navigation:\n  documents: [docs/recovery.md]\n  aliases: {accrual: [начисление]}\n")
    return [
        ("finding", "TASK-001#RF-01", ["TASK-001"]),
        ("requirement", "FR-013", ["FR-013"]),
        ("sections", "accrual", ["FR-012", "FR-013"]),
        ("alias", "начисление", ["FR-012", "FR-013"]),
        ("metadata", "восстановление сессии", ["docs/recovery.md#L4"]),
        ("symbol", "sessionRecoveryHandler", ["docs/recovery.md#L4"]),
        ("substring", "RecoveryHand", ["docs/recovery.md#L4"]),
        ("typo", "sessionRecovryHandler", ["docs/recovery.md#L4"]),
        ("morphology", "округления", ["FR-012"]),
        ("conflict", "config", ["INV-0001", "ADR-001"]),
        ("irrelevant", "космодром", []),
        ("unknown_id", "TASK-112", []),
    ]


def benchmark(root, cases):
    result = {}
    for mode, flags in (("literal", {}), ("any", dict(match="any")), ("expand", dict(expand=True)),
                        ("hybrid", dict(hybrid=True, expand=True))):
        rows, times = [], []
        for label, query, gold in cases:
            start = perf_counter()
            response = index.query(root, query, limit=10, **flags)
            times.append((perf_counter() - start) * 1000)
            if response["freshness"]["status"] != "current":
                raise ValueError(response["freshness"]["errors"])
            ids = [row["id"] for row in response["results"]]
            rank = next((i for i, ident in enumerate(ids, 1) if ident in gold), None)
            rows.append(dict(case=label, rank=rank, recall5=len(set(ids[:5]) & set(gold))/len(set(gold)) if gold else None,
                             false_hit=bool(ids) if not gold else None))
        positive = [r for r in rows if r["recall5"] is not None]
        negative = [r for r in rows if r["false_hit"] is not None]
        def mean(group, fn):
            return round(sum(fn(r) for r in group) / len(group), 4) if group else None
        result[mode] = dict(hit1=mean(positive, lambda r: r["rank"] == 1),
                            hit5=mean(positive, lambda r: 0 < (r["rank"] or 11) <= 5),
                            mrr10=mean(positive, lambda r: 1/r["rank"] if r["rank"] else 0),
                            recall5=mean(positive, lambda r: r["recall5"]),
                            false_hit_rate=mean(negative, lambda r: r["false_hit"]),
                            p95_ms=round(sorted(times)[ceil(.95 * len(times))-1], 2),
                            index_bytes=(root / index.INDEX_PATH).stat().st_size, cases=rows)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path)
    parser.add_argument("--questions", type=Path)
    args = parser.parse_args()
    if bool(args.root) != bool(args.questions):
        parser.error("Pass --root and --questions together")
    with tempfile.TemporaryDirectory() as tmp:
        root = args.root or Path(tmp)
        cases = json.loads(args.questions.read_text(encoding="utf-8")) if args.questions else sample(root)
        if not cases:
            parser.error("At least one question is required")
        print(json.dumps(benchmark(root, cases), indent=2))
