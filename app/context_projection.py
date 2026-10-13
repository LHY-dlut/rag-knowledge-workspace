"""Budgeted, contiguous original-text windows anchored to retrieved children."""

from app.schemas import Candidate


def child_bounds(text: str, child: Candidate) -> tuple[int, int] | None:
    start, end = child.metadata.get("child_start"), child.metadata.get("child_end")
    if (
        type(start) is int
        and type(end) is int
        and 0 <= start < end <= len(text)
        and text[start:end] == child.content
    ):
        return start, end
    # Legacy records may not carry offsets. Never guess among duplicate matches.
    start = text.find(child.content) if child.content else -1
    if start >= 0 and text.find(child.content, start + 1) < 0:
        return start, start + len(child.content)
    return None


def context_window(text: str, children: list[Candidate], budget: int):
    """Return one unchanged substring plus positions and genuinely covered IDs."""
    if budget < 1:
        return "", 0, 0, []
    if len(text) <= budget:
        start, end = 0, len(text)
    else:
        anchors = [bounds for child in children if (bounds := child_bounds(text, child))]
        if not anchors:
            start, end = 0, budget
        else:
            left, right = anchors[0]
            for a, b in anchors[1:]:
                if max(right, b) - min(left, a) <= budget:
                    left, right = min(left, a), max(right, b)
            padding = max(0, budget - (right - left)) // 2
            start = min(max(0, left - padding), len(text) - budget)
            end = start + budget
    covered = [
        child.id
        for child in children
        if (bounds := child_bounds(text, child)) and start <= bounds[0] < bounds[1] <= end
    ]
    return text[start:end], start, end, covered


def context_allocation(remaining: int, texts: list[str], groups: list[list[Candidate]]) -> int:
    """Share the same total budget; preserve each leading hit when it can fit."""
    if sum(map(len, texts)) <= remaining:
        return len(texts[0])
    minima = [
        min(len(text), len(group[0].content)) for text, group in zip(texts, groups, strict=True)
    ]
    share = max(1, remaining // len(texts))
    if sum(minima) <= remaining:
        return min(max(share, minima[0]), remaining - sum(minima[1:]))
    return share
