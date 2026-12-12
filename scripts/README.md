# 开发脚本

在仓库根目录执行，先按[本地运行](../docs/workflow.md)安装开发依赖。日常开发只需用到前几条命令。

| 用途 | 命令或入口 |
|---|---|
| 生成本地配置，保留已有文件 | `python -X utf8 scripts/setup_env.py --mode demo` |
| 检查 SQLite 迁移能否重复执行 | `python scripts/verify_migrations.py` |
| 在独立本地服务中验证 HTTP 问答 | `python scripts/verify_http.py` |
| 用固定样本对比证据缓存 | `python -m scripts.benchmark_check_cache_mock --output artifacts/cache-test.json` |
| 从模型定义导出 MySQL 和 PostgreSQL 建表语句 | `python -m scripts.export_sql` |
| 导入三组示例文档并创建问答应用 | `python scripts/seed_demo.py --url http://127.0.0.1:8080 --username reader` |

导入示例会创建数据，目标服务若使用远程模型则可能计费。缓存对照使用模拟模型，只统计调用。导出的 SQL 仅供查看，部署使用[版本化迁移](../app/migrations/)。

## 检查页面和任务恢复

- [verify_ui.py](verify_ui.py) 启动临时 API、worker 和前端，调用 [ui_e2e.cjs](ui_e2e.cjs) 跑浏览器测试。需要先安装前端依赖、Playwright 和 Chromium。使用独立 Node 环境时，将 `PLAYWRIGHT_MODULE` 指向 Playwright 模块。
- [acceptance_recovery.py](acceptance_recovery.py) 使用独立进程和临时 SQLite 库验证断线、回放和执行器退出。通过 `python -m scripts.acceptance_recovery` 运行。
- [backup_compose.py](backup_compose.py) 的备份范围和空库恢复步骤见[运维说明](../docs/operations.md)。

## 独立评测环境

[acceptance_compose.py](acceptance_compose.py) 管理一套独立 Compose 实例，配置保存在 `.acceptance/`。使用真实模型时须显式指定 `--real-models --credentials` 和本地配置文件路径。请勿复用已有业务数据库。

[human_evaluation.py](human_evaluation.py) 用于固定的差旅与维修样例。`prepare --kb-id` 需要指定含 `travel` 和 `repair` 文档的测试知识库。`verify` 会检查索引、配置与样本是否变化。只有完成人工核对后，才可通过 `run --credentials` 运行真实模型评测。通用的文档问答用例可直接在网页「质量评测」里导入，CRUD-RAG 的数据要求见[基准工具](../benchmark/)。

`acceptance_real.py`、`acceptance_real_dual.py` 和 `acceptance_production_http.py` 会调用真实模型。请先检查目标地址、计费上限和隔离配置。模型凭据保存在仓库外，测试报告留在本机。
