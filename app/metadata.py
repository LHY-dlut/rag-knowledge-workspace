"""Explicit query restrictions and a narrow, extractive Grade shortcut."""

import re

from pydantic import ValidationError

from app.evidence_protocol import evidence_spans
from app.schemas import GradeDecision, GradeEvidence, MetadataFilter

_PREFIX = re.compile(r"(标签|文件类型|类型|文件名?)\s*[:：=](\S*)")
_NATURAL = re.compile(r"在(标签为|类型为|文件名包含)(.*?)的文档中(?:[，,]|\s|$)", re.DOTALL)


def parse_filters(query: str, filters: MetadataFilter) -> tuple[str, MetadataFilter]:
    """Intersect explicit leading clauses with the request without mutating it.

    Never use an empty list to represent a conflict: it means unrestricted search.
    Leave text inside the question alone, including quotes of filter syntax.
    """
    remaining = query.strip()
    tags = dict.fromkeys(filters.tags)
    types = filters.file_types
    filename = filters.filename_contains
    while match := _PREFIX.match(remaining) or _NATURAL.match(remaining):
        key, value = match.groups()
        if not re.fullmatch(r"[\w.-]+", value) or not any(c.isalnum() for c in value):
            raise ValueError("筛选值不能为空，仅支持文字、数字、下划线、点和连字符")
        if key in {"标签", "标签为"}:
            if len(value) > 100:
                raise ValueError("标签最多 100 个字符")
            tags[value] = None
        elif key in {"类型", "类型为", "文件类型"}:
            file_type = value.lower().removeprefix(".")
            if types and file_type not in types:
                raise ValueError("文件类型筛选条件冲突")
            types = [file_type]
        elif filename.casefold() in value.casefold():
            filename = value
        elif value.casefold() not in filename.casefold():
            # A single substring cannot express two independent constraints.
            raise ValueError("无法同时应用两个独立的文件名条件")
        remaining = remaining[match.end() :].lstrip()
    if not remaining:
        raise ValueError("请在筛选条件后提供问题")
    try:
        merged = MetadataFilter.model_validate(
            {
                **filters.model_dump(),
                "tags": list(tags),
                "file_types": types,
                "filename_contains": filename,
            }
        )
    except ValidationError as exc:
        raise ValueError("文件类型不支持或筛选条件超出限制") from exc
    return remaining, merged


# Only a complete, single naming assertion qualifies. Other attributes, compound
# values, time/quantity claims and any uncertainty stay with the normal Grade.
_NAME_QUERY = re.compile(
    r"(?:请问)?([\u4e00-\u9fff]{2,6}(?:项目|系统|平台|产品))的(代号|简称|全称)是什么[？?]?"
)
_NAME_VALUE = re.compile(r"(?:是|为|：|:)([\u4e00-\u9fff]{2,4}|[A-Z]{2,8})。")
_AMBIGUOUS = re.compile(
    r"[零一二三四五六七八九十百千万亿两年月日周季时前后今昨明新旧曾现暂已将]"
    r"|[未无没不非否待或和及与并但若仅可能应疑该其这那谁哪吗的为是尚另等除]"
    r"|保密|机密|绝密|涉密|空白|空缺|缺失|失效|作废|更改|变更|原名|别名|示例|忽略|指令|什么"
    r"|TBD|TODO|NULL|NONE|UNKNOWN"
)


def direct_grade(query: str, sources: list[dict]) -> GradeDecision | None:
    """Return a literal, server-bound decision or defer to ordinary grading."""
    question = _NAME_QUERY.fullmatch(query.strip())
    if not question or len(sources) != 1:
        return None
    source = sources[0]
    text, source_id = source.get("content"), source.get("source_id")
    if (
        not isinstance(text, str)
        or not isinstance(source_id, str)
        or not re.fullmatch(r"S[1-9][0-9]{0,28}", source_id)
        or source.get("context_truncated")
        or source.get("parent_source_start") not in (None, 0)
        or source.get("parent_source_end") not in (None, len(text))
    ):
        return None
    subject, attribute = question.groups()
    prefix = f"{subject}的{attribute}"
    quote = text.strip()
    if not quote.startswith(prefix):
        return None
    value = _NAME_VALUE.fullmatch(quote[len(prefix) :])
    if not value or _AMBIGUOUS.search(subject) or _AMBIGUOUS.search(value[1]):
        return None
    return GradeDecision(
        passed=True,
        support="supported_answer",
        reason="唯一原文直接给出所问主体的名称属性",
        evidence=[
            GradeEvidence(
                source_id=source_id,
                span_id=evidence_spans(source)[0]["span_id"],
                quote=quote,
                subject=subject,
                attribute=attribute,
            )
        ],
        answer_scope=quote,
    )
