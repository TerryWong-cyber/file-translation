# File Translation API

基于 FastAPI 的异步文档翻译服务，单端口同时提供 REST API、静态工作台 API 与 MCP 接口，支持 PDF、DOCX、XLSX 排版翻译及文档内/独立图片翻译。所有源文件、译文与页面预览统一经 File Service 持久化并分配稳定 UUID `file_id`。

```text
外部调用方 / 静态工作台 / MCP 客户端 (File Agent)
        │ HTTP / Multipart / Streamable HTTP
        ▼
File Translation (:8035)
        ├─ REST:  /process_file/*、/api/files/import-url （异步提交、查询、重试、批量图片）
        ├─ 网页:  /api/web/documents/*                   （上传、翻译、任务查询、文件代理）
        ├─ MCP:   /mcp                                   （translate_file / get_translation_task）
        └─ 依赖:  File Service · Redis/内存 · Model Harbor · 图片翻译 · 可选转换服务 / Task Service
```

- **语言策略**：PDF、DOCX、XLSX 正文采用中文目标提示词；独立图片与文档内图片区域将请求的 `language` 透传给图片翻译服务（图片翻译失败会使任务失败）。
- **执行与缓存**：翻译在服务进程内异步执行，进程异常退出时运行中任务需重试；相同文件与参数的运行/完成任务可复用缓存，命中时仍校验源文件与结果权限。

## 快速开始

需要 Python 3.11+。首次部署先准备 `.env`，填写 `FILE_SERVICE_*` 与翻译上游地址（默认监听 `0.0.0.0:8035`，修改 `FILE_TRANSLATION_PORT` 会同时调整服务端口与 Compose 发布端口）：

```bash
cp .env.example .env
```

### 方式一：Docker Compose（推荐）

镜像默认基于 `python:3.12-slim`（可通过 `FILE_TRANSLATION_DOCKER_BASE_IMAGE` 指定其他已缓存的 Debian 系 Python 3.11+ 镜像），内含文档处理依赖与 Noto CJK 字体。

```bash
docker compose up -d --build
curl -fsS http://127.0.0.1:8035/health/live
```

- Compose 对接已有 Redis、Model Harbor、图片翻译服务与 File Service；前三项跑在宿主机时默认通过 `host.docker.internal` 访问（宿主机服务须监听容器可达网卡）。
- 若 `.env` 中本机配置使用 `127.0.0.1`，可额外设置容器专用覆盖项 `FILE_TRANSLATION_DOCKER_REDIS_URL`、`FILE_TRANSLATION_DOCKER_MODEL_CHAT_URL` 与 `FILE_TRANSLATION_DOCKER_IMAGE_TRANSLATION_URL`（优先级高于常规项）。

### 方式二：本地直接运行

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev,documents]'
.venv/bin/file-translation
```

- 命令自动加载项目 `.env`（系统环境变量优先）；也可通过 `python -m file_translation.main` 或 `python -m uvicorn file_translation.main:app --host 0.0.0.0 --port 8035` 启动（直接调用 Uvicorn 时须显式传端口）。
- 默认使用 Redis 存储任务状态；本地无 Redis 时可设 `FILE_TRANSLATION_TASK_BACKEND=memory`。

## 对外接口

### 接口总览

| 接口 | 说明 |
| --- | --- |
| `POST /api/files/import-url` | 从 HTTP(S) URL 校验下载（≤ 100 MiB / 120s）并上传至 File Service，返回 `201` 与新 `file_id` |
| `POST /process_file/translation` | 异步提交翻译任务，返回 `202` 与 `task_id`（类型专用路径：`/pdf/`、`/docx/`、`/xlsx/`） |
| `GET /process_file/translation/task_status` | 按 `task_id` 或 `file_id` 查询任务状态与结果，自动刷新短期下载链接并重检权限 |
| `POST /process_file/translation/retry` | 强制新建翻译任务；同一任务正在运行时返回 `409` |
| `POST /process_file/batch_translation` | 提交批量图片翻译（`file_ids` 数组，1–100 个去重 UUID，仅支持图片） |
| `DELETE /process_file/clear_cache` | 按 `file_id` 清理任务缓存索引（不删除 File Service 文件） |
| `POST /api/web/documents/upload` | 静态工作台上传（multipart `file`，PDF/DOCX/XLSX，≤ 20 MiB，校验文件签名/包结构） |
| `POST /api/web/documents/translate` | 静态工作台提交翻译（默认 `language=any_zh`、生成页面预览），返回 `202` 与 `task_id` |
| `GET /api/web/documents/tasks/{task_id}` | 静态工作台查询任务，返回 `source_files`、`files`、`source_pages`、`translated_pages` |
| `GET /api/web/documents/files/{file_id}/content` | File Service 认证流式读取（支持 `?download=true`，禁止 `Range`，每次检 ACL，`no-store`） |
| `POST /mcp` | MCP Streamable HTTP 端点，提供 `translate_file` 与 `get_translation_task` |
| `GET /health/live` / `/health/ready` | 进程存活 / 任务库与 File Service 连通性探针（不检测翻译上游） |

### 1. REST 翻译示例

先通过 File Service 上传文件或调用 `POST /api/files/import-url`（`{"file_url":"https://example.com/a.pdf"}`）获取 `file_id`，再提交翻译：

```bash
curl -X POST http://127.0.0.1:8035/process_file/translation \
  -H 'Content-Type: application/json' \
  -d '{
    "file_id": "11111111-1111-4111-8111-111111111111",
    "language": "any_zh",
    "is_process_image": false,
    "is_process_vectorgraph": false,
    "is_convert_to_image": true
  }'
```

- 文件类型由 File Service 元数据自动推断，请求不接受自定义存储位置。
- `file_url` 为短期链接，不能作为持久身份；若源文件被撤销，查询不再返回缓存下载链接。

### 2. 静态翻译工作台（`/api/web/documents/*`）

供纯静态前端 `translation-web`（`dist/`）调用，浏览器不持有服务端密钥，而是通过同源网页接口上传与读取文件：

- 上传不自动重试；链接签发失败的错误响应仍保留已创建的 `file_id`。
- 反向代理部署时，将 `/translation/api/documents/` 指向本服务 `/api/web/documents/`，上传请求体上限不低于 `21 MiB`，并沿用网关既有访问控制（本接口不提供独立登录）。
- 本地 Vite 开发通过 `DOCUMENT_TRANSLATION_API_TARGET=http://127.0.0.1:8035` 代理至本服务。

### 3. MCP 接入（`/mcp`）

传输方式使用 **Streamable HTTP**：本机连接 `http://127.0.0.1:8035/mcp`，同 Compose 网络连接 `http://file-translation:8035/mcp`。跨主机或经反代访问时，将客户端 `Host`（含端口）加入 `MCP_ALLOWED_HOSTS`；浏览器跨域访问需同步配置 `MCP_ALLOWED_ORIGINS` 与 `FILE_TRANSLATION_CORS_ORIGINS`。

| 工具 | 参数示例 | 说明 |
| --- | --- | --- |
| `translate_file` | `{"file_id":"11111111-1111-4111-8111-111111111111","language":"any_zh"}` | 异步提交并返回 `task_id`；传 `"dry_run":true` 仅校验参数不创建任务 |
| `get_translation_task` | `{"task_id":"<上一步返回的 UUID>"}` | 返回 `task_status`（`running`/`completed`/`failed`）；成功从 `result.files` 取译文，失败看 `error_message` |

REST、网页与 MCP 共享同一套任务存储、缓存与权限校验，可跨接口查询同一 `task_id`。

## 配置与外部集成

环境变量优先于 `.env`，修改后需重启生效。完整示例见 `.env.example`。

| 分组 | 关键环境变量与说明 |
| --- | --- |
| **服务与存储** | `FILE_TRANSLATION_HOST`/`PORT`（`0.0.0.0`/`8035`）、`FILE_TRANSLATION_TASK_BACKEND`（`redis` / `memory`）、`FILE_TRANSLATION_REDIS_URL`、`FILE_TRANSLATION_CORS_ORIGINS`、`FILE_TRANSLATION_URL_IMPORT_ALLOWED_HOSTS` |
| **模型与翻译上游** | `FILE_TRANSLATION_MODEL_CHAT_URL`（`/v1/chat/completions`，显式关闭 thinking 与流式）、`FILE_TRANSLATION_MODEL_NAME`（默认 `gemma4-26b-a4b`）、`FILE_TRANSLATION_MODEL_API_KEY`、`FILE_TRANSLATION_MODEL_CONCURRENCY`（默认 `4`）、`FILE_TRANSLATION_IMAGE_TRANSLATION_URL`、`FILE_TRANSLATION_HTTP_TIMEOUT_SECONDS`（`60`） |
| **字体与预览** | `FILE_TRANSLATION_PDF_FONT_PATH`（可选外部字体，未设用 PyMuPDF 内置中文字体）、`FILE_TRANSLATION_CONVERTER_BASE_URL`（可选，用于 DOCX/XLSX 转 PDF 预览；未设仍返回完整译文，PDF 预览直接由 PyMuPDF 生成） |
| **File Service** | `FILE_SERVICE_BASE_URL`（根地址，不带 `/api`）、`FILE_SERVICE_TOKEN`、`FILE_SERVICE_STORAGE_NAMESPACE`（默认 `default`） |
| **MCP** | `MCP_ALLOWED_HOSTS`、`MCP_ALLOWED_ORIGINS` |
| **委派凭据与任务中心** | `INTERNAL_SERVICE_TOKEN`、`FILE_TRANSLATION_IMAGE_SERVICE_TOKEN`、`FILE_TRANSLATION_CONVERTER_TOKEN`、`TASK_SERVICE_BASE_URL`、`TASK_SERVICE_TOKEN`、`TASK_SERVICE_DATABASE_URL`、`TASK_SERVICE_OWNER_ID` |

### 服务间身份委派与 File Agent 接入

- **委派凭据**：本服务以调用者身份访问 File Service。处理含图片的文档或 Office 预览时，须分别配置下游接受的委派凭据 `FILE_TRANSLATION_IMAGE_SERVICE_TOKEN`（图片翻译服务）与 `FILE_TRANSLATION_CONVERTER_TOKEN`（文档转换服务）；各凭据仅发往对应下游。
- **接入 File Agent**：
  1. 在 File Agent 的 `FILE_AGENT_MCP_SERVERS` 注册 `file_translation` 地址，并将该名加入 `FILE_AGENT_ENABLED_MCP_SERVERS` 与 `TASK_SERVICE_TRUSTED_PROVIDERS`。
  2. `FILE_AGENT_MCP_SERVER_HEADERS` 中对应的 Bearer 凭据与本服务 `INTERNAL_SERVICE_TOKEN` 保持一致（未设时兼容回退 `TASK_SERVICE_TOKEN`）。
  3. 登录用户须在个人工具箱启用官方「文件翻译」。
- 跨服务文件改动、配置核对及发布顺序见 [接入改动清单](INTEGRATION-CHANGES.md)。

### 跨工具任务管理（可选）

配置 `TASK_SERVICE_BASE_URL`、`TASK_SERVICE_TOKEN` 与 `TASK_SERVICE_DATABASE_URL`（或使用 `task-service` 生成的 `.env.task-service`，进程环境优先）后启用；未配置时独立运行：

- 业务任务在共用执行边界统一登记，网页端与 MCP 不会重复建单。
- 状态与待报送快照存入 PostgreSQL `task_mgmt` schema（仅维护 `producer_*` 表，启动前须由 `task-service` 执行 Alembic 迁移），支持多实例领取锁与租约，并通过内部 `/internal/task-tracking/*`（使用 `TASK_SERVICE_TOKEN` 鉴权，无需对外开放）供任务中心回调校准。
- 发布前确认翻译容器可访问已迁移的任务库，且中心 `TASK_SERVICE_PROVIDERS` 中 `file-translation` 的 `base_url` 与 token 配置一致。详细规范见同级 `task-service/README.md` 与 `task-service/docs/postgresql.md`。

## 验证与项目结构

```bash
.venv/bin/python -m pytest -q
```

测试覆盖任务、重试、缓存、REST/MCP 互通、File Service 契约与真实文档读写（任务跟踪集成测试需提供已迁移的测试库 `TEST_DATABASE_URL`）；开发检查可使用 `ruff` 与 `mypy`。

```text
src/file_translation/
├── main.py / bootstrap.py   # ASGI 入口（file_translation.main:app）、CLI 与依赖装配
├── api/                     # FastAPI 应用、健康检查、URL 导入、翻译与静态工作台路由
├── mcp/                     # MCP 工具定义、Streamable HTTP 传输与后台任务管理
├── contracts/               # REST 与 MCP 共用的请求与任务结果模型
├── application/ & domain/   # 任务提交、去重缓存、执行查询与领域模型
└── infrastructure/          # PDF/DOCX/XLSX 引擎、File Service、Redis、Model Harbor 与任务跟踪适配
```
