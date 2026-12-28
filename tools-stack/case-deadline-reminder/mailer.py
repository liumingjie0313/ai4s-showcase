"""个人邮件提醒：QQ / 163 邮箱预设、摘要/完整正文构造、同步发送与后台异步派发。

设计要点（律所合规与稳定性）：
- 仅使用标准库 ``smtplib`` 与 ``email.message``，不引入额外依赖；
- 仅支持 QQ 邮箱（smtp.qq.com:465 SSL/TLS）与 163 邮箱（smtp.163.com:465 SSL/TLS），
  默认自发自收（发件箱 = 收件箱），界面无需填写服务器、端口与加密方式；
- 发送放在独立后台线程执行并设置 ``timeout=15`` 秒，断网、超时或授权码错误
  都不会阻塞弹窗与后台监控循环，失败仅记录脱敏原因；
- 发送状态按 ``reminder_id + node_key`` 落库，成功发信后同一节点不再重复发送。
"""
from __future__ import annotations

import logging
import re
import smtplib
import socket
import ssl
import threading
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

import config
import db

logger = logging.getLogger(__name__)

SMTP_TIMEOUT = 15
SUMMARY_DISCLAIMER = "建议值，请结合原始材料人工确认"
SOURCE_EXCERPT_LIMIT = 800
ERROR_TEXT_LIMIT = 200
DEFAULT_PRESET = "qq"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# 仅保留两个简洁预设：服务器 / 端口 / 加密方式由后台自动绑定
MAIL_PRESETS: dict[str, dict[str, Any]] = {
    "qq": {
        "key": "qq",
        "label": "QQ 邮箱",
        "host": "smtp.qq.com",
        "port": 465,
        "security": "ssl",
        "hint": "请填写邮箱网页版生成的 SMTP 授权码（非登录密码）",
    },
    "163": {
        "key": "163",
        "label": "163 邮箱",
        "host": "smtp.163.com",
        "port": 465,
        "security": "ssl",
        "hint": "请填写邮箱网页版生成的 SMTP 授权码（非登录密码）",
    },
}
EMAIL_PRESET_ORDER = ("qq", "163")
SECURITY_LABELS = {"ssl": "SSL/TLS (465)"}


# ---------------------------------------------------------------------------
# 配置读取、预设与校验
# ---------------------------------------------------------------------------
def coerce_preset(value: Any) -> str:
    """把配置中的邮箱类型归一为 qq / 163；旧版 outlook / custom 等一律回退为 QQ 邮箱。"""
    key = str(value or "").strip().lower()
    return key if key in MAIL_PRESETS else DEFAULT_PRESET


def preset_values(key: str) -> dict[str, Any]:
    """返回预设的服务器 / 端口 / 加密方式 / 提示文案。"""
    return dict(MAIL_PRESETS[coerce_preset(key)])


def get_settings(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """从配置字典（默认读取 config.json）归一出邮件发送设置；默认自发自收。"""
    source = dict(cfg) if isinstance(cfg, dict) else config.load_config()
    preset_key = coerce_preset(source.get("email_preset"))
    preset = MAIL_PRESETS[preset_key]
    sender = str(source.get("email_sender") or "").strip()
    return {
        "enabled": bool(source.get("email_enabled", False)),
        "preset": preset_key,
        "label": str(preset["label"]),
        "host": str(preset["host"]),
        "port": int(preset["port"]),
        "security": str(preset["security"]),
        "sender": sender,
        "password": str(source.get("email_password") or "").strip(),
        "recipient": sender,  # 固定自发自收：发件箱 = 收件箱
        "summary_only": bool(source.get("email_summary_only", True)),
    }


def is_valid_email(text: Any) -> bool:
    return bool(_EMAIL_RE.match(str(text or "").strip()))


def validate_settings(settings: dict[str, Any]) -> tuple[bool, str]:
    """校验邮件设置，返回 (是否有效, 面向用户的温和提示)。"""
    preset_key = str(settings.get("preset") or "").strip().lower()
    if preset_key not in MAIL_PRESETS:
        return False, "请选择邮箱类型：QQ 邮箱 或 163 邮箱。"
    sender = str(settings.get("sender") or "").strip()
    if not sender:
        return False, "请填写邮箱地址。"
    if not is_valid_email(sender):
        return False, "邮箱地址格式不正确，请填写完整的邮箱地址（如 name@qq.com 或 name@163.com）。"
    password = str(settings.get("password") or "").strip()
    if not password:
        return False, "请填写 SMTP 授权码（请填写网页版生成的授权码，非登录密码）。"
    return True, ""


# ---------------------------------------------------------------------------
# 正文构造
# ---------------------------------------------------------------------------
def reminder_urgency(due_date: Any, now: datetime | None = None) -> tuple[str, int]:
    """返回 (提醒文案, 剩余天数)：今日截止 / 已逾期 N 天 / 剩余 N 天。"""
    info = db.urgency_info(str(due_date or ""), "pending", now)
    days_left = int(info["days_left"])
    if days_left < 0:
        return f"已逾期 {abs(days_left)} 天", days_left
    if days_left == 0:
        return "今日截止", days_left
    return f"剩余 {days_left} 天", days_left


def build_email_subject(reminder: dict[str, Any], now: datetime | None = None) -> str:
    label, _days = reminder_urgency(reminder.get("due_date"), now)
    case_name = str(reminder.get("case_name") or "").strip() or "未命名案件"
    title = str(reminder.get("title") or "").strip() or "期限事项"
    return f"[案件期限提醒] {label}：{case_name} - {title}"


LOG_NODE_TEST = "test"
TEST_LOG_CASE_NAME = "测试邮件"
TEST_LOG_EVENT_TITLE = "邮箱配置验证"


def _reminder_snapshot(reminder: dict[str, Any], now: datetime) -> tuple[str, str, str]:
    """生成痕迹快照 (案件名称, 事项标题, 邮件标题)，不包含原文摘录与敏感备注。"""
    case_name = str(reminder.get("case_name") or "").strip() or "未命名案件"
    event_title = str(reminder.get("title") or "").strip() or "期限事项"
    try:
        subject = build_email_subject(reminder, now)
    except Exception:  # noqa: BLE001
        subject = f"[案件期限提醒] {case_name} - {event_title}"
    return case_name, event_title, subject


def record_email_log(
    *,
    reminder_id: int | None,
    node_key: str,
    case_name: str,
    event_title: str,
    recipient: str,
    subject: str,
    status: str,
    is_summary_only: bool,
    error_reason: str = "",
    created_at: datetime | str | None = None,
    sent_at: datetime | str | None = None,
    settings: dict[str, Any] | None = None,
    db_file: str | Path | None = None,
) -> int | None:
    """写入一条邮件发送痕迹（sent / failed / skipped）。

    合规底线：说明文字先脱敏授权码再落库；痕迹表只保存标题与摘要字段，不保存正文、
    原文摘录与敏感备注；任何写库异常都只记日志，绝不影响提醒与发信主流程。
    """
    safe_reason = redact_secret(error_reason, settings) if error_reason else ""
    try:
        return db.add_email_log(
            reminder_id=reminder_id,
            node_key=node_key,
            case_name=case_name,
            event_title=event_title,
            recipient=recipient,
            subject=subject,
            status=status,
            is_summary_only=is_summary_only,
            error_reason=safe_reason,
            created_at=created_at,
            sent_at=sent_at,
            path=db_file,
        )
    except Exception:  # noqa: BLE001 - 痕迹写库失败不能影响提醒与发信
        logger.exception("写入邮件发送痕迹失败（已忽略，不影响提醒）")
        return None


def _log_reminder_tasks(
    reminder: dict[str, Any],
    tasks: list[Any],
    status: str,
    settings: dict[str, Any],
    now: datetime,
    error_reason: str = "",
    db_file: str | Path | None = None,
) -> None:
    """按提醒节点逐条写入痕迹（tasks 可为止期任务字典或 node_key 字符串）。"""
    try:
        rid = int(reminder["id"])
    except (KeyError, TypeError, ValueError):
        return
    case_name, event_title, subject = _reminder_snapshot(reminder, now)
    recipient = str(settings.get("recipient") or settings.get("sender") or "").strip()
    summary_only = bool(settings.get("summary_only", True))
    seen: set[str] = set()
    for task in tasks or []:
        key = db.task_node_key(task) if isinstance(task, dict) else str(task or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        record_email_log(
            reminder_id=rid,
            node_key=key,
            case_name=case_name,
            event_title=event_title,
            recipient=recipient,
            subject=subject,
            status=status,
            is_summary_only=summary_only,
            error_reason=error_reason,
            created_at=now,
            sent_at=now if status == "sent" else None,
            settings=settings,
            db_file=db_file,
        )


def _excerpt(text: Any, limit: int = SOURCE_EXCERPT_LIMIT) -> str:
    value = str(text or "").strip()
    if not value:
        return "（无）"
    value = re.sub(r"\s+", " ", value)
    if len(value) > limit:
        return value[:limit] + "…（已截断）"
    return value


def build_email_body(
    reminder: dict[str, Any],
    now: datetime | None = None,
    summary_only: bool = True,
    tasks: list[dict[str, Any]] | None = None,
) -> str:
    """构造邮件正文。

    summary_only=True（默认，律所保密底线）：仅包含案件名称、事项标题、截止日期、
    剩余/逾期天数与确认提示，不含原文摘录、备注等敏感内容。
    summary_only=False：在摘要基础上附带原文摘录与备注。
    """
    now = now or datetime.now()
    label, _days = reminder_urgency(reminder.get("due_date"), now)
    case_name = str(reminder.get("case_name") or "").strip() or "未命名案件"
    title = str(reminder.get("title") or "").strip() or "期限事项"
    due_date = str(reminder.get("due_date") or "").strip() or "（未知）"
    node_labels: list[str] = []
    for task in tasks or []:
        node_label = str(task.get("label") or "").strip()
        if node_label and node_label not in node_labels:
            node_labels.append(node_label)
    node_text = "、".join(node_labels) or "到期提醒"
    rule_name = str(reminder.get("rule_name") or "").strip()

    lines = [
        f"【案件期限提醒】{SUMMARY_DISCLAIMER}",
        "",
        f"案件名称：{case_name}",
        f"事项标题：{title}",
        f"截止日期：{due_date}（{label}）",
        f"提醒节点：{node_text}",
    ]
    if rule_name:
        lines.append(f"推演规则：{rule_name}")
    lines.extend(
        [
            "",
            f"提示：以上期限由程序按内置规则自动推演，均为{SUMMARY_DISCLAIMER}。",
        ]
    )
    if summary_only:
        lines.extend(
            [
                "",
                "说明：为保护客户保密信息，本邮件仅发送摘要，不含原文摘录与敏感备注。",
                "如需附带原文与备注，可在「设置与规则 → 邮件提醒」中关闭摘要开关。",
            ]
        )
    else:
        source_text = str(reminder.get("source_text") or "")
        note = str(reminder.get("note") or "")
        source_file = str(reminder.get("source_file") or "")
        source_context = str(reminder.get("source_context") or "")
        lines.extend(
            [
                "",
                "—— 以下为原文摘录与备注（已关闭摘要模式）——",
                f"原文摘录：{_excerpt(source_text)}",
                f"备注：{note.strip() or '（无）'}",
            ]
        )
        if source_context.strip():
            lines.append(f"上下文：{_excerpt(source_context, 300)}")
        if source_file.strip():
            lines.append(f"来源文件：{source_file.strip()}")
    lines.extend(
        [
            "",
            "请打开「案件期限提醒」程序查看详情并标记处理状态；本邮件由系统自动发送，请勿直接回复。",
        ]
    )
    return "\n".join(lines)


def build_reminder_email(
    reminder: dict[str, Any],
    settings: dict[str, Any] | None = None,
    now: datetime | None = None,
    summary_only: bool | None = None,
    tasks: list[dict[str, Any]] | None = None,
) -> EmailMessage:
    """构造提醒邮件（EmailMessage）。settings 仅用于填写发件人 / 收件人，不参与正文脱敏判断。"""
    now = now or datetime.now()
    if summary_only is None:
        summary_only = bool((settings or {}).get("summary_only", True))
    msg = EmailMessage()
    msg["Subject"] = build_email_subject(reminder, now)
    if settings:
        sender = str(settings.get("sender") or "")
        if sender:
            msg["From"] = sender
            msg["To"] = str(settings.get("recipient") or sender)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="casedeadline.local")
    msg.set_content(
        build_email_body(reminder, now=now, summary_only=bool(summary_only), tasks=tasks)
    )
    return msg


def build_test_email(settings: dict[str, Any], now: datetime | None = None) -> EmailMessage:
    now = now or datetime.now()
    msg = EmailMessage()
    msg["Subject"] = "[案件期限提醒] 测试邮件（邮箱配置验证）"
    msg["From"] = str(settings.get("sender") or "")
    msg["To"] = str(settings.get("recipient") or settings.get("sender") or "")
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="casedeadline.local")
    host = str(settings.get("host") or "")
    port = settings.get("port") or ""
    security = str(settings.get("security") or "ssl")
    body = "\n".join(
        [
            "这是一封来自「案件期限提醒」的测试邮件，说明当前邮箱配置可以正常发信。",
            "",
            f"邮箱类型：{settings.get('label') or ''}",
            f"SMTP 服务器：{host}:{port}（{SECURITY_LABELS.get(security, security)}）",
            f"发件邮箱：{settings.get('sender')}",
            f"收件邮箱：{settings.get('recipient') or settings.get('sender')}（自发自收）",
            f"发送时间：{now.strftime(db.DT_FMT)}",
            f"内容模式：{'仅发送摘要（默认，推荐）' if settings.get('summary_only', True) else '附带原文摘录与备注'}",
            "",
            f"提示：所有推演结果均为{SUMMARY_DISCLAIMER}。",
            "若未收到测试邮件，请检查垃圾箱或将发件邮箱加入白名单。",
        ]
    )
    msg.set_content(body)
    return msg


# ---------------------------------------------------------------------------
# 错误脱敏与分类提示
# ---------------------------------------------------------------------------
def redact_secret(text: Any, settings: dict[str, Any] | None = None) -> str:
    """脱敏错误文本：替换授权码、折叠空白并限制长度，绝不把凭据写入日志。"""
    value = str(text or "").strip()
    password = str((settings or {}).get("password") or "")
    if password and len(password) >= 3:
        value = value.replace(password, "***")
    value = re.sub(r"\s+", " ", value)
    if len(value) > ERROR_TEXT_LIMIT:
        value = value[:ERROR_TEXT_LIMIT] + "…"
    return value


def describe_error(exc: BaseException, settings: dict[str, Any] | None = None) -> str:
    """把 SMTP 异常转成温和、可操作、已脱敏的中文提示。"""
    settings = settings or {}
    label = str(settings.get("label") or "").strip() or "QQ / 163 邮箱"
    host = str(settings.get("host") or "").strip()
    port = settings.get("port") or 465
    raw = redact_secret(exc, settings)
    smtp_code = getattr(exc, "smtp_code", None)
    is_auth = isinstance(exc, smtplib.SMTPAuthenticationError) or str(smtp_code) == "535"
    if is_auth:
        code = smtp_code or "535"
        return (
            f"SMTP 认证失败（错误码 {code}）：请检查是否已在邮箱网页版开启 IMAP/SMTP 服务，"
            "并填写网页版生成的授权码，而不是邮箱登录密码。QQ 邮箱授权码为 16 位字母数字，"
            "163 邮箱为「授权密码」；若授权码已失效或遗失，请重新生成后再试。"
        )
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return (
            f"连接或发送超时（超过 {SMTP_TIMEOUT} 秒）：请检查网络连接；"
            f"本次本地弹窗与提示音不受影响。"
        )
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return f"收件邮箱被服务器拒绝：{raw}。请检查邮箱地址是否正确。"
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return f"发件邮箱被服务器拒绝：{raw}。请检查邮箱地址是否与登录账号一致。"
    if isinstance(exc, (smtplib.SMTPConnectError, ssl.SSLError)):
        return (
            f"无法与{label}邮件服务器建立安全连接（{host}:{port}）：{raw}。"
            "请检查网络或稍后重试；本地弹窗不受影响。"
        )
    if isinstance(
        exc,
        (smtplib.SMTPServerDisconnected, ConnectionError, socket.gaierror, OSError),
    ):
        return (
            f"无法连接{label}邮件服务器（{host}:{port}）：可能是断网、网络限制或服务器暂时不可用"
            f"（{raw}）。本地弹窗不受影响。"
        )
    if isinstance(exc, smtplib.SMTPException):
        return f"SMTP 发送失败：{raw}"
    if isinstance(exc, ValueError):
        return f"邮件配置有误：{raw}"
    return f"邮件发送失败：{raw}"


# ---------------------------------------------------------------------------
# 同步发送（供后台线程与自检直接调用）
# ---------------------------------------------------------------------------
def send_email(
    settings: dict[str, Any],
    message: EmailMessage,
    timeout: int = SMTP_TIMEOUT,
) -> None:
    """使用标准库 smtplib 经 SSL/TLS 465 端口发送邮件。失败抛出原始异常。"""
    preset = MAIL_PRESETS[coerce_preset(settings.get("preset"))]
    host = str(settings.get("host") or preset["host"]).strip()
    port = int(settings.get("port") or preset["port"])
    sender = str(settings.get("sender") or "").strip()
    recipient = str(settings.get("recipient") or sender).strip()
    password = str(settings.get("password") or "")
    if not message.get("From"):
        message["From"] = sender
    if not message.get("To"):
        message["To"] = recipient
    if not message.get("Date"):
        message["Date"] = formatdate(localtime=True)
    if not message.get("Message-ID"):
        message["Message-ID"] = make_msgid(domain="casedeadline.local")
    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(host, port, timeout=timeout, context=context) as server:
        server.ehlo()
        if password:
            server.login(sender, password)
        server.send_message(message, from_addr=sender, to_addrs=[recipient])


def send_test_email(
    settings: dict[str, Any],
    timeout: int = SMTP_TIMEOUT,
    db_file: str | Path | None = None,
    log: bool = True,
) -> tuple[bool, str]:
    """同步发送测试邮件，返回 (是否成功, 脱敏后的提示)，并写入 email_logs 痕迹。

    - 配置不完整 → skipped；
    - 发送失败 / 超时 / 认证错误 → failed（仅记录脱敏原因，绝不写入授权码）；
    - 发送成功 → sent 并写入 sent_at。
    任何异常都不会向外抛出。
    """
    now = datetime.now().replace(microsecond=0)
    recipient = str(settings.get("recipient") or settings.get("sender") or "").strip()
    summary_only = bool(settings.get("summary_only", True))
    test_subject = "[案件期限提醒] 测试邮件（邮箱配置验证）"

    def _log_test(status: str, reason: str = "") -> None:
        if not log:
            return
        record_email_log(
            reminder_id=None,
            node_key=LOG_NODE_TEST,
            case_name=TEST_LOG_CASE_NAME,
            event_title=TEST_LOG_EVENT_TITLE,
            recipient=recipient,
            subject=test_subject,
            status=status,
            is_summary_only=summary_only,
            error_reason=reason,
            created_at=now,
            sent_at=now if status == "sent" else None,
            settings=settings,
            db_file=db_file,
        )

    ok, message = validate_settings(settings)
    if not ok:
        _log_test("skipped", f"邮箱配置不完整：{message}")
        return False, message
    try:
        msg = build_test_email(settings, now=now)
        send_email(settings, msg, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        safe = describe_error(exc, settings)
        logger.warning(
            "测试邮件发送失败（%s:%s）：%s",
            settings.get("host"),
            settings.get("port"),
            safe,
        )
        _log_test("failed", safe)
        return False, safe
    logger.info("测试邮件已发送至 %s（%s:%s）", settings.get("recipient"), settings.get("host"), settings.get("port"))
    _log_test("sent")
    return True, f"测试邮件已发送至 {settings.get('recipient')}，请查收（如未收到请检查垃圾箱或收件规则）。"


def send_reminder_emails_sync(
    reminders: list[dict[str, Any]] | None,
    settings: dict[str, Any] | None = None,
    now: datetime | None = None,
    db_file: str | Path | None = None,
) -> list[dict[str, Any]]:
    """同步为到期提醒发送邮件并落库状态与发送痕迹（供后台线程与自检调用）。

    - 同一提醒中多个到期节点合并为一封邮件，成功后逐节点标记 email_sent=1 并写 sent 痕迹；
    - 已发送过的节点（reminder_id + node_key）直接跳过，写 skipped 痕迹“该节点已发送过，跳过重复发送”；
    - 发送失败写 failed 痕迹（脱敏原因）并保留 email_error，绝不向外抛异常。
    """
    settings = settings or get_settings()
    now = (now or datetime.now()).replace(microsecond=0)
    results: list[dict[str, Any]] = []
    for reminder in reminders or []:
        try:
            rid = int(reminder["id"])
        except (KeyError, TypeError, ValueError):
            continue
        pending: list[tuple[dict[str, Any], str]] = []
        dedup_skipped: list[str] = []
        seen_keys: set[str] = set()
        for task in reminder.get("due_tasks") or []:
            key = db.task_node_key(task)
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            if task.get("email_sent"):
                dedup_skipped.append(key)
                continue
            try:
                if db.email_already_sent(rid, key, path=db_file):
                    dedup_skipped.append(key)
                    continue
            except Exception:  # noqa: BLE001 - 查询失败时宁可跳过也不重复轰炸
                logger.exception("查询邮件发送状态失败 #%s %s", rid, key)
                _log_reminder_tasks(
                    reminder,
                    [key],
                    "skipped",
                    settings,
                    now,
                    error_reason="查询邮件发送状态失败，已跳过以防重复发送",
                    db_file=db_file,
                )
                continue
            pending.append((task, key))
        if dedup_skipped:
            _log_reminder_tasks(
                reminder,
                dedup_skipped,
                "skipped",
                settings,
                now,
                error_reason="该节点已发送过，跳过重复发送",
                db_file=db_file,
            )
        if not pending:
            continue
        result: dict[str, Any] = {
            "kind": "reminder",
            "ok": False,
            "reminder_id": rid,
            "case_name": str(reminder.get("case_name") or ""),
            "task_keys": [key for _task, key in pending],
            "recipient": str(settings.get("recipient") or settings.get("sender") or ""),
            "message": "",
        }
        try:
            msg = build_reminder_email(
                reminder,
                settings=settings,
                now=now,
                summary_only=bool(settings.get("summary_only", True)),
                tasks=[task for task, _key in pending],
            )
            send_email(settings, msg, timeout=SMTP_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - 发信失败只记录，不影响主程序
            safe = describe_error(exc, settings)
            result["message"] = safe
            for task, key in pending:
                try:
                    db.mark_email_failed(
                        rid, key, safe, task_id=task.get("id"), now=now, path=db_file
                    )
                except Exception:  # noqa: BLE001
                    logger.exception("记录邮件发送失败状态出错 #%s", rid)
            _log_reminder_tasks(
                reminder,
                [task for task, _key in pending],
                "failed",
                settings,
                now,
                error_reason=safe,
                db_file=db_file,
            )
            logger.warning("提醒邮件发送失败 #%s %s：%s", rid, reminder.get("case_name"), safe)
            results.append(result)
            continue
        try:
            for task, key in pending:
                db.mark_email_sent(rid, key, task_id=task.get("id"), now=now, path=db_file)
        except Exception:  # noqa: BLE001
            logger.exception("邮件已发送但记录状态失败 #%s", rid)
        _log_reminder_tasks(
            reminder,
            [task for task, _key in pending],
            "sent",
            settings,
            now,
            db_file=db_file,
        )
        result["ok"] = True
        result["message"] = f"提醒邮件已发送至 {settings.get('recipient') or settings.get('sender')}"
        logger.info(
            "提醒邮件已发送 #%s %s（节点：%s）",
            rid,
            reminder.get("case_name"),
            "、".join(result["task_keys"]),
        )
        results.append(result)
    return results


def retry_email_log(
    log_id: int,
    db_file: str | Path | None = None,
    now: datetime | None = None,
    settings: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """重试一条失败的邮件痕迹：成功后回写原记录（status=sent + sent_at），失败则更新脱敏原因。

    同步函数（由界面放到后台线程调用），任何异常都不会向外抛出。
    """
    try:
        log = db.get_email_log(int(log_id), path=db_file)
    except Exception as exc:  # noqa: BLE001
        logger.exception("读取邮件发送痕迹失败 #%s", log_id)
        return False, f"读取发送记录失败：{redact_secret(exc, settings)}"
    if not log:
        return False, "未找到对应的发送记录。"
    if str(log.get("status") or "") != "failed":
        return False, "仅「未发送/失败」的记录支持重试发送。"
    settings = settings or get_settings()
    ok_cfg, cfg_message = validate_settings(settings)
    if not ok_cfg:
        try:
            db.update_email_log(log_id, status="failed", error_reason=cfg_message, path=db_file)
        except Exception:  # noqa: BLE001
            logger.exception("更新邮件发送痕迹失败 #%s", log_id)
        return False, cfg_message
    stamp = (now or datetime.now()).replace(microsecond=0)
    node_key = str(log.get("node_key") or "").strip()
    reminder_id = log.get("reminder_id")
    # 隐私稳妥：当前默认摘要或原记录为摘要时，都按摘要模式发送
    summary_only = bool(settings.get("summary_only", True)) or bool(log.get("is_summary_only", True))
    try:
        if node_key == LOG_NODE_TEST:
            msg = build_test_email(settings, now=stamp)
        else:
            reminder = (
                db.get_reminder(int(reminder_id), path=db_file) if reminder_id is not None else None
            )
            if reminder is None:
                reason = "原提醒事项已删除或不存在，无法重试发送。"
                db.update_email_log(log_id, status="failed", error_reason=reason, path=db_file)
                return False, reason
            msg = build_reminder_email(
                reminder, settings=settings, now=stamp, summary_only=summary_only
            )
        send_email(settings, msg, timeout=SMTP_TIMEOUT)
    except Exception as exc:  # noqa: BLE001
        safe = describe_error(exc, settings)
        try:
            db.update_email_log(log_id, status="failed", error_reason=safe, path=db_file)
        except Exception:  # noqa: BLE001
            logger.exception("更新邮件发送痕迹失败 #%s", log_id)
        logger.warning("重试发送邮件失败 #%s：%s", log_id, safe)
        return False, f"重试发送失败：{safe}"
    subject = str(msg["Subject"])
    recipient = str(settings.get("recipient") or settings.get("sender") or "").strip()
    try:
        db.update_email_log(
            log_id,
            status="sent",
            error_reason="",
            sent_at=stamp,
            subject=subject,
            recipient=recipient,
            path=db_file,
        )
    except Exception:  # noqa: BLE001
        logger.exception("重试成功但更新邮件发送痕迹失败 #%s", log_id)
    if reminder_id is not None and node_key and node_key != LOG_NODE_TEST:
        try:
            db.mark_email_sent(int(reminder_id), node_key, now=stamp, path=db_file)
        except Exception:  # noqa: BLE001
            logger.exception("重试成功后同步提醒节点发送状态失败 #%s", reminder_id)
    logger.info("重试发送邮件成功 #%s → %s", log_id, recipient)
    return True, f"重试发送成功，已发送至 {recipient}"


# ---------------------------------------------------------------------------
# 后台异步派发器（运行在 Qt 主线程，实际发送在守护线程）
# ---------------------------------------------------------------------------
class EmailCenter(QObject):
    """弹窗提醒后异步发送提醒邮件：立即返回，绝不阻塞弹窗与监控循环。"""

    result = Signal(dict)  # {"kind": "reminder", "ok": bool, "reminder_id": int, "message": str, ...}

    def __init__(self, db_file: str | Path | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.db_file = db_file
        self._lock = threading.Lock()
        self._inflight: set[tuple[int, str]] = set()

    def dispatch_reminders(
        self,
        reminders: list[dict[str, Any]] | None,
        now: datetime | None = None,
    ) -> int:
        """为到期提醒启动后台发信线程并立即返回线程数；任何异常都不会向外抛出。"""
        started = 0
        try:
            settings = get_settings()
            stamp = (now or datetime.now()).replace(microsecond=0)
            if not settings["enabled"]:
                # 应发未发：总开关关闭时留下 skipped 痕迹，便于回溯“为什么没有发邮件”
                self._log_skipped(
                    reminders,
                    "未开启邮件总开关（仅本地弹窗提醒）",
                    settings,
                    stamp,
                )
                return 0
            ok, message = validate_settings(settings)
            if not ok:
                logger.warning("邮件提醒已开启但配置不完整，本次未发送：%s", message)
                self._log_skipped(
                    reminders,
                    f"邮箱配置不完整：{message}",
                    settings,
                    stamp,
                )
                for reminder in reminders or []:
                    try:
                        self.result.emit(
                            {
                                "kind": "reminder",
                                "ok": False,
                                "reminder_id": int(reminder.get("id")),
                                "recipient": settings.get("recipient") or "",
                                "message": f"{message}本地弹窗不受影响。",
                            }
                        )
                    except Exception:  # noqa: BLE001
                        pass
                return 0
            for reminder in reminders or []:
                try:
                    rid = int(reminder["id"])
                except (KeyError, TypeError, ValueError):
                    continue
                thread = threading.Thread(
                    target=self._worker,
                    args=(reminder, settings, now),
                    name=f"cdr-email-{rid}",
                    daemon=True,
                )
                thread.start()
                started += 1
            return started
        except Exception:  # noqa: BLE001 - 派发失败绝不影响弹窗与主循环
            logger.exception("派发提醒邮件异常（已忽略，不影响本地弹窗）")
            return started

    def _log_skipped(
        self,
        reminders: list[dict[str, Any]] | None,
        reason: str,
        settings: dict[str, Any],
        now: datetime | None = None,
    ) -> None:
        """写入 skipped 痕迹（未开启总开关 / 配置不完整 / 防重跳过滤）。"""
        stamp = (now or datetime.now()).replace(microsecond=0)
        for reminder in reminders or []:
            try:
                tasks = [
                    task for task in (reminder.get("due_tasks") or []) if isinstance(task, dict)
                ]
                _log_reminder_tasks(
                    reminder,
                    tasks,
                    "skipped",
                    settings,
                    stamp,
                    error_reason=reason,
                    db_file=self.db_file,
                )
            except Exception:  # noqa: BLE001
                logger.exception("写入跳过发送痕迹失败")

    def _worker(
        self,
        reminder: dict[str, Any],
        settings: dict[str, Any],
        now: datetime | None,
    ) -> None:
        rid = int(reminder["id"])
        claimed: list[tuple[int, str]] = []
        try:
            pending: list[tuple[dict[str, Any], str]] = []
            dedup_tasks: list[dict[str, Any]] = []
            seen: set[str] = set()
            for task in reminder.get("due_tasks") or []:
                key = db.task_node_key(task)
                if not key or key in seen:
                    continue
                seen.add(key)
                if task.get("email_sent"):
                    dedup_tasks.append(task)
                    continue
                try:
                    if db.email_already_sent(rid, key, path=self.db_file):
                        dedup_tasks.append(task)
                        continue
                except Exception:  # noqa: BLE001
                    logger.exception("查询邮件发送状态失败 #%s %s", rid, key)
                    continue
                pending.append((task, key))
            if not pending:
                if dedup_tasks:
                    self._log_skipped(
                        [reminder],
                        "该节点已发送过，跳过重复发送",
                        settings,
                        now,
                    )
                return
            with self._lock:
                fresh = [(task, key) for task, key in pending if (rid, key) not in self._inflight]
                for _task, key in fresh:
                    self._inflight.add((rid, key))
                    claimed.append((rid, key))
            if not fresh:
                return
            if dedup_tasks:
                # 同一提醒里部分节点已发过、部分新到期：已发过的节点留下 skipped 痕迹
                self._log_skipped(
                    [{**reminder, "due_tasks": dedup_tasks}],
                    "该节点已发送过，跳过重复发送",
                    settings,
                    now,
                )
            results = send_reminder_emails_sync(
                [{**reminder, "due_tasks": [task for task, _key in fresh]}],
                settings=settings,
                now=now,
                db_file=self.db_file,
            )
            for result in results:
                try:
                    self.result.emit(result)
                except RuntimeError:
                    pass  # 窗口已销毁
        except Exception:  # noqa: BLE001 - 后台线程异常绝不影响主程序
            logger.exception("提醒邮件后台线程异常 #%s（已忽略）", rid)
        finally:
            if claimed:
                with self._lock:
                    for pair in claimed:
                        self._inflight.discard(pair)
