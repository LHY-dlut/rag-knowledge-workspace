"""Reporting only: saved Judge scores, valid denominators and separate clocks."""

import math
from statistics import mean

PROTOCOL_VERSION = "quality_metrics_reporting_v2"
QUALITY_METRICS = ("faithfulness", "answer_relevancy", "context_precision", "context_recall")
ANSWER_METRICS = {"faithfulness", "answer_relevancy"}
METRICS = (
    "retrieval_precision",
    "retrieval_recall",
    "retrieval_f1",
    "context_recall",
    "context_precision",
    "faithfulness",
    "answer_relevancy",
    "document_recall",
    "context_relevance_fraction",
    "elapsed_ms",
)


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def percentile(values, quantile):
    values = sorted(values)
    position = (len(values) - 1) * quantile
    low, high = math.floor(position), math.ceil(position)
    return values[low] + (values[high] - values[low]) * (position - low)


def timing(values):
    values = [v for v in values if number(v) and v >= 0]
    return {
        "n": len(values),
        "p50_ms": percentile(values, 0.5) if values else None,
        "p95_ms": percentile(values, 0.95) if values else None,
    }


def summarize_results(results):
    """Never mutate historical rows or fill missing scores with zero."""
    aggregate, counts = {}, {}
    for metric in METRICS:
        values, missing, excluded = [], 0, 0
        for row in results:
            metrics = row.get("metrics") or {}
            if metric in ANSWER_METRICS and metrics.get("rejected") is True:
                excluded += 1
                continue
            value = metrics.get(metric)
            if number(value) and (metric == "elapsed_ms" or 0 <= value <= 1):
                values.append(value)
            else:
                missing += 1
        aggregate[metric] = mean(values) if values else None
        counts[metric] = {"valid": len(values), "missing": missing, "excluded_refusal": excluded}
    decisions = [
        r.get("metrics", {}).get("rejected")
        for r in results
        if isinstance(r.get("metrics", {}).get("rejected"), bool)
    ]
    aggregate["refusal_rate"] = sum(decisions) / len(decisions) if decisions else None
    # Refusal rate describes what was returned. Assessing whether to refuse needs a
    # valid final check. Keep old or missing labels out of both match counts.
    errors = sum(bool(row.get("decision_error")) for row in results)
    judged = [row.get("decision_correct") for row in results if not row.get("decision_error")]
    matched = sum(value is True for value in judged)
    mismatched = sum(value is False for value in judged)
    return {
        "decision_counts": {
            "matched": matched,
            "mismatched": mismatched,
            "protocol_errors": errors,
            "unscored": len(judged) - matched - mismatched,
        },
        "metrics": aggregate,
        "metric_counts": counts,
        "metric_protocol_version": PROTOCOL_VERSION,
        "judge_models": sorted(
            {row["judge_model"] for row in results if isinstance(row.get("judge_model"), str)}
        ),
        "refusals": {"n": len(decisions), "count": sum(decisions)},
        "latency": {
            "graph": timing([r.get("graph_elapsed_ms") for r in results]),
            "judge": timing([r.get("judge_elapsed_ms") for r in results]),
            "evaluation_including_judge": timing(
                [r.get("metrics", {}).get("elapsed_ms") for r in results]
            ),
        },
        "cost": {"per_unit_yuan": None, "status": "missing_per_run_usage"},
    }
