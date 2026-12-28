#!/usr/bin/env python3
"""CaseDeadlineReminder 自检脚本（不依赖 GUI，不污染真实数据目录）。

覆盖：
1. 规则库默认规则、期限计算、闰年/月末边界、规则增删改；
2. SQLite 读写、提醒调度、延后/定位/完成/恢复、筛选统计、备份恢复；
3. extractor 正则日期提取（含中文大写）、上下文截取、事件规则推断；
4. PDF / DOCX / 扫描件 OCR 解析与大模型成功/失败降级（网络请求使用 mock）。

运行：.venv/bin/python self_check.py
"""
from __future__ import annotations

import json
import os
import re
import smtplib
import socket
import sqlite3
import sys
import tempfile
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = tempfile.TemporaryDirectory(prefix="cdr-selfcheck-")
os.environ["CDR_DATA_DIR"] = str(Path(_TMP.name) / "data")

import config  # noqa: E402
import db  # noqa: E402
import extractor  # noqa: E402
import rules as rules_module  # noqa: E402

PASSED = 0


def check(condition: bool, label: str) -> None:
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"[PASS] {label}")


def section(title: str) -> None:
    print(f"\n=== {title} ===")


# ---------------------------------------------------------------------------
def check_rules() -> None:
    section("1. 规则库与期限计算")
    rule_list = rules_module.load_rules()
    check(len(rule_list) == 8, "内置默认规则共 8 条")
    check(rules_module.rules_path().exists(), "rules.json 已持久化到数据目录")
    expected_names = [
        "一审判决书送达 → 上诉期届满",
        "裁定书送达（可上诉类） → 上诉期届满",
        "银行存款冻结 → 续冻提醒",
        "动产查封/扣押 → 续封提醒",
        "不动产/其他财产权查封 → 续封提醒",
        "评估报告送达 → 评估异议期届满",
        "开庭传票/执行通知/特定期限 → 直接使用抓取日期",
        "自定义日期",
    ]
    check([r["name"] for r in rule_list] == expected_names, "内置规则名称与顺序正确")

    base = date(2026, 12, 21)

    def due(rule_id: str, foreign: bool = False) -> str:
        return rules_module.compute_due_date(base, rules_module.get_rule(rule_id, rule_list), foreign).isoformat()

    check(due("first_instance_judgment_appeal") == "2027-01-05", "一审判决：基准日 + 15 天")
    check(due("first_instance_judgment_appeal", True) == "2027-01-20", "一审判决（涉外）：基准日 + 30 天")
    check(due("ruling_appeal") == "2026-12-31", "裁定书：基准日 + 10 天")
    check(due("ruling_appeal", True) == "2027-01-20", "裁定书（涉外）：基准日 + 30 天")
    check(due("bank_deposit_freeze") == "2027-12-21", "银行存款冻结：基准日 + 1 年")
    check(due("movable_seizure") == "2028-12-21", "动产查封/扣押：基准日 + 2 年")
    check(due("real_estate_seizure") == "2029-12-21", "不动产/其他财产权查封：基准日 + 3 年")
    check(due("appraisal_objection") == "2026-12-26", "评估报告：基准日 + 5 天")
    check(due("direct_deadline") == "2026-12-21", "开庭/执行通知/特定期限：直接使用基准日")
    check(due("custom") == "2026-12-21", "自定义日期：不自动推演")
    check(
        rules_module.get_rule("first_instance_judgment_appeal", rule_list)["default_remind_days"] == [7, 3, 1, 0]
        and rules_module.get_rule("ruling_appeal", rule_list)["default_remind_days"] == [5, 2, 1, 0]
        and rules_module.get_rule("bank_deposit_freeze", rule_list)["default_remind_days"] == [30, 15, 7, 3]
        and rules_module.get_rule("movable_seizure", rule_list)["default_remind_days"] == [30, 15, 7]
        and rules_module.get_rule("real_estate_seizure", rule_list)["default_remind_days"] == [30, 15, 7]
        and rules_module.get_rule("appraisal_objection", rule_list)["default_remind_days"] == [3, 1, 0]
        and rules_module.get_rule("direct_deadline", rule_list)["default_remind_days"] == [7, 3, 1, 0]
        and rules_module.get_rule("custom", rule_list)["default_remind_days"] == [],
        "各规则默认提醒天数正确",
    )
    check(
        rules_module.compute_due_date("2024-02-29", {"offset_value": 1, "offset_unit": "years"}).isoformat()
        == "2025-02-28",
        "闰年 2 月 29 日 + 1 年回退到 2 月 28 日",
    )
    check(
        rules_module.compute_due_date("2024-01-31", {"offset_value": 1, "offset_unit": "months"}).isoformat()
        == "2024-02-29",
        "月末 1 月 31 日 + 1 个月回退到 2 月 29 日",
    )
    check(rules_module.RULE_NOTE == "建议值，需人工确认", "统一标注：建议值，需人工确认")

    added = rules_module.add_rule(
        {
            "name": "测试规则：行政处罚听证申请",
            "offset_value": 5,
            "offset_unit": "days",
            "default_remind_days": [3, 1, 0],
            "description": "自建规则",
        }
    )
    check(added["builtin"] is False and rules_module.get_rule(added["id"])["offset_value"] == 5, "新增规则并持久化")
    updated = rules_module.update_rule(added["id"], {"offset_value": 7, "default_remind_days": [5, 2]})
    check(updated["offset_value"] == 7 and updated["default_remind_days"] == [5, 2], "编辑规则")
    rules_module.delete_rule(added["id"])
    check(len(rules_module.load_rules()) == 8, "删除自建规则")
    try:
        rules_module.delete_rule("custom")
        check(False, "系统保留规则不可删除")
    except rules_module.RuleError:
        check(True, "系统保留规则不可删除")
    rules_module.reset_default_rules()
    check(len(rules_module.load_rules()) == 8, "恢复默认规则")


# ---------------------------------------------------------------------------
def check_db() -> None:
    section("2. SQLite 读写与提醒状态流转")
    path = config.db_path()
    db.init_db()
    db.init_db()  # 幂等
    check(path.exists(), "data.db 已在数据目录创建")
    now = datetime(2026, 12, 21, 10, 0, 0)

    future = db.add_reminder(
        {
            "case_name": "张某诉李某买卖合同纠纷案",
            "title": "一审判决上诉期届满",
            "base_date": "2026-12-21",
            "rule_id": "first_instance_judgment_appeal",
            "rule_name": "一审判决书送达 → 上诉期届满",
            "due_date": "2027-01-05",
            "remind_days": [7, 3, 1, 0],
            "note": "准备上诉状",
            "source_context": "…如不服本判决，可在判决书送达之日起十五日内上诉…",
        },
        now=now,
        path=path,
    )
    check(future["id"] > 0 and future["next_remind_at"] == "2026-12-29 09:00:00", "新增提醒并生成首个提醒节点")
    check(
        [(t["kind"], t["remind_at"]) for t in future["tasks"]]
        == [
            ("advance", "2026-12-29 09:00:00"),
            ("advance", "2027-01-02 09:00:00"),
            ("advance", "2027-01-04 09:00:00"),
            ("due", "2027-01-05 09:00:00"),
        ],
        "提前 7/3/1 天与当天任务生成正确",
    )
    fetched = db.get_reminder(future["id"], now=now, path=path)
    check(fetched is not None and fetched["case_name"] == "张某诉李某买卖合同纠纷案", "读取提醒")
    check(fetched["remind_days"] == [7, 3, 1, 0] and fetched["note"] == "准备上诉状", "JSON 字段与备注往返一致")

    today_item = db.add_reminder(
        {
            "case_name": "今日开庭案",
            "title": "开庭时间",
            "base_date": "2026-12-21",
            "rule_id": "direct_deadline",
            "rule_name": "开庭传票/执行通知/特定期限 → 直接使用抓取日期",
            "due_date": "2026-12-21",
            "remind_days": [7, 3, 1, 0],
        },
        now=now,
        path=path,
    )
    check(today_item["next_remind_at"] == "2026-12-21 10:00:00", "当天截止且已过 09:00：立即触发")
    due = db.list_due_reminders(now, path=path)
    check(len(due) == 1 and due[0]["id"] == today_item["id"], "仅到期任务被触发")
    check(due[0]["due_tasks"][0]["label"] == "截止日当天", "到期任务标签正确")

    snoozed = db.snooze_reminder(
        today_item["id"], now + timedelta(hours=1), label="延后 1 小时", now=now, path=path
    )
    check(snoozed["next_remind_at"] == "2026-12-21 11:00:00", "延后 1 小时：生成 snooze 任务")
    check(db.list_due_reminders(now, path=path) == [], "延后后当前不再到期")
    due_later = db.list_due_reminders(now + timedelta(hours=1), path=path)
    check(
        len(due_later) == 1 and due_later[0]["due_tasks"][0]["kind"] == "snooze",
        "延后时间到达后重新触发",
    )

    acked = db.acknowledge_reminder(today_item["id"], now=now + timedelta(hours=1), path=path)
    check(acked["next_remind_at"] == "2026-12-22 09:00:00", "定位查看后无后续节点：安排次日 09:00 跟进")
    check(acked["tasks"][-1]["kind"] == "followup", "生成 followup 跟进任务")
    check(db.list_due_reminders(now + timedelta(hours=1), path=path) == [], "定位确认后不再立即弹窗")

    # 筛选与搜索
    check(len(db.list_reminders("today", now=now, path=path)) == 1, "今日筛选")
    check(len(db.list_reminders("week", now=now, path=path)) == 1, "7 日内筛选")
    check(len(db.list_reminders("pending", "上诉", now=now, path=path)) == 1, "关键词搜索")
    check(len(db.list_reminders("pending", "不存在关键词", now=now, path=path)) == 0, "无匹配搜索")
    check(db.stats(now=now, path=path)["pending"] == 2, "统计待办数量")

    # 编辑：修改基准日/截止日会重建提醒节点
    edited = db.update_reminder(
        future["id"],
        {"base_date": "2026-12-22", "due_date": "2027-01-06", "remind_days": [3, 1, 0]},
        now=now,
        path=path,
    )
    check(edited["due_date"] == "2027-01-06" and len(edited["tasks"]) == 3, "编辑提醒后重建提醒节点")
    check(edited["next_remind_at"] == "2027-01-03 09:00:00", "编辑后下次提醒时间正确")

    # 已完成 / 恢复
    check(db.complete_reminder(today_item["id"], now=now + timedelta(hours=1), path=path), "标记完成")
    check(len(db.list_reminders("completed", now=now, path=path)) == 1, "已完成筛选")
    check(db.get_reminder(today_item["id"], path=path)["next_remind_at"] is None, "完成后清空下次提醒")
    reopened = db.reopen_reminder(today_item["id"], now=datetime(2026, 12, 22, 10, 0, 0), path=path)
    check(reopened["status"] == "pending" and len(reopened["tasks"]) >= 1, "恢复待办并重建任务")

    # 备份与恢复
    backup_path = db.backup_database(now=now, path=path)
    check(backup_path.exists() and backup_path.stat().st_size > 0, "一键备份数据库")
    count_before = len(db.list_reminders("pending", now=now, path=path))
    db.delete_reminder(future["id"], path=path)
    check(len(db.list_reminders("pending", now=now, path=path)) == count_before - 1, "删除提醒")
    result = db.restore_database(backup_path, now=now, path=path)
    check(result["reminder_count"] >= 2, "从备份恢复数据库")
    check(len(db.list_reminders("pending", now=now, path=path)) == count_before, "恢复后数据条数一致")
    check(Path(result["safety_backup"]).exists(), "恢复前自动备份当前数据库")

    invalid = Path(_TMP.name) / "not-a-db.db"
    invalid.write_text("这不是 SQLite 数据库", encoding="utf-8")
    before_invalid = len(db.list_reminders("pending", now=now, path=path))
    try:
        db.restore_database(invalid, now=now, path=path)
        check(False, "无效备份应被拒绝")
    except db.DatabaseError:
        check(True, "无效备份被拒绝且不影响现有数据")
    check(len(db.list_reminders("pending", now=now, path=path)) == before_invalid, "校验失败后现有数据保持不变")


# ---------------------------------------------------------------------------
def check_extractor() -> None:
    section("3. 日期提取、上下文截取与事件规则推断")
    rule_list = rules_module.load_rules()

    text = "本院于2026年12月21日作出判决。如不服本判决，可在判决书送达之日起十五日内向本院递交上诉状。"
    items = extractor.extract_dates(text, rules=rule_list)
    check(len(items) == 1, "基础日期提取数量")
    item = items[0]
    check(item["date"] == "2026-12-21" and item["raw"] == "2026年12月21日", "YYYY年M月D日 解析")
    check(item["prefix"] + item["raw"] + item["suffix"] == item["snippet"], "上下文前缀 + 高亮日期 + 后缀 = 完整片段")
    check(
        item["raw"] in item["snippet"]
        and item["prefix"].lstrip("…") in text
        and item["suffix"].rstrip("…") in text,
        "片段包含日期原文且上下文来自原文",
    )
    check(
        len(item["context_before"]) <= extractor.CONTEXT_RADIUS
        and len(item["context_after"]) <= extractor.CONTEXT_RADIUS,
        "日期前后上下文均不超过 30 字",
    )
    check(item["suggested_rule_id"] == "first_instance_judgment_appeal", "判决 + 上诉关键词推断一审上诉规则")
    check("建议值" not in item["event_hint"] and rules_module.RULE_NOTE == "建议值，需人工确认", "规则说明统一由界面标注建议值")

    variants = "2026-1-5、2026/01/06、2026.1.7、二〇二六年十二月二十一日、二零二六年十二月二十一日、贰零贰陆年壹拾贰月贰拾壹日"
    dates = {it["date"] for it in extractor.extract_dates(variants, rules=rule_list)}
    check(
        {"2026-01-05", "2026-01-06", "2026-01-07", "2026-12-21"}.issubset(dates),
        "支持 YYYY-M-D、YYYY/M/D、YYYY.M.D、中文大写与财务大写日期",
    )
    check(extractor.extract_dates("2026年2月30日、2026年13月1日、2025-02-29、2026/2/30", rules=rule_list) == [], "无效日期被过滤")

    clean = extractor.clean_ocr_text("开庭时间 ：2 0 2 6 年12 月2 1日 上午9 时")
    check("2026年12月21日" in clean and "开庭时间：" in clean, "OCR 数字间空格清理")

    multi = (
        "民事判决书 原告张建国与被告李明华买卖合同纠纷一案，本院于2026年12月10日向被告送达民事判决书。"
        "如不服本判决，可在判决书送达之日起十五日内向本院递交上诉状。"
        "另定于2027年1月12日9时在本院第二法庭公开开庭审理。银行存款冻结期限至2027年3月8日届满。"
    )
    mapping = {it["date"]: it["suggested_rule_id"] for it in extractor.extract_dates(multi, rules=rule_list)}
    check(mapping.get("2026-12-10") == "first_instance_judgment_appeal", "多日期文本：判决日期推断上诉规则")
    check(mapping.get("2027-01-12") == "direct_deadline", "多日期文本：开庭日期推断直接期限规则（不受远处冻结关键词干扰）")
    check(mapping.get("2027-03-08") == "bank_deposit_freeze", "多日期文本：冻结到期推断续冻规则")
    check(extractor.infer_case_name(multi, "x.pdf") == "张建国诉李明华案", "从原文推断案件名称")

    real_estate = "本院查封被执行人位于本市的不动产，查封期限三年，自2026年2月1日起至2029年2月1日止。"
    mapping2 = {it["date"]: it["suggested_rule_id"] for it in extractor.extract_dates(real_estate, rules=rule_list)}
    check(mapping2.get("2029-02-01") == "real_estate_seizure", "“不动产”不被误判为“动产”")
    movable = "本院依法查封、扣押被执行人动产，查封期限二年，自2026年1月5日起至2028年1月5日止。"
    mapping3 = {it["date"]: it["suggested_rule_id"] for it in extractor.extract_dates(movable, rules=rule_list)}
    check(mapping3.get("2028-01-05") == "movable_seizure", "动产查封/扣押规则推断")

    # 上下文截断：长文本只保留前后 30 字
    long_text = "甲" * 80 + "2026年5月6日" + "乙" * 80
    long_item = extractor.extract_dates(long_text, rules=rule_list)[0]
    check(len(long_item["context_before"]) == 30 and len(long_item["context_after"]) == 30, "长文本上下文精确截取 30 字")
    check(long_item["prefix"].startswith("…") and long_item["suffix"].endswith("…"), "截断处使用省略号")


# ---------------------------------------------------------------------------
def check_documents_and_llm() -> None:
    section("4. 文档解析（PDF / DOCX / 扫描件 OCR）与大模型降级")
    import pymupdf
    from docx import Document

    tmp = Path(_TMP.name) / "docs"
    tmp.mkdir(parents=True, exist_ok=True)
    rule_list = rules_module.load_rules()

    # 原生文本 PDF
    pdf_path = tmp / "native.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 100), "民事判决书", fontname="china-s", fontsize=18)
    page.insert_text((50, 140), "本院于2026年12月21日作出判决，如不服可在十五日内上诉。", fontname="china-s", fontsize=12)
    doc.save(str(pdf_path))
    doc.close()
    res_pdf = extractor.analyze_document(pdf_path, config={"llm_enabled": False}, rules=rule_list)
    check(res_pdf["engine"] == "pymupdf" and res_pdf["ocr_pages"] == [], "原生 PDF 使用 pymupdf 文本提取")
    check(any(it["date"] == "2026-12-21" for it in res_pdf["items"]), "PDF 中提取到日期")
    check(res_pdf["message"] == "已使用本地规则提取", "未启用大模型时提示“已使用本地规则提取”")

    # 扫描件 PDF：只有图片，必须触发 OCR
    scan_path = tmp / "scan.pdf"
    src_doc = pymupdf.open()
    p = src_doc.new_page(width=595, height=842)
    p.insert_text((50, 110), "开庭传票", fontname="china-s", fontsize=18)
    p.insert_text((50, 150), "本院定于2027年1月8日9时开庭审理。", fontname="china-s", fontsize=14)
    pix = p.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
    scan_doc = pymupdf.open()
    p2 = scan_doc.new_page(width=595, height=842)
    p2.insert_image(p2.rect, stream=pix.tobytes("png"))
    scan_doc.save(str(scan_path))
    scan_doc.close()
    src_doc.close()
    res_scan = extractor.analyze_document(scan_path, config={"llm_enabled": False}, rules=rule_list)
    check(res_scan["engine"] == "pymupdf+rapidocr" and res_scan["ocr_pages"] == [1], "扫描 PDF 自动转图像并调用 RapidOCR")
    check(any(it["date"] == "2027-01-08" for it in res_scan["items"]), "OCR 结果中提取到日期")
    check(
        any(it["suggested_rule_id"] == "direct_deadline" for it in res_scan["items"] if it["date"] == "2027-01-08"),
        "OCR 开庭日期推断直接期限规则",
    )

    # DOCX
    docx_path = tmp / "notice.docx"
    d = Document()
    d.add_paragraph("评估报告送达通知书")
    d.add_paragraph("本院于2026年12月20日向你方送达评估报告，如有异议请在五日内提出。")
    d.save(str(docx_path))
    res_docx = extractor.analyze_document(docx_path, config={"llm_enabled": False}, rules=rule_list)
    check(res_docx["engine"] == "python-docx", "DOCX 使用 python-docx 解析")
    check(any(it["date"] == "2026-12-20" and it["suggested_rule_id"] == "appraisal_objection" for it in res_docx["items"]), "DOCX 日期与评估异议规则")

    # 大模型：成功返回严格 JSON 数组
    llm_json = json.dumps(
        [
            {
                "event_hint": "上诉期届满",
                "date": "2027-01-05",
                "evidence_snippet": "本院于2026年12月21日作出判决，如不服可在十五日内上诉",
                "suggested_rule_id": "first_instance_judgment_appeal",
                "confidence": 0.92,
            }
        ],
        ensure_ascii=False,
    )

    class FakeResponse:
        status_code = 200

        def __init__(self, content: str) -> None:
            self._content = content

        def json(self) -> dict:
            return {"choices": [{"message": {"content": self._content}}]}

    cfg = {
        "llm_enabled": True,
        "llm_base_url": "https://example.invalid/v1",
        "llm_api_key": "sk-test-not-real",
        "llm_model": "test-model",
    }
    with mock.patch("extractor.requests.post", return_value=FakeResponse(llm_json)) as post:
        ok, message = extractor.test_connection(cfg)
        check(ok and "连接成功" in message, "测试连接：OpenAI 兼容响应解析成功")
        res_llm = extractor.analyze_document(pdf_path, config=cfg, rules=rule_list)
        check(res_llm["llm_used"] is True and res_llm["message"] == "已使用大模型增强提取", "大模型增强成功提示")
        check(res_llm["items"][0]["source"] == "llm" and res_llm["items"][0]["date"] == "2027-01-05", "大模型结果字段规范化")
        sent_payload = post.call_args.kwargs.get("json", {})
        check("messages" in sent_payload and "sk-test-not-real" not in json.dumps(sent_payload), "仅发送纯文本消息，不在请求体中暴露 Key")

    # 大模型：返回非 JSON -> 自动降级本地规则
    with mock.patch("extractor.requests.post", return_value=FakeResponse("这不是 JSON")):
        res_bad = extractor.analyze_document(pdf_path, config=cfg, rules=rule_list)
        check(res_bad["llm_used"] is False and res_bad["message"] == "已使用本地规则提取", "大模型解析失败时无感降级本地规则")
        check(any(it["date"] == "2026-12-21" for it in res_bad["items"]), "降级后本地规则结果仍可用")

    # 大模型：断网 -> 自动降级
    with mock.patch(
        "extractor.requests.post",
        side_effect=extractor.requests.exceptions.ConnectionError("mock offline"),
    ):
        res_offline = extractor.analyze_document(pdf_path, config=cfg, rules=rule_list)
        check(res_offline["llm_used"] is False and res_offline["message"] == "已使用本地规则提取", "断网时自动降级本地规则")

    # 未配置完整 -> 不发起请求，直接本地
    with mock.patch("extractor.requests.post") as post_unused:
        res_unconfigured = extractor.analyze_document(
            pdf_path,
            config={"llm_enabled": True, "llm_base_url": "", "llm_api_key": "", "llm_model": ""},
            rules=rule_list,
        )
        check(res_unconfigured["message"] == "已使用本地规则提取" and not post_unused.called, "配置不完整时不发起请求并降级本地")


def check_config_helpers() -> None:
    section("5. 配置与开机自启内容生成")
    cfg = config.load_config()
    check(cfg["sound_enabled"] is True and cfg["llm_enabled"] is False, "默认配置读取正确")
    cfg2 = config.update_config(sound_enabled=False, llm_model="demo-model")
    check(cfg2["sound_enabled"] is False and cfg2["llm_model"] == "demo-model", "配置写入并可回读")
    check(config.load_config()["llm_model"] == "demo-model", "配置文件持久化")
    plist = config.build_autostart_plist().decode("utf-8")
    check(config.AUTOSTART_LABEL in plist and "--minimized" in plist and "RunAtLoad" in plist, "LaunchAgent plist 内容正确")
    check(config.autostart_plist_path().name == "com.casedeadline.reminder.plist", "macOS 自启 plist 路径正确")
    cmd = config.autostart_command()
    check("--minimized" in cmd and (getattr(sys, "frozen", False) or ".venv" in cmd[0]), "自启命令保留 .venv 解释器路径")


def check_preview_logic() -> None:
    section("6. 预计提醒时间预览：排序、去重与按规则精确标注过期节点")
    from ui import theme
    from ui.main_window import (
        PREVIEW_DUE_TODAY_NOTE,
        PREVIEW_EMPTY_TEXT,
        PREVIEW_OVERDUE_NOTE,
        PREVIEW_SKIP_NOTE,
        build_preview_html,
        build_reminder_preview,
    )

    now = datetime(2027, 1, 2, 10, 0, 0)
    entries = build_reminder_preview(
        "2027-01-10",
        [0, 7, 3, 1],
        ["2027-01-05 14:30", "2027-01-03 09:00"],
        now=now,
    )
    check(
        [e["time_text"] for e in entries]
        == ["2027-01-03 09:00", "2027-01-05 14:30", "2027-01-07 09:00", "2027-01-09 09:00", "2027-01-10 09:00"],
        "预览按触发时间升序排列",
    )
    check(
        [e["label"] for e in entries] == ["提前 7 天", "自定义", "提前 3 天", "提前 1 天", "截止当天"],
        "相同时间自动去重且提前节点标签优先",
    )
    check(all(e["past"] is False for e in entries), "未来提醒时间不标记过期")
    html_future = build_preview_html(entries)
    check(
        "2027-01-10 09:00" in html_future
        and "截止当天" in html_future
        and PREVIEW_SKIP_NOTE not in html_future
        and "已过" not in html_future,
        "预览富文本包含时间与节点标签，未过期节点不带过期标注",
    )

    late_now = datetime(2027, 1, 8, 12, 0, 0)
    late_entries = build_reminder_preview("2027-01-10", [7, 3, 1, 0], ["2027-01-08 08:00"], now=late_now)
    notes = {e["time_text"]: e["past_note"] for e in late_entries}
    check(
        notes["2027-01-03 09:00"] == PREVIEW_SKIP_NOTE
        and notes["2027-01-07 09:00"] == PREVIEW_SKIP_NOTE
        and notes["2027-01-08 08:00"] == PREVIEW_SKIP_NOTE
        and notes["2027-01-09 09:00"] == ""
        and notes["2027-01-10 09:00"] == "",
        "提前节点与自定义时间已过均精确标注「已过，将跳过」",
    )
    html_late = build_preview_html(late_entries)
    _late_tokens = theme.current_tokens()
    check(
        html_late.count(PREVIEW_SKIP_NOTE) == 3
        and _late_tokens["warning_fg"] in html_late
        and _late_tokens["warning_bg"] in html_late
        and "即将触发" in html_late
        and "将按规则跳过或立即提醒" not in html_late,
        "已过节点用琥珀胶囊标注、未过期节点显示「即将触发」胶囊，且不再出现模糊旧文案",
    )

    today_now = datetime(2027, 1, 10, 10, 0, 0)
    today_entries = build_reminder_preview("2027-01-10", [1, 0], ["2027-01-10 08:30"], now=today_now)
    today_map = {e["time_text"]: e for e in today_entries}
    check(
        today_map["2027-01-09 09:00"]["past_note"] == PREVIEW_SKIP_NOTE
        and today_map["2027-01-10 08:30"]["past_note"] == PREVIEW_SKIP_NOTE
        and today_map["2027-01-10 09:00"]["past_note"] == PREVIEW_DUE_TODAY_NOTE
        and today_map["2027-01-10 09:00"]["immediate"] is True,
        "截止当天节点已过 09:00 标注「已过 09:00，保存后将立即提醒」",
    )
    html_today = build_preview_html(today_entries)
    check(
        html_today.count(PREVIEW_DUE_TODAY_NOTE) == 1 and html_today.count(PREVIEW_SKIP_NOTE) == 2,
        "预览富文本按触发规则分别渲染不同过期说明",
    )
    tokens = theme.current_tokens()
    check(
        build_preview_html([]) == f'<span style="color:{tokens["text_muted"]};">{PREVIEW_EMPTY_TEXT}</span>',
        "未选择任何提醒时间时显示空状态提示",
    )
    overdue_entries = build_reminder_preview("2027-01-01", [0], [], now=datetime(2027, 1, 2, 9, 0, 0))
    check(
        len(overdue_entries) == 1
        and overdue_entries[0]["past"]
        and overdue_entries[0]["label"] == "截止当天"
        and overdue_entries[0]["past_note"] == PREVIEW_OVERDUE_NOTE
        and overdue_entries[0]["immediate"] is True,
        "截止日已过时当天节点标注「截止日已过，保存后将立即提醒」",
    )
    check(build_reminder_preview("2027-01-10", [], [], now=now) == [], "无提前天数且无自定义时间时预览为空")


def check_holiday_rules() -> None:
    section("6B. 周末/法定节假日顺延建议（2025–2027 内置，缺失年份仅判周末）")
    from rules import (
        HOLIDAY_DATA_YEARS,
        compute_due_date,
        get_rule,
        has_holiday_data,
        holiday_name,
        is_adjusted_workday,
        is_rest_day,
        is_working_day,
        load_rules,
        next_working_day,
        postpone_suggestion,
        rest_day_reason,
    )

    check(HOLIDAY_DATA_YEARS == (2025, 2026, 2027), "内置节假日数据覆盖 2025–2027 三年")
    check(holiday_name("2026-10-01") == "国庆节" and holiday_name("2026-02-17") == "春节", "法定休假日名称识别正确")
    check(is_rest_day("2026-10-01") and not is_working_day("2026-10-01"), "法定休假日判定为休息日")
    check(is_rest_day("2026-10-11") and rest_day_reason("2026-10-11") == "周日", "普通周末判定为休息日")
    check(is_adjusted_workday("2026-10-10") and is_working_day("2026-10-10"), "调休上班的周六按工作日处理")
    check(holiday_name("2026-10-10") is None, "调休上班日不算休假日")
    check(next_working_day("2026-09-30") == date(2026, 10, 8), "国庆节前最后一日顺延至节后首个工作日")
    check(next_working_day("2027-02-13") == date(2027, 2, 14), "2027-02-14（周日）调休上班按工作日处理")
    check(next_working_day("2027-02-04") == date(2027, 2, 14), "2027 春节（2/5–2/13）后顺延至调休上班日 2/14")
    check(next_working_day("2025-01-27") == date(2025, 2, 5), "2025 春节（1/28–2/4）后顺延至 2/5（周三）")
    check(postpone_suggestion("2026-10-09") is None, "工作日不提示顺延")
    check(postpone_suggestion("2026-10-10") is None, "调休上班日不提示顺延")

    s_holiday = postpone_suggestion("2026-10-01")
    check(
        s_holiday is not None
        and s_holiday["suggested"] == date(2026, 10, 8)
        and s_holiday["hint"] == "提示：原届满日为法定休假日，建议顺延至 2026-10-08（周四），请人工确认",
        "法定休假日提示文案与建议日期正确",
    )
    s_weekend = postpone_suggestion("2026-10-11")
    check(
        s_weekend is not None
        and s_weekend["suggested"] == date(2026, 10, 12)
        and s_weekend["hint"] == "提示：原届满日为周日，建议顺延至 2026-10-12（周一），请人工确认",
        "周末提示文案与建议日期正确",
    )
    s_unknown = postpone_suggestion("2028-01-01")
    check(
        s_unknown is not None
        and s_unknown["suggested"] == date(2028, 1, 3)
        and "该年度节假日数据未内置，仅按周末判断" in s_unknown["hint"],
        "缺失年份仅按周末判断并明确标注",
    )
    check(not has_holiday_data(2028) and has_holiday_data(2025), "缺失年份识别正确")

    rule = get_rule("first_instance_judgment_appeal", load_rules())
    due = compute_due_date("2026-09-16", rule)  # +15 天 = 2026-10-01 国庆节
    check(due == date(2026, 10, 1), "规则推演出的截止日落在节假日时不被自动改写")


def check_snapshot_backup() -> None:
    section("2B. 完整快照备份（.zip）：内容、脱敏与恢复兼容")
    work = Path(_TMP.name) / "snapshot-work"
    work.mkdir(parents=True, exist_ok=True)
    path = work / "data.db"
    now = datetime(2026, 12, 21, 10, 0, 0)
    db.init_db(path)
    db.add_reminder(
        {
            "case_name": "快照测试案",
            "title": "一审判决上诉期届满",
            "base_date": "2026-12-21",
            "rule_id": "first_instance_judgment_appeal",
            "rule_name": "一审判决书送达 → 上诉期届满",
            "due_date": "2027-01-05",
            "remind_days": [3, 1, 0],
        },
        now=now,
        path=path,
    )
    config.update_config(llm_api_key="sk-test-secret-key", llm_model="snapshot-model", sound_enabled=False)
    custom_rules = rules_module.default_rules()[:3]
    custom_rules.append(
        {
            "id": "custom_snap_rule",
            "name": "快照自定义规则",
            "description": "",
            "offset_value": 5,
            "offset_unit": "days",
            "foreign_optional": False,
            "foreign_offset_value": 30,
            "foreign_offset_unit": "days",
            "default_remind_days": [1, 0],
            "is_custom": False,
            "builtin": False,
        }
    )
    rules_module.save_rules(custom_rules)

    snap = db.backup_snapshot(now=now, path=path)
    check(snap.exists() and snap.suffix == ".zip" and snap.stat().st_size > 0, "一键备份生成单个 .zip 快照")
    with zipfile.ZipFile(snap) as zf:
        names = set(zf.namelist())
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    check(
        {"data.db", "rules.json", "manifest.json"} <= names and "config.json" not in names,
        "默认快照包含 data.db 与 rules.json，不含 config.json",
    )
    check(
        manifest.get("format") == "cdr-snapshot"
        and manifest.get("includes_rules") is True
        and manifest.get("includes_config") is False,
        "快照 manifest 元信息正确",
    )
    meta = db.read_snapshot(snap)
    check(meta["is_snapshot"] and meta["has_rules"] and not meta["has_config"], "read_snapshot 正确识别快照内容")

    snap_cfg = db.backup_snapshot(dest=work / "with-config.zip", now=now, path=path, include_config=True)
    with zipfile.ZipFile(snap_cfg) as zf:
        raw_text = zf.read("config.json").decode("utf-8")
        cfg_inside = json.loads(raw_text)
    check(
        "sk-test-secret-key" not in raw_text
        and cfg_inside.get("llm_api_key") == ""
        and cfg_inside.get("llm_model") == "snapshot-model",
        "勾选配置时导出脱敏 config.json（不含明文 API Key）",
    )

    # 改动当前数据后从 .zip 快照恢复：数据库、规则库、脱敏配置一并恢复，API Key 不被覆盖
    db.add_reminder(
        {
            "case_name": "恢复后应消失案",
            "title": "临时事项",
            "base_date": "2026-12-21",
            "rule_id": "direct_deadline",
            "rule_name": "开庭传票/执行通知 → 直接使用抓取日期",
            "due_date": "2027-02-01",
            "remind_days": [1, 0],
        },
        now=now,
        path=path,
    )
    rules_module.save_rules(rules_module.default_rules()[:1])
    config.update_config(llm_model="changed-model", llm_api_key="sk-keep-me", sound_enabled=True)
    result = db.restore_database(snap_cfg, now=now, path=path)
    check(result["restored_rules"] is True and result["restored_config"] is True, "从 .zip 快照恢复同时还原规则库与脱敏配置")
    rows = db.list_reminders("pending", now=now, path=path)
    check(len(rows) == 1 and rows[0]["case_name"] == "快照测试案", "从 .zip 快照恢复数据库内容正确")
    restored_rules = rules_module.load_rules()
    check(any(r["id"] == "custom_snap_rule" for r in restored_rules), "快照中的规则库被还原")
    cfg_now = config.load_config()
    check(cfg_now["llm_model"] == "snapshot-model" and cfg_now["llm_api_key"] == "sk-keep-me", "恢复配置不覆盖本机 API Key")
    check(Path(result["safety_backup"]).exists(), "快照恢复前自动创建回滚备份")

    # 旧版单文件 .db 备份仍然兼容
    legacy = db.backup_database(now=now, path=path)
    db.delete_reminder(int(rows[0]["id"]), path=path)
    legacy_result = db.restore_database(legacy, now=now, path=path)
    check(legacy_result["reminder_count"] == 1 and legacy_result["restored_rules"] is False, "旧版单文件 .db 备份仍可正常恢复")

    # 异常快照
    bad_zip = work / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("readme.txt", "not a snapshot")
    before_bad = len(db.list_reminders("pending", now=now, path=path))
    try:
        db.restore_database(bad_zip, now=now, path=path)
        check(False, "缺少 data.db 的 zip 应被拒绝")
    except db.DatabaseError:
        check(True, "缺少 data.db 的 zip 快照被拒绝")
    check(len(db.list_reminders("pending", now=now, path=path)) == before_bad, "异常快照校验失败后现有数据保持不变")

    # 复原默认配置，避免影响后续 UI 用例
    config.update_config(llm_api_key="", llm_model="deepseek-chat", sound_enabled=True)
    rules_module.reset_default_rules()


def check_email_reminders() -> None:
    section("2C. 个人邮件提醒：QQ/163 预设绑定、正文脱敏、状态去重、迁移与异常兜底")
    import mailer

    # ---- 仅 QQ 邮箱 / 163 邮箱预设，移除 Outlook 与自定义 SMTP ----
    check(
        mailer.MAIL_PRESETS["qq"]["host"] == "smtp.qq.com"
        and mailer.MAIL_PRESETS["qq"]["port"] == 465
        and mailer.MAIL_PRESETS["qq"]["security"] == "ssl"
        and mailer.MAIL_PRESETS["qq"]["label"] == "QQ 邮箱"
        and "授权码" in mailer.MAIL_PRESETS["qq"]["hint"],
        "QQ 邮箱预设绑定 smtp.qq.com:465 SSL/TLS，并提示填写授权码",
    )
    check(
        mailer.MAIL_PRESETS["163"]["host"] == "smtp.163.com"
        and mailer.MAIL_PRESETS["163"]["port"] == 465
        and mailer.MAIL_PRESETS["163"]["security"] == "ssl"
        and mailer.MAIL_PRESETS["163"]["label"] == "163 邮箱"
        and "授权码" in mailer.MAIL_PRESETS["163"]["hint"],
        "163 邮箱预设绑定 smtp.163.com:465 SSL/TLS，并提示填写授权码",
    )
    check(
        set(mailer.MAIL_PRESETS) == {"qq", "163"}
        and mailer.EMAIL_PRESET_ORDER == ("qq", "163")
        and "outlook" not in mailer.MAIL_PRESETS
        and "custom" not in mailer.MAIL_PRESETS
        and all(p["security"] == "ssl" and p["port"] == 465 for p in mailer.MAIL_PRESETS.values()),
        "仅保留 QQ / 163 两个预设，不包含 Outlook / 自定义 SMTP 冗余项或 STARTTLS 配置",
    )
    check(
        mailer.coerce_preset("qq") == "qq"
        and mailer.coerce_preset("163") == "163"
        and mailer.coerce_preset("outlook") == "qq"
        and mailer.coerce_preset("custom") == "qq"
        and mailer.coerce_preset("") == "qq",
        "旧版 Outlook / custom 配置平滑回退为 QQ 邮箱预设",
    )
    legacy_settings = mailer.get_settings(
        {"email_preset": "outlook", "email_sender": "lawyer@qq.com", "email_password": "x"}
    )
    mail_163 = mailer.get_settings({"email_preset": "163", "email_sender": "lawyer@163.com"})
    check(
        legacy_settings["host"] == "smtp.qq.com"
        and legacy_settings["port"] == 465
        and legacy_settings["security"] == "ssl"
        and legacy_settings["recipient"] == "lawyer@qq.com"
        and mail_163["host"] == "smtp.163.com"
        and mail_163["port"] == 465
        and mail_163["security"] == "ssl"
        and mail_163["recipient"] == "lawyer@163.com",
        "邮箱类型后台自动绑定服务器 / 端口 / SSL，且始终自发自收（发件箱 = 收件箱）",
    )
    check(
        not any(
            key in config.DEFAULT_CONFIG
            for key in ("email_smtp_host", "email_smtp_port", "email_security", "email_recipient", "email_same_as_sender")
        ),
        "配置默认项已移除服务器 / 端口 / 加密方式 / 独立收件邮箱等复杂字段",
    )

    # ---- SMTP 配置读写与校验 ----
    config.update_config(
        email_enabled=True,
        email_preset="qq",
        email_sender="lawyer@qq.com",
        email_password="qq-auth-code-001",
        email_summary_only=True,
    )
    cfg = config.load_config()
    settings = mailer.get_settings(cfg)
    check(
        cfg["email_enabled"] is True
        and cfg["email_preset"] == "qq"
        and cfg["email_sender"] == "lawyer@qq.com"
        and cfg["email_password"] == "qq-auth-code-001"
        and cfg["email_summary_only"] is True
        and settings["host"] == "smtp.qq.com"
        and settings["port"] == 465
        and settings["recipient"] == "lawyer@qq.com"
        and settings["summary_only"] is True,
        "QQ 邮箱配置写入 config.json 并可读回，收件邮箱自动等于发件邮箱",
    )
    config.update_config(email_preset="163", email_sender="lawyer@163.com", email_password="163-auth-code")
    settings_163 = mailer.get_settings(config.load_config())
    check(
        settings_163["preset"] == "163"
        and settings_163["host"] == "smtp.163.com"
        and settings_163["port"] == 465
        and settings_163["security"] == "ssl"
        and settings_163["recipient"] == "lawyer@163.com",
        "切换 163 邮箱后自动绑定 smtp.163.com:465 SSL，无需填写服务器与端口",
    )
    ok_bad, msg_bad = mailer.validate_settings({**settings_163, "sender": ""})
    ok_bad2, msg_bad2 = mailer.validate_settings({**settings_163, "sender": "not-an-email"})
    ok_bad3, msg_bad3 = mailer.validate_settings({**settings_163, "password": ""})
    ok_good, _ = mailer.validate_settings(settings_163)
    check(
        ok_bad is False and "邮箱地址" in msg_bad
        and ok_bad2 is False and "格式" in msg_bad2
        and ok_bad3 is False and "授权码" in msg_bad3
        and ok_good is True,
        "邮件配置校验：缺邮箱地址、格式错误、缺授权码被拦截，完整配置通过",
    )

    # ---- 正文构造与摘要脱敏 ----
    reminder = {
        "id": 9001,
        "case_name": "张三诉某公司合同纠纷案",
        "title": "一审判决上诉期届满",
        "due_date": "2027-01-05",
        "rule_name": "一审判决书送达 → 上诉期届满",
        "note": "测试内部备注：仅用于验证脱敏，不代表真实事项",
        "source_text": "测试敏感原文：保密金额 123 万元，严禁外传",
        "source_context": "机密上下文XYZ不应外泄",
        "source_file": "/机密/和解协议草案.pdf",
    }
    now = datetime(2027, 1, 2, 10, 0, 0)
    msg_summary = mailer.build_reminder_email(reminder, now=now, summary_only=True)
    body_summary = msg_summary.get_content()
    check(
        msg_summary["Subject"] == "[案件期限提醒] 剩余 3 天：张三诉某公司合同纠纷案 - 一审判决上诉期届满",
        "提醒邮件标题含状态、案件名称与事项标题（剩余 3 天）",
    )
    check(
        all(
            field in body_summary
            for field in (
                "张三诉某公司合同纠纷案",
                "一审判决上诉期届满",
                "2027-01-05",
                "剩余 3 天",
                "建议值，请结合原始材料人工确认",
            )
        ),
        "摘要邮件包含案件名称、事项标题、截止日期、剩余天数与人工确认提示",
    )
    check(
        all(
            secret not in body_summary
            for secret in ("保密金额 123 万元", "测试内部备注：仅用于验证脱敏", "机密上下文XYZ", "测试附件.pdf")
        )
        and "原文摘录：" not in body_summary
        and "备注：" not in body_summary,
        "摘要模式默认开启：正文完全隔离原文摘录、备注、上下文与来源文件",
    )
    msg_full = mailer.build_reminder_email(reminder, now=now, summary_only=False)
    body_full = msg_full.get_content()
    check(
        all(
            text in body_full
            for text in (
                "保密金额 123 万元",
                "测试内部备注：仅用于验证脱敏",
                "机密上下文XYZ",
                "和解协议草案.pdf",
            )
        ),
        "主动关闭摘要开关后，正文附带原文摘录与备注",
    )
    check(
        mailer.build_email_subject({**reminder, "due_date": "2027-01-02"}, now) ==
        "[案件期限提醒] 今日截止：张三诉某公司合同纠纷案 - 一审判决上诉期届满"
        and mailer.build_email_subject({**reminder, "due_date": "2026-12-30"}, now).startswith(
            "[案件期限提醒] 已逾期 3 天："
        ),
        "邮件标题按今日截止 / 已逾期 N 天 / 剩余 N 天正确切换",
    )
    test_mail_qq = mailer.build_test_email(settings)
    test_mail_163 = mailer.build_test_email(settings_163)
    check(
        "smtp.qq.com:465" in test_mail_qq.get_content()
        and "QQ 邮箱" in test_mail_qq.get_content()
        and "smtp.163.com:465" in test_mail_163.get_content()
        and "163 邮箱" in test_mail_163.get_content()
        and "STARTTLS" not in test_mail_qq.get_content()
        and "Outlook" not in test_mail_qq.get_content(),
        "测试邮件正文展示所选邮箱类型与自动绑定的服务器 / SSL 信息，不含 Outlook / STARTTLS 内容",
    )

    # ---- 平滑表结构迁移：旧库补列、回填 node_key、保留旧数据 ----
    work = Path(_TMP.name) / "email-work"
    work.mkdir(parents=True, exist_ok=True)
    legacy_path = work / "legacy.db"
    legacy = sqlite3.connect(str(legacy_path))
    try:
        legacy.executescript(
            """
            CREATE TABLE reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_name TEXT NOT NULL,
                title TEXT NOT NULL,
                base_date TEXT NOT NULL,
                rule_id TEXT NOT NULL DEFAULT 'custom',
                rule_name TEXT NOT NULL DEFAULT '自定义日期',
                due_date TEXT NOT NULL,
                remind_days TEXT NOT NULL DEFAULT '[]',
                custom_reminders TEXT NOT NULL DEFAULT '[]',
                note TEXT NOT NULL DEFAULT '',
                source_file TEXT NOT NULL DEFAULT '',
                source_context TEXT NOT NULL DEFAULT '',
                source_text TEXT NOT NULL DEFAULT '',
                foreign_applied INTEGER NOT NULL DEFAULT 0,
                rule_note TEXT NOT NULL DEFAULT '建议值，需人工确认',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT,
                next_remind_at TEXT
            );
            CREATE TABLE reminder_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reminder_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                label TEXT NOT NULL,
                remind_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                done_at TEXT
            );
            INSERT INTO reminders (case_name, title, base_date, rule_id, rule_name, due_date,
                remind_days, custom_reminders, status, created_at, updated_at)
            VALUES ('旧库迁移案', '一审判决上诉期届满', '2026-12-21', 'direct_deadline',
                '开庭传票/执行通知 → 直接使用抓取日期', '2027-01-05', '[0]', '[]', 'pending',
                '2026-12-21 10:00:00', '2026-12-21 10:00:00');
            INSERT INTO reminder_tasks (reminder_id, kind, label, remind_at, status, created_at)
            VALUES (1, 'advance', '提前 3 天', '2027-01-02 09:00:00', 'pending', '2026-12-21 10:00:00');
            INSERT INTO reminder_tasks (reminder_id, kind, label, remind_at, status, created_at)
            VALUES (1, 'due', '截止日当天', '2027-01-05 09:00:00', 'pending', '2026-12-21 10:00:00');
            PRAGMA user_version = 1;
            """
        )
        legacy.commit()
    finally:
        legacy.close()
    db.init_db(legacy_path)
    conn = sqlite3.connect(str(legacy_path))
    conn.row_factory = sqlite3.Row
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        task_cols = {row["name"] for row in conn.execute("PRAGMA table_info(reminder_tasks)")}
        migrated_tasks = [dict(row) for row in conn.execute("SELECT * FROM reminder_tasks ORDER BY id").fetchall()]
        migrated_case = conn.execute("SELECT case_name FROM reminders WHERE id = 1").fetchone()["case_name"]
    finally:
        conn.close()
    check(
        version >= 2
        and {"node_key", "email_sent", "email_sent_at", "email_error"} <= task_cols
        and migrated_case == "旧库迁移案"
        and len(migrated_tasks) == 2,
        "旧库平滑迁移：补齐 node_key / email_sent / email_sent_at / email_error 列，旧数据完整保留",
    )
    check(
        migrated_tasks[0]["node_key"] == "advance:2027-01-02 09:00:00"
        and migrated_tasks[1]["node_key"] == "due:2027-01-05 09:00:00"
        and int(migrated_tasks[0]["email_sent"]) == 0
        and migrated_tasks[0]["email_error"] is None,
        "迁移为旧提醒节点回填 node_key，邮件状态默认未发送",
    )

    # ---- email_sent 去重状态流转 ----
    db_file = work / "email.db"
    db.init_db(db_file)
    due_now = datetime(2027, 1, 5, 9, 0, 0)
    created = db.add_reminder(
        {
            "case_name": "邮件去重测试案",
            "title": "一审判决上诉期届满",
            "base_date": "2026-12-22",
            "rule_id": "direct_deadline",
            "rule_name": "一审判决书送达 → 上诉期届满",
            "due_date": "2027-01-05",
            "remind_days": [0],
            "note": "敏感备注不应出现在摘要邮件中",
            "source_text": "敏感原文不应出现在摘要邮件中",
        },
        now=due_now - timedelta(hours=1),
        path=db_file,
    )
    rid = int(created["id"])
    due_items = db.list_due_reminders(now=due_now, path=db_file)
    check(
        len(due_items) == 1
        and len(due_items[0]["due_tasks"]) == 1
        and due_items[0]["due_tasks"][0]["node_key"] == "due:2027-01-05 09:00:00"
        and not db.email_already_sent(rid, "due:2027-01-05 09:00:00", path=db_file),
        "到期任务携带 node_key，初始状态为未发送邮件",
    )
    mail_settings = mailer.get_settings(
        {
            "email_enabled": True,
            "email_preset": "qq",
            "email_sender": "lawyer@qq.com",
            "email_password": "s3cret-auth-code",
            "email_summary_only": True,
        }
    )
    auth_exc = smtplib.SMTPAuthenticationError(535, b"5.7.139 Authentication unsuccessful")
    with mock.patch.object(mailer, "send_email", side_effect=auth_exc) as m_send:
        failed = mailer.send_reminder_emails_sync(
            due_items, settings=mail_settings, now=due_now, db_file=db_file
        )
    check(
        len(failed) == 1
        and failed[0]["ok"] is False
        and "535" in failed[0]["message"]
        and "授权码" in failed[0]["message"]
        and "不是邮箱登录密码" in failed[0]["message"]
        and "Outlook" not in failed[0]["message"]
        and "s3cret-auth-code" not in failed[0]["message"]
        and m_send.call_args.kwargs.get("timeout") == 15,
        "SMTP 认证失败：提示检查网页版 SMTP 开关与授权码（非登录密码），无 Outlook 残留文案，授权码已脱敏且 timeout=15",
    )
    rows = db.list_task_email_status(rid, path=db_file)
    check(
        len(rows) == 1
        and rows[0]["email_sent"] is False
        and rows[0]["email_sent_at"] is None
        and "535" in str(rows[0]["email_error"])
        and "s3cret-auth-code" not in str(rows[0]["email_error"]),
        "认证失败后状态落库：email_sent=0，email_error 记录脱敏原因",
    )
    with mock.patch.object(mailer, "send_email", side_effect=socket.timeout("timed out")):
        timed_out = mailer.send_reminder_emails_sync(
            due_items, settings=mail_settings, now=due_now, db_file=db_file
        )
    rows = db.list_task_email_status(rid, path=db_file)
    check(
        len(timed_out) == 1
        and timed_out[0]["ok"] is False
        and "超时" in timed_out[0]["message"]
        and "超时" in str(rows[0]["email_error"])
        and rows[0]["email_sent"] is False,
        "模拟 SMTP 超时：返回温和提示并落库，不抛异常、不标记已发送",
    )
    with mock.patch.object(mailer, "send_email", return_value=None) as m_ok:
        success = mailer.send_reminder_emails_sync(
            due_items, settings=mail_settings, now=due_now, db_file=db_file
        )
    rows = db.list_task_email_status(rid, path=db_file)
    check(
        len(success) == 1
        and success[0]["ok"] is True
        and "lawyer@qq.com" in success[0]["message"]
        and rows[0]["email_sent"] is True
        and rows[0]["email_sent_at"] == db.dt_str(due_now)
        and rows[0]["email_error"] is None,
        "发信成功后状态落库：email_sent=1、email_sent_at 记录时间、清空 error",
    )
    with mock.patch.object(mailer, "send_email", return_value=None) as m_again:
        repeated = mailer.send_reminder_emails_sync(
            db.list_due_reminders(now=due_now + timedelta(minutes=1), path=db_file),
            settings=mail_settings,
            now=due_now + timedelta(minutes=1),
            db_file=db_file,
        )
    check(
        repeated == [] and m_again.call_count == 0,
        "同一提醒节点（reminder_id + node_key）已发送后，补检不重复发信",
    )
    snoozed = db.snooze_reminder(rid, until=due_now + timedelta(hours=1), now=due_now, path=db_file)
    snooze_task = next(t for t in snoozed["tasks"] if t["kind"] == "snooze")
    check(
        snooze_task["node_key"] == "due:2027-01-05 09:00:00",
        "「延后 1 小时 / 1 天」新建的 snooze 节点继承原 node_key",
    )
    due_after_snooze = db.list_due_reminders(now=due_now + timedelta(hours=1, minutes=1), path=db_file)
    with mock.patch.object(mailer, "send_email", return_value=None) as m_snooze:
        after_snooze = mailer.send_reminder_emails_sync(
            due_after_snooze,
            settings=mail_settings,
            now=due_now + timedelta(hours=1, minutes=1),
            db_file=db_file,
        )
    check(
        len(due_after_snooze) == 1
        and due_after_snooze[0]["due_tasks"][0]["kind"] == "snooze"
        and after_snooze == []
        and m_snooze.call_count == 0,
        "延后提醒再次到期时不重复发送邮件（不重复轰炸）",
    )

    # ---- SMTP 协议细节：仅 SSL/TLS(465) 与授权码脱敏 ----
    test_msg = mailer.build_test_email(mail_settings)
    with mock.patch("mailer.smtplib.SMTP_SSL") as ssl_cls, mock.patch("mailer.smtplib.SMTP") as plain_cls:
        server_ssl = ssl_cls.return_value.__enter__.return_value
        mailer.send_email(mail_settings, test_msg)
    check(
        ssl_cls.call_args.args[:2] == ("smtp.qq.com", 465)
        and ssl_cls.call_args.kwargs.get("timeout") == 15
        and not plain_cls.called
        and server_ssl.login.call_args.args == ("lawyer@qq.com", "s3cret-auth-code")
        and server_ssl.send_message.called,
        "QQ 邮箱 SSL/TLS(465) 发送路径：timeout=15 秒、SMTP_SSL 直连登录并发送，不走 STARTTLS",
    )
    with mock.patch("mailer.smtplib.SMTP_SSL") as ssl_163_cls:
        server_163 = ssl_163_cls.return_value.__enter__.return_value
        mailer.send_email(settings_163, mailer.build_test_email(settings_163))
    check(
        ssl_163_cls.call_args.args[:2] == ("smtp.163.com", 465)
        and ssl_163_cls.call_args.kwargs.get("timeout") == 15
        and server_163.login.called
        and server_163.send_message.called,
        "163 邮箱 SSL/TLS(465) 发送路径：timeout=15 秒、加密连接后登录并发送",
    )
    redacted = mailer.redact_secret("login user=lawyer secret=s3cret-auth-code failed", mail_settings)
    check(
        "s3cret-auth-code" not in redacted and "***" in redacted,
        "错误文本脱敏：授权码被替换为 ***",
    )

    # ---- 备份排除 SMTP 授权码，恢复不覆盖本机凭据 ----
    config.update_config(
        email_password="smtp-backup-secret-xyz",
        llm_api_key="sk-backup-secret-xyz",
        email_summary_only=True,
    )
    snap = db.backup_snapshot(
        dest=work / "mail-snapshot.zip", now=due_now, path=db_file, include_config=True
    )
    with zipfile.ZipFile(snap) as zf:
        raw_cfg = zf.read("config.json").decode("utf-8")
        inside_cfg = json.loads(raw_cfg)
    check(
        "smtp-backup-secret-xyz" not in raw_cfg
        and "sk-backup-secret-xyz" not in raw_cfg
        and inside_cfg.get("email_password") == ""
        and inside_cfg.get("llm_api_key") == ""
        and inside_cfg.get("email_summary_only") is True,
        "升级后的 .zip 备份快照排除 SMTP 授权码（与 API Key 一致）",
    )
    db.restore_database(snap, now=due_now, path=db_file)
    cfg_after_restore = config.load_config()
    check(
        cfg_after_restore["email_password"] == "smtp-backup-secret-xyz"
        and cfg_after_restore["llm_api_key"] == "sk-backup-secret-xyz",
        "从快照恢复配置时不覆盖本机 SMTP 授权码与 API Key",
    )

    # 复原默认配置，避免影响后续 UI 用例
    config.update_config(
        email_enabled=False,
        email_preset="qq",
        email_sender="",
        email_password="",
        email_summary_only=True,
        email_last_status="",
        email_last_message="",
        email_last_at="",
        llm_api_key="",
    )


def check_email_logs() -> None:
    section("2D. 邮件发送痕迹 email_logs：平滑迁移、CRUD、统计筛选、三态落库与备份保留")
    import mailer

    work = Path(_TMP.name) / "email-logs-work"
    work.mkdir(parents=True, exist_ok=True)

    # ---- v2 旧库（无 email_logs）平滑迁移 ----
    legacy_path = work / "legacy-v2.db"
    legacy = sqlite3.connect(str(legacy_path))
    try:
        legacy.executescript(
            """
            CREATE TABLE reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_name TEXT NOT NULL,
                title TEXT NOT NULL,
                base_date TEXT NOT NULL,
                rule_id TEXT NOT NULL DEFAULT 'custom',
                rule_name TEXT NOT NULL DEFAULT '自定义日期',
                due_date TEXT NOT NULL,
                remind_days TEXT NOT NULL DEFAULT '[]',
                custom_reminders TEXT NOT NULL DEFAULT '[]',
                note TEXT NOT NULL DEFAULT '',
                source_file TEXT NOT NULL DEFAULT '',
                source_context TEXT NOT NULL DEFAULT '',
                source_text TEXT NOT NULL DEFAULT '',
                foreign_applied INTEGER NOT NULL DEFAULT 0,
                rule_note TEXT NOT NULL DEFAULT '建议值，需人工确认',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT,
                next_remind_at TEXT
            );
            CREATE TABLE reminder_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reminder_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                label TEXT NOT NULL,
                remind_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                done_at TEXT,
                node_key TEXT NOT NULL DEFAULT '',
                email_sent INTEGER NOT NULL DEFAULT 0,
                email_sent_at TEXT,
                email_error TEXT
            );
            INSERT INTO reminders (case_name, title, base_date, rule_id, rule_name, due_date,
                remind_days, custom_reminders, status, created_at, updated_at)
            VALUES ('旧库无痕迹案', '一审判决上诉期届满', '2026-12-21', 'direct_deadline',
                '开庭传票/执行通知 → 直接使用抓取日期', '2027-01-05', '[0]', '[]', 'pending',
                '2026-12-21 10:00:00', '2026-12-21 10:00:00');
            INSERT INTO reminder_tasks (reminder_id, kind, label, remind_at, status, created_at, node_key)
            VALUES (1, 'advance', '提前 3 天', '2027-01-02 09:00:00', 'pending', '2026-12-21 10:00:00',
                'advance:2027-01-02 09:00:00');
            PRAGMA user_version = 2;
            """
        )
        legacy.commit()
    finally:
        legacy.close()
    db.init_db(legacy_path)
    conn = sqlite3.connect(str(legacy_path))
    conn.row_factory = sqlite3.Row
    try:
        migrated_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        log_cols = {row["name"] for row in conn.execute("PRAGMA table_info(email_logs)")}
        legacy_reminder = conn.execute("SELECT case_name FROM reminders WHERE id = 1").fetchone()["case_name"]
        legacy_task_count = int(conn.execute("SELECT COUNT(*) FROM reminder_tasks").fetchone()[0])
        legacy_log_count = int(conn.execute("SELECT COUNT(*) FROM email_logs").fetchone()[0])
    finally:
        conn.close()
    check(
        migrated_version == 3
        and "email_logs" in tables
        and legacy_reminder == "旧库无痕迹案"
        and legacy_task_count == 1
        and legacy_log_count == 0,
        "v2 旧库平滑迁移至 v3：独立建 email_logs 表，原提醒与任务数据完整保留",
    )
    check(
        {
            "id",
            "reminder_id",
            "node_key",
            "case_name",
            "event_title",
            "recipient",
            "subject",
            "status",
            "is_summary_only",
            "error_reason",
            "created_at",
            "sent_at",
        }
        == log_cols,
        "email_logs 表结构包含 id / reminder_id / node_key / 快照 / 状态 / 摘要模式 / 原因 / 时间字段",
    )

    # ---- CRUD、状态统计与关键词筛选 ----
    logs_db = work / "logs.db"
    db.init_db(logs_db)
    base = datetime(2027, 1, 5, 9, 0, 0)
    sent_id = db.add_email_log(
        reminder_id=101,
        node_key="due_day",
        case_name="张三合同纠纷案",
        event_title="一审判决上诉期届满",
        recipient="lawyer@qq.com",
        subject="[案件期限提醒] 今日截止：张三合同纠纷案 - 一审判决上诉期届满",
        status="sent",
        is_summary_only=True,
        created_at=base,
        sent_at=base,
        path=logs_db,
    )
    failed_id = db.add_email_log(
        reminder_id=102,
        node_key="before_7d",
        case_name="李四劳动争议案",
        event_title="仲裁答辩期",
        recipient="lawyer@qq.com",
        subject="[案件期限提醒] 剩余 7 天：李四劳动争议案 - 仲裁答辩期",
        status="failed",
        is_summary_only=False,
        error_reason="连接或发送超时（超过 15 秒）",
        created_at=base + timedelta(minutes=1),
        path=logs_db,
    )
    old_skipped_id = db.add_email_log(
        reminder_id=None,
        node_key="test",
        case_name="测试邮件",
        event_title="邮箱配置验证",
        recipient="",
        subject="[案件期限提醒] 测试邮件（邮箱配置验证）",
        status="skipped",
        is_summary_only=True,
        error_reason="邮箱配置不完整：请填写邮箱地址。",
        created_at=base - timedelta(days=40),
        path=logs_db,
    )
    stats = db.get_email_log_stats(path=logs_db)
    check(
        stats == {"total": 3, "sent": 1, "failed": 1, "skipped": 1}
        and db.get_email_log_stats(path=logs_db) == stats,
        "get_email_log_stats 准确统计全部 / 已发送 / 未发送(失败) / 已跳过",
    )
    all_logs = db.list_email_logs(path=logs_db)
    check(
        [int(row["id"]) for row in all_logs] == [failed_id, sent_id, old_skipped_id]
        and all_logs[1]["is_summary_only"] is True
        and all_logs[0]["is_summary_only"] is False
        and all_logs[0]["sent_at"] is None,
        "list_email_logs 按触发时间倒序返回，is_summary_only 转为布尔、未发送 sent_at 为空",
    )
    check(
        [int(r["id"]) for r in db.list_email_logs(status_filter="failed", path=logs_db)] == [failed_id]
        and [int(r["id"]) for r in db.list_email_logs(status_filter="sent", path=logs_db)] == [sent_id]
        and [int(r["id"]) for r in db.list_email_logs(status_filter="skipped", path=logs_db)] == [old_skipped_id]
        and len(db.list_email_logs(status_filter="all", path=logs_db)) == 3,
        "list_email_logs 状态筛选（全部 / sent / failed / skipped）正确",
    )
    check(
        [int(r["id"]) for r in db.list_email_logs(keyword="张三", path=logs_db)] == [sent_id]
        and [int(r["id"]) for r in db.list_email_logs(keyword="仲裁答辩", path=logs_db)] == [failed_id]
        and [int(r["id"]) for r in db.list_email_logs(keyword="lawyer@qq.com", path=logs_db)]
        == [failed_id, sent_id]
        and [int(r["id"]) for r in db.list_email_logs(keyword="超时", path=logs_db)] == [failed_id]
        and [int(r["id"]) for r in db.list_email_logs(keyword="张三", status_filter="failed", path=logs_db)] == [],
        "list_email_logs 支持按案件名称、事项标题、收件邮箱、原因关键词及组合筛选",
    )
    updated = db.update_email_log(
        old_skipped_id, status="failed", error_reason="手动标记为失败", path=logs_db
    )
    fetched = db.get_email_log(old_skipped_id, path=logs_db)
    check(
        updated is True
        and fetched is not None
        and fetched["status"] == "failed"
        and fetched["error_reason"] == "手动标记为失败",
        "get_email_log / update_email_log 可读取并回写单条痕迹",
    )
    check(
        db.delete_email_log(old_skipped_id, path=logs_db) is True
        and db.get_email_log(old_skipped_id, path=logs_db) is None
        and db.delete_email_log(999999, path=logs_db) is False,
        "delete_email_log 删除指定痕迹并返回是否命中",
    )
    old40_id = db.add_email_log(
        case_name="四十天前案件", status="sent", created_at=base - timedelta(days=40), sent_at=base, path=logs_db
    )
    recent20_id = db.add_email_log(
        case_name="二十天前案件", status="sent", created_at=base - timedelta(days=20), sent_at=base, path=logs_db
    )
    removed30 = db.clear_email_logs(before_days=30, path=logs_db, now=base)
    check(
        removed30 == 1
        and db.get_email_log(old40_id, path=logs_db) is None
        and db.get_email_log(recent20_id, path=logs_db) is not None
        and db.get_email_log(sent_id, path=logs_db) is not None,
        "clear_email_logs(before_days=30) 仅清理 30 天前记录，较新记录保留",
    )
    old100_id = db.add_email_log(
        case_name="百天前案件", status="sent", created_at=base - timedelta(days=100), sent_at=base, path=logs_db
    )
    removed90 = db.clear_email_logs(before_days=90, path=logs_db, now=base)
    check(
        removed90 == 1
        and db.get_email_log(old100_id, path=logs_db) is None
        and db.get_email_log(recent20_id, path=logs_db) is not None,
        "clear_email_logs(before_days=90) 清理 90 天前记录，20 天内记录保留",
    )
    cleared_all = db.clear_email_logs(before_days=None, path=logs_db)
    check(
        cleared_all == 3
        and db.get_email_log_stats(path=logs_db) == {"total": 0, "sent": 0, "failed": 0, "skipped": 0},
        "clear_email_logs(before_days=None) 清空全部痕迹",
    )

    # ---- 三态落库：失败（认证错误）/ 成功 / 防重跳过，且绝不含授权码与原文备注 ----
    flow_db = work / "flow.db"
    db.init_db(flow_db)
    secret_code = "qq-log-secret-888"
    sensitive_text = "绝密测试金额-123万"
    sensitive_note = "敏感备注-当事人情绪"
    due_now = datetime(2027, 1, 5, 9, 0, 0)
    flow_created = db.add_reminder(
        {
            "case_name": "痕迹落库测试案",
            "title": "一审判决上诉期届满",
            "base_date": "2026-12-22",
            "rule_id": "direct_deadline",
            "rule_name": "一审判决书送达 → 上诉期届满",
            "due_date": "2027-01-05",
            "remind_days": [0],
            "source_text": sensitive_text,
            "note": sensitive_note,
        },
        now=due_now - timedelta(hours=1),
        path=flow_db,
    )
    flow_rid = int(flow_created["id"])
    flow_settings = mailer.get_settings(
        {
            "email_enabled": True,
            "email_preset": "qq",
            "email_sender": "lawyer@qq.com",
            "email_password": secret_code,
            "email_summary_only": True,
        }
    )
    due_flow = db.list_due_reminders(now=due_now, path=flow_db)
    auth_exc = smtplib.SMTPAuthenticationError(535, f"5.7.139 Authentication failed {secret_code}".encode())
    with mock.patch.object(mailer, "send_email", side_effect=auth_exc):
        mailer.send_reminder_emails_sync(
            due_flow, settings=flow_settings, now=due_now, db_file=flow_db
        )
    fail_logs = db.list_email_logs(path=flow_db)
    check(
        len(fail_logs) == 1
        and fail_logs[0]["status"] == "failed"
        and fail_logs[0]["node_key"] == "due:2027-01-05 09:00:00"
        and fail_logs[0]["reminder_id"] == flow_rid
        and fail_logs[0]["case_name"] == "痕迹落库测试案"
        and fail_logs[0]["event_title"] == "一审判决上诉期届满"
        and fail_logs[0]["recipient"] == "lawyer@qq.com"
        and "一审判决上诉期届满" in fail_logs[0]["subject"]
        and fail_logs[0]["is_summary_only"] is True
        and fail_logs[0]["sent_at"] is None
        and "535" in fail_logs[0]["error_reason"]
        and "授权码" in fail_logs[0]["error_reason"]
        and secret_code not in json.dumps(fail_logs[0], ensure_ascii=False),
        "发送认证失败落库 failed：快照字段完整、脱敏原因含 535/授权码提示、不写授权码",
    )
    check(
        secret_code not in json.dumps(fail_logs, ensure_ascii=False)
        and sensitive_text not in json.dumps(fail_logs, ensure_ascii=False)
        and sensitive_note not in json.dumps(fail_logs, ensure_ascii=False),
        "失败痕迹不含 SMTP 授权码、原文摘录与敏感备注（摘要模式）",
    )
    failed_reminder_log_id = int(fail_logs[0]["id"])
    success_time = due_now + timedelta(seconds=30)
    with mock.patch.object(mailer, "send_email", return_value=None) as m_ok:
        mailer.send_reminder_emails_sync(
            db.list_due_reminders(now=due_now, path=flow_db),
            settings=flow_settings,
            now=success_time,
            db_file=flow_db,
        )
    sent_logs = db.list_email_logs(status_filter="sent", path=flow_db)
    check(
        len(sent_logs) == 1
        and sent_logs[0]["reminder_id"] == flow_rid
        and sent_logs[0]["node_key"] == "due:2027-01-05 09:00:00"
        and sent_logs[0]["sent_at"] == db.dt_str(success_time)
        and sent_logs[0]["created_at"] == db.dt_str(success_time)
        and sent_logs[0]["recipient"] == "lawyer@qq.com"
        and sent_logs[0]["status"] == "sent"
        and sent_logs[0]["error_reason"] == ""
        and m_ok.call_count == 1,
        "发送成功落库 sent 并写入 sent_at，快照包含案件 / 事项 / 收件邮箱 / 标题",
    )
    with mock.patch.object(mailer, "send_email", return_value=None) as m_dup:
        dup_result = mailer.send_reminder_emails_sync(
            db.list_due_reminders(now=success_time + timedelta(minutes=1), path=flow_db),
            settings=flow_settings,
            now=success_time + timedelta(minutes=1),
            db_file=flow_db,
        )
    skip_logs = db.list_email_logs(status_filter="skipped", path=flow_db)
    check(
        dup_result == []
        and m_dup.call_count == 0
        and len(skip_logs) == 1
        and skip_logs[0]["node_key"] == "due:2027-01-05 09:00:00"
        and skip_logs[0]["sent_at"] is None
        and "该节点已发送过" in skip_logs[0]["error_reason"]
        and "跳过重复发送" in skip_logs[0]["error_reason"],
        "防重命中落库 skipped：不再调用 SMTP，原因写明「该节点已发送过，跳过重复发送」",
    )
    check(
        len({int(r["id"]) for r in db.list_email_logs(path=flow_db)}) == 3
        and db.get_email_log_stats(path=flow_db) == {"total": 3, "sent": 1, "failed": 1, "skipped": 1},
        "同一节点失败 → 成功 → 防重跳过三次路径分别留下独立痕迹并正确统计",
    )

    # ---- 重试失败记录：成功回写原记录；失败仅更新脱敏原因 ----
    with mock.patch.object(mailer, "send_email", side_effect=socket.timeout("timed out")):
        retry_ok, retry_msg = mailer.retry_email_log(
            failed_reminder_log_id, db_file=flow_db, now=success_time, settings=flow_settings
        )
    retried = db.get_email_log(failed_reminder_log_id, path=flow_db)
    check(
        retry_ok is False
        and "重试发送失败" in retry_msg
        and "超时" in retry_msg
        and retried is not None
        and retried["status"] == "failed"
        and "超时" in retried["error_reason"]
        and secret_code not in json.dumps(retried, ensure_ascii=False),
        "失败记录重试仍失败时：保持 failed 并更新脱敏原因，不写入授权码",
    )
    retry_time = success_time + timedelta(minutes=2)
    with mock.patch.object(mailer, "send_email", return_value=None) as m_retry:
        retry_ok2, retry_msg2 = mailer.retry_email_log(
            failed_reminder_log_id, db_file=flow_db, now=retry_time, settings=flow_settings
        )
    retried2 = db.get_email_log(failed_reminder_log_id, path=flow_db)
    check(
        retry_ok2 is True
        and "重试发送成功" in retry_msg2
        and retried2 is not None
        and retried2["status"] == "sent"
        and retried2["sent_at"] == db.dt_str(retry_time)
        and retried2["error_reason"] == ""
        and m_retry.call_count == 1
        and db.email_already_sent(flow_rid, "due:2027-01-05 09:00:00", path=flow_db) is True,
        "失败记录重试成功：更新原记录为 sent + sent_at、清空原因，并同步提醒节点已发送状态",
    )
    again_ok, again_msg = mailer.retry_email_log(sent_id, db_file=flow_db)
    missing_ok, missing_msg = mailer.retry_email_log(999999, db_file=flow_db)
    check(
        again_ok is False and "仅" in again_msg
        and missing_ok is False and "未找到" in missing_msg,
        "仅 failed 记录支持重试，已发送或不存在的记录被温和拒绝",
    )

    # ---- 总开关关闭 / 配置不完整时的 skipped 痕迹 ----
    skip_db = work / "skip.db"
    db.init_db(skip_db)
    skip_created = db.add_reminder(
        {
            "case_name": "跳过痕迹测试案",
            "title": "举证期限届满",
            "base_date": "2026-12-22",
            "rule_id": "direct_deadline",
            "rule_name": "开庭传票/执行通知 → 直接使用抓取日期",
            "due_date": "2027-01-05",
            "remind_days": [0],
        },
        now=due_now - timedelta(hours=1),
        path=skip_db,
    )
    skip_rid = int(skip_created["id"])
    config.update_config(
        email_enabled=False,
        email_preset="qq",
        email_sender="lawyer@qq.com",
        email_password=secret_code,
        email_summary_only=True,
    )
    center = mailer.EmailCenter(db_file=skip_db)
    with mock.patch.object(mailer, "send_email", return_value=None) as m_off:
        started_off = center.dispatch_reminders(
            db.list_due_reminders(now=due_now, path=skip_db), now=due_now
        )
    off_logs = db.list_email_logs(status_filter="skipped", path=skip_db)
    check(
        started_off == 0
        and m_off.call_count == 0
        and len(off_logs) == 1
        and off_logs[0]["reminder_id"] == skip_rid
        and off_logs[0]["status"] == "skipped"
        and off_logs[0]["recipient"] == "lawyer@qq.com"
        and "未开启邮件总开关" in off_logs[0]["error_reason"]
        and off_logs[0]["sent_at"] is None
        and secret_code not in json.dumps(off_logs, ensure_ascii=False),
        "总开关关闭时落库 skipped 痕迹：写明「未开启邮件总开关」，不启动发送线程、不落库授权码",
    )
    config.update_config(email_enabled=True, email_password="")
    center_incomplete = mailer.EmailCenter(db_file=skip_db)
    with mock.patch.object(mailer, "send_email", return_value=None) as m_incomplete:
        started_incomplete = center_incomplete.dispatch_reminders(
            db.list_due_reminders(now=due_now, path=skip_db), now=due_now + timedelta(seconds=1)
        )
    incomplete_logs = db.list_email_logs(status_filter="skipped", path=skip_db)
    check(
        started_incomplete == 0
        and m_incomplete.call_count == 0
        and len(incomplete_logs) == 2
        and "邮箱配置不完整" in incomplete_logs[0]["error_reason"]
        and "授权码" in incomplete_logs[0]["error_reason"],
        "开启总开关但邮箱信息不全时落库 skipped：原因写明配置不完整并提示授权码缺失",
    )

    # ---- 测试邮件成功 / 失败 / 配置不完整三种痕迹 ----
    config.update_config(
        email_enabled=True,
        email_preset="163",
        email_sender="lawyer@163.com",
        email_password=secret_code,
        email_summary_only=True,
    )
    test_settings = mailer.get_settings()
    with mock.patch.object(mailer, "send_email", side_effect=socket.timeout("timed out")):
        t_ok, t_msg = mailer.send_test_email(test_settings, db_file=skip_db, log=True)
    test_fail_logs = db.list_email_logs(status_filter="failed", path=skip_db)
    check(
        t_ok is False
        and "超时" in t_msg
        and len(test_fail_logs) == 1
        and test_fail_logs[0]["node_key"] == "test"
        and test_fail_logs[0]["reminder_id"] is None
        and test_fail_logs[0]["case_name"] == "测试邮件"
        and test_fail_logs[0]["event_title"] == "邮箱配置验证"
        and test_fail_logs[0]["recipient"] == "lawyer@163.com"
        and test_fail_logs[0]["is_summary_only"] is True
        and "超时" in test_fail_logs[0]["error_reason"],
        "点击发送测试邮件失败时留痕 failed（node_key=test、reminder_id 为空、脱敏原因）",
    )
    test_fail_id = int(test_fail_logs[0]["id"])
    with mock.patch.object(mailer, "send_email", return_value=None):
        t_ok2, _t_msg2 = mailer.send_test_email(test_settings, db_file=skip_db, log=True)
    test_sent_logs = db.list_email_logs(status_filter="sent", path=skip_db)
    check(
        t_ok2 is True
        and len(test_sent_logs) == 1
        and test_sent_logs[0]["node_key"] == "test"
        and test_sent_logs[0]["sent_at"] is not None
        and "测试邮件" in test_sent_logs[0]["subject"],
        "发送测试邮件成功时留痕 sent（node_key=test，写入 sent_at）",
    )
    bad_settings = dict(test_settings, sender="")
    t_ok3, t_msg3 = mailer.send_test_email(bad_settings, db_file=skip_db, log=True)
    test_skip_logs = db.list_email_logs(status_filter="skipped", path=skip_db, keyword="测试邮件")
    check(
        t_ok3 is False
        and "邮箱地址" in t_msg3
        and any(
            row["node_key"] == "test" and "邮箱配置不完整" in row["error_reason"]
            for row in test_skip_logs
        ),
        "测试邮件配置不完整时留痕 skipped 并写明原因",
    )
    with mock.patch.object(mailer, "send_email", return_value=None):
        t_retry_ok, t_retry_msg = mailer.retry_email_log(
            test_fail_id, db_file=skip_db, now=success_time
        )
    test_retried = db.get_email_log(test_fail_id, path=skip_db)
    check(
        t_retry_ok is True
        and "重试发送成功" in t_retry_msg
        and test_retried is not None
        and test_retried["status"] == "sent"
        and test_retried["sent_at"] == db.dt_str(success_time),
        "测试邮件失败记录可通过 retry_email_log 在后台重试并回写为 sent",
    )

    # ---- 随 .zip 备份保留，授权码仍被排除 ----
    config.update_config(
        email_password="backup-auth-secret-log",
        llm_api_key="sk-backup-log-secret",
    )
    snap = db.backup_snapshot(
        dest=work / "logs-snapshot.zip", now=due_now, path=flow_db, include_config=True
    )
    with zipfile.ZipFile(snap) as zf:
        raw_cfg = zf.read("config.json").decode("utf-8")
        snap_db_path = work / "snapshot-extracted.db"
        snap_db_path.write_bytes(zf.read("data.db"))
    snap_conn = sqlite3.connect(str(snap_db_path))
    snap_conn.row_factory = sqlite3.Row
    try:
        snap_logs = [dict(r) for r in snap_conn.execute("SELECT * FROM email_logs ORDER BY id").fetchall()]
        snap_tables = {
            r["name"] for r in snap_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    finally:
        snap_conn.close()
    check(
        "email_logs" in snap_tables
        and len(snap_logs) == 3
        and any(r["status"] == "sent" and "痕迹落库测试案" in r["case_name"] for r in snap_logs)
        and "backup-auth-secret-log" not in raw_cfg
        and "sk-backup-log-secret" not in raw_cfg,
        ".zip 快照随 data.db 自动保留 email_logs 发送痕迹，同时继续排除 SMTP 授权码与 API Key",
    )

    # 复原默认配置，避免影响后续 UI 用例
    config.update_config(
        email_enabled=False,
        email_preset="qq",
        email_sender="",
        email_password="",
        email_summary_only=True,
        email_last_status="",
        email_last_message="",
        email_last_at="",
        llm_api_key="",
    )


def check_tray_preview() -> None:
    section("7. 托盘待办预览：排序、条数限制与空状态")
    from ui.tray import build_tray_preview_model, preview_summary_text

    path = Path(_TMP.name) / "preview.db"
    now = datetime(2026, 12, 21, 10, 0, 0)

    def add(case: str, title: str, due: str) -> int:
        item = db.add_reminder(
            {
                "case_name": case,
                "title": title,
                "base_date": due,
                "rule_id": "custom",
                "rule_name": "自定义日期",
                "due_date": due,
                "remind_days": [0],
                "custom_reminders": [],
            },
            now=now,
            path=path,
        )
        return int(item["id"])

    overdue_id = add("逾期案", "上诉期届满", "2026-12-18")
    today_id = add("今日案", "开庭时间", "2026-12-21")
    add("次日案", "续冻提醒", "2026-12-22")
    add("三日内案", "评估异议", "2026-12-23")
    add("七日内案", "答辩期", "2026-12-27")
    add("远期案", "远期事项", "2027-02-01")
    done_id = add("已完成案", "已完成事项", "2026-12-20")
    db.complete_reminder(done_id, now=now, path=path)

    full = db.preview_reminders(limit=6, now=now, path=path)
    check(
        full["stats"] == {"overdue": 1, "today": 1, "week": 4, "pending": 6, "completed": 1},
        "预览统计摘要正确（逾期/今日/7日内）",
    )
    ids = [int(item["id"]) for item in full["items"]]
    check(
        len(ids) == 6 and ids[0] == overdue_id and ids[1] == today_id and done_id not in ids,
        "待办按紧急度与截止日排序且排除已完成项",
    )
    limited = db.preview_reminders(limit=4, now=now, path=path)
    check(len(limited["items"]) == 4 and limited["total"] == 6, "预览条数受 limit 限制并保留总数")
    model = build_tray_preview_model(limited, limit=6)
    check(
        model["header"] == "逾期 1 条 · 今日 1 条 · 7日内 4 条" and preview_summary_text(limited["stats"]) == model["header"],
        "预览菜单顶部统计摘要格式正确",
    )
    first = model["rows"][0]
    check(
        first["id"] == overdue_id
        and "截止 2026-12-18" in first["text"]
        and "已逾期 3 天" in first["text"]
        and first["color"] == db.URGENCY_STYLES["overdue"]["solid"],
        "预览行包含案件简称、事项、截止日期、逾期天数与状态色",
    )
    check(len(model["rows"]) == 4 and "还有 2 条" in model["more_text"], "超出上限时提示剩余条数")
    check(build_tray_preview_model(full)["more_text"] == "", "未超出上限时不显示剩余提示")
    today_text = build_tray_preview_model(limited)["rows"][1]["text"]
    check("今日案" in today_text and "今天截止" in today_text, "今日待办显示「今天截止」")

    empty = db.preview_reminders(limit=6, now=now, path=Path(_TMP.name) / "preview-empty.db")
    empty_model = build_tray_preview_model(empty)
    check(
        empty_model["rows"] == []
        and "暂无待办提醒" in empty_model["empty_text"]
        and empty_model["header"] == "逾期 0 条 · 今日 0 条 · 7日内 0 条",
        "无待办时托盘预览渲染友好空状态",
    )


def check_permission_detection() -> None:
    section("8. 启动权限检测（开机自启 / 通知权限）与引导分支")
    import plistlib

    fake_home = Path(_TMP.name) / "fake-home"
    fake_home.mkdir(parents=True, exist_ok=True)
    with mock.patch.dict(os.environ, {"HOME": str(fake_home)}):
        plist_path = config.autostart_plist_path()
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        plist_path.write_bytes(config.build_autostart_plist())
        good = config.autostart_status()
        check(good["state"] == "enabled" and good["enabled"] is True, "自启项指向当前程序路径时判定为已开启")
        stale_data = plistlib.loads(config.build_autostart_plist())
        stale_data["ProgramArguments"] = ["/old/CaseDeadlineReminder", "--minimized"]
        plist_path.write_bytes(plistlib.dumps(stale_data))
        stale = config.autostart_status()
        check(
            stale["state"] == "disabled" and stale["enabled"] is False and "旧" in stale["detail"],
            "自启项指向旧路径时判定为未正确开启",
        )
        plist_path.unlink()
        missing = config.autostart_status()
        check(missing["state"] == "disabled" and "未开启" in missing["detail"], "未配置自启项时判定为未开启")

    with mock.patch.object(config, "autostart_status", return_value={"state": "enabled", "enabled": True, "detail": "ok"}), mock.patch.object(
        config, "notification_status", return_value={"state": "enabled", "detail": "ok"}
    ):
        report = config.collect_permission_statuses()
        check(report["need_prompt"] is False, "开机自启与通知权限均已开启：静默放行不弹窗")
    with mock.patch.object(config, "autostart_status", return_value={"state": "disabled", "enabled": False, "detail": "未开启"}), mock.patch.object(
        config, "notification_status", return_value={"state": "unknown", "detail": "待确认"}
    ):
        report = config.collect_permission_statuses()
        check(
            report["need_prompt"] is True
            and report["autostart"]["state"] == "disabled"
            and report["notification"]["state"] == "unknown",
            "存在未开启或待确认项：需要弹出引导对话框",
        )
    with mock.patch.object(config, "autostart_status", return_value={"state": "enabled", "enabled": True, "detail": "ok"}), mock.patch.object(
        config, "notification_status", return_value={"state": "disabled", "detail": "已关闭"}
    ):
        check(config.collect_permission_statuses()["need_prompt"] is True, "通知权限未开启时也需要引导")

    with mock.patch("config.platform.system", return_value="Darwin"):
        check(
            config.notification_settings_target()
            == "x-apple.systempreferences:com.apple.Notifications-Settings.extension",
            "macOS 通知设置直达链接正确",
        )
    with mock.patch("config.platform.system", return_value="Windows"):
        check(config.notification_settings_target() == "ms-settings:notifications", "Windows 通知设置直达链接正确")

    status = config.notification_status()
    check(status["state"] in ("enabled", "disabled", "unknown") and bool(status["detail"]), "通知权限检测稳定返回状态且不抛异常")
    config.update_config(permission_prompt_suppressed=True)
    check(config.load_config()["permission_prompt_suppressed"] is True, "「本次环境不再主动提示」偏好可持久化")
    config.update_config(permission_prompt_suppressed=False)


def _check_preview_and_tray_ui(window) -> None:  # type: ignore[no-untyped-def]
    section("11. 界面联动：预览框实时刷新、托盘预览与看板定位")
    from ui.tray import create_badge_icon

    icons_ok = all(not create_badge_icon(n).pixmap(32, 32).isNull() for n in (0, 1, 3, 99, 150))
    check(icons_ok, "角标图标在 0/个位数/99+/超 99 条时均正常生成")
    form = window.import_form
    future_base = date.today() + timedelta(days=20)
    form.clear(case_name="预览测试案", title="上诉期届满", base_date=future_base, rule_id="direct_deadline")
    form.set_checked_days([7, 0])
    custom_day = date.today() + timedelta(days=5)
    form._custom_times = [custom_day.strftime("%Y-%m-%d") + " 14:30"]
    form._update_custom_list()
    entries = form.preview_entries()
    check(
        len(entries) == 3
        and form.preview_title.text() == "预计提醒时间预览（共 3 次）"
        and "提前 7 天" in form.preview_content.text()
        and "自定义" in form.preview_content.text()
        and "截止当天" in form.preview_content.text(),
        "预览框随提前天数与自定义时间实时刷新",
    )
    form._day_checks[0].setChecked(False)
    check(
        form.preview_title.text() == "预计提醒时间预览（共 2 次）"
        and "截止当天" not in form.preview_content.text(),
        "取消勾选提前天数后预览立即更新",
    )
    form.set_checked_days([])
    form._custom_times = []
    form._update_custom_list()
    check(
        form.preview_title.text() == "预计提醒时间预览（共 0 次）"
        and "请至少勾选一个提前天数或添加自定义时间" in form.preview_content.text(),
        "无任何提醒时间时预览框显示空状态提示",
    )

    today_iso = date.today().isoformat()
    reminder = db.add_reminder(
        {
            "case_name": "托盘预览案",
            "title": "今日开庭",
            "base_date": today_iso,
            "rule_id": "direct_deadline",
            "rule_name": "开庭传票/执行通知 → 直接使用抓取日期",
            "due_date": today_iso,
            "remind_days": [7, 3, 1, 0],
        },
        path=window.db_file,
    )
    rid = int(reminder["id"])
    window.refresh_board()
    model = window.tray.menu_model()
    check(
        window.tray.badge_count() >= 1
        and "今日" in window.tray.toolTip()
        and any(row["id"] == rid for row in model["rows"]),
        "看板刷新后同步托盘 Tooltip、角标数字与预览菜单",
    )
    check(window.tray._menu.actions() and model["header"].startswith("逾期 "), "托盘预览菜单包含统计摘要与操作项")
    window.focus_reminder(rid)
    check(
        window.stack.currentIndex() == 1
        and window.board_filter == "pending"
        and window.board_table.currentRow() >= 0
        and window.board_table.item(window.board_table.currentRow(), 1).text() == "托盘预览案",
        "点击托盘预览事项可直达提醒看板并定位高亮该行",
    )
    check(
        "打开主界面" in [a.text() for a in window.tray._menu.actions()]
        and "导入新材料" in [a.text() for a in window.tray._menu.actions()]
        and "退出程序" in [a.text() for a in window.tray._menu.actions()],
        "托盘预览菜单保留打开主界面/导入新材料/退出程序快捷操作",
    )


def _check_v110_ui(window) -> None:  # type: ignore[no-untyped-def]
    section("13. v1.1.0 体验升级：预览精确标注、顺延提示、排队弹窗、快照入口、看板兜底与小屏布局")
    from PySide6.QtCore import QDate, QPoint
    from PySide6.QtWidgets import QApplication, QPushButton

    form = window.import_form

    # ---- 顺延提示 + 一键顺延 ----
    form.clear(
        case_name="顺延测试案",
        title="上诉期届满",
        base_date=date(2026, 9, 16),
        rule_id="first_instance_judgment_appeal",
    )
    check(
        form.get_due_date() == "2026-10-01"
        and form.due_postpone_widget.isVisibleTo(form)
        and not form.btn_postpone_due.isHidden()
        and "原届满日为法定休假日，建议顺延至 2026-10-08（周四），请人工确认" in form.due_postpone_label.text(),
        "截止日落在法定休假日时给出顺延提示且不自动改写截止日",
    )
    form.btn_postpone_due.click()
    check(
        form.get_due_date() == "2026-10-08"
        and form.btn_postpone_due.isHidden()
        and "已按人工确认顺延" in form.due_postpone_label.text(),
        "点击「一键顺延」后截止日改为建议工作日并隐藏按钮",
    )
    form.base_date.setDate(QDate(2026, 9, 24))
    check(
        form.get_due_date() == "2026-10-09" and form.due_postpone_widget.isHidden(),
        "修改基准日后顺延覆盖失效并重新推演（工作日不提示）",
    )
    form.clear(case_name="周末测试案", title="开庭", base_date=date(2026, 10, 11), rule_id="direct_deadline")
    check(
        form.due_postpone_widget.isVisibleTo(form)
        and "原届满日为周日，建议顺延至 2026-10-12（周一），请人工确认" in form.due_postpone_label.text(),
        "截止日落在周末时给出顺延提示",
    )
    form.load_data(
        {
            "case_name": "编辑案",
            "title": "上诉期",
            "base_date": "2026-09-16",
            "rule_id": "first_instance_judgment_appeal",
            "rule_name": "一审判决书送达 → 上诉期届满",
            "due_date": "2026-10-08",
            "remind_days": [3, 0],
        },
        preserve_saved_due=True,
    )
    check(
        form.get_due_date() == "2026-10-08" and "已按人工确认顺延" in form.due_postpone_label.text(),
        "编辑已顺延提醒时保留原截止日不被静默改回",
    )

    # 从提取卡片新建：必须按基准日与规则重新推演，不能把基准日误当人工顺延结果
    window.current_doc = {"suggested_case_name": "回归测试案"}
    window.extraction_items = [
        {
            "date": "2026-12-08",
            "event_hint": "一审判决书送达",
            "suggested_rule_id": "first_instance_judgment_appeal",
            "suggested_rule_name": "一审判决书送达 → 上诉期届满",
            "source": "local",
            "raw": "2026年12月8日",
            "prefix": "",
            "suffix": "",
            "snippet": "送达判决书",
        }
    ]
    window._populate_date_cards()
    window._select_date_card(0)
    check(
        form.get_due_date() == "2026-12-23"
        and form._due_override is None
        and form.due_postpone_widget.isHidden(),
        "从日期卡片新建时按基准日 + 规则推演截止日，不误设人工顺延覆盖",
    )

    # ---- 预览框精确文案（界面） ----
    form.clear(case_name="今日案", title="今日到期", base_date=date.today(), rule_id="direct_deadline")
    form.set_checked_days([0])
    if datetime.now().hour >= 9:
        check("已过 09:00，保存后将立即提醒" in form.preview_content.text(), "预览框：当天节点已过 09:00 显示保存后立即提醒")
    else:
        check("截止当天" in form.preview_content.text(), "预览框：当天节点未到 09:00 正常显示")
    form.set_checked_days([7, 0])
    check(
        "（已过，将跳过）" in form.preview_content.text()
        and "将按规则跳过或立即提醒" not in form.preview_content.text(),
        "预览框：提前节点已过显示将跳过，不再使用模糊旧文案",
    )

    # ---- 看板「下次提醒」空值兜底 ----
    empty_task = db.add_reminder(
        {
            "case_name": "无后续节点案",
            "title": "无提醒节点",
            "base_date": "2027-06-01",
            "rule_id": "custom",
            "rule_name": "自定义日期",
            "due_date": "2027-06-01",
            "remind_days": [],
            "custom_reminders": [],
        },
        path=window.db_file,
    )
    window._set_board_filter("pending")
    if window.board_search.text():
        window.board_search.blockSignals(True)
        window.board_search.clear()
        window.board_search.blockSignals(False)
    window.refresh_board()
    row_idx = next((i for i, r in enumerate(window.board_rows) if int(r["id"]) == int(empty_task["id"])), -1)
    cell = window.board_table.item(row_idx, 5) if row_idx >= 0 else None
    check(
        cell is not None and cell.text() == "—" and cell.toolTip() == "无后续提醒",
        "看板「下次提醒」无后续节点时显示 — 且 Tooltip 为「无后续提醒」",
    )
    db.delete_reminder(int(empty_task["id"]), path=window.db_file)
    window.refresh_board()

    # ---- 快照备份入口与提示 ----
    check(
        not window.backup_include_config.isChecked()
        and "备份文件不含 API Key，可安全迁移" in window.backup_safe_hint.text()
        and any("一键备份快照" in b.text() for b in window.findChildren(QPushButton)),
        "设置页：默认不勾选配置、显示「备份文件不含 API Key，可安全迁移」与快照备份按钮",
    )

    # ---- 多条提醒排队弹窗 ----
    now = datetime.now().replace(microsecond=0)
    due_items = []
    for idx in range(2):
        created = db.add_reminder(
            {
                "case_name": f"排队测试案{idx + 1}",
                "title": f"到期事项{idx + 1}",
                "base_date": now.date().isoformat(),
                "rule_id": "direct_deadline",
                "rule_name": "开庭传票/执行通知 → 直接使用抓取日期",
                "due_date": now.date().isoformat(),
                "remind_days": [0],
            },
            now=now - timedelta(minutes=1),
            path=window.db_file,
        )
        due_items.append(db.get_reminder(int(created["id"]), now=now, path=window.db_file))
    check(len(due_items) == 2, "构造两条同时到期提醒用于排队弹窗测试")
    window._on_due(due_items)
    popup = window.popup
    check(
        popup is not None
        and len(window.popups) == 2
        and all(p is popup for p in window.popups.values())
        and popup.queue_size() == 2
        and popup.queue_position() == 1
        and not popup.queue_bar.isHidden()
        and popup.queue_label.text() == "待处理提醒 1 / 2",
        "多条到期提醒进入同一个排队弹窗（不叠弹），顶部显示 待处理提醒 1 / 2",
    )
    popup.btn_next.click()
    check(
        popup.queue_position() == 2
        and popup.queue_label.text() == "待处理提醒 2 / 2"
        and popup.case_label.text() == "排队测试案2",
        "弹窗可切换到下一条提醒",
    )
    popup.btn_prev.click()
    check(popup.queue_position() == 1 and popup.case_label.text() == "排队测试案1", "弹窗可切换回上一条提醒")
    popup.btn_complete.click()
    check(
        window.popup is popup
        and popup.queue_size() == 1
        and popup.queue_position() == 1
        and popup.case_label.text() == "排队测试案2"
        and popup.queue_bar.isHidden(),
        "处理完当前条自动切到下一条并隐藏队列条",
    )
    popup.reject()
    check(popup.is_alive() and window.popup is popup, "弹窗屏蔽 Esc / reject 关闭")
    extra = db.add_reminder(
        {
            "case_name": "排队测试案3",
            "title": "到期事项3",
            "base_date": now.date().isoformat(),
            "rule_id": "direct_deadline",
            "rule_name": "开庭传票/执行通知 → 直接使用抓取日期",
            "due_date": now.date().isoformat(),
            "remind_days": [0],
        },
        now=now - timedelta(minutes=1),
        path=window.db_file,
    )
    extra_item = db.get_reminder(int(extra["id"]), now=now, path=window.db_file)
    window._on_due([extra_item])
    check(
        window.popup is popup and popup.queue_size() == 2 and popup.queue_label.text() == "待处理提醒 1 / 2",
        "弹窗未关闭时新到期提醒追加到同一队列",
    )
    popup.btn_snooze_hour.click()
    check(popup.queue_size() == 1 and popup.case_label.text() == "排队测试案3", "延后当前条后自动切到下一条")
    popup.btn_complete.click()
    app = QApplication.instance()
    if app is not None:
        app.processEvents()
    check(window.popup is None and not window.popups and popup.queue_size() == 0, "队列全部处理完毕后弹窗关闭并清理")
    for item in db.list_reminders("pending", now=now + timedelta(days=1), path=window.db_file):
        if str(item.get("case_name", "")).startswith("排队测试案"):
            db.delete_reminder(int(item["id"]), path=window.db_file)
    window.notifier.clear_active()
    window.refresh_board()

    # ---- 小屏 / 高缩放布局 ----
    window.show()
    window.resize(980, 600)
    window._switch_tab(0)
    form.clear(
        case_name="布局测试案",
        title="小屏布局",
        base_date=date(2026, 9, 16),
        rule_id="first_instance_judgment_appeal",
    )
    form.set_checked_days([7, 3, 1, 0])
    if app is not None:
        app.processEvents()
    viewport = window.form_scroll.viewport()
    btn_right = form.btn_add_time.mapTo(viewport, QPoint(form.btn_add_time.width(), 0)).x()
    preview_right = form.preview_box.mapTo(viewport, QPoint(form.preview_box.width(), 0)).x()
    check(
        window.width() == 980
        and form.btn_add_time.width() >= 56
        and btn_right <= viewport.width() + 1
        and preview_right <= viewport.width() + 1,
        "980×600 小窗下「添加」按钮与预览框完整落在表单可视宽度内，无截断",
    )
    check(
        form.btn_postpone_due.isVisibleTo(window)
        and form.btn_postpone_due.width() >= form.btn_postpone_due.sizeHint().width() - 2,
        "小屏下「一键顺延」按钮保持完整尺寸",
    )
    window.resize(1200, 840)


def _check_permission_dialog_ui(window) -> None:  # type: ignore[no-untyped-def]
    section("12. 启动引导对话框与启动分支")
    import ui.main_window as main_window_module
    from ui.permission_dialog import PermissionDialog

    report = {
        "autostart": {"state": "disabled", "enabled": False, "detail": "未开启开机自启"},
        "notification": {"state": "unknown", "detail": "待确认通知权限"},
        "need_prompt": True,
    }
    dialog = PermissionDialog(window, report)
    check(
        dialog.auto_state_label.text().startswith("⚠️")
        and dialog.notif_state_label.text().startswith("ℹ️")
        and dialog.btn_autostart.isEnabled(),
        "引导对话框逐项展示 未开启 / 待确认 状态",
    )
    with mock.patch.object(config, "set_autostart", return_value=(True, "开机自启已开启")), mock.patch.object(
        config, "autostart_status", return_value={"state": "enabled", "enabled": True, "detail": "已开启"}
    ):
        dialog.btn_autostart.click()
    check(
        dialog.auto_state_label.text().startswith("✅")
        and not dialog.btn_autostart.isEnabled()
        and "已开启" in dialog.feedback_label.text(),
        "点击一键开启后实时刷新为已开启",
    )
    with mock.patch.object(config, "open_notification_settings", return_value=(True, "已打开系统通知设置")):
        dialog.btn_notif.click()
    check("系统设置" in dialog.feedback_label.text(), "点击打开系统设置给出操作反馈")
    dialog.chk_suppress.setChecked(True)
    dialog.accept()
    check(
        config.load_config()["permission_prompt_suppressed"] is True and dialog.suppressed_saved is True,
        "勾选「不再主动提示」关闭对话框后保存偏好",
    )
    config.update_config(permission_prompt_suppressed=False)

    base_cfg = dict(config.load_config())
    base_cfg["permission_prompt_suppressed"] = False
    with mock.patch.object(config, "load_config", return_value=base_cfg), mock.patch.object(
        config,
        "collect_permission_statuses",
        return_value={
            "autostart": {"state": "enabled", "enabled": True, "detail": "ok"},
            "notification": {"state": "enabled", "detail": "ok"},
            "need_prompt": False,
        },
    ), mock.patch.object(main_window_module, "PermissionDialog") as dlg_cls:
        window.maybe_show_permission_guide()
        check(dlg_cls.called is False, "启动检测两项均已开启时静默放行")
    with mock.patch.object(config, "load_config", return_value=base_cfg), mock.patch.object(
        config,
        "collect_permission_statuses",
        return_value={
            "autostart": {"state": "disabled", "enabled": False, "detail": "未开启"},
            "notification": {"state": "unknown", "detail": "待确认"},
            "need_prompt": True,
        },
    ), mock.patch.object(main_window_module, "PermissionDialog") as dlg_cls:
        window.maybe_show_permission_guide()
        check(dlg_cls.called is True, "启动检测存在未开启/待确认项时弹出引导对话框")


def check_theme_and_icons() -> None:
    section("8B. 双主题系统：Token 完整性、QSS 生成、配置持久化与图标资源")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication

    import ui.theme as theme

    check(
        theme.validate_theme_tokens() == []
        and theme.missing_tokens() == {}
        and isinstance(theme.LIGHT, theme.ThemeTokens)
        and isinstance(theme.DARK, theme.ThemeTokens),
        "浅色 / 深色主题使用统一 ThemeTokens 且 Token 完整、模板无缺失占位符",
    )
    required_ok = all(
        key in theme.LIGHT and key in theme.DARK and str(theme.LIGHT[key]).strip() and str(theme.DARK[key]).strip()
        for key in theme.REQUIRED_TOKEN_KEYS
    )
    color_re = re.compile(r"^#[0-9A-Fa-f]{6}$")
    color_ok = all(
        color_re.match(str(theme.TOKENS[name][key]))
        for name in ("light", "dark")
        for key in theme.COLOR_TOKEN_KEYS
    )
    check(
        required_ok and color_ok and len(theme.REQUIRED_SEMANTIC_KEYS) >= 20,
        "两套 ThemeTokens 均包含全部必需键（bg_canvas/bg_surface/bg_card/bg_selected/accent/danger/warning/success/distractor 等）且色值均为合法 #RRGGBB",
    )
    check(
        theme.LIGHT["bg_canvas"] == "#F8FAFD"
        and theme.LIGHT["bg_surface"] == "#F0F4F9"
        and theme.LIGHT["bg_card"] == "#FFFFFF"
        and theme.LIGHT["bg_selected"] == "#D3E3FD"
        and theme.LIGHT["accent"] == "#0B57D0"
        and theme.LIGHT["accent_text"] == "#FFFFFF"
        and theme.DARK["bg_canvas"] == "#131314"
        and theme.DARK["bg_surface"] == "#1E1F20"
        and theme.DARK["bg_card"] == "#1E1F20"
        and theme.DARK["bg_selected"] == "#004A77"
        and theme.DARK["accent"] == "#A8C7FA"
        and theme.DARK["accent_text"] == "#062E6F",
        "Gemini 浅色（温润纸感）/ 深色（温润深炭灰）核心色板符合约定",
    )
    check(
        theme.LIGHT["radius_dialog"] == "16px"
        and theme.LIGHT["radius_card"] == "12px"
        and theme.LIGHT["radius_control"] == "8px"
        and theme.LIGHT["radius_pill"] == "16px"
        and theme.DARK["radius_dialog"] == "16px",
        "圆角语言：弹窗/主容器 16px、卡片/预览框 12px、输入框/按钮 8px、胶囊 16px",
    )
    check(
        set(theme.THEME_MODES) == {"system", "light", "dark"}
        and theme.THEME_LABELS["system"] == "跟随系统"
        and theme.THEME_LABELS["light"] == "浅色"
        and theme.THEME_LABELS["dark"] == "深色",
        "主题模式包含 跟随系统 / 浅色 / 深色 三种",
    )
    light_qss = theme.build_main_qss("light")
    dark_qss = theme.build_main_qss("dark")
    check(
        all(color in light_qss for color in ("#F8FAFD", "#F0F4F9", "#FFFFFF", "#E1E3E1", "#1F1F1F", "#0B57D0", "#B3261E", "#8F5A00", "#146C2E"))
        and theme.LIGHT["success_fg"] == "#146C2E"
        and "$" not in light_qss,
        "浅色主题 QSS 生成正常且包含约定配色（无未替换 Token）",
    )
    check(
        all(color in dark_qss for color in ("#131314", "#1E1F20", "#282A2C", "#333537", "#2D2F31", "#E3E3E3", "#A8C7FA", "#F2B8B5", "#FDE293", "#A8DAB5"))
        and "$" not in dark_qss,
        "深色主题 QSS 生成正常且包含约定配色（无未替换 Token）",
    )
    check(
        "#F8FAFD" in theme.build_permission_qss("light")
        and "#131314" in theme.build_permission_qss("dark")
        and "#1E1F20" in theme.build_tray_menu_qss("dark"),
        "权限弹窗与托盘菜单 QSS 同步支持浅色 / 深色",
    )
    for theme_name in ("light", "dark"):
        qss = theme.build_main_qss(theme_name)
        cal_qss = theme.build_calendar_qss(theme_name)
        check(
            all(
                marker in qss
                for marker in (
                    "QMainWindow",
                    "QPushButton#navTab",
                    "QFrame#dateCard",
                    "QFrame#dueCard",
                    "QFrame#previewBox",
                    "QLineEdit",
                    "QTableWidget#boardTable",
                    "QScrollBar",
                    "QFrame#panelCard",
                )
            )
            and "QCalendarWidget" in cal_qss
            and "QToolButton" in cal_qss
            and "QCalendarWidget QAbstractItemView" in cal_qss
            and "$" not in cal_qss,
            f"{theme_name} 主题 QSS 覆盖主窗口、胶囊 Tab、卡片、输入框、表格、QCalendarWidget 与滚动条",
        )
    check(
        "border-radius: 16px" in light_qss
        and "border-radius: 12px" in light_qss
        and "border-radius: 8px" in light_qss
        and "border-radius: 16px" in light_qss
        and "width: 6px" in light_qss,
        "QSS 落实圆角层级与 6px 滚动条规范",
    )
    check(
        theme.normalize_mode("dark") == "dark"
        and theme.normalize_mode(" LIGHT ") == "light"
        and theme.normalize_mode("system") == "system"
        and theme.normalize_mode("invalid") == "system"
        and theme.normalize_mode(None) == "system",
        "主题模式归一化对非法值安全回退到「跟随系统」",
    )
    check(
        theme.resolve_theme("light") == "light"
        and theme.resolve_theme("dark") == "dark"
        and theme.resolve_theme("system") in ("light", "dark"),
        "主题解析：显式模式直接生效，跟随系统解析为浅色或深色",
    )
    check(
        theme.status_color("error", "light") == "#B3261E"
        and theme.status_color("error", "dark") == "#F2B8B5"
        and theme.status_color("success", "dark") == "#A8DAB5"
        and theme.urgency_colors("overdue", "dark")["bg"] == "#412423"
        and theme.alert_palette("today", "dark")["solid"] == "#3A3118"
        and theme.alert_palette("overdue", "light")["solid"] == "#F9DEDC"
        and theme.alert_palette("today", "light")["solid"] == "#FEF7E0",
        "状态语义色 / 紧急度 / 置顶弹窗语义横幅在双主题下映射正确",
    )

    # ---- 配置读写与持久化 ----
    check(config.DEFAULT_CONFIG.get("theme") == "system", "配置默认 theme 为 system（跟随系统）")
    cfg_dark = config.update_config(theme="dark")
    check(cfg_dark.get("theme") == "dark" and config.load_config().get("theme") == "dark", "主题配置 dark 写入并可回读持久化")
    config.update_config(theme="light")
    check(config.load_config().get("theme") == "light", "主题配置 light 写入并可回读持久化")
    config.update_config(theme="invalid-theme")
    check(config.load_config().get("theme") == "system", "配置中的非法主题值读取时回退为 system")
    config.update_config(theme="system")

    # ---- 图标文件存在且可正常加载 ----
    for rel in ("app.png", "app.ico", "app.icns"):
        asset = config.asset_path(rel)
        check(asset.exists() and asset.stat().st_size > 1000, f"应用图标资源存在：assets/{rel}")
    icon_names = (
        "upload", "import-check", "board", "settings", "delete", "clear",
        "search", "calendar", "clock", "sun", "moon", "tray", "check",
        "chevron-left", "chevron-right", "chevron-down", "eye", "copy", "open-external",
    )
    missing_svg = [n for n in icon_names if not config.asset_path("icons", f"{n}.svg").exists()]
    check(missing_svg == [], "界面线性 SVG 图标齐备（上传/核对/看板/设置/删除/清空/搜索/日历/时钟/主题/托盘/箭头/预览/复制/外链）")
    svg_ok = True
    for name in icon_names:
        text = config.asset_path("icons", f"{name}.svg").read_text(encoding="utf-8")
        if (
            'stroke-linecap="round"' not in text
            or 'stroke="currentColor"' not in text
            or "viewBox=" not in text
            or 'stroke-width="1.5"' not in text
        ):
            svg_ok = False
    for pre_colored in ("check-white.svg", "check-dark.svg", "calendar-light.svg", "calendar-dark.svg"):
        if not config.asset_path("icons", pre_colored).exists():
            svg_ok = False
    check(svg_ok, "SVG 图标统一使用 currentColor、1.5px 圆头描边规范，并备齐主题预着色图标")
    app = QApplication.instance() or QApplication([])
    master = QPixmap(str(config.asset_path("app.png")))
    check(not master.isNull() and master.width() == master.height() and master.width() >= 512, "app.png 可加载且为高分辨率方形主图标")
    from ui import tray as tray_module
    rendered_ok = True
    for name in icon_names:
        for theme_name in ("light", "dark"):
            pix = theme.icon_pixmap(name, size=18, theme_name=theme_name)
            if pix.isNull() or pix.width() <= 0:
                rendered_ok = False
    check(rendered_ok, "全部 SVG 图标在浅色 / 深色主题下均可渲染为有效位图")
    check(
        not theme.icon("sun", size=16, theme_name="dark").pixmap(16, 16).isNull()
        and not theme.icon("moon", size=16, theme_name="light").pixmap(16, 16).isNull()
        and not tray_module.create_app_icon(64).pixmap(32, 32).isNull()
        and not tray_module.create_tray_template_icon().pixmap(22, 22).isNull(),
        "主题切换图标、应用图标与托盘模板图标均可加载",
    )
    light_icon_img = theme.icon_pixmap("delete", size=18, theme_name="light").toImage()
    dark_icon_img = theme.icon_pixmap("delete", size=18, theme_name="dark").toImage()
    check(
        light_icon_img != dark_icon_img
        and theme.icon_pixmap("delete", size=18, theme_name="dark").cacheKey()
        != theme.icon_pixmap("delete", size=18, theme_name="light").cacheKey(),
        "线性图标随主题文字色重新着色",
    )
    check(app is not None, "离屏 QApplication 可用于图标渲染校验")


def _check_theme_ui(window) -> None:  # type: ignore[no-untyped-def]
    section("14. 外观主题切换：设置页分段控件、导航栏切换按钮与全界面即时生效")
    from PySide6.QtWidgets import QApplication

    import ui.theme as theme
    from ui.alert_popup import AlertPopup
    from ui.permission_dialog import PermissionDialog

    # 默认设置页与导航栏入口
    check(
        set(window.theme_buttons.keys()) == {"system", "light", "dark"}
        and [b.text() for b in window.theme_buttons.values()] == ["跟随系统", "浅色", "深色"]
        and hasattr(window, "btn_theme_toggle")
        and not window.btn_theme_toggle.icon().isNull()
        and all(not btn.icon().isNull() for btn in window.tab_buttons),
        "设置页顶部提供 3 项外观主题分段控件；导航栏含主题切换图标按钮与 Tab 线性图标",
    )
    check(
        "search" not in window._search_action.icon().name().lower()
        and not window._search_action.icon().isNull()
        and not window.drop_zone.icon_label.pixmap().isNull(),
        "搜索框与拖拽上传区已使用新版线性图标",
    )
    import sys as _sys

    _wicon = window.windowIcon()
    check(
        (_wicon.isNull() if _sys.platform == "darwin" else not _wicon.isNull()),
        "macOS 不在运行时覆盖 Dock 图标（沿用包内 app.icns 高清图标），其他平台正常设置窗口图标",
    )

    # 权限弹窗在浅色下创建，随后随主题切换即时更新
    report = {
        "autostart": {"state": "disabled", "enabled": False, "detail": "未开启"},
        "notification": {"state": "unknown", "detail": "待确认"},
        "need_prompt": True,
    }
    dlg = PermissionDialog(window, report)
    check("#F8FAFD" in dlg.styleSheet(), "浅色下权限弹窗使用浅色主题样式")

    reminder = db.add_reminder(
        {
            "case_name": "主题弹窗测试案",
            "title": "到期提醒",
            "base_date": date.today().isoformat(),
            "rule_id": "direct_deadline",
            "rule_name": "开庭传票/执行通知 → 直接使用抓取日期",
            "due_date": date.today().isoformat(),
            "remind_days": [0],
        },
        path=window.db_file,
    )
    item = db.get_reminder(int(reminder["id"]), path=window.db_file)
    popup = AlertPopup(item, window.notifier, now=datetime.now())
    popup_light_qss = popup.styleSheet()
    check("#FEF7E0" in popup_light_qss and "#F8FAFD" not in popup_light_qss, "浅色下置顶弹窗使用卡片底色 + 柔和语义色浅底横幅")

    # 切换为深色：窗口、看板、预览、托盘、权限弹窗、置顶弹窗同步生效
    window.apply_theme("dark")
    app = QApplication.instance()
    if app is not None:
        app.processEvents()
    tokens_dark = theme.current_tokens()
    check(
        config.load_config().get("theme") == "dark"
        and theme.current_theme() == "dark"
        and window.theme_mode == "dark"
        and window.styleSheet() == theme.build_main_qss("dark"),
        "切换到深色主题后配置持久化、主窗口样式即时更新",
    )
    check(
        window.theme_buttons["dark"].isChecked()
        and "浅色" in window.btn_theme_toggle.toolTip()
        and "#1E1F20" in window.tray._menu.styleSheet(),
        "深色下设置页分段控件选中「深色」、切换按钮提示切回浅色、托盘菜单同步深色",
    )
    check(
        "#131314" in dlg.styleSheet() and popup.styleSheet() != popup_light_qss and "#3A3118" in popup.styleSheet(),
        "深色下已打开的权限弹窗与置顶弹窗无需重启即时换肤",
    )
    form = window.import_form
    form.clear(case_name="主题预览案", title="预览", base_date=date.today(), rule_id="direct_deadline")
    form.set_checked_days([0])
    preview_ok = any(
        color in form.preview_content.text()
        for color in (tokens_dark["text"], tokens_dark["text_muted"], tokens_dark["warning"], tokens_dark["warning_text"])
    )
    banner_ok = any(
        color in window.banner_dot.styleSheet()
        for color in (
            tokens_dark["accent"],
            tokens_dark["success"],
            tokens_dark["danger"],
            tokens_dark["warning"],
            tokens_dark["text_muted"],
        )
    )
    check(
        preview_ok and banner_ok,
        "深色下表单预览富文本与状态横幅圆点使用深色主题 Token",
    )
    from PySide6.QtGui import QFont

    tabular = theme.tabular_font(window.board_table.font())
    check(
        isinstance(tabular, QFont) and tabular.family() == window.board_table.font().family(),
        "看板数字 / 日期列启用等宽数字字体封装（tnum）且不改变字体家族",
    )

    # 导航栏一键切换按钮：深色 -> 浅色
    window.btn_theme_toggle.click()
    if app is not None:
        app.processEvents()
    check(
        theme.current_theme() == "light"
        and window.theme_mode == "light"
        and config.load_config().get("theme") == "light"
        and "深色" in window.btn_theme_toggle.toolTip()
        and "#F8FAFD" in dlg.styleSheet()
        and "#FEF7E0" in popup.styleSheet(),
        "点击太阳按钮一键切回浅色，弹窗与托盘即时同步",
    )
    # 设置页分段控件：选择「跟随系统」与「深色」
    window.theme_buttons["system"].click()
    check(
        window.theme_mode == "system"
        and config.load_config().get("theme") == "system"
        and theme.current_theme() in ("light", "dark")
        and window.theme_buttons["system"].isChecked(),
        "设置页分段控件切换到「跟随系统」并持久化",
    )
    window.theme_buttons["dark"].click()
    check(theme.current_theme() == "dark" and window.theme_buttons["dark"].isChecked(), "设置页分段控件切换到「深色」即时生效")

    # 清理测试弹窗与数据
    popup.force_close()
    popup.deleteLater()
    dlg.close()
    dlg.deleteLater()
    db.delete_reminder(int(reminder["id"]), path=window.db_file)
    window.refresh_board()
    window.apply_theme("system")
    if app is not None:
        app.processEvents()



def _check_redesign_ui(window) -> None:  # type: ignore[no-untyped-def]
    section("15. Gemini 极简重绘：胶囊导航、截止日期高光卡片、提醒胶囊、日历控件与原文预览")
    from PySide6.QtCore import QDate, QDateTime, QTime
    from PySide6.QtWidgets import QApplication, QFrame

    import ui.theme as theme
    from ui.date_inputs import NoWheelDateEdit, NoWheelDateTimeEdit
    from ui.import_tab import SourcePreviewDialog, build_preview_html, build_reminder_preview

    window.apply_theme("light")
    app = QApplication.instance()
    if app is not None:
        app.processEvents()

    nav = window.findChild(QFrame, "navCapsule")
    check(
        nav is not None
        and all(btn.objectName() == "navTab" and btn.isCheckable() for btn in window.tab_buttons)
        and window.header_summary_label.objectName() == "summaryPill"
        and "逾期" in window.header_summary_label.text()
        and window.btn_theme_toggle.objectName() == "themeToggle",
        "顶部为居中胶囊分段导航，右侧为轻量统计胶囊与太阳/月亮按钮",
    )

    form = window.import_form
    check(
        form.due_card.objectName() == "dueCard"
        and form.due_badge_label.objectName() == "dueBadge"
        and form.due_badge_label.text() == "建议值，需人工确认"
        and form.preview_box.objectName() == "previewBox",
        "截止日期为独立高光子卡片（大号日期 + 建议值胶囊），预计提醒预览为独立容器",
    )
    check(
        bool(form._day_checks)
        and all(cb.objectName() == "dayChip" and cb.isCheckable() for cb in form._day_checks.values()),
        "提前提醒天数为可点击胶囊 Chip 样式（保留 QCheckBox 勾选语义）",
    )
    check(
        isinstance(form.base_date, NoWheelDateEdit)
        and isinstance(form.custom_dt_edit, NoWheelDateTimeEdit)
        and form.base_date.calendarPopup()
        and form.custom_dt_edit.calendarPopup(),
        "基准日期与自定义提醒时间启用点击展开日历（保留时间区段编辑）",
    )

    class _WheelProbe:
        def __init__(self) -> None:
            self.ignored = False

        def ignore(self) -> None:
            self.ignored = True

    before = form.base_date.date()
    probe = _WheelProbe()
    form.base_date.wheelEvent(probe)
    check(probe.ignored and form.base_date.date() == before, "日期输入框拦截滚轮事件，滚动页面不会误改日期")

    form.custom_dt_edit.setDateTime(QDateTime(QDate(2027, 3, 5), QTime(8, 15)))
    form.quick_time_buttons["17:30"].click()
    check(
        set(form.quick_time_buttons.keys()) == {"09:00", "14:00", "17:30"}
        and form.custom_dt_edit.time() == QTime(17, 30)
        and form.custom_dt_edit.date() == QDate(2027, 3, 5),
        "快捷时刻按钮（09:00 / 14:00 / 17:30）只填时刻并保留当前日期",
    )

    cal = form.base_date.calendarWidget()
    theme.apply_calendar_theme(cal, "light")
    light_cal_qss = cal.styleSheet()
    theme.apply_calendar_theme(cal, "dark")
    dark_cal_qss = cal.styleSheet()
    check(
        cal.verticalHeaderFormat() == cal.VerticalHeaderFormat.NoVerticalHeader
        and "QCalendarWidget" in light_cal_qss
        and "#F0F4F9" in light_cal_qss
        and "#1E1F20" in dark_cal_qss
        and light_cal_qss != dark_cal_qss,
        "日历弹窗隐藏左侧周数列，年月栏使用 bg_surface 并随浅/深主题切换",
    )

    now = datetime(2027, 1, 4, 10, 0, 0)
    future_entries = build_reminder_preview("2027-01-10", [7, 0], [], now=now)
    past_entries = build_reminder_preview("2027-01-02", [0], [], now=datetime(2027, 1, 2, 10, 0, 0))
    html_future = build_preview_html(future_entries)
    html_past = build_preview_html(past_entries)
    tokens_light = theme.tokens_for("light")
    check(
        "即将触发" in html_future
        and tokens_light["accent_soft"] in html_future
        and tokens_light["warning_bg"] in html_future
        and "已过，将跳过" in html_future
        and tokens_light["danger_bg"] in html_past
        and "立即提醒" in html_past,
        "预计提醒时间预览每条配状态小胶囊（即将触发 / 已过将跳过 / 立即提醒）",
    )

    items = [
        {
            "date": "2027-01-08",
            "raw": "2027年1月8日",
            "prefix": "定于",
            "suffix": "开庭",
            "snippet": "定于2027年1月8日开庭",
            "full_context": "定于2027年1月8日开庭",
            "full_prefix": "定于",
            "full_suffix": "开庭",
            "event_hint": "开庭传票",
            "suggested_rule_id": "direct_deadline",
            "suggested_rule_name": "开庭/执行通知（按通知日期）",
            "confidence": 0.84,
            "source": "local",
        },
        {
            "date": "2027-01-09",
            "raw": "2027年1月9日",
            "prefix": "前文",
            "suffix": "后文",
            "snippet": "前文2027年1月9日后文",
            "full_context": "前文2027年1月9日后文",
            "full_prefix": "前文",
            "full_suffix": "后文",
            "event_hint": "日期事项",
            "suggested_rule_id": "custom",
            "suggested_rule_name": "自定义日期",
            "confidence": 0.5,
            "source": "local",
        },
    ]
    window.current_doc = {"suggested_case_name": "重绘测试案", "text": "测试原文", "file_path": ""}
    window.extraction_items = [dict(i) for i in items]
    window.added_item_indices = set()
    window.selected_item_index = None
    window._list_cleared = False
    window._populate_date_cards()
    cards = window._date_card_widgets()
    check(
        len(cards) == 2
        and cards[0].accent_bar.objectName() == "dateCardBar"
        and cards[0].property("distractor") is False
        and cards[1].property("distractor") is True
        and cards[0].btn_preview_source.text() == "预览原文"
        and cards[0].btn_delete.objectName() == "cardDeleteButton",
        "日期卡片带左侧 3px 语义色条；低置信度通用日期自动弱化为干扰项，仍可点击/预览/删除",
    )
    dlg = SourcePreviewDialog(items[1], source_file="", case_name="重绘测试案", parent=window)
    plain = dlg.text_browser.toPlainText()
    check(
        dlg.objectName() == "sourcePreviewDialog"
        and dlg.btn_copy.text() == "复制原文"
        and dlg.btn_close.text() == "关闭"
        and "前文2027年1月9日后文" in plain,
        "原文预览弹窗完整展示扩展上下文并高亮目标日期，提供复制原文与关闭",
    )
    dlg.close()
    dlg.deleteLater()
    window.extraction_items = []
    window._populate_date_cards()
    window.apply_theme("system")
    if app is not None:
        app.processEvents()


def _check_email_ui(window) -> None:  # type: ignore[no-untyped-def]
    section("11. 邮件提醒：QQ/163 简化设置页、使用教程、测试邮件与弹窗后异步派发")
    import mailer
    from PySide6.QtWidgets import QApplication, QLabel, QLineEdit
    from ui import settings_tab
    from ui import theme

    app = QApplication.instance()
    labels = [lb.text() for lb in window.findChildren(QLabel)]
    preset_texts = [btn.text() for btn in window.email_preset_buttons.values()]
    check(
        "邮件提醒（可选）" in labels
        and preset_texts == ["QQ 邮箱", "163 邮箱"]
        and list(window.email_preset_buttons) == ["qq", "163"]
        and window.email_summary_check.isChecked()
        and window.email_password_edit.echoMode() == QLineEdit.EchoMode.Password
        and window.email_password_edit.placeholderText() == "请填写网页版生成的授权码，非登录密码"
        and "授权码" in window.backup_safe_hint.text()
        and not any(name in labels for name in ("SMTP 服务器", "端口", "加密方式", "收件邮箱")),
        "设置页「邮件提醒（可选）」仅保留 QQ / 163 两个邮箱类型与邮箱地址 / 授权码，移除服务器 / 端口 / 加密方式 / 收件邮箱表单",
    )
    check(
        not any(
            hasattr(window, attr)
            for attr in (
                "email_host_edit", "email_port_spin", "email_security_combo",
                "email_recipient_edit", "email_same_check",
            )
        )
        and not any("Outlook" in t or "自定义 SMTP" in t or "WORK" in t for t in preset_texts)
        and not any("Outlook" in text or "自定义 SMTP" in text for text in labels),
        "界面已移除 Outlook / 自定义 SMTP 预设及对应的服务器 / 端口 / 加密方式控件",
    )

    # ---- 使用教程弹窗：三部分文案与浅色 / 深色主题适配 ----
    guide = settings_tab.EmailGuideDialog(window)
    guide_text = guide.text_browser.toPlainText()
    required_guide = (
        settings_tab.EMAIL_GUIDE_SECTIONS[0],
        settings_tab.EMAIL_GUIDE_SECTIONS[1],
        settings_tab.EMAIL_GUIDE_SECTIONS[2],
        "桌面强置顶弹窗与提示音照常触发",
        "手机端兜底",
        "脱敏摘要",
        "同一提醒节点仅发送一次",
        "不随备份泄露",
        "POP3/IMAP/SMTP/Exchange/CardDAV/CalDAV 服务",
        "开启「IMAP/SMTP 服务」",
        "16 位授权码",
        "POP3/SMTP/IMAP",
        "授权密码",
        "发送测试邮件",
        "不影响本地提醒",
        "错误记录与排查",
        "app.log",
        "网络恢复说明",
        "不提供联网自动补发队列",
    )
    check(
        all(piece in guide_text for piece in required_guide) and guide.text_browser.isReadOnly(),
        "「使用教程」只读弹窗可正常创建，完整加载功能说明 / 如何开启 SMTP 授权并填写 / 断网或发送失败处理三部分文案",
    )
    check(
        guide.windowTitle() == settings_tab.EMAIL_GUIDE_TITLE
        and guide.styleSheet() == theme.build_main_qss(theme.current_theme()),
        "「使用教程」弹窗使用当前主题样式表（浅色 / 深色同步适配）",
    )
    light_guide_qss = theme.build_main_qss("light")
    dark_guide_qss = theme.build_main_qss("dark")
    with mock.patch.object(settings_tab.theme, "current_theme", return_value="dark"):
        dark_guide = settings_tab.EmailGuideDialog(window)
        dark_qss_ok = dark_guide.styleSheet() == dark_guide_qss
        dark_text_ok = all(piece in dark_guide.text_browser.toPlainText() for piece in settings_tab.EMAIL_GUIDE_SECTIONS)
        dark_guide.close()
        dark_guide.deleteLater()
    check(
        light_guide_qss != dark_guide_qss and dark_qss_ok and dark_text_ok
        and "#emailGuideDialog" in light_guide_qss and "#emailGuideDialog" in dark_guide_qss
        and "#emailGuideText" in light_guide_qss and "#emailGuideText" in dark_guide_qss,
        "教程弹窗在浅色与深色主题下均加载对应 QSS 与完整文案",
    )
    guide.close()
    guide.deleteLater()
    check(
        hasattr(window, "btn_email_guide") and window.btn_email_guide.text() == "使用教程",
        "「邮件提醒（可选）」卡片标题栏右侧提供 [使用教程] 按钮",
    )
    opened: list[int] = []

    def _fake_guide_exec(_dialog) -> int:  # type: ignore[no-untyped-def]
        opened.append(1)
        return 0

    with mock.patch.object(settings_tab.EmailGuideDialog, "exec", _fake_guide_exec):
        window.btn_email_guide.click()
        if app is not None:
            app.processEvents()
    check(opened == [1], "点击 [使用教程] 按钮可打开独立帮助弹窗")

    # ---- 预设切换与通道自动绑定 ----
    window.email_preset_buttons["163"].click()
    check(
        window._current_email_preset() == "163"
        and window.email_preset_buttons["163"].isChecked()
        and "smtp.163.com:465" in window.email_channel_hint.text()
        and "SSL/TLS" in window.email_channel_hint.text()
        and "自发自收" in window.email_channel_hint.text()
        and "授权码" in window.email_password_hint.text()
        and window.email_sender_edit.placeholderText() == "name@163.com",
        "选择 163 邮箱：后台自动绑定 smtp.163.com:465 SSL/TLS 并更新提示，无需手填服务器和端口",
    )
    window.email_preset_buttons["qq"].click()
    check(
        window._current_email_preset() == "qq"
        and window.email_preset_buttons["qq"].isChecked()
        and "smtp.qq.com:465" in window.email_channel_hint.text()
        and "SSL/TLS" in window.email_channel_hint.text()
        and "授权码" in window.email_password_hint.text()
        and window.email_sender_edit.placeholderText() == "name@qq.com",
        "选择 QQ 邮箱：后台自动绑定 smtp.qq.com:465 SSL/TLS 并提示填写授权码（非登录密码）",
    )
    window.email_show_password.setChecked(True)
    echo_normal = window.email_password_edit.echoMode() == QLineEdit.EchoMode.Normal
    window.email_show_password.setChecked(False)
    check(
        echo_normal and window.email_password_edit.echoMode() == QLineEdit.EchoMode.Password,
        "SMTP 授权码输入框支持显示 / 隐藏切换（默认遮蔽）",
    )

    window.email_preset_buttons["qq"].click()
    window.email_sender_edit.setText("lawyer@qq.com")
    window.email_password_edit.setText("qq-auth-secret")
    window.email_enable_check.setChecked(True)
    window.email_summary_check.setChecked(False)
    window._save_email_config()
    cfg = config.load_config()
    check(
        cfg["email_enabled"] is True
        and cfg["email_preset"] == "qq"
        and cfg["email_sender"] == "lawyer@qq.com"
        and cfg["email_password"] == "qq-auth-secret"
        and cfg["email_summary_only"] is False
        and not any(key in cfg for key in ("email_recipient", "email_smtp_host", "email_smtp_port", "email_security"))
        and "已保存" in window.email_status_label.text(),
        "「保存邮件配置」仅写入邮箱类型 / 邮箱地址 / 授权码 / 摘要开关并更新状态提示（默认自发自收）",
    )

    # 保存时配置不完整（开启但缺授权码）应拦截并温和提示
    window.email_password_edit.setText("")
    with mock.patch("ui.settings_tab.QMessageBox.warning") as m_warn:
        window._save_email_config()
    check(
        m_warn.called and "授权码" in window.email_status_label.text(),
        "开启邮件提醒但缺少授权码时拦截保存并给出温和提示",
    )
    window.email_password_edit.setText("qq-auth-secret")

    fail_text = "SMTP 认证失败（错误码 535）：请检查是否已在邮箱网页版开启 IMAP/SMTP 服务，并填写授权码（非登录密码）。"
    with mock.patch.object(mailer, "send_test_email", return_value=(False, fail_text)) as m_test:
        window._test_email()
        deadline = time.time() + 3
        while time.time() < deadline:
            if app is not None:
                app.processEvents()
            if (
                m_test.called
                and window._email_test_thread is None
                and window.btn_test_email.isEnabled()
                and "535" in window.email_status_label.text()
            ):
                break
            time.sleep(0.02)
    check(
        m_test.called
        and window.btn_test_email.isEnabled()
        and "535" in window.email_status_label.text()
        and "授权码" in window.email_status_label.text(),
        "「发送测试邮件」在后台线程执行，认证失败时反馈检查 SMTP 开关与授权码的提示且按钮恢复可用",
    )

    # ---- 到期提醒：先弹窗后异步发信，主线程不被阻塞 ----
    now = datetime.now().replace(microsecond=0)
    config.update_config(
        email_enabled=True,
        email_preset="qq",
        email_sender="lawyer@qq.com",
        email_password="qq-auth-secret",
        email_summary_only=True,
    )
    window.cfg = config.load_config()
    ok_reminder = db.add_reminder(
        {
            "case_name": "邮件异步测试案",
            "title": "一审判决上诉期届满",
            "base_date": now.date().isoformat(),
            "rule_id": "direct_deadline",
            "rule_name": "开庭传票/执行通知 → 直接使用抓取日期",
            "due_date": now.date().isoformat(),
            "remind_days": [0],
            "source_text": "原文ZQ-敏感原文不应进入摘要邮件",
            "note": "备注ZQ-敏感备注不应进入摘要邮件",
        },
        now=now - timedelta(minutes=1),
        path=window.db_file,
    )
    ok_id = int(ok_reminder["id"])
    due_now = [
        item
        for item in db.list_due_reminders(now=now, path=window.db_file)
        if int(item["id"]) == ok_id
    ]
    check(len(due_now) == 1, "构造一条到期的邮件派发测试提醒")

    sent_calls: list[dict[str, object]] = []

    def _slow_send(settings, message, timeout=mailer.SMTP_TIMEOUT):  # type: ignore[no-untyped-def]
        time.sleep(1.2)  # 模拟慢速 SMTP：若主线程同步发送将被明显阻塞
        sent_calls.append(
            {
                "subject": str(message["Subject"]),
                "to": str(message["To"]),
                "timeout": timeout,
                "body": message.get_content(),
            }
        )

    status_rows: list[dict[str, object]] = []
    with mock.patch.object(mailer, "send_email", side_effect=_slow_send):
        started_at = time.time()
        window._on_due(due_now)
        elapsed = time.time() - started_at
        popup = window.popup
        popup_shown = (
            popup is not None
            and popup.isVisible()
            and popup.case_label.text() == "邮件异步测试案"
        )
        deadline = time.time() + 5
        while time.time() < deadline:
            if app is not None:
                app.processEvents()
            status_rows = db.list_task_email_status(ok_id, path=window.db_file)
            if sent_calls and status_rows and status_rows[0]["email_sent"]:
                break
            time.sleep(0.03)
        if app is not None:
            app.processEvents()
    check(
        popup_shown and elapsed < 0.8,
        "到达提醒时间点先立即弹出本地强置顶弹窗，主线程不被邮件发送阻塞",
    )
    check(
        len(sent_calls) == 1
        and sent_calls[0]["timeout"] == 15
        and sent_calls[0]["to"] == "lawyer@qq.com"
        and "邮件异步测试案" in str(sent_calls[0]["subject"])
        and "原文ZQ" not in str(sent_calls[0]["body"])
        and "备注ZQ" not in str(sent_calls[0]["body"]),
        "后台线程按摘要模式发送提醒邮件（timeout=15 秒，默认不含原文与备注，自发自收）",
    )
    check(
        len(status_rows) == 1
        and bool(status_rows[0]["email_sent"])
        and status_rows[0]["email_sent_at"]
        and "已发送" in window.email_status_label.text(),
        "发送成功后 email_sent 状态落库，并在设置页 / 状态栏给出温和提示",
    )

    # ---- 模拟 SMTP 超时：主线程与弹窗不受影响，状态正确落库 ----
    fail_reminder = db.add_reminder(
        {
            "case_name": "邮件超时兜底测试案",
            "title": "开庭传票",
            "base_date": now.date().isoformat(),
            "rule_id": "direct_deadline",
            "rule_name": "开庭传票/执行通知 → 直接使用抓取日期",
            "due_date": now.date().isoformat(),
            "remind_days": [0],
        },
        now=now - timedelta(minutes=1),
        path=window.db_file,
    )
    fail_id = int(fail_reminder["id"])
    due_fail = [
        item
        for item in db.list_due_reminders(now=now, path=window.db_file)
        if int(item["id"]) == fail_id
    ]
    fail_rows: list[dict[str, object]] = []
    with mock.patch.object(mailer, "send_email", side_effect=socket.timeout("timed out")):
        started_at = time.time()
        window._on_due(due_fail)
        fail_elapsed = time.time() - started_at
        deadline = time.time() + 5
        while time.time() < deadline:
            if app is not None:
                app.processEvents()
            fail_rows = db.list_task_email_status(fail_id, path=window.db_file)
            if fail_rows and fail_rows[0]["email_error"]:
                break
            time.sleep(0.03)
        if app is not None:
            app.processEvents()
    check(
        fail_elapsed < 0.8 and window.popup is not None and window.popup.isVisible(),
        "SMTP 异常 / 超时时主线程不崩溃，本地弹窗照常显示",
    )
    check(
        len(fail_rows) == 1
        and not bool(fail_rows[0]["email_sent"])
        and "超时" in str(fail_rows[0]["email_error"])
        and "qq-auth-secret" not in str(fail_rows[0]["email_error"])
        and ("未发送" in window.email_status_label.text() or "失败" in window.email_status_label.text()),
        "SMTP 超时后 email_sent=0、email_error 记录脱敏原因，界面给出温和提示",
    )

    window._close_all_popups()
    for rid in (ok_id, fail_id):
        db.delete_reminder(rid, path=window.db_file)
    if app is not None:
        app.processEvents()
    window.refresh_board()
    window._load_settings_into_ui()
    config.update_config(
        email_enabled=False,
        email_preset="qq",
        email_sender="",
        email_password="",
        email_summary_only=True,
        email_last_status="",
        email_last_message="",
        email_last_at="",
    )
    window.cfg = config.load_config()


def _check_email_log_ui(window) -> None:  # type: ignore[no-untyped-def]
    section("12. 邮件发送记录：入口、统计胶囊、筛选搜索、详情、CSV 导出、后台重试与清理")
    import mailer
    from PySide6.QtWidgets import QApplication, QLabel
    from ui import theme
    from ui.email_log_dialog import (
        CLEAR_OPTIONS,
        EMAIL_LOG_COLUMNS,
        EMAIL_LOG_FILTERS,
        EmailLogDetailDialog,
        EmailLogDialog,
    )

    app = QApplication.instance()
    check(
        hasattr(window, "btn_email_logs")
        and window.btn_email_logs.text() == "发送记录"
        and window.btn_email_logs.objectName() == "secondaryButton"
        and "痕迹" in window.btn_email_logs.toolTip(),
        "「邮件提醒（可选）」卡片标题栏提供 [发送记录] 按钮并说明可查看发送痕迹",
    )
    opened: list[int] = []

    def _fake_log_exec(_dialog) -> int:  # type: ignore[no-untyped-def]
        opened.append(1)
        return 0

    with mock.patch.object(EmailLogDialog, "exec", _fake_log_exec):
        window.btn_email_logs.click()
        if app is not None:
            app.processEvents()
    check(opened == [1], "点击 [发送记录] 按钮可打开独立「邮件发送记录」弹窗")

    # ---- 造三条不同状态的痕迹（唯一案件名，便于关键词断言） ----
    now = datetime.now().replace(microsecond=0)
    sent_id = db.add_email_log(
        reminder_id=701,
        node_key="due_day",
        case_name="痕迹界面甲案",
        event_title="上诉期届满",
        recipient="lawyer@qq.com",
        subject="[案件期限提醒] 今日截止：痕迹界面甲案 - 上诉期届满",
        status="sent",
        is_summary_only=True,
        created_at=now + timedelta(seconds=1),
        sent_at=now + timedelta(seconds=1),
        path=window.db_file,
    )
    failed_id = db.add_email_log(
        reminder_id=702,
        node_key="before_7d",
        case_name="痕迹界面乙案",
        event_title="举证期限届满",
        recipient="lawyer@qq.com",
        subject="[案件期限提醒] 剩余 7 天：痕迹界面乙案 - 举证期限届满",
        status="failed",
        is_summary_only=False,
        error_reason="SMTP 认证失败（错误码 535）：请检查是否已在邮箱网页版开启 IMAP/SMTP 服务，并填写授权码。",
        created_at=now + timedelta(seconds=2),
        path=window.db_file,
    )
    skipped_id = db.add_email_log(
        reminder_id=703,
        node_key="due_day",
        case_name="痕迹界面丙案",
        event_title="答辩期届满",
        recipient="lawyer@qq.com",
        subject="[案件期限提醒] 今日截止：痕迹界面丙案 - 答辩期届满",
        status="skipped",
        is_summary_only=True,
        error_reason="该节点已发送过，跳过重复发送",
        created_at=now + timedelta(seconds=3),
        path=window.db_file,
    )

    dialog = EmailLogDialog(window, db_file=window.db_file)
    stats = db.get_email_log_stats(path=window.db_file)
    check(
        dialog.objectName() == "emailLogDialog"
        and dialog.windowTitle() == "邮件发送记录"
        and dialog.styleSheet() == theme.build_main_qss(theme.current_theme()),
        "「邮件发送记录」弹窗可正常初始化并使用当前主题样式表",
    )
    check(
        list(dialog.filter_buttons) == [key for key, _text in EMAIL_LOG_FILTERS]
        and [btn.text() for btn in dialog.filter_buttons.values()]
        == ["全部", "已发送", "未发送(失败)", "已跳过"]
        and dialog.filter_buttons["all"].isChecked()
        and dialog.table.columnCount() == 7
        and [
            dialog.table.horizontalHeaderItem(col).text() for col in range(7)
        ]
        == list(EMAIL_LOG_COLUMNS)
        and "案件名称" in dialog.search_edit.placeholderText()
        and "收件邮箱" in dialog.search_edit.placeholderText(),
        "弹窗含 4 个状态筛选分段、7 列记录表格与关键词搜索框（状态 / 触发时间 / 案件·事项 / 收件邮箱 / 模式 / 原因 / 操作）",
    )
    check(
        dialog.pill_all.text() == f"全部 {stats['total']}"
        and dialog.pill_sent.text() == f"已发送 {stats['sent']}"
        and dialog.pill_failed.text() == f"未发送/失败 {stats['failed']}"
        and dialog.pill_skipped.text() == f"已跳过 {stats['skipped']}"
        and dialog.table.rowCount() == len(dialog._rows) == min(stats["total"], 500)
        and [int(r["id"]) for r in dialog._rows[:3]] == [skipped_id, failed_id, sent_id],
        "顶部统计胶囊「全部 · 已发送 · 未发送/失败 · 已跳过」与表格记录均按实际数据渲染且倒序排列",
    )
    check(
        set(dialog._retry_buttons)
        == {int(r["id"]) for r in dialog._rows if r["status"] == "failed"}
        and failed_id in dialog._retry_buttons
        and sent_id not in dialog._retry_buttons
        and skipped_id not in dialog._retry_buttons
        and dialog.btn_refresh.text() == "刷新"
        and dialog.btn_export_csv.text() == "导出 CSV"
        and dialog.btn_clear_logs.text() == "清理旧记录"
        and [label for label, _days in CLEAR_OPTIONS] == ["清理 30 天前", "清理 90 天前", "清理全部记录"],
        "仅 failed 记录提供行内 [重试发送] 按钮；底部提供 [刷新] / [导出 CSV] / [清理旧记录]（30 天 / 90 天 / 全部）",
    )

    # ---- 状态筛选切换 ----
    dialog.filter_buttons["failed"].click()
    if app is not None:
        app.processEvents()
    failed_ids = [int(r["id"]) for r in dialog._rows]
    failed_ok = (
        dialog._status_filter == "failed"
        and dialog.filter_buttons["failed"].isChecked()
        and failed_id in failed_ids
        and len(dialog._rows) == stats["failed"]
        and dialog.table.rowCount() == stats["failed"]
        and all(r["status"] == "failed" for r in dialog._rows)
    )
    dialog.filter_buttons["sent"].click()
    sent_ids = [int(r["id"]) for r in dialog._rows]
    sent_ok = (
        dialog._status_filter == "sent"
        and sent_id in sent_ids
        and len(dialog._rows) == stats["sent"]
        and all(r["status"] == "sent" for r in dialog._rows)
    )
    dialog.filter_buttons["skipped"].click()
    skipped_ids = [int(r["id"]) for r in dialog._rows]
    skipped_ok = (
        dialog._status_filter == "skipped"
        and skipped_id in skipped_ids
        and len(dialog._rows) == stats["skipped"]
        and all(r["status"] == "skipped" for r in dialog._rows)
    )
    dialog.filter_buttons["all"].click()
    check(
        failed_ok and sent_ok and skipped_ok
        and len(dialog._rows) == min(stats["total"], 500)
        and dialog.pill_all.text() == f"全部 {stats['total']}",
        "切换「全部 / 已发送 / 未发送(失败) / 已跳过」筛选时列表与行数正确联动",
    )

    # ---- 关键词搜索（案件名称 / 事项标题 / 收件邮箱 / 原因） ----
    dialog.search_edit.setText("痕迹界面乙案")
    if app is not None:
        app.processEvents()
    search_case = [int(r["id"]) for r in dialog._rows]
    dialog.search_edit.setText("535")
    search_reason = [int(r["id"]) for r in dialog._rows]
    dialog.search_edit.setText("lawyer@qq.com")
    search_recipient_ids = [int(r["id"]) for r in dialog._rows]
    dialog.search_edit.setText("举证期限")
    search_event = [int(r["id"]) for r in dialog._rows]
    dialog.search_edit.setText("不存在的关键词-zzz")
    no_match = dialog._rows == [] and dialog.table.rowCount() == 0 and "暂无" in dialog.feedback_label.text()
    dialog.search_edit.setText("")
    if app is not None:
        app.processEvents()
    check(
        search_case == [failed_id]
        and failed_id in search_reason
        and all("535" in str(r["error_reason"]) for r in db.list_email_logs(keyword="535", path=window.db_file))
        and {sent_id, failed_id, skipped_id} <= set(search_recipient_ids)
        and search_event == [failed_id]
        and no_match
        and len(dialog._rows) == min(stats["total"], 500),
        "搜索框按案件名称、事项标题、收件邮箱或失败原因即时筛选，无结果给出空状态，清空后恢复",
    )

    # ---- 双击行查看详情弹窗 ----
    detail_log = db.get_email_log(failed_id, path=window.db_file)
    assert detail_log is not None
    detail = EmailLogDetailDialog(dialog, detail_log)
    detail_labels = " ".join(lb.text() for lb in detail.findChildren(QLabel))
    check(
        detail.objectName() == "emailLogDetailDialog"
        and detail.styleSheet() == theme.build_main_qss(theme.current_theme())
        and "痕迹界面乙案" in detail_labels
        and "举证期限届满" in detail_labels
        and "未发送/失败" in detail_labels
        and "before_7d" in detail_labels
        and "完整" in detail_labels
        and "535" in detail_labels
        and "lawyer@qq.com" in detail_labels,
        "双击记录可查看痕迹详情弹窗（含状态、快照、节点、邮箱、模式、邮件标题与失败原因）",
    )
    detail.close()
    detail.deleteLater()

    # ---- 导出 CSV（当前筛选结果，UTF-8 带 BOM） ----
    csv_all = Path(_TMP.name) / "logs-all.csv"
    dialog.filter_buttons["all"].click()
    exported_all = dialog._write_csv(csv_all)
    csv_text = csv_all.read_text(encoding="utf-8-sig")
    csv_lines = [line for line in csv_text.splitlines() if line.strip()]
    dialog.filter_buttons["failed"].click()
    csv_failed = Path(_TMP.name) / "logs-failed.csv"
    exported_failed = dialog._write_csv(csv_failed)
    csv_failed_text = csv_failed.read_text(encoding="utf-8-sig")
    csv_failed_lines = [line for line in csv_failed_text.splitlines() if line.strip()]
    config.update_config(email_password="ui-csv-secret-xyz")
    dialog.filter_buttons["all"].click()
    dialog._write_csv(csv_all)
    csv_text_with_cfg = csv_all.read_text(encoding="utf-8-sig")
    config.update_config(email_password="")
    check(
        exported_all == len(dialog._rows)
        and csv_lines[0].startswith("序号,状态,触发时间,发送成功时间,案件名称,事项标题")
        and len(csv_lines) == exported_all + 1
        and "痕迹界面甲案" in csv_text
        and "lawyer@qq.com" in csv_text
        and "已发送" in csv_text
        and exported_failed == stats["failed"]
        and len(csv_failed_lines) == exported_failed + 1
        and "痕迹界面乙案" in csv_failed_text
        and "痕迹界面甲案" not in csv_failed_text
        and "ui-csv-secret-xyz" not in csv_text_with_cfg,
        "导出 CSV 按当前筛选结果写入（带表头与 BOM），包含状态 / 快照 / 原因且不含授权码",
    )

    # ---- 行内重试：后台线程执行，界面不阻塞 ----
    with mock.patch.object(
        mailer,
        "retry_email_log",
        return_value=(True, "重试发送成功，已发送至 lawyer@qq.com"),
    ) as m_retry:
        dialog._retry_log(failed_id)
        retry_waited = False
        deadline = time.time() + 3
        while time.time() < deadline:
            if app is not None:
                app.processEvents()
            if (
                m_retry.called
                and dialog._retry_thread is None
                and "重试发送成功" in dialog.feedback_label.text()
            ):
                retry_waited = True
                break
            time.sleep(0.02)
    check(
        retry_waited
        and m_retry.call_args.args[0] == failed_id
        and m_retry.call_args.kwargs.get("db_file") == window.db_file
        and failed_id in dialog._retry_buttons
        and dialog._retry_buttons[failed_id].isEnabled()
        and "重试发送成功" in dialog.feedback_label.text(),
        "[重试发送] 在后台线程调用重试并反馈结果，按钮状态恢复、不阻塞界面",
    )

    # ---- 清理旧记录（30 天 / 90 天 / 全部） ----
    old40_id = db.add_email_log(
        case_name="痕迹界面四十天案",
        status="sent",
        is_summary_only=True,
        created_at=now - timedelta(days=40),
        sent_at=now - timedelta(days=40),
        path=window.db_file,
    )
    recent20_id = db.add_email_log(
        case_name="痕迹界面二十天案",
        status="sent",
        is_summary_only=True,
        created_at=now - timedelta(days=20),
        sent_at=now - timedelta(days=20),
        path=window.db_file,
    )
    dialog.refresh_all()
    removed_30 = dialog._clear_logs_by_days(30)
    clear30_ok = (
        removed_30 == 1
        and db.get_email_log(old40_id, path=window.db_file) is None
        and db.get_email_log(recent20_id, path=window.db_file) is not None
        and db.get_email_log(failed_id, path=window.db_file) is not None
    )
    old100_id = db.add_email_log(
        case_name="痕迹界面百天案",
        status="sent",
        is_summary_only=True,
        created_at=now - timedelta(days=100),
        sent_at=now - timedelta(days=100),
        path=window.db_file,
    )
    dialog.refresh_all()
    removed_90 = dialog._clear_logs_by_days(90)
    clear90_ok = (
        removed_90 == 1
        and db.get_email_log(old100_id, path=window.db_file) is None
        and db.get_email_log(recent20_id, path=window.db_file) is not None
        and db.get_email_log(failed_id, path=window.db_file) is not None
    )
    removed_all = dialog._clear_logs_by_days(None)
    check(
        clear30_ok
        and clear90_ok
        and removed_all >= 2
        and db.get_email_log_stats(path=window.db_file)["total"] == 0
        and dialog.pill_all.text() == "全部 0"
        and dialog.table.rowCount() == 0
        and "已清理" in dialog.feedback_label.text()
        and "共删除" in dialog.feedback_label.text(),
        "清理旧记录支持 30 天前 / 90 天前 / 全部，清理后统计胶囊与表格立即刷新",
    )
    dialog.close()
    dialog.deleteLater()

    # ---- 浅色 / 深色主题样式均可渲染 ----
    light_qss = theme.build_main_qss("light")
    dark_qss = theme.build_main_qss("dark")
    with mock.patch.object(theme, "current_theme", return_value="dark"):
        dark_dialog = EmailLogDialog(window, db_file=window.db_file)
        dark_ok = dark_dialog.styleSheet() == dark_qss
        dark_dialog.close()
        dark_dialog.deleteLater()
    check(
        dark_ok
        and light_qss != dark_qss
        and all("#emailLogDialog" in qss for qss in (light_qss, dark_qss))
        and all("#emailLogTable" in qss for qss in (light_qss, dark_qss))
        and all("#logPillSent" in qss for qss in (light_qss, dark_qss))
        and all("#emailLogBox" in qss for qss in (light_qss, dark_qss))
        and theme.email_log_colors("sent") != theme.email_log_colors("failed")
        and theme.email_log_colors("sent", "dark") != theme.email_log_colors("sent", "light"),
        "「邮件发送记录」弹窗、表格、统计胶囊与状态徽章在浅色 / 深色双主题下均正确适配",
    )
    if app is not None:
        app.processEvents()


def check_ui_smoke() -> None:
    section("9. 界面模块导入与离屏实例化")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

    import notifier  # noqa: F401
    import ui.alert_popup as alert_popup
    import ui.board_tab as board_tab
    import ui.common as common
    import ui.import_tab as import_tab
    import ui.main_window as main_window
    import ui.settings_tab as settings_tab
    import ui.tray as tray

    check(hasattr(main_window, "MainWindow") and hasattr(alert_popup, "AlertPopup"), "主窗口与置顶弹窗模块可正常导入")
    check(
        hasattr(import_tab, "ImportTabMixin")
        and hasattr(board_tab, "BoardTabMixin")
        and hasattr(settings_tab, "SettingsTabMixin")
        and hasattr(common, "MAIN_QSS")
        and issubclass(main_window.MainWindow, import_tab.ImportTabMixin)
        and issubclass(main_window.MainWindow, board_tab.BoardTabMixin)
        and issubclass(main_window.MainWindow, settings_tab.SettingsTabMixin)
        and main_window.MainWindow._populate_board_table is board_tab.BoardTabMixin._populate_board_table
        and main_window.MainWindow._backup_now is settings_tab.SettingsTabMixin._backup_now
        and main_window.MainWindow._start_extraction is import_tab.ImportTabMixin._start_extraction,
        "主窗口按 Tab 拆分为三个 Mixin 模块（导入核对 / 提醒看板 / 设置与规则）并完整组合",
    )
    check(hasattr(tray, "TrayIcon") and hasattr(notifier, "ReminderNotifier"), "托盘与提醒调度模块可正常导入")
    app = QApplication.instance() or QApplication([])
    window = main_window.MainWindow(start_minimized=True, auto_start=False)
    check(window.windowTitle() != "" and window.stack.count() == 3, "离屏创建主窗口成功且包含 3 个标签页")
    try:
        _check_date_list_actions(window, QLabel, QMessageBox)
        _check_preview_and_tray_ui(window)
        _check_permission_dialog_ui(window)
        _check_v110_ui(window)
        _check_theme_ui(window)
        _check_redesign_ui(window)
        _check_email_ui(window)
        _check_email_log_ui(window)
    finally:
        window.shutdown()
        window.deleteLater()
        app.processEvents()
    check(True, "主窗口关闭与资源回收无异常")


def _check_date_list_actions(window, QLabel, QMessageBox) -> None:  # type: ignore[no-untyped-def]
    section("10. 导入核对：日期卡片直删与清空列表")
    items = [
        {
            "date": "2027-01-08",
            "raw": "2027年1月8日",
            "prefix": "定于",
            "suffix": "开庭",
            "snippet": "定于2027年1月8日开庭",
            "event_hint": "开庭传票",
            "suggested_rule_id": "direct_deadline",
            "suggested_rule_name": "开庭/执行通知（按通知日期）",
            "source": "local",
        },
        {
            "date": "2027-01-15",
            "raw": "2027年1月15日",
            "prefix": "",
            "suffix": "",
            "snippet": "上诉期至2027年1月15日届满",
            "event_hint": "上诉期届满",
            "suggested_rule_id": "first_instance_judgment_appeal",
            "suggested_rule_name": "一审判决书送达 → 上诉期届满",
            "source": "local",
        },
        {
            "date": "2027-02-20",
            "raw": "2027年2月20日",
            "prefix": "",
            "suffix": "",
            "snippet": "冻结期限至2027年2月20日",
            "event_hint": "冻结期满",
            "suggested_rule_id": "bank_deposit_freeze",
            "suggested_rule_name": "银行存款冻结 → 续冻提醒",
            "source": "llm",
        },
    ]

    def load_items() -> None:
        window.current_doc = {
            "suggested_case_name": "测试案件",
            "text": "测试原文",
            "file_path": "/tmp/test.pdf",
        }
        window.extraction_items = [dict(i) for i in items]
        window.added_item_indices = {1}
        window.selected_item_index = None
        window._list_cleared = False
        window._populate_date_cards()

    def empty_titles() -> list[str]:
        labels = window.date_container.findChildren(QLabel)
        return [lb.text() for lb in labels if lb.objectName() == "emptyTitle"]

    load_items()
    window._select_date_card(1)
    cards = window._date_card_widgets()
    check(len(cards) == 3 and all(c.btn_delete.toolTip() == "移除此条日期" for c in cards), "每条日期卡片均带直删按钮与提示")
    check(window.btn_clear_dates.text() == "清空列表" and window.btn_clear_dates.isEnabled(), "列表顶部存在可用的「清空列表」按钮")

    # 删除非当前选中项（最后一条）：选中项与右侧表单保持不变
    cards[2].btn_delete.click()
    window._date_card_widgets()
    check(
        len(window.extraction_items) == 2
        and window.selected_item_index == 1
        and window.import_form.title_edit.text() == "上诉期届满"
        and window.form_mode_label.text() == "已选日期 2 / 2"
        and window.added_item_indices == {1},
        "删除非选中卡片后，选中项、表单与「已加入」标记正确联动",
    )

    # 删除当前选中的最后一条：自动回退选中上一条并刷新表单
    cards = window._date_card_widgets()
    cards[1].btn_delete.click()
    check(
        len(window.extraction_items) == 1
        and window.selected_item_index == 0
        and window.import_form.title_edit.text() == "开庭传票"
        and window.form_mode_label.text() == "已选日期 1 / 1"
        and window.added_item_indices == set(),
        "删除当前选中项（末条）后自动选中上一条并刷新右侧表单",
    )

    # 删除当前选中的中间项：优先选中下一条
    load_items()
    window._select_date_card(1)
    window._remove_extraction_item(1)
    check(
        len(window.extraction_items) == 2
        and window.selected_item_index == 1
        and window.extraction_items[1]["date"] == "2027-02-20"
        and window.import_form.title_edit.text() == "冻结期满",
        "删除当前选中项（中间）后自动选中下一条并刷新右侧表单",
    )

    # 删空列表：清空表单、给出空状态、禁用清空按钮
    window._remove_extraction_item(0)
    window._remove_extraction_item(0)
    check(
        not window.extraction_items
        and window.selected_item_index is None
        and window.import_form.title_edit.text() == ""
        and window.import_form.case_edit.text() == ""
        and window.form_mode_label.text() == "手动新建"
        and "日期列表已清空" in empty_titles()
        and not window.btn_clear_dates.isEnabled(),
        "删空列表后清空右侧表单、显示空状态提示并禁用清空按钮",
    )

    # 清空列表：二次确认取消时保留，确认后清空
    load_items()
    window._select_date_card(0)
    with mock.patch("ui.main_window.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
        window._clear_extraction_items()
    check(len(window.extraction_items) == 3 and window.selected_item_index == 0, "「清空列表」二次确认取消时不做任何改动")
    with mock.patch("ui.main_window.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
        window._clear_extraction_items()
    check(
        not window.extraction_items
        and window.selected_item_index is None
        and window.import_form.title_edit.text() == ""
        and "日期列表已清空" in empty_titles()
        and not window.btn_clear_dates.isEnabled(),
        "「清空列表」确认后重置列表、表单与空状态",
    )

    # 重新导入后空状态标记被重置
    window.current_doc = {"suggested_case_name": "新案件", "text": "新原文", "file_path": "/tmp/new.pdf"}
    window.extraction_items = []
    window._list_cleared = False
    window._populate_date_cards()
    check("未识别到日期" in empty_titles(), "重新导入无日期材料时恢复「未识别到日期」提示")


def main() -> int:
    print("CaseDeadlineReminder 自检开始（使用临时数据目录，不触碰真实数据）")
    print("临时数据目录:", os.environ["CDR_DATA_DIR"])
    try:
        check_rules()
        check_db()
        check_snapshot_backup()
        check_email_reminders()
        check_email_logs()
        check_extractor()
        check_documents_and_llm()
        check_config_helpers()
        check_preview_logic()
        check_holiday_rules()
        check_tray_preview()
        check_permission_detection()
        check_theme_and_icons()
        check_ui_smoke()
    except Exception as exc:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        print(f"\n[FAIL] {exc}")
        print(f"已通过 {PASSED} 项，自检失败。")
        return 1
    finally:
        _TMP.cleanup()
    print(f"\n全部自检通过：{PASSED} 项。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
