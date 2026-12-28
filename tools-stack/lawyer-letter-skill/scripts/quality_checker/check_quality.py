#!/usr/bin/env python3
"""
质量审查模块
对生成的律师函进行结构化质量检查。

用法：
    python3 check_quality.py --letter-docx path/to/letter.docx --case-dir path/to/case/ --output quality_report.json
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime

from docx import Document


def check_facts(case_dir):
    """事实审查 [GR-009]"""
    issues = []
    facts_path = os.path.join(case_dir, "03_事实时间线", "facts.json")

    if not os.path.exists(facts_path):
        issues.append({"dimension": "facts", "severity": "严重", "issue": "事实表不存在"})
        return issues

    with open(facts_path, "r", encoding="utf-8") as f:
        facts_data = json.load(f)

    facts = facts_data.get("facts", [])

    for fact in facts:
        # 检查来源标记（支持source_file和source_tag两种字段）
        source_file = fact.get("source_file", "")
        source_tag = fact.get("source_tag", "")
        proof_level = fact.get("proof_level", "")

        # verified事实必须有source_file [GR-009强制底线]
        if proof_level == "verified" and not source_file:
            issues.append({
                "dimension": "facts",
                "severity": "致命",
                "issue": f"已验证事实缺少来源文件: {fact.get('content', '')[:30]}",
                "fact_id": fact.get("id", ""),
            })
        elif not source_file and not source_tag and proof_level != "ai_inference":
            issues.append({
                "dimension": "facts",
                "severity": "致命",
                "issue": f"事实无来源标记: {fact.get('content', '')[:30]}",
                "fact_id": fact.get("id", ""),
            })

        # 检查推断是否标注
        if proof_level == "ai_inference":
            content = fact.get("content", "")
            if "[AI推断" not in content and "推断" not in content:
                issues.append({
                    "dimension": "facts",
                    "severity": "致命",
                    "issue": f"推断事实未标注: {content[:30]}",
                    "fact_id": fact.get("id", ""),
                })

        # 检查待核实事实是否标注
        if proof_level == "unverified":
            content = fact.get("content", "")
            if "[待核实" not in content and "待核实" not in content:
                issues.append({
                    "dimension": "facts",
                    "severity": "致命",
                    "issue": f"待核实事实未标注: {content[:30]}",
                    "fact_id": fact.get("id", ""),
                })

    # 检查冲突
    conflicts = facts_data.get("conflicts", [])
    for conflict in conflicts:
        if not conflict.get("disclosed", False):
            issues.append({
                "dimension": "facts",
                "severity": "严重",
                "issue": f"证据冲突未披露: {conflict.get('description', '')}",
            })

    return issues


def check_amount(case_dir):
    """金额审查 [GR-006/LL-F-007]"""
    issues = []
    amount_path = os.path.join(case_dir, "04_合同及债权分析", "amount_detail.json")

    if not os.path.exists(amount_path):
        return issues  # 可能不涉及金额

    with open(amount_path, "r", encoding="utf-8") as f:
        amount_data = json.load(f)

    # 检查是否有Decimal计算标记
    if amount_data.get("calculation_engine") != "Python Decimal":
        issues.append({
            "dimension": "amount",
            "severity": "致命",
            "issue": "金额未经Python Decimal计算核验",
        })

    # 检查金额组成
    items = amount_data.get("items", [])
    if not items:
        issues.append({
            "dimension": "amount",
            "severity": "严重",
            "issue": "金额无组成明细",
        })

    # 检查大写金额
    total = amount_data.get("total_amount", "")
    upper = amount_data.get("total_amount_upper", "")
    if total and not upper:
        issues.append({
            "dimension": "amount",
            "severity": "严重",
            "issue": "缺少大写金额",
        })

    # 检查截止日
    if not amount_data.get("cutoff_date"):
        issues.append({
            "dimension": "amount",
            "severity": "严重",
            "issue": "缺少计算截止日",
        })

    return issues


def check_letter_content(letter_docx_path):
    """文书审查"""
    issues = []

    if not os.path.exists(letter_docx_path):
        issues.append({"dimension": "document", "severity": "致命", "issue": "律师函DOCX不存在"})
        return issues

    doc = Document(letter_docx_path)
    full_text = "\n".join([p.text for p in doc.paragraphs])

    # 检查页眉页脚中的占位符
    for section in doc.sections:
        for header_footer in [section.header, section.footer]:
            for p in header_footer.paragraphs:
                header_text = p.text
                if header_text:
                    header_placeholders = re.findall(r'\{\{[^}]+\}\}|\{[^}]+\}|\[待补充\]|XXX|TODO|TBD', header_text)
                    if header_placeholders:
                        issues.append({
                            "dimension": "document",
                            "severity": "致命",
                            "issue": f"页眉页脚发现占位符: {header_placeholders[:3]}",
                        })

    # 检查正文占位符（强化版）
    placeholder_patterns = [
        (r'\{\{[^}]+\}\}', "模板占位符{{...}}"),
        (r'\{[^}]+\}', "花括号占位符{...}"),
        (r'\[待补充\]', "待补充标记"),
        (r'\[待填\]', "待填标记"),
        (r'XXX', "XXX占位符"),
        (r'TODO', "TODO标记"),
        (r'TBD', "TBD标记"),
    ]
    for pattern, desc in placeholder_patterns:
        matches = re.findall(pattern, full_text)
        if matches:
            issues.append({
                "dimension": "document",
                "severity": "致命",
                "issue": f"发现{desc}: {matches[:5]}",
            })

    # 检查主体名称占位符
    if "XX" in full_text or "某某" in full_text:
        issues.append({
            "dimension": "document",
            "severity": "致命",
            "issue": "发现未替换的主体占位符（XX/某某）",
        })

    # 检查未确认金额标记
    if "金额待确认" in full_text or "[金额待确认]" in full_text:
        issues.append({
            "dimension": "document",
            "severity": "致命",
            "issue": "发现未确认金额标记",
        })

    # 检查请求事项
    has_demand = False
    for p in doc.paragraphs:
        text = p.text.strip()
        if any(kw in text for kw in ["应于", "应当", "请于", "要求"]):
            has_demand = True
            break
    if not has_demand:
        issues.append({
            "dimension": "document",
            "severity": "严重",
            "issue": "未找到明确的请求事项",
        })

    # 检查权利保留
    has_retention = False
    for p in doc.paragraphs:
        text = p.text.strip()
        if any(kw in text for kw in ["不构成", "不减损", "保留", "另行主张"]):
            has_retention = True
            break
    if not has_retention:
        issues.append({
            "dimension": "document",
            "severity": "严重",
            "issue": "未找到权利保留条款",
        })

    # 检查落款
    has_signature = False
    has_date = False
    for p in doc.paragraphs:
        text = p.text.strip()
        if text and p.alignment is not None:
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            if p.alignment == WD_ALIGN_PARAGRAPH.RIGHT:
                if "律" in text and "师" in text:
                    has_signature = True
                if "年" in text and "月" in text and "日" in text:
                    has_date = True
    if not has_signature:
        issues.append({"dimension": "document", "severity": "严重", "issue": "未找到律所落款"})
    if not has_date:
        issues.append({"dimension": "document", "severity": "严重", "issue": "未找到日期"})

    # 检查草稿标识
    if "草稿" in full_text:
        # 草稿模式，检查是否有完整标识
        if "未经律师确认" not in full_text and "不得对外发送" not in full_text:
            issues.append({
                "dimension": "document",
                "severity": "中等",
                "issue": "草稿标识不完整，建议标注'草稿·未经律师确认·不得对外发送'",
            })

    return issues


def check_amount_consistency(case_dir, letter_docx_path):
    """
    金额大小写与明细一致性校验 [任务3新增]
    自动比对正文小写金额、中文大写金额与calculate.py输出结果是否逐分一致
    """
    issues = []

    amount_path = os.path.join(case_dir, "04_合同及债权分析", "amount_detail.json")
    if not os.path.exists(amount_path):
        return issues  # 可能不涉及金额

    if not os.path.exists(letter_docx_path):
        return issues

    with open(amount_path, "r", encoding="utf-8") as f:
        amount_data = json.load(f)

    calc_total = amount_data.get("total_amount", "")
    calc_upper = amount_data.get("total_amount_upper", "")

    if not calc_total:
        return issues

    doc = Document(letter_docx_path)
    full_text = "\n".join([p.text for p in doc.paragraphs])

    # 从正文中提取小写金额
    import re
    numeric_amounts = re.findall(r'[\d,]+\.\d{2}', full_text)

    # 检查计算总额是否在正文中出现
    calc_numeric = calc_total.replace(",", "")
    found_in_text = False
    for num_str in numeric_amounts:
        try:
            num = float(num_str.replace(",", ""))
            if abs(num - float(calc_numeric)) < 0.01:
                found_in_text = True
                break
        except ValueError:
            continue

    if not found_in_text and numeric_amounts:
        issues.append({
            "dimension": "amount",
            "severity": "严重",
            "issue": f"计算总额{calc_total}未在正文小写金额中找到",
        })

    # 检查大写金额是否在正文中出现
    if calc_upper and calc_upper not in full_text:
        issues.append({
            "dimension": "amount",
            "severity": "严重",
            "issue": f"大写金额'{calc_upper}'未在正文中找到",
        })

    # 检查大写金额格式完整性
    if calc_upper:
        if "元" not in calc_upper:
            issues.append({
                "dimension": "amount",
                "severity": "严重",
                "issue": "大写金额缺少'元'字",
            })
        if not calc_upper.endswith("整") and not calc_upper.endswith("分"):
            issues.append({
                "dimension": "amount",
                "severity": "中等",
                "issue": "大写金额应以'整'或'分'结尾",
            })

    return issues


def check_docx_format(letter_docx_path, config_path=None):
    """DOCX格式审查 [LL-F-012]"""
    issues = []

    if not os.path.exists(letter_docx_path):
        return issues

    # 加载配置
    if config_path is None:
        project_root = os.environ.get("LAWYERLETTER_SKILL_ROOT") or os.path.abspath(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
        )
        config_path = os.path.join(project_root, "config", "docx-template-config.json")
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    docx_config = config.get("docx_template", {})
    page = docx_config.get("page_setup", {})

    doc = Document(letter_docx_path)
    section = doc.sections[0]

    # 检查页面大小
    from docx.shared import Cm
    expected_width = Cm(page.get("page_width_cm", 21.0))
    expected_height = Cm(page.get("page_height_cm", 29.7))
    if abs(section.page_width - expected_width) > Cm(0.1):
        issues.append({"dimension": "docx_format", "severity": "中等", "issue": "页面宽度不符"})
    if abs(section.page_height - expected_height) > Cm(0.1):
        issues.append({"dimension": "docx_format", "severity": "中等", "issue": "页面高度不符"})

    # 检查页边距
    expected_top = Cm(page.get("top_margin_cm", 2.54))
    expected_left = Cm(page.get("left_margin_cm", 3.17))
    if abs(section.top_margin - expected_top) > Cm(0.1):
        issues.append({"dimension": "docx_format", "severity": "中等", "issue": "上边距不符"})
    if abs(section.left_margin - expected_left) > Cm(0.1):
        issues.append({"dimension": "docx_format", "severity": "中等", "issue": "左边距不符"})

    # 检查标题
    paragraphs = [p for p in doc.paragraphs if p.text.strip()]
    if paragraphs:
        title_para = paragraphs[0]
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        if title_para.alignment != WD_ALIGN_PARAGRAPH.CENTER:
            issues.append({"dimension": "docx_format", "severity": "中等", "issue": "标题未居中"})

        # 检查标题字体
        for run in title_para.runs:
            if run.font.size:
                from docx.shared import Pt
                expected_size = Pt(docx_config.get("title", {}).get("font_size_pt", 22))
                if abs(run.font.size - expected_size) > Pt(0.5):
                    issues.append({"dimension": "docx_format", "severity": "低", "issue": "标题字号不符"})
            break

    return issues


def generate_report(case_dir, letter_docx_path, issues):
    """生成审查报告"""
    # 统计
    fatal = [i for i in issues if i.get("severity") == "致命"]
    serious = [i for i in issues if i.get("severity") == "严重"]
    medium = [i for i in issues if i.get("severity") == "中等"]
    low = [i for i in issues if i.get("severity") == "低"]

    passed = len(fatal) == 0

    report = {
        "review_info": {
            "case_dir": case_dir,
            "letter_docx": letter_docx_path,
            "review_time": datetime.now().isoformat(),
            "review_result": "通过" if passed else "不通过",
        },
        "summary": {
            "total_issues": len(issues),
            "fatal": len(fatal),
            "serious": len(serious),
            "medium": len(medium),
            "low": len(low),
        },
        "issues": issues,
        "fatal_issues": fatal,
        "serious_issues": serious,
        "conclusion": "审查通过，可提交律师确认" if passed else f"审查不通过，存在{len(fatal)}个致命问题，必须修复",
        "visual_check_note": "当前环境无LibreOffice/pandoc，无法进行PDF视觉检查。Mammoth转HTML仅辅助检查结构。",
    }

    return report


def main():
    parser = argparse.ArgumentParser(description="质量审查")
    parser.add_argument("--letter-docx", required=True, help="律师函DOCX路径")
    parser.add_argument("--case-dir", required=True, help="案件目录路径")
    parser.add_argument("--output", default=None, help="审查报告输出路径")

    args = parser.parse_args()

    # 执行各项检查
    issues = []
    issues.extend(check_facts(args.case_dir))
    issues.extend(check_amount(args.case_dir))
    issues.extend(check_letter_content(args.letter_docx))
    issues.extend(check_amount_consistency(args.case_dir, args.letter_docx))
    issues.extend(check_docx_format(args.letter_docx))

    # 生成报告
    report = generate_report(args.case_dir, args.letter_docx, issues)

    # 输出
    output = json.dumps(report, ensure_ascii=False, indent=2)
    print(output)

    if args.output:
        os.makedirs(os.path.dirname(args.output) if os.path.dirname(args.output) else ".", exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(output)

    # 退出码
    sys.exit(0 if report["review_info"]["review_result"] == "通过" else 1)


if __name__ == "__main__":
    main()
