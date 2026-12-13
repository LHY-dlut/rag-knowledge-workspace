"""Formatting-only recovery keeps semantic and literal evidence checks in place."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.check_protocol import answer_spans, bind_check
from app.evidence_protocol import evidence_spans
from app.light_check import LightCheckDecision, number_binding


def literal_judgment(answer, evidence, *, cited=("S1",), source="S1", bound=True):
    return SimpleNamespace(evidence_protocol={"claims": [{
        "answer_binding": {"original_quote": answer, "selected_span_id": "A:E1"},
        "actual_cited_source_ids": list(cited),
        "evidence": [{"original_quote": evidence, "source_id": source, "passed": bound}],
    }]})


@pytest.mark.parametrize("answer,evidence", [
    ("收入4522亿元", "收入4,522亿元"),
    ("收入4,522亿元", "收入4522亿元"),
    ("收入1326亿元", "收入1,326亿元"),
    ("收入1234567万元", "收入1,234,567万元"),
    ("收入4522 元", "收入4,522 元"),
    ("收入4522亿元，同比增长6.1%", "收入4,522亿元，同比增长6.1%"),
    ("收入4522亿元。", "收入4,522亿元。"),
])
def test_equivalent_grouping_in_the_same_currency_unit(answer, evidence):
    judgment = literal_judgment(answer, evidence)
    before = deepcopy(judgment.evidence_protocol)
    assert number_binding(judgment)["passed"]
    assert judgment.evidence_protocol == before
    assert number_binding(judgment)["semantic_support_checked"] is False


@pytest.mark.parametrize("answer,evidence", [
    ("收入4522元", "收入4,522万元"),
    ("收入4522万元", "收入4,522亿元"),
    ("收入4522亿元", "收入4,523亿元"),
    ("收入4522亿元", "收入4.522亿元"),
    ("收入4522亿元", "收入45,220亿元"),
    ("收入-4522亿元", "收入-4,522亿元"),
    ("收入+4522亿元", "收入+4,522亿元"),
    ("收入4522.00亿元", "收入4,522.00亿元"),
    ("收入4522亿元", "收入4,522.0亿元"),
    ("占比4522%", "占比4,522%"),
    ("数量4522件", "数量4,522件"),
    ("收入12345元", "收入12,3456元"),
    ("收入1230元", "收入1,230,56元"),
    ("收入32456元", "收入1,32,456元"),
    ("收入1234567元", "收入1234,567元"),
    ("收入1234元", "收入01,234元"),
    ("收入1234元", "收入1，234元"),
    ("收入1234元", "收入v1,234元"),
    ("收入1234元", "收入1.1,234元"),
    ("收入1234元", "收入1,234e3元"),
    ("收入1234元", "收入负1,234元"),
])
def test_no_extra_conversion_or_malformed_number_repair(answer, evidence):
    assert not number_binding(literal_judgment(answer, evidence))["passed"]


@pytest.mark.parametrize("kwargs", [
    {"cited": ("S2",)},
    {"cited": ("S1", "S2")},
    {"bound": False},
])
def test_grouping_cannot_borrow_another_or_unbound_source(kwargs):
    judgment = literal_judgment("收入4522亿元", "收入4,522亿元", **kwargs)
    assert not number_binding(judgment)["passed"]


def test_another_claim_does_not_supply_the_missing_amount():
    first = literal_judgment("甲收入4522亿元", "甲收入5000亿元")
    second = literal_judgment("乙收入4,522亿元", "乙收入4,522亿元")
    first.evidence_protocol["claims"].extend(second.evidence_protocol["claims"])
    result = number_binding(first)
    assert not result["passed"]
    assert [x["number"] for x in result["unsupported_numbers"]] == ["4522"]


def test_ambiguous_repeated_amount_with_different_units_stays_rejected():
    judgment = literal_judgment("本金4522元和收入4522万元", "本金4,522元和收入4,522万元")
    assert not number_binding(judgment)["passed"]


@pytest.mark.parametrize("answer", [
    "销售4522元，销量4522件",
    "销售4522元，美元收入4522美元",
    "销售4522元，销量4522件[S1]",
])
def test_a_formatted_currency_cannot_supply_a_different_occurrence(answer):
    evidence = "销售4,522元，销量120件。"
    assert not number_binding(literal_judgment(answer, evidence))["passed"]


@pytest.mark.parametrize("bad", [
    "−4,522万元", "－4,522万元", "﹣4,522万元", "負4,522万元",
    "＋4,522万元", "﹢4,522万元", "4,522万元∕人", "4,522万元⁄人",
    "负 4,522万元", "正 4,522万元", "- 4,522万元", "+ 4,522万元",
    "１4,522万元", "1 4,522万元", "12，4,522万元", "1／4,522万元",
    "0．4,522万元", "(4,522万元)", "（4,522万元）",
    "4,522万元/人", "4,522万元 / 季度", "4,522万元／人", "4,522万元每人",
])
def test_complete_numeric_boundaries_on_both_sides(bad):
    assert not number_binding(literal_judgment("净利润4522万元", "净利润" + bad))["passed"]
    # The reverse direction must be just as conservative.
    plain_bad = bad.replace("4,522", "4522")
    assert not number_binding(literal_judgment("净利润" + plain_bad, "净利润4,522万元"))["passed"]


def check_decision(answer, evidence, *, verdict="supported", span_id=None):
    source = {"source_id": "S1", "content": evidence}
    check = LightCheckDecision.model_validate({"checks": [{
        "answer_span_id": answer_spans(answer)[0]["span_id"],
        "verdict": verdict,
        "evidence": [{"source_id": "S1", "span_id": span_id or evidence_spans(source)[0]["span_id"]}],
        "reason": "synthetic contract fixture, not a model judgment",
        "subject_supported": verdict == "supported",
        "time_supported": True,
        "polarity_supported": True,
        "conditions_supported": True,
    }]})
    return check, [source]


@pytest.mark.parametrize("verdict", ["unsupported", "condition_error", "scope_error"])
def test_numeric_equivalence_does_not_override_a_semantic_rejection(verdict):
    answer = "甲收入4522亿元[S1]。"
    decision, sources = check_decision(answer, "乙收入4,522亿元。", verdict=verdict)
    judgment = bind_check(decision, answer, sources)
    assert not judgment.passed
    assert number_binding(judgment)["passed"]


def test_binding_must_still_succeed_before_a_formatted_amount_can_be_used():
    answer = "甲收入4522亿元[S1]。"
    decision, sources = check_decision(answer, "甲收入4,522亿元。", span_id="S1:E99")
    judgment = bind_check(decision, answer, sources)
    assert not judgment.passed
    assert not number_binding(judgment)["passed"]


def test_only_the_model_selected_evidence_is_eligible():
    answer = "甲收入4522亿元[S1]。"
    decision, sources = check_decision(answer, "甲收入5000亿元。乙收入4,522亿元。")
    judgment = bind_check(decision, answer, sources)
    assert not number_binding(judgment)["passed"]
