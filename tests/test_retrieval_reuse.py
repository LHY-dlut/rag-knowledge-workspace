"""Same-run retrieval reuse must preserve bounded grade decisions and isolation."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.agent import RAGAgent
from app.chat_jobs import LeaseLost
from app.models import AgentRun, ChatMessage, Document, KnowledgeBase, RunEvent
from app.providers import GradeProtocolError, ProviderError
from app.schemas import (
    Citation,
    GradeAnswerBindingDecision,
    GradeBindingDecision,
    GradeDecision,
    Judgment,
    MetadataFilter,
    RetrievalConfig,
    RetrievalResult,
    RewriteDecision,
)
from tests.conftest import account, knowledge_base, uploaded


def source(text="申请需要发票。", **updates):
    return Citation(
        source_id="S1",
        document_id="document",
        parent_id="parent",
        filename="guide.txt",
        location="第一段",
        content=text,
        child_ids=["child"],
        document_revision=1,
        **updates,
    )


def insufficient():
    return GradeDecision(passed=False, support="insufficient", reason="所问属性缺少证据")


def supported(citation=None, *, limitation=False):
    citation = citation or source()
    return GradeDecision(
        passed=True,
        support="supported_limitation" if limitation else "supported_answer",
        reason="原文支持限定范围内的回应",
        evidence=[
            {
                "source_id": citation.source_id,
                "quote": citation.content,
                "subject": "申请",
                "attribute": "材料或办理时限",
            }
        ],
        answer_scope="仅根据所引用原文回答，不扩大适用范围",
    )


class LocalProvider:
    fingerprint = "local-test:1024"

    def __init__(self, grades, rewrites=()):
        self.grades, self.rewrites = list(grades), list(rewrites)
        self.calls, self.generated = [], 0

    async def structured(self, schema, task, payload):
        self.calls.append((task, deepcopy(payload)))
        if task == "grade":
            result = self.grades.pop(0) if len(self.grades) > 1 else self.grades[0]
            if isinstance(result, Exception):
                raise result
            return result.model_copy(deep=True)
        if task == "rewrite":
            query = self.rewrites.pop(0) if self.rewrites else payload["query"]
            return RewriteDecision(standalone_query=query)
        if task == "grade_binding":
            return GradeBindingDecision(
                subject_matches=True,
                attribute_matches=True,
                explicit_limitation=True,
                scope_supported=True,
                reason="所问主体与属性有明确限定依据",
            )
        assert task == "check"
        return Judgment(passed=True, reason="本地固定事实核验结果")

    async def stream_answer(self, query, sources, feedback, prompt):
        self.generated += 1
        yield sources[0]["content"] + "[" + sources[0]["source_id"] + "]"


class LocalRetriever:
    def __init__(self, results=None):
        self.results = results or [RetrievalResult(sources=[source()])]
        self.calls = []

    async def retrieve(self, **kwargs):
        self.calls.append(deepcopy(kwargs))
        result = self.results[min(len(self.calls) - 1, len(self.results) - 1)]
        if isinstance(result, BaseException):
            raise result
        return result.model_copy(deep=True)


class RecordedAgent(RAGAgent):
    """Keep real graph nodes/edges; replace persistence and live DB snapshot only."""

    def __init__(self, *args):
        self.updates = []
        self.snapshot = {"revision": 1, "documents": [["document", 1]]}
        self.snapshot_calls = 0
        super().__init__(*args)

    def _wrap(self, name, function):
        async def record(state):
            update = await function(state)
            self.updates.append((name, self._summary(update)))
            return update

        return record

    async def route(self, state):
        return {"route": "knowledge"}

    async def _retrieval_snapshot(self, state):
        self.snapshot_calls += 1
        return deepcopy(self.snapshot)


def state(config=None, mode="agent"):
    return {
        "run_id": "reuse-test",
        "owner_id": "owner",
        "kb": SimpleNamespace(
            id="kb", revision=1, config=RetrievalConfig.model_validate(config or {}).model_dump()
        ),
        "query": "申请需要什么材料？",
        "history": [],
        "filters": MetadataFilter(),
        "mode": mode,
        "grade_retries": 0,
        "check_retries": 0,
    }


async def run_graph(monkeypatch, grades, *, results=None, rewrites=(), config=None, mode="agent"):
    async def no_template(**kwargs):
        return None

    monkeypatch.setattr("app.agent.PromptTemplate.get_or_none", no_template)
    provider, retriever = LocalProvider(grades, rewrites), LocalRetriever(results)
    agent = RecordedAgent(provider, retriever)
    final = await agent.graph.ainvoke(state(config, mode), config={"recursion_limit": 64})
    return final, provider, retriever, agent


async def test_insufficient_keeps_all_grade_rounds_but_only_one_retrieval(monkeypatch):
    final, provider, retriever, agent = await run_graph(monkeypatch, [insufficient()])
    assert final["rejected"] and final["grade_retries"] == 3 and provider.generated == 0
    assert len(retriever.calls) == 1
    assert [task for task, _ in provider.calls] == ["grade"] * 4
    assert [n for n, _ in agent.updates].count("retrieve") == 4
    assert agent.snapshot_calls == 4
    assert final["retrieval_reuse"]["retrieval_calls"] == 1
    assert final["retrieval_reuse"]["cache_hits"] == 3


async def test_semantic_rejudgment_can_still_publish_under_same_evidence(monkeypatch):
    final, provider, retriever, _ = await run_graph(monkeypatch, [insufficient(), supported()])
    assert len(retriever.calls) == 1 and final["grade_retries"] == 1
    assert [task for task, _ in provider.calls] == ["grade", "grade", "check"]
    assert not final["rejected"] and final["answer"] == "申请需要发票。[S1]"


async def test_binding_rejection_keeps_bounded_rejudgment(monkeypatch):
    original = LocalProvider.structured
    monkeypatch.setattr(LocalProvider, "supports_answer_binding", True, raising=False)
    bindings = []

    async def binding(self, schema, task, payload):
        if task == "grade_answer_binding":
            self.calls.append((task, deepcopy(payload)))
            bindings.append(payload)
            return GradeAnswerBindingDecision(
                subject_attribute_pairs_supported=True,
                question_requirements_covered=len(bindings) > 1,
                conditions_preserved=True,
                scope_supported=len(bindings) > 1,
                reason="独立绑定判断的冻结响应",
            )
        return await original(self, schema, task, payload)

    monkeypatch.setattr(LocalProvider, "structured", binding)
    final, provider, retriever, _ = await run_graph(monkeypatch, [supported()])
    assert len(retriever.calls) == 1 and len(bindings) == 2
    assert not final["rejected"] and provider.generated == 1


@pytest.mark.parametrize("failure", ["schema", "citation"])
async def test_protocol_correction_retains_feedback_with_reused_sources(monkeypatch, failure):
    first = GradeProtocolError("invalid structure") if failure == "schema" else supported()
    if failure == "citation":
        first.evidence[0].source_id = "S999"
    final, provider, retriever, _ = await run_graph(monkeypatch, [first, supported()])
    assert len(retriever.calls) == 1 and not final["rejected"]
    grades = [p for task, p in provider.calls if task == "grade"]
    assert len(grades) == 2 and grades[0]["sources"] == grades[1]["sources"]
    assert grades[1]["protocol_feedback"]


async def test_permanent_schema_failure_keeps_original_limit(monkeypatch):
    final, provider, retriever, _ = await run_graph(monkeypatch, [GradeProtocolError("schema")])
    assert len(retriever.calls) == 1 and final["grade_retries"] == 3
    assert sum(t == "grade" for t, _ in provider.calls) == 4
    assert final["rejected"] and provider.generated == 0


@pytest.mark.parametrize("same_query", [False, True])
async def test_rewrite_is_not_bypassed_and_changed_query_does_not_reuse(monkeypatch, same_query):
    queries = ["申请需要什么材料？", "申请需要什么材料？" if same_query else "申请材料清单"]
    final, provider, retriever, _ = await run_graph(
        monkeypatch,
        [insufficient(), supported()],
        rewrites=queries,
        config={"query_rewrite": True},
    )
    assert len(retriever.calls) == (1 if same_query else 2)
    assert [t for t, _ in provider.calls].count("rewrite") == 2
    assert not final["rejected"]


@pytest.mark.parametrize("limitation", [False, True])
async def test_first_pass_direct_and_limitation_answers_unchanged(monkeypatch, limitation):
    citation = source("管理办法明确未规定办理时限。" if limitation else "申请需要发票。")
    final, provider, retriever, _ = await run_graph(
        monkeypatch,
        [supported(citation, limitation=limitation)],
        results=[RetrievalResult(sources=[citation])],
    )
    assert not final["rejected"] and provider.generated == len(retriever.calls) == 1


async def test_empty_retrieval_reused_without_inventing_evidence_or_grade(monkeypatch):
    final, provider, retriever, _ = await run_graph(monkeypatch, [], results=[RetrievalResult()])
    assert final["rejected"] and final["grade_retries"] == 3
    assert len(retriever.calls) == 1 and not provider.calls
    assert not final["retrieval"].sources


async def test_rag_mode_stays_single_pass(monkeypatch):
    final, provider, retriever, _ = await run_graph(monkeypatch, [insufficient()], mode="rag")
    assert final["rejected"] and final["grade_retries"] == 0
    assert len(retriever.calls) == len(provider.calls) == 1


@pytest.mark.parametrize(
    "change",
    [
        "run",
        "owner",
        "kb",
        "revision",
        "filters",
        "parameters",
        "query",
        "query_order",
        "hyde",
        "embedding",
        "live_version",
        "ready_documents",
    ],
)
async def test_changed_scope_or_plan_cannot_reuse_previous_result(change):
    provider, retriever = LocalProvider([]), LocalRetriever()
    agent, current = RecordedAgent(provider, retriever), state()
    current.update(await agent.rewrite(current))
    current.update(await agent.retrieve(current))
    if change == "run":
        current["run_id"] = "different-run"
    elif change == "owner":
        current["owner_id"] = "different-owner"
    elif change == "kb":
        current["kb"].id = "different-kb"
    elif change == "revision":
        current["kb"].revision += 1
    elif change == "filters":
        current["filters"] = MetadataFilter(tags=["另一范围"])
    elif change == "parameters":
        current["kb"].config["context_chars"] = 500
    elif change == "query":
        current["standalone_query"] = "申请材料清单"
    elif change == "query_order":
        current["queries"] = ["第二个检索问题", current["query"]]
    elif change == "hyde":
        current["kb"].config["hyde"] = True
        current["hypothetical_document"] = "不同的检索假设"
    elif change == "embedding":
        provider.fingerprint = "other-embedding:1024"
    elif change == "live_version":
        agent.snapshot["documents"][0][1] += 1
    else:
        agent.snapshot["documents"].append(["new-document", 1])
    current.update(await agent.retrieve(current))
    assert len(retriever.calls) == 2
    assert not current["retrieval_reuse"]["cache_hit"]


async def test_same_agent_instance_cannot_reuse_across_independent_states():
    retriever = LocalRetriever()
    agent = RecordedAgent(LocalProvider([]), retriever)
    for _ in range(2):
        fresh = state()
        fresh.update(await agent.rewrite(fresh))
        await agent.retrieve(fresh)
    assert len(retriever.calls) == 2


async def test_failed_retrieval_is_not_cached():
    retriever = LocalRetriever([ProviderError("HTTP 502"), RetrievalResult(sources=[source()])])
    agent, current = RecordedAgent(LocalProvider([]), retriever), state()
    current.update(await agent.rewrite(current))
    with pytest.raises(ProviderError, match="HTTP 502"):
        await agent.retrieve(current)
    current.update(await agent.retrieve(current))
    assert len(retriever.calls) == 2 and not current["retrieval_reuse"]["cache_hit"]


async def test_grade_network_error_still_propagates(monkeypatch):
    with pytest.raises(ProviderError, match="HTTP 502"):
        await run_graph(monkeypatch, [ProviderError("HTTP 502")])


async def test_live_document_change_invalidates_reuse_without_mutating_kb_snapshot(client):
    headers = await account(client)
    kb_id = await knowledge_base(client, headers)
    doc = await uploaded(client, headers, kb_id)
    kb = await KnowledgeBase.get(id=kb_id)
    agent = client.app.state.agent
    current = {**state(), "kb": kb, "owner_id": kb.owner_id, "query": "报销"}
    current.update(await agent.rewrite(current))
    current.update(await agent.retrieve(current))
    assert current["retrieval"].sources
    current.update(await agent.retrieve(current))
    assert current["retrieval_reuse"]["cache_hit"]
    await Document.filter(id=doc).update(status="failed")
    current.update(await agent.retrieve(current))
    assert not current["retrieval_reuse"]["cache_hit"]
    assert not current["retrieval"].sources and not current["retrieval"].candidates


async def test_live_owner_check_is_not_bypassed_by_reuse(client):
    headers = await account(client)
    kb_id = await knowledge_base(client, headers)
    await uploaded(client, headers, kb_id)
    kb = await KnowledgeBase.get(id=kb_id)
    agent = client.app.state.agent
    current = {**state(), "kb": kb, "owner_id": kb.owner_id}
    current.update(await agent.rewrite(current))
    current.update(await agent.retrieve(current))
    await KnowledgeBase.filter(id=kb_id).update(owner_id="another-owner")
    with pytest.raises(ValueError, match="知识库"):
        await agent.retrieve(current)


@pytest.mark.integration
async def test_real_dual_db_reuse_saves_retrieval_work_without_skipping_grade(
    dual_client, monkeypatch
):
    client = dual_client
    headers = await account(client)
    kb_id = await knowledge_base(client, headers, {"rerank": True})
    await uploaded(client, headers, kb_id)
    provider, retriever = client.app.state.provider, client.app.state.retriever
    counts = {"embed": 0, "rerank": 0, "grade": 0, "dense": 0}
    original_structured = provider.structured

    def count_call(name, function):
        async def counted(*args, **kwargs):
            counts[name] += 1
            return await function(*args, **kwargs)

        return counted

    async def grade(schema, task, payload):
        if task == "grade":
            counts["grade"] += 1
            return insufficient()
        return await original_structured(schema, task, payload)

    monkeypatch.setattr(provider, "embed", count_call("embed", provider.embed))
    monkeypatch.setattr(provider, "rerank", count_call("rerank", provider.rerank))
    monkeypatch.setattr(retriever.store, "dense", count_call("dense", retriever.store.dense))
    monkeypatch.setattr(provider, "structured", grade)
    response = await client.post(
        "/api/chat/runs",
        headers=headers,
        json={"kb_id": kb_id, "query": "报销需要什么材料？"},
    )
    run_id = response.json()["data"]["run_id"]
    await client.app.state.chat_worker.tick()
    run = await AgentRun.get(id=run_id)
    assert run.status == "completed" and run.grade_retries == 3
    assert counts == {"embed": 1, "rerank": 1, "grade": 4, "dense": 1}
    assert not run.citations and "暂无足够依据" in run.answer


@pytest.mark.integration
@pytest.mark.parametrize("invalidation", ["cancelled", "lease_expired"])
async def test_real_dual_db_reuse_cannot_publish_after_invalidation(
    dual_client,
    monkeypatch,
    invalidation,
):
    client = dual_client
    headers = await account(client)
    kb_id = await knowledge_base(client, headers)
    await uploaded(client, headers, kb_id)
    provider, retriever = client.app.state.provider, client.app.state.retriever
    original_structured, original_retrieve = provider.structured, retriever.retrieve
    response = await client.post(
        "/api/chat/runs",
        headers=headers,
        json={"kb_id": kb_id, "query": "报销需要什么材料？"},
    )
    run = await AgentRun.get(id=response.json()["data"]["run_id"])
    worker = client.app.state.chat_worker
    run.status, run.lease_owner = "running", worker.id
    run.lease_until = datetime.now(UTC) + timedelta(seconds=60)
    await run.save()
    grade_calls = retrieval_calls = 0

    async def retrieve(**kwargs):
        nonlocal retrieval_calls
        retrieval_calls += 1
        return await original_retrieve(**kwargs)

    async def grade(schema, task, payload):
        nonlocal grade_calls
        if task == "grade":
            grade_calls += 1
            if grade_calls == 1:
                return insufficient()
            if invalidation == "cancelled":
                await AgentRun.filter(id=run.id).update(status="cancelled")
            else:
                await AgentRun.filter(id=run.id).update(
                    lease_until=datetime.now(UTC) - timedelta(seconds=1),
                )
        return await original_structured(schema, task, payload)

    monkeypatch.setattr(provider, "structured", grade)
    monkeypatch.setattr(retriever, "retrieve", retrieve)
    with pytest.raises(LeaseLost):
        await worker._execute(run)
    assert retrieval_calls == 1 and grade_calls == 2
    assert not await ChatMessage.filter(run_id=run.id, accepted=True).exists()
    assert not await RunEvent.filter(run_id=run.id, name__in=["token", "done"]).exists()
