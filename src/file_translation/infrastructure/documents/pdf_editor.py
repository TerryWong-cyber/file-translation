import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO

import fitz  # PyMuPDF
import pikepdf
from pikepdf import Operator, Pdf, parse_content_stream, unparse_content_stream


logger = logging.getLogger(__name__)


def _save_pdf_with_optional_font_subset(doc):
    # Keep a complete PDF before the optional optimizer mutates any font objects.
    complete_pdf = doc.tobytes(garbage=4, deflate=True, clean=True)
    try:
        with fitz.open(stream=complete_pdf, filetype="pdf") as optimized:
            # The legacy subsetter cannot handle all valid DescendantFonts arrays.
            optimized.subset_fonts(fallback=True)
            return optimized.tobytes(garbage=4, deflate=True, clean=True)
    except Exception:
        logger.warning(
            "PDF font subsetting failed; saving translated PDF with complete fonts",
            exc_info=True,
        )
        return complete_pdf


# todo delete_image
def delete_text_in_pdf(pdf_data, output_path=None):
    st = time.time()

    def delete_text(pdf):
        if pdf is None:
            print("error! delete_text_in_pdf open pdf failed")
            return

        for page_idx, page in enumerate(pdf.pages):
            if "/Contents" not in page:
                print(f"页面 {page_idx}: 无 /Contents，跳过")
                continue

            content_stream = page.Contents
            new_commands = []

            try:
                # 处理 /Contents 是单一 Stream 或 Array
                if isinstance(content_stream, (pikepdf.Stream, pikepdf.Dictionary)):
                    commands = parse_content_stream(content_stream)
                    for operands, operator in commands:
                        if operator in (Operator("Tj"), Operator("TJ")):
                            continue
                        new_commands.append((operands, operator))
                elif isinstance(content_stream, pikepdf.Array):
                    # 如果 /Contents 是数组，遍历每个 Stream
                    for stream in content_stream:
                        if isinstance(stream, pikepdf.Stream):
                            commands = parse_content_stream(stream)
                            # print("commands", commands)
                            for operands, operator in commands:
                                if operator in (Operator("Tj"), Operator("TJ")):
                                    continue
                                new_commands.append((operands, operator))
                        else:
                            print(f"页面 {page_idx}: 无效内容流对象 {stream}，跳过")
                else:
                    print(f"页面 {page_idx}: /Contents 类型 {type(content_stream)} 不支持，跳过")
                    continue

                # 重建内容流
                if new_commands:
                    new_content_bytes = unparse_content_stream(new_commands)
                    page.Contents = pdf.make_stream(new_content_bytes)
                else:
                    print(f"页面 {page_idx}: 无有效命令，保留原始内容")
                    page.Contents = pdf.make_stream(b"")  # 空内容流

            except Exception as e:
                print(f"页面 {page_idx}: 处理内容流失败，错误: {e}")
                continue

        # pdf.save(output_path)
        return pdf

    output_buffer = BytesIO()

    if pdf_data is None:
        raise ValueError("必须提供文件路径或字节数据")

    if isinstance(pdf_data, str):
        if not os.path.exists(pdf_data):
            raise FileNotFoundError(f"错误: Excel 文件 '{pdf_data}' 未找到")
        with Pdf.open(pdf_data) as pdf:
            processed_pdf = delete_text(pdf)
            if processed_pdf:
                processed_pdf.save(output_buffer)
            else:
                return None
    elif isinstance(pdf_data, bytes):
        if pdf_data is not None:
            with Pdf.open(BytesIO(pdf_data)) as pdf:
                processed_pdf = delete_text(pdf)
                if processed_pdf:
                    processed_pdf.save(output_buffer)
                else:
                    return None

    print("delete_text takes", time.time() - st)

    return output_buffer.getvalue()


def get_base14_font_name(font_name: str) -> str:
    """
    一个简化的映射函数，将PDF中的字体名映射到PyMuPDF支持的核心14种字体。
    这对于确保 add_redact_annot 能正确渲染至关重要。
    实际应用中，你可能需要根据你的PDF中常见的字体来扩展这个映射。
    """
    font_name_lower = font_name.lower()

    # 优先匹配粗体和斜体组合
    if "bold" in font_name_lower and ("italic" in font_name_lower or "oblique" in font_name_lower):
        return "helvetica-boldoblique"  # 使用小写名称以匹配内部字典
    if "bold" in font_name_lower:
        return "helvetica-bold"
    if "italic" in font_name_lower or "oblique" in font_name_lower:
        return "helvetica-oblique"

    # 可以添加更多映射，例如：
    # if "times" in font_name_lower:
    #     return "times-roman"
    # if "arial" in font_name_lower:
    #     return "helvetica"
    # if "cour" in font_name_lower:
    #     return "courier"

    # 如果找不到任何匹配，返回一个默认值
    return "helvetica"


def is_vertical_span(span):
    """判断 span 是否为纵向文本"""
    x0, y0, x1, y1 = span["bbox"]
    # print("origin", span["origin"], "bbox", span["bbox"])

    o_x = span["origin"][0]
    if x1 - o_x < o_x - x0:  # 起始点离右下角更近说明可能是纵向文本
        return True

    return False

    # width = x1 - x0
    # height = y1 - y0
    # return height > width * 3  # 高度大于宽度两倍判断为纵向


def process_page(bg_page, text_spans, image_spans, font_name, color_cache):
    """处理单页的文本和图片替换任务"""
    # 文本替换
    if text_spans:
        for span in text_spans:
            color_key = span["color"]
            if color_key not in color_cache:
                color_cache[color_key] = tuple(c / 255.0 for c in fitz.sRGB_to_rgb(span["color"]))
            text_color = color_cache[color_key]
            rotate = 90 if is_vertical_span(span) else 0
            bg_page.insert_text(
                span["origin"],
                span["translated_text"],
                fontname=font_name,
                fontsize=span["size"],
                color=text_color,
                rotate=rotate,
            )

    # 图片替换
    if image_spans:
        for span in image_spans:
            # print("image_span", span)
            image_bytes = span["image"]
            if image_bytes:
                bg_page.insert_image(
                    rect=fitz.Rect(span["bbox"]),
                    # stream=image_bytes if isinstance(image_bytes, bytes) else None,
                    pixmap=fitz.Pixmap(image_bytes),
                    rotate=0,  # 可根据需要调整旋转角度
                )


def modify_pdf_elements(
    doc=None,
    bg_doc=None,
    page_fill_texts: list[list[dict]] | None = None,
    page_fill_images: list[list[dict]] | None = None,
):
    if bg_doc is None:
        raise ValueError("错误: bg_pdf is None")

    print("type doc", type(doc), type(bg_doc))

    # 中文字体可能较大，保存前仅保留实际使用的字形。
    default_font_path = os.getenv("FILE_TRANSLATION_PDF_FONT_PATH")
    if default_font_path and not os.path.isfile(default_font_path):
        raise FileNotFoundError(f"PDF font file not found: {default_font_path}")
    font_name = "NotoSansCJK" if default_font_path else "china-s"
    color_cache = {}

    # 使用线程池处理每一页
    # print("cpu_count", os.cpu_count())
    # （页面不多的情况）单线程反而更快
    with ThreadPoolExecutor(max_workers=1) as executor:
        tasks = []
        for page_num in range(len(doc)):
            bg_page = bg_doc[page_num]
            bg_page.insert_font(fontfile=default_font_path, fontname=font_name)
            text_spans = (
                page_fill_texts[page_num]
                if page_fill_texts and page_num < len(page_fill_texts)
                else []
            )
            image_spans = (
                page_fill_images[page_num]
                if page_fill_images and page_num < len(page_fill_images)
                else []
            )
            # page_image_replacements = [rep for rep in (page_fill_images or []) if rep[0] == page_num]
            task = executor.submit(
                process_page, bg_page, text_spans, image_spans, font_name, color_cache
            )
            tasks.append(task)

        # 等待所有任务完成
        for future in as_completed(tasks):
            try:
                future.result()
            except Exception as e:
                # print(f"线程任务执行出错: {e}")
                raise e
    # 保存文件
    try:
        # bg_doc.save(output_pdf_path, garbage=4, deflate=True, clean=True)
        # print(f"\n修改后的PDF已成功保存至: '{output_pdf_path}'")

        return _save_pdf_with_optional_font_subset(bg_doc)
    except Exception:
        logger.exception("Failed to save translated PDF")
        raise
    finally:
        doc.close()
        bg_doc.close()


def extract_spans(page_dict):
    text_spans = []
    image_spans = []
    # print("page_dict:", page_dict)
    for block in page_dict["blocks"]:
        # 只处理文本块（type: 0）
        if block["type"] == 0:
            for line in block["lines"]:
                text_spans.extend(line["spans"])

        if block["type"] == 1 or "image" in block:
            # print("block:", block)
            image_info = {
                # 'block_id': block.get('id', None),  # 块ID（如果有）
                "bbox": block.get("bbox", None),  # 图片的边界框（x0, y0, x1, y1）
                "width": block.get("width", None),  # 图片宽度
                "height": block.get("height", None),  # 图片高度
                "image": block.get("image", None),  # 图片数据（如果存在）
            }
            image_spans.append(image_info)

    # print("spans_list:", spans_list)
    return text_spans, image_spans


def get_page_spans(doc, is_whole_page_translation):
    """
    从 PDF 中提取每页的文本和图像 spans。

    :param pdf_path: 输入 PDF 文件路径
    :param pdf_bytes: 输入 PDF 字节流
    :return: 包含所有页面文本 spans 和图像 spans 的元组
    """
    all_page_text_spans = []
    all_page_image_spans = []

    # doc = None
    try:
        page_counts = len(doc)
        for idx, page in enumerate(doc):
            # 大矢量图页面不处理内部的文字和图片
            if is_whole_page_translation[idx]:
                all_page_text_spans.append([])
                all_page_image_spans.append([])
                continue

            page_dict = page.get_text("dict")
            text_spans, image_spans = extract_spans(page_dict)
            all_page_text_spans.append(text_spans)
            all_page_image_spans.append(image_spans)

    except Exception as e:
        print(f"Error processing PDF: {e}")
        return [], [], 0

    return all_page_text_spans, all_page_image_spans, page_counts
