"""Distinguish abstention from failure to read the verifier's final output."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from tortoise.queryset import QuerySet

from app.evaluation import decision_error
from app.evaluation_metrics import summarize_results
from app.models import AgentRun, EvaluationRun
from app.providers import CheckProtocolError, GradeProtocolError
from tests.conftest import account, knowledge_base, uploaded


async def test_travel_examples_include_answer_and_abstention(client):
    examples = Path(__file__).resolve().parents[1] / "examples"
    cases = json.loads((examples / "evaluation_cases.json").read_text(encoding="utf-8"))
    headers = await account(client)
    kb = await knowledge_base(client, headers)
    await uploaded(
        client, headers, kb, (examples / "差旅与休假制度.md").read_text(encoding="utf-8")
    )
    response = await client.post(
        "/api/evaluations", headers=headers, json={"kb_id": kb, "cases": cases}
    )
    assert response.status_code == 200
    result = response.json()["data"]
    assert [row["metrics"]["rejected"] for row in result["results"]] == [False, False, True]
    assert result["decision_counts"] == {
        "matched": 3,
        "mismatched": 0,
        "unscored": 0,
        "protocol_errors": 0,
    }


@pytest.mark.parametrize(
    "audit, expected",
    [
        ({"grade_protocol": {"failure_types": ["semantic_support_insufficient"]}}, None),
        (
            {"grade_protocol": {"retry_feedback": {"invalid_evidence": [{"source_id": "S9"}]}}},
            "grade_evidence_invalid",
        ),
        ({"citation_protocol": {"failure_types": ["citation_id_unknown"]}}, "citation_invalid"),
        (
            {"citation_protocol": {"failure_types": ["check_claim_citation_missing"]}},
            "citation_invalid",
        ),
        ({"citation_protocol": {"failure_types": ["check_year_not_in_cited_source"]}}, None),
        ({"citation_protocol": {"evidence_protocol": {"passed": False}}}, "check_evidence_invalid"),
        (
            {"check": SimpleNamespace(passed=False, evidence_protocol={"passed": False})},
            "check_evidence_invalid",
        ),
        ({"check": SimpleNamespace(passed=False, evidence_protocol={"passed": True})}, None),
        ({"light_invalid_outputs": 1, "check_protocol_retries": 1}, None),
    ],
)
def test_only_terminal_protocol_errors_invalidate_a_refusal(audit, expected):
    assert decision_error({"rejected": True, **audit}) == expected
    assert decision_error({"rejected": False, **audit}) is None


def test_decision_counts_partition_legacy_and_current_records():
    rows = [
        {"decision_correct": True},
        {"decision_correct": False},
        {"decision_correct": None, "decision_error": "citation_invalid"},
        {"metrics": {"rejected": True}},
        {"decision_correct": None, "status": "missing"},
    ]
    assert summarize_results(rows)["decision_counts"] == {
        "matched": 1,
        "mismatched": 1,
        "protocol_errors": 1,
        "unscored": 2,
    }


@pytest.mark.parametrize("failed_model", [AgentRun, EvaluationRun])
async def test_transient_persistence_failure_does_not_duplicate_decisions(
    client, monkeypatch, failed_model
):
    headers = await account(client)
    kb = await knowledge_base(client, headers)
    original = QuerySet.update
    fired = False

    def fail_once(self, **fields):
        nonlocal fired
        if self.model is failed_model and not fired:
            fired = True
            raise RuntimeError("simulated write failure")
        return original(self, **fields)

    monkeypatch.setattr(QuerySet, "update", fail_once)
    cases = [
        {"question": q, "reference_answer": "缺少资料", "answerable": False}
        for q in ("第一个问题", "第二个问题")
    ]
    response = await client.post(
        "/api/evaluations", headers=headers, json={"kb_id": kb, "cases": cases}
    )
    assert fired and response.status_code == 200
    live = response.json()["data"]
    saved = (await client.get(f"/api/evaluations/{live['id']}", headers=headers)).json()["data"]
    for result in (live, saved):
        first, second = result["results"]
        assert first["status"] == "missing" and first["error_stage"] == "storage"
        assert second["decision_correct"] is True
        assert result["decision_counts"] == {
            "matched": 1,
            "mismatched": 0,
            "protocol_errors": 0,
            "unscored": 1,
        }


@pytest.mark.parametrize(
    "stage, expected",
    [
        ("grade", "grade_response_invalid"),
        ("check", "check_response_invalid"),
        ("light", "light_response_invalid"),
        ("recovered", None),
    ],
)
async def test_evaluation_and_history_report_final_decision(client, monkeypatch, stage, expected):
    headers = await account(client)
    kb = await knowledge_base(client, headers, {"grade_retry_limit": 1, "check_retry_limit": 1})
    await uploaded(client, headers, kb)
    provider = client.app.state.provider
    original = provider.structured
    attempts = []

    async def answer(schema, task, payload, **kwargs):
        if task == "grade" and stage == "grade":
            raise GradeProtocolError("malformed")
        if task == "check" and stage in {"check", "recovered"}:
            attempts.append(task)
            if stage == "check" or len(attempts) == 1:
                raise CheckProtocolError("malformed")
        return await original(schema, task, payload, **kwargs)

    async def malformed_light(payload):
        return {"checks": []}

    monkeypatch.setattr(provider, "structured", answer)
    if stage == "light":
        monkeypatch.setattr(client.app.state.agent, "check_policy", "light")
        monkeypatch.setattr(provider, "light_check", malformed_light, raising=False)

    case = {
        "question": "出差报销需要哪些材料？",
        "reference_answer": "发票和审批单" if stage == "recovered" else "资料不足",
        "reference_facts": ["发票和审批单"] if stage == "recovered" else [],
        "answerable": stage == "recovered",
    }
    response = await client.post(
        "/api/evaluations", headers=headers, json={"kb_id": kb, "cases": [case]}
    )
    assert response.status_code == 200
    live = response.json()["data"]
    saved = (await client.get(f"/api/evaluations/{live['id']}", headers=headers)).json()["data"]
    if stage == "recovered":
        assert len(attempts) == 2
    for result in (live, saved):
        row = result["results"][0]
        assert row["decision_error"] == expected
        assert row["decision_correct"] is (True if expected is None else None)
        assert row["metrics"]["rejected"] is (expected is not None)
        assert result["metric_counts"]["context_precision"]["valid"] == 1
        assert result["decision_counts"] == {
            "matched": int(expected is None),
            "mismatched": 0,
            "protocol_errors": int(expected is not None),
            "unscored": 0,
        }
