#!/usr/bin/env python3
"""
材料解析模块
识别文件类型，提取文本，分类材料，建立索引。
支持读取OCR生成的Markdown文件，建立原始文件↔MD双向映射。

用法：
    python3 parse_files.py --input-dir /path/to/materials/ --case-dir /path/to/case/
    python3 parse_files.py --input-dir /path/to/materials/ --case-dir /path/to/case/ --ocr-dir /path/to/ocr_markdown/
"""

import argparse
import json
import os
import sys
from datetime import datetime

# 材料分类关键词
CATEGORY_KEYWORDS = {
    "合同类": ["合同", "协议", "补充协议", "契约", "合约"],
    "主体类": ["营业执照", "授权", "委托书", "证明"],
    "履约类": ["施工", "交付", "验收", "竣工", "记录", "报告"],
    "财务类": ["付款", "发票", "对账", "收据", "凭证", "银行"],
    "结算类": ["结算", "审计", "决算", "审核"],
    "往来类": ["函", "催告", "回复", "会议纪要", "备忘录"],
    "其他": [],
}

# 图片扩展名（需OCR处理）
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

# 需要OCR的PDF文本阈值（提取文本字符数低于此值视为扫描型PDF）
SCANNED_PDF_THRESHOLD = 50


def identify_file_type(file_path):
    """识别文件类型"""
    ext = os.path.splitext(file_path)[1].lower()
    if ext in [".docx"]:
        return "docx"
    elif ext in [".doc"]:
        return "doc"
    elif ext in [".pdf"]:
        return "pdf"
    elif ext in [".xlsx", ".xls"]:
        return "excel"
    elif ext in IMAGE_EXTENSIONS:
        return "image"
    elif ext in [".txt"]:
        return "txt"
    elif ext in [".csv"]:
        return "csv"
    elif ext in [".md", ".markdown"]:
        return "markdown"
    else:
        return "unknown"


def is_assets_dir(dir_name):
    """判断是否为OCR切图附件目录（*_assets/）"""
    return dir_name.endswith("_assets")


def extract_text(file_path, file_type):
    """提取文本内容"""
    try:
        if file_type == "docx":
            return extract_from_docx(file_path)
        elif file_type == "pdf":
            return extract_from_pdf(file_path)
        elif file_type == "excel":
            return extract_from_excel(file_path)
        elif file_type in ["txt", "csv"]:
            return extract_from_text(file_path)
        elif file_type == "markdown":
            return extract_from_markdown(file_path)
        elif file_type == "doc":
            return {"text": "", "error": "DOC格式不支持，请转换为DOCX"}
        elif file_type == "image":
            return {"text": "", "error": "图片需OCR处理", "needs_ocr": True}
        else:
            return {"text": "", "error": f"不支持的文件类型: {file_type}"}
    except Exception as e:
        return {"text": "", "error": str(e)}


def extract_from_docx(file_path):
    """从DOCX提取文本"""
    from docx import Document
    doc = Document(file_path)
    paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]

    # 提取表格
    tables_text = []
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            tables_text.append(" | ".join(cells))

    full_text = "\n".join(paragraphs)
    if tables_text:
        full_text += "\n\n--- 表格 ---\n" + "\n".join(tables_text)

    return {
        "text": full_text,
        "paragraph_count": len(paragraphs),
        "table_count": len(doc.tables),
    }


def extract_from_pdf(file_path):
    """从PDF提取文本，判断是否为扫描型PDF"""
    import fitz  # PyMuPDF
    doc = fitz.open(file_path)
    text = ""
    page_count = 0
    for page in doc:
        text += page.get_text()
        page_count += 1
    doc.close()

    # 判断是否为扫描型PDF（文本过少）
    if len(text.strip()) < SCANNED_PDF_THRESHOLD:
        return {
            "text": text,
            "page_count": page_count,
            "needs_ocr": True,
            "ocr_reason": f"PDF提取文本仅{len(text.strip())}字符，疑似扫描件",
        }

    return {"text": text, "page_count": page_count}


def extract_from_excel(file_path):
    """从Excel提取文本"""
    from openpyxl import load_workbook
    wb = load_workbook(file_path, read_only=True, data_only=True)
    sheets = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = []
        for row in ws.iter_rows(values_only=True):
            rows.append([str(c) if c is not None else "" for c in row])
        sheets.append({"sheet_name": sheet_name, "rows": rows})
    wb.close()
    return {"text": str(sheets), "sheets": sheets}


def extract_from_text(file_path):
    """从文本文件提取"""
    with open(file_path, "r", encoding="utf-8") as f:
        text = f.read()
    return {"text": text}


def extract_from_markdown(file_path):
    """从OCR生成的Markdown文件提取文本"""
    with open(file_path, "r", encoding="utf-8") as f:
        text = f.read()

    # 统计段落（按空行或标题分割）
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]

    return {
        "text": text,
        "paragraph_count": len(paragraphs),
        "is_ocr_product": True,
    }


def classify_material(filename, text):
    """分类材料"""
    # 先按文件名匹配
    for category, keywords in CATEGORY_KEYWORDS.items():
        for kw in keywords:
            if kw in filename:
                return category

    # 再按文本内容匹配
    text_lower = text[:1000]  # 只看前1000字符
    for category, keywords in CATEGORY_KEYWORDS.items():
        for kw in keywords:
            if kw in text_lower:
                return category

    return "其他"


def extract_key_info(text):
    """提取关键信息（金额、日期、主体）"""
    import re

    # 金额
    amounts = re.findall(r'[\d,]+\.?\d*\s*元', text)
    # 日期
    dates = re.findall(r'\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日]?', text)
    # 公司名称
    companies = re.findall(r'[\u4e00-\u9fa5]{2,10}(?:公司|集团|事务所|中心|局)', text)

    return {
        "amounts": list(set(amounts))[:10],
        "dates": list(set(dates))[:10],
        "companies": list(set(companies))[:10],
    }


def build_ocr_mapping(input_dir, ocr_dir):
    """
    建立原始文件 ↔ OCR转换后MD的双向映射

    映射规则：
        OCR产物目录中，每个原始文件生成同名.md和<文件名>_assets/目录
        例如：验收报告.pdf → 验收报告.md + 验收报告_assets/

    返回：
        {
            "original_to_md": {原始文件名: MD文件路径},
            "md_to_original": {MD文件名: 原始文件名（去扩展名）}
        }
    """
    mapping = {
        "original_to_md": {},
        "md_to_original": {},
    }

    if not ocr_dir or not os.path.exists(ocr_dir):
        return mapping

    # 扫描OCR目录中的MD文件（跳过_assets目录）
    for root, dirs, files in os.walk(ocr_dir):
        # 跳过_assets目录
        dirs[:] = [d for d in dirs if not is_assets_dir(d)]

        for f in files:
            if f.endswith(".md") or f.endswith(".markdown"):
                md_path = os.path.join(root, f)
                md_basename = f
                # 去掉.md扩展名，得到原始文件名（不含扩展名）
                original_stem = os.path.splitext(md_basename)[0]

                # 尝试匹配原始文件（可能扩展名不同）
                for orig_root, orig_dirs, orig_files in os.walk(input_dir):
                    for orig_f in orig_files:
                        orig_stem = os.path.splitext(orig_f)[0]
                        if orig_stem == original_stem:
                            mapping["original_to_md"][orig_f] = md_path
                            mapping["md_to_original"][md_basename] = orig_f
                            break

    return mapping


def parse_files(input_dir, case_dir, ocr_dir=None):
    """
    解析材料目录

    参数：
        input_dir: 原始材料目录
        case_dir: 案件目录
        ocr_dir: OCR产物目录（可选，默认为 case_dir/02_解析产物/ocr_markdown/）
    """
    if not os.path.exists(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    # 默认OCR目录
    if ocr_dir is None:
        ocr_dir = os.path.join(case_dir, "02_解析产物", "ocr_markdown")

    # 建立OCR映射
    ocr_mapping = build_ocr_mapping(input_dir, ocr_dir)

    materials = []
    errors = []
    duplicates = []
    ocr_pending = []  # 待OCR文件
    ocr_failed = []   # OCR转换失败

    # 收集原始材料文件
    all_files = []
    for root, dirs, files in os.walk(input_dir):
        for f in files:
            if not f.startswith(".") and not f.startswith("~"):
                all_files.append(os.path.join(root, f))

    # 检查重复（按文件名）
    seen_names = {}
    for fp in all_files:
        fname = os.path.basename(fp)
        if fname in seen_names:
            duplicates.append({"file": fname, "paths": [seen_names[fname], fp]})
        else:
            seen_names[fname] = fp

    # 解析每个原始文件
    for idx, file_path in enumerate(all_files):
        fname = os.path.basename(file_path)
        file_type = identify_file_type(file_path)

        material = {
            "id": f"M{idx+1:03d}",
            "file_name": fname,
            "file_path": file_path,
            "file_type": file_type,
            "file_size": os.path.getsize(file_path),
            "parsed_at": datetime.now().isoformat(),
            "ocr_mapping": None,  # 默认无OCR映射
        }

        # 提取文本
        result = extract_text(file_path, file_type)

        # 处理需OCR的文件
        if result.get("needs_ocr"):
            material["parse_status"] = "needs_ocr"
            material["ocr_reason"] = result.get("ocr_reason", result.get("error", ""))
            ocr_pending.append({"file": fname, "reason": material["ocr_reason"]})

            # 检查是否有已转换的OCR产物
            if fname in ocr_mapping["original_to_md"]:
                md_path = ocr_mapping["original_to_md"][fname]
                md_result = extract_from_markdown(md_path)
                material["parse_status"] = "success_via_ocr"
                material["ocr_md_path"] = md_path
                material["ocr_mapping"] = {"original": fname, "md": md_path, "status": "已转换"}
                text = md_result.get("text", "")
                material["text_preview"] = text[:200]
                material["text_length"] = len(text)
                material["paragraph_count"] = md_result.get("paragraph_count", 0)
                material["category"] = classify_material(fname, text)
                material["key_info"] = extract_key_info(text)
            else:
                errors.append({"file": fname, "error": material["ocr_reason"]})
        elif result.get("error"):
            # 检查是否有已转换的OCR产物（即使解析失败也可能有OCR映射）
            if fname in ocr_mapping["original_to_md"]:
                md_path = ocr_mapping["original_to_md"][fname]
                md_result = extract_from_markdown(md_path)
                material["parse_status"] = "success_via_ocr"
                material["ocr_md_path"] = md_path
                material["ocr_mapping"] = {"original": fname, "md": md_path, "status": "已转换"}
                text = md_result.get("text", "")
                material["text_preview"] = text[:200]
                material["text_length"] = len(text)
                material["paragraph_count"] = md_result.get("paragraph_count", 0)
                material["category"] = classify_material(fname, text)
                material["key_info"] = extract_key_info(text)
            else:
                material["parse_status"] = "failed"
                material["error"] = result["error"]
                errors.append({"file": fname, "error": result["error"]})
        else:
            material["parse_status"] = "success"
            text = result.get("text", "")
            material["text_preview"] = text[:200]
            material["text_length"] = len(text)

            # 分类
            material["category"] = classify_material(fname, text)

            # 关键信息
            key_info = extract_key_info(text)
            material["key_info"] = key_info

            # 页数/段落数
            if "page_count" in result:
                material["page_count"] = result["page_count"]
            if "paragraph_count" in result:
                material["paragraph_count"] = result["paragraph_count"]
            if "table_count" in result:
                material["table_count"] = result["table_count"]

            # PDF扫描型检测（即使有少量文本也记录）
            if file_type == "pdf" and result.get("needs_ocr"):
                material["ocr_mapping"] = {"original": fname, "md": None, "status": "待OCR"}

        materials.append(material)

    # 扫描OCR目录中未被映射的MD文件（可能是独立OCR产物）
    mapped_mds = set(ocr_mapping["md_to_original"].keys())
    if os.path.exists(ocr_dir):
        for root, dirs, files in os.walk(ocr_dir):
            dirs[:] = [d for d in dirs if not is_assets_dir(d)]
            for f in files:
                if (f.endswith(".md") or f.endswith(".markdown")) and f not in mapped_mds:
                    md_path = os.path.join(root, f)
                    md_result = extract_from_markdown(md_path)
                    text = md_result.get("text", "")
                    material = {
                        "id": f"M{len(materials)+1:03d}",
                        "file_name": f,
                        "file_path": md_path,
                        "file_type": "markdown",
                        "file_size": os.path.getsize(md_path),
                        "parsed_at": datetime.now().isoformat(),
                        "parse_status": "success_ocr_only",
                        "ocr_mapping": {"original": None, "md": md_path, "status": "仅OCR产物（原始文件未找到）"},
                        "text_preview": text[:200],
                        "text_length": len(text),
                        "paragraph_count": md_result.get("paragraph_count", 0),
                        "category": classify_material(f, text),
                        "key_info": extract_key_info(text),
                    }
                    materials.append(material)

    # 构建索引
    index = {
        "total_files": len(all_files),
        "parsed_success": len([m for m in materials if m["parse_status"].startswith("success")]),
        "parsed_failed": len([m for m in materials if m["parse_status"] == "failed"]),
        "needs_ocr": len([m for m in materials if m["parse_status"] == "needs_ocr"]),
        "success_via_ocr": len([m for m in materials if m["parse_status"] == "success_via_ocr"]),
        "duplicates": duplicates,
        "errors": errors,
        "ocr_pending": ocr_pending,
        "ocr_failed": ocr_failed,
        "ocr_mapping": ocr_mapping,
        "materials": materials,
        "indexed_at": datetime.now().isoformat(),
    }

    # 按分类统计
    category_stats = {}
    for m in materials:
        cat = m.get("category", "其他")
        category_stats[cat] = category_stats.get(cat, 0) + 1
    index["category_stats"] = category_stats

    return index


def main():
    parser = argparse.ArgumentParser(description="材料解析")
    parser.add_argument("--input-dir", required=True, help="材料目录路径")
    parser.add_argument("--case-dir", required=True, help="案件目录路径")
    parser.add_argument("--ocr-dir", default=None, help="OCR产物目录（默认案件目录下02_解析产物/ocr_markdown/）")
    parser.add_argument("--output", default=None, help="输出路径（默认写入案件目录）")

    args = parser.parse_args()

    # 解析材料
    index = parse_files(args.input_dir, args.case_dir, args.ocr_dir)

    # 写入案件目录
    output_path = args.output or os.path.join(args.case_dir, "02_材料分类与索引", "material_index.json")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)

    # 输出摘要
    summary = {
        "success": True,
        "total_files": index["total_files"],
        "parsed_success": index["parsed_success"],
        "parsed_failed": index["parsed_failed"],
        "needs_ocr": index["needs_ocr"],
        "success_via_ocr": index["success_via_ocr"],
        "duplicates": len(index["duplicates"]),
        "ocr_mapping_count": len(index["ocr_mapping"]["original_to_md"]),
        "category_stats": index["category_stats"],
        "output_path": output_path,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if index["errors"]:
        print(f"\n警告：{len(index['errors'])} 个文件解析失败", file=sys.stderr)
        for err in index["errors"]:
            print(f"  - {err['file']}: {err['error']}", file=sys.stderr)

    if index["ocr_pending"]:
        print(f"\n提示：{len(index['ocr_pending'])} 个文件待OCR处理", file=sys.stderr)
        for item in index["ocr_pending"]:
            print(f"  - {item['file']}: {item['reason']}", file=sys.stderr)


if __name__ == "__main__":
    main()
