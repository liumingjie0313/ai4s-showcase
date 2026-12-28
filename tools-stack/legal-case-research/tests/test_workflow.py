#!/usr/bin/env python3
"""完整工作流测试脚本。

使用虚构测试材料模拟完整流程，测试：
- 案件工作区初始化
- 状态文件创建与更新
- Schema 校验
- 案例编号生成
- 案例去重
- Word 报告生成
- 文件完整性检查
- 审批拦截机制
"""

import sys
import json
import shutil
import tempfile
from pathlib import Path

# 将脚本目录加入路径
SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from common import (
    setup_logger, save_json, load_json, now_iso,
    validate_with_schema, SYSTEM_VERSION
)

logger = setup_logger("test_workflow")

# 测试结果追踪
results = []


def record(name, passed, detail=""):
    results.append({"测试": name, "通过": passed, "详情": detail})
    mark = "✓" if passed else "✗"
    logger.info(f"{mark} {name}: {detail}")


def test_init_case():
    """测试 1：案件工作区初始化"""
    from init_case import init_case
    case_path = init_case("测试案件_股东出资纠纷", str(TEST_BASE))
    record("案件工作区初始化", case_path.exists())
    # 验证子目录
    for subdir in ["01_原始案情材料", "02_案情分析", "03_检索方案",
                   "04_候选案例", "05_确认案例全文", "06_裁判原文摘录",
                   "07_最终检索报告", "08_归档准备"]:
        record(f"目录 {subdir} 存在", (case_path / subdir).exists())
    # 验证状态文件
    state_path = case_path / "00_案件状态.json"
    record("状态文件存在", state_path.exists())
    return case_path


def test_schema_validation(case_path):
    """测试 2：Schema 校验"""
    state_path = case_path / "00_案件状态.json"
    state = load_json(state_path)
    valid, error = validate_with_schema(state, "case_state")
    record("状态文件 Schema 校验", valid, error)


def test_state_update(case_path):
    """测试 3：状态更新"""
    from update_state import update_stage
    state_path = case_path / "00_案件状态.json"
    state = load_json(state_path)
    state = update_stage(state, "materials_read")
    state["更新时间"] = now_iso()
    save_json(state_path, state)
    state2 = load_json(state_path)
    record("状态阶段更新", state2["当前阶段"] == "materials_read",
           f"阶段={state2['当前阶段']}")


def test_material_copy(case_path):
    """测试 4：材料复制"""
    materials_src = Path(__file__).resolve().parent / "test_materials"
    materials_dst = case_path / "01_原始案情材料"
    for f in materials_src.iterdir():
        if f.is_file():
            shutil.copy2(str(f), str(materials_dst / f.name))
    material_count = len([f for f in materials_dst.iterdir() if f.is_file()])
    record("材料复制", material_count == 2, f"{material_count} 个文件")


def test_case_id_generation():
    """测试 5：案例编号生成"""
    from generate_case_id import get_next_id
    # 第一次生成
    id1 = get_next_id("公司法", str(KB_BASE))
    # 模拟入库：创建案例文件
    domain_dir = KB_BASE / "公司法"
    domain_dir.mkdir(parents=True, exist_ok=True)
    (domain_dir / f"{id1}_案例记录.json").write_text("{}", encoding="utf-8")
    # 第二次生成（应递增）
    id2 = get_next_id("公司法", str(KB_BASE))
    record("案例编号生成", id1 == "公司法-C001" and id2 == "公司法-C002",
           f"{id1}, {id2}")


def test_deduplicate():
    """测试 6：案例去重"""
    from deduplicate import check_duplicate
    # 创建一个模拟已入库案例
    domain_dir = KB_BASE / "公司法"
    domain_dir.mkdir(parents=True, exist_ok=True)

    # 创建索引文件
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["案例编号", "案名", "法院", "案号", "日期", "领域"])
    ws.append(["公司法-C001", "测试案", "XX法院", "(2023)XX民初XX号", "2023-06-01", "公司法"])
    wb.save(str(domain_dir / "公司法_案例索引.xlsx"))
    wb.close()

    # 检查重复
    test_record = {
        "案名": "测试案",
        "法院": "XX法院",
        "案号": "(2023)XX民初XX号",
        "日期": "2023-06-01",
        "领域": "公司法",
    }
    result = check_duplicate(test_record, str(KB_BASE))
    record("案例去重-检测重复", result["是否重复"], f"匹配: {result['重复记录']}")

    # 检查非重复
    test_record2 = {
        "案名": "新案例",
        "法院": "YY法院",
        "案号": "(2024)YY民初YY号",
        "日期": "2024-01-01",
        "领域": "公司法",
    }
    result2 = check_duplicate(test_record2, str(KB_BASE))
    record("案例去重-非重复", not result2["是否重复"])


def test_word_report(case_path):
    """测试 7：Word 报告生成"""
    from generate_report import generate_report
    output = case_path / "07_最终检索报告" / "2026-11-26_测试案件_股东出资纠纷_类案检索报告_V1.docx"
    result = generate_report(str(case_path), str(output), 1)
    record("Word 报告生成", result.exists() and result.stat().st_size > 10000,
           f"大小={result.stat().st_size if result.exists() else 0}")


def test_integrity_check(case_path):
    """测试 8：文件完整性检查"""
    from check_integrity import check_integrity
    report = check_integrity(str(case_path))
    record("文件完整性检查", report["整体状态"] in ["通过", "有问题"],
           f"状态={report['整体状态']}")


def test_approval_blocking(case_path):
    """测试 9：审批拦截"""
    # 测试未经审批的归档应被拦截
    from archive_case import archive_case
    try:
        archive_case(str(case_path), str(KB_BASE))
        record("归档审批拦截", False, "未经审批即归档，未拦截")
    except ValueError as e:
        record("归档审批拦截", "归档审批未通过" in str(e), f"正确拦截: {e}")


def test_state_continuity(case_path):
    """测试 10：状态续接"""
    # 模拟中断后恢复
    state_path = case_path / "00_案件状态.json"
    state = load_json(state_path)
    original_stage = state["当前阶段"]

    # 模拟重新加载
    state_loaded = load_json(state_path)
    record("状态续接", state_loaded["当前阶段"] == original_stage,
           f"阶段={state_loaded['当前阶段']}")


def main():
    global TEST_BASE, KB_BASE

    logger.info("=" * 60)
    logger.info("开始完整工作流测试")
    logger.info("=" * 60)

    # 创建临时测试目录
    TEST_BASE = Path(tempfile.mkdtemp(prefix="legal_test_"))
    KB_BASE = Path(tempfile.mkdtemp(prefix="legal_kb_"))
    logger.info(f"测试目录: {TEST_BASE}")
    logger.info(f"知识库目录: {KB_BASE}")

    try:
        case_path = test_init_case()
        test_schema_validation(case_path)
        test_state_update(case_path)
        test_material_copy(case_path)
        test_case_id_generation()
        test_deduplicate()
        test_word_report(case_path)
        test_integrity_check(case_path)
        test_approval_blocking(case_path)
        test_state_continuity(case_path)

        # 输出汇总
        logger.info("=" * 60)
        logger.info("测试汇总")
        logger.info("=" * 60)
        passed = sum(1 for r in results if r["通过"])
        failed = sum(1 for r in results if not r["通过"])
        total = len(results)

        print(f"\n{'='*60}")
        print(f"测试结果汇总")
        print(f"{'='*60}")
        for r in results:
            mark = "✓" if r["通过"] else "✗"
            print(f"  {mark} {r['测试']}: {r['详情']}")
        print(f"{'='*60}")
        print(f"  通过: {passed}/{total}")
        print(f"  失败: {failed}/{total}")
        print(f"{'='*60}")

        if failed > 0:
            sys.exit(1)

    finally:
        # 清理
        shutil.rmtree(TEST_BASE, ignore_errors=True)
        shutil.rmtree(KB_BASE, ignore_errors=True)
        logger.info("测试目录已清理")


if __name__ == "__main__":
    main()
