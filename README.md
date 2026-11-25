# File Translation API

FastAPI 文档翻译服务，保留 PDF、DOCX、XLSX 排版翻译与文档内图片翻译。文件读写全部通过 file-service；源文件、译文、页面预览分别保存稳定 UUID `file_id`。

## 启动与配置

```bash
python -m venv .venv
.venv/bin/pip install -e '.[dev,documents]'
cp .env.example .env
.venv/bin/uvicorn file_translation.main:app --host 0.0.0.0 --port 9999
```

自动加载项目 `.env`，系统环境变量优先。配置 `FILE_SERVICE_BASE_URL`（根地址不带 `/api`）、`FILE_SERVICE_TOKEN`、`FILE_SERVICE_STORAGE_NAMESPACE=default`，以及 Redis、文字翻译和图片翻译地址。存储未配置或无权访问时返回错误。

`FILE_TRANSLATION_TASK_BACKEND=memory` 用于本地测试；生产默认 Redis。当前任务由 FastAPI BackgroundTasks 执行，进程中断不能保证恢复。旧任务记录不自动转换，也不删除。

PDF 页面预览由 PyMuPDF 生成。DOCX/XLSX 页面预览需配置 `FILE_TRANSLATION_CONVERTER_BASE_URL`，转换服务具备对应 PDF 能力时生成；否则仍返回完整翻译文件。`FILE_TRANSLATION_PDF_FONT_PATH` 可设置外部字体，不设置时用内置中文字体。图片翻译失败会使任务失败。

## API

先向文件服务上传，或调用 `POST /api/files/import-url`，请求 `{"file_url":"https://example.com/a.pdf"}`。URL 经网络安全、大小和超时检查后上传独立副本，响应携带新的 `file_id`。

```http
POST /process_file/translation
Content-Type: application/json

{"file_id":"11111111-1111-4111-8111-111111111111","language":"any_zh","is_process_image":false,"is_process_vectorgraph":false,"is_convert_to_image":true}
```

返回 HTTP 202 和 `task_id`。类型专用路径为 `/process_file/pdf/translation`、`/process_file/docx/translation`、`/process_file/xlsx/translation`；文件类型由文件服务元数据推断。请求不接受自定义存储位置。

- `GET /process_file/translation/task_status?task_id=...`：查询任务；成功结果含 `source_files[]`、`files[]` 和页面引用，读取时刷新链接并重新检查访问权限。
- `POST /process_file/translation/retry`：同一请求强制新建任务，正在运行时返回 409。
- `POST /process_file/batch_translation`：用 `file_ids` 数组提交批量任务。
- `DELETE /process_file/clear_cache`：用 `file_id` 清理缓存索引；不删除文件服务内容。
- `GET /health/live`、`GET /health/ready`：进程及依赖检查，不保证翻译上游可用。

相同文件与选项的运行/完成任务可复用；缓存命中仍需校验源文件和结果权限。`file_url` 有有效期，不能作为持久身份；文件撤销后不返回缓存下载链接。

## 验证

```bash
.venv/bin/python -m pytest -q
```

测试包含任务、重试、缓存、HTTP 接口、File Service 契约和真实文档格式读写；不依赖真实模型或远端存储。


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

Nginx 把 `/translation/api/documents/` 代理到
`http://192.168.3.67:9999/api/web/documents/`，上传请求体上限 21 MiB。
静态 UI 位于 `/translation/`，不用运行前端 Node.js 服务。

## 跨工具任务管理

可选接入同级 `task-service`。设置 `TASK_SERVICE_BASE_URL`、本服务专用 `TASK_SERVICE_TOKEN` 和`TASK_SERVICE_DATABASE_URL`，或使用任务服务生成的 `.env.task-service`；进程环境优先。未配置时保持独立运行。

业务任务在共用执行边界登记，因此网页和 MCP 不会分别重复登记。状态与待发送快照保存在 PostgreSQL，后台报送并支持中央轮询校准。内部 `/internal/task-tracking/*` 使用本服务专用凭据，供任务服务读取，不需要开放到公共代理。

接入方式、凭据生成、owner 边界和恢复语义见同级 `task-service/README.md`。开启接入后创建的新任务会统一登记。

任务跟踪存储统一使用 PostgreSQL 的 task_mgmt schema；启动前由 task-service 执行 Alembic 迁移。工具只维护 producer_* 表，中央任务状态仍通过 HTTP 上报；多实例使用领取锁和实例租约。表结构、配置和启动步骤见同级 task-service/docs/postgresql.md。

### Model Harbor 文本翻译

文本翻译使用 `FILE_TRANSLATION_MODEL_CHAT_URL` 指定的 `/v1/chat/completions`，默认模型为 `FILE_TRANSLATION_MODEL_NAME=gemma4-26b-a4b`，显式关闭 thinking 和流式输出。`FILE_TRANSLATION_MODEL_CONCURRENCY`（默认 4）限制批量并发；需要鉴权时设置 `FILE_TRANSLATION_MODEL_API_KEY`。部署前将 URL 指向可访问的 Model Harbor 网关。旧的 `FILE_TRANSLATION_TEXT_TRANSLATION_URL` 不再使用。
