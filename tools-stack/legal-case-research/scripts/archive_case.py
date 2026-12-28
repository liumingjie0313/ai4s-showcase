#!/usr/bin/env python3
"""案件归档。

用法：
    python3 archive_case.py --case "案件路径" --base "知识库路径"

将案件精简成果归档至长期案例知识库。
执行去重、编号生成、全文复制、索引更新。
"""

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import setup_logger, load_json, save_json, now_iso
from generate_case_id import get_next_id
from deduplicate import check_duplicate
from update_index import update_index

logger = setup_logger("archive_case")


def archive_case(case_path: str, base: str) -> dict:
    """归档案件，返回归档结果。"""
    case_path = Path(case_path).resolve()
    base_path = Path(base).resolve()

    state_path = case_path / "00_案件状态.json"
    if not state_path.exists():
        raise FileNotFoundError(f"状态文件不存在: {state_path}")

    state = load_json(state_path)

    # 检查归档审批
    archive_status = state.get("归档审批状态", {})
    if archive_status.get("状态") != "已批准":
        raise ValueError("归档审批未通过，无法归档。请先获得用户归档批准。")

    # 准备归档目录
    archive_prep = case_path / "08_归档准备"
    archive_prep.mkdir(exist_ok=True)

    # 获取用户选择的案例
    candidates = state.get("候选案例", [])
    selected = state.get("用户选择案例", [])
    selected_cases = [c for c in candidates if c.get("案例编号", "") in selected]

    if not selected_cases:
        logger.warning("没有已选择的案例，仅归档案件摘要。")

    archived_cases = []
    skipped_duplicates = []

    for case in selected_cases:
        case_number = case.get("案号", "")
        case_name = case.get("案名", "")

        # 构建案例记录
        record = {
            "案名": case_name,
            "法院": case.get("法院", ""),
            "案号": case_number,
            "日期": case.get("裁判日期", ""),
            "领域": _determine_domain(case),
            "争议焦点": case.get("争议焦点", "").split("；") if case.get("争议焦点") else [],
            "关键词": [],
            "裁判规则": case.get("裁判观点", ""),
            "参考价值": case.get("参考价值类型", ""),
            "原文位置": "",
            "来源链接": case.get("来源链接", case.get("原始来源", "")),
            "文件路径": "",
            "核验状态": case.get("真实性核验状态", "待核验"),
            "关联案件": [state.get("案件名称", "")],
            "法院观点概括": case.get("裁判观点", ""),
            "基本事实": case.get("基本事实", ""),
            "入库时间": now_iso(),
        }

        # 去重检查
        dup_result = check_duplicate(record, str(base_path))
        if dup_result["是否重复"]:
            logger.info(f"案例已存在，跳过: {case_name} (已有编号: {dup_result['重复记录'][0]['已有编号']})")
            skipped_duplicates.append({
                "案名": case_name,
                "已有编号": dup_result["重复记录"][0]["已有编号"],
            })
            continue

        # 生成编号
        domain = record["领域"]
        case_id = get_next_id(domain, str(base_path))
        record["案例编号"] = case_id

        # 复制全文
        fulltext_dir = case_path / "05_确认案例全文"
        domain_dir = base_path / domain
        domain_dir.mkdir(parents=True, exist_ok=True)

        copied_files = []
        if fulltext_dir.exists():
            for ft_file in fulltext_dir.iterdir():
                if case_number in ft_file.name or case_name in ft_file.name:
                    dest = domain_dir / f"{case_id}_{ft_file.name}"
                    shutil.copy2(str(ft_file), str(dest))
                    copied_files.append(str(dest))
                    logger.info(f"复制全文: {ft_file.name} → {dest}")

        record["文件路径"] = ";".join(copied_files) if copied_files else ""

        # 保存案例记录 JSON
        record_path = domain_dir / f"{case_id}_案例记录.json"
        save_json(record_path, record)

        # 更新索引
        update_index(str(base_path), str(record_path))

        archived_cases.append({
            "案例编号": case_id,
            "案名": case_name,
            "领域": domain,
        })

    # 保存归档清单
    archive_list = {
        "案件名称": state.get("案件名称", ""),
        "归档时间": now_iso(),
        "已归档案例": archived_cases,
        "跳过重复": skipped_duplicates,
    }
    archive_list_path = archive_prep / "归档清单.json"
    save_json(archive_list_path, archive_list)

    # 更新状态文件
    state["归档审批状态"]["状态"] = "已归档"
    state["归档审批状态"]["归档路径"] = str(base_path)
    state["归档审批状态"]["案例编号列表"] = [c["案例编号"] for c in archived_cases]
    state["当前阶段"] = "archived"
    state["更新时间"] = now_iso()
    state["当前未完成事项"] = []
    state["下一步任务"] = "案件已归档"
    save_json(state_path, state)

    logger.info(f"归档完成: 归档 {len(archived_cases)} 个案例, 跳过 {len(skipped_duplicates)} 个重复")
    return archive_list


def _determine_domain(case: dict) -> str:
    """根据案例信息判断领域。"""
    # 简单关键词匹配，实际应由 Agent 判断
    text = " ".join([
        case.get("案名", ""),
        case.get("争议焦点", ""),
        case.get("裁判观点", ""),
        case.get("基本事实", ""),
    ])

    domain_keywords = {
        "公司法": ["股东", "公司", "股权", "出资", "董事", "分红", "清算", "人格否认"],
        "合同法": ["合同", "违约", "解除", "效力", "履行", "定金", "违约金"],
        "金融商事": ["金融", "借款", "担保", "抵押", "质押", "保险", "票据", "证券"],
        "侵权法": ["侵权", "损害赔偿", "过错", "责任", "赔偿"],
        "民事诉讼": ["诉讼", "管辖", "证据", "程序", "执行", "再审"],
    }

    for domain, keywords in domain_keywords.items():
        if any(kw in text for kw in keywords):
            return domain

    return "其他"


def main():
    parser = argparse.ArgumentParser(description="案件归档")
    parser.add_argument("--case", required=True, help="案件工作区路径")
    parser.add_argument("--base", required=True, help="知识库根路径")
    args = parser.parse_args()

    try:
        result = archive_case(args.case, args.base)
        print(f"\n归档完成:")
        print(f"  案件名称: {result['案件名称']}")
        print(f"  归档时间: {result['归档时间']}")
        print(f"  已归档案例: {len(result['已归档案例'])} 个")
        for c in result["已归档案例"]:
            print(f"    - {c['案例编号']}: {c['案名']} ({c['领域']})")
        if result["跳过重复"]:
            print(f"  跳过重复: {len(result['跳过重复'])} 个")
    except Exception as e:
        logger.error(f"归档失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
