from types import SimpleNamespace

from app.context_projection import child_bounds, context_allocation, context_window
from app.retrieval import AdvancedRetrieverPipeline
from app.schemas import Candidate, RetrievalConfig
from app.settings import Settings


def child(text, start, end, id="hit", parent="parent"):
    return Candidate(
        id=id,
        owner_id="owner",
        kb_id="kb",
        doc_id="doc",
        parent_id=parent,
        content=text[start:end],
        embedding_fingerprint="fp",
        cosine_score=0.9,
        metadata={"child_start": start, "child_end": end},
    )


def test_tail_evidence_survives_without_changing_original_text():
    text = "背景。" * 300 + "维修仅在审批后执行，不保证次日完成。" + "附注。" * 100
    start = text.index("维修")
    hit = child(text, start, start + len("维修仅在审批后执行，不保证次日完成。"))
    projected, a, b, ids = context_window(text, [hit], 200)
    assert hit.content not in text[:200]
    assert hit.content in projected and ids == [hit.id]
    assert projected == text[a:b] and len(projected) == 200


def test_nearby_hits_are_retained_but_distant_hit_not_falsely_attributed():
    text = "甲" * 1000
    hits = [child(text, 800, 820, "one"), child(text, 840, 860, "two"), child(text, 0, 20, "far")]
    projected, a, b, ids = context_window(text, hits, 100)
    assert ids == ["one", "two"] and projected == text[a:b]


def test_invalid_boolean_offsets_and_ambiguous_legacy_match_never_guess():
    hit = child("规则。规则。", 0, 3)
    hit.metadata = {"child_start": False, "child_end": 3}
    assert child_bounds("规则。规则。", hit) is None
    assert context_window("规则。规则。", [hit], 3)[3] == []


def test_legacy_unique_content_can_be_located():
    hit = child("背景。唯一证据。", 3, 8)
    hit.metadata = {}
    assert child_bounds("背景。唯一证据。", hit) == (3, 8)


def test_insufficient_budget_does_not_claim_complete_child():
    text = "背景。" * 100 + "条件与事实。" * 30
    hit = child(text, 300, len(text))
    projected, a, b, ids = context_window(text, [hit], 50)
    assert len(projected) == 50 and projected == text[a:b] and ids == []


def test_full_text_and_zero_budget_are_preserved():
    text = "条件。事实。"
    hit = child(text, 0, len(text))
    assert context_window(text, [hit], 100) == (text, 0, len(text), [hit.id])
    assert context_window(text, [hit], 0) == ("", 0, 0, [])


def test_allocation_reserves_other_sources_and_does_not_clip_if_everything_fits():
    first, second = "甲" * 2000, "乙" * 2000
    groups = [[child(first, 1800, 1900)], [child(second, 1800, 1900)]]
    assert context_allocation(500, [first, second], groups) == 250
    assert context_allocation(4000, [first, second], groups) == 2000


async def test_real_retrieval_path_retains_two_parent_hits_under_same_budget(monkeypatch):
    import app.retrieval as module

    texts = [
        "无关背景。" * 300 + "设备甲只在审批后维修。",
        "无关前言。" * 300 + "设备乙没有完成时限承诺。",
    ]
    hits = [
        child(text, text.rindex("设备"), len(text), str(i), f"p{i}") for i, text in enumerate(texts)
    ]
    doc = SimpleNamespace(
        id="doc", filename="manual.txt", embedding_fingerprint="fp", index_revision=1
    )
    parents = [
        SimpleNamespace(id=f"p{i}", content=text, metadata={"location": "手册"}, edited=False)
        for i, text in enumerate(texts)
    ]

    class Query:
        def __init__(self, values):
            self.values = values

        async def all(self):
            return self.values

        async def values_list(self, *args):
            return [("doc", 1)]

    def document_filter(**kwargs):
        assert kwargs["owner_id"] == "owner" and kwargs["status"] == "ready"
        return Query([doc])

    monkeypatch.setattr(module.Document, "filter", document_filter)
    monkeypatch.setattr(module.ParentChunk, "filter", lambda **kwargs: Query(parents))

    class Store:
        postgres = True

        async def dense(self, *args):
            return hits

    class Provider:
        fingerprint = "fp"

        async def embed(self, *args):
            return [[1.0]]

    kb = SimpleNamespace(
        id="kb",
        revision=1,
        config=RetrievalConfig(hybrid=False, context_k=2, context_chars=500).model_dump(),
    )
    result = await AdvancedRetrieverPipeline(Store(), Provider(), Settings()).retrieve(
        owner_id="owner", kb=kb, original_query="维修条件", queries=["维修条件"]
    )
    assert len(result.sources) == 2 and result.diagnostics["context_chars"] == 500
    assert [c.id for c in result.candidates] == [c.id for c in hits]
    for source, text, hit in zip(result.sources, texts, hits, strict=True):
        assert hit.content in source.content and source.child_ids == [hit.id]
        assert source.content == text[source.parent_source_start : source.parent_source_end]
        assert source.context_truncated and "原文片段" in source.location
