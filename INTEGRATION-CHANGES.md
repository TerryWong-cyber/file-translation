# 文件翻译 8035 接入改动清单

本次改动覆盖网页、聊天、旧文件处理器和任务中心。以下路径均相对于表中指定的项目，包括发布时容易遗漏的私有 `.env` 和新增文件。

## 网页和网关

| 项目 | 文件 | 改动 |
| --- | --- | --- |
| `translation-web` | `app/page.tsx`、`components/document-workspace.tsx`、`lib/upload-kind.ts`、`tests/upload-kind.test.mjs` | 直接打开 `/translation/document/` 会进入文档工作台。PDF、DOCX、XLSX 提交 `any_zh`，界面显示简体中文。译文可按文件名下载。 |
| `translation-web` | `vite.config.ts`、`.env`、`.env.example`、`README.md` | 文档代理读取 `DOCUMENT_TRANSLATION_API_TARGET`。本地实际值为 `http://192.168.3.67:8035`。 |
| `tls-tools-web` | `src/views/DocumentTranslation.vue`、`vite.config.js`、`README.md` | 旧 `/document-translation` 链接进入正式文档工作台，清理此页面使用的旧代理。 |
| `tls-microservices-deployment` | `pro6000_deploy/nginx/nginx.conf` | `game.toolup.cn/translation/api/documents/` 转发至 8035。`ai.toolup.cn` 按路径代理旧处理器的模板、提交、查询及下载，公开任务查询按登录用户过滤。网关处理网页和移动端跨域请求，并清除浏览器传入的内部身份头。 |

## 聊天与任务中心

| 项目 | 文件 | 改动 |
| --- | --- | --- |
| `file-agent` | `src/file_agent/config.py`、`src/file_agent/prompts.py`、`.env`、`.env.example`、`README.md`、`tests/test_config.py`、`tests/test_openai_chat.py` | 注册 `file_translation` MCP 服务器，携带当前用户委派身份。用附件 UUID 提交任务，以返回的任务 ID 查询译文。个人工具箱需启用官方“文件翻译”。 |
| `ai-chat` | `ai_chat/attachments.py`、`tests/test_attachments.py`、`README.md` | 附件提示明确区分 File Service UUID 和 PDF 编辑、格式转换工具内部的文件 ID。 |
| `task-service` | `scripts/configure.py`、`.env.example`、`.env` | provider `file-translation` 的实际回调地址为 `http://192.168.3.67:8035`，新环境配置脚本和示例相应使用 8035。 |
| `tls-fine-tuning` | `agent/actions/translate_file.py`、`agent/utils/file_processing_client.py`、`agent/api_agent.py`、`agent/nodes/process_file.py`、`agent/router/supervisor_configs.py` | 旧 Agent 接受 UUID 和历史文件地址。提交、查询和读取译文使用同一用户。会话得到可复用的文件 UUID 和浏览器能打开的 HTTPS 地址。 |
| `tls-fine-tuning` | `chat/routes/chat.py`、`agent/config.py`、`agent/.env`、`agent/tests/test_file_translation.py` | 上传文件归属由登录账户确定。`FILE_PROCESSOR_PUBLIC_HOST` 用于浏览器链接，`FILE_TRANSLATOR_HOST` 用于翻译服务。发布时包括 Agent 配置模块和实际环境配置。 |

## 翻译服务及两套旧处理器

| 项目 | 文件 | 改动 |
| --- | --- | --- |
| `file-translation` | `src/file_translation/api/main.py`、`src/file_translation/infrastructure/tracking.py`、`.env`、`.env.example`、`README.md` | 区分 MCP/REST 用户委派与任务中心回调凭据。不同工作目录启动时均加载项目配置。实际环境采用内存任务后端并接入中央任务服务。 |
| `file-translation` | 在 `src/file_translation/infrastructure/` 下改动了 `upstream.py`、`adapters.py`、`documents/call_translation_api.py`、`documents/docx_translation.py`、`documents/pdf_translation.py`、`documents/xlsx_translation.py` | 图片、文档内嵌图片及 Office 预览向各自下游传递调用者身份，包括并发处理图片的线程。 |
| `file-translation` | `tests/conftest.py`、`tests/test_translation_integration.py`、`tests/test_migrated_modules.py` | 验证真实文档、服务间身份和回调凭据。测试使用隔离数据库。 |
| `file-processor` | `.env`、`.env.example`、`README.md`、`tests/test_translation_adapter.py`。另在 `src/file_processor/` 下改动了 `config.py`、`api/dependencies/auth.py`、`api/routes/task.py`、`application/background_tasks.py`、`application/contracts.py`、`application/services/file_processing_service.py`、`application/services/task_service.py`、`engines/general_translator.py`、`engines/translation_client.py`、`mcp/server.py`、`templates/translate.html` | REST 与 MCP 接受中心文件 UUID，兼容原 OSS 引用和带签名的链接。旧任务保留自己的 ID，译文及预览按用户校验后下载。 |
| `tls-file-processing` | 在 `processor/` 下改动了 `.env`、`.env.example`、`.dockerignore`、`docker-compose.yml`、`config.py`、`dependencies/auth.py`、`engines/background_tasks.py`、`engines/general_translator.py`、`engines/translation_client.py`、`routes/task.py`、`services/task_service.py`、`tool_templates/translate.html`、`tests/test_translation_adapter.py`、`readme.md` | 旧部署使用同一套翻译契约和下载权限检查。两个处理器均通过私有环境注入 `TRANSLATION_SERVICE_URL` 和 `TRANSLATION_SERVICE_TOKEN`。 |

## 历史客户端

| 项目 | 文件 | 改动 |
| --- | --- | --- |
| `agent-workflow` | `src/utils/translationContent.js`、`src/store/chatStore.ts`、`src/store/conversationsStore.js`、`src/pages/Chat/components/ChatMessage.tsx` | 使用登录会话上传、查询历史翻译任务并下载完成的译文。 |
| `tls-agent-web` | 在 `src/apps/file_processor/` 下改动了 `utils/translationContent.js`、`stores/chat.js`、`stores/file.js`、`stores/task.js`、`views/DiscoverPage.vue`、`views/FileViewerPage.vue`、`components/FileCard.vue`、`components/TaskOutputPreview.vue`、`components/MessageItem.vue`、`components/ImagePreview.vue`、`components/MessageInput.vue` | 翻译模板直接从处理器加载。发现页、文件列表、历史任务和聊天附件都支持当前用户预览和下载。 |

## 本地验证

- `file-translation` 在临时 PostgreSQL 上通过 51 项测试，`translation-web` 通过 17 项，`file-agent` 通过 67 项并跳过 2 项可选集成，`ai-chat` 通过 133 项。
- 两套旧处理器分别通过 27 项和 6 项测试。两条跨服务测试通过真实 FastAPI 入口提交 UUID 和带签名的 OSS 地址，核对任务复用、译文下载、预览及跨用户隔离。旧聊天 Agent 通过 4 项契约测试。
- 真实翻译服务和任务中心在本地独立运行，使用已迁移的临时 PostgreSQL 完成登记、回调和结果查询。当前用户下载的 DOCX、服务快照及中心任务结果使用同一译文 UUID。第二个用户看不到该任务。
- 真实 Chromium 和 Nginx 验证文档工作台上传、翻译、下载，及旧网页跳转。历史聊天客户端也验证了带登录凭据的上传、轮询、译文预览与下载。文件存储和模型使用本地测试替身。

## 发布顺序

1. 同步各服务的私有配置，确认任务中心数据库已执行任务服务现有的 Alembic 迁移。翻译服务的 `TASK_SERVICE_TOKEN` 对应任务中心的 provider token。`INTERNAL_SERVICE_TOKEN` 对应 File Agent 的 MCP Bearer 和两个旧处理器的 `TRANSLATION_SERVICE_TOKEN`。图片翻译和 Office 预览分别使用 `FILE_TRANSLATION_IMAGE_SERVICE_TOKEN` 和 `FILE_TRANSLATION_CONVERTER_TOKEN`。
2. 更新 `task-service` 和 `file-translation`，然后更新 `file-agent`、`ai-chat` 和旧 Agent/Chat 后端。旧处理器两套部署都使用 9998，升级该端口当前运行的 Compose `web` 服务即可。
3. 发布 `translation-web/dist`、`tls-tools-web/dist`，以及使用中的旧客户端产物 `agent-workflow/dist` 和 `tls-agent-web/dist/file_processor`。新版旧工具界面由处理器的 `/process_file/tools/translate/html` 提供。更新 pro6000 Nginx，运行 `nginx -t` 后重载。
4. 线上验收可用一份包含独特文本的 DOCX。网页直接进入文档工作台，核对译文文件。聊天用已启用该工具的账户上传，核对同一账户能查询任务、打开译文。生产模型、OSS 和真实账户需在发布后验证。若翻译容器将旧 OSS 域名解析到私网地址，按 `.env.example` 配置 `FILE_TRANSLATION_URL_IMPORT_ALLOWED_HOSTS=oss.toolup.cn`。
