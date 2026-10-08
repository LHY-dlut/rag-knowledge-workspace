"""Conservative, position-bound year check after semantic scope review.

This is a necessary evidence condition, not a semantic entailment decision.
"""

import re

from app.check_protocol import citation_scopes
from app.evidence_protocol import MARKER, evidence_spans

YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
NUMBER = re.compile(r"(?<!\d)\d+(?:\.\d+)?(?!\d)")


def _answer_numbers(parts: list[dict]) -> list[str]:
    text = " ".join(part["quote"] for part in parts)
    text = YEAR.sub(" ", MARKER.sub(" ", text))
    return list(dict.fromkeys(match.group() for match in NUMBER.finditer(text)))


def _source_year_span(source: dict, parts: list[dict], year: str) -> list[str]:
    """Return canonical sentences containing the year in the selected fact parts."""
    content = source["content"]
    selected = []
    for part in parts:
        start, end = part["source_start"], part["source_end"]
        if content[start:end] != part["quote"]:
            return []
        for match in YEAR.finditer(part["quote"]):
            if match.group() != year:
                continue
            position = start + match.start()
            selected.extend(
                span["quote"]
                for span in evidence_spans(source)
                if span["source_start"] <= position < span["source_end"]
            )
    return selected


def answer_year_predicate_binding(answer: str, sources: list[dict], scope: dict | None) -> dict:
    """Require a stated year in its *primary* source predicate and fact sentence.

    A year elsewhere in the same cited document, or in a separate scope-context
    predicate, cannot license a different answer fact. Numeric values in that
    answer predicate must be present in the same canonical source sentence.
    The independent semantic check remains responsible for nonnumeric facts.
    """
    years = list(YEAR.finditer(answer))
    if not years:
        return {
            "passed": True,
            "failure_types": [],
            "unsupported_years": [],
            "rule": "year in selected primary fact evidence with numeric anchors",
            "semantic_support_checked": False,
        }
    known = {source["source_id"]: source for source in sources}
    _, citations = citation_scopes(answer)
    failures = []
    for match in years:
        cited = {
            sid
            for citation in citations
            if citation["text_start"] <= match.start() < citation["text_end"]
            for sid in citation["source_ids"]
        }
        supported = False
        for check in (scope or {}).get("checks", []):
            for predicate in check.get("predicate_checks", []):
                atom = predicate.get("answer_predicate", {})
                parts = atom.get("answer_parts", [])
                if not any(
                    part["source_start"] <= match.start() and match.end() <= part["source_end"]
                    for part in parts
                ):
                    continue
                anchors = _answer_numbers(parts)
                for pairing in check.get("source_pairing_checks", []):
                    if pairing.get("predicate_id") != atom.get("predicate_id"):
                        continue
                    for primary in pairing.get("positioned_source_predicates", []):
                        source = known.get(primary.get("source_id"))
                        if source is None or primary["source_id"] not in cited:
                            continue
                        sentences = _source_year_span(
                            source, primary.get("source_parts", []), match.group()
                        )
                        if any(
                            all(number in sentence for number in anchors) for sentence in sentences
                        ):
                            supported = True
                            break
                    if supported:
                        break
                if supported:
                    break
            if supported:
                break
        if not supported:
            failures.append(
                {
                    "year": match.group(),
                    "position": match.start(),
                    "cited_source_ids": sorted(cited),
                }
            )
    return {
        "passed": not failures,
        "failure_types": ["check_year_not_in_primary_fact_evidence"] if failures else [],
        "unsupported_years": failures,
        "rule": "year in selected primary fact evidence with numeric anchors",
        "semantic_support_checked": False,
    }
