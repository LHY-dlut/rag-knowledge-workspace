import pytest
from pydantic import ValidationError

from app.schemas import GradeAssessment, GradeSpanAssessment


@pytest.mark.parametrize("schema", [GradeAssessment, GradeSpanAssessment])
def test_transport_classifies_after_reason_evidence_and_scope(schema):
    assert list(schema.model_json_schema()["properties"]) == [
        "reason",
        "evidence",
        "answer_scope",
        "support",
    ]


def test_reordering_does_not_turn_insufficient_into_supported():
    decision = GradeAssessment(reason="没有依据", support="insufficient")
    assert decision.support == "insufficient"
    with pytest.raises(ValidationError):
        GradeAssessment(
            reason="声称支持但没有依据", support="supported_answer", answer_scope="空泛结论"
        )
