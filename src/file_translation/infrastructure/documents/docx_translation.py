import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from io import BytesIO

import cv2
from docx import Document

from .call_translation_api import batch_translate_texts, translate_image_content
from .docx_editor import extract_docx_elements, modify_docx_elements


def image_to_bytes(image_path):
    try:
        # 使用 OpenCV 读取图片
        img = cv2.imread(image_path)
        if img is None:
            raise ValueError(f"无法读取图片: {image_path}")

        # 将图片编码为 PNG 格式（可根据需要改为其他格式，如 JPEG）
        success, buffer = cv2.imencode(".png", img)
        if not success:
            raise ValueError("图片编码失败")

        # 转换为字节流
        return buffer.tobytes()

    except Exception as e:
        print(f"错误: {e}")
        return None


# 图片直接在原图位置新增覆盖
def add_translated_images(full_images, language="en_zh"):
    image_replacement = {}
    for image in full_images or []:
        if image is None or image["image_size"] < 10000:
            continue
        _, _, translated, _ = translate_image_content(image["bytes"], image["file_name"], language)
        image_replacement[image["image_id"]] = translated
    return image_replacement


def translate_docx(
    file_input: str | bytes = None, file_key: str = None, process_image: bool = False
):
    start_time = time.time()

    doc = None
    try:
        if file_input is None:
            raise ValueError("必须提供文件路径或字节数据")

        if isinstance(file_input, str):
            if not os.path.exists(file_input):
                raise FileNotFoundError(f"错误: Excel 文件 '{file_input}' 未找到")
            doc = Document(file_input)

        elif isinstance(file_input, bytes):
            doc = Document(BytesIO(file_input))
        else:
            raise ValueError("file_input 必须是文件路径（str）或字节数据（bytes）")
    except Exception as e:
        raise e

    full_texts, full_images = extract_docx_elements(doc, file_key, True)
    print("\n完整文档文本:")
    print(full_texts)
    # print(full_images)

    with ThreadPoolExecutor(max_workers=3) as executor:
        future_add_texts = executor.submit(batch_translate_texts, full_texts)
        future_add_images = None
        if process_image:
            future_add_images = executor.submit(copy_context().run, add_translated_images, full_images)

        translated_texts_map = future_add_texts.result()
        print("translated_texts_map", translated_texts_map)
        page_fill_images = None
        if future_add_images:
            page_fill_images = future_add_images.result()

    translated_done_at = time.time()
    print("translated_done_takes", translated_done_at - start_time)

    # 执行替换操作
    try:
        modified_docx_bytes = modify_docx_elements(
            doc, file_key, translated_texts_map, page_fill_images
        )

        modify_docx_elements_at = time.time()
        print("modify_docx_elements_takes", modify_docx_elements_at - translated_done_at)

        translated_result = []

        return modified_docx_bytes, translated_result

    except Exception as e:
        raise e
    finally:
        print("done takes", time.time() - start_time)
