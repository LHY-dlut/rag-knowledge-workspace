# CRUD-RAG 检索评测

离线工具可以核对 CRUD-RAG 和 RGB 标注、校验 CRUD-RAG 测试题、生成 Markdown 报告。在线评测只运行 CRUD-RAG，比较向量检索、混合检索和混合检索加重排。指标定义和实验结果见[评测说明](../docs/evaluation.md)。

修复前按字面比较数字的 Light 运行记录，可用 [replay_light_checks.py](replay_light_checks.py) 离线重放引用与数字规则。它固定原模型判断、原文和草稿，校验旧审计并记录新旧差异，不调用模型。[分层对照方案](../docs/agent_policy_experiments.md)说明固定草稿与端到端实验的不同用途。

## 准备数据

仓库不分发第三方语料与标注。请从对应数据集的发布方获取有权使用的文本和题目，按下表整理成 UTF-8 文件。入库时只读取指定数据目录内的清单和语料。以下 Bash 命令均从仓库根目录执行。

```bash
export BENCH_PREPARED_DIR="$PWD/prepared_v2"
```

| 数据目录中的文件 | 内容 |
| --- | --- |
| `corpus/<document_id>.txt` | 每份文档一个文件，按内容去重。文件名去掉扩展名后即文档 ID |
| `crud/cases.json` | 题目数组。下方示例的证据是原文「周一开馆。」的前两个字符，区间左闭右开 |
| `manifest.json` | 自备数据清单，可记录数据版本和文件摘要。核对页面会计算此文件的 SHA-256 |
| `human_review_queue.json` | 核对队列，如 `{"cases":[{"case_id":"q1","review_status":"pending"}]}`，每个核对条目一行记录 |
| `rgb/cases.json`、`rgb/contexts.json` | 只核对 CRUD-RAG 时将这两个文件都设为 `[]` |
| `crud_ingestion_allowlist.json` | 入库清单，如 `{"documents":[{"external_document_id":"doc1","path":"corpus/doc1.txt"}]}`，路径相对于数据目录 |

```json
[
  {
    "case_id": "q1",
    "split": "test",
    "task": "qa",
    "question": "哪天开馆？",
    "reference_answer": "周一",
    "official_evidence": [{"document_id": "doc1", "start": 0, "end": 2}]
  }
]
```

如需核对 RGB，题目数组包含 `case_id`、`question`、`official_answer`。上下文数组包含 `case_id`、`base_case_id`、`condition`、`noise_rate`、`context_document_ids`、`official_expected_answerable`、`official_relevant_document_ids`。用 `base_case_id` 关联题目，将上下文的 `case_id` 加入核对队列。

## 离线核对

```bash
python benchmark/build_review_tool.py
```

在浏览器打开 `benchmark/human_review_tool.html`，逐题确认答案并从原文选取证据。将导出的 `human_review_confirmed_v1.json` 保存到数据目录。页面内嵌原文，请与标注文件一同保存在本地。

```bash
review="$BENCH_PREPARED_DIR/human_review_confirmed_v1.json"
python benchmark/run_crud_benchmark.py --check-only --review-file "$review"
```

校验只读取确认文件和 `crud/cases.json`。每道 `test` 题都应有 `done` 记录、非空的 `confirmed_answer` 和 `confirmed_evidence_spans`。缺题、未确认、存疑或无证据时，命令返回非零状态。请先处理这些条目，再运行下列命令。

## 在线入库与评测

使用独立的评测实例和账号，将账号密码放在环境变量 `BENCH_PASSWORD` 中。入库会创建知识库并上传语料，使用远程向量模型时会产生费用。登录失败时脚本会尝试注册。

```bash
api=http://127.0.0.1:8080
python benchmark/run_crud_benchmark.py --api-base "$api" --username bench_admin --ingest-only
```

核对 `benchmark/out/ingested_kb.json` 中的文档数与清单一致。将下列检索配置保存为数据目录中的 `protocol.json`。其余参数沿用 [RetrievalConfig](../app/schemas.py) 的默认值。

```json
{
  "fair_retrieval_configs": {
    "dense":  {"hybrid": false, "rerank": false, "candidate_k": 16, "context_k": 4, "context_chars": 10000},
    "hybrid": {"hybrid": true,  "rerank": false, "candidate_k": 16, "context_k": 4, "context_chars": 10000},
    "full":   {"hybrid": true,  "rerank": true,  "candidate_k": 16, "context_k": 4, "context_chars": 10000}
  }
}
```

**正式评测会产生模型费用。** 脚本直接把问题与确认答案发给百炼 `qwen-plus` 分解事实，即使平台使用 `demo` 模式也会发出请求。请将百炼配置保存在仓库外的两列 CSV 中，第一列分别填 `apiKey` 和 `openAiCompatible`，第二列填对应密钥和兼容接口基址。把 CSV 文件路径放入环境变量 `BENCH_CREDENTIALS_CSV`。

脚本通过 Docker 读取 PostgreSQL 文档子块，依次更新指定知识库的检索配置并向平台提交评测。平台调用模型也可能产生费用。下例沿用首页的 Compose 项目名 `inkseek`，使用独立评测实例时请同时替换项目名和 API 地址。

```bash
kb=$(python -c 'import json; print(json.load(open("benchmark/out/ingested_kb.json", encoding="utf-8"))["kb_id"])')
python benchmark/run_crud_benchmark.py --api-base "$api" --username bench_admin \
  --review-file "$review" --credentials-csv "$BENCH_CREDENTIALS_CSV" \
  --pg-container "$(docker compose -p inkseek ps -q postgres)" --kb-id "$kb"
```

运行完成后，使用命令输出的 JSON 路径离线生成同名 Markdown 报告。

```bash
python benchmark/make_report.py benchmark/out/crud_bench_report_YYYYmmdd-HHMMSS.json
```
