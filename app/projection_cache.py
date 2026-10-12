"""Run-scoped reuse of source-side predicate projections.

`check_source_predicate_parts` reads only the source text and one focus span. It
does not read the question, the answer or any upstream verdict, so its result is
a pure function of (source version, source text, span, model, prompt contract).
When a draft fails the check and the graph regenerates, the source side is
re-projected unchanged while only the answer side really moved -- measured at
27 calls covering 9 distinct spans across three rounds on one dev question.

This module keeps those projections for the lifetime of a single run. It never
crosses runs, because the key still has to carry a per-run scope: the same
document text may be served to different owners, and a cache that outlives its
run would leak one run's verdicts into another's.

What is deliberately NOT cached, because it changes with the answer:

  * `check_answer_predicate_parts`
  * `check_grounded_relations`

Raising the cache hit rate is never allowed to skip a verification step.
"""

import json
from collections import OrderedDict
from hashlib import sha256
from pathlib import Path

# Bounded so a long-lived process cannot accumulate caches for finished runs.
MAX_RUNS = 64
_RUN_CACHES: "OrderedDict[str, dict]" = OrderedDict()


def run_cache(run_id: str) -> dict:
    """Return the projection cache for one run, creating or refreshing it."""
    if not run_id:
        raise ValueError("projection cache needs a run scope")
    cache = _RUN_CACHES.get(run_id)
    if cache is None:
        cache = {}
        _RUN_CACHES[run_id] = cache
    _RUN_CACHES.move_to_end(run_id)
    while len(_RUN_CACHES) > MAX_RUNS:
        _RUN_CACHES.popitem(last=False)
    return cache


def drop_run(run_id: str) -> None:
    _RUN_CACHES.pop(run_id, None)


def cache_size(run_id: str) -> int:
    return len(_RUN_CACHES.get(run_id, {}))


def projection_contract(provider) -> str:
    """Identity of everything outside the source that can change a projection.

    The prompt registry is rebuilt inside the provider on every call, so the
    cheapest faithful identity is a digest of the module that defines it: that
    digest changes exactly when any instruction text could change. Combined with
    the generation model name, this makes a stale hit impossible; it is
    deliberately coarse rather than versioned by hand, because a hand-bumped
    constant is forgotten exactly when it matters.
    """
    import app.providers as providers_module

    source = Path(providers_module.__file__).read_bytes()
    model = getattr(getattr(provider, "settings", None), "generation_model", "")
    # Read current identities: a long-lived provider can change model/settings.
    # Source projections must not survive either a model or prompt change.
    return f"{sha256(source).hexdigest()}:{model}"


def projection_key(provider, source: dict, span: dict) -> tuple:
    """Full key for one source-side projection.

    Binds source version, source text, span, model and prompt contract, so a
    reindexed or edited document, a different span, a changed model or a changed
    prompt all miss the cache rather than serve an outdated verdict.
    """
    return (
        source["source_id"],
        int(source.get("document_revision", 0)),
        source["content"],
        span["span_id"],
        json.dumps(span, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        projection_contract(provider),
    )
