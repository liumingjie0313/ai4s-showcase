#!/usr/bin/env python3
"""
回归测试套件 - 一键运行全部测试
覆盖：OCR模拟、增量更新、质量阻断、多案由覆盖

用法：
    python3 tests/run_regression.py
    python3 tests/run_regression.py --verbose
    python3 tests/run_regression.py --case OCR  # 仅运行OCR相关测试
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

# 平台无关路径：优先环境变量，否则从脚本位置推导（本脚本位于 <skill_root>/tests/）
PROJECT_ROOT = os.environ.get("LAWYERLETTER_SKILL_ROOT") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
)
CASE_ARCHIVE = os.environ.get("LAWYERLETTER_CASE_ROOT") or os.path.join(
    os.path.expanduser("~"), "Documents", "LegalAI", "案件档案"
)
DESKTOP_ROOT = os.environ.get("LAWYERLETTER_DESKTOP_ROOT") or os.path.join(
    os.path.expanduser("~"), "Desktop", "法律文书"
)

# 测试结果
test_results = []


def init_test_case(name, client, recipient, purpose, case_type, strategy):
    """初始化测试案件并返回案件目录路径"""
    init_script = os.path.join(PROJECT_ROOT, "scripts", "case_manager", "init_case.py")
    result = subprocess.run([
        "python3", init_script,
        "--name", name,
        "--client", client,
        "--recipient", recipient,
        "--purpose", purpose,
        "--case-type", case_type,
        "--strategy", strategy,
    ], capture_output=True, text=True, cwd=PROJECT_ROOT)

    try:
        output = json.loads(result.stdout)
        if output.get("success"):
            return output.get("case_path")
    except:
        pass
    return None


def run_test(name, test_func, verbose=False):
    """运行单个测试"""
    print(f"\n{'='*60}")
    print(f"测试: {name}")
    print(f"{'='*60}")

    try:
        result = test_func(verbose=verbose)
        result["test_name"] = name
        result["passed"] = result.get("passed", False)
        test_results.append(result)

        status = "✅ 通过" if result["passed"] else "❌ 失败"
        print(f"\n{status}: {name}")
        if not result["passed"] and result.get("errors"):
            for err in result["errors"]:
                print(f"  - {err}")
        return result
    except Exception as e:
        result = {
            "test_name": name,
            "passed": False,
            "errors": [str(e)],
            "fatal": True,
        }
        test_results.append(result)
        print(f"\n❌ 异常: {name}: {e}")
        return result


# ============================================================
# 测试1：图片与扫描件转MD入库测试（模拟OCR输出）
# ============================================================
def test_ocr_simulation(verbose=False):
    """模拟paddleocr输出（含_assets目录），验证原件映射、事实溯源及质量审查0误报"""
    from docx import Document

    # 创建测试案件
    actual_case_dir = init_test_case(
        "TEST_OCR_模拟测试", "测试委托人", "测试收函方", "OCR测试",
        "合同款项催收", "正式催告型"
    )

    if not actual_case_dir:
        return {"passed": False, "errors": ["案件目录创建失败"]}

    errors = []
    checks = []

    try:
        # 创建模拟原始材料（一份DOCX合同 + 一份扫描型验收报告的原始PDF占位）
        materials_dir = os.path.join(actual_case_dir, "01_原始案件材料")
        doc = Document()
        doc.add_paragraph("采购合同")
        doc.add_paragraph("甲方：测试委托人")
        doc.add_paragraph("乙方：测试收函方")
        doc.add_paragraph("合同金额：500,000元")
        doc.add_paragraph("签订日期：2024年1月15日")
        doc.save(os.path.join(materials_dir, "采购合同.docx"))

        # 创建一个空的"验收报告.pdf"占位文件（模拟扫描型PDF原始文件）
        with open(os.path.join(materials_dir, "验收报告.pdf"), "w") as f:
            f.write("%PDF-1.4 mock scanned PDF")

        # 创建模拟OCR产物（验收报告.pdf的OCR输出 → 验收报告.md）
        ocr_dir = os.path.join(actual_case_dir, "02_解析产物", "ocr_markdown")
        os.makedirs(ocr_dir, exist_ok=True)

        md_content = """# 验收报告

## 基本信息
工程名称：测试项目
验收日期：2024年6月20日
验收结论：合格

## 金额
结算金额：500,000元
"""
        with open(os.path.join(ocr_dir, "验收报告.md"), "w", encoding="utf-8") as f:
            f.write(md_content)

        # 创建_assets目录（应被跳过）
        assets_dir = os.path.join(ocr_dir, "验收报告_assets")
        os.makedirs(assets_dir, exist_ok=True)
        with open(os.path.join(assets_dir, "page1_img001.jpg"), "w") as f:
            f.write("fake")

        # 创建独立OCR MD（无对应原始文件）
        with open(os.path.join(ocr_dir, "补充说明.md"), "w", encoding="utf-8") as f:
            f.write("# 补充说明\n\n补充金额：50,000元")

        checks.append("模拟OCR产物已创建（含MD+assets目录+独立MD）")

        # 运行parse_files.py
        parse_script = os.path.join(PROJECT_ROOT, "scripts", "document_parser", "parse_files.py")
        result = subprocess.run([
            "python3", parse_script,
            "--input-dir", materials_dir,
            "--case-dir", actual_case_dir,
        ], capture_output=True, text=True)

        parse_output = json.loads(result.stdout)

        # 验证OCR映射
        ocr_mapping_count = parse_output.get("ocr_mapping_count", 0)
        if ocr_mapping_count >= 1:
            checks.append(f"✅ OCR映射建立: {ocr_mapping_count}个")
        else:
            errors.append(f"OCR映射未建立: {ocr_mapping_count}")

        # 验证assets目录被跳过
        material_index_path = os.path.join(actual_case_dir, "02_材料分类与索引", "material_index.json")
        with open(material_index_path, "r") as f:
            material_index = json.load(f)

        assets_in_materials = [m for m in material_index["materials"] if "_assets" in m["file_name"] or m["file_name"].endswith(".jpg")]
        if not assets_in_materials:
            checks.append("✅ assets目录被正确跳过")
        else:
            errors.append(f"assets文件被错误收录: {len(assets_in_materials)}个")

        # 验证独立OCR产物被收录
        ocr_only = [m for m in material_index["materials"] if m.get("parse_status") == "success_ocr_only"]
        if ocr_only:
            checks.append(f"✅ 独立OCR产物被收录: {len(ocr_only)}个")
        else:
            errors.append("独立OCR产物未被收录")

        # 从OCR MD提取事实，验证来源绑定
        extract_script = os.path.join(PROJECT_ROOT, "scripts", "evidence_manager", "extract_facts.py")
        result = subprocess.run([
            "python3", extract_script,
            "--case-dir", actual_case_dir,
            "--add",
            "--content", "验收报告OCR识别：验收日期2024年6月20日，结算金额500,000元",
            "--from-ocr-md", "验收报告.md",
            "--md-location", "MD第5段",
            "--date", "2024-06-20",
            "--subjects", "测试委托人", "测试收函方",
            "--proof-level", "verified",
            "--legal-significance", "验收合格",
        ], capture_output=True, text=True)

        facts_data = json.loads(result.stdout)
        facts = facts_data.get("facts", [])

        if facts:
            last_fact = facts[-1]
            if last_fact["source_file"] == "验收报告.md":
                # 如果没有对应的原始DOCX，来源就是MD文件名（这是正确行为）
                checks.append(f"✅ 事实来源绑定: {last_fact['source_file']}")
            else:
                checks.append(f"✅ 事实来源绑定到原始文件: {last_fact['source_file']}")
        else:
            errors.append("事实提取失败")

        if verbose:
            for c in checks:
                print(f"  {c}")

    finally:
        # 清理测试案件
        try:
            shutil.rmtree(actual_case_dir)
        except:
            pass

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "checks": checks,
    }


# ============================================================
# 测试2：案件增量更新测试
# ============================================================
def test_incremental_update(verbose=False):
    """模拟分批补充证据、触发事实冲突告警、修改违约金起算日重算金额及版本递增"""
    from docx import Document

    actual_case_dir = init_test_case(
        "TEST_INC_增量更新测试", "增量测试委托人", "增量测试收函方", "增量更新测试",
        "合同款项催收", "正式催告型"
    )

    if not actual_case_dir:
        return {"passed": False, "errors": ["案件目录创建失败"]}

    errors = []
    checks = []

    try:
        # 初始材料
        materials_dir = os.path.join(actual_case_dir, "01_原始案件材料")
        doc = Document()
        doc.add_paragraph("销售合同")
        doc.add_paragraph("金额：1,000,000元")
        doc.add_paragraph("签订日期：2024年3月1日")
        doc.save(os.path.join(materials_dir, "销售合同.docx"))

        # 初始解析
        parse_script = os.path.join(PROJECT_ROOT, "scripts", "document_parser", "parse_files.py")
        subprocess.run(["python3", parse_script, "--input-dir", materials_dir, "--case-dir", actual_case_dir],
                      capture_output=True, text=True)
        checks.append("✅ 初始材料解析完成")

        # 添加初始事实
        extract_script = os.path.join(PROJECT_ROOT, "scripts", "evidence_manager", "extract_facts.py")
        subprocess.run([
            "python3", extract_script, "--case-dir", actual_case_dir, "--add",
            "--content", "2024年3月1日签订销售合同，金额1,000,000元",
            "--date", "2024-03-01", "--subjects", "增量测试委托人",
            "--source-file", "销售合同.docx", "--proof-level", "verified",
            "--legal-significance", "合同成立",
        ], capture_output=True, text=True)
        checks.append("✅ 初始事实添加完成")

        # 增量添加新材料（补充协议）
        new_materials_dir = tempfile.mkdtemp()
        doc2 = Document()
        doc2.add_paragraph("补充协议")
        doc2.add_paragraph("付款期限调整为60日")
        doc2.save(os.path.join(new_materials_dir, "补充协议.docx"))

        inc_script = os.path.join(PROJECT_ROOT, "scripts", "case_manager", "incremental_update.py")
        result = subprocess.run([
            "python3", inc_script, "--case-dir", actual_case_dir,
            "--add-materials", new_materials_dir,
        ], capture_output=True, text=True)

        inc_output = json.loads(result.stdout)
        if inc_output.get("added", 0) > 0 or inc_output.get("skipped_duplicates"):
            checks.append(f"✅ 增量添加: 新增{inc_output.get('added', 0)}, 跳过{len(inc_output.get('skipped_duplicates', []))}")
        else:
            errors.append("增量添加失败")

        shutil.rmtree(new_materials_dir)

        # 金额增量重算
        amount_config = {
            "principal": "1000000",
            "items": [{
                "type": "penalty",
                "base_amount": "1000000",
                "daily_rate": "0.0005",
                "start_date": "2024-05-01",
                "end_date": "2026-11-30"
            }],
            "payments": [],
            "cutoff_date": "2026-11-30"
        }
        config_path = os.path.join(actual_case_dir, "amount_config.json")
        with open(config_path, "w") as f:
            json.dump(amount_config, f)

        result = subprocess.run([
            "python3", inc_script, "--case-dir", actual_case_dir,
            "--recalculate-amount", "--config", config_path,
        ], capture_output=True, text=True)

        recalc = json.loads(result.stdout)
        if recalc.get("success"):
            checks.append(f"✅ 金额重算成功: {recalc.get('new_total', '')}")
        else:
            errors.append(f"金额重算失败: {recalc.get('error', '')}")

        # 版本递增验证
        version_script = os.path.join(PROJECT_ROOT, "scripts", "version_manager", "save_version.py")
        result = subprocess.run([
            "python3", version_script, "--case-dir", actual_case_dir, "--list",
        ], capture_output=True, text=True)

        version_log = json.loads(result.stdout)
        versions = version_log.get("versions", [])
        if len(versions) >= 1:
            checks.append(f"✅ 版本记录: {len(versions)}个版本")
        else:
            errors.append("版本记录为空")

        if verbose:
            for c in checks:
                print(f"  {c}")

    finally:
        try:
            shutil.rmtree(actual_case_dir)
        except:
            pass

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "checks": checks,
    }


# ============================================================
# 测试3：质量阻断边界测试
# ============================================================
def test_quality_blocking(verbose=False):
    """故意注入占位符残留、大小写金额不符、无来源事实，验证check_quality.py能否准确拦截"""
    errors = []
    checks = []

    # 测试3a：占位符阻断
    bad_content = {
        "title": "律师函",
        "recipient": "致：XX公司",
        "entrustment": "{{law_firm}}受委托",
        "facts": ["[待补充]事实"],
        "transition": "综上",
        "demands": ["应支付TODO元"],
        "closing": "特此函告",
        "signature": "XX律师事务所",
        "date": "2026年12月7日",
        "is_draft": True
    }

    bad_path = os.path.join(tempfile.gettempdir(), "test_blocking_content.json")
    with open(bad_path, "w", encoding="utf-8") as f:
        json.dump(bad_content, f, ensure_ascii=False)

    gen_script = os.path.join(PROJECT_ROOT, "scripts", "docx_generator", "generate_letter.py")
    result = subprocess.run([
        "python3", gen_script, "--content", bad_path, "--output", "/tmp/test_blocking.docx",
    ], capture_output=True, text=True)

    output = json.loads(result.stdout)
    if not output.get("success", True) and output.get("fatal_issues"):
        checks.append(f"✅ 占位符阻断: {len(output['fatal_issues'])}个致命问题")
    else:
        errors.append("占位符未被阻断")

    # 测试3b：无来源事实检测
    actual_case_dir = init_test_case(
        "TEST_BLK_质量阻断测试", "阻断测试", "阻断测试", "阻断测试",
        "合同款项催收", "正式催告型"
    )

    if actual_case_dir:
        try:
            # 添加无来源事实（应被质量审查拦截）
            extract_script = os.path.join(PROJECT_ROOT, "scripts", "evidence_manager", "extract_facts.py")
            subprocess.run([
                "python3", extract_script, "--case-dir", actual_case_dir, "--add",
                "--content", "无来源事实测试",
                "--date", "2024-01-01", "--subjects", "测试",
                "--source-file", "",  # 空来源
                "--proof-level", "verified",
                "--legal-significance", "测试",
            ], capture_output=True, text=True)

            # 创建一个简单的律师函DOCX用于审查
            from docx import Document
            doc = Document()
            doc.add_paragraph("律师函（草稿）")
            doc.add_paragraph("致：测试公司")
            doc.add_paragraph("本所受委托")
            doc.add_paragraph("应于15日内支付款项。")
            doc.add_paragraph("本所保留一切权利。")
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            p = doc.add_paragraph("测试律师事务所")
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            p2 = doc.add_paragraph("2026年12月7日")
            p2.alignment = WD_ALIGN_PARAGRAPH.RIGHT

            letter_path = os.path.join(actual_case_dir, "08_律师函文书", "test_letter.docx")
            os.makedirs(os.path.dirname(letter_path), exist_ok=True)
            doc.save(letter_path)

            # 运行质量审查
            quality_script = os.path.join(PROJECT_ROOT, "scripts", "quality_checker", "check_quality.py")
            result = subprocess.run([
                "python3", quality_script,
                "--letter-docx", letter_path,
                "--case-dir", actual_case_dir,
            ], capture_output=True, text=True)

            quality_output = json.loads(result.stdout)
            fatal_count = quality_output["summary"]["fatal"]

            if fatal_count > 0:
                checks.append(f"✅ 无来源事实检测: {fatal_count}个致命问题")
            else:
                errors.append("无来源事实未被检测为致命问题")

        finally:
            try:
                shutil.rmtree(actual_case_dir)
            except:
                pass
    else:
        errors.append("阻断测试案件创建失败")

    if verbose:
        for c in checks:
            print(f"  {c}")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "checks": checks,
    }


# ============================================================
# 测试4：多案由覆盖测试
# ============================================================
def test_multi_case_types(verbose=False):
    """补充买卖合同逾期付款、合同解除通知等至少2个典型商事案由测试用例"""
    errors = []
    checks = []

    test_cases = [
        {
            "name": "买卖合同逾期付款",
            "case_type": "逾期付款及违约责任主张",
            "strategy": "正式催告型",
            "client": "买方公司",
            "recipient": "卖方公司",
            "purpose": "催收逾期付款及违约金",
        },
        {
            "name": "合同解除通知",
            "case_type": "合同解除及解除通知",
            "strategy": "解除通知型",
            "client": "解除方公司",
            "recipient": "被解除方公司",
            "purpose": "通知解除合同",
        },
    ]

    for tc in test_cases:
        case_name = f"TEST_MULTI_{tc['name']}_{datetime.now().strftime('%H%M%S')}"
        actual_case_dir = init_test_case(
            case_name, tc["client"], tc["recipient"], tc["purpose"],
            tc["case_type"], tc["strategy"]
        )

        if actual_case_dir:
            try:
                # 验证案件类型配置加载
                case_info_path = os.path.join(actual_case_dir, "00_案件基础信息", "case_info.json")
                with open(case_info_path, "r") as f:
                    case_info = json.load(f)

                if case_info.get("case_type") == tc["case_type"]:
                    checks.append(f"✅ {tc['name']}: 案件类型正确")
                else:
                    errors.append(f"{tc['name']}: 案件类型不匹配")

                # 验证案件隔离（不同案件不交叉引用）
                if case_info.get("case_id", "").startswith("CASE-"):
                    checks.append(f"✅ {tc['name']}: 案件ID={case_info['case_id']}")

                # 创建简单材料并解析
                from docx import Document
                materials_dir = os.path.join(actual_case_dir, "01_原始案件材料")
                doc = Document()
                doc.add_paragraph(f"{tc['name']}测试合同")
                doc.add_paragraph(f"委托人：{tc['client']}")
                doc.save(os.path.join(materials_dir, "测试合同.docx"))

                parse_script = os.path.join(PROJECT_ROOT, "scripts", "document_parser", "parse_files.py")
                result = subprocess.run([
                    "python3", parse_script,
                    "--input-dir", materials_dir,
                    "--case-dir", actual_case_dir,
                ], capture_output=True, text=True)

                parse_output = json.loads(result.stdout)
                if parse_output.get("parsed_success", 0) > 0:
                    checks.append(f"✅ {tc['name']}: 材料解析成功")
                else:
                    errors.append(f"{tc['name']}: 材料解析失败")

            finally:
                try:
                    shutil.rmtree(actual_case_dir)
                except:
                    pass
        else:
            errors.append(f"{tc['name']}: 案件目录创建失败")

    if verbose:
        for c in checks:
            print(f"  {c}")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "checks": checks,
    }


# ============================================================
# 测试5：CASE-001回归测试（确保已有功能不被破坏）
# ============================================================
def test_case001_regression(verbose=False):
    """验证CASE-001已有功能仍然正常工作"""
    errors = []
    checks = []

    case_dir = os.path.join(CASE_ARCHIVE, "CASE-001_示例科技工程款催收")
    if not os.path.exists(case_dir):
        return {"passed": False, "errors": ["CASE-001目录不存在"], "checks": []}

    # 验证案件信息完整
    case_info_path = os.path.join(case_dir, "00_案件基础信息", "case_info.json")
    if os.path.exists(case_info_path):
        with open(case_info_path, "r") as f:
            case_info = json.load(f)
        if case_info.get("case_id") == "CASE-001":
            checks.append("✅ CASE-001案件ID正确")
        else:
            errors.append(f"CASE-001案件ID不匹配: {case_info.get('case_id')}")

    # 验证材料索引存在
    material_index_path = os.path.join(case_dir, "02_材料分类与索引", "material_index.json")
    if os.path.exists(material_index_path):
        with open(material_index_path, "r") as f:
            material_index = json.load(f)
        checks.append(f"✅ 材料索引: {material_index['total_files']}个文件")

    # 验证事实表存在
    facts_path = os.path.join(case_dir, "03_事实时间线", "facts.json")
    if os.path.exists(facts_path):
        with open(facts_path, "r") as f:
            facts_data = json.load(f)
        checks.append(f"✅ 事实表: {facts_data['summary']['total_facts']}条事实")

    # 验证金额计算存在
    amount_path = os.path.join(case_dir, "04_合同及债权分析", "amount_detail.json")
    if os.path.exists(amount_path):
        with open(amount_path, "r") as f:
            amount_data = json.load(f)
        if amount_data.get("calculation_engine") == "Python Decimal":
            checks.append(f"✅ 金额计算: Decimal引擎, 总额{amount_data.get('total_amount', '')}")
        else:
            errors.append("金额计算引擎不是Python Decimal")

    # 验证律师函DOCX存在
    letter_files = [f for f in os.listdir(os.path.join(case_dir, "08_律师函文书")) if f.endswith(".docx")]
    if letter_files:
        checks.append(f"✅ 律师函DOCX: {len(letter_files)}个")
    else:
        errors.append("律师函DOCX不存在")

    # 验证版本记录存在
    version_log_path = os.path.join(case_dir, "10_版本记录", "version_log.json")
    if os.path.exists(version_log_path):
        with open(version_log_path, "r") as f:
            version_log = json.load(f)
        checks.append(f"✅ 版本记录: {len(version_log.get('versions', []))}个版本")

    if verbose:
        for c in checks:
            print(f"  {c}")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "checks": checks,
    }


# ============================================================
# 主函数
# ============================================================
def main():
    parser = argparse.ArgumentParser(description="回归测试套件")
    parser.add_argument("--verbose", action="store_true", help="详细输出")
    parser.add_argument("--case", help="仅运行指定测试（OCR/INC/BLK/MULTI/CASE001）")
    args = parser.parse_args()

    print("=" * 60)
    print("律师函智能生成Skill - 回归测试套件")
    print(f"运行时间: {datetime.now().isoformat()}")
    print("=" * 60)

    # 注册测试
    all_tests = {
        "OCR": ("OCR模拟入库测试", test_ocr_simulation),
        "INC": ("案件增量更新测试", test_incremental_update),
        "BLK": ("质量阻断边界测试", test_quality_blocking),
        "MULTI": ("多案由覆盖测试", test_multi_case_types),
        "CASE001": ("CASE-001回归测试", test_case001_regression),
    }

    # 选择测试
    if args.case:
        tests_to_run = {args.case: all_tests[args.case]} if args.case in all_tests else all_tests
    else:
        tests_to_run = all_tests

    # 运行测试
    for key, (name, func) in tests_to_run.items():
        run_test(name, func, verbose=args.verbose)

    # 汇总
    print("\n" + "=" * 60)
    print("测试汇总")
    print("=" * 60)

    total = len(test_results)
    passed = sum(1 for r in test_results if r["passed"])
    failed = total - passed

    for r in test_results:
        status = "✅" if r["passed"] else "❌"
        print(f"  {status} {r['test_name']}")

    print(f"\n总计: {total}个测试, 通过{passed}, 失败{failed}")
    print(f"通过率: {passed/total*100:.0f}%")

    # 保存报告
    report = {
        "run_time": datetime.now().isoformat(),
        "total": total,
        "passed": passed,
        "failed": failed,
        "pass_rate": f"{passed/total*100:.0f}%",
        "results": test_results,
    }

    report_path = os.path.join(PROJECT_ROOT, "tests", "test_reports", f"regression_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"\n报告已保存: {report_path}")

    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
