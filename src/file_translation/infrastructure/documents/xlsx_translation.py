import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import cv2

from .call_translation_api import batch_translate_texts, translate_image_content
from .xlsx_editor import extract_xlsx_images, extract_xlsx_texts, modify_xlsx_elements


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
def add_translated_images(image_name_map_data, language="en_zh"):
    image_replacement = {}
    for name, content in (image_name_map_data or {}).items():
        _, _, translated, _ = translate_image_content(content, name, language)
        image_replacement[name] = translated
    return image_replacement


def translate_xlsx(
    file_input: str | bytes = None,
    file_key: str = None,
    is_process_image: bool = False,
    skip_sheets: list = None,
):
    start_time = time.time()

    all_sheet_names, sheet_map_texts = extract_xlsx_texts(file_input)

    sheets_to_process = all_sheet_names
    if skip_sheets and len(skip_sheets) > 0:
        for sheet_name in all_sheet_names:
            if sheet_name in skip_sheets:
                sheets_to_process.remove(sheet_name)

    texts_to_translate = set()
    for sheet_name in sheets_to_process:
        # 使用 .get() 获取列表，如果键不存在则返回空列表 []，防止空表
        texts = sheet_map_texts.get(sheet_name, [])
        for text in texts:
            if text:
                texts_to_translate.add(text)

    print(f"共包含 {len(texts_to_translate)} 条唯一文本")

    with ThreadPoolExecutor(max_workers=3) as executor:
        future_add_texts = executor.submit(batch_translate_texts, list(texts_to_translate))
        future_add_images = None
        if is_process_image:
            image_name_map_data = extract_xlsx_images(file_input, file_key)
            future_add_images = executor.submit(
                copy_context().run, add_translated_images, image_name_map_data
            )

        translated_texts_map = future_add_texts.result()
        print("translated_texts_map", translated_texts_map)
        page_fill_images = None
        if future_add_images:
            page_fill_images = future_add_images.result()

    translated_done_at = time.time()
    print("translated_done_takes", translated_done_at - start_time)

    # 执行替换操作
    try:
        modified_xlsx_bytes = modify_xlsx_elements(
            file_input, file_key, translated_texts_map, page_fill_images
        )

        modify_xlsx_elements_at = time.time()
        print("modify_xlsx_elements_takes", modify_xlsx_elements_at - translated_done_at)
        print("done takes", time.time() - start_time)

        return modified_xlsx_bytes

    except Exception as e:
        raise e
