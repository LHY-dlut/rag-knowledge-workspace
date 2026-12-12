# Compose 运维参考

在仓库根目录执行命令。示例沿用[首页](../README.md)的 Compose 项目名 `inkseek`。已有部署请使用首次启动时的名称，换名会挂载另一组数据卷。

## 检查服务和迁移

```sh
docker compose -p inkseek ps -a
docker compose -p inkseek logs --tail=100 migrate api worker mysql postgres frontend
```

MySQL 和 PostgreSQL 健康后，`migrate` 启用 pgvector、执行两库迁移并创建向量索引。**`migrate` 显示 `Exited (0)` 属于正常状态**。退出码非零时先查迁移日志和两库状态，修复原因后执行 `docker compose -p inkseek up --build -d`，确认 `api`、`worker` 均健康。

默认只对本机开放[前端入口](http://127.0.0.1:8080)。要在同一台机器上同时运行开发和测试环境，使用不同的项目名，并分别叠加对应的端口配置。每个 worker 在自己的容器内写入心跳文件，上传资料仍由各个副本共享。

| 本机端口 | 前端 | API | MySQL | PostgreSQL |
|---|---:|---:|---:|---:|
| 开发环境 | 8080 | 8000 | 3307 | 5433 |
| 测试环境 | 18126 | 18125 | 13337 | 15463 |

```sh
docker compose -p inkseek -f compose.yml -f compose.dev.yml up --build -d
docker compose -p inkseek-test -f compose.yml -f compose.acceptance.yml up --build -d
```

测试环境用 [`!override`](https://docs.docker.com/reference/compose-file/merge/#replace-value) 替换基础前端端口。端口被占用时，按 [.env.production.example](../.env.production.example) 中的 `RAG_DEV_*` 和 `RAG_TEST_*` 覆盖。开发环境前端沿用 `RAG_HTTP_PORT`。宿主机上的应用直连数据库时，还要让连接串中的端口与映射保持一致。容器之间仍使用服务名和原端口。

## 故障排查

- 页面打不开时先看 `frontend` 和 `api` 日志。`/api/live` 检查 API 进程，`/api/ready` 返回 503 时，查看 `data.databases` 中的 `business` 和 `vectors`，定位连接失败的数据库。
- 上传或问答一直排队时，检查 `worker` 日志和健康状态。它的探针检查双库心跳，探针通过也要用实际问答验证模型调用。

## 停写和备份

`mysql_data` 保存业务数据，`postgres_data` 保存向量，`uploads` 挂载到 `/app/data`。备份含用户资料，选用仓库外的私有目录，每次换一个新目录。先停止所有写入，保留数据库运行和已停止的工作容器。后台任务最多有 60 秒收尾。

```sh
docker compose -p inkseek stop frontend api worker
python -X utf8 scripts/backup_compose.py backup --project inkseek --directory ../inkseek-backups/backup-001
```

看到 `backup_created` 后，核对 `manifest.json` 中的两库备份和上传文件校验值，记录此时 `document` 和 `chunk_vector` 的行数供恢复比对。**脚本只复制卷中的 `/app/data/uploads`**。如需保留生成文件，停写期间另存 `/app/data/generated_artifacts`。备份失败时保留现场，重试请换新目录。结束后执行 `docker compose -p inkseek start api worker frontend` 恢复服务。

## 在空环境恢复

选用从未使用过的项目名。参照 `.env.production.example` 在仓库外准备独立配置 `../inkseek-backups/restore.env`，填好数据库口令和 JWT 密钥，将 `RAG_HTTP_PORT` 改为空闲端口，如 `18080`。先只启动双库，创建但不启动应用容器。**恢复前不要运行迁移或启动整套服务**，否则目标库会出现表。

```sh
docker compose -p inkseek-restore --env-file ../inkseek-backups/restore.env up -d --wait mysql postgres
docker compose -p inkseek-restore --env-file ../inkseek-backups/restore.env up --build --no-start --no-deps api worker
python -X utf8 scripts/backup_compose.py restore-empty --project inkseek-restore --directory ../inkseek-backups/backup-001
```

脚本先校验 SHA-256，遇到已有表或上传文件会拒绝恢复。导入后会启动目标 API 并修正上传目录权限。若中途失败，保留目标实例排查，另建空项目重试。

看到 `restored` 后，先比对两库行数、迁移记录和恢复后的上传文件哈希，按需还原生成文件并确认 `rag` 用户可读写。确认嵌入模型与原索引一致，检查待处理任务，避免重复调用付费模型。确认无误后启动其余服务。

```sh
docker compose -p inkseek-restore --env-file ../inkseek-backups/restore.env up --build -d
```

在恢复实例检查 `/api/ready`，用已有文档测试向量检索，发起一次问答并逐条核对引用。演练结束用 `docker compose -p inkseek-restore --env-file ../inkseek-backups/restore.env down` 移除容器和网络。默认保留数据卷，只有确认演练数据可丢弃且项目名无误时才加 `-v`。

## 清理生成文件

在运行中的实例执行 `docker compose -p inkseek exec api python -m app.artifact_cleanup`，预览至少 24 小时未修改且没有对应数据库记录的生成文件。核实清单后，在同一命令末尾加 `--apply`，每次最多将 100 个文件移入 `.quarantine`。隔离文件仍占用卷空间。
