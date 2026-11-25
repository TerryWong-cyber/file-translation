import io
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import cv2
import fitz
from PIL import Image

from .call_translation_api import (
    EN_ZH_PROFESSIONAL_PROMPT_ZH,
    call_inference_api_v2,
    is_need_translating,
    translate_image_content,
)
from .pdf_data_process import if_page_needs_ocr
from .pdf_editor import delete_text_in_pdf, get_page_spans, modify_pdf_elements


def add_translated_texts(page_text_spans, batch_size=128, language="any_zh"):
    st = time.time()

    # 展平 spans 并记录页面索引
    flat_spans = []
    span_indices = []
    for page_idx, spans in enumerate(page_text_spans):
        for span_idx, span in enumerate(spans):
            flat_spans.append(span)
            span_indices.append((page_idx, span_idx))

    # 按 batch_size 分批处理
    for i in range(0, len(flat_spans), batch_size):
        batch_spans = flat_spans[i : i + batch_size]
        batch_indices = span_indices[i : i + batch_size]

        # 筛选需要翻译的 spans
        prompt_indices = []
        batch_texts = []
        for j, (span, (page_idx, span_idx)) in enumerate(zip(batch_spans, batch_indices)):
            text = span["text"]
            # 跳过空白字符或仅含数字的文本
            if not is_need_translating(text, language):
                page_text_spans[page_idx][span_idx]["translated_text"] = text
                print(f"页面 {page_idx}, span {span_idx}: 跳过翻译，文本: '{text}'")
                continue

            batch_texts.append(text)
            prompt_indices.append((page_idx, span_idx, j))

        # 批量翻译
        if batch_texts:  # 仅当有需要翻译的文本时调用 API
            try:
                llm_res = call_inference_api_v2(
                    prompt=EN_ZH_PROFESSIONAL_PROMPT_ZH,
                    texts_to_translate=batch_texts,
                    max_new_tokens=1000,
                    batch_size=len(batch_texts),
                )
                if llm_res is None or len(llm_res) != len(batch_texts):
                    raise RuntimeError("Text translation returned incomplete PDF span results")

                for (page_idx, span_idx, j), res in zip(prompt_indices, llm_res):
                    translated_text = res if res is not None else batch_spans[j]["text"]
                    translated_text = translated_text.replace("\n", " ")  # 清理换行符
                    page_text_spans[page_idx][span_idx]["translated_text"] = translated_text
                    # print(
                    #     f"页面 {page_idx}, span {span_idx}: 原始文本: {batch_spans[j]['text']}, 翻译文本: {translated_text}")

            except Exception as e:
                raise RuntimeError(f"PDF text translation batch {i} failed: {e}") from e
    print("add_translated_text takes", time.time() - st)
    return page_text_spans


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


def add_translated_images(page_image_spans, file_key, language="any_zh"):
    st = time.time()

    image_ext = ".png"
    # Preserve the source image if an upstream translation fails.

    # 定义处理单个图像 span 的同步函数
    def process_image_span(page_idx, span_idx, span):
        # 跳过太小的图片
        span_width = span["width"]
        span_height = span["height"]
        if span_width < 200 or span_height < 200:
            print(f"页面 {page_idx}, span {span_idx}: 图片太小跳过翻译 {span_width}*{span_height}'")
            return None

        try:
            image_key = f"{file_key}_{page_idx}_{span_idx}{image_ext}"
            _, _, translated, image_translation_result = translate_image_content(
                span["image"], image_key, language
            )
            span["image"] = translated
            span["image_dimensions"] = {"width": span["width"], "height": span["height"]}
            span["translation_result"] = image_translation_result
            return span

        except Exception as e:
            raise RuntimeError(f"PDF image translation failed for {image_key}: {e}") from e

    # 收集所有需要处理的任务参数
    task_params = []
    for page_idx, spans in enumerate(page_image_spans):
        for span_idx, span in enumerate(spans):
            task_params.append((page_idx, span_idx, span))

    # 使用线程池并发执行任务
    with ThreadPoolExecutor() as executor:
        # 提交所有任务并获取结果
        futures = [
            executor.submit(copy_context().run, process_image_span, *args) for args in task_params
        ]
        results = [future.result() for future in futures]

    # 组织结果
    results_iter = iter(results)  # 创建一个 results 列表的迭代器
    page_image_spans_to_add = []
    for spans in page_image_spans:
        image_spans_to_add = []
        for _ in spans:
            result = next(results_iter)
            if result is not None:
                image_spans_to_add.append(result)
        page_image_spans_to_add.append(image_spans_to_add)

    print(f"task len {len(task_params)} , add_translated_images takes", time.time() - st)
    return page_image_spans_to_add


def process_vectorgraph(doc, file_key, language, is_whole_page_translation):
    # 对于矢量图，整页转换成图片后调用图片翻译，翻译结果独立存储
    vectorgraph_page_translated_results = {}
    try:
        for page_idx in range(len(doc)):
            if not is_whole_page_translation[page_idx]:
                continue

            page = doc.load_page(page_idx)
            draws = page.get_drawings()
            draw_count = len(draws)

            # if draw_count < 1000:
            #     # 矢量指令少的不特殊处理，按正常页面翻译
            #     continue

            page_rect = page.rect
            page_width = page_rect.width
            page_height = page_rect.height
            print(
                f"  - 第 {page_idx + 1} 页: 宽度 = {page_width:.2f} 点, 高度 = {page_height:.2f} 点, 向量数 = {draw_count}"
            )

            area = page_width * page_height
            print("area", area)

            pages_ratio = 1
            if area < 4000000:
                if draw_count > 10000:  # 大型矢量图
                    pages_ratio = 4
                elif draw_count > 1000:
                    pages_ratio = 2
                else:
                    pages_ratio = 2

            # 获取页面对象
            zoom_y = zoom_x = pages_ratio
            zoom_matrix = fitz.Matrix(zoom_x, zoom_y)

            # 将页面转换为 Pixmap 对象，使用更高分辨率
            pix = page.get_pixmap(matrix=zoom_matrix)

            # 将 Pixmap 对象转换为 PIL 图像对象
            converted_image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

            byte_buffer = io.BytesIO()
            # 推荐使用 PNG 格式以保证质量
            converted_image.save(byte_buffer, format="PNG")
            page_image_bytes = byte_buffer.getvalue()

            source_file, translated_file, _, image_translation_result = translate_image_content(
                page_image_bytes, f"vectorgraph_{file_key}_{page_idx}.png", language, segment=True
            )
            source_vectorgraph_page_url = source_file["file_url"]
            translated_vectorgraph_page_url = translated_file["file_url"]
            vectorgraph_page_translated_results[page_idx] = {
                "source_file": source_file,
                "translated_file": translated_file,
                "page_idx": page_idx,
                "pages_ratio": pages_ratio,
                "source_vectorgraph_page_url": source_vectorgraph_page_url,
                "translated_vectorgraph_page_url": translated_vectorgraph_page_url,
                "translation_result": image_translation_result,
            }

        return vectorgraph_page_translated_results

    except Exception as e:
        raise RuntimeError(f"PDF vector page translation failed: {e}") from e


def translate_pdf(
    file_input: str | bytes = None,
    file_key=None,
    is_process_images=False,
    is_process_vectorgraph=False,
    language="any_zh",
):
    start_time = time.time()

    doc = None
    try:
        if file_input is None:
            raise ValueError("必须提供文件路径或字节数据")

        if isinstance(file_input, str):
            if not os.path.exists(file_input):
                raise FileNotFoundError(f"错误: pdf 文件 '{file_input}' 未找到")
            doc = fitz.open(file_input)
        elif isinstance(file_input, bytes):
            doc = fitz.open(stream=file_input, filetype="pdf")
        else:
            raise ValueError("file_input 必须是文件路径（str）或字节数据（bytes）")

    except Exception as e:
        print(f"Error processing PDF: {e}")
        return [], []

    is_whole_page_translation = []  # 表示每一页是否整页当做一张图片进行翻译
    for _, page in enumerate(doc):
        page_needs_ocr = if_page_needs_ocr(page)
        is_whole_page_translation.append(page_needs_ocr)

    # 先行处理矢量图，如果该页判定为矢量图页面则走整页图片翻译，不处理里面的文字翻译
    vectorgraph_translation_result = None
    vectorgraph_translation_result = process_vectorgraph(
        doc, file_key, language, is_whole_page_translation
    )
    # vectorgraph_pages = []
    # if is_process_vectorgraph:
    #
    #     if vectorgraph_translation_result:
    #         vectorgraph_pages = vectorgraph_translation_result.keys()

    page_text_spans, page_image_spans, page_counts = get_page_spans(doc, is_whole_page_translation)

    with ThreadPoolExecutor(max_workers=3) as executor:
        future_delete = executor.submit(delete_text_in_pdf, file_input)
        future_add_texts = executor.submit(add_translated_texts, page_text_spans, language=language)
        page_fill_images = None
        if is_process_images:
            future_add_images = executor.submit(
                copy_context().run,
                add_translated_images,
                page_image_spans=page_image_spans,
                file_key=file_key,
                language=language,
            )
            page_fill_images = future_add_images.result()

        bg_pdf_bytes = future_delete.result()
        page_fill_texts = future_add_texts.result()

    delete_and_fill_text_at = time.time()
    print("delete_and_fill_text_image_takes", delete_and_fill_text_at - start_time)

    # 从 pikepdf._core.Pdf 转换为 pymupdf.Document
    if bg_pdf_bytes is None:
        print("错误: 删除文本后未能生成 PDF 内容。")
        return None

    bg_doc = fitz.open(stream=bg_pdf_bytes, filetype="pdf")
    # 执行替换操作
    try:
        modified_pdf_bytes_steam = modify_pdf_elements(
            doc=doc,
            bg_doc=bg_doc,
            page_fill_texts=page_fill_texts,
            page_fill_images=page_fill_images,
        )

        modify_pdf_elements_at = time.time()
        print("modify_pdf_elements_takes", modify_pdf_elements_at - delete_and_fill_text_at)

        translated_result = []

        # print("page_fill_texts", page_fill_texts, "page_fill_images", page_fill_images)

        for page_idx in range(page_counts):
            page_text_data = []
            text_spans = page_fill_texts[page_idx]
            if text_spans:
                for span in text_spans:
                    page_text_data.append(
                        {
                            "bbox": span["bbox"],
                            "source_text": span["text"],
                            "translated_text": span["translated_text"],
                        }
                    )

            page_image_data = []
            if page_fill_images is not None:
                image_spans = page_fill_images[page_idx]
                if image_spans:
                    for span in image_spans:
                        # print("image_span", span['bbox'])
                        page_image_data.append(
                            {
                                "bbox": span["bbox"],
                                "image_dimensions": span["image_dimensions"],
                                "translation_result": span["translation_result"],
                            }
                        )

            vectorgraph_pages_data = []
            if vectorgraph_translation_result is not None:
                vectorgraph_page_data = vectorgraph_translation_result.get(page_idx)
                if vectorgraph_page_data is not None:
                    vectorgraph_pages_data.append(vectorgraph_page_data)

            translated_result.append(
                {
                    "page_idx": page_idx,
                    "page_text_data": page_text_data,
                    "page_image_data": page_image_data,
                    "page_vectorgraph_data": vectorgraph_pages_data,
                }
            )

        return modified_pdf_bytes_steam, translated_result

    except Exception as e:
        raise e
        # print(f"\n程序执行时发生未处理的错误: {e}"
    finally:
        print("done takes", time.time() - start_time)
