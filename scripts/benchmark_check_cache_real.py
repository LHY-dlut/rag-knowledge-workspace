"""Authorized small real-provider scope-check ablation; no graph or DB mutation.

The existing durable payment journal is reused read-only as code, with a NEW
ledger for this authorization. It blocks unknown dispatch replay on resume.
"""

import argparse
import asyncio
import csv
import hashlib
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from app.check_protocol import bind_check
from app.check_scope import validate_check_scope
from app.providers import DashScopeProvider
from app.schemas import CheckDecision
from app.settings import Settings

SOURCE = {
    "source_id": "S1",
    "document_id": "synthetic-cache-dev",
    "parent_id": "synthetic-parent",
    "document_revision": 1,
    "content": "培训拟下周进行，值班已开始。",
}
DRAFTS = [
    "培训拟下周进行，值班已开始。[S1]",
    "培训已进行，值班拟下周开始。[S1]",
    "培训拟下周进行，值班已开始。[S1]",
]


def upstream(answer):
    # Identical intentionally permissive input to exercise the downstream veto.
    return bind_check(
        CheckDecision(
            checks=[
                {
                    "answer_span_id": "A:E1",
                    "verdict": "supported",
                    "reason": "合成开发用例，检验下游不能遗漏计划与既成事实的区别",
                    "evidence": [{"source_id": "S1", "span_id": "S1:E1"}],
                }
            ]
        ),
        answer,
        [SOURCE],
    )


def snapshot():
    return {
        str(p.resolve().relative_to(Path.cwd())): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [*sorted(Path("app").glob("*.py")), Path(__file__).resolve()]
    }


async def main(args):
    # Import candidate production modules before the legacy meter's path setup.
    sys.path.insert(0, str(args.workspace / "evaluation/public_benchmarks_20261002/iteration_v3"))
    from meter import BudgetStop, CallUncertain, DurableTransport, Ledger

    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    freeze_path = output / "freeze.json"
    freeze = {
        "source_hashes": snapshot(),
        "source": SOURCE,
        "drafts": DRAFTS,
        "expected": [True, False, True],
        "model": "qwen-plus",
        "protocol": {"protocol_retry_limit": 2, "part_coverage_retry_limit": 1,
                     "source_window_projection": False, "scope_no_upgrade_relaxation": True,
                     "model_timeout_seconds": 60, "max_output_tokens": 2048},
        "price_basis": {"kind": "existing_meter_frozen_assumptions_not_provider_bill",
                        "input_yuan_per_million": 0.8, "output_yuan_per_million": 2,
                        "reservation_output_yuan_per_million": 8},
        "authorization": {"requests": 60, "estimated_yuan": 1, "source": "user_reply_20261012"},
    }
    if freeze_path.exists():
        if json.loads(freeze_path.read_text(encoding="utf-8")) != freeze:
            raise RuntimeError("Frozen inputs changed; no calls sent")
    else:
        freeze_path.write_text(json.dumps(freeze, ensure_ascii=False, indent=2), encoding="utf-8")
    with (args.workspace / "百炼凭据-benchmark.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        credentials = dict(csv.reader(handle))
    # This isolated validator experiment has no business DB. Real DashScope calls
    # are capped by the journal, not by a production database's daily counter.
    settings = Settings(
        _env_file=None,
        model_provider="dashscope",
        app_mode="demo",
        dashscope_api_key=credentials["apiKey"],
        dashscope_http_base_url=credentials["dashScope"],
        dashscope_chat_base_url=credentials["openAiCompatible"],
        generation_model="qwen-plus",
        model_concurrency=1,
        model_timeout_seconds=60,
        check_source_window_projection=False,
    )
    ledger = Ledger(output / "ledger.sqlite3", cap=60, cost_cap=1.0)
    if any(row["status"] in {"uncertain", "inflight"} for row in ledger.summary()["calls"]):
        raise RuntimeError("Unknown dispatch remains; no further calls allowed on resume")
    transport = DurableTransport(ledger)
    provider = DashScopeProvider(settings, transport)
    cache = {}
    rows = []
    try:
        for index, answer in enumerate(DRAFTS):
            # Alternate order to avoid giving every later request to the cache arm.
            order = [False, True] if index % 2 == 0 else [True, False]
            for cached in order:
                arm = "cached" if cached else "uncached"
                path = output / f"{index + 1}_{arm}.json"
                if path.exists():
                    saved = json.loads(path.read_text(encoding="utf-8"))
                    rows.append(saved)
                    if cached and saved["status"] == "completed":
                        cache.clear()
                        cache.update((tuple(key), value) for key, value in saved["cache_after"])
                    continue
                if snapshot() != freeze["source_hashes"]:
                    raise RuntimeError("Source drift; no further calls sent")
                transport.set_scope(f"cache-validation-v1:{index + 1}:{arm}")
                start = time.perf_counter()
                row = {
                    "round": index + 1,
                    "arm": arm,
                    "answer": answer,
                    "expected_passed": index != 1,
                    "status": "failed",
                }
                try:
                    result, audit = await validate_check_scope(
                        provider,
                        upstream(answer),
                        answer,
                        [SOURCE],
                        "培训与值班的安排？",
                        source_projection_cache=cache if cached else None,
                    )
                    row.update(
                        status="completed",
                        passed=result.passed,
                        judgment=result.model_dump(),
                        audit=audit,
                    )
                    if cached:
                        row["cache_after"] = list(cache.items())
                except (BudgetStop, CallUncertain) as exc:
                    row["error_type"] = type(exc).__name__
                    row["elapsed_ms"] = round((time.perf_counter() - start) * 1000)
                    path.write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8")
                    rows.append(row)
                    break
                except Exception as exc:
                    # Do not log credential-bearing exceptions or automatically repay.
                    row["error_type"] = type(exc).__name__
                row["elapsed_ms"] = round((time.perf_counter() - start) * 1000)
                path.write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8")
                rows.append(row)
                print(
                    json.dumps(
                        {
                            k: row.get(k)
                            for k in (
                                "round",
                                "arm",
                                "status",
                                "passed",
                                "elapsed_ms",
                                "error_type",
                            )
                        }
                    ),
                    flush=True,
                )
            if any(r.get("error_type") in ("BudgetStop", "CallUncertain") for r in rows):
                break
    finally:
        await provider.close()
        summary = {
            "scope": "real_qwen_scope_validator_synthetic_dev",
            "is_end_to_end_graph": False,
            "is_real_dual_database": False,
            "settings_app_mode": "demo",
            "model_provider": "dashscope",
            "timestamp": datetime.now(UTC).isoformat(),
            "freeze_unchanged": snapshot() == freeze["source_hashes"],
            "rows": rows,
            "ledger": ledger.summary(),
        }
        (output / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "completed": sum(r["status"] == "completed" for r in rows),
                    "requests": summary["ledger"]["http_dispatches"],
                    "estimated_yuan": summary["ledger"]["usage_based_estimate_yuan"],
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(main(parser.parse_args()))
