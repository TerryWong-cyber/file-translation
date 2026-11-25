import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests

MODEL_CHAT_URL = os.getenv(
    "FILE_TRANSLATION_MODEL_CHAT_URL", "http://127.0.0.1:5057/v1/chat/completions"
)
MODEL_NAME = os.getenv("FILE_TRANSLATION_MODEL_NAME", "gemma4-26b-a4b")
MODEL_API_KEY = os.getenv("FILE_TRANSLATION_MODEL_API_KEY", "")
MODEL_CONCURRENCY = int(os.getenv("FILE_TRANSLATION_MODEL_CONCURRENCY", "4"))
IMAGE_TRANSLATION_URL = os.getenv(
    "FILE_TRANSLATION_IMAGE_TRANSLATION_URL",
    "http://127.0.0.1:8030/llm/image-translate",
)
HTTP_TIMEOUT_SECONDS = float(os.getenv("FILE_TRANSLATION_HTTP_TIMEOUT_SECONDS", "60"))

EN_ZH_SIMPLE_PROMPT_ZH = "把以下文本翻译成中文，只输出翻译后的结果：\\n"
ZH_EN_SIMPLE_PROMPT_ZH = "把以下文本翻译成英文，只输出翻译后的结果：\\n"

EN_ZH_PROFESSIONAL_PROMPT_ZH = """你是一位顶级的PCB技术文档翻译工程师。

**你的核心任务**：
按照翻译准则将提供的文本精准地翻译成中文。

**翻译准则**:
1.  **格式保持不变**: 包括数字、符号、换行和缩进。
2.  **术语精准**: 使用行业标准术语。
3.  **单位不转换**: 原文单位直接保留。
4.  **异常处理**: 如果原文是无意义的字符、乱码或无法翻译的缩写，直接返回原文本身。
5.  **输出要求**: 只输出唯一的翻译后的文本，不要包含任何其他解释、标签或格式（如`json`、`md`）。

---
现在，请按照上面的要求，翻译以下文本。只输出翻译后的结果：\\n"""

# 1. 定义配置列表 (使用大写字母，表示这是一个常量)
NO_TRANSLATE_CONFIG = [
    # 长度/尺寸
    "mm",
    "cm",
    "m",
    "km",
    "um",
    "mil",
    "inch",
    "mils",
    'u"',
    'µ"',
    # 重量/质量
    "mg",
    "g",
    "kg",
    "t",
    "oz",
    # 体积
    "ml",
    "L",
    # 电气单位
    "v",
    "mv",
    "kv",
    "a",
    "ma",
    "ua",
    "w",
    "kw",
    "mw",
    "ohm",
    "ohms",
    "kohm",
    "mohm",
    "f",
    "uf",
    "nf",
    "pf",
    "h",
    "uh",
    "nh",
    "hz",
    "khz",
    "mhz",
    "ghz",
    "db",
    # 物理/材料属性
    "pa",
    "kpa",
    "mpa",
    "psi",
    "n",
    "kn",
    "s",
    "ms",
    "us",
    "ns",
    "dk",
    "df",
    "cte",
    "tg",
    # 温度
    "c",
    "f",
    "k",  # 单独的 'c' 'f' 'k' 可能会误伤，但结合数字和°符号通常没问题
    "degc",
    "degf",  # 可以考虑将 °C 预处理为 degc
    # 标准和材料等级 (非常重要)
    "fr4",
    "cem-1",
    "cem-3",
    "ipc",
    "ul",
    "rohs",
    "weee",
    "jedec",
    # 常见缩写
    "pcb",
    "pth",
    "npth",
    "bga",
    "smd",
    "smt",
    "cad",
    "cam",
    "aoi",
    "fab",
    "assy",
    "gerber",
    "bom",
    "hasl",
    "imag",
    "osp",
    "enig",
    "smobc",
    # 其他
    "no",  # 例如 No. 1
    "rev",  # Revision 版本
    # PCB固定含义词
    "pad",
    "plated",
    "top",
    "bottom",
    "slot",
    "round",
    "rounded",
    "via",
    "layer",
    "sheet",
    "stack",
]

# 2. 从配置创建并编译正则表达式 (只在模块加载时执行一次)
# 这是一个预编译的正则表达式对象，性能最佳
_escaped_patterns1 = [re.escape(p) for p in NO_TRANSLATE_CONFIG]
_combined_pattern_str1 = r"(?<![a-zA-Z])(" + "|".join(_escaped_patterns1) + r")\b"
REMOVE_UNITS_REGEX = re.compile(_combined_pattern_str1, flags=re.IGNORECASE)

# --- 第二个正则表达式：用于完整匹配 "数字+单位" 模式 ---
# 匹配: (可选空格) + (数字/点/逗号/短横线) + (可选空格) + (一个单位) + (可选空格)
_units_for_full_match = "|".join([re.escape(p) for p in NO_TRANSLATE_CONFIG])
FULL_MATCH_UNIT_PATTERN = re.compile(
    r"^\s*[-.0-9,]+\s*(?:" + _units_for_full_match + r")\s*$", flags=re.IGNORECASE
)


def is_need_translating(text, language="any_zh"):
    """
    判断文本是否值得翻译。
    优化思路：只要字符串中包含至少一个字母（任何语言），就认为它值得翻译。
    """
    # 首先处理 None 或空字符串的边缘情况
    if not text or not text.strip():
        return False

    if FULL_MATCH_UNIT_PATTERN.fullmatch(text.strip()):
        return False

    if REMOVE_UNITS_REGEX:
        cleaned_text = REMOVE_UNITS_REGEX.sub("", text)
        if not any(c.isalpha() for c in cleaned_text.strip()):
            return False

    if language == "en_zh":
        # 它确保我们只计算标准的ASCII字母（a-z, A-Z），而不会误算俄语、希腊语等其他字母。
        english_letter_count = sum(1 for char in text if char.isascii() and char.isalpha())
        return english_letter_count >= 2

    if language == "zh_en":
        # 只有包含至少一个中文时才会翻译
        if any("\u4e00" <= char <= "\u9fff" for char in text):
            return True

    # --- 任意语言译中 (any_zh) 或 日译中 (ja_zh) ---
    if language in ["any_zh", "ja_zh", "jp_zh", "ko_zh"]:
        # 只要包含有效文字（isalpha() 为 True），通常都需要翻译
        # Python 的 isalpha() 对日语的平假名、片假名、汉字都会返回 True
        has_letter = any(c.isalpha() for c in text)

        # 【进阶省钱优化】：如果你不想把“纯中文”的文本送去翻译
        # 我们可以检查是否所有 isalpha() 的字符 都是 中文汉字
        # 如果是纯中文，其实没必要做 "any_zh" 翻译
        if has_letter:
            # 提取出所有的“文字”字符
            letters = [c for c in text if c.isalpha()]
            # 检查是否全部落在中文 Unicode 范围内 (CJK 统一表意文字)
            is_all_chinese = all("\u4e00" <= c <= "\u9fff" for c in letters)

            # 如果全是中文，且目标语言是 zh，没必要翻译（可根据业务需求决定是否保留这层拦截）
            if is_all_chinese:
                return False

            return True

    # any() 会在找到第一个True后立即停止，效率很高。
    # c.isalpha() 可以正确识别包括中文、日文、俄文等在内的所有Unicode字母。
    return any(c.isalpha() for c in text)


def batch_translate_texts(full_texts, batch_size=128):
    st = time.time()
    translated_text_map = {}

    if not full_texts:
        print("警告: 输入文本列表为空")
        return translated_text_map

    # 按 batch_size 分批处理
    for i in range(0, len(full_texts), batch_size):
        batch_texts = full_texts[i : i + batch_size]

        # 筛选需要翻译的文本
        prompt_indices = []
        original_texts = []
        for j, text in enumerate(batch_texts):
            if not is_need_translating(text):
                continue

            prompt_indices.append(i + j)
            original_texts.append(text)

        # 批量翻译
        if original_texts:
            try:
                llm_res = call_inference_api_v2(
                    prompt=EN_ZH_SIMPLE_PROMPT_ZH,
                    texts_to_translate=original_texts,
                    max_new_tokens=1000,
                    batch_size=len(original_texts),
                )
                if llm_res is None or len(llm_res) != len(original_texts):
                    raise RuntimeError("Text translation returned incomplete batch results")

                # 确保翻译结果与输入文本对齐
                for idx, res in enumerate(llm_res):
                    if res is not None and len(res) > 0:
                        translated_text = res.strip().replace("\n", " ")  # 清理换行符和多余空白
                        original_text = original_texts[idx]
                        translated_text_map[original_text] = translated_text
                    else:
                        raise RuntimeError("Text translation returned an empty result")

            except Exception as e:
                raise RuntimeError(f"Text translation batch {i} failed: {e}") from e

    print(f"add_translated_texts 耗时: {time.time() - st:.2f} 秒")
    return translated_text_map


def call_inference_api_v2(
    prompt, texts_to_translate, max_new_tokens=50, batch_size=1, timeout=None
):
    """Translate independent texts through chat, preserving their input order."""
    if batch_size < 1 or MODEL_CONCURRENCY < 1:
        raise ValueError("Model concurrency and batch size must be positive")
    headers = {"Authorization": f"Bearer {MODEL_API_KEY}"} if MODEL_API_KEY else {}

    def translate_one(text):
        try:
            response = requests.post(
                MODEL_CHAT_URL,
                headers=headers,
                timeout=timeout or HTTP_TIMEOUT_SECONDS,
                json={
                    "model": MODEL_NAME,
                    "messages": [{"role": "user", "content": prompt + text}],
                    "max_tokens": max_new_tokens,
                    "temperature": 0,
                    "presence_penalty": 0,
                    "enable_thinking": False,
                    "stream": False,
                },
            )
            response.raise_for_status()
            result = response.json()
            choices = result.get("choices") if isinstance(result, dict) else None
            if (
                not isinstance(choices, list)
                or len(choices) != 1
                or not isinstance(choices[0], dict)
            ):
                raise RuntimeError("Text translation returned invalid choices")
            choice = choices[0]
            message = choice.get("message")
            if choice.get("finish_reason") != "stop" or not isinstance(message, dict):
                raise RuntimeError("Text translation returned incomplete response")
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                raise RuntimeError("Text translation returned empty response")
            return content
        except (requests.exceptions.RequestException, ValueError) as exc:
            raise RuntimeError(
                f"Text translation service unavailable at {MODEL_CHAT_URL}: {exc}"
            ) from exc

    if not texts_to_translate:
        return []
    with ThreadPoolExecutor(
        max_workers=min(batch_size, MODEL_CONCURRENCY, len(texts_to_translate))
    ) as executor:
        return list(executor.map(translate_one, texts_to_translate))


def translate_image_content(content, filename, language="any_zh", segment=False):
    """Upload extracted bytes, call the URL-only image API, read its File Service output."""
    import asyncio

    import httpx

    from file_translation.infrastructure.file_service_client import FileServiceClient
    from file_translation.infrastructure.upstream import delegated_headers

    async def translate():
        files = FileServiceClient()
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
            source = await files.upload(
                client,
                filename,
                content,
                metadata={"source": "file-translation", "kind": "embedded-image"},
            )
            response = await client.post(
                IMAGE_TRANSLATION_URL,
                headers=delegated_headers("FILE_TRANSLATION_IMAGE_SERVICE_TOKEN"),
                json={"image_url": source["file_url"], "language": language, "segment": segment},
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("status") != "success" or not payload.get("files"):
                raise RuntimeError("Image translation returned no File Service output")
            artifact = payload["files"][0]
            translated = await files.download_bytes(artifact["file_id"], max_bytes=20 * 1024 * 1024)
            return source, artifact, translated, payload["data"]

    return asyncio.run(translate())
