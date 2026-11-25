import os
import re
from io import BytesIO

import openpyxl
from openpyxl.drawing.image import Image
from PIL import Image as PILImage


def extract_xlsx_texts(file_input: str | bytes = None):
    workbook = None
    try:
        if file_input is None:
            raise ValueError("必须提供文件路径或字节数据")

        if isinstance(file_input, str):
            if not os.path.exists(file_input):
                raise FileNotFoundError(f"错误: Excel 文件 '{file_input}' 未找到")
            workbook = openpyxl.load_workbook(file_input, data_only=False)
        elif isinstance(file_input, bytes):
            workbook = openpyxl.load_workbook(BytesIO(file_input), data_only=False)
        else:
            raise ValueError("file_input 必须是文件路径（str）或字节数据（bytes）")
    except Exception as e:
        raise e

    sheet_map_texts = {}

    all_sheet_names = workbook.sheetnames

    for sheet_name in all_sheet_names:
        texts = []
        sheet = workbook[sheet_name]
        for row in sheet.iter_rows():
            for cell in row:
                # print("cell:", cell, dir(cell), cell.value)
                if isinstance(cell.value, str) and cell.data_type != "f":
                    if re.match(r"^=DISPIMG.*", cell.value):
                        print("coordinate", cell.coordinate)
                    texts.append(cell.value)
                    sheet_map_texts[sheet_name] = texts

    print("all_sheet_names", all_sheet_names)
    print("sheet_map_texts", sheet_map_texts)
    return all_sheet_names, sheet_map_texts


def extract_xlsx_images(file_input: str | bytes = None, file_key: str | None = None):
    workbook = None

    try:
        if file_input is None:
            raise ValueError("必须提供文件路径或字节数据")

        if isinstance(file_input, str):
            if not os.path.exists(file_input):
                raise FileNotFoundError(f"错误: Excel 文件 '{file_input}' 未找到")
            workbook = openpyxl.load_workbook(file_input, data_only=False)
        elif isinstance(file_input, bytes):
            workbook = openpyxl.load_workbook(BytesIO(file_input), data_only=False)
        else:
            raise ValueError("file_input 必须是文件路径（str）或字节数据（bytes）")
    except Exception as e:
        raise e

    image_name_map_data = {}

    # 遍历所有工作表
    print("dir wb", dir(workbook))
    for sheet in workbook.worksheets:
        # 检查工作表中的图片
        print(dir(sheet))
        if hasattr(sheet, "_images") and sheet._images:
            for idx, image in enumerate(sheet._images):
                # 获取图片数据
                print("image", image)
                print("dir", dir(image))

                image_key = f"{file_key}_{sheet.title}_image_{idx}"
                img_format = image.format or "png"
                image_name = f"{image_key}.{img_format}"

                # print(
                #     f"image attr: ID: {image.ref}, Format: {image.format}, Path: {image.path},"
                #     f" Height: {image.height}, Width: {image.width}")

                image_name_map_data[image_name] = image._data()
        else:
            print(f"工作表 {sheet.title} 中没有找到图片")

    return image_name_map_data


def modify_xlsx_elements(
    xlsx_data: str | bytes = None,
    file_key: str | None = None,
    text_replacement: dict = None,
    image_replacement: dict = None,
    skip_sheets: list = None,  # 默认为None，表示处理所有工作表
):
    workbook = None
    try:
        if xlsx_data is None:
            raise ValueError("必须提供文件路径或字节数据")

        if isinstance(xlsx_data, str):
            if not os.path.exists(xlsx_data):
                raise FileNotFoundError(f"错误: Excel 文件 '{xlsx_data}' 未找到")
            workbook = openpyxl.load_workbook(xlsx_data, data_only=False)
        elif isinstance(xlsx_data, bytes):
            workbook = openpyxl.load_workbook(BytesIO(xlsx_data), data_only=False)
        else:
            raise ValueError("file_input 必须是文件路径（str）或字节数据（bytes）")
    except Exception as e:
        print(f"错误: 打开xlsx失败: {e}")
        raise e

    cells_modified_count = 0
    sheets_processed_count = 0

    for sheet_name in workbook.sheetnames:
        if skip_sheets and sheet_name in skip_sheets:
            print(f"跳过工作表: '{sheet_name}'")
            continue

        sheet = workbook[sheet_name]
        sheets_processed_count += 1
        print(f"开始处理工作表: '{sheet_name}'")

        for row in sheet.iter_rows():
            for cell in row:
                # 只处理字符串类型的单元格值
                if cell.value is not None:
                    print("cell type", type(cell.value), cell.value)
                    if isinstance(cell.value, str):
                        new_value = text_replacement.get(cell.value)
                        print("new value", new_value)
                        if new_value:
                            cell.value = new_value
                            cells_modified_count += 1

        if image_replacement:
            images = sheet._images

            idx = len(images) - 1
            while idx >= 0:
                image = images[idx]
                anchor = image.anchor

                image_key = f"{file_key}_{sheet.title}_image_{idx}"
                img_format = image.format or "png"
                image_name = f"{image_key}.{img_format}"
                new_image_bytes = image_replacement.get(image_name)

                if not new_image_bytes:
                    idx -= 1
                    continue

                # 移除旧图片
                images.pop(idx)
                idx -= 1

                # 添加新图片到相同位置
                if new_image_bytes:
                    try:
                        # 使用Pillow将字节数据转换为图片
                        pil_img = PILImage.open(BytesIO(new_image_bytes))
                        # 保存到临时字节流以供openpyxl使用
                        temp_buffer = BytesIO()
                        pil_img.save(temp_buffer, format=pil_img.format or "PNG")
                        # 创建openpyxl的Image对象
                        new_image = Image(temp_buffer)
                    except Exception as e:
                        print(f"处理图片字节数据失败: {str(e)}")
                        continue
                    sheet.add_image(new_image, anchor)

    try:
        # workbook.save(output_xlsx_path)
        # print(f"\n替换完成！文件已保存到: {output_xlsx_path}")
        print(f"共处理了 {sheets_processed_count} 个工作表。")
        print(f"共修改了 {cells_modified_count} 个单元格。")

        output_stream = BytesIO()
        workbook.save(output_stream)
        bytes_data = output_stream.getvalue()
        output_stream.close()
        print("\nxlsx 已成功保存到字节流")
        return bytes_data
    except Exception as e:
        print(f"保存到字节流时发生错误: {e}")
        raise e


def validate_xlsx(filepath):
    if not os.path.exists(filepath):
        print(
            f"错误：文件 '{filepath}' 不存在。",
        )
        return False
    if not filepath.lower().endswith(".xlsx"):
        print(
            f"错误：文件 '{filepath}' 不是一个有效的 XLSX 文件。",
        )
        return False

    return True
