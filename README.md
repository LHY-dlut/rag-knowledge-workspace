# 知序 Agentic RAG 知识工作台

面向个人与小团队的多格式文档问答工程：通过检索证据、受限的 Agent 循环与后端引用校验，生成可回到原文的回答；通过双库索引发布、任务租约和持久 SSE 处理索引切换、后台任务与断线恢复。

**当前是 Light Check 候选分支 `opt/light-check-20261025`。业务源码固定在 `a26f6f7`，本文为后续独立文档提交；未合并 main。** 已完成真实双库与百炼上的固定30题、三臂90单元对照。它是用于开发回归和机制验证的工程版本，未宣称真实客户上线或当前版本24小时长稳通过。

## 核心机制

- **文档与证据管理**：PDF、DOCX、XLSX、Markdown、TXT；递归/短段/父子分块，保存原文偏移、出处、父子关系与文档版本。
- **混合检索**：Vector＋jieba BM25 双路召回，以排名进行 RRF 融合，再用 Rerank 精排，回溯父块并限制上下文预算；保留原始精排分数与候选轨迹。
- **有界 Agent 流程**：显式 LangGraph 编排 route/rewrite/retrieve/grade/generate/check/fallback；检索、生成各有重试上限，草稿和正式答案分离。
- **引用与事实核验**：后端校验引用 ID、逐字证据位置与数字字面依据，语义核验处理时间、主体、否定和条件；这些检查仍可能误拒或漏错，详见下方实测。
- **安全索引发布**：MySQL 保存业务状态，PostgreSQL＋pgvector 保存1024维向量；可恢复发布隔离未完成索引，租约、取消和文档版本检查阻止过期执行器或迟到答案发布。
- **可恢复流式任务**：独立 API/worker，MySQL 持久运行队列与按序号保存的 SSE 事件，支持续订、去重、重启回放和终态补偿。
- **可复查评测**：保存候选、来源、节点判断、引用、耗时与调用账本；官方标签、AI审阅标签、系统结果和Judge分数分别留存。

技术栈：Python、FastAPI、Tortoise ORM、LangGraph、MySQL 8.4、PostgreSQL 18/pgvector 0.8.6、Vue、Docker Compose、SSE。依赖沿用 `requirements.lock` 和前端锁文件。

```mermaid
flowchart LR
    U[上传文档] --> P[解析与父子分块]
    P --> I[双库可恢复索引发布]
    I --> R[Vector与BM25 / RRF / Rerank]
    Q[用户问题] --> A[route / rewrite]
    A --> R
    R --> G[grade]
    G -->|有据| W[generate 草稿]
    G -->|不足且可重试| A
    G -->|达到上限| F[fallback]
    W --> C[引用与事实 check]
    C -->|通过| S[正式回答 / 持久SSE]
    C -->|有界反馈重生成| W
    C -->|仍不通过| F
```

## 本轮改动：限制 Check 的调用放大

Strict 保留原有核验流程。Light 仅替换 Check：一次结构化语义核验，失败时最多一次带反馈重生成，再核验一次，整个核验/修订阶段最多3次实际模型请求。引用、逐字证据、数字、来源版本、租约与发布检查保留，检索和 Grade 不改。

Light 是显式 `RAGAgent(..., check_policy="light")` 的候选能力，由评测适配器启用。**当前 API/UI 仍默认 Strict，没有自动切换默认策略。**

## 2026-10-27 同批真实对照

固定20题CRUD（含3道限定回答）＋5题错误年份＋5题RGB无依据给定上下文；516文档、516父块、1000子块。每题 Native/Strict/Light 各一次，共90单元，真实 MySQL、PostgreSQL/pgvector 和百炼。

三臂同用 Full 检索、3000字符/5来源、240秒、单并发，关闭改写/多查询/HyDE。Native 是相同检索后一次生成；Strict 与 Light 用同一张 Agent 图，只改变 Check。固定模型为 qwen-plus、text-embedding-v4、gte-rerank-v2。

| 指标 | Native | Strict | Light |
|---|---:|---:|---:|
| CRUD完全正确：AI原文复核，固定20题 | 12/20 | 3/20 | 8/20 |
| CRUD完全正确：自动Judge | 18/20 | 3/20 | 8/20 |
| 负样本完整正确处理：AI原文复核 | 7/10 | 10/10 | 10/10 |
| 全30题Check LLM调用 | 0 | 472 | 28 |
| 全30题总LLM调用 | 30 | 629 | 173 |
| 全30题客户端墙钟P50（秒；不含裁判） | 8.5 | 104.0 | 43.9 |
| 全30题客户端墙钟P95（秒；不含裁判） | 14.0 | 244.4 | 99.1 |
| 全30题生成估算费用（元，含未知预留） | 0.1262 | 2.8593 | 0.7708 |

相对 Strict，本批 Light 总LLM调用减少 **72.5%**，Check调用减少 **94.1%**，生成估算成本减少 **73.0%**。同题 Graph 纯业务耗时可核对 28 题，P50 为 **90.1→36.7秒**；2个Strict失败单元缺少完整Graph封装，所以另列全部30题客户端墙钟（包括独立进程启动开销）。超时与失败没有删除，也没有按0秒处理。

### Ragas四项：CRUD均值与有效N

使用Ragas 0.4.3、qwen-plus温度0；AR使用text-embedding-v4、strictness=3。

| 指标 | Native | Strict | Light |
|---|---:|---:|---:|
| Faithfulness | 0.9249（n=19） | 0.8750（n=4） | 0.9259（n=9） |
| Answer Relevancy | 0.8738（n=20） | 0.9602（n=4） | 0.9086（n=10） |
| Context Precision | 0.9000（n=20） | 0.9211（n=19） | 0.8991（n=19） |
| Context Recall | 1.0000（n=20） | 1.0000（n=20） | 1.0000（n=19） |

FA/AR只对实质发布答案适用，各臂分母不同；共同作答配对结果另存，不用这些条件均值替代端到端正确率。CP/CR针对冻结参考事实与上下文，RGB给定上下文另轨统计。没有返回分数的字段保留缺失。

Strict→Light共同有效4题的FA为0.8750→0.8333、AR为0.9602→0.9643；**本轮不能声称Faithfulness得到提升**。主要观察到的收益是调用、耗时和正确发布数，未把条件分母变化当成质量增益。

**结果取舍与局限：**

- Light相对Strict提高了固定20题的正确发布数，但仍少于Native；本轮没有证明Agent整体回答质量优于Native。
- 两Agent的10道负样本本次都由Grade拒绝，不能据此宣称Light的语义Check独立实现零错误放行。
- 武汉GDP题在三臂均发生排名/范围错误；Light仍有4道完整受支持草稿被数字片段绑定误拒。Ragas高分也存在漏判，Judge与AI原文复核的冲突全部保留。
- 原5题冒烟中成功的蓝皮书题，本轮在相同上下文下被Light拒答；单次运行存在模型波动。
- 这是固定分层、缩减语料上的**开发回归集**，标签为官方标签＋AI语义审阅，不是新增人工金标或完整官方基准成绩。只跑一次，结果后未继续调参。

本批总计 1700 次供应商派发，估算 4.6670 元（生成、评分与探针合计），在2400次/8元硬上限内；未知请求 8 条未自动重放。费用是冻结计价函数的用量估算，不是供应商账单。

完整逐题报告、冻结题目、原始答案/分数、评分恢复来源与账本位于工作区 `e2e_eval/runs/final_30q_20261027/`，主报告为 `FINAL_30Q_COMPARISON.md`。历史报告和原5题人工标签保持原样。

## 本地启动

需要 Docker Engine/Compose；Python 3.12+ 用于生成配置。在本仓库目录执行：

```powershell
python -X utf8 scripts/setup_env.py --mode production
```

该脚本不覆盖已有 `.env`。首次启动在 `.env` 临时设置 `ENABLE_REGISTRATION=true`；若8080占用，修改 `RAG_HTTP_PORT` 为未占用端口。随后：

```powershell
docker compose -p zhixu-rag-light-demo up --build -d --scale worker=2
```

打开 `http://127.0.0.1:8080`（或自己设置的端口），创建账号，上传文档，等待入库完成后提问。账号创建后将注册开关改回false并重新执行上述up命令。

默认 `MODEL_PROVIDER=demo`，使用真实双库演示工程流程，不产生模型费用。接真实百炼时，在本地 `.env` 设置 `MODEL_PROVIDER=dashscope` 及 `DASHSCOPE_API_KEY`、`DASHSCOPE_HTTP_BASE_URL`、`DASHSCOPE_CHAT_BASE_URL`；地址需匹配实例所在区域。不要把凭据提交到仓库。新Compose项目使用独立命名卷，已有业务数据不用迁移或删除。

只停止这个演示项目：

```powershell
docker compose -p zhixu-rag-light-demo stop
```

## 验证范围与历史

本批验证了真实双库上的Graph与模型对照及数据冻结一致性，没有重新执行HTTP/SSE、浏览器、OCR或24小时长稳验收。候选准备阶段既有回归为831通过、1个文件清理偶发失败、24跳过；原失败保留，本批未修改该模块或重新跑完整pytest。它们不与90个评测单元相加计作测试数量。

以前版本的联调和长稳记录只属于各自版本，不能借用为本候选的生产结论。原验收及首次实验见 [验收记录](docs/acceptance/)、[早期公开基准](benchmark/results_crud_20261005.md)、[拒答归因复核](docs/refusal_attribution_v83.md)。启动与备份细节见 [启动与运维](docs/启动与运维.md)；工程来源及借鉴见 [来源与功能映射](docs/来源与功能映射.md)、[复现与学习指南](docs/项目复现与学习指南.md)。
