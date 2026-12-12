# 本地运行与配置

[首页](../README.md) · [问答流程](architecture.md) · [部署与备份](operations.md)

## 模型与工具配置

用 Docker Compose 启动时在本地 `.env` 填写配置，改动后重新运行 `docker compose -p inkseek up -d`。已有部署请沿用首次启动的项目名，以便继续挂载原有数据卷。API 和 worker 使用同一组参数。

如果外部工具按名称筛选，请检查 MCP 客户端 `inkseek-rag`、服务端 `inkseek-tools` 和 OpenTelemetry scope `inkseek-rag`。工具名和调用参数保持不变。

| 设置 | 默认 | 用途 |
|---|---|---|
| `MODEL_PROVIDER` | `demo` | 本地词法模拟。改用 `dashscope` 时填写 `DASHSCOPE_API_KEY`、`DASHSCOPE_HTTP_BASE_URL` 和 `DASHSCOPE_CHAT_BASE_URL`，两个地址需匹配实例地域。真实模型会产生调用费用。 |
| `ANSWER_CHECK_POLICY` | `strict` | `light` 只支持百炼。保留引用、年份及片段绑定检查，每轮做一次结构化语义核验，最多反馈修订一次。核验与修订合计至多三次模型请求，另计检索、证据评估和首次生成。 |
| `TOOL_TRANSPORT` | `local` | 设置 `mcp` 后用 stdio 启动内置 MCP 服务。可试问“计算 6*7”或“现在几点”。 |
| `LANGFUSE_BASE_URL`、`LANGFUSE_PUBLIC_KEY`、`LANGFUSE_SECRET_KEY` | 留空 | 三项全部设置后，进程才会把节点耗时和状态发送到指定项目。填写可信的 Langfuse 站点地址，不带 API 路径。 |

本机直接用 Python 运行时，Langfuse 的三项配置需要导出为进程环境变量。导出器通过 [OTLP/HTTP](https://langfuse.com/integrations/native/opentelemetry) 发送运行 ID 的哈希、节点名、序号、时间与执行状态，不发送用户问题、文档内容、答案或异常正文。单次导出等待上限 0.5 秒，失败不重试。启用追踪会增加请求耗时。

### 不用 Docker 的本地演示

在无生产配置的独立目录中使用 Python 3.12 和 Node.js 22.12+。激活虚拟环境后在仓库根目录运行下面的命令。不要让本地演示指向已有的业务数据库。

```bash
python -m pip install -e ".[dev]"
python -X utf8 scripts/setup_env.py --mode demo
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在另一终端运行 `cd frontend`、`npm ci` 和 `npm run dev`。打开 [本地页面](http://127.0.0.1:5173)。此方式用 SQLite 和本地模型，适合检查流程和界面。切换到真实向量检索前需重新建立对应索引。

在本机开发模式中，FastAPI 提供[交互式 API 文档](http://127.0.0.1:8000/docs)和 [OpenAPI 定义](http://127.0.0.1:8000/openapi.json)。浏览器访问前端时使用 Vite 的 `/api` 代理。

## 知识库选项

到「检索策略」打开相应选项，两项默认均关闭。API 中对应 `structured_filters` 和 `adaptive_grade`。

- `标签:产品 类型:md 文件:星河 星河项目的代号是什么？` 限定标签、扩展名和文件名子串。也支持 `在标签为产品的文档中，星河项目的代号是什么？`。手动筛选和问题前缀同时生效，多个标签必须全部匹配。旧字段 `metadata_filter` 仍可读取，显式筛选条件始终有效。冲突的类型会报错，找不到资料时不会自动扩大检索范围。
- 首轮 Agent 问答在无对话历史、问题未改写、原文完整且候选未出现其他父块时，可对代号、简称、全称这类明确的单句陈述直接绑定证据。数量、时点、复合条件等仍走原来的 Grade。文档范围为空时会停止无效重试。两条路径都不能绕过生成后的核验。
- 只复用同次运行内上一轮的检索结果。用户、资料版本、问题、筛选条件或检索参数变化后需要重检。BM25 缓存还记录文档索引版本。[相关测试](../tests/test_metadata.py)覆盖标签变更、旧缓存和冲突约束。

### 怎么看检索复用

同一次问答完成两轮检索后，在「执行过程」和「查看完整记录」里都能看到汇总。比如经过四轮检索，首轮调用检索器、后三轮复用结果，就会显示 4 轮、1 次调用、3 次复用。每轮仍可重新判断证据。未完成的节点不计入轮次，旧记录缺少复用标记时会单独标明。

![演示模式下的检索汇总，4 轮检索中调用检索器 1 次，复用结果 3 次](images/retrieval-reuse.png)

### 人工确认

页面请求设置 `review_artifacts=true`。如果提问时选择图表、报告或网页，系统先保存正式回答和待确认状态，释放 worker。此时还没有生成文件。

1. `GET /api/runs/{run_id}` 返回 `artifact_review`，刷新页面也可继续处理。
2. 向 `POST /api/runs/{run_id}/artifact-review` 提交 `{"approved": true}` 或 `{"approved": false}`。
3. 确认时锁定记录，校验用户、来源版本和引用，重复确认复用已有成果。放弃保留原回答。来源变化需重新提问。

确认发生在成果落盘前。为兼容已有 API 客户端，未指定 `review_artifacts` 时保留原来的直接生成行为。对启用了确认的普通回答另行生成成果时，`POST /api/runs/{run_id}/artifacts` 还需传 `confirmed=true`。待确认的申请不能通过该接口绕过审批。

### 从失败样本到回归

“没有帮助”可能指没找对资料，也可能指引用对了但解释错了。一次点踩不会改变整份文档的搜索权重。

在「对话反馈」中订正预期回答，并填入需要覆盖的事实。如果资料本身没有提供答案，可选“应拒答”。回归样本会保存解析后的问题、筛选范围、对话历史和原问答模式。仅将适合留作样本的内容录入评测集。点击「运行回归」后，系统采用当前知识库策略和默认提示词重新执行。

结果中的 `decision_correct` 只比较应答或拒答的选择。内容是否正确仍需对照出处和参考事实。[评测说明](evaluation.md)区分了页面评分和离线 Ragas 实验。

## 本地检查

```bash
python -m pytest -m "not integration" -q
cd frontend
npm test
npm run build
```

[端到端用例](../tests/test_supervisor_flow.py)覆盖受限检索、冲突证据回退、MCP 工具、并发确认、来源更新和拒答回归。MCP 测试实际启动本地子进程，Langfuse 测试使用模拟 HTTP 接收端。运行双库用例需要单独配置空的测试库。

浏览器脚本为 [scripts/ui_e2e.cjs](../scripts/ui_e2e.cjs)。它会创建测试账号并上传合成资料，只应在独立演示环境运行。设置 `UI_OFFLINE_EXTRAS=1` 可额外验证标签筛选、原文直判、检索复用、移动端导航、切库和退出时的草稿隔离。
