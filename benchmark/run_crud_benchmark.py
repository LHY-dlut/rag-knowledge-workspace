"""校验 CRUD-RAG 人工标注、导入语料或比较检索策略。正式评测会调用模型。"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

try:
    import httpx  # type: ignore

    HAS_HTTPX = True
except ImportError:
    HAS_HTTPX = False

BASE = Path(__file__).resolve().parents[1]
PREPARED = Path(os.environ.get("BENCH_PREPARED_DIR", BASE / "prepared_v2"))
ALLOWLIST = PREPARED / "crud_ingestion_allowlist.json"


class Api:
    def __init__(self, base: str, token: str = ""):
        self.base = base.rstrip("/")
        self.token = token

    def req(self, method: str, path: str, body: dict | None = None, timeout: int = 900):
        url = self.base + path
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"{method} {path} -> HTTP {exc.code}: {detail}") from exc

    def upload(self, path: str, filepath: Path, tags: str = "", timeout: int = 300):
        if HAS_HTTPX:
            # 直接连接评测服务，避免系统代理转发回环流量。
            with httpx.Client(base_url=self.base, timeout=timeout, trust_env=False) as client:
                resp = client.post(
                    path,
                    headers={"Authorization": f"Bearer {self.token}"},
                    files={"file": (filepath.name, filepath.read_bytes(), "text/plain")},
                    data={"tags": tags},
                )
                resp.raise_for_status()
                return resp.json()
        boundary = "----bench" + uuid.uuid4().hex
        content = filepath.read_bytes()
        head = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="{filepath.name}"\r\nContent-Type: text/plain\r\n\r\n'
        )
        tail = f"\r\n--{boundary}--\r\n".encode()
        body = head.encode() + content + tail
        req = urllib.request.Request(
            self.base + path,
            data=body,
            method="POST",
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": f"Bearer {self.token}",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_review(path: Path) -> dict:
    review = json.loads(path.read_text(encoding="utf-8"))
    cases = {c["case_id"]: c for c in review["cases"]}
    crud = json.loads((PREPARED / "crud" / "cases.json").read_text(encoding="utf-8"))
    test_ids = {c["case_id"] for c in crud if c["split"] == "test"}
    if not test_ids:
        raise SystemExit("crud/cases.json 中没有 test 样本")
    noev = sorted(t for t in test_ids if cases.get(t, {}).get("review_status") == "noev")
    flagged = sorted(t for t in test_ids if cases.get(t, {}).get("review_status") == "flag")
    done = sorted(t for t in test_ids if cases.get(t, {}).get("review_status") == "done")
    # Both offline and paid runs require a known status for every test question.
    missing = sorted(test_ids.difference(done, flagged, noev))
    for t in done:
        rec = cases[t]
        if not rec.get("confirmed_answer") or not rec.get("confirmed_evidence_spans"):
            raise SystemExit(f"已确认案例缺少答案或证据区间: {t}")
    # flagged：审阅者发现官方标签问题并给出修正答案，语义上等同已确认，
    # 由 --include-flagged 决定是否纳入（纳入时逐条记录存疑说明）。
    includable = sorted(done + flagged)
    for t in flagged:
        rec = cases[t]
        if not rec.get("confirmed_answer") or not rec.get("confirmed_evidence_spans"):
            raise SystemExit(f"存疑案例缺少修正答案或证据区间: {t}")
    return {
        "review": review,
        "cases": cases,
        "test_ids": test_ids,
        "done": done,
        "includable": includable,
        "noev": noev,
        "flagged": flagged,
        "missing": missing,
        "provenance": {
            "reviewer": review.get("reviewer"),
            "exported_at": review.get("exported_at"),
            "ai_assisted": "AI" in (review.get("reviewer") or "")
            or "ChatGPT" in (review.get("reviewer") or ""),
        },
    }


def fetch_allowlist() -> list[dict]:
    if not ALLOWLIST.is_file():
        raise SystemExit(f"数据目录缺少入库清单 {ALLOWLIST}")
    documents = json.loads(ALLOWLIST.read_text(encoding="utf-8"))["documents"]
    if not documents:
        raise SystemExit("入库清单为空")
    for doc in documents:
        source = (PREPARED / doc["path"]).resolve()
        if not source.is_relative_to(PREPARED.resolve()) or not source.is_file():
            raise SystemExit("请确认清单中的语料文件存在且位于指定数据目录内")
        doc["path"] = str(source)
    return documents


def _direct_opener():
    """直接连接事实分解服务。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def decompose_facts(api_key: str, base_url: str, question: str, answer: str) -> list[str]:
    """把官方参考答案分解为原子事实；温度 0；失败时回退到标点切分。"""
    prompt = (
        "把下面的问题参考答案分解为原子事实（每条是一个可独立核验的陈述，"
        "直接复用原文措辞，不要改写、不要补充）。输出 JSON 数组字符串。\n\n"
        f'问题：{question}\n参考答案：{answer}\n\n输出示例：["事实1", "事实2"]'
    )
    for attempt in range(2):
        try:
            with _direct_opener().open(
                urllib.request.Request(
                    f"{base_url.rstrip('/')}/chat/completions",
                    data=json.dumps(
                        {
                            "model": "qwen-plus",
                            "temperature": 0,
                            "messages": [
                                {"role": "system", "content": "你是严谨的标注助手。"},
                                {"role": "user", "content": prompt},
                            ],
                            "response_format": {"type": "json_object"},
                        }
                    ).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {api_key}",
                    },
                ),
                timeout=60,
            ) as resp:
                content = json.loads(resp.read().decode())["choices"][0]["message"]["content"]
            facts = json.loads(content)
            if isinstance(facts, dict) and "facts" in facts:
                facts = facts["facts"]
            facts = [str(f).strip() for f in facts if str(f).strip()]
            return facts[:20]
        except Exception as exc:  # noqa: BLE001
            if attempt == 1:
                log(f"事实分解失败（{exc}），回退标点切分: {question[:20]}…")
    parts = [p.strip() for p in re.split(r"[。；;，、]", answer) if p.strip()]
    return parts or [answer.strip()]


def verify_fact(fact: str, evidence_texts: list[str], answer: str) -> bool:
    """事实必须能在官方证据原文或参考答案中逐字定位（含引号/括号内核心）。"""
    if fact in answer:
        return True
    for text in evidence_texts:
        if fact in text:
            return True
    # 容忍首尾引号与书名号差异：去掉外围标点后核心仍需逐字命中
    core = fact.strip("“”\"'《》「」")
    if len(core) >= 4 and any(core in t for t in evidence_texts):
        return True
    return False


def run_sql_in_container(container: str, sql: str) -> str:
    """在 PostgreSQL 容器内使用容器环境变量执行只读查询。"""
    import subprocess

    proc = subprocess.run(
        [
            "docker",
            "exec",
            container,
            "sh",
            "-c",
            f'PGPASSWORD="$POSTGRES_PASSWORD" psql --host=127.0.0.1 '
            f'--username="$POSTGRES_USER" --dbname="$POSTGRES_DB" -tAc {json.dumps(sql)}',
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"docker exec 失败: {proc.stderr[:300]}")
    return proc.stdout


def bind_spans(api: Api, container: str, owner_id: str, kb_id: str, doc_id: str) -> list[dict]:
    """取该文档在 PG 中的真实子块（含子块在文档内的字符偏移）。

    使用 json_agg 一次性返回：子块正文可能含换行，按行解析 psql 文本输出会把
    行拆断导致子块丢失甚至整份文档解析为空；JSON 会转义控制字符，解析可靠。
    """
    sql = (
        "SELECT COALESCE(json_agg(row_to_json(t)), '[]')::text FROM ("
        "  SELECT id, parent_id, content,"
        "         COALESCE((metadata->>'child_start')::int, -1) AS child_start,"
        "         COALESCE((metadata->>'child_end')::int, -1) AS child_end"
        "  FROM chunk_vector"
        f"  WHERE owner_id='{owner_id}' AND kb_id='{kb_id}' AND doc_id='{doc_id}'"
        "  ORDER BY COALESCE((metadata->>'child_start')::int, 0)"
        ") t;"
    )
    raw = run_sql_in_container(container, sql).strip()
    if not raw:
        return []
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise RuntimeError(f"子块 JSON 解析失败: {exc}") from exc


def bind_case_spans(
    api: Api, container: str, owner_id: str, kb_id: str, span: dict, doc_texts: dict[str, str]
) -> tuple[list[str], list[str]]:
    """按字符区间重叠把人工证据区间绑定到真实子块。

    子块是 300 字符的切片，人工区间可能跨子块边界，因此先用 child_start/child_end
    做区间重叠判定（精确、不受换行影响），再用文本包含做兜底，最后校验区间文本
    能被所选子块完全覆盖。
    """
    doc_id = span["document_id"]
    span_text = span["quote"]
    chunks = bind_spans(api, container, owner_id, kb_id, doc_id)
    if not chunks:
        return [], [f"{doc_id[:12]}… 无任何子块"]
    s0, s1 = int(span["start"]), int(span["end"])
    problems: list[str] = []
    picked = [
        c for c in chunks if c["child_start"] >= 0 and c["child_start"] < s1 and c["child_end"] > s0
    ]
    if not picked:
        # 兜底：偏移不可用时退回文本包含判定
        picked = [c for c in chunks if c["content"] in span_text or span_text in c["content"]]
        if not picked:
            problems.append(f"{doc_id[:12]}… 区间与任何子块无重叠（偏移与文本匹配均失败）")
            return [], problems
        problems.append(f"{doc_id[:12]}… 偏移不可用，退回文本匹配绑定")
    # 覆盖校验：子块按文档序拼接后应包含区间文本
    union = "".join(c["content"] for c in sorted(picked, key=lambda c: c["child_start"]))
    if span_text.strip() not in union and not any(
        c["content"].strip() == span_text.strip() for c in picked
    ):
        problems.append(f"{doc_id[:12]}… 覆盖校验失败（子块拼接不完全包含区间文本）")
    return [c["id"] for c in picked], problems


def kb_documents(api: Api, kb_id: str) -> list[dict]:
    data = api.req("GET", f"/api/knowledge-bases/{kb_id}/documents")["data"]
    if isinstance(data, dict):
        data = data.get("documents", [])
    return data


def wait_ready(
    api: Api, kb_id: str, expect: int, max_wait: int = 1800
) -> tuple[list[dict], list[dict]]:
    deadline = time.time() + max_wait
    while time.time() < deadline:
        docs = kb_documents(api, kb_id)
        pending = [d for d in docs if d["status"] in ("queued", "processing")]
        failed = [d for d in docs if d["status"] == "failed"]
        ready = [d for d in docs if d["status"] == "ready"]
        log(
            f"  文档状态: ready={len(ready)} pending={len(pending)} failed={len(failed)} / 期望 {expect}"
        )
        if not pending and len(ready) + len(failed) >= expect:
            return ready, failed
        time.sleep(10)
    raise SystemExit("等待文档 ready 超时")


def put_config(api: Api, kb_id: str, strategy: str, cfg: dict) -> None:
    resp = api.req("PUT", f"/api/knowledge-bases/{kb_id}/config", cfg)
    log(
        f"  策略 {strategy} 配置已生效: {json.dumps({k: resp['data'][k] for k in ('hybrid', 'rerank')}, ensure_ascii=False)}"
    )


def build_case_payload(chunk: list[dict], child_labels: str = "omit") -> list[dict]:
    """child_labels=human 时才提交子块标注；否则辅助 P/R/F1 记为缺失，
    避免把非人工核验的标注声明为 human。"""
    payload = []
    for c in chunk:
        item = {
            "question": c["question"],
            "reference_answer": c["reference_answer"],
            "reference_facts": c["facts"],
            "answerable": True,
            "relevant_document_ids": c["relevant_document_ids"],
        }
        if child_labels == "human":
            item["relevant_child_ids"] = c["relevant_child_ids"] or None
            item["annotation_method"] = "human"
        payload.append(item)
    return payload


def submit_and_collect(
    api: Api, kb_id: str, strategy: str, chunk: list[dict], child_labels: str = "omit"
) -> list[dict]:
    """提交一个批次并取回结果；失败返回空列表由上层重试。"""
    body = {
        "kb_id": kb_id,
        # 协议要求三档统一 rag 模式，隔离检索策略差异（关闭 agent 循环）
        "mode": "rag",
        "cases": build_case_payload(chunk, child_labels),
    }
    try:
        resp = api.req("POST", "/api/evaluations", body, timeout=300)
    except Exception as exc:  # noqa: BLE001
        log(f"  [{strategy}] 批次提交失败（{type(exc).__name__}），将在单题模式重试")
        return []
    rid = resp["data"]["id"]
    # 服务端同步执行，POST 返回时已结束；再取一次拿到完整结果
    item = api.req("GET", f"/api/evaluations/{rid}")["data"]
    status = item.get("status")
    results = item.get("results", [])
    log(f"  [{strategy}] run {rid[:8]} → {status}, 题数 {len(results)}")
    return results if status in ("completed", "partial_missing") else []


def run_strategy(
    api: Api,
    kb_id: str,
    strategy: str,
    config: dict,
    cases: list[dict],
    batch: int,
    parallel: int,
    child_labels: str = "omit",
) -> list[dict]:
    put_config(api, kb_id, strategy, config)
    batches = [cases[i : i + batch] for i in range(0, len(cases), batch)]
    log(f"  策略 {strategy}: {len(cases)} 题 / {len(batches)} 批（批={batch}，并行={parallel}）")
    results: list[dict] = []
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        futures = [
            pool.submit(submit_and_collect, api, kb_id, strategy, b, child_labels) for b in batches
        ]
        for idx, (b, fut) in enumerate(zip(batches, futures), 1):
            got = fut.result()
            if not got:
                # 批次整体失败：退回单题重试，避免整批丢失
                log(f"  批次 {idx}/{len(batches)} 失败，单题重试 {len(b)} 题")
                for c in b:
                    got.extend(submit_and_collect(api, kb_id, strategy, [c], child_labels))
                results.extend(got)
                continue
            results.extend(got)
            log(f"  进度 {idx}/{len(batches)} 批，累计 {len(results)} 题")
    return results


def aggregate(results: list[dict]) -> dict:
    from statistics import mean

    names = (
        "context_recall",
        "context_precision",
        "faithfulness",
        "answer_relevancy",
        "document_recall",
    )
    agg: dict = {}
    for name in names:
        values = [r["metrics"][name] for r in results if r.get("metrics", {}).get(name) is not None]
        agg[name] = round(mean(values), 4) if values else None
    refusals = [
        r["metrics"]["rejected"]
        for r in results
        if r.get("metrics", {}).get("rejected") is not None
    ]
    agg["refusal_rate"] = round(mean(refusals), 4) if refusals else None
    agg["valid_cases"] = sum(1 for r in results if r["status"] == "passed")
    agg["missing_cases"] = sum(1 for r in results if r["status"] == "missing")
    return agg


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", help="平台地址，离线校验时可省略")
    parser.add_argument("--username", help="评测账号，离线校验时可省略")
    parser.add_argument("--password", help="评测账号密码，也可设置 BENCH_PASSWORD")
    parser.add_argument("--review-file", type=Path, help="人工确认文件，仅入库时可省略")
    parser.add_argument("--credentials-csv", type=Path, help="正式评测时用于事实分解的百炼配置")
    parser.add_argument("--pg-container", help="正式评测时读取子块的 PostgreSQL 容器名或 ID")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    parser.add_argument("--strategies", default="dense,hybrid,full")
    parser.add_argument(
        "--parallel", type=int, default=4, help="并行批次数，受平台 MODEL_CONCURRENCY 约束"
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1,
        help="每批题数，默认 1。平台单次请求超时为 300 秒",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check-only", action="store_true", help="只校验人工确认文件，不调用任何服务"
    )
    mode.add_argument(
        "--ingest-only", action="store_true", help="仅导入文档并记录索引快照，输出知识库 ID"
    )
    parser.add_argument(
        "--allow-excluded",
        action="store_true",
        help="允许排除无证据题。若同时存在存疑题，会使用其修正答案",
    )
    parser.add_argument(
        "--include-flagged",
        action="store_true",
        help="把存疑题的修正答案纳入评测（逐条记录存疑说明）",
    )
    parser.add_argument(
        "--child-labels",
        choices=["human", "omit"],
        default="omit",
        help="默认 omit 不提交子块标注。仅当标注已由人工核验时可选择 human",
    )
    parser.add_argument("--kb-id", help="复用已入库的评测知识库（跳过上传，校验 ready 后直接评测）")
    args = parser.parse_args()

    if not args.ingest_only:
        if not args.review_file or not args.review_file.is_file():
            parser.error("请通过 --review-file 指定人工确认文件")
        review = load_review(args.review_file)
        log(
            f"人工确认: done={len(review['done'])} noev={len(review['noev'])} "
            f"flag={len(review['flagged'])} 未完成={len(review['missing'])}"
        )
        if args.check_only:
            for t in review["missing"]:
                print("  未完成:", t)
            for t in review["noev"]:
                print("  无证据:", t)
            for t in review["flagged"]:
                print("  存疑  :", t)
            ok = not review["missing"] and not review["noev"] and not review["flagged"]
            print("人工确认文件校验通过" if ok else "需先解决上述条目")
            sys.exit(0 if ok else 1)
        if review["missing"]:
            raise SystemExit("请先完成所有测试题的核对")
        if review["flagged"] and not (args.allow_excluded or args.include_flagged):
            print("以下测试题被标记为存疑")
            for t in review["flagged"]:
                print("  flag  :", t)
            raise SystemExit("请先核对存疑题，或传 --include-flagged 纳入修正答案")
        if review["noev"] and not args.allow_excluded:
            print("以下测试题被标记为无证据")
            for t in review["noev"]:
                print("  noev  :", t)
            raise SystemExit("请确认后传 --allow-excluded 排除")

    args.password = args.password or os.environ.get("BENCH_PASSWORD")
    if not args.api_base or not args.username or not args.password:
        parser.error("需要 --api-base、--username 和 BENCH_PASSWORD 或 --password")
    if not args.ingest_only and (not args.credentials_csv or not args.pg_container):
        parser.error("正式评测需要 --credentials-csv 和 --pg-container")
    allow = fetch_allowlist()
    if not args.ingest_only:
        protocol_path = PREPARED / "protocol.json"
        configs = json.loads(protocol_path.read_text(encoding="utf-8"))["fair_retrieval_configs"]
        strategies = [s.strip() for s in args.strategies.split(",")]
        if any(s not in configs for s in strategies):
            parser.error("请在 protocol.json 中为所选策略设置 fair_retrieval_configs")
        with args.credentials_csv.open(encoding="utf-8-sig", newline="") as credentials:
            creds = {row[0]: row[1] for row in csv.reader(credentials) if len(row) >= 2}
        api_key, chat_base = creds["apiKey"], creds["openAiCompatible"]

    api = Api(args.api_base)
    try:
        login = api.req(
            "POST", "/api/auth/login", {"username": args.username, "password": args.password}
        )
        token = login["data"]["access_token"]
        log("登录成功")
    except RuntimeError:
        api.req(
            "POST", "/api/auth/register", {"username": args.username, "password": args.password}
        )
        token = api.req(
            "POST", "/api/auth/login", {"username": args.username, "password": args.password}
        )["data"]["access_token"]
        log("注册并登录成功")
    api = Api(args.api_base, token)
    if args.kb_id:
        kb_id = args.kb_id
        log(f"复用知识库 {kb_id}")
        ready, failed = wait_ready(api, kb_id, len(allow), max_wait=120)
        if len(ready) < len(allow):
            raise SystemExit(f"复用库 ready 文档 {len(ready)} 少于语料 {len(allow)}，不能评测")
    else:
        kb = api.req(
            "POST",
            "/api/knowledge-bases",
            {
                "name": f"bench-crud-{time.strftime('%m%d-%H%M')}",
                "description": "CRUD-RAG 公开基准 · 隔离评测库",
            },
        )["data"]
        kb_id = kb["id"]
        log(f"知识库 {kb_id}")

        # 3. 上传语料
        log(f"上传 {len(allow)} 份语料 …")
        for i, item in enumerate(allow, 1):
            p = Path(item["path"])
            if not p.exists():
                raise SystemExit(f"语料缺失: {p}")
            api.upload(f"/api/knowledge-bases/{kb_id}/documents", p)
            if i % 50 == 0:
                log(f"  已上传 {i}/{len(allow)}")
        ready, failed = wait_ready(api, kb_id, len(allow))
        if failed:
            log(f"  !! {len(failed)} 份入库失败，检查后重跑")
            for f in failed[:5]:
                log(f"    失败: {f['filename']} {f.get('error', '')}")
    kb_list = api.req("GET", "/api/knowledge-bases")["data"]
    kb_now = next((k for k in kb_list if k["id"] == kb_id), {})
    freeze = {
        "kb_id": kb_id,
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "kb_revision": kb_now.get("revision"),
        "documents": [
            {
                "id": d["id"],
                "filename": d["filename"],
                "status": d["status"],
                "index_revision": d.get("index_revision"),
            }
            for d in ready
        ],
    }
    log(f"索引冻结: {len(ready)} 份 ready 文档, kb_revision={freeze['kb_revision']}")
    if args.ingest_only:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        state_path = args.out_dir / "ingested_kb.json"
        state_path.write_text(
            json.dumps(
                {"kb_id": kb_id, "freeze": freeze, "documents_total": len(ready)},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        log(f"仅入库模式完成。知识库 ID: {kb_id}")
        log(f"正式评测加参数: --kb-id {kb_id}")
        log(f"状态文件: {state_path}")
        return

    # 4. 原子事实
    crud = {
        c["case_id"]: c
        for c in json.loads((PREPARED / "crud" / "cases.json").read_text(encoding="utf-8"))
    }
    cases = []
    fact_report = []
    for t in review["includable"]:
        c = crud[t]
        rec = review["cases"][t]
        texts = []
        for ev in c["official_evidence"]:
            doc_file = PREPARED / "corpus" / f"{ev['document_id']}.txt"
            texts.append(doc_file.read_text(encoding="utf-8") if doc_file.exists() else "")
        raw_facts = decompose_facts(api_key, chat_base, c["question"], rec["confirmed_answer"])
        facts, dropped = [], []
        for f in raw_facts:
            (facts if verify_fact(f, texts, rec["confirmed_answer"]) else dropped).append(f)
        fallback_used = False
        if not facts:
            # 模型分解与逐字校验冲突时，回退为答案的标点切分：
            # 切分片段必然是确认答案的逐字子串，保持可追溯性，避免整题丢弃。
            facts = [
                part.strip()
                for part in re.split(r"[。；;，、]", rec["confirmed_answer"])
                if len(part.strip()) >= 4
            ] or [rec["confirmed_answer"].strip()]
            fallback_used = True
            log(f"  {t[:36]}… 模型事实全部未通过逐字校验（{len(dropped)} 条），回退答案切分")
        fact_report.append(
            {
                "case_id": t,
                "raw": raw_facts,
                "kept": facts,
                "dropped": dropped,
                "fallback_used": fallback_used,
            }
        )
        cases.append(
            {
                "question": c["question"],
                "reference_answer": rec["confirmed_answer"],
                "facts": facts,
                # 先记外部语料 ID，绑定阶段统一映射为平台文档 UUID 后再送入评测
                "external_document_ids": [ev["document_id"] for ev in c["official_evidence"]],
                "spans": rec["confirmed_evidence_spans"],
            }
        )
    log(
        f"原子事实完成: {len(cases)} 题，丢弃 {sum(len(f['dropped']) for f in fact_report)} 条不可定位事实"
    )

    # 5. 证据区间绑定 → 真实子块 ID
    # owner_id/kb_id 需要平台内部 ID：从任意文档 chunks 的权限校验反推不可行，
    # 直接查询 PG 的 owner_id（按 kb 内文档聚合）。
    doc_ids = [d["id"] for d in ready]
    quoted = ",".join(f"'{d}'" for d in doc_ids)
    owner_rows = run_sql_in_container(
        args.pg_container,
        f"SELECT DISTINCT owner_id, kb_id FROM chunk_vector WHERE doc_id IN ({quoted}) LIMIT 1;",
    ).strip()
    if not owner_rows:
        raise SystemExit("PG 中找不到上传文档的子块，绑定中止")
    owner_id, pg_kb_id = owner_rows.split("|")
    log(f"绑定依据: owner={owner_id[:8]}… kb={pg_kb_id[:8]}…")
    # 外部语料 ID → 平台文档 UUID：上传文件名为 doc-<sha>.txt
    ext_to_platform = {Path(d["filename"]).stem: d["id"] for d in ready}
    bind_problems = []
    for c in cases:
        # 相关文档 ID 必须用平台 UUID，否则 document_recall 恒为 0
        c["relevant_document_ids"] = [
            ext_to_platform[e] for e in c["external_document_ids"] if e in ext_to_platform
        ]
        missing_docs = [e for e in c["external_document_ids"] if e not in ext_to_platform]
        if missing_docs:
            bind_problems.append(
                f"{c['question'][:20]}… 相关文档不在 ready 集合: {missing_docs[:2]}"
            )
        c["relevant_child_ids"] = []
        for span in c["spans"]:
            platform_doc = ext_to_platform.get(span["document_id"])
            if platform_doc is None:
                bind_problems.append(f"外部文档 {span['document_id'][:16]}… 不在本次 ready 集合中")
                continue
            local_span = dict(span, document_id=platform_doc)
            ids, problems = bind_case_spans(
                api, args.pg_container, owner_id, pg_kb_id, local_span, {}
            )
            c["relevant_child_ids"].extend(ids)
            bind_problems.extend(problems)
        c["relevant_child_ids"] = sorted(set(c["relevant_child_ids"]))
        if not c["relevant_child_ids"]:
            bind_problems.append(f"{c['question'][:20]}… 全部区间绑定失败")
    log(f"区间绑定完成，问题 {len(bind_problems)} 条")
    for p in bind_problems[:10]:
        log(f"  !! {p}")

    # 6. 三档策略评测
    args.out_dir.mkdir(parents=True, exist_ok=True)
    all_results: dict[str, list[dict]] = {}
    for strategy in strategies:
        log(f"=== 策略 {strategy} ===")
        all_results[strategy] = run_strategy(
            api,
            kb_id,
            strategy,
            configs[strategy],
            cases,
            args.batch_size,
            args.parallel,
            args.child_labels,
        )

    # 7. 汇总与导出
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "protocol": protocol_path.name,
        "platform": {"mode": "rag"},
        "run_config": {
            "batch_size": args.batch_size,
            "parallel": args.parallel,
            "strategies": strategies,
            "fair_retrieval_configs": {s: configs[s] for s in strategies},
        },
        "review_file_sha256": hashlib.sha256(args.review_file.read_bytes()).hexdigest(),
        "freeze": freeze,
        "strategies": {},
        "fact_report": fact_report,
        "case_document_map": {
            c["question"]: {
                "external_document_ids": c["external_document_ids"],
                "platform_document_ids": c["relevant_document_ids"],
                "relevant_child_ids": c["relevant_child_ids"],
            }
            for c in cases
        },
        "bind_problems": bind_problems,
        "annotation": {
            "provenance": review["provenance"],
            "child_labels_submitted": args.child_labels == "human",
            "child_labels_note": "已提交人工子块标注"
            if args.child_labels == "human"
            else "未提交子块标注，辅助 P/R/F1 记为缺失",
            "flagged_notes": {
                t: (review["cases"][t].get("notes") or "")[:500] for t in review["flagged"]
            },
            "included_flagged": bool(review["flagged"]),
        },
        "cases_noev": review["noev"],
        "cases_flagged": review["flagged"],
    }
    for strategy, results in all_results.items():
        report["strategies"][strategy] = {
            "aggregate": aggregate(results),
            "results": results,
        }
    ts = time.strftime("%Y%m%d-%H%M%S")
    out_json = args.out_dir / f"crud_bench_report_{ts}.json"
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"报告已写入 {out_json}")
    for strategy in strategies:
        agg = report["strategies"][strategy]["aggregate"]
        log(
            f"  {strategy}: valid={agg['valid_cases']} missing={agg['missing_cases']} "
            f"refusal={agg['refusal_rate']} CR={agg['context_recall']} CP={agg['context_precision']} "
            f"F={agg['faithfulness']} AR={agg['answer_relevancy']}"
        )


if __name__ == "__main__":
    main()
