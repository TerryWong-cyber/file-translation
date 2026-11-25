# File Translation API

FastAPI 文档翻译服务，通过同一个端口提供 REST 和 MCP。支持 PDF、DOCX、XLSX 排版翻译与文档内图片翻译。文件读写通过 File Service，源文件、译文和页面预览各有稳定的 UUID `file_id`。

## 启动与配置

首次部署时从 `.env.example` 复制一份 `.env`，填写 `FILE_SERVICE_BASE_URL`、`FILE_SERVICE_TOKEN` 及翻译上游地址。已有 `.env` 的环境可直接使用。默认监听 `0.0.0.0:8035`，在 `.env` 修改 `FILE_TRANSLATION_PORT` 可同时调整服务监听端口和 Compose 发布端口。

### Docker Compose

默认基础镜像为 `python:3.12-slim`。宿主机已缓存该标签时，可用 Docker Engine 的默认构建器复用它。要使用其他已缓存的 Debian 系 Python 3.11 或更高版本镜像，在 `.env` 设置 `FILE_TRANSLATION_DOCKER_BASE_IMAGE`。首次构建还需访问 APT 和 pip 软件源以安装字体和运行依赖。

```bash
docker compose up -d --build
curl -fsS http://127.0.0.1:8035/health/live
```

镜像包含文档处理依赖和 Noto CJK 字体。Compose 连接已有的 Redis、Model Harbor、图片翻译服务和 File Service。如果前三项运行在宿主机，容器通过 `host.docker.internal` 访问。已有本地配置使用 `127.0.0.1` 时，可在 `.env` 设置 `FILE_TRANSLATION_DOCKER_REDIS_URL`、`FILE_TRANSLATION_DOCKER_MODEL_CHAT_URL` 和 `FILE_TRANSLATION_DOCKER_IMAGE_TRANSLATION_URL`。容器专用地址优先，其他部署可直接填写容器可达的服务地址。宿主机上的服务需监听容器可访问的网卡。

### 直接运行

```bash
python -m venv .venv
.venv/bin/pip install -e '.[dev,documents]'
.venv/bin/file-translation
```

命令自动加载项目 `.env`，系统环境变量优先。File Service 根地址不带 `/api`，默认存储命名空间为 `default`。

已激活 Python 环境时可运行 `python -m file_translation.main`，它会读取 `FILE_TRANSLATION_PORT`。若直接调用 Uvicorn，需显式传入端口，例如 `python -m uvicorn file_translation.main:app --host 0.0.0.0 --port 8035`。

默认使用 Redis 保存任务状态，本地测试可设 `FILE_TRANSLATION_TASK_BACKEND=memory`。翻译在服务进程内执行，进程异常退出时运行中的任务可能需要重试。

PDF 页面预览由 PyMuPDF 生成。DOCX/XLSX 页面预览需配置 `FILE_TRANSLATION_CONVERTER_BASE_URL`，转换服务具备对应 PDF 能力时生成；否则仍返回完整翻译文件。`FILE_TRANSLATION_PDF_FONT_PATH` 可设置外部字体，不设置时用内置中文字体。图片翻译失败会使任务失败。

PDF、DOCX 和 XLSX 的正文翻译沿用中文目标提示词。独立图片翻译将请求中的 `language` 原样传给图片服务。

## MCP 接入

将客户端传输方式设为 Streamable HTTP，连接 `http://127.0.0.1:8035/mcp`。同一 Compose 网络内使用 `http://file-translation:8035/mcp`。如通过局域网 IP 或反向代理访问，在 `.env` 的 `MCP_ALLOWED_HOSTS` 中添加客户端请求使用的主机名和端口，例如 `192.168.3.67:8035`。浏览器跨域访问时，把客户端来源加入 `MCP_ALLOWED_ORIGINS` 和 `FILE_TRANSLATION_CORS_ORIGINS`。对外代理应沿用现有访问控制。

| 工具 | 参数示例 | 返回 |
| --- | --- | --- |
| `translate_file` | `{"file_id":"11111111-1111-4111-8111-111111111111","language":"any_zh"}` | 接受后返回 `task_id`。加 `"dry_run":true` 可仅验证参数 |
| `get_translation_task` | `{"task_id":"<上一步返回的 UUID>"}` | `task_status` 为 `running`、`completed` 或 `failed`。成功时从 `result.files` 获取译文，失败时查看 `error_message` |

先通过 File Service 上传文件取得真实 `file_id`。REST、网页和 MCP 共用任务、缓存和文件权限检查，可跨接口查询同一任务。接入同级 File Agent 时，在其 `FILE_AGENT_MCP_SERVERS` 中增加 `file_translation` 地址，并将该名称加入 `FILE_AGENT_ENABLED_MCP_SERVERS`。

登录用户通过 File Agent 调用时，需要在个人工具箱启用官方“文件翻译”。File Agent 的 `TASK_SERVICE_TRUSTED_PROVIDERS` 应包含 `file_translation`，对应的 `FILE_AGENT_MCP_SERVER_HEADERS` 项使用本服务 `INTERNAL_SERVICE_TOKEN` 作为 Bearer 凭据。两个旧处理器使用各自私有环境中的 `TRANSLATION_SERVICE_TOKEN` 提交同一用户的任务。所有服务端凭据都通过私有环境配置。

各调用方需要同步的文件、配置及发布顺序见[接入改动清单](INTEGRATION-CHANGES.md)。

翻译服务以调用者身份访问 File Service。对含图片的文档或需要页面预览的 Office 文件，还要在翻译服务配置 `FILE_TRANSLATION_IMAGE_SERVICE_TOKEN`（图片翻译服务接受的委派凭据）、`FILE_TRANSLATION_CONVERTER_BASE_URL` 和 `FILE_TRANSLATION_CONVERTER_TOKEN`（文件转换服务接受的委派凭据）。每个凭据仅发送给对应的内部服务。

## 项目结构

| 位置 | 职责 |
| --- | --- |
| `src/file_translation/api/` | FastAPI 应用组装、健康检查、文件导入、翻译及工作台路由 |
| `src/file_translation/mcp/` | MCP 工具、HTTP 传输和后台任务生命周期 |
| `src/file_translation/contracts/` | REST 与 MCP 共用的翻译请求和任务结果模型 |
| `src/file_translation/application/`、`src/file_translation/domain/` | 任务提交、去重、执行、查询及领域模型 |
| `src/file_translation/infrastructure/` | 文档引擎、File Service、Redis、模型和任务跟踪适配 |

`file_translation.main:app` 是 ASGI 入口，`bootstrap.py` 负责装配依赖。

## REST API

先向文件服务上传，或调用 `POST /api/files/import-url`，请求 `{"file_url":"https://example.com/a.pdf"}`。URL 经网络安全、大小和超时检查后上传独立副本，响应携带新的 `file_id`。

```http
POST /process_file/translation
Content-Type: application/json

{"file_id":"11111111-1111-4111-8111-111111111111","language":"any_zh","is_process_image":false,"is_process_vectorgraph":false,"is_convert_to_image":true}
```

返回 HTTP 202 和 `task_id`。类型专用路径为 `/process_file/pdf/translation`、`/process_file/docx/translation`、`/process_file/xlsx/translation`；文件类型由文件服务元数据推断。请求不接受自定义存储位置。

- `GET /process_file/translation/task_status?task_id=...`：查询任务；成功结果含 `source_files[]`、`files[]` 和页面引用，读取时刷新链接并重新检查访问权限。
- `POST /process_file/translation/retry`：同一请求强制新建任务，正在运行时返回 409。
- `POST /process_file/batch_translation`：用 `file_ids` 数组提交批量图片翻译。
- `DELETE /process_file/clear_cache`：用 `file_id` 清理缓存索引；不删除文件服务内容。
- `GET /health/live`、`GET /health/ready`：进程及依赖检查，不保证翻译上游可用。

相同文件与选项的运行/完成任务可复用；缓存命中仍需校验源文件和结果权限。`file_url` 有有效期，不能作为持久身份；文件撤销后不返回缓存下载链接。

## 验证

```bash
.venv/bin/python -m pytest -q
```

测试覆盖任务、重试、缓存、REST 与 MCP 互通、File Service 契约和真实文档格式读写。任务跟踪集成测试需要已迁移的专用测试库 `TEST_DATABASE_URL`。


## 静态翻译工作台 API

`translation-web` 的文档服务端逻辑迁入此项目，前端可直接构建为静态 `dist/`：

| 接口 | 行为 |
| --- | --- |
| `POST /api/web/documents/upload` | multipart `file`，PDF/DOCX/XLSX，最多 20 MiB；校验文档签名/包结构，上传 File Service |
| `POST /api/web/documents/translate` | JSON `{ "file_id": "UUID", "language": "any_zh" }`，语言默认 `any_zh`、生成页面预览；返回 202 和任务 ID |
| `GET /api/web/documents/tasks/{task_id}` | 复用现有任务查询，返回原始 `source_files/files/source_pages/translated_pages` |
| `GET /api/web/documents/files/{file_id}/content?download=true` | File Service 认证流式内容读取，每次检查 ACL |

新增 `python-multipart` 依赖，更新后重启。沿用此服务已有 `FILE_SERVICE_BASE_URL`、
`FILE_SERVICE_TOKEN`、`FILE_SERVICE_STORAGE_NAMESPACE`、Redis、翻译模型和转换器配置。
原 `/process_file/*` API 保留。上传不重试；链接签发失败响应保留 `file_id`。
浏览器不接收服务密钥，而是使用同源网页 API 读取文件；网关仍需沿用现有访问控制，
此接口不提供独立用户登录。预览图仍依赖已配置的文档转换器。

部署时将 Nginx 的 `/translation/api/documents/` 上游指向文档服务，例如
`http://192.168.3.67:8035/api/web/documents/`，上传请求体上限 21 MiB。本地 Vite 代理通过 `DOCUMENT_TRANSLATION_API_TARGET=http://127.0.0.1:8035` 指向同一服务。
静态 UI 位于 `/translation/`，不用运行前端 Node.js 服务。

## 跨工具任务管理

可选接入同级 `task-service`。设置 `TASK_SERVICE_BASE_URL`、本服务专用 `TASK_SERVICE_TOKEN` 和`TASK_SERVICE_DATABASE_URL`，或使用任务服务生成的 `.env.task-service`；进程环境优先。未配置时保持独立运行。

Compose 部署可将任务跟踪变量放入 `.env`。若中央任务服务已有本服务的回调配置，请将 provider `file-translation` 的 `base_url` 更新为可达的 8035 地址。

发布时先确认已迁移的任务数据库可由翻译容器访问，再重建翻译容器以加载新环境。中心 `TASK_SERVICE_PROVIDERS` 中此 provider 的 token 与翻译服务的 `TASK_SERVICE_TOKEN` 配对。File Agent 和旧处理器使用单独的 `INTERNAL_SERVICE_TOKEN`；更新这些客户端后，使用同一登录账户在网页和聊天各翻译一份文档，核对译文和任务中心状态。

业务任务在共用执行边界登记，因此网页和 MCP 不会分别重复登记。状态与待发送快照保存在 PostgreSQL，后台报送并支持中央轮询校准。内部 `/internal/task-tracking/*` 使用本服务专用凭据，供任务服务读取，不需要开放到公共代理。

接入方式、凭据生成、owner 边界和恢复语义见同级 `task-service/README.md`。开启接入后创建的新任务会统一登记。

任务跟踪存储统一使用 PostgreSQL 的 task_mgmt schema；启动前由 task-service 执行 Alembic 迁移。工具只维护 producer_* 表，中央任务状态仍通过 HTTP 上报；多实例使用领取锁和实例租约。表结构、配置和启动步骤见同级 task-service/docs/postgresql.md。

### Model Harbor 文本翻译

文本翻译使用 `FILE_TRANSLATION_MODEL_CHAT_URL` 指定的 `/v1/chat/completions`，默认模型为 `FILE_TRANSLATION_MODEL_NAME=gemma4-26b-a4b`，显式关闭 thinking 和流式输出。`FILE_TRANSLATION_MODEL_CONCURRENCY`（默认 4）限制批量并发；需要鉴权时设置 `FILE_TRANSLATION_MODEL_API_KEY`。部署前将 URL 指向可访问的 Model Harbor 网关。旧的 `FILE_TRANSLATION_TEXT_TRANSLATION_URL` 不再使用。
