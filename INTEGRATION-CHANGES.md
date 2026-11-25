# 文件翻译 8035 接入改动清单

本次改动覆盖文档翻译工作台、File Agent、AI Chat 和任务中心。以下路径均相对于表中指定的项目，包括发布时容易遗漏的私有 `.env` 和新增文件。

## 网页和网关

| 项目 | 文件 | 改动 |
| --- | --- | --- |
| `translation-web` | `app/page.tsx`、`components/document-workspace.tsx`、`lib/upload-kind.ts`、`tests/upload-kind.test.mjs` | 直接打开 `/translation/document/` 会进入文档工作台。PDF、DOCX、XLSX 提交 `any_zh`，界面显示简体中文。译文可按文件名下载。 |
| `translation-web` | `vite.config.ts`、`.env`、`.env.example`、`README.md` | 文档代理读取 `DOCUMENT_TRANSLATION_API_TARGET`。本地实际值为 `http://192.168.3.67:8035`。 |
| `tls-microservices-deployment` | `pro6000_deploy/nginx/nginx.conf` | 将 `game.toolup.cn/translation/api/documents/` 现有上游的端口从 9999 改为 8035。 |

## 聊天与任务中心

| 项目 | 文件 | 改动 |
| --- | --- | --- |
| `file-agent` | `src/file_agent/config.py`、`src/file_agent/prompts.py`、`.env`、`.env.example`、`README.md`、`tests/test_config.py`、`tests/test_openai_chat.py` | 注册 `file_translation` MCP 服务器，携带当前用户委派身份。用附件 UUID 提交任务，以返回的任务 ID 查询译文。个人工具箱需启用官方“文件翻译”。 |
| `ai-chat` | `ai_chat/attachments.py`、`tests/test_attachments.py`、`README.md` | 附件提示明确区分 File Service UUID 和 PDF 编辑、格式转换工具内部的文件 ID。 |
| `task-service` | `scripts/configure.py`、`.env.example`、`.env` | provider `file-translation` 的实际回调地址为 `http://192.168.3.67:8035`，新环境配置脚本和示例相应使用 8035。 |

## 翻译服务

| 项目 | 文件 | 改动 |
| --- | --- | --- |
| `file-translation` | `src/file_translation/api/main.py`、`src/file_translation/infrastructure/tracking.py`、`.env`、`.env.example`、`README.md` | 区分 MCP/REST 用户委派与任务中心回调凭据。不同工作目录启动时均加载项目配置。实际环境采用内存任务后端并接入中央任务服务。 |
| `file-translation` | 在 `src/file_translation/infrastructure/` 下改动了 `upstream.py`、`adapters.py`、`documents/call_translation_api.py`、`documents/docx_translation.py`、`documents/pdf_translation.py`、`documents/xlsx_translation.py` | 图片、文档内嵌图片及 Office 预览向各自下游传递调用者身份，包括并发处理图片的线程。 |
| `file-translation` | `tests/conftest.py`、`tests/test_translation_integration.py`、`tests/test_migrated_modules.py` | 验证真实文档、服务间身份和回调凭据。测试使用隔离数据库。 |

## 本地验证

- `file-translation` 在临时 PostgreSQL 上通过 51 项测试，`translation-web` 通过 17 项，`file-agent` 通过 67 项并跳过 2 项可选集成，`ai-chat` 通过 133 项。
- 真实翻译服务和任务中心在本地独立运行，使用已迁移的临时 PostgreSQL 完成登记、回调和结果查询。当前用户下载的 DOCX、服务快照及中心任务结果使用同一译文 UUID。第二个用户看不到该任务。
- Chromium 通过本地 Nginx 完成文档工作台的 DOCX 上传、任务轮询和译文下载。文件存储和模型使用本地测试替身。

## 发布顺序

1. 同步各服务私有配置，确认翻译容器可访问已迁移的任务数据库。任务中心的 provider token 对应翻译服务的 `TASK_SERVICE_TOKEN`，File Agent 的 MCP Bearer 对应翻译服务的 `INTERNAL_SERVICE_TOKEN`。图片翻译和 Office 预览分别使用 `FILE_TRANSLATION_IMAGE_SERVICE_TOKEN` 和 `FILE_TRANSLATION_CONVERTER_TOKEN`。
2. 更新 `task-service` 和 `file-translation`，再更新 `file-agent` 和 `ai-chat`。File Agent 通过内网地址 `http://192.168.3.67:8035/mcp` 访问翻译服务。
3. 发布 `translation-web/dist`，同步 pro6000 的 `nginx/nginx.conf`，运行 `nginx -t` 后重载。
4. 打开 `/translation/document/` 上传 DOCX 并下载译文。再用已启用“文件翻译”的账户在聊天中翻译一份附件，核对任务状态及译文。
