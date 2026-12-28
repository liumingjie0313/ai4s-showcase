"""SQLite 本地存储：初始化、结构迁移、提醒事项 CRUD、提醒任务调度、备份与恢复。

所有时间均使用本机本地时间（无时区偏移）存储：
- 日期：YYYY-MM-DD
- 时间：YYYY-MM-DD HH:MM:SS
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterator

from config import (
    APP_VERSION,
    DEFAULT_CONFIG,
    SECRET_CONFIG_KEYS,
    backups_dir,
    db_path,
    load_config,
    rules_path,
    update_config,
)
from rules import RULE_CUSTOM, RULE_NOTE, default_rules, get_rule, parse_iso_date

SCHEMA_VERSION = 3
DT_FMT = "%Y-%m-%d %H:%M:%S"
DATE_FMT = "%Y-%m-%d"
FOLLOWUP_HOUR = 9

logger = logging.getLogger(__name__)


class DatabaseError(RuntimeError):
    """数据库操作失败。"""


# ---------------------------------------------------------------------------
# 状态色（看板与弹窗共用）
# ---------------------------------------------------------------------------
URGENCY_STYLES: dict[str, dict[str, str]] = {
    "overdue": {
        "fg": "#7F1D1D",
        "bg": "#FEE2E2",
        "bar": "#7F1D1D",
        "solid": "#7F1D1D",
        "on_solid": "#FFFFFF",
        "soft": "#FCA5A5",
    },
    "today": {
        "fg": "#B91C1C",
        "bg": "#FEE2E2",
        "bar": "#DC2626",
        "solid": "#DC2626",
        "on_solid": "#FFFFFF",
        "soft": "#FECACA",
    },
    "urgent": {
        "fg": "#B91C1C",
        "bg": "#FEE2E2",
        "bar": "#DC2626",
        "solid": "#DC2626",
        "on_solid": "#FFFFFF",
        "soft": "#FECACA",
    },
    "soon3": {
        "fg": "#C2410C",
        "bg": "#FFEDD5",
        "bar": "#EA580C",
        "solid": "#EA580C",
        "on_solid": "#FFFFFF",
        "soft": "#FED7AA",
    },
    "soon7": {
        "fg": "#854D0E",
        "bg": "#FEF9C3",
        "bar": "#EAB308",
        "solid": "#FACC15",
        "on_solid": "#422006",
        "soft": "#FDE68A",
    },
    "later": {
        "fg": "#1D4ED8",
        "bg": "#DBEAFE",
        "bar": "#3B82F6",
        "solid": "#1D4ED8",
        "on_solid": "#FFFFFF",
        "soft": "#BFDBFE",
    },
    "completed": {
        "fg": "#4B5563",
        "bg": "#F3F4F6",
        "bar": "#9CA3AF",
        "solid": "#4B5563",
        "on_solid": "#FFFFFF",
        "soft": "#E5E7EB",
    },
}


def urgency_info(due_date: str | date, status: str = "pending", now: datetime | None = None) -> dict[str, Any]:
    """计算紧急度：逾期深红、今日/1天内红、3天内橙、7天内黄、之后蓝。"""
    now = now or datetime.now()
    due = parse_iso_date(due_date)
    days_left = (due - now.date()).days
    if status == "completed":
        key = "completed"
        label = "已完成"
    elif days_left < 0:
        key = "overdue"
        label = f"已逾期 {abs(days_left)} 天"
    elif days_left == 0:
        key = "today"
        label = "今天截止"
    elif days_left == 1:
        key = "urgent"
        label = "剩余 1 天"
    elif days_left <= 3:
        key = "soon3"
        label = f"剩余 {days_left} 天"
    elif days_left <= 7:
        key = "soon7"
        label = f"剩余 {days_left} 天"
    else:
        key = "later"
        label = f"剩余 {days_left} 天"
    style = URGENCY_STYLES[key]
    return {"key": key, "label": label, "days_left": days_left, **style}


# ---------------------------------------------------------------------------
# 时间与字段工具
# ---------------------------------------------------------------------------
def now_dt(now: datetime | None = None) -> datetime:
    value = now or datetime.now()
    return value.replace(microsecond=0)


def dt_str(value: datetime) -> str:
    return value.strftime(DT_FMT)


def parse_dt(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value.replace(microsecond=0)
    text = str(value).strip().replace("T", " ")
    for fmt in (DT_FMT, "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(microsecond=0)
        except ValueError:
            continue
    raise ValueError(f"无效时间: {value!r}")


def _normalize_remind_days(value: Any) -> list[int]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:  # noqa: BLE001
            value = [part.strip() for part in value.split(",") if part.strip()]
    if not isinstance(value, (list, tuple, set)):
        raise ValueError("提前提醒天数格式错误")
    days: list[int] = []
    for item in value:
        day = int(item)
        if day < 0 or day > 3650:
            raise ValueError("提前提醒天数需在 0–3650 之间")
        if day not in days:
            days.append(day)
    return sorted(days, reverse=True)


def _normalize_custom_reminders(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:  # noqa: BLE001
            value = [part.strip() for part in value.split(",") if part.strip()]
    if not isinstance(value, (list, tuple, set)):
        raise ValueError("自定义提醒时间格式错误")
    result: list[str] = []
    for item in value:
        try:
            dt = parse_dt(item)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"无效的自定义提醒时间: {item!r}") from exc
        text = dt_str(dt)
        if text not in result:
            result.append(text)
    return sorted(result)


def _remind_days_text(days: list[int]) -> str:
    if not days:
        return "无"
    return " / ".join("当天" if d == 0 else f"提前{d}天" for d in days)


# ---------------------------------------------------------------------------
# 连接与初始化
# ---------------------------------------------------------------------------
@contextmanager
def get_conn(path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    target = Path(path) if path else db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    try:
        yield conn
    finally:
        conn.close()


SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS reminders (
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
CREATE TABLE IF NOT EXISTS reminder_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reminder_id INTEGER NOT NULL REFERENCES reminders(id) ON DELETE CASCADE,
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
CREATE INDEX IF NOT EXISTS idx_tasks_due ON reminder_tasks(status, remind_at);
CREATE INDEX IF NOT EXISTS idx_tasks_reminder ON reminder_tasks(reminder_id, status);
CREATE INDEX IF NOT EXISTS idx_reminders_status_due ON reminders(status, due_date);
"""

# v3：邮件发送痕迹独立表（不影响原有提醒表与历史数据）
SCHEMA_V3 = """
CREATE TABLE IF NOT EXISTS email_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reminder_id INTEGER,
    node_key TEXT NOT NULL DEFAULT '',
    case_name TEXT NOT NULL DEFAULT '',
    event_title TEXT NOT NULL DEFAULT '',
    recipient TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'skipped',
    is_summary_only INTEGER NOT NULL DEFAULT 1,
    error_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    sent_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_email_logs_created ON email_logs(created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_email_logs_status ON email_logs(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_email_logs_reminder ON email_logs(reminder_id, node_key);
"""

# 用于在旧库/异常库上补齐缺失列
_REMINDER_COLUMNS: dict[str, str] = {
    "case_name": "TEXT NOT NULL DEFAULT ''",
    "title": "TEXT NOT NULL DEFAULT ''",
    "base_date": "TEXT NOT NULL DEFAULT ''",
    "rule_id": "TEXT NOT NULL DEFAULT 'custom'",
    "rule_name": "TEXT NOT NULL DEFAULT '自定义日期'",
    "due_date": "TEXT NOT NULL DEFAULT ''",
    "remind_days": "TEXT NOT NULL DEFAULT '[]'",
    "custom_reminders": "TEXT NOT NULL DEFAULT '[]'",
    "note": "TEXT NOT NULL DEFAULT ''",
    "source_file": "TEXT NOT NULL DEFAULT ''",
    "source_context": "TEXT NOT NULL DEFAULT ''",
    "source_text": "TEXT NOT NULL DEFAULT ''",
    "foreign_applied": "INTEGER NOT NULL DEFAULT 0",
    "rule_note": "TEXT NOT NULL DEFAULT '建议值，需人工确认'",
    "status": "TEXT NOT NULL DEFAULT 'pending'",
    "created_at": "TEXT NOT NULL DEFAULT ''",
    "updated_at": "TEXT NOT NULL DEFAULT ''",
    "completed_at": "TEXT",
    "next_remind_at": "TEXT",
}

_TASK_COLUMNS: dict[str, str] = {
    "reminder_id": "INTEGER NOT NULL DEFAULT 0",
    "kind": "TEXT NOT NULL DEFAULT 'advance'",
    "label": "TEXT NOT NULL DEFAULT ''",
    "remind_at": "TEXT NOT NULL DEFAULT ''",
    "status": "TEXT NOT NULL DEFAULT 'pending'",
    "created_at": "TEXT NOT NULL DEFAULT ''",
    "done_at": "TEXT",
    # v2：提醒节点键 + 邮件发送状态（平滑迁移，旧库由 _ensure_columns 补齐）
    "node_key": "TEXT NOT NULL DEFAULT ''",
    "email_sent": "INTEGER NOT NULL DEFAULT 0",
    "email_sent_at": "TEXT",
    "email_error": "TEXT",
}


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = _table_columns(conn, table)
    for name, ddl in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def init_db(path: str | Path | None = None) -> Path:
    """初始化数据库并执行结构迁移，可重复调用。"""
    target = Path(path) if path else db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with get_conn(target) as conn:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            pass
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version < 1:
            conn.executescript(SCHEMA_V1)
            version = 1
        # 兼容早期版本缺列的情况
        _ensure_columns(conn, "reminders", _REMINDER_COLUMNS)
        _ensure_columns(conn, "reminder_tasks", _TASK_COLUMNS)
        conn.executescript(SCHEMA_V1)
        if version < 2:
            # v2 迁移：为旧提醒任务补齐节点键（同一提醒 + 同一节点只发送一次邮件）
            conn.execute(
                "UPDATE reminder_tasks SET node_key = kind || ':' || remind_at "
                "WHERE COALESCE(node_key, '') = ''"
            )
            version = 2
        # v3：邮件发送痕迹独立表（幂等建表，不影响旧表与历史数据）
        conn.executescript(SCHEMA_V3)
        if version < 3:
            version = 3
        if version < SCHEMA_VERSION:
            # 后续版本迁移在此按版本号逐步执行
            version = SCHEMA_VERSION
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    return target


# ---------------------------------------------------------------------------
# 行转换
# ---------------------------------------------------------------------------
def _row_to_reminder(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    try:
        item["remind_days"] = _normalize_remind_days(item.get("remind_days", "[]"))
    except Exception:  # noqa: BLE001
        item["remind_days"] = []
    try:
        item["custom_reminders"] = _normalize_custom_reminders(item.get("custom_reminders", "[]"))
    except Exception:  # noqa: BLE001
        item["custom_reminders"] = []
    item["foreign_applied"] = bool(item.get("foreign_applied", 0))
    item["rule_note"] = item.get("rule_note") or RULE_NOTE
    item["status"] = item.get("status") or "pending"
    return item


def _decorate(item: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    urgency = urgency_info(item["due_date"], item["status"], now)
    item["urgency"] = urgency
    item["days_left"] = urgency["days_left"]
    item["remind_days_text"] = _remind_days_text(item.get("remind_days", []))
    return item


def _task_rows(conn: sqlite3.Connection, reminder_id: int, only_pending: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM reminder_tasks WHERE reminder_id = ?"
    params: list[Any] = [reminder_id]
    if only_pending:
        sql += " AND status = 'pending'"
    sql += " ORDER BY remind_at ASC, id ASC"
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def _fetch_reminder(conn: sqlite3.Connection, reminder_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
    if not row:
        return None
    item = _row_to_reminder(row)
    item["tasks"] = _task_rows(conn, reminder_id)
    return item


# ---------------------------------------------------------------------------
# 调度核心
# ---------------------------------------------------------------------------
def task_node_key(task: dict[str, Any]) -> str:
    """提醒节点键：优先使用持久化的 node_key，旧数据按 ``kind:remind_at`` 兜底。"""
    key = str(task.get("node_key") or "").strip()
    if key:
        return key
    return f"{task.get('kind') or 'advance'}:{task.get('remind_at') or ''}"


def _insert_task(
    conn: sqlite3.Connection,
    reminder_id: int,
    kind: str,
    label: str,
    remind_at: datetime,
    now: datetime,
    node_key: str = "",
) -> None:
    key = str(node_key or "").strip() or f"{kind}:{dt_str(remind_at)}"
    conn.execute(
        "INSERT INTO reminder_tasks (reminder_id, kind, label, remind_at, status, created_at, node_key) "
        "VALUES (?, ?, ?, ?, 'pending', ?, ?)",
        (reminder_id, kind, label, dt_str(remind_at), dt_str(now), key),
    )


def _refresh_next_remind(conn: sqlite3.Connection, reminder_id: int) -> None:
    row = conn.execute(
        "SELECT MIN(remind_at) AS nxt FROM reminder_tasks WHERE reminder_id = ? AND status = 'pending'",
        (reminder_id,),
    ).fetchone()
    nxt = row["nxt"] if row and row["nxt"] else None
    conn.execute("UPDATE reminders SET next_remind_at = ? WHERE id = ?", (nxt, reminder_id))


def _rebuild_schedule(conn: sqlite3.Connection, reminder_id: int, now: datetime) -> None:
    """根据截止日、提前天数与自定义时间点重建待触发任务（保留历史任务记录）。

    重建前后会沿用同一节点（node_key）已成功发送邮件的状态，避免编辑/重开后重复发信。
    """
    sent_map: dict[str, str] = {}
    for row in conn.execute(
        "SELECT node_key, email_sent_at FROM reminder_tasks "
        "WHERE reminder_id = ? AND email_sent = 1",
        (reminder_id,),
    ).fetchall():
        key = str(row["node_key"] or "").strip()
        if not key:
            continue
        sent_at = str(row["email_sent_at"] or "")
        if key not in sent_map or sent_at > sent_map[key]:
            sent_map[key] = sent_at
    conn.execute(
        "DELETE FROM reminder_tasks WHERE reminder_id = ? AND status = 'pending'", (reminder_id,)
    )
    row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
    if not row:
        return
    item = _row_to_reminder(row)
    if item["status"] != "pending":
        conn.execute("UPDATE reminders SET next_remind_at = NULL WHERE id = ?", (reminder_id,))
        return

    due = parse_iso_date(item["due_date"])
    today = now.date()
    nine = time(FOLLOWUP_HOUR, 0, 0)
    used_times: set[str] = set()

    # 1) 提前天数节点（每天 09:00；当天节点若已过 09:00 则立即触发）
    for days in item["remind_days"]:
        target_date = due - timedelta(days=days)
        if days == 0:
            if target_date < today:
                trigger = now
            elif target_date == today:
                trigger = datetime.combine(today, nine)
                if trigger <= now:
                    trigger = now
            else:
                trigger = datetime.combine(target_date, nine)
            kind = "due"
            label = "截止日当天" if trigger > now or target_date >= today else "截止日已逾期"
            if target_date < today:
                label = "截止日已逾期"
        else:
            trigger = datetime.combine(target_date, nine)
            if trigger <= now:
                continue  # 已经过去的提前节点不补弹，避免一次涌入大量历史提醒
            kind = "advance"
            label = f"提前 {days} 天"
        key = dt_str(trigger)
        if key in used_times:
            continue
        used_times.add(key)
        _insert_task(conn, reminder_id, kind, label, trigger, now)

    # 2) 自定义提醒时间点（已过去的不补弹）
    for text in item["custom_reminders"]:
        try:
            trigger = parse_dt(text)
        except Exception:  # noqa: BLE001
            logger.warning("忽略无效自定义提醒时间: %s", text)
            continue
        if trigger <= now:
            continue
        key = dt_str(trigger)
        if key in used_times:
            continue
        used_times.add(key)
        _insert_task(conn, reminder_id, "custom", "自定义提醒", trigger, now)

    # 3) 截止日已过且当前没有任何待触发任务时，立即补一条逾期提醒
    if due < today:
        has_immediate = any(
            parse_dt(key) <= now for key in used_times
        )
        if not has_immediate:
            _insert_task(
                conn,
                reminder_id,
                "overdue",
                "已逾期提醒",
                now,
                now,
                node_key=f"overdue:{item['due_date']}",
            )

    if sent_map:
        for key, sent_at in sent_map.items():
            conn.execute(
                "UPDATE reminder_tasks SET email_sent = 1, email_sent_at = ? "
                "WHERE reminder_id = ? AND node_key = ? AND email_sent = 0",
                (sent_at, reminder_id, key),
            )

    _refresh_next_remind(conn, reminder_id)


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------
def _normalize_payload(data: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    base = dict(existing or {})
    for key in (
        "case_name",
        "title",
        "base_date",
        "rule_id",
        "rule_name",
        "due_date",
        "remind_days",
        "custom_reminders",
        "note",
        "source_file",
        "source_context",
        "source_text",
        "foreign_applied",
        "rule_note",
    ):
        if key in data:
            base[key] = data[key]

    case_name = str(base.get("case_name", "")).strip()
    title = str(base.get("title", "")).strip()
    if not case_name:
        raise ValueError("案件名称不能为空")
    if not title:
        raise ValueError("事件标题不能为空")

    base_date = parse_iso_date(base.get("base_date") or base.get("due_date"))
    due_date = parse_iso_date(base.get("due_date") or base.get("base_date"))
    rule_id = str(base.get("rule_id") or RULE_CUSTOM).strip() or RULE_CUSTOM
    rule_name = str(base.get("rule_name") or "").strip()
    if not rule_name:
        try:
            rule_name = get_rule(rule_id)["name"]
        except Exception:  # noqa: BLE001
            rule_name = "自定义日期"

    return {
        "case_name": case_name,
        "title": title,
        "base_date": base_date.strftime(DATE_FMT),
        "due_date": due_date.strftime(DATE_FMT),
        "rule_id": rule_id,
        "rule_name": rule_name,
        "remind_days": json.dumps(_normalize_remind_days(base.get("remind_days", [])), ensure_ascii=False),
        "custom_reminders": json.dumps(
            _normalize_custom_reminders(base.get("custom_reminders", [])), ensure_ascii=False
        ),
        "note": str(base.get("note", "") or "").strip(),
        "source_file": str(base.get("source_file", "") or "").strip(),
        "source_context": str(base.get("source_context", "") or "").strip(),
        "source_text": str(base.get("source_text", "") or ""),
        "foreign_applied": 1 if base.get("foreign_applied") else 0,
        "rule_note": str(base.get("rule_note") or RULE_NOTE),
    }


def add_reminder(
    data: dict[str, Any],
    now: datetime | None = None,
    path: str | Path | None = None,
) -> dict[str, Any]:
    init_db(path)
    now = now_dt(now)
    payload = _normalize_payload(data)
    with get_conn(path) as conn:
        with conn:
            cur = conn.execute(
                """INSERT INTO reminders (
                    case_name, title, base_date, rule_id, rule_name, due_date,
                    remind_days, custom_reminders, note, source_file, source_context,
                    source_text, foreign_applied, rule_note, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                (
                    payload["case_name"],
                    payload["title"],
                    payload["base_date"],
                    payload["rule_id"],
                    payload["rule_name"],
                    payload["due_date"],
                    payload["remind_days"],
                    payload["custom_reminders"],
                    payload["note"],
                    payload["source_file"],
                    payload["source_context"],
                    payload["source_text"],
                    payload["foreign_applied"],
                    payload["rule_note"],
                    dt_str(now),
                    dt_str(now),
                ),
            )
            reminder_id = int(cur.lastrowid)
            _rebuild_schedule(conn, reminder_id, now)
        result = _fetch_reminder(conn, reminder_id)
    assert result is not None
    return _decorate(result, now)


def update_reminder(
    reminder_id: int,
    data: dict[str, Any],
    now: datetime | None = None,
    path: str | Path | None = None,
) -> dict[str, Any]:
    init_db(path)
    now = now_dt(now)
    with get_conn(path) as conn:
        with conn:
            row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            if not row:
                raise DatabaseError(f"提醒事项不存在: {reminder_id}")
            existing = _row_to_reminder(row)
            # 如果只改了规则 ID 没传 rule_name，自动补名称
            if "rule_id" in data and "rule_name" not in data:
                data = dict(data)
                data["rule_name"] = get_rule(str(data["rule_id"]))["name"]
            payload = _normalize_payload(data, existing)
            conn.execute(
                """UPDATE reminders SET
                    case_name = ?, title = ?, base_date = ?, rule_id = ?, rule_name = ?,
                    due_date = ?, remind_days = ?, custom_reminders = ?, note = ?,
                    source_file = ?, source_context = ?, source_text = ?,
                    foreign_applied = ?, rule_note = ?, updated_at = ?
                WHERE id = ?""",
                (
                    payload["case_name"],
                    payload["title"],
                    payload["base_date"],
                    payload["rule_id"],
                    payload["rule_name"],
                    payload["due_date"],
                    payload["remind_days"],
                    payload["custom_reminders"],
                    payload["note"],
                    payload["source_file"],
                    payload["source_context"],
                    payload["source_text"],
                    payload["foreign_applied"],
                    payload["rule_note"],
                    dt_str(now),
                    reminder_id,
                ),
            )
            if existing["status"] == "pending":
                _rebuild_schedule(conn, reminder_id, now)
            else:
                conn.execute(
                    "UPDATE reminder_tasks SET status = 'cancelled', done_at = ? "
                    "WHERE reminder_id = ? AND status = 'pending'",
                    (dt_str(now), reminder_id),
                )
                conn.execute(
                    "UPDATE reminders SET next_remind_at = NULL WHERE id = ?", (reminder_id,)
                )
        result = _fetch_reminder(conn, reminder_id)
    assert result is not None
    return _decorate(result, now)


def delete_reminder(reminder_id: int, path: str | Path | None = None) -> bool:
    init_db(path)
    with get_conn(path) as conn:
        with conn:
            cur = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
            return cur.rowcount > 0


def get_reminder(
    reminder_id: int,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> dict[str, Any] | None:
    init_db(path)
    with get_conn(path) as conn:
        item = _fetch_reminder(conn, reminder_id)
    if not item:
        return None
    item["pending_tasks"] = [t for t in item.get("tasks", []) if t["status"] == "pending"]
    return _decorate(item, now)


def complete_reminder(
    reminder_id: int,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> bool:
    init_db(path)
    now = now_dt(now)
    with get_conn(path) as conn:
        with conn:
            row = conn.execute("SELECT status FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            if not row:
                return False
            conn.execute(
                "UPDATE reminders SET status = 'completed', completed_at = ?, updated_at = ?, "
                "next_remind_at = NULL WHERE id = ?",
                (dt_str(now), dt_str(now), reminder_id),
            )
            conn.execute(
                "UPDATE reminder_tasks SET status = 'cancelled', done_at = ? "
                "WHERE reminder_id = ? AND status = 'pending'",
                (dt_str(now), reminder_id),
            )
            return True


def reopen_reminder(
    reminder_id: int,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> dict[str, Any]:
    init_db(path)
    now = now_dt(now)
    with get_conn(path) as conn:
        with conn:
            row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            if not row:
                raise DatabaseError(f"提醒事项不存在: {reminder_id}")
            conn.execute(
                "UPDATE reminders SET status = 'pending', completed_at = NULL, updated_at = ? WHERE id = ?",
                (dt_str(now), reminder_id),
            )
            _rebuild_schedule(conn, reminder_id, now)
        result = _fetch_reminder(conn, reminder_id)
    assert result is not None
    return _decorate(result, now)


def snooze_reminder(
    reminder_id: int,
    until: datetime,
    label: str = "延后提醒",
    now: datetime | None = None,
    path: str | Path | None = None,
) -> dict[str, Any]:
    """延后提醒：结束当前到期任务，新建一条 snooze 任务。"""
    init_db(path)
    now = now_dt(now)
    until = now_dt(until)
    if until <= now:
        raise ValueError("延后时间必须晚于当前时间")
    with get_conn(path) as conn:
        with conn:
            row = conn.execute("SELECT status FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            if not row:
                raise DatabaseError(f"提醒事项不存在: {reminder_id}")
            if row["status"] != "pending":
                raise DatabaseError("已完成的提醒不能延后")
            # 延后沿用被延后节点的 node_key：同一节点成功发信后延后不再重复发送
            due_rows = conn.execute(
                "SELECT * FROM reminder_tasks WHERE reminder_id = ? AND status = 'pending' "
                "AND remind_at <= ? ORDER BY remind_at DESC, id DESC",
                (reminder_id, dt_str(now)),
            ).fetchall()
            inherit_key = task_node_key(dict(due_rows[0])) if due_rows else ""
            conn.execute(
                "UPDATE reminder_tasks SET status = 'done', done_at = ? "
                "WHERE reminder_id = ? AND status = 'pending' AND remind_at <= ?",
                (dt_str(now), reminder_id, dt_str(now)),
            )
            _insert_task(
                conn, reminder_id, "snooze", label, until, now, node_key=inherit_key
            )
            conn.execute(
                "UPDATE reminders SET updated_at = ? WHERE id = ?", (dt_str(now), reminder_id)
            )
            _refresh_next_remind(conn, reminder_id)
        result = _fetch_reminder(conn, reminder_id)
    assert result is not None
    return _decorate(result, now)


def acknowledge_reminder(
    reminder_id: int,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> dict[str, Any]:
    """定位查看原文：确认当前到期任务；若已无后续节点，则安排次日 09:00 跟进。"""
    init_db(path)
    now = now_dt(now)
    with get_conn(path) as conn:
        with conn:
            row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            if not row:
                raise DatabaseError(f"提醒事项不存在: {reminder_id}")
            conn.execute(
                "UPDATE reminder_tasks SET status = 'done', done_at = ? "
                "WHERE reminder_id = ? AND status = 'pending' AND remind_at <= ?",
                (dt_str(now), reminder_id, dt_str(now)),
            )
            remaining = conn.execute(
                "SELECT COUNT(*) AS cnt FROM reminder_tasks WHERE reminder_id = ? AND status = 'pending'",
                (reminder_id,),
            ).fetchone()["cnt"]
            if row["status"] == "pending" and remaining == 0:
                follow = datetime.combine(now.date() + timedelta(days=1), time(FOLLOWUP_HOUR, 0, 0))
                _insert_task(conn, reminder_id, "followup", "后续跟进提醒", follow, now)
            conn.execute(
                "UPDATE reminders SET updated_at = ? WHERE id = ?", (dt_str(now), reminder_id)
            )
            _refresh_next_remind(conn, reminder_id)
        result = _fetch_reminder(conn, reminder_id)
    assert result is not None
    return _decorate(result, now)


# ---------------------------------------------------------------------------
# 邮件发送状态（按 reminder_id + node_key 去重）
# ---------------------------------------------------------------------------
EMAIL_ERROR_MAX_LEN = 300


def email_already_sent(
    reminder_id: int,
    node_key: str,
    path: str | Path | None = None,
) -> bool:
    """同一提醒的同一节点是否已成功发送过邮件。"""
    init_db(path)
    key = str(node_key or "").strip()
    if not key:
        return False
    with get_conn(path) as conn:
        row = conn.execute(
            "SELECT 1 FROM reminder_tasks WHERE reminder_id = ? AND node_key = ? "
            "AND email_sent = 1 LIMIT 1",
            (int(reminder_id), key),
        ).fetchone()
    return row is not None


def _update_email_state(
    reminder_id: int,
    node_key: str,
    *,
    sent: bool,
    error: str = "",
    task_id: int | None = None,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> None:
    init_db(path)
    stamp = dt_str(now_dt(now))
    key = str(node_key or "").strip()
    message = str(error or "").strip()[:EMAIL_ERROR_MAX_LEN]
    with get_conn(path) as conn:
        with conn:
            if sent:
                if key:
                    conn.execute(
                        "UPDATE reminder_tasks SET email_sent = 1, email_sent_at = ?, email_error = NULL "
                        "WHERE reminder_id = ? AND node_key = ?",
                        (stamp, int(reminder_id), key),
                    )
                elif task_id is not None:
                    conn.execute(
                        "UPDATE reminder_tasks SET email_sent = 1, email_sent_at = ?, email_error = NULL "
                        "WHERE id = ? AND reminder_id = ?",
                        (stamp, int(task_id), int(reminder_id)),
                    )
            else:
                if key:
                    conn.execute(
                        "UPDATE reminder_tasks SET email_sent = 0, email_error = ? "
                        "WHERE reminder_id = ? AND node_key = ?",
                        (message, int(reminder_id), key),
                    )
                elif task_id is not None:
                    conn.execute(
                        "UPDATE reminder_tasks SET email_error = ? WHERE id = ? AND reminder_id = ?",
                        (message, int(task_id), int(reminder_id)),
                    )


def mark_email_sent(
    reminder_id: int,
    node_key: str,
    task_id: int | None = None,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> None:
    """记录邮件发送成功：email_sent=1、email_sent_at=当前时间、清空 email_error。"""
    _update_email_state(
        reminder_id, node_key, sent=True, task_id=task_id, now=now, path=path
    )


def mark_email_failed(
    reminder_id: int,
    node_key: str,
    error: str,
    task_id: int | None = None,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> None:
    """记录邮件发送失败：保留 email_sent=0，并写入脱敏后的错误原因。"""
    _update_email_state(
        reminder_id, node_key, sent=False, error=error, task_id=task_id, now=now, path=path
    )


def list_task_email_status(
    reminder_id: int,
    path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """返回某提醒全部节点的邮件发送状态（按 remind_at 排序），便于排查与自检。"""
    init_db(path)
    with get_conn(path) as conn:
        rows = _task_rows(conn, int(reminder_id))
    for row in rows:
        row["node_key"] = task_node_key(row)
        row["email_sent"] = bool(row.get("email_sent"))
    return rows


# ---------------------------------------------------------------------------
# 邮件发送痕迹（email_logs：sent / failed / skipped）
# ---------------------------------------------------------------------------
EMAIL_LOG_STATUSES = ("sent", "failed", "skipped")
EMAIL_LOG_STATUS_LABELS = {"sent": "已发送", "failed": "未发送/失败", "skipped": "已跳过"}
EMAIL_LOG_REASON_MAX_LEN = 300


def _row_to_email_log(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["is_summary_only"] = bool(item.get("is_summary_only", 1))
    item["reminder_id"] = int(item["reminder_id"]) if item.get("reminder_id") is not None else None
    item["error_reason"] = str(item.get("error_reason") or "")
    return item


def add_email_log(
    reminder_id: int | None = None,
    node_key: str = "",
    case_name: str = "",
    event_title: str = "",
    recipient: str = "",
    subject: str = "",
    status: str = "skipped",
    is_summary_only: bool = True,
    error_reason: str = "",
    created_at: datetime | str | None = None,
    sent_at: datetime | str | None = None,
    path: str | Path | None = None,
) -> int:
    """写入一条邮件发送痕迹并返回自增 ID。

    - status 仅接受 sent / failed / skipped；
    - error_reason 自动截断，调用方必须传入已脱敏文本（严禁写入授权码 / API Key）。
    """
    init_db(path)
    state = str(status or "").strip().lower()
    if state not in EMAIL_LOG_STATUSES:
        state = "skipped"

    def _stamp(value: datetime | str | None) -> str | None:
        if value is None or value == "":
            return None
        if isinstance(value, datetime):
            return dt_str(value)
        return str(value).strip() or None

    created = _stamp(created_at) or dt_str(now_dt())
    sent = _stamp(sent_at)
    if state != "sent":
        sent = None
    reason = str(error_reason or "").strip()[:EMAIL_LOG_REASON_MAX_LEN]
    with get_conn(path) as conn:
        with conn:
            cursor = conn.execute(
                "INSERT INTO email_logs (reminder_id, node_key, case_name, event_title, recipient, "
                "subject, status, is_summary_only, error_reason, created_at, sent_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    int(reminder_id) if reminder_id is not None else None,
                    str(node_key or "").strip(),
                    str(case_name or "").strip(),
                    str(event_title or "").strip(),
                    str(recipient or "").strip(),
                    str(subject or "").strip(),
                    state,
                    1 if is_summary_only else 0,
                    reason,
                    created,
                    sent,
                ),
            )
            return int(cursor.lastrowid)


def get_email_log(log_id: int, path: str | Path | None = None) -> dict[str, Any] | None:
    init_db(path)
    with get_conn(path) as conn:
        row = conn.execute("SELECT * FROM email_logs WHERE id = ?", (int(log_id),)).fetchone()
    return _row_to_email_log(row) if row else None


def list_email_logs(
    status_filter: str | None = None,
    keyword: str | None = None,
    limit: int = 500,
    path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """按状态与关键词筛选邮件发送痕迹（按触发时间倒序）。"""
    init_db(path)
    sql = "SELECT * FROM email_logs WHERE 1 = 1"
    params: list[Any] = []
    state = str(status_filter or "").strip().lower()
    if state and state != "all":
        if state not in EMAIL_LOG_STATUSES:
            state = "failed"
        sql += " AND status = ?"
        params.append(state)
    text = str(keyword or "").strip().lower()
    if text:
        sql += (
            " AND (LOWER(case_name) LIKE ? OR LOWER(event_title) LIKE ? OR "
            "LOWER(recipient) LIKE ? OR LOWER(error_reason) LIKE ? OR "
            "LOWER(subject) LIKE ? OR LOWER(node_key) LIKE ?)"
        )
        like = f"%{text}%"
        params.extend([like] * 6)
    try:
        size = int(limit)
    except (TypeError, ValueError):
        size = 500
    size = max(1, min(size, 5000))
    sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
    params.append(size)
    with get_conn(path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_email_log(row) for row in rows]


def get_email_log_stats(path: str | Path | None = None) -> dict[str, int]:
    """统计全部 / 已发送 / 未发送(失败) / 已跳过 数量。"""
    init_db(path)
    with get_conn(path) as conn:
        row = conn.execute(
            """SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'sent' THEN 1 ELSE 0 END) AS sent,
                SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,
                SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) AS skipped
               FROM email_logs"""
        ).fetchone()
    return {key: int(row[key] or 0) for key in ("total", "sent", "failed", "skipped")}


def update_email_log(
    log_id: int,
    *,
    status: str | None = None,
    error_reason: str | None = None,
    sent_at: datetime | str | None = None,
    subject: str | None = None,
    recipient: str | None = None,
    path: str | Path | None = None,
) -> bool:
    """更新单条邮件痕迹（用于失败记录重试后回写结果）。"""
    init_db(path)
    fields: list[str] = []
    params: list[Any] = []
    if status is not None:
        state = str(status or "").strip().lower()
        if state not in EMAIL_LOG_STATUSES:
            state = "failed"
        fields.append("status = ?")
        params.append(state)
        if state == "sent" and error_reason is None:
            error_reason = ""
    if error_reason is not None:
        fields.append("error_reason = ?")
        params.append(str(error_reason or "").strip()[:EMAIL_LOG_REASON_MAX_LEN])
    if sent_at is not None:
        stamp = dt_str(sent_at) if isinstance(sent_at, datetime) else (str(sent_at).strip() or None)
        fields.append("sent_at = ?")
        params.append(stamp)
    if subject is not None:
        fields.append("subject = ?")
        params.append(str(subject or "").strip())
    if recipient is not None:
        fields.append("recipient = ?")
        params.append(str(recipient or "").strip())
    if not fields:
        return False
    params.append(int(log_id))
    with get_conn(path) as conn:
        with conn:
            cursor = conn.execute(f"UPDATE email_logs SET {', '.join(fields)} WHERE id = ?", params)
            return cursor.rowcount > 0


def delete_email_log(log_id: int, path: str | Path | None = None) -> bool:
    init_db(path)
    with get_conn(path) as conn:
        with conn:
            cursor = conn.execute("DELETE FROM email_logs WHERE id = ?", (int(log_id),))
            return cursor.rowcount > 0


def clear_email_logs(
    before_days: int | None = None,
    path: str | Path | None = None,
    now: datetime | None = None,
) -> int:
    """清理邮件痕迹：before_days=None 清空全部；否则只清理 N 天前的记录。返回删除条数。"""
    init_db(path)
    with get_conn(path) as conn:
        with conn:
            if before_days is None:
                cursor = conn.execute("DELETE FROM email_logs")
            else:
                days = int(before_days)
                if days < 0:
                    raise ValueError("清理天数不能为负数")
                cutoff = dt_str(now_dt(now) - timedelta(days=days))
                cursor = conn.execute("DELETE FROM email_logs WHERE created_at < ?", (cutoff,))
            return int(cursor.rowcount or 0)


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------
def list_reminders(
    filter_key: str = "pending",
    search: str = "",
    now: datetime | None = None,
    path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """filter_key: overdue / today / week / pending / completed"""
    init_db(path)
    now = now_dt(now)
    today = now.date()
    week_end = today + timedelta(days=7)
    keyword = (search or "").strip().lower()

    with get_conn(path) as conn:
        if filter_key == "completed":
            rows = conn.execute(
                "SELECT * FROM reminders WHERE status = 'completed' "
                "ORDER BY completed_at DESC, id DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM reminders WHERE status = 'pending' ORDER BY due_date ASC, id ASC"
            ).fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        item = _decorate(_row_to_reminder(row), now)
        due = parse_iso_date(item["due_date"])
        if filter_key == "overdue" and not due < today:
            continue
        if filter_key == "today" and due != today:
            continue
        if filter_key == "week" and not (today <= due <= week_end):
            continue
        if keyword:
            haystack = " ".join(
                str(item.get(key, "") or "")
                for key in ("case_name", "title", "note", "rule_name", "source_context", "source_file")
            ).lower()
            if keyword not in haystack:
                continue
        results.append(item)
    return results


def list_due_reminders(
    now: datetime | None = None,
    path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """返回当前存在到期未处理提醒任务的待办事项（每个事项附带 due_tasks）。"""
    init_db(path)
    now = now_dt(now)
    stamp = dt_str(now)
    with get_conn(path) as conn:
        rows = conn.execute(
            """SELECT r.* FROM reminders r
               WHERE r.status = 'pending'
                 AND EXISTS (
                     SELECT 1 FROM reminder_tasks t
                     WHERE t.reminder_id = r.id AND t.status = 'pending' AND t.remind_at <= ?
                 )
               ORDER BY r.due_date ASC, r.id ASC""",
            (stamp,),
        ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            item = _row_to_reminder(row)
            due_tasks = [
                t
                for t in _task_rows(conn, item["id"], only_pending=True)
                if t["remind_at"] <= stamp
            ]
            if not due_tasks:
                continue
            item["due_tasks"] = due_tasks
            item["next_remind_at"] = min(t["remind_at"] for t in due_tasks)
            results.append(_decorate(item, now))
    return results


def stats(now: datetime | None = None, path: str | Path | None = None) -> dict[str, int]:
    init_db(path)
    now = now_dt(now)
    today = now.date().strftime(DATE_FMT)
    week_end = (now.date() + timedelta(days=7)).strftime(DATE_FMT)
    with get_conn(path) as conn:
        row = conn.execute(
            """SELECT
                SUM(CASE WHEN status = 'pending' AND due_date < ? THEN 1 ELSE 0 END) AS overdue,
                SUM(CASE WHEN status = 'pending' AND due_date = ? THEN 1 ELSE 0 END) AS today,
                SUM(CASE WHEN status = 'pending' AND due_date >= ? AND due_date <= ? THEN 1 ELSE 0 END) AS week,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed
               FROM reminders""",
            (today, today, today, week_end),
        ).fetchone()
    return {key: int(row[key] or 0) for key in ("overdue", "today", "week", "pending", "completed")}


_PREVIEW_URGENCY_RANK = {
    "overdue": 0,
    "today": 1,
    "urgent": 2,
    "soon3": 3,
    "soon7": 4,
    "later": 5,
}


def preview_reminders(
    limit: int = 6,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> dict[str, Any]:
    """托盘预览数据：统计摘要 + 最紧迫的前 N 条未完成提醒（按紧急度、截止日排序）。"""
    now = now_dt(now)
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 6
    limit = max(0, min(limit, 12))
    summary = stats(now, path=path)
    rows = list_reminders("pending", "", now, path=path)
    rows.sort(
        key=lambda item: (
            _PREVIEW_URGENCY_RANK.get(str((item.get("urgency") or {}).get("key", "later")), 9),
            str(item.get("due_date") or ""),
            int(item.get("id") or 0),
        )
    )
    return {
        "stats": summary,
        "items": rows[:limit],
        "total": len(rows),
    }


# ---------------------------------------------------------------------------
# 备份与恢复
# ---------------------------------------------------------------------------
def backup_database(
    dest: str | Path | None = None,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> Path:
    """使用 SQLite 在线备份 API 生成一致性备份文件，返回备份路径。"""
    init_db(path)
    now = now_dt(now)
    if dest is None:
        target_dir = backups_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"data-backup-{now.strftime('%Y%m%d-%H%M%S')}.db"
        counter = 1
        while target.exists():
            target = target_dir / f"data-backup-{now.strftime('%Y%m%d-%H%M%S')}-{counter}.db"
            counter += 1
    else:
        target = Path(dest).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
    with get_conn(path) as src:
        dst = sqlite3.connect(str(target))
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
    return target


def _validate_backup_file(src: Path) -> int:
    if not src.exists() or not src.is_file():
        raise DatabaseError("备份文件不存在")
    try:
        conn = sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise DatabaseError(f"无法打开备份文件：{exc}") from exc
    try:
        conn.row_factory = sqlite3.Row
        check = conn.execute("PRAGMA quick_check").fetchone()
        if not check or str(check[0]).lower() != "ok":
            raise DatabaseError("备份文件完整性校验失败")
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "reminders" not in tables:
            raise DatabaseError("所选文件不是有效的案件期限提醒备份（缺少 reminders 表）")
        count = int(conn.execute("SELECT COUNT(*) FROM reminders").fetchone()[0])
        return count
    except sqlite3.Error as exc:
        raise DatabaseError(f"备份文件无效：{exc}") from exc
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 完整快照备份（.zip：data.db + rules.json + 可选脱敏 config.json）
# ---------------------------------------------------------------------------
SNAPSHOT_FORMAT = "cdr-snapshot"
SNAPSHOT_FORMAT_VERSION = 1
SNAPSHOT_MAX_DB_BYTES = 512 * 1024 * 1024
SNAPSHOT_MAX_TEXT_BYTES = 2 * 1024 * 1024
SNAPSHOT_DB_NAME = "data.db"
SNAPSHOT_RULES_NAME = "rules.json"
SNAPSHOT_CONFIG_NAME = "config.json"
SNAPSHOT_MANIFEST_NAME = "manifest.json"


def sanitize_config_for_backup(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """生成可安全分发的脱敏配置：始终清空明文 API Key 与 SMTP 授权码。"""
    source = dict(cfg) if isinstance(cfg, dict) else dict(load_config())
    clean = {key: source.get(key) for key in DEFAULT_CONFIG if key in source}
    for secret_key in SECRET_CONFIG_KEYS:
        clean[secret_key] = ""
    return clean


def backup_snapshot(
    dest: str | Path | None = None,
    now: datetime | None = None,
    path: str | Path | None = None,
    include_config: bool = False,
    include_rules: bool = True,
) -> Path:
    """导出一个完整的 .zip 快照：data.db + rules.json（+ 可选脱敏 config.json）。

    - 默认不包含 config.json，即使包含也始终清空 ``llm_api_key``，可安全迁移 / 分发；
    - 数据库通过 SQLite 在线备份 API 生成，保证一致性；
    - 先写临时文件再原子替换，失败不会留下半成品。
    """
    init_db(path)
    now = now_dt(now)
    if dest is None:
        target_dir = backups_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = now.strftime("%Y%m%d-%H%M%S")
        target = target_dir / f"snapshot-{stamp}.zip"
        counter = 1
        while target.exists():
            target = target_dir / f"snapshot-{stamp}-{counter}.zip"
            counter += 1
    else:
        target = Path(dest).expanduser()
        if target.suffix.lower() != ".zip":
            target = target.with_suffix(".zip")
        target.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="cdr-snapshot-") as tmp_name:
        tmp_db = Path(tmp_name) / SNAPSHOT_DB_NAME
        with get_conn(path) as src:
            dst = sqlite3.connect(str(tmp_db))
            try:
                with dst:
                    src.backup(dst)
            finally:
                dst.close()
        ro = sqlite3.connect(f"{tmp_db.resolve().as_uri()}?mode=ro", uri=True)
        try:
            reminder_count = int(ro.execute("SELECT COUNT(*) FROM reminders").fetchone()[0])
        finally:
            ro.close()

        rules_payload: bytes | None = None
        if include_rules:
            rules_file = rules_path()
            parsed_rules: Any = None
            if rules_file.exists():
                try:
                    parsed_rules = json.loads(rules_file.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001 - 规则库损坏不阻止数据库快照
                    logger.warning("规则库读取失败，快照将使用内置默认规则")
                    parsed_rules = None
            if not (isinstance(parsed_rules, list) and parsed_rules):
                parsed_rules = default_rules()
            rules_payload = json.dumps(parsed_rules, ensure_ascii=False, indent=2).encode("utf-8")

        config_payload: bytes | None = None
        if include_config:
            config_payload = json.dumps(
                sanitize_config_for_backup(load_config()), ensure_ascii=False, indent=2
            ).encode("utf-8")

        manifest = {
            "format": SNAPSHOT_FORMAT,
            "format_version": SNAPSHOT_FORMAT_VERSION,
            "created_at": now.strftime(DT_FMT),
            "app_version": APP_VERSION,
            "reminder_count": reminder_count,
            "includes_rules": rules_payload is not None,
            "includes_config": config_payload is not None,
            "config_sanitized": True,
        }
        tmp_zip = target.with_name(target.name + ".tmp")
        try:
            with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.write(tmp_db, SNAPSHOT_DB_NAME)
                if rules_payload is not None:
                    zf.writestr(SNAPSHOT_RULES_NAME, rules_payload)
                if config_payload is not None:
                    zf.writestr(SNAPSHOT_CONFIG_NAME, config_payload)
                zf.writestr(
                    SNAPSHOT_MANIFEST_NAME,
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                )
            os.replace(tmp_zip, target)
        finally:
            if tmp_zip.exists():
                try:
                    tmp_zip.unlink()
                except OSError:
                    pass
    return target


def read_snapshot(source: str | Path) -> dict[str, Any]:
    """读取 .zip 快照的元信息（不落盘）：manifest、是否含规则库 / 配置。"""
    path = Path(source).expanduser()
    if not path.exists() or not path.is_file():
        raise DatabaseError("快照文件不存在")
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            manifest: dict[str, Any] = {}
            if SNAPSHOT_MANIFEST_NAME in names:
                info = zf.getinfo(SNAPSHOT_MANIFEST_NAME)
                if info.file_size <= SNAPSHOT_MAX_TEXT_BYTES:
                    try:
                        parsed = json.loads(zf.read(info).decode("utf-8"))
                        if isinstance(parsed, dict):
                            manifest = parsed
                    except Exception:  # noqa: BLE001
                        manifest = {}
    except (zipfile.BadZipFile, OSError) as exc:
        raise DatabaseError(f"无法打开快照文件：{exc}") from exc
    return {
        "is_snapshot": SNAPSHOT_DB_NAME in names,
        "has_rules": SNAPSHOT_RULES_NAME in names,
        "has_config": SNAPSHOT_CONFIG_NAME in names,
        "manifest": manifest,
    }


def _unpack_snapshot(source: Path, workdir: Path) -> dict[str, Any]:
    """校验 .zip 快照并把 data.db 解包到临时目录；只按固定成员名读取，防止路径穿越。"""
    try:
        zf = zipfile.ZipFile(source, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise DatabaseError(f"无法打开快照文件：{exc}") from exc
    with zf:
        names = set(zf.namelist())
        if SNAPSHOT_DB_NAME not in names:
            raise DatabaseError("快照文件无效：缺少 data.db")
        db_info = zf.getinfo(SNAPSHOT_DB_NAME)
        if db_info.file_size > SNAPSHOT_MAX_DB_BYTES:
            raise DatabaseError("快照中的数据库文件过大，已拒绝恢复")
        db_target = workdir / "snapshot-data.db"
        try:
            with zf.open(db_info) as src_handle, open(db_target, "wb") as out_handle:
                shutil.copyfileobj(src_handle, out_handle)
        except Exception as exc:  # noqa: BLE001
            raise DatabaseError(f"解包快照失败：{exc}") from exc

        rules: list[Any] | None = None
        if SNAPSHOT_RULES_NAME in names:
            rules_info = zf.getinfo(SNAPSHOT_RULES_NAME)
            if rules_info.file_size > SNAPSHOT_MAX_TEXT_BYTES:
                raise DatabaseError("快照中的 rules.json 过大，已拒绝恢复")
            try:
                parsed_rules = json.loads(zf.read(rules_info).decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                raise DatabaseError(f"快照中的 rules.json 无法解析：{exc}") from exc
            if not (isinstance(parsed_rules, list) and all(isinstance(r, dict) for r in parsed_rules)):
                raise DatabaseError("快照中的 rules.json 格式无效")
            rules = parsed_rules

        config: dict[str, Any] | None = None
        if SNAPSHOT_CONFIG_NAME in names:
            config_info = zf.getinfo(SNAPSHOT_CONFIG_NAME)
            if config_info.file_size <= SNAPSHOT_MAX_TEXT_BYTES:
                try:
                    parsed_cfg = json.loads(zf.read(config_info).decode("utf-8"))
                except Exception as exc:  # noqa: BLE001
                    raise DatabaseError(f"快照中的 config.json 无法解析：{exc}") from exc
                if isinstance(parsed_cfg, dict):
                    config = parsed_cfg
    return {"db_file": db_target, "rules": rules, "config": config}


def restore_database(
    src: str | Path,
    now: datetime | None = None,
    path: str | Path | None = None,
) -> dict[str, Any]:
    """从备份恢复数据库。恢复前自动备份当前数据库，校验失败不会改动现有数据。

    同时兼容：
    - 旧版单文件 ``.db`` 备份（仅恢复数据库）；
    - 新版 ``.zip`` 快照（恢复数据库，并恢复快照内的 rules.json 与脱敏 config.json；
      配置恢复不会覆盖本机已有的 API Key）。
    """
    init_db(path)
    now = now_dt(now)
    source = Path(src).expanduser().resolve()
    live = (Path(path) if path else db_path()).resolve()
    if source == live:
        raise DatabaseError("不能使用当前正在使用的数据库文件作为恢复来源")
    if not source.exists() or not source.is_file():
        raise DatabaseError("备份文件不存在")

    snapshot_rules: list[Any] | None = None
    snapshot_config: dict[str, Any] | None = None
    restored_rules = False
    restored_config = False
    tmp_dir_obj: tempfile.TemporaryDirectory[str] | None = None
    try:
        if source.suffix.lower() == ".zip":
            tmp_dir_obj = tempfile.TemporaryDirectory(prefix="cdr-restore-")
            snapshot = _unpack_snapshot(source, Path(tmp_dir_obj.name))
            db_source: Path = snapshot["db_file"]
            snapshot_rules = snapshot["rules"]
            snapshot_config = snapshot["config"]
        else:
            db_source = source
        expected_count = _validate_backup_file(db_source)

        safety = backup_database(now=now, path=path)
        src_conn = sqlite3.connect(str(db_source))
        try:
            with get_conn(path) as dst_conn:
                with dst_conn:
                    src_conn.backup(dst_conn)
        except sqlite3.Error as exc:
            raise DatabaseError(f"恢复失败，已保留原数据库：{exc}") from exc
        finally:
            src_conn.close()

        init_db(path)
        with get_conn(path) as conn:
            actual = int(conn.execute("SELECT COUNT(*) FROM reminders").fetchone()[0])
        if actual != expected_count:
            raise DatabaseError("恢复后的数据条数与备份不一致，请使用自动备份文件检查")

        # 快照附带内容：规则库与脱敏配置（失败只记日志，不回滚已恢复的数据库）
        if snapshot_rules:
            try:
                target_rules = rules_path()
                target_rules.parent.mkdir(parents=True, exist_ok=True)
                tmp_rules = target_rules.with_name(target_rules.name + ".restore.tmp")
                tmp_rules.write_text(
                    json.dumps(snapshot_rules, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                os.replace(tmp_rules, target_rules)
                restored_rules = True
            except Exception:  # noqa: BLE001
                logger.exception("恢复快照中的规则库失败")
        if snapshot_config:
            try:
                safe_updates = {
                    key: value
                    for key, value in snapshot_config.items()
                    if key in DEFAULT_CONFIG and key not in SECRET_CONFIG_KEYS
                }
                if safe_updates:
                    update_config(**safe_updates)
                    restored_config = True
            except Exception:  # noqa: BLE001
                logger.exception("恢复快照中的配置失败")
    finally:
        if tmp_dir_obj is not None:
            tmp_dir_obj.cleanup()
    return {
        "restored_from": str(source),
        "safety_backup": str(safety),
        "reminder_count": actual,
        "restored_rules": restored_rules,
        "restored_config": restored_config,
    }
