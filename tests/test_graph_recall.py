"""Paired retrieval check. The two configurations share document IDs and context limits."""

import pytest

from tests.conftest import account, knowledge_base, uploaded


@pytest.mark.asyncio
async def test_two_hop_context_with_lexical_distractors(client):
    headers = await account(client)
    config = {"top_k": 8, "candidate_k": 16, "context_k": 2, "hybrid": True, "rerank": False}
    kb = await knowledge_base(client, headers, config)
    cases = []
    for project, team, name in [
        ("星河", "青松", "林岚"),
        ("蓝天", "向日", "白芷"),
        ("绿洲", "红枫", "赵武"),
        ("远山", "石榴", "周元"),
        ("飞鸟", "银杏", "张晓"),
        ("云海", "鸢尾", "唐文"),
        ("清风", "竹林", "顾双"),
        ("朝阳", "水杉", "吴星"),
    ]:
        first = await uploaded(
            client, headers, kb, f"{project}项目的负责团队是{team}小组。", f"{project}分工.md"
        )
        second = await uploaded(
            client, headers, kb, f"{team}小组的负责人是{name}。", f"{team}人员.md"
        )
        await uploaded(
            client,
            headers,
            kb,
            f"请在周会上核对{project}项目的负责团队和负责人。",
            f"{project}会议.md",
        )
        cases.append((f"{project}项目的负责团队是谁？该团队的负责人是谁？", {first, second}))

    coverage = []
    for enabled in [False, True]:
        saved = await client.put(
            f"/api/knowledge-bases/{kb}/config",
            headers=headers,
            json={**config, "graph_retrieval": enabled},
        )
        assert saved.status_code == 200
        hit = []
        for query, expected in cases:
            response = await client.post(
                "/api/retrieval/debug", headers=headers, json={"kb_id": kb, "query": query}
            )
            assert response.status_code == 200
            data = response.json()["data"]
            sources = {s["document_id"] for s in data["sources"]}
            assert len(sources) <= 2
            hit.append(sources == expected)
            if enabled and not hit[-1]:
                print(query, "miss", [s["filename"] for s in data["sources"]])
            if enabled and hit[-1]:
                path = data["diagnostics"]["graph_paths"][0]
                assert len(path) == 2
                assert {edge["source_id"] for edge in path} == {"S1", "S2"}
            if not enabled:
                assert "graph_paths" not in data["diagnostics"]
        coverage.append(sum(hit))
    print(
        f"Complete two-document context at k=2 (demo): hybrid={coverage[0]}/8, with graph={coverage[1]}/8"
    )
    assert coverage[1] == len(cases)
