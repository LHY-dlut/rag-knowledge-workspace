"""Regression cover for run-scoped reuse of source-side projections.

The cache exists so that regenerating a draft does not re-project source spans
that cannot have changed. These tests pin the two ways that could go wrong: a
hit that should have been a miss (stale verdict served) and a cache that escapes
its run (one run's verdicts visible to another).
"""

import pytest

from app.projection_cache import (
    _RUN_CACHES,
    MAX_RUNS,
    cache_size,
    drop_run,
    projection_contract,
    projection_key,
    run_cache,
)


class Provider:
    def __init__(self, model="qwen-plus"):
        class Settings:
            generation_model = model

        self.settings = Settings()


SOURCE = {
    "source_id": "S1",
    "content": "培训拟下周进行，值班已开始。",
    "document_revision": 3,
}
SPAN = {"span_id": "S1:E1", "source_start": 0, "source_end": 5}


@pytest.fixture(autouse=True)
def clear_run_caches():
    _RUN_CACHES.clear()
    yield
    _RUN_CACHES.clear()


def test_same_source_version_text_and_span_hits():
    provider = Provider()
    assert projection_key(provider, SOURCE, SPAN) == projection_key(provider, SOURCE, SPAN)


def test_changed_source_text_misses():
    provider = Provider()
    edited = {**SOURCE, "content": SOURCE["content"] + "新增一句。"}
    assert projection_key(provider, SOURCE, SPAN) != projection_key(provider, edited, SPAN)


def test_changed_document_version_misses():
    provider = Provider()
    reindexed = {**SOURCE, "document_revision": 4}
    assert projection_key(provider, SOURCE, SPAN) != projection_key(provider, reindexed, SPAN)


def test_missing_document_version_is_treated_as_zero_and_still_distinct():
    provider = Provider()
    untracked = {k: v for k, v in SOURCE.items() if k != "document_revision"}
    assert projection_key(provider, untracked, SPAN) != projection_key(provider, SOURCE, SPAN)


def test_changed_span_misses():
    provider = Provider()
    other = {**SPAN, "span_id": "S1:E2"}
    assert projection_key(provider, SOURCE, SPAN) != projection_key(provider, SOURCE, other)


def test_changed_generation_model_misses():
    assert projection_key(Provider("qwen-plus"), SOURCE, SPAN) != projection_key(
        Provider("qwen-max"), SOURCE, SPAN
    )


def test_changed_prompt_contract_misses(monkeypatch):
    provider = Provider()
    baseline = projection_key(provider, SOURCE, SPAN)

    fresh = Provider()
    monkeypatch.setattr("app.projection_cache.projection_contract", lambda p: "different-contract")
    assert projection_key(fresh, SOURCE, SPAN) != baseline


def test_contract_identity_is_stable_for_unchanged_inputs():
    provider = Provider()
    first = projection_contract(provider)
    assert first == projection_contract(provider)
    assert first.endswith(":qwen-plus")


def test_same_provider_model_change_invalidates_existing_entry():
    provider = Provider()
    cache = run_cache("model-change")
    old_key = projection_key(provider, SOURCE, SPAN)
    cache[old_key] = ["old projection"]
    provider.settings.generation_model = "qwen-max"
    assert projection_key(provider, SOURCE, SPAN) not in cache


def test_same_provider_prompt_change_invalidates_existing_entry(monkeypatch):
    from pathlib import Path

    provider = Provider()
    old_key = projection_key(provider, SOURCE, SPAN)
    monkeypatch.setattr(Path, "read_bytes", lambda self: b"updated prompt contract")
    assert projection_key(provider, SOURCE, SPAN) != old_key


def test_same_span_id_with_changed_boundary_misses():
    provider = Provider()
    changed = {**SPAN, "source_end": 6}
    assert projection_key(provider, SOURCE, SPAN) != projection_key(provider, SOURCE, changed)


def test_span_field_order_does_not_create_a_false_miss():
    provider = Provider()
    reordered = dict(reversed(list(SPAN.items())))
    assert projection_key(provider, SOURCE, SPAN) == projection_key(provider, SOURCE, reordered)


def test_contract_identity_differs_between_models():
    assert projection_contract(Provider("qwen-plus")) != projection_contract(Provider("qwen-max"))


def test_runs_do_not_share_entries():
    a, b = run_cache("run-a"), run_cache("run-b")
    key = projection_key(Provider(), SOURCE, SPAN)
    a[key] = ["verdict-from-a"]
    assert b == {}
    assert key not in b


def test_same_run_hands_back_the_same_cache_object():
    assert run_cache("run-a") is run_cache("run-a")


def test_run_scope_is_required():
    with pytest.raises(ValueError):
        run_cache("")


def test_cache_count_is_bounded_and_evicts_the_oldest_run():
    for index in range(MAX_RUNS + 5):
        run_cache(f"run-{index}")
    assert len(_RUN_CACHES) <= MAX_RUNS
    assert "run-0" not in _RUN_CACHES
    assert f"run-{MAX_RUNS + 4}" in _RUN_CACHES


def test_recently_used_run_survives_eviction():
    run_cache("keep")
    for index in range(MAX_RUNS - 1):
        run_cache(f"filler-{index}")
    run_cache("keep")
    run_cache("overflow")
    assert "keep" in _RUN_CACHES


def test_drop_run_releases_the_cache():
    run_cache("temp")
    drop_run("temp")
    assert cache_size("temp") == 0
    assert "temp" not in _RUN_CACHES
