# 知序 · 文档问答工作台

知序是一个用 FastAPI、LangGraph 和 Vue 3 写的 Agentic RAG 项目。上传文档后，你可以提问、展开引用核对原文，也可以查看每一步找到了什么、为什么重试。

[快速启动](#快速启动) · [检索与核验](docs/architecture.md) · [运行配置](docs/workflow.md) · [评测结果](docs/evaluation.md) · [部署与备份](docs/operations.md)

![知序问答页。左侧是带原文引用的回答和待确认的报告，右侧显示每一步的判断和耗时](docs/images/answer-review.png)

## 快速启动

需要 Docker Compose 和 Python 3.12+。从仓库根目录生成本地配置和随机密码。已有 `.env` 时，脚本会退出并保留原文件。

```bash
python -X utf8 scripts/setup_env.py --mode production
```

首次使用，在 `.env` 中把 `ENABLE_REGISTRATION` 改为 `true`，然后启动服务。

```bash
docker compose -p zhixu up --build -d
```

打开 [127.0.0.1:8080](http://127.0.0.1:8080)，注册账号并创建知识库。注册完成后将开关改回 `false`，执行 `docker compose -p zhixu up -d` 使配置生效。

默认使用 MySQL 和 PostgreSQL / pgvector，模型采用本地词法模拟，无需 API Key。也可以[用 SQLite 在本机演示](docs/workflow.md#不用-docker-的本地演示)。评估语义检索和回答质量时，请先[配置真实模型](docs/workflow.md)。

## 用一份差旅制度试试

在「文档与片段」点「载入示例」，等[差旅制度](examples/差旅与休假制度.md)显示 `ready`，再进入「知识问答」。

1. 问 **出差报销申请需要几天内提交？** 点开回答下方的引用，核对原文中的“7天内”。
2. 再问 **逾期会扣多少钱？** 这份制度没有规定罚款金额。查看执行记录，检查系统有没有把其他条款里的金额用错地方。
3. 选「引用报告」重新提问。核对答案和引用后再确认保存。如果发现回答有误，点「没有帮助」，到「对话反馈」订正，再用同一道题做回归。

## 为什么检索和判断要分开

模型第一次认为证据不足，有时重新判断就能作答。如果查询、检索参数和文档版本都没变，每次都重新查库就会重复做同一件事。知序只在本次问答里复用上一轮的检索结果，仍让模型重新判断。问题被改写或文档更新后，系统会重新检索。

在 49 条可回放的历史轨迹中，检索器调用从 **142 次降至 49 次**，证据判断仍是 142 次。这个数字只衡量检索工作量。另一次实验里，简单的直接生成反而答对了更多问题。[查看三种策略的对比和错例](docs/evaluation.md)。

## 代码导航

| 想了解什么 | 从这里开始 |
|---|---|
| 上传、解析、分块与索引发布 | [入库](app/ingestion.py) · [分块](app/chunking.py) · [数据库迁移](app/migrations/) |
| 混合检索、筛选与重排 | [检索管线](app/retrieval.py) · [元数据条件](app/metadata.py) |
| Supervisor、证据判断与答案核验 | [状态图](app/agent.py) · [轻量核验](app/light_check.py) |
| 任务、流式事件和成果确认 | [聊天任务](app/chat_jobs.py) · [成果接口](app/artifact_api.py) · [前端](frontend/src/) |
| 测试与评测 | [工作流测试](tests/test_supervisor_flow.py) · [评测工具](benchmark/) · [开发脚本](scripts/) |
