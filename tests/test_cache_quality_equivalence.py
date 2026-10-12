"""Controlled cache ablation through the real scope validators (no network)."""

from collections import Counter

import pytest

from app.check_scope import PREDICATES, validate_check_scope
from tests.test_atomic_scope import BAD, GOOD, SOURCE, original
from tests.test_grounded_relations import GroundedProvider


async def run_sequence(use_cache, failed=None):
    provider = GroundedProvider()
    cache = {} if use_cache else None
    outcomes = []
    audits = []
    # The middle draft changes factual modalities. Never reuse its answer check.
    for answer in (GOOD, BAD, GOOD):
        provider.answer = answer
        provider.failed = failed
        decision, audit = await validate_check_scope(
            provider,
            original(answer),
            answer,
            [SOURCE],
            "培训与值班的安排？",
            source_projection_cache=cache,
        )
        outcomes.append(decision.passed)
        audits.append(audit)
    return outcomes, Counter(task for task, _ in provider.calls), audits


async def test_cache_reduces_source_work_but_rechecks_changed_answers():
    uncached, before, _ = await run_sequence(False)
    cached, after, audits = await run_sequence(True)
    assert cached == uncached == [True, False, True]
    assert before["check_source_predicate_parts"] == 3
    assert after["check_source_predicate_parts"] == 1
    assert after["check_answer_predicate_parts"] == before["check_answer_predicate_parts"] == 3
    assert after["check_grounded_relations"] == before["check_grounded_relations"]
    assert sum(before.values()) - sum(after.values()) == 2
    assert sum(a["scope_model_requests"] for a in audits) == sum(after.values())


@pytest.mark.parametrize("failed", PREDICATES)
async def test_cache_never_overrides_negative_fact_relationship(failed):
    uncached, before, _ = await run_sequence(False, failed)
    cached, after, _ = await run_sequence(True, failed)
    assert cached == uncached == [False, False, False]
    assert after["check_source_predicate_parts"] < before["check_source_predicate_parts"]
    assert after["check_grounded_relations"] == before["check_grounded_relations"]
