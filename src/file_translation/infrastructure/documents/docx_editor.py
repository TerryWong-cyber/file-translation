from io import BytesIO

from docx.opc.part import Part


def modify_docx_elements(doc, file_key, text_replacement, image_replacement=None):
    origin_texts = []
    for origin_text, dest_text in text_replacement.items():
        print("origin_text:", origin_text)
        print("dest_text:", dest_text)
        origin_texts.append(origin_text)

    # 1. 文本替换
    for paragraph in doc.paragraphs:
        # 遍历 runs 替换文本占位符，尽量保留原有格式
        for run in paragraph.runs:
            # print("run.text", run.text)
            if run.text in origin_texts:
                run.text = run.text.replace(run.text, text_replacement.get(run.text, run.text))

    # 遍历表格进行文本替换
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        # print("run.text", run.text)
                        for old_text, new_text in text_replacement.items():
                            if old_text in run.text:
                                run.text = run.text.replace(old_text, new_text)

    # 2. 图片替换
    if image_replacement:
        for rel in doc.part.rels.values():
            if "image" in rel.reltype and image_replacement.get(rel.rId):
                image_part = rel.target_part

                new_image_part = Part(
                    partname=image_part.partname,  # 保留原始partname
                    content_type=image_part.content_type,  # 保留原始content_type
                    blob=image_replacement.get(rel.rId),  # 使用处理后的图片数据
                    package=doc.part.package,
                )

                doc.part.rels[rel.rId]._target = new_image_part

    output_stream = BytesIO()
    doc.save(output_stream)
    bytes_data = output_stream.getvalue()
    output_stream.close()
    print("\ndocx 已成功保存到字节流")
    return bytes_data


def extract_docx_elements(doc, file_key: str, include_images=False):
    """
    提取DOCX文件中所有可视文本（包括段落和表格）的纯文本内容。
    """

    if doc is None:
        raise ValueError("doc is None")

    full_texts = []
    # 提取所有段落文本
    for paragraph in doc.paragraphs:
        for run in paragraph.runs:
            full_texts.append(run.text)

    # 提取所有表格文本
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        full_texts.append(run.text)

    full_images = []
    if include_images:
        # 提取图片信息
        for rel in doc.part.rels.values():
            if "image" in rel.reltype:
                image_part = rel.target_part
                image_type = image_part.content_type.split("/")[-1]
                image_data = {
                    "image_id": rel.rId,
                    "file_name": file_key + str(rel.rId) + "." + image_type,
                    "image_type": image_type,  # 提取图片格式，如png、jpeg
                    "image_size": len(image_part.blob),  # 图片大小（字节）
                    "bytes": image_part.blob,
                }
                full_images.append(image_data)

    return full_texts, full_images


# 完整的示例调用
