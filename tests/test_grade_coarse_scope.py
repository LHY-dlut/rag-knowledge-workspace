"""Bounded precision still goes through every independent semantic predicate."""

import pytest

from app.agent import validate_grade_support
from app.schemas import GradeAnswerBindingDecision, GradeDecision


@pytest.mark.parametrize(
    "failed",
    [
        None,
        "subject_attribute_pairs_supported",
        "question_requirements_covered",
        "conditions_preserved",
        "scope_supported",
    ],
)
async def test_coarse_answer_never_bypasses_any_independent_evidence_guard(failed):
    source = {"source_id": "S1", "content": "该设备在额定工况下的流量为每小时80至100升。"}
    decision = GradeDecision(
        passed=True,
        support="supported_answer",
        reason="原文只支持区间",
        evidence=[
            {"source_id": "S1", "span_id": "S1:E1", "subject": "该设备", "attribute": "流量"}
        ],
        answer_scope="额定工况下每小时80至100升，不能据此确定一个精确值。",
    )

    class Provider:
        supports_answer_binding = True

        async def structured(self, schema, task, payload):
            assert task == "grade_answer_binding"
            assert payload["evidence"][0]["quote"] == source["content"]
            return GradeAnswerBindingDecision(
                **{
                    name: name != failed
                    for name in [
                        "subject_attribute_pairs_supported",
                        "question_requirements_covered",
                        "conditions_preserved",
                        "scope_supported",
                    ]
                },
                reason="独立检查主体、属性、工况及精度",
            )

    result, audit = await validate_grade_support(
        Provider(), decision, [source], "该设备在额定工况下的准确流量是多少？"
    )
    assert result.passed == (failed is None) == audit.passed
