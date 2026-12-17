"""Exercise optional research paths using the real graph, SQLite and isolated stdio."""

import json

import httpx
import pytest

from app.mcp_tools import call_mcp_tool
from app.models import TopicMemory
from app.providers import DashScopeProvider
from app.relation_graph import context_order, walk
from app.schemas import Candidate, EvidenceReview, GradeDecision, ResearchPlan
from tests.conftest import account, knowledge_base, uploaded
from tests.test_providers_parsers import remote_settings
from tests.test_supervisor_flow import ask


async def test_memory_scope_update_and_removal(client):
    user, stranger = await account(client), await account(client, "stranger")
    kb, other = await knowledge_base(client, user), await knowledge_base(client, user)
    endpoint = f"/api/knowledge-bases/{kb}/memories"
    body = {"alias": "主线", "subject": "蓝天计划"}
    assert (await client.put(endpoint, headers=stranger, json=body)).status_code == 404
    assert (
        await client.put(endpoint, headers=user, json={**body, "subject": "标签:绝密"})
    ).status_code == 422
    first = (await client.put(endpoint, headers=user, json=body)).json()["data"]
    query = "@{主线}的代号是什么？"
    denied = await client.post(
        "/api/chat/runs", headers=user, json={"kb_id": other, "query": query}
    )
    assert denied.status_code == 422
    await uploaded(client, user, kb, "蓝天计划的代号是远山。星河项目的代号是青松。")
    _, original = await ask(client, user, kb, query)
    assert "远山" in original["answer"]
    await client.put(endpoint, headers=user, json={**body, "subject": "星河项目"})
    values = (await client.get(endpoint, headers=user)).json()["data"]
    assert len(values) == 1 and values[0]["id"] == first["id"]
    _, fresh = await ask(client, user, kb, query)
    assert fresh["conversation_id"] != original["conversation_id"]
    assert "青松" in fresh["answer"]
    assert fresh["steps"][0]["output_summary"]["memory_keys"] == ["主线"]
    assert (await client.delete(endpoint + "/" + first["id"], headers=stranger)).status_code == 404
    assert (await client.delete(endpoint + "/" + first["id"], headers=user)).status_code == 200
    assert not await TopicMemory.all().count()
    missing = await client.post("/api/chat/runs", headers=user, json={"kb_id": kb, "query": query})
    assert missing.status_code == 422


async def test_graph_citations_and_authorized_subgraph(client):
    user = await account(client)
    kb = await knowledge_base(
        client,
        user,
        {
            "multi_agent": True,
            "graph_retrieval": True,
            "hybrid": False,
            "top_k": 2,
            "context_k": 2,
            "cosine_threshold": 1.0,
        },
    )
    d1 = await uploaded(client, user, kb, "星河项目的负责团队是青松小组。", "project.md")
    d2 = await uploaded(client, user, kb, "青松小组的负责人是林岚。", "team.md")
    question = "星河项目的负责团队是谁？该团队的负责人是谁？"
    _, result = await ask(client, user, kb, question)
    nodes = [s["node"] for s in result["steps"]]
    assert (
        nodes.index("planner_agent")
        < nodes.index("retrieve")
        < nodes.index("analyst_agent")
        < nodes.index("grade")
        < nodes.index("check")
    )
    assert not result["rejected"] and "林岚" in result["answer"]
    assert {s["document_id"] for s in result["citations"]} == {d1, d2}
    steps = {s["node"]: s["output_summary"] for s in result["steps"]}
    path = steps["retrieve"]["retrieval"]["graph_paths"][0]
    assert [e["target"] for e in path] == ["青松小组", "林岚"]
    assert len(steps["planner_agent"]["research_questions"]) == 2
    _, limited = await ask(client, user, kb, question, filters={"document_ids": [d1]})
    assert "林岚" not in str(limited) and d2 not in str(limited)
    _, rag = await ask(client, user, kb, question, mode="rag")
    assert all(s["node"] not in {"planner_agent", "analyst_agent"} for s in rag["steps"])
    response = await client.get(f"/api/documents/{d2}/chunks", headers=user)
    assert response.status_code == 200
    parent = response.json()["data"][0]["id"]
    edit = await client.put(
        f"/api/chunks/{parent}", headers=user, json={"content": "青松小组的负责人是陈明。"}
    )
    assert edit.status_code == 202
    await client.app.state.worker.tick()
    _, updated = await ask(client, user, kb, question)
    assert "陈明" in updated["answer"] and "林岚" not in str(updated)


@pytest.mark.parametrize("limit,source,expected", [(0, "S1", 1), (1, "S1", 2), (3, "S9", 1)])
async def test_analyst_refines_once_within_budget(client, monkeypatch, limit, source, expected):
    user = await account(client)
    kb = await knowledge_base(client, user, {"multi_agent": True, "grade_retry_limit": limit})
    await uploaded(client, user, kb, "星河项目的负责团队是青松小组。")
    provider = client.app.state.provider
    original = provider.structured

    async def structured(schema, task, payload):
        if task == "evidence_review":
            return EvidenceReview(source_ids=[source], followup="青松小组的负责人")
        return await original(schema, task, payload)

    monkeypatch.setattr(provider, "structured", structured)
    _, result = await ask(client, user, kb, "星河项目的负责团队是谁？")
    nodes = [s["node"] for s in result["steps"]]
    assert nodes.count("retrieve") == expected and nodes.count("analyst_agent") == 1
    assert nodes.count("grade") == 1 and nodes.count("check") == 1
    if expected == 2:
        assert (
            "青松小组的负责人"
            in [
                s["output_summary"]["retrieval"]["queries"]
                for s in result["steps"]
                if s["node"] == "retrieve"
            ][-1]
        )


@pytest.mark.parametrize(
    "name,query,answer",
    [
        ("days_between", "相隔 2024-02-28 2024-03-01", "2 天"),
        ("convert_unit", "换算 1.25 亿元 到 万元", "12500 万元"),
    ],
)
async def test_scoped_tool_parity_and_permissions(client, monkeypatch, name, query, answer):
    headers = await account(client)
    kb = await knowledge_base(client, headers)
    for transport in ["local", "mcp"]:
        monkeypatch.setattr(client.app.state.agent, "tool_transport", transport)
        _, result = await ask(client, headers, kb, query)
        assert result["answer"].endswith(answer)
    await client.put(f"/api/tools/{name}?enabled=false", headers=headers)
    _, result = await ask(client, headers, kb, query)
    assert result["rejected"] and all(s["node"] != "tool" for s in result["steps"])
    assert (
        await client.put("/api/tools/search_knowledge?enabled=false", headers=headers)
    ).status_code == 404


@pytest.mark.parametrize("rewrite", [False, True])
async def test_failed_grade_keeps_plan_and_reuses_followup(client, monkeypatch, rewrite):
    headers = await account(client)
    kb = await knowledge_base(client, headers, {"multi_agent": True, "query_rewrite": rewrite})
    await uploaded(client, headers, kb, "星河项目的负责团队是青松小组。")
    provider = client.app.state.provider
    original = provider.structured

    async def structured(schema, task, payload):
        if task == "evidence_review":
            return EvidenceReview(source_ids=["S1"], followup="青松小组的负责人")
        if task == "grade":
            return GradeDecision(passed=False, support="insufficient", reason="未给出负责人")
        return await original(schema, task, payload)

    monkeypatch.setattr(provider, "structured", structured)
    _, result = await ask(client, headers, kb, "星河项目的负责团队是谁？该团队的负责人是谁？")
    nodes = [s["node"] for s in result["steps"]]
    assert result["rejected"] and nodes.count("planner_agent") == nodes.count("analyst_agent") == 1
    rounds = [s["output_summary"] for s in result["steps"] if s["node"] == "retrieve"]
    assert [r["retrieval_reuse"]["cache_hit"] for r in rounds] == [False, False, True, True]
    assert all("青松小组的负责人" in r["retrieval"]["queries"] for r in rounds[1:])


def test_graph_table_stops_at_two_edges_and_skips_cycles():
    child = Candidate(
        id="x",
        parent_id="p",
        owner_id="u",
        kb_id="k",
        doc_id="d",
        embedding_fingerprint="f",
        content="| 主体 | 关系 | 客体 |\n星河项目 | 交付方 | 青松小组\n青松小组 | 维护 | 星河项目\n青松小组 | 负责人 | 林岚\n林岚 | 所在地 | 北京",
    )
    ranking, paths = walk([child], "星河项目的交付方负责人是谁？")
    assert ranking == [child]
    assert [[edge.target for edge in path] for path in paths] == [
        ["青松小组", "林岚"],
        ["青松小组"],
    ]


def test_context_order_needs_a_unique_continuation_and_preserves_rank_cutoffs():
    def chunk(key, text):
        return Candidate(
            id=key,
            parent_id=key,
            owner_id="u",
            kb_id="k",
            doc_id=key,
            embedding_fingerprint="f",
            content=text,
        )

    facts = [
        chunk("assignment", "星河项目的负责团队是青松小组。"),
        chunk("noise", "下次再讨论负责人。"),
        chunk("people", "青松小组的负责人是林岚。"),
    ]
    query = "星河项目的负责团队是谁？该团队的负责人是谁？"
    _, paths = walk(facts, query)
    assert context_order(facts, paths, query, 2) == [facts[0], facts[2], facts[1]]
    assert context_order(facts, paths, query, 1) == facts
    reordered = [facts[1], facts[2], facts[0]]
    assert context_order(reordered, paths, query, 2) == reordered
    assert context_order(facts, paths, "星河项目的负责团队是谁？", 2) == facts
    assert context_order(facts[:2], paths, query, 2) == facts[:2]
    conflict = chunk("other", "青松小组的负责人是赵武。")
    _, competing = walk([*facts, conflict], query)
    assert context_order(facts, competing, query, 2) == facts


async def test_roles_use_separate_structured_requests_without_network():
    requests = []
    replies = [{"questions": ["团队是谁"]}, {"source_ids": ["S1"], "followup": "青松小组负责人"}]

    async def handle(request):
        messages = json.loads(request.content)["messages"]
        requests.append(messages)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(replies[len(requests) - 1])}}]},
        )

    provider = DashScopeProvider(remote_settings(), httpx.MockTransport(handle))
    try:
        query = {"query": "项目团队的负责人是谁"}
        plan = await provider.structured(ResearchPlan, "research_plan", query)
        review = await provider.structured(
            EvidenceReview,
            "evidence_review",
            {**query, "questions": plan.questions, "sources": {"S1": "负责团队是青松小组。"}},
        )
        assert review.followup == "青松小组负责人"
        assert (
            "检索规划员" in requests[0][0]["content"] and "独立查证员" in requests[1][0]["content"]
        )
        assert json.loads(requests[0][1]["content"]) == query
        assert json.loads(requests[1][1]["content"])["sources"] == {"S1": "负责团队是青松小组。"}
    finally:
        await provider.close()


async def test_mcp_rejects_cross_dimension_and_invalid_dates():
    with pytest.raises(ValueError):
        await call_mcp_tool("convert_unit", {"value": "10", "source": "元", "target": "吨"})
    with pytest.raises(ValueError):
        await call_mcp_tool("days_between", {"start": "2025-02-29", "end": "2025-03-01"})
