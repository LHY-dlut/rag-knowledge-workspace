"""Repeatable no-network ablation of source caching; not a model quality score.

Run with the repository's dev dependencies: python -m scripts.benchmark_check_cache_mock
Uses synthetic provider fixtures, but executes the production scope validators.
"""

import argparse
import asyncio
import json
from pathlib import Path

from app.check_scope import PREDICATES
from tests.test_cache_quality_equivalence import run_sequence


async def benchmark():
    rows = []
    for failed in (None, *PREDICATES):
        before_verdicts, before, _ = await run_sequence(False, failed)
        after_verdicts, after, _ = await run_sequence(True, failed)
        expected = [True, False, True] if failed is None else [False] * 3
        assert before_verdicts == after_verdicts == expected
        rows.append(
            {
                "scenario": failed or "changed_draft",
                "expected": expected,
                "uncached_verdicts": before_verdicts,
                "cached_verdicts": after_verdicts,
                "uncached_calls": dict(before),
                "cached_calls": dict(after),
                "saved_calls": sum(before.values()) - sum(after.values()),
            }
        )
    first = rows[0]
    before = sum(first["uncached_calls"].values())
    after = sum(first["cached_calls"].values())
    return {
        "scope": "synthetic_mock_production_validators",
        "real_provider_requests": 0,
        "scenarios": len(rows),
        "checks_per_scenario": 3,
        "verdict_equivalence": True,
        "source_projection_calls": {"before": 3, "after": 1},
        "model_fixture_calls": {
            "before": before,
            "after": after,
            "reduction_percent": (before - after) / before * 100,
        },
        "real_latency": None,
        "real_tokens": None,
        "real_cost": None,
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = asyncio.run(benchmark())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Never replace an earlier result.
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
