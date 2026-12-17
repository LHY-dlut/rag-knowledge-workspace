"""Explicit topic bookmarks. They are input text, never evidence or tool instructions."""

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, field_validator
from tortoise.transactions import in_transaction

from app.models import KnowledgeBase, TopicMemory, User
from app.schemas import StrictModel
from app.security import current_user, owned_kb

router = APIRouter(prefix="/api/knowledge-bases/{kb_id}/memories")
TOKEN = re.compile(r"@\{([\w-]{1,32})\}")


class Topic(StrictModel):
    alias: str = Field(pattern=r"^[\p{L}\p{N}_-]{1,32}$")
    subject: str = Field(min_length=1, max_length=100, pattern=r"^[\p{L}\p{N} _()（）·./-]+$")

    @field_validator("subject")
    @classmethod
    def valid_subject(cls, value):
        if not any(c.isalnum() for c in value):
            raise ValueError("请输入项目名或检索主题")
        return value.strip()


@router.get("")
async def topics(kb_id: str, user: User = Depends(current_user)):
    await owned_kb(kb_id, user.id)
    rows = (
        await TopicMemory.filter(owner_id=user.id, kb_id=kb_id)
        .order_by("alias")
        .values("id", "alias", "subject")
    )
    return {"data": rows}


@router.put("")
async def remember(kb_id: str, body: Topic, user: User = Depends(current_user)):
    async with in_transaction("business") as conn:
        kb = (
            await KnowledgeBase.filter(id=kb_id, owner_id=user.id)
            .using_db(conn)
            .select_for_update()
            .first()
        )
        if kb is None:
            raise HTTPException(404, "知识库不存在")
        items = TopicMemory.filter(owner_id=user.id, kb_id=kb_id).using_db(conn)
        item = await items.filter(alias=body.alias).first()
        if item:
            if item.alias != body.alias:
                raise HTTPException(409, "已有相似名称，请使用原简称")
            item.subject = body.subject
            await item.save(using_db=conn, update_fields=["subject"])
        else:
            if await items.count() >= 50:
                raise HTTPException(409, "每个知识库最多保存 50 个主题")
            item = await TopicMemory.create(
                owner_id=user.id, kb_id=kb_id, using_db=conn, **body.model_dump()
            )
        return {"data": {"id": item.id, **body.model_dump()}}


@router.delete("/{memory_id}")
async def forget(kb_id: str, memory_id: str, user: User = Depends(current_user)):
    await owned_kb(kb_id, user.id)
    if not await TopicMemory.filter(owner_id=user.id, kb_id=kb_id, id=memory_id).delete():
        raise HTTPException(404, "主题不存在")
    return {"data": {"id": memory_id}}


async def expand_topics(query: str, owner_id: str, kb_id: str) -> tuple[str, list[str]]:
    keys = list(dict.fromkeys(TOKEN.findall(query)))
    if not keys:
        return query, []
    bindings = dict(
        await TopicMemory.filter(owner_id=owner_id, kb_id=kb_id, alias__in=keys).values_list(
            "alias", "subject"
        )
    )
    if any(key not in bindings for key in keys):
        raise HTTPException(422, "当前知识库中没有该记忆，请检查简称")
    expanded = TOKEN.sub(lambda match: bindings[match[1]], query)
    if len(expanded) > 2000:
        raise HTTPException(422, "展开记忆后的提问超过 2000 字")
    return expanded, keys
