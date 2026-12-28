#!/usr/bin/env python3
"""生成 Word 类案检索报告。

用法：
    python3 generate_report.py --case "案件路径" --output "输出路径" --version 1

生成固定四部分结构的 Word 报告。
报告数据从案件工作区的各阶段成果中读取。
"""

import argparse
import json
import sys
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import setup_logger, load_json, today_str, SYSTEM_VERSION

logger = setup_logger("generate_report")


def generate_report(case_path: str, output_path: str, version: int) -> Path:
    """生成 Word 报告。"""
    from docx import Document
    from docx.shared import Pt, Cm, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn

    case_path = Path(case_path).resolve()
    state_path = case_path / "00_案件状态.json"

    if not state_path.exists():
        raise FileNotFoundError(f"状态文件不存在: {state_path}")

    state = load_json(state_path)
    case_name = state.get("案件名称", "未命名案件")

    # 加载摘录数据
    excerpts_dir = case_path / "06_裁判原文摘录"
    excerpts = []
    if excerpts_dir.exists():
        for md_file in sorted(excerpts_dir.glob("*.md")):
            excerpts.append({
                "文件名": md_file.stem,
                "内容": md_file.read_text(encoding="utf-8"),
            })

    # 加载候选案例
    candidates = state.get("候选案例", [])
    selected = state.get("用户选择案例", [])

    # 筛选已选择的案例
    selected_cases = [c for c in candidates if c.get("案例编号", "") in selected]

    # 创建文档
    doc = Document()

    # 设置默认字体
    style = doc.styles["Normal"]
    font = style.font
    font.name = "宋体"
    font.size = Pt(12)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    # === 封面 ===
    title = doc.add_heading("", level=0)
    title_run = title.add_run(case_name)
    title_run.font.size = Pt(18)
    title_run.font.name = "黑体"
    title_run.element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_run = subtitle.add_run("类案检索报告")
    sub_run.font.size = Pt(16)
    sub_run.font.name = "黑体"
    sub_run.element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")

    doc.add_paragraph()
    info_p = doc.add_paragraph()
    info_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    info_p.add_run(f"报告日期：{today_str()}\n").font.size = Pt(12)
    info_p.add_run(f"版本：V{version}\n").font.size = Pt(12)
    info_p.add_run(f"编制：法律类案检索系统 v{SYSTEM_VERSION}").font.size = Pt(12)

    doc.add_page_break()

    # === 目录 ===
    doc.add_heading("目录", level=1)
    doc.add_paragraph("（请在 Word 中插入自动目录）")
    doc.add_page_break()

    # === 正文 ===
    if not selected_cases:
        doc.add_heading("提示", level=1)
        doc.add_paragraph("当前案件尚未选择案例，无法生成完整报告。请先完成案例选择流程。")
    else:
        for idx, case in enumerate(selected_cases, 1):
            case_id = case.get("案例编号", f"案例{idx}")
            case_name_item = case.get("案名", "未知案名")

            # 案例标题
            doc.add_heading(f"案例 {idx}：{case_name_item}", level=1)

            # 第一部分：基本信息
            doc.add_heading("第一部分：基本信息", level=2)
            info_table = doc.add_table(rows=6, cols=2)
            info_table.style = "Table Grid"
            info_data = [
                ("案名", case_name_item),
                ("法院", case.get("法院", "")),
                ("案号", case.get("案号", "")),
                ("裁判日期", case.get("裁判日期", "")),
                ("来源", case.get("原始来源", "")),
                ("核验状态", case.get("真实性核验状态", "")),
            ]
            for row_idx, (label, value) in enumerate(info_data):
                info_table.cell(row_idx, 0).text = label
                info_table.cell(row_idx, 1).text = str(value)

            doc.add_paragraph()

            # 第二部分：基本案情
            doc.add_heading("第二部分：基本案情", level=2)
            doc.add_paragraph(case.get("基本事实", "（待补充）"))

            # 第三部分：法院意见
            doc.add_heading("第三部分：法院意见", level=2)
            doc.add_paragraph("【AI 概括】" + case.get("裁判观点", "（待补充）"))

            # 尝试从摘录文件中加载原文
            excerpt_content = ""
            if excerpts:
                for exc in excerpts:
                    if case_id in exc["文件名"] or case_name_item in exc["文件名"]:
                        excerpt_content = exc["内容"]
                        break

            if excerpt_content:
                # 提取裁判原文部分
                doc.add_paragraph("【裁判原文】")
                # 简化处理：将摘录内容中的引用部分加入
                for line in excerpt_content.split("\n"):
                    if line.strip().startswith(">"):
                        p = doc.add_paragraph()
                        p.paragraph_format.left_indent = Cm(1)
                        p.paragraph_format.line_spacing = 1.0
                        run = p.add_run(line.lstrip("> ").strip())
                        run.italic = True
            else:
                doc.add_paragraph("【裁判原文】（待补充，需获取全文后摘录）")

            doc.add_paragraph("【原文定位】（待标注）")

            # 第四部分：对本案的参考价值
            doc.add_heading("第四部分：对本案的参考价值", level=2)

            value_type = case.get("参考价值类型", "")
            if value_type:
                doc.add_paragraph(f"参考价值类型：{value_type}")

            doc.add_paragraph(f"与本案相似之处：{case.get('与本案相似之处', '（待分析）')}")
            doc.add_paragraph(f"与本案不同之处：{case.get('与本案不同之处', '（待分析）')}")
            doc.add_paragraph(f"事实相似度：{case.get('事实相似度', '（待评价）')}")
            doc.add_paragraph(f"法律参考价值：{case.get('法律参考价值', '（待评价）')}")

            doc.add_paragraph()
            doc.add_page_break()

    # 保存
    output = Path(output_path).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output))
    logger.info(f"Word 报告已生成: {output}")
    return output


def main():
    parser = argparse.ArgumentParser(description="生成 Word 类案检索报告")
    parser.add_argument("--case", required=True, help="案件工作区路径")
    parser.add_argument("--output", required=True, help="输出文件路径")
    parser.add_argument("--version", type=int, default=1, help="报告版本号")
    args = parser.parse_args()

    try:
        output = generate_report(args.case, args.output, args.version)
        print(f"\nWord 报告生成完成:")
        print(f"  路径: {output}")
        print(f"  版本: V{args.version}")
    except Exception as e:
        logger.error(f"报告生成失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
