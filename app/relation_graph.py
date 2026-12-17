"""Local GraphRAG over explicit relations. Nodes and edges never replace source text."""

import re
from collections import defaultdict
from dataclasses import dataclass

from app.schemas import Candidate, Citation

_NAME = r"[\w·-]{2,40}"
_ROW = re.compile(rf"({_NAME})\s*\|\s*([\w-]{{1,16}})\s*\|\s*({_NAME})")
_SENTENCE = re.compile(
    rf"({_NAME})的(负责人|负责团队|承办方|供应商|上级部门|所属部门|代号|所在地|合作方|简称|全称)(?:是|为)({_NAME})"
)


@dataclass(frozen=True)
class Edge:
    subject: str
    relation: str
    target: str
    quote: str
    child: Candidate


def extract_edges(corpus: list[Candidate]):
    for child in corpus:
        for text in re.split(r"[。！？；\n]", child.content):
            quote = text.strip().strip("|").strip()
            match = _ROW.fullmatch(quote) or _SENTENCE.fullmatch(quote)
            if match and match[1] != match[3] and match[2] not in {"关系", "谓词"}:
                yield Edge(*match.groups(), quote, child)


def walk(corpus: list[Candidate], query: str):
    """Prefer paths ending in the requested property. Cap fan-out, seeds and output."""
    adjacency = defaultdict(list)
    for edge in extract_edges(corpus):
        if len(adjacency[edge.subject]) < 24:
            adjacency[edge.subject].append(edge)
    seeds = sorted((k for k in adjacency if k in query), key=lambda k: (-len(k), k))[:8]
    paths = []
    for seed in seeds:
        for edge in adjacency[seed]:
            paths.append((edge,))
            paths.extend(
                (edge, tail) for tail in adjacency.get(edge.target, ()) if tail.target != seed
            )
    paths.sort(
        key=lambda p: (
            -(p[-1].relation in query),
            -sum(edge.relation in query for edge in p),
            len(p),
            -len(p[0].subject),
            tuple(e.child.id for e in p),
        )
    )
    paths = paths[:12]
    ranking = {edge.child.id: edge.child for path in paths for edge in path}
    return list(ranking.values()), paths


def context_order(winners: list[Candidate], paths, query: str, context_k: int) -> list[Candidate]:
    """Keep a unique, explicitly requested continuation next to its starting source.

    Both snippets must already have survived fusion and any reranker thresholds.
    Only promote a chain if the starting fact already ranks inside the context
    window. Leave ambiguous or potentially truncated path sets alone.
    """
    if context_k < 2 or not paths or len(paths) >= 12:
        return winners
    first, *rest = paths[0]
    if not rest or not any(c.id == first.child.id for c in winners[:context_k]):
        return winners
    tail = rest[0]
    if first.relation == tail.relation or first.relation not in query:
        return winners
    if tail.relation not in query.partition(first.relation)[2]:
        return winners
    for path in paths:
        for edge in path:
            for expected in (first, tail):
                if (
                    edge.subject == expected.subject
                    and edge.relation == expected.relation
                    and edge.target != expected.target
                ):
                    return winners
    by_id = {c.id: c for c in winners}
    if tail.child.id not in by_id or tail.child.id == first.child.id:
        return winners
    return [
        by_id[first.child.id],
        by_id[tail.child.id],
        *(c for c in winners if c.id not in {first.child.id, tail.child.id}),
    ]


def visible_paths(paths, sources: list[Citation]) -> list[list[dict]]:
    """A path is shown only if every edge survived projection and final scope checks."""
    result = []
    for path in paths:
        chain = []
        for edge in path:
            source = next(
                (
                    s
                    for s in sources
                    if edge.child.id in s.child_ids
                    and s.document_id == edge.child.doc_id
                    and edge.quote in s.content
                ),
                None,
            )
            if not source:
                break
            chain.append(
                {
                    "subject": edge.subject,
                    "relation": edge.relation,
                    "target": edge.target,
                    "source_id": source.source_id,
                    "quote": edge.quote,
                    "filename": source.filename,
                    "document_revision": source.document_revision,
                }
            )
        if len(chain) == len(path) and chain not in result:
            result.append(chain)
    return result[:6]
