from copy import deepcopy

import pytest

from app.evaluation_metrics import summarize_results
from tests.conftest import account, knowledge_base


def test_refusal_is_excluded_from_answer_scores_but_not_context_scores():
    rows = [
        {
            "metrics": {
                "rejected": False,
                "faithfulness": 0.5,
                "answer_relevancy": 0.0,
                "context_precision": 1.0,
                "context_recall": 1.0,
            }
        },
        {
            "metrics": {
                "rejected": True,
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "context_precision": 0.5,
                "context_recall": 0.0,
            }
        },
        {"status": "missing", "metrics": {"rejected": None}},
    ]
    original = deepcopy(rows)
    result = summarize_results(rows)
    assert rows == original
    assert result["metrics"]["faithfulness"] == 0.5
    assert result["metrics"]["answer_relevancy"] == 0.0
    assert result["metric_counts"]["faithfulness"] == {
        "valid": 1,
        "missing": 1,
        "excluded_refusal": 1,
    }
    assert result["metrics"]["context_precision"] == 0.75
    assert result["metrics"]["context_recall"] == 0.5
    assert result["refusals"] == {"n": 2, "count": 1}


@pytest.mark.parametrize("invalid", [True, "0.9", float("nan"), float("inf"), -0.1, 1.1])
def test_invalid_or_missing_scores_are_not_zero_or_success(invalid):
    result = summarize_results([{"metrics": {"faithfulness": invalid}}])
    assert result["metrics"]["faithfulness"] is None
    assert result["metric_counts"]["faithfulness"]["valid"] == 0
    assert result["metric_counts"]["faithfulness"]["missing"] == 1
    assert result["cost"]["per_unit_yuan"] is None


def test_legacy_elapsed_is_not_mislabeled_as_graph_latency():
    result = summarize_results([{"metrics": {"elapsed_ms": 8000}}])
    assert result["latency"]["graph"] == {"n": 0, "p50_ms": None, "p95_ms": None}
    assert result["latency"]["evaluation_including_judge"]["p95_ms"] == 8000


def test_separate_clocks_and_linear_percentiles():
    rows = [
        {"graph_elapsed_ms": g, "judge_elapsed_ms": j, "metrics": {"elapsed_ms": g + j}}
        for g, j in [(1000, 2000), (2000, 6000), (3000, 10000)]
    ]
    result = summarize_results(rows)
    assert result["latency"]["graph"]["p50_ms"] == 2000
    assert result["latency"]["graph"]["p95_ms"] == 2900
    assert result["latency"]["judge"]["p95_ms"] == 9600


async def empty_evaluation(client):
    headers = await account(client)
    kb = await knowledge_base(client, headers)
    response = await client.post(
        "/api/evaluations",
        headers=headers,
        json={
            "kb_id": kb,
            "cases": [
                {"question": "没有资料的问题", "reference_answer": "无依据", "answerable": False}
            ],
        },
    )
    assert response.status_code == 200
    return headers, response.json()["data"]


async def test_api_and_history_expose_all_four_denominators_and_refusal(client):
    headers, result = await empty_evaluation(client)
    row = result["results"][0]
    assert row["metrics"]["rejected"] is True
    assert row["metrics"]["faithfulness"] is None
    assert row["metrics"]["answer_relevancy"] is None
    assert set(result["metric_counts"]) >= {
        "faithfulness",
        "answer_relevancy",
        "context_precision",
        "context_recall",
    }
    assert result["metric_counts"]["answer_relevancy"]["excluded_refusal"] == 1
    assert result["latency"]["graph"]["n"] == result["latency"]["judge"]["n"] == 1
    restored = await client.get(f"/api/evaluations/{result['id']}", headers=headers)
    restored = restored.json()["data"]
    assert restored["metric_counts"] == result["metric_counts"]
    assert restored["latency"] == result["latency"]
    assert restored["results"][0]["judge"] == row["judge"]


async def test_judge_failure_preserves_graph_result_and_missing_metrics(client, monkeypatch):
    provider = client.app.state.provider
    original = provider.structured

    async def fail_judge(schema, task, payload, **kwargs):
        if task == "evaluation":
            raise ValueError("invalid judge response")
        return await original(schema, task, payload, **kwargs)

    monkeypatch.setattr(provider, "structured", fail_judge)
    _, result = await empty_evaluation(client)
    assert result["status"] == "partial_missing"
    row = result["results"][0]
    assert row["error_stage"] == "judge"
    assert row["answer"] and row["metrics"]["rejected"] is True
    assert row["metrics"]["context_precision"] is None
    assert result["metric_counts"]["context_precision"]["missing"] == 1
    assert result["latency"]["graph"]["n"] == 1


async def test_graph_failure_does_not_become_a_refusal_or_valid_quality_score(client, monkeypatch):
    async def fail_graph(*args, **kwargs):
        raise RuntimeError("graph failed")

    monkeypatch.setattr(client.app.state.agent.graph, "ainvoke", fail_graph)
    _, result = await empty_evaluation(client)
    assert result["results"][0]["error_stage"] == "graph"
    assert result["refusals"] == {"n": 0, "count": 0}
    assert result["metrics"]["refusal_rate"] is None
    assert result["latency"]["graph"]["n"] == 0
    assert result["metric_counts"]["answer_relevancy"]["valid"] == 0
