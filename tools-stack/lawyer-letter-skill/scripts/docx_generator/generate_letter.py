#!/usr/bin/env python3
"""
律师函DOCX生成模块
根据排版参数和案件内容生成正式律师函DOCX文件。

用法：
    python3 generate_letter.py --content content.json --output output.docx
    python3 generate_letter.py --content content.json --output output.docx --config docx-template-config.json

排版参数从 config/docx-template-config.json 加载。
使用修正后的EMU参数（7.8pt/0.28cm），不恢复此前错误参数。
"""

import argparse
import json
import os
import sys
from datetime import datetime

from docx import Document
from docx.shared import Pt, Cm, Emu
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

# 平台无关路径：优先环境变量，否则从脚本位置推导（本脚本位于 <skill_root>/scripts/docx_generator/）
PROJECT_ROOT = os.environ.get("LAWYERLETTER_SKILL_ROOT") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)


def load_config(config_path=None):
    """加载排版配置"""
    if config_path is None:
        config_path = os.path.join(PROJECT_ROOT, "config", "docx-template-config.json")
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"排版配置文件不存在: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def set_cell_font(run, font_name, font_size_pt, bold=False):
    """设置文字字体（包括中文字体）"""
    run.font.name = font_name
    run.font.size = Pt(font_size_pt)
    run.font.bold = bold
    # 设置中文字体
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = rPr.makeelement(qn("w:rFonts"), {})
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), font_name)


def validate_content(content):
    """
    生成前内容校验：扫描占位符、未确认项、空字段 [任务3新增]

    返回：
        (is_valid, issues)
    """
    issues = []
    import re

    # 检查所有文本字段中的占位符
    text_fields = {
        "title": content.get("title", ""),
        "recipient": content.get("recipient", ""),
        "entrustment": content.get("entrustment", ""),
        "transition": content.get("transition", ""),
        "closing": content.get("closing", ""),
        "signature": content.get("signature", ""),
        "date": content.get("date", ""),
    }

    # 占位符模式：{{...}}、[待补充]、XXX、待填、TODO、TBD、XX、某某
    placeholder_patterns = [
        (r'\{\{[^}]+\}\}', "模板占位符 {{...}}"),
        (r'\{[^}]+\}', "花括号占位符 {...}"),
        (r'\[待补充\]', "待补充标记"),
        (r'\[待填\]', "待填标记"),
        (r'XXX', "XXX占位符"),
        (r'TODO', "TODO标记"),
        (r'TBD', "TBD标记"),
        (r'XX公司', "主体占位符XX公司"),
        (r'某某', "某某占位符"),
        (r'待确认', "待确认标记"),
    ]

    for field_name, field_value in text_fields.items():
        if not field_value:
            if field_name in ["title", "recipient", "signature", "date"]:
                issues.append({
                    "severity": "致命",
                    "field": field_name,
                    "issue": f"必填字段为空: {field_name}",
                })
            continue

        for pattern, desc in placeholder_patterns:
            matches = re.findall(pattern, field_value)
            if matches:
                issues.append({
                    "severity": "致命",
                    "field": field_name,
                    "issue": f"发现{desc}: {matches[:3]}",
                })

    # 检查事实段落
    facts = content.get("facts", [])
    if not facts:
        issues.append({"severity": "严重", "field": "facts", "issue": "事实段落为空"})
    else:
        for i, fact in enumerate(facts):
            if not fact or not fact.strip():
                issues.append({"severity": "严重", "field": f"facts[{i}]", "issue": f"事实段落{i}为空"})
            for pattern, desc in placeholder_patterns:
                if re.search(pattern, fact):
                    issues.append({
                        "severity": "致命",
                        "field": f"facts[{i}]",
                        "issue": f"事实段落{i}发现{desc}",
                    })

    # 检查请求事项
    demands = content.get("demands", [])
    if not demands:
        issues.append({"severity": "严重", "field": "demands", "issue": "请求事项为空"})
    else:
        for i, demand in enumerate(demands):
            if not demand or not demand.strip():
                issues.append({"severity": "严重", "field": f"demands[{i}]", "issue": f"请求事项{i}为空"})
            for pattern, desc in placeholder_patterns:
                if re.search(pattern, demand):
                    issues.append({
                        "severity": "致命",
                        "field": f"demands[{i}]",
                        "issue": f"请求事项{i}发现{desc}",
                    })

    # 检查未确认金额标记
    all_text = " ".join([str(v) for v in text_fields.values()] + facts + demands)
    if "金额待确认" in all_text or "[金额待确认]" in all_text:
        issues.append({"severity": "致命", "field": "amount", "issue": "发现未确认金额标记"})

    is_valid = len([i for i in issues if i["severity"] == "致命"]) == 0
    return is_valid, issues


def check_amount_consistency(content, case_dir=None):
    """
    金额大小写一致性校验 [任务3新增]
    比对正文小写金额、中文大写金额与calculate.py输出结果

    返回：
        (is_consistent, issues)
    """
    import re
    issues = []

    # 从正文中提取所有金额
    all_text = []
    for fact in content.get("facts", []):
        all_text.append(fact)
    for demand in content.get("demands", []):
        all_text.append(demand)
    full_text = " ".join(all_text)

    # 提取小写金额（如 1,594,500.00 或 1594500.00）
    numeric_amounts = re.findall(r'[\d,]+\.\d{2}', full_text)

    # 提取大写金额（如 壹佰伍拾玖万...）
    # 匹配"大写："后的内容
    upper_patterns = re.findall(r'(?:大写[：:])\s*([零壹贰叁肆伍陆柒捌玖拾佰仟万亿兆元角分整]+)', full_text)

    # 如果有案件目录，加载计算结果进行比对
    calc_amount = None
    calc_upper = None
    if case_dir:
        amount_path = os.path.join(case_dir, "04_合同及债权分析", "amount_detail.json")
        if os.path.exists(amount_path):
            with open(amount_path, "r", encoding="utf-8") as f:
                amount_data = json.load(f)
            calc_amount = amount_data.get("total_amount", "")
            calc_upper = amount_data.get("total_amount_upper", "")

    # 比对小写金额与计算结果
    if calc_amount and numeric_amounts:
        calc_numeric = float(calc_amount)
        for num_str in numeric_amounts:
            try:
                num = float(num_str.replace(",", ""))
                if abs(num - calc_numeric) < 0.01 and calc_upper:
                    # 找到与计算总额匹配的小写金额，检查是否有对应大写
                    if calc_upper not in full_text:
                        issues.append({
                            "severity": "严重",
                            "issue": f"小写金额{num_str}与计算总额一致，但大写金额'{calc_upper}'未在正文中找到",
                        })
            except ValueError:
                continue

    # 检查大写金额格式
    for upper in upper_patterns:
        if len(upper) < 4:
            issues.append({
                "severity": "中等",
                "issue": f"大写金额过短，可能不完整: {upper}",
            })

    is_consistent = len([i for i in issues if i["severity"] == "严重"]) == 0
    return is_consistent, issues


def create_lawyer_letter(content, config, mode="draft", confirmation_token=None):
    """
    创建律师函DOCX

    参数：
        content: 律师函内容dict
        config: 排版配置dict
        mode: 生成模式 "draft"（草稿，含显著草稿标识）或 "final"（定稿，需confirmation_token）
        confirmation_token: 定稿模式所需的人工确认凭证/标记
    """
    # 定稿模式校验
    if mode == "final":
        if not confirmation_token:
            raise ValueError("定稿模式需要人工确认凭证（confirmation_token），未经确认不得生成定稿")
        content = dict(content)  # 不修改原始内容
        content["is_draft"] = False
        content["confirmation_token"] = confirmation_token
    else:
        content = dict(content)
        content["is_draft"] = True
    docx_config = config.get("docx_template", {})
    page = docx_config.get("page_setup", {})
    title_cfg = docx_config.get("title", {})
    body_cfg = docx_config.get("body", {})
    recipient_cfg = docx_config.get("recipient", {})
    signature_cfg = docx_config.get("signature", {})
    date_cfg = docx_config.get("date", {})

    doc = Document()

    # 页面设置
    section = doc.sections[0]
    section.page_width = Cm(page.get("page_width_cm", 21.0))
    section.page_height = Cm(page.get("page_height_cm", 29.7))
    section.top_margin = Cm(page.get("top_margin_cm", 2.54))
    section.bottom_margin = Cm(page.get("bottom_margin_cm", 2.54))
    section.left_margin = Cm(page.get("left_margin_cm", 3.17))
    section.right_margin = Cm(page.get("right_margin_cm", 3.17))

    # 添加页码
    add_page_number(doc)

    # 1. 标题
    title_text = content.get("title", "律师函")
    is_draft = content.get("is_draft", False)
    if is_draft:
        title_text += "（草稿·未经律师确认·不得对外发送）"
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if title_cfg.get("space_before_pt"):
        p_title.paragraph_format.space_before = Pt(title_cfg["space_before_pt"])
    if title_cfg.get("space_after_pt"):
        p_title.paragraph_format.space_after = Pt(title_cfg["space_after_pt"])
    run_title = p_title.add_run(title_text)
    set_cell_font(run_title, title_cfg.get("font_name", "黑体"),
                  title_cfg.get("font_size_pt", 22),
                  title_cfg.get("bold", True))

    # 2. 收函对象
    recipient = content.get("recipient", "")
    if recipient:
        p_recipient = doc.add_paragraph()
        p_recipient.alignment = WD_ALIGN_PARAGRAPH.LEFT
        run_recipient = p_recipient.add_run(recipient)
        set_cell_font(run_recipient, recipient_cfg.get("font_name", "宋体"),
                      recipient_cfg.get("font_size_pt", 12))

    # 3. 委托关系说明
    entrustment = content.get("entrustment", "")
    if entrustment:
        p_entrust = add_body_paragraph(doc, entrustment, body_cfg)

    # 4. 事实叙述
    facts = content.get("facts", [])
    for fact in facts:
        add_body_paragraph(doc, fact, body_cfg)

    # 5. 函告过渡
    transition = content.get("transition", "")
    if transition:
        add_body_paragraph(doc, transition, body_cfg)

    # 6. 请求事项
    demands = content.get("demands", [])
    for demand in demands:
        add_body_paragraph(doc, demand, body_cfg)

    # 7. 特此函告
    closing = content.get("closing", "特此函告")
    if closing:
        add_body_paragraph(doc, closing, body_cfg)

    # 8. 落款
    signature = content.get("signature", "")
    if signature:
        p_sig = doc.add_paragraph()
        p_sig.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p_sig.paragraph_format.space_before = Pt(12)
        run_sig = p_sig.add_run(signature)
        set_cell_font(run_sig, signature_cfg.get("font_name", "宋体"),
                      signature_cfg.get("font_size_pt", 12))

    # 9. 日期
    date_text = content.get("date", "")
    if date_text:
        p_date = doc.add_paragraph()
        p_date.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        run_date = p_date.add_run(date_text)
        set_cell_font(run_date, date_cfg.get("font_name", "宋体"),
                      date_cfg.get("font_size_pt", 12))

    return doc


def add_body_paragraph(doc, text, body_cfg):
    """添加正文段落"""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if body_cfg.get("line_spacing_pt"):
        p.paragraph_format.line_spacing = Pt(body_cfg["line_spacing_pt"])
    if body_cfg.get("first_line_indent_cm"):
        p.paragraph_format.first_line_indent = Cm(body_cfg["first_line_indent_cm"])
    run = p.add_run(text)
    set_cell_font(run, body_cfg.get("font_name", "宋体"),
                  body_cfg.get("font_size_pt", 12))
    return p


def add_page_number(doc):
    """添加页码到页脚"""
    section = doc.sections[0]
    footer = section.footer
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # 添加页码域
    run = p.add_run()
    fldChar1 = run._element.makeelement(qn("w:fldChar"), {})
    fldChar1.set(qn("w:fldCharType"), "begin")
    run._element.append(fldChar1)

    run2 = p.add_run()
    instrText = run2._element.makeelement(qn("w:instrText"), {})
    instrText.set(qn("xml:space"), "preserve")
    instrText.text = " PAGE "
    run2._element.append(instrText)

    run3 = p.add_run()
    fldChar2 = run3._element.makeelement(qn("w:fldChar"), {})
    fldChar2.set(qn("w:fldCharType"), "end")
    run3._element.append(fldChar2)

    set_cell_font(run, "宋体", 10)
    set_cell_font(run2, "宋体", 10)
    set_cell_font(run3, "宋体", 10)


def validate_docx(doc, config):
    """验证DOCX结构"""
    issues = []

    docx_config = config.get("docx_template", {})
    page = docx_config.get("page_setup", {})

    # 检查页面设置
    section = doc.sections[0]
    expected_width = Cm(page.get("page_width_cm", 21.0))
    expected_height = Cm(page.get("page_height_cm", 29.7))
    if abs(section.page_width - expected_width) > Emu(1000):
        issues.append(f"页面宽度不符: {section.page_width} vs {expected_width}")
    if abs(section.page_height - expected_height) > Emu(1000):
        issues.append(f"页面高度不符: {section.page_height} vs {expected_height}")

    # 检查段落数量
    paragraphs = [p for p in doc.paragraphs if p.text.strip()]
    if len(paragraphs) < 5:
        issues.append(f"段落数量过少: {len(paragraphs)}")

    # 检查标题
    title_para = paragraphs[0] if paragraphs else None
    if title_para:
        if title_para.alignment != WD_ALIGN_PARAGRAPH.CENTER:
            issues.append("标题未居中")

    # 检查落款（右对齐）
    has_right_aligned = False
    for p in doc.paragraphs:
        if p.text.strip() and p.alignment == WD_ALIGN_PARAGRAPH.RIGHT:
            has_right_aligned = True
            break
    if not has_right_aligned:
        issues.append("未找到右对齐的落款或日期")

    return issues


def main():
    parser = argparse.ArgumentParser(description="生成律师函DOCX")
    parser.add_argument("--content", required=True, help="律师函内容JSON文件路径")
    parser.add_argument("--output", required=True, help="输出DOCX文件路径")
    parser.add_argument("--config", default=None, help="排版配置JSON文件路径")
    parser.add_argument("--mode", choices=["draft", "final"], default="draft", help="生成模式：draft（草稿）或final（定稿，需确认凭证）")
    parser.add_argument("--confirmation-token", default=None, help="定稿模式所需的人工确认凭证")
    parser.add_argument("--case-dir", default=None, help="案件目录（用于金额一致性校验）")
    parser.add_argument("--skip-validation", action="store_true", help="跳过生成前校验（不推荐）")

    args = parser.parse_args()

    # 加载内容
    with open(args.content, "r", encoding="utf-8") as f:
        content = json.load(f)

    # 加载配置
    config = load_config(args.config)

    # 生成前校验：占位符与未确认项防漏检
    if not args.skip_validation:
        is_valid, validation_issues = validate_content(content)
        if not is_valid:
            fatal_issues = [i for i in validation_issues if i["severity"] == "致命"]
            print(json.dumps({
                "success": False,
                "error": "生成前校验未通过：发现占位符或未确认项",
                "fatal_issues": fatal_issues,
                "all_issues": validation_issues,
            }, ensure_ascii=False, indent=2))
            sys.exit(1)

        # 金额大小写一致性校验
        amount_consistent, amount_issues = check_amount_consistency(content, args.case_dir)
        if not amount_consistent:
            print(json.dumps({
                "success": False,
                "error": "金额大小写一致性校验未通过",
                "issues": amount_issues,
            }, ensure_ascii=False, indent=2))
            sys.exit(1)

    # 生成DOCX
    doc = create_lawyer_letter(content, config, mode=args.mode, confirmation_token=args.confirmation_token)

    # 验证
    issues = validate_docx(doc, config)

    # 保存
    os.makedirs(os.path.dirname(args.output) if os.path.dirname(args.output) else ".", exist_ok=True)
    doc.save(args.output)

    # 输出结果
    result = {
        "success": True,
        "output_path": args.output,
        "mode": args.mode,
        "paragraph_count": len([p for p in doc.paragraphs if p.text.strip()]),
        "validation_issues": issues,
        "is_draft": content.get("is_draft", True),
        "pre_generation_check": "passed" if not args.skip_validation else "skipped",
        "generated_at": datetime.now().isoformat(),
    }
    if args.mode == "final":
        result["confirmation_token"] = args.confirmation_token
        result["locked"] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))

    if issues:
        print(f"\n警告：发现 {len(issues)} 个验证问题", file=sys.stderr)
        for issue in issues:
            print(f"  - {issue}", file=sys.stderr)


if __name__ == "__main__":
    main()
