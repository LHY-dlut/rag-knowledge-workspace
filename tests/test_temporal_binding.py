"""Year evidence must belong to the fact being checked, not merely its file."""

import pytest

from app.agent import RAGAgent
from app.check_protocol import bind_check
from app.schemas import CheckDecision, GradeDecision, RetrievalConfig, RetrievalResult
from app.temporal_binding import answer_year_predicate_binding


def reviewed_fact(answer, source_text, primary_quote, *, context_quote=None):
    sid = "S1"
    start = source_text.index(primary_quote)
    primary = {
        "source_id": sid,
        "source_parts": [
            {
                "source_start": start,
                "source_end": start + len(primary_quote),
                "quote": primary_quote,
            }
        ],
    }
    fact = {
        "answer_predicate": {
            "predicate_id": "P1",
            "answer_parts": [
                {
                    "source_start": 0,
                    "source_end": answer.index("[S1]"),
                    "quote": answer[: answer.index("[S1]")],
                }
            ],
        }
    }
    pairing = {"predicate_id": "P1", "positioned_source_predicates": [primary]}
    if context_quote:
        context_start = source_text.index(context_quote)
        pairing["positioned_scope_context_predicates"] = [
            {
                "source_id": sid,
                "source_parts": [
                    {
                        "source_start": context_start,
                        "source_end": context_start + len(context_quote),
                        "quote": context_quote,
                    }
                ],
            }
        ]
    return {
        "sources": [{"source_id": sid, "content": source_text}],
        "scope": {"checks": [{"predicate_checks": [fact], "source_pairing_checks": [pairing]}]},
    }


@pytest.mark.parametrize(
    "answer,source_text,primary_quote,expected",
    [
        (
            "2023年7月制造业PMI为49.3%[S1]。",
            "2023年7月制造业PMI为49.3%。",
            "2023年7月制造业PMI为49.3%。",
            True,
        ),
        (
            "2021年7月制造业PMI为49.3%[S1]。",
            "2021年美国CPI为4.7%。2023年7月制造业PMI为49.3%。",
            "2023年7月制造业PMI为49.3%。",
            False,
        ),
        (
            "2020年产品保修期为24个月[S1]。",
            "公司2020年成立。产品保修期为24个月。",
            "产品保修期为24个月。",
            False,
        ),
        (
            "2020年产品保修期为24个月[S1]。",
            "公司2020年成立。产品保修期为24个月。",
            "公司2020年成立。产品保修期为24个月。",
            False,
        ),
        (
            "2020年公司成立[S1]。",
            "公司2020年成立。产品保修期为24个月。",
            "公司2020年成立。",
            True,
        ),
    ],
)
def test_year_must_share_primary_fact_sentence(answer, source_text, primary_quote, expected):
    reviewed = reviewed_fact(answer, source_text, primary_quote)
    result = answer_year_predicate_binding(answer, reviewed["sources"], reviewed["scope"])
    assert result["passed"] is expected
    assert result["semantic_support_checked"] is False


def test_scope_context_year_cannot_replace_primary_fact_year():
    answer = "2020年产品保修期为24个月[S1]。"
    reviewed = reviewed_fact(
        answer,
        "公司2020年成立。产品保修期为24个月。",
        "产品保修期为24个月。",
        context_quote="公司2020年成立。",
    )
    assert not answer_year_predicate_binding(answer, reviewed["sources"], reviewed["scope"])[
        "passed"
    ]


def test_year_requires_valid_scope_audit_and_existing_citation():
    answer = "2023年产品发布[S1]。"
    source = [{"source_id": "S1", "content": "2023年产品发布。"}]
    assert not answer_year_predicate_binding(answer, source, None)["passed"]
    reviewed = reviewed_fact(answer, source[0]["content"], source[0]["content"])
    assert answer_year_predicate_binding(answer, source, reviewed["scope"])["passed"]
    assert not answer_year_predicate_binding(
        answer.replace("[S1]", "[S2]"), source, reviewed["scope"]
    )["passed"]


@pytest.mark.parametrize(
    "answer,source_text,primary_quote,accepted",
    [
        (
            "2021年7月制造业PMI为49.3%[S1]。",
            "2021年美国CPI为4.7%。2023年7月制造业PMI为49.3%。",
            "2023年7月制造业PMI为49.3%。",
            False,
        ),
        (
            "2023年7月制造业PMI为49.3%[S1]。",
            "2023年7月制造业PMI为49.3%。",
            "2023年7月制造业PMI为49.3%。",
            True,
        ),
    ],
)
async def test_agent_never_publishes_year_without_primary_fact_binding(
    monkeypatch, answer, source_text, primary_quote, accepted
):
    from types import SimpleNamespace

    import app.agent as agent_module

    reviewed = reviewed_fact(answer, source_text, primary_quote)
    source = {
        **reviewed["sources"][0],
        "document_id": "doc-a",
        "parent_id": "parent-a",
        "filename": "a.txt",
        "location": "段1",
        "child_ids": ["child-a"],
    }

    class Provider:
        supports_check_source_predicate_parts = True

        async def structured(self, schema, task, payload):
            assert task == "check"
            evidence_id = "S1:E2" if source_text.count("。") > 1 else "S1:E1"
            return bind_check(
                CheckDecision(
                    checks=[
                        {
                            "answer_span_id": "A:E1",
                            "verdict": "supported",
                            "reason": "模拟既有语义核验放行；后端仍须检查年份归属",
                            "evidence": [{"source_id": "S1", "span_id": evidence_id}],
                        }
                    ]
                ),
                payload["answer"],
                [source],
            )

    async def scope_review(provider, judgment, rendered, sources, query, **kwargs):
        return judgment, reviewed["scope"]

    monkeypatch.setattr(agent_module, "validate_check_scope", scope_review)
    monkeypatch.setattr(agent_module, "get_stream_writer", lambda: lambda event: None)
    state = {
        "query": "2021年7月制造业PMI是多少？",
        "draft": answer,
        "mode": "agent",
        "retrieval": RetrievalResult(sources=[source]),
        "kb": SimpleNamespace(config=RetrievalConfig().model_dump()),
        "grade": GradeDecision(
            passed=True,
            support="supported_answer",
            reason="测试",
            answer_scope="测试",
            evidence=[
                {"source_id": "S1", "span_id": "S1:E1", "subject": "制造业PMI", "attribute": "数值"}
            ],
        ),
    }
    result = await RAGAgent(Provider(), None).check(state)
    assert result["check"].passed is accepted
    assert result["citation_protocol"]["answer_year_predicate_binding"]["passed"] is accepted
    if accepted:
        assert result["answer"] == answer and not result["rejected"]
    else:
        assert result["draft"] == "" and "answer" not in result
