#!/usr/bin/env python3
"""
生成测试用虚构案件材料
创建一个商事合同纠纷案件的虚构材料，用于端到端测试。

案件背景：
    委托人：示例科技有限公司
    收函对象：乙建设工程有限公司
    合同：工程分包合同
    争议：乙公司逾期未支付工程款
"""

import json
import os
import sys
from datetime import datetime

from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH

# 平台无关路径：优先环境变量，否则从脚本位置推导（本脚本位于 <skill_root>/tests/fixtures/）
_PROJECT_ROOT = os.environ.get("LAWYERLETTER_SKILL_ROOT") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
# 测试材料目录
TEST_FIXTURE_DIR = os.path.join(_PROJECT_ROOT, "tests", "fixtures", "test_case_001")


def create_contract_docx():
    """创建虚构合同DOCX"""
    doc = Document()

    # 标题
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("工程分包合同")
    run.font.size = Pt(16)
    run.font.bold = True

    # 合同内容
    contents = [
        "合同编号：DEMO-2023-008",
        "",
        "甲方（发包方）：示例科技有限公司",
        "乙方（分包方）：乙建设工程有限公司",
        "",
        "签订日期：2023年6月15日",
        "签订地点：北京市海淀区",
        "",
        "第一条 工程概况",
        "甲方将示例园区二期建设项目中的机电安装工程分包给乙方施工。工程地点：示例市示例区示例路1号。",
        "",
        "第二条 合同金额",
        "本合同暂定金额为人民币12,000,000元（大写：壹仟贰佰万元整）。最终金额以竣工结算审核结果为准。",
        "",
        "第三条 付款方式",
        "1. 预付款：合同签订后10个工作日内，甲方支付合同暂定金额的20%，即2,400,000元。",
        "2. 进度款：按月支付，每月25日前乙方提交进度报告，甲方审核后7个工作日内支付当月完成产值的80%。",
        "3. 竣工结算款：工程竣工验收合格后，乙方提交结算报告，甲方在收到结算报告后60日内完成审核并支付至结算总价的97%。",
        "4. 质保金：结算总价的3%作为质保金，质保期满后14日内支付。质保期为2年，自竣工验收合格之日起算。",
        "",
        "第四条 违约责任",
        "1. 甲方未按约定支付款项的，每逾期一日，应按未付金额的万分之五向乙方支付违约金。",
        "2. 乙方未按期完工的，每逾期一日，应按合同金额的万分之三向甲方支付违约金。",
        "",
        "第五条 竣工验收",
        "工程完工后，乙方应通知甲方组织竣工验收。甲方应在收到通知后15日内组织验收。验收合格的，签署竣工验收报告。",
        "",
        "第六条 争议解决",
        "本合同履行过程中发生争议的，双方应协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。",
    ]

    for text in contents:
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.font.size = Pt(12)

    output_path = os.path.join(TEST_FIXTURE_DIR, "01_原始案件材料", "工程分包合同.docx")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    doc.save(output_path)
    return output_path


def create_acceptance_report_docx():
    """创建虚构竣工验收报告DOCX"""
    doc = Document()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("竣工验收报告")
    run.font.size = Pt(16)
    run.font.bold = True

    contents = [
        "报告编号：YS-2024-031",
        "",
        "工程名称：示例园区二期建设项目机电安装工程",
        "建设单位：示例科技有限公司",
        "施工单位：乙建设工程有限公司",
        "",
        "验收日期：2024年3月20日",
        "",
        "验收结论：工程质量合格，同意验收。",
        "",
        "结算审核金额：人民币11,850,000元（大写：壹仟壹佰捌拾伍万元整）",
        "",
        "审核单位：北京正大工程造价咨询有限公司",
        "审核报告编号：ZD-审-2024-015",
        "",
        "示例科技有限公司（盖章）",
        "2024年3月20日",
    ]

    for text in contents:
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.font.size = Pt(12)

    output_path = os.path.join(TEST_FIXTURE_DIR, "01_原始案件材料", "竣工验收报告.docx")
    doc.save(output_path)
    return output_path


def create_payment_record():
    """创建虚构付款记录"""
    doc = Document()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("付款记录")
    run.font.size = Pt(16)
    run.font.bold = True

    contents = [
        "委托人：示例科技有限公司",
        "收款方：乙建设工程有限公司",
        "",
        "已付款记录：",
        "1. 2023年6月25日，预付款2,400,000元（银行转账）",
        "2. 2023年7月-2024年2月，进度款合计7,500,000元",
        "",
        "已付款合计：9,900,000元",
        "",
        "未付款金额：",
        "结算审核金额11,850,000元 - 已付款9,900,000元 = 1,950,000元",
        "（未含质保金355,500元，质保期至2026年3月20日）",
        "",
        "违约金计算：",
        "应付未付本金：1,950,000元",
        "应付日期：2024年5月20日（验收后60日）",
        "违约金率：万分之五/日",
        "计算截止日：2026年11月30日",
    ]

    for text in contents:
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.font.size = Pt(12)

    output_path = os.path.join(TEST_FIXTURE_DIR, "01_原始案件材料", "付款记录.docx")
    doc.save(output_path)
    return output_path


def create_demand_letter_content():
    """创建律师函内容JSON（用于DOCX生成测试）"""
    content = {
        "title": "律师函",
        "recipient": "致：乙建设工程有限公司",
            "entrustment": "示例律师事务所（以下简称\"本所\"）受示例科技有限公司（以下简称\"示例公司\"）委托，就《工程分包合同》（合同编号：DEMO-2023-008，以下简称《合同》）项下工程款支付事宜，出具本律师函。",
        "facts": [
            "2023年6月15日，示例公司与乙建设工程有限公司签订《工程分包合同》，约定示例公司将示例园区二期建设项目机电安装工程分包给乙公司施工，合同暂定金额为人民币12,000,000元。[有据可查·工程分包合同·第一条]",
            "根据《合同》第三条约定，示例公司应按预付款、进度款、竣工结算款和质保金的方式分期支付工程款。[有据可查·工程分包合同·第三条]",
            "2024年3月20日，工程完成竣工验收，验收结论为工程质量合格。经北京正大工程造价咨询有限公司审核（审核报告编号：ZD-审-2024-015），结算审核金额为人民币11,850,000元。[有据可查·竣工验收报告·报告编号YS-2024-031]",
            "根据《合同》第三条第3款约定，示例公司应在收到结算报告后60日内完成审核并支付至结算总价的97%。即示例公司应于2024年5月20日前支付结算款11,494,500元（11,850,000×97%）。[有据可查·工程分包合同·第三条第3款]",
            "经核实，截至2026年11月30日，示例公司已支付工程款9,900,000元，尚欠付结算款1,594,500元。[有据可查·付款记录·银行转账记录]",
            "根据《合同》第四条第1款约定，示例公司未按约定支付款项的，每逾期一日，应按未付金额的万分之五向乙方支付违约金。自2024年5月21日起至2026年11月30日，共计924天，违约金为1,594,500×0.0005×924=736,734元。[有据可查·工程分包合同·第四条第1款·Python Decimal计算]",
        ],
        "transition": "综上，乙公司迟延履行付款义务，已侵害了示例公司的合法权益。本所律师函告如下：",
        "demands": [
            "一、你方应于收到本函之日起15个工作日内，向示例公司支付截至2026年11月30日欠付的工程款人民币1,594,500元（大写：壹佰伍拾玖万肆仟伍佰元整）及违约金人民币736,734元（大写：柒拾叁万陆仟柒佰叁拾肆元整），合计人民币2,331,234元（大写：贰佰叁拾叁万壹仟贰佰叁拾肆元整）。",
            "二、2026年12月1日起产生的违约金仍按《合同》约定标准（万分之五/日）继续累计计算并应一并支付。",
            "三、如你方对上述事实及欠款金额有异议，请于上述期限内以书面形式向示例公司提出，并附具体计算依据及异议明细；逾期未提出书面异议，亦未付清款项的，示例公司将按照本函所列事实及欠款金额依法依约主张权利。",
            "四、本函所述内容不构成示例公司对其既有权利的放弃，亦不减损其依法依约享有的任何权利。除本函列明的款项外，对于《合同》项下其他应收款项（如有），示例公司亦保留另行主张的权利。",
        ],
        "closing": "特此函告",
        "signature": "示例律师事务所",
        "date": "2026年12月7日",
        "is_draft": True,
    }
    return content


def main():
    """生成全部测试材料"""
    os.makedirs(TEST_FIXTURE_DIR, exist_ok=True)
    os.makedirs(os.path.join(TEST_FIXTURE_DIR, "01_原始案件材料"), exist_ok=True)

    # 创建材料
    contract_path = create_contract_docx()
    print(f"合同材料已创建: {contract_path}")

    acceptance_path = create_acceptance_report_docx()
    print(f"验收报告已创建: {acceptance_path}")

    payment_path = create_payment_record()
    print(f"付款记录已创建: {payment_path}")

    # 创建律师函内容JSON
    content = create_demand_letter_content()
    content_path = os.path.join(TEST_FIXTURE_DIR, "letter_content.json")
    with open(content_path, "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False, indent=2)
    print(f"律师函内容JSON已创建: {content_path}")

    # 创建金额计算配置
    amount_config = {
        "principal": "1594500",
        "items": [
            {
                "type": "penalty",
                "base_amount": "1594500",
                "daily_rate": "0.0005",
                "start_date": "2024-05-21",
                "end_date": "2026-11-30"
            }
        ],
        "payments": [],
        "cutoff_date": "2026-11-30"
    }
    amount_config_path = os.path.join(TEST_FIXTURE_DIR, "amount_config.json")
    with open(amount_config_path, "w", encoding="utf-8") as f:
        json.dump(amount_config, f, ensure_ascii=False, indent=2)
    print(f"金额计算配置已创建: {amount_config_path}")

    print(f"\n测试材料目录: {TEST_FIXTURE_DIR}")
    print("全部测试材料创建完成")


if __name__ == "__main__":
    main()
