"""Exercise the public HTTP and worker contracts without a model credential."""

import asyncio

import pytest

from app.models import Document, GeneratedArtifact, RunEvent
from app.schemas import EvaluationCase
from tests.conftest import account, knowledge_base, parse_events, uploaded


async def ask(client, headers, kb, question, **fields):
    response = await client.post(
        "/api/chat/runs",
        headers=headers,
        json={"kb_id": kb, "query": question, **fields},
    )
    assert response.status_code == 202, response.text
    run = response.json()["data"]
    url = "/api/runs/" + run["run_id"]
    # The demo API owns a chat worker. Wait for its durable terminal event.
    async with asyncio.timeout(20):
        events = parse_events(await client.get(url + "/events", headers=headers))
    status = (await client.get(url, headers=headers)).json()["data"]
    assert status["status"] == "completed", status["error"]
    streamed = [
        (step["ordinal"], step["node"])
        for event, step in events
        if event == "agent_step" and step["status"] == "completed"
    ]
    assert streamed == [(step["ordinal"], step["node"]) for step in status["steps"]]
    assert events[-1][0] == "done"
    assert events[-1][1]["artifact_review"] == status["artifact_review"]
    return url, status


@pytest.mark.parametrize("candidate_k", [1, 16])
async def test_supervisor_adaptive_grade_keeps_check_and_respects_query_scope(
    client, monkeypatch, candidate_k
):
    headers = await account(client)
    kb = await knowledge_base(
        client,
        headers,
        {
            "adaptive_grade": True,
            "structured_filters": True,
            "context_k": 1,
            "candidate_k": candidate_k,
        },
    )
    doc = await uploaded(client, headers, kb, "星河项目的代号是青松。", "x10-guide.md")
    await uploaded(client, headers, kb, "星河项目的代号是蓝天。", "x20-guide.md")
    calls = []
    original = client.app.state.provider.structured

    async def record(schema, task, payload):
        calls.append(task)
        return await original(schema, task, payload)

    monkeypatch.setattr(client.app.state.provider, "structured", record)
    _, result = await ask(client, headers, kb, "文件:X10 类型:md 星河项目的代号是什么？")
    assert "青松" in result["answer"] and not result["rejected"]
    assert {s["document_id"] for s in result["citations"]} == {doc}
    assert "grade" not in calls and "check" in calls
    outputs = [s["output_summary"] for s in result["steps"]]
    assert [o["worker"] for o in outputs if "worker" in o] == ["retrieval_worker", "generate"]
    assert [o["grade_policy"]["decision"] for o in outputs if "grade_policy" in o] == ["direct"]
    # Even with room for just one final source, the two candidates conflict.
    await ask(client, headers, kb, "星河项目的代号是什么？")
    assert "grade" in calls
    for endpoint in ["/api/chat/runs", "/api/retrieval/debug"]:
        invalid = await client.post(
            endpoint, headers=headers, json={"kb_id": kb, "query": "类型:pdf 类型:md 冲突"}
        )
        assert invalid.status_code == 422


async def test_supervisor_mcp_and_disabled_tool(client, monkeypatch):
    headers = await account(client)
    kb = await knowledge_base(client, headers)
    monkeypatch.setattr(client.app.state.agent, "tool_transport", "mcp")
    _, result = await ask(client, headers, kb, "计算 6*7")
    assert result["answer"].endswith("42")
    assert [s["node"] for s in result["steps"]] == ["route", "supervisor", "authorize", "tool"]
    assert result["steps"][-1]["output_summary"]["tool_transport"] == "mcp"
    await client.put("/api/tools/calculator?enabled=false", headers=headers)
    _, result = await ask(client, headers, kb, "计算 6*7")
    assert result["rejected"]
    assert all(s["node"] != "tool" for s in result["steps"])


async def pending(client):
    headers = await account(client)
    kb = await knowledge_base(client, headers)
    doc = await uploaded(client, headers, kb, "河岸监测共有17支巡检队参与。")
    url, result = await ask(
        client, headers, kb, "河岸监测巡检队参与情况？", output_type="report", review_artifacts=True
    )
    assert not result["artifacts"] and not result["rejected"]
    assert result["artifact_review"] == {"type": "report", "status": "pending"}
    assert await GeneratedArtifact.all().count() == 0
    return headers, doc, url, result


async def test_review_survives_refresh_and_only_creates_one_report(client):
    headers, _, url, result = await pending(client)
    history_url = f"/api/conversations/{result['conversation_id']}/messages"
    history = (await client.get(history_url, headers=headers)).json()["data"]
    assert history[-1]["artifact_review"]["status"] == "pending"
    review_url = url + "/artifact-review"
    other = await account(client, "another")
    assert (
        await client.post(review_url, headers=other, json={"approved": True})
    ).status_code == 404
    bypass = await client.post(
        url + "/artifacts", headers=headers, json={"type": "report", "confirmed": True}
    )
    assert bypass.status_code == 409
    approvals = await asyncio.gather(
        *(client.post(review_url, headers=headers, json={"approved": True}) for _ in range(2))
    )
    assert all(r.status_code == 200 for r in approvals)
    assert len({r.json()["data"]["artifact"]["id"] for r in approvals}) == 1
    assert await GeneratedArtifact.all().count() == 1
    assert await RunEvent.filter(run_id=result["id"], name="artifact_ready").count() == 1
    history = (await client.get(history_url, headers=headers)).json()["data"]
    assert history[-1]["artifact_review"]["status"] == "approved"
    assert len(history[-1]["artifacts"]) == 1
    assert (
        await client.post(review_url, headers=headers, json={"approved": False})
    ).status_code == 409


@pytest.mark.parametrize("stale", [True, False])
async def test_review_declined_or_stale_cannot_create_artifacts(client, stale):
    headers, doc, url, result = await pending(client)
    review_url = url + "/artifact-review"
    if stale:
        await Document.filter(id=doc).update(index_revision=998)
    else:
        for _ in range(2):
            decline = await client.post(review_url, headers=headers, json={"approved": False})
            assert decline.json()["data"]["artifact_review"]["status"] == "declined"
    assert (
        await client.post(review_url, headers=headers, json={"approved": True})
    ).status_code == 409
    status = (await client.get(url, headers=headers)).json()["data"]
    assert status["artifact_review"]["status"] == ("pending" if stale else "declined")
    assert await GeneratedArtifact.filter(run_id=result["id"]).count() == 0


async def test_refusal_feedback_preserves_filter_and_can_replay(client):
    headers = await account(client)
    kb = await knowledge_base(client, headers, {"grade_retry_limit": 0, "structured_filters": True})
    await uploaded(client, headers, kb)
    url, result = await ask(client, headers, kb, "标签:未公开 出差报销政策是什么？", mode="rag")
    assert result["rejected"]
    await client.put(url + "/feedback", headers=headers, json={"helpful": False})
    response = await client.post(
        "/api/datasets/from-feedback",
        headers=headers,
        json={"run_id": result["id"], "answerable": False, "reference_answer": "限定范围内无证据"},
    )
    assert response.status_code == 201, response.text
    cases = response.json()["data"]["cases"]
    assert cases[0]["filters"]["tags"] == ["未公开"]
    assert cases[0]["question"] == "出差报销政策是什么？"
    assert cases[0]["source_mode"] == "rag"
    saved = await client.put(f"/api/knowledge-bases/{kb}/config", headers=headers, json={})
    assert saved.status_code == 200
    replay = await client.post(
        "/api/evaluations",
        headers=headers,
        json={"kb_id": kb, "cases": cases, "mode": cases[0]["source_mode"]},
    )
    row = replay.json()["data"]["results"][0]
    assert row["answerable"] is False and row["decision_correct"] is True
    assert row["mode"] == "rag"
    assert row["metrics"]["rejected"] is True and row["sources"] == []


async def test_adaptive_empty_scope_stops_before_repeating_retrieve(client):
    headers = await account(client)
    kb = await knowledge_base(client, headers, {"adaptive_grade": True})
    await uploaded(client, headers, kb)
    _, result = await ask(client, headers, kb, "申请需要发票吗？", filters={"tags": ["其他"]})
    nodes = [step["node"] for step in result["steps"]]
    assert result["rejected"] and nodes.count("retrieve") == 1
    assert "generate" not in nodes and result["grade_retries"] == 0


def test_regression_accepts_long_chat_history():
    case = EvaluationCase(
        question="申请需要什么材料？",
        reference_answer="发票",
        reference_facts=["发票"],
        history=[{"role": "assistant", "content": "答" * 5001}],
    )
    assert len(case.history[0].content) == 5001
