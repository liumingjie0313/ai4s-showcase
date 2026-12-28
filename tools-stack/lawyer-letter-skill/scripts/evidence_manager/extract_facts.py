#!/usr/bin/env python3
"""
事实提取与证据管理模块
建立结构化事实表，标注来源和证明程度，检测冲突。
支持从OCR产物提取事实时自动绑定原始证据文件名 [GR-009]。

用法：
    python3 extract_facts.py --material-index material_index.json --case-dir /path/to/case/ --facts-json facts.json
    python3 extract_facts.py --add --case-dir /path/to/case/ --content "事实内容" --source "文件名" --proof-level verified
    python3 extract_facts.py --add --case-dir /path/to/case/ --content "事实内容" --from-ocr-md "验收报告.md" --md-location "MD第3段" --proof-level verified
"""

import argparse
import json
import os
import sys
from datetime import datetime


# 证明程度定义
PROOF_LEVELS = {
    "verified": {
        "label": "有据可查",
        "tag_format": "[有据可查·{source}·{location}]",
        "can_write_to_letter": True,
    },
    "client_statement": {
        "label": "委托人陈述",
        "tag_format": "[委托人陈述·待印证]",
        "can_write_to_letter": False,
    },
    "opponent_statement": {
        "label": "对方陈述",
        "tag_format": "[对方陈述·{source}]",
        "can_write_to_letter": True,
    },
    "ai_inference": {
        "label": "AI推断",
        "tag_format": "[AI推断·依据{basis}]",
        "can_write_to_letter": False,
    },
    "unverified": {
        "label": "待核实",
        "tag_format": "[待核实·{reason}]",
        "can_write_to_letter": False,
    },
}


def create_fact(fact_id, content, date, subjects, source_file, page_location,
                evidence_content, proof_level, legal_significance,
                conflicting_evidence=None, needs_verification=False):
    """
    创建一条结构化事实

    参数：
        fact_id: 事实编号 (F001)
        content: 事实内容
        date: 发生时间
        subjects: 涉及主体列表
        source_file: 来源文件
        page_location: 页码或定位信息
        evidence_content: 对应证据内容
        proof_level: 证明程度 (verified/client_statement/opponent_statement/ai_inference/unverified)
        legal_significance: 对应法律意义
        conflicting_evidence: 是否存在相反证据
        needs_verification: 是否需要补充核实
    """
    proof_config = PROOF_LEVELS.get(proof_level, PROOF_LEVELS["unverified"])

    # 生成来源标记
    tag = ""
    if proof_level == "verified":
        tag = proof_config["tag_format"].format(source=source_file, location=page_location)
    elif proof_level == "opponent_statement":
        tag = proof_config["tag_format"].format(source=source_file)
    elif proof_level == "ai_inference":
        tag = proof_config["tag_format"].format(basis=source_file)
    elif proof_level == "unverified":
        tag = proof_config["tag_format"].format(reason=needs_verification if isinstance(needs_verification, str) else "材料不足")

    fact = {
        "id": fact_id,
        "content": content,
        "content_with_tag": f"{content} {tag}" if tag else content,
        "date": date,
        "subjects": subjects,
        "source_file": source_file,
        "page_location": page_location,
        "evidence_content": evidence_content,
        "proof_level": proof_level,
        "proof_level_label": proof_config["label"],
        "source_tag": tag,
        "can_write_to_letter": proof_config["can_write_to_letter"],
        "conflicting_evidence": conflicting_evidence or [],
        "needs_verification": needs_verification,
        "legal_significance": legal_significance,
        "created_at": datetime.now().isoformat(),
    }
    return fact


def detect_conflicts(facts):
    """检测事实冲突"""
    conflicts = []

    # 按日期和主体分组检查
    for i, fact1 in enumerate(facts):
        for j, fact2 in enumerate(facts):
            if i >= j:
                continue
            # 同一日期、同一主体、不同内容
            if (fact1.get("date") and fact1["date"] == fact2.get("date") and
                set(fact1.get("subjects", [])) & set(fact2.get("subjects", []))):
                if fact1["content"] != fact2["content"]:
                    conflict = {
                        "id": f"CF{len(conflicts)+1:03d}",
                        "fact1_id": fact1["id"],
                        "fact1_content": fact1["content"][:50],
                        "fact1_source": fact1["source_file"],
                        "fact2_id": fact2["id"],
                        "fact2_content": fact2["content"][:50],
                        "fact2_source": fact2["source_file"],
                        "description": f"事实{fact1['id']}与{fact2['id']}存在冲突",
                        "disclosed": False,
                        "resolution": "待律师确认",
                    }
                    conflicts.append(conflict)
                    # 标记事实有冲突
                    if not fact1.get("conflicting_evidence"):
                        fact1["conflicting_evidence"] = []
                    fact1["conflicting_evidence"].append(fact2["id"])
                    if not fact2.get("conflicting_evidence"):
                        fact2["conflicting_evidence"] = []
                    fact2["conflicting_evidence"].append(fact1["id"])

    return conflicts


def build_timeline(facts):
    """构建时间线"""
    dated_facts = [f for f in facts if f.get("date")]
    dated_facts.sort(key=lambda x: x["date"])
    return dated_facts


def generate_facts_report(facts, conflicts):
    """生成事实报告"""
    verified = [f for f in facts if f["proof_level"] == "verified"]
    client_stmt = [f for f in facts if f["proof_level"] == "client_statement"]
    opponent_stmt = [f for f in facts if f["proof_level"] == "opponent_statement"]
    ai_inf = [f for f in facts if f["proof_level"] == "ai_inference"]
    unverified = [f for f in facts if f["proof_level"] == "unverified"]

    report = {
        "summary": {
            "total_facts": len(facts),
            "verified": len(verified),
            "client_statement": len(client_stmt),
            "opponent_statement": len(opponent_stmt),
            "ai_inference": len(ai_inf),
            "unverified": len(unverified),
            "conflicts": len(conflicts),
        },
        "facts": facts,
        "conflicts": conflicts,
        "timeline": [f["id"] for f in build_timeline(facts)],
        "warning": "以下事实不可写入正式律师函：" if any(not f["can_write_to_letter"] for f in facts) else "",
        "non_writable_facts": [f["id"] for f in facts if not f["can_write_to_letter"]],
    }
    return report


def load_facts(case_dir):
    """加载已有事实表"""
    facts_path = os.path.join(case_dir, "03_事实时间线", "facts.json")
    if os.path.exists(facts_path):
        with open(facts_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def resolve_original_from_ocr(case_dir, md_filename):
    """
    从材料索引的ocr_mapping中解析OCR MD对应的原始文件名 [GR-009]

    确保从OCR产物提取的事实的source_file绑定原始证据文件，
    而非OCR生成的MD文件。

    参数：
        case_dir: 案件目录
        md_filename: OCR生成的MD文件名

    返回：
        原始证据文件名（如未找到映射，返回MD文件名并标记）
    """
    material_index_path = os.path.join(case_dir, "02_材料分类与索引", "material_index.json")
    if not os.path.exists(material_index_path):
        return md_filename, False

    with open(material_index_path, "r", encoding="utf-8") as f:
        material_index = json.load(f)

    ocr_mapping = material_index.get("ocr_mapping", {})
    md_to_original = ocr_mapping.get("md_to_original", {})

    # 精确匹配
    if md_filename in md_to_original:
        return md_to_original[md_filename], True

    # 模糊匹配（去除路径前缀）
    md_basename = os.path.basename(md_filename)
    if md_basename in md_to_original:
        return md_to_original[md_basename], True

    # 尝试从materials列表查找
    for material in material_index.get("materials", []):
        ocr_map = material.get("ocr_mapping", {})
        if ocr_map and ocr_map.get("md"):
            md_path = ocr_map["md"]
            if os.path.basename(md_path) == md_basename:
                return material["file_name"], True

    return md_filename, False


def save_facts(case_dir, facts_data):
    """保存事实表"""
    facts_path = os.path.join(case_dir, "03_事实时间线", "facts.json")
    os.makedirs(os.path.dirname(facts_path), exist_ok=True)
    with open(facts_path, "w", encoding="utf-8") as f:
        json.dump(facts_data, f, ensure_ascii=False, indent=2)
    return facts_path


def main():
    parser = argparse.ArgumentParser(description="事实提取与证据管理")
    parser.add_argument("--case-dir", required=True, help="案件目录路径")
    parser.add_argument("--add", action="store_true", help="添加单条事实")
    parser.add_argument("--content", help="事实内容")
    parser.add_argument("--date", help="发生时间")
    parser.add_argument("--subjects", nargs="*", default=[], help="涉及主体")
    parser.add_argument("--source-file", default="", help="来源文件（原始证据文件名）")
    parser.add_argument("--page-location", default="", help="页码或定位")
    parser.add_argument("--evidence-content", default="", help="对应证据内容")
    parser.add_argument("--proof-level", required=True,
                        choices=list(PROOF_LEVELS.keys()),
                        help="证明程度")
    parser.add_argument("--legal-significance", default="", help="法律意义")
    parser.add_argument("--needs-verification", default=False, help="需要补充核实")
    # OCR来源支持
    parser.add_argument("--from-ocr-md", default="", help="OCR生成的MD文件名（自动解析原始证据文件名）")
    parser.add_argument("--md-location", default="", help="MD定位索引（如'MD第3段·对应原文P2'）")

    args = parser.parse_args()

    # 加载已有事实
    existing = load_facts(args.case_dir)
    if existing:
        facts = existing.get("facts", [])
    else:
        facts = []

    # 添加新事实
    if args.add:
        # 确定来源文件和定位
        source_file = args.source_file
        page_location = args.page_location

        if args.from_ocr_md:
            # 从OCR MD解析原始证据文件名 [GR-009]
            resolved_name, found = resolve_original_from_ocr(args.case_dir, args.from_ocr_md)
            if not source_file:
                source_file = resolved_name
            # 如果有MD定位索引，附加到page_location
            if args.md_location:
                if page_location:
                    page_location = f"{page_location}·{args.md_location}"
                else:
                    page_location = args.md_location
            if not found:
                print(f"警告：未找到OCR MD '{args.from_ocr_md}'的原始文件映射，来源可能不准确", file=sys.stderr)

        fact_id = f"F{len(facts)+1:03d}"
        fact = create_fact(
            fact_id=fact_id,
            content=args.content,
            date=args.date,
            subjects=args.subjects,
            source_file=source_file,
            page_location=page_location,
            evidence_content=args.evidence_content,
            proof_level=args.proof_level,
            legal_significance=args.legal_significance,
            needs_verification=args.needs_verification,
        )
        facts.append(fact)
        print(f"已添加事实: {fact_id} - {args.content[:30]}...", file=sys.stderr)

    # 检测冲突
    conflicts = detect_conflicts(facts)

    # 生成报告
    report = generate_facts_report(facts, conflicts)

    # 保存
    save_path = save_facts(args.case_dir, report)

    # 输出
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n事实表已保存: {save_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
