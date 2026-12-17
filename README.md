# 墨索 · InkSeek

墨索是一款基于 LangGraph 的文档问答工作台。上传 PDF、DOCX、XLSX、Markdown 或纯文本，提问后点回答里的 `[S1]` 就能展开原文。遇到拒答时，可以在执行记录里查看检索到了什么、为什么重试、哪些证据还不够。

[快速启动](#快速启动) · [检索与核验](docs/architecture.md) · [运行配置](docs/workflow.md) · [评测结果](docs/evaluation.md) · [部署与备份](docs/operations.md)

![墨索问答页。点击引用可对照高亮原文，核对后确认保存报告。右侧显示执行步骤与耗时](docs/images/answer-review.png)

*本地演示使用词法匹配，截图中的节点耗时不代表真实模型性能。* [查看登录页](docs/images/login.png)

## 四轮检索，为什么只调用一次检索器？

同一次问答里，模型可能需要重新判断已有证据。墨索会先检查查询、筛选条件、检索参数和文档版本。条件没变就复用上一轮结果，问题被改写或资料更新后再检索。

| 场景 | 观察结果 |
|---|---|
| [本地演示](docs/workflow.md#怎么看检索复用) | 一次证据不足的问答经过 4 轮检索，检索器实际调用 **1 次**，复用 **3 次** |
| [49 条历史轨迹回放](docs/evaluation.md#检索复用的独立回放) | 检索器调用 **142 → 49**，证据判断仍为 142 次。这里统计的是检索工作量 |

核验越多，回答就越好吗？在[一次 30 题开发集对照](docs/evaluation.md#直接生成严格核验与轻量核验)中，按 AI 对照原文复核，直接生成完整答对 12/20 道问答，轻量核验答对 8/20 道。另 10 道负例里，直接生成正确处理 7 道，轻量流程在生成前拦下了全部 10 道。

## 快速启动

需要 Docker Compose 和 Python 3.12+。从仓库根目录生成本地配置和随机密码。已有 `.env` 时，脚本会退出并保留原文件。

```bash
python -X utf8 scripts/setup_env.py --mode production
```

**已有部署请沿用最初的 Compose 项目名和数据卷**，下例的 `inkseek` 适用于新安装。首次使用，在 `.env` 中把 `ENABLE_REGISTRATION` 改为 `true`，然后启动服务。

```bash
docker compose -p inkseek up --build -d
```

打开 [127.0.0.1:8080](http://127.0.0.1:8080)，注册账号并创建知识库。注册完成后将开关改回 `false`，执行 `docker compose -p inkseek up -d` 使配置生效。

默认使用 MySQL 和 PostgreSQL / pgvector，模型采用本地词法模拟，无需 API Key。也可以[用 SQLite 在本机演示](docs/workflow.md#不用-docker-的本地演示)。评估语义检索和回答质量时，请先[配置真实模型](docs/workflow.md)。

## 用一份差旅制度试试

在「文档与片段」点「载入示例」，等[差旅制度](examples/差旅与休假制度.md)显示 `ready`，再进入「知识问答」。

1. 问 **出差报销申请需要几天内提交？** 点击回答里的 `[S1]`，核对原文中的“7天内”。回答逐字摘录原文时会高亮对应句子，改写后的回答可以展开整段原文核对。
2. 再问 **逾期会扣多少钱？** 这份制度没有规定罚款金额。查看执行记录，检查系统有没有把其他条款里的金额用错地方。
3. 选「引用报告」重新提问。核对答案和引用后再确认保存。如果发现回答有误，点「没有帮助」，到「对话反馈」订正，再用同一道题做回归。

可以把[这三道示例题](examples/evaluation_cases.json)的内容复制到「质量评测」，一次检查期限、住宿上限和逾期罚款。评测页把模型输出格式异常导致的技术拒答单独列出，避免将它计入正确拒答。

## 试试跨文档问答

把[星河分工](examples/星河分工.md)和[青松小组](examples/青松小组.md)上传到一个新知识库。在「检索策略」勾选「多智能体协作」和「关系图检索」，保存后选择「Agent 循环」。

问 **星河项目的负责团队是谁？该团队的负责人是谁？** 在[执行过程](docs/workflow.md#跨文档问答)里可以看到规划员如何拆题，查证员是否发起补查。点开“星河项目 → 青松小组 → 林岚”之间的两条关系，分别核对分工和人员名单。常问这个项目时，可以把“星河项目”保存为「主题记忆」，在新对话里输入 `@{主线}` 代替全称。

## 代码导航

后端用 FastAPI 提供接口，MySQL 保存文档、任务和对话，PostgreSQL / pgvector 存储向量。Vue 3 前端通过 SSE 展示执行进度。

| 想了解什么 | 从这里开始 |
|---|---|
| 上传、解析、分块与索引发布 | [入库](app/ingestion.py) · [分块](app/chunking.py) · [数据库迁移](app/migrations/) |
| 混合检索、筛选与重排 | [检索管线](app/retrieval.py) · [元数据条件](app/metadata.py) |
| Supervisor、证据判断与答案核验 | [状态图](app/agent.py) · [轻量核验](app/light_check.py) |
| 跨文档关系、主题记忆和工具 | [两跳检索](app/relation_graph.py) · [主题记忆](app/memory.py) · [MCP 服务](app/mcp_server.py) |
| 任务、流式事件和成果确认 | [聊天任务](app/chat_jobs.py) · [成果接口](app/artifact_api.py) · [前端](frontend/src/) |
| 测试与评测 | [工作流测试](tests/test_supervisor_flow.py) · [评测工具](benchmark/) · [开发脚本](scripts/) |
