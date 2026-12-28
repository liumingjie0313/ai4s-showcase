"""后台定时检查器与提醒状态流转。

- 每 30 秒轮询 SQLite 中 status='pending' 且存在 remind_at <= now 的待触发任务。
- 额外每 5 秒做一次墙钟心跳；若两次心跳间隔超过 15 秒，判定为电脑休眠唤醒，立即补检。
- 所有错过的提醒都会在唤醒/启动后立即触发；同一事项只弹一个窗，避免重复打扰。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

import db

logger = logging.getLogger(__name__)

POLL_INTERVAL_MS = 30_000
HEARTBEAT_INTERVAL_MS = 5_000
WAKE_GAP_SECONDS = 15


class ReminderNotifier(QObject):
    """提醒调度器（运行在 Qt 主线程）。"""

    due = Signal(list)          # list[dict]：到期的提醒事项（含 due_tasks）
    changed = Signal()          # 数据或状态发生变化，界面应刷新
    wake_detected = Signal(float)  # 检测到休眠唤醒，参数为墙钟跳变秒数

    def __init__(
        self,
        poll_interval_ms: int = POLL_INTERVAL_MS,
        heartbeat_interval_ms: int = HEARTBEAT_INTERVAL_MS,
        wake_gap_seconds: int = WAKE_GAP_SECONDS,
        db_file: str | Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.poll_interval_ms = int(poll_interval_ms)
        self.heartbeat_interval_ms = int(heartbeat_interval_ms)
        self.wake_gap_seconds = int(wake_gap_seconds)
        self.db_file = db_file
        self.active_ids: set[int] = set()
        self._last_tick = datetime.now()
        self._started = False

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(self.poll_interval_ms)
        self.poll_timer.timeout.connect(self.check_now)

        self.heartbeat_timer = QTimer(self)
        self.heartbeat_timer.setInterval(self.heartbeat_interval_ms)
        self.heartbeat_timer.timeout.connect(self._on_heartbeat)

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._last_tick = datetime.now()
        self.poll_timer.start(self.poll_interval_ms)
        self.heartbeat_timer.start(self.heartbeat_interval_ms)
        logger.info(
            "提醒检查器已启动：每 %.0f 秒轮询，心跳 %.0f 秒，休眠阈值 %.0f 秒",
            self.poll_interval_ms / 1000,
            self.heartbeat_interval_ms / 1000,
            self.wake_gap_seconds,
        )
        # 启动后立即检查一次（含关闭期间错过的提醒）
        QTimer.singleShot(0, self.check_now)

    def stop(self) -> None:
        self.poll_timer.stop()
        self.heartbeat_timer.stop()
        self._started = False

    # ------------------------------------------------------------------
    # 轮询与休眠唤醒补检
    # ------------------------------------------------------------------
    def check_now(self) -> list[dict[str, Any]]:
        """立即检查到期提醒；返回本次新触发的事项列表。任何异常都不会向外抛出。"""
        try:
            now = datetime.now().replace(microsecond=0)
            due_items = db.list_due_reminders(now, path=self.db_file)
            fresh = [item for item in due_items if int(item["id"]) not in self.active_ids]
            if fresh:
                logger.info(
                    "触发提醒 %d 条：%s",
                    len(fresh),
                    "、".join(f"#{item['id']} {item['case_name']}·{item['title']}" for item in fresh),
                )
                self.due.emit(fresh)
            return fresh
        except Exception:  # noqa: BLE001 - 后台轮询绝不能导致主程序崩溃
            logger.exception("检查到期提醒时出错")
            return []

    def _on_heartbeat(self) -> None:
        now = datetime.now()
        gap = (now - self._last_tick).total_seconds()
        self._last_tick = now
        if gap > self.wake_gap_seconds:
            logger.info("检测到休眠唤醒或时钟跳变 %.1f 秒，立即补检", gap)
            self.wake_detected.emit(gap)
            self.check_now()

    # ------------------------------------------------------------------
    # 弹窗占用标记
    # ------------------------------------------------------------------
    def mark_active(self, reminder_id: int) -> None:
        self.active_ids.add(int(reminder_id))

    def release(self, reminder_id: int) -> None:
        self.active_ids.discard(int(reminder_id))

    def is_active(self, reminder_id: int) -> bool:
        return int(reminder_id) in self.active_ids

    def clear_active(self) -> None:
        self.active_ids.clear()

    # ------------------------------------------------------------------
    # 提醒状态流转（由弹窗或看板调用）
    # ------------------------------------------------------------------
    def complete(self, reminder_id: int, now: datetime | None = None) -> bool:
        """标记已完成：结束全部待触发任务。"""
        try:
            ok = db.complete_reminder(reminder_id, now=now, path=self.db_file)
            self.release(reminder_id)
            if ok:
                logger.info("提醒 #%s 已标记完成", reminder_id)
                self.changed.emit()
            return ok
        except Exception:  # noqa: BLE001
            logger.exception("标记完成失败 #%s", reminder_id)
            return False

    def snooze(
        self, reminder_id: int, hours: int, now: datetime | None = None
    ) -> dict[str, Any] | None:
        """延后 1 小时 / 1 天：结束当前到期任务并新建 snooze 任务。"""
        try:
            base = (now or datetime.now()).replace(microsecond=0)
            until = base + timedelta(hours=hours)
            if hours == 1:
                label = "延后 1 小时"
            elif hours == 24:
                label = "延后 1 天"
            else:
                label = f"延后 {hours} 小时"
            result = db.snooze_reminder(
                reminder_id, until, label=label, now=base, path=self.db_file
            )
            self.release(reminder_id)
            logger.info("提醒 #%s 延后至 %s", reminder_id, until.strftime("%Y-%m-%d %H:%M"))
            self.changed.emit()
            return result
        except Exception:  # noqa: BLE001
            logger.exception("延后提醒失败 #%s", reminder_id)
            return None

    def locate(self, reminder_id: int, now: datetime | None = None) -> dict[str, Any] | None:
        """定位查看原文：确认当前到期任务，后续节点继续有效。"""
        try:
            result = db.acknowledge_reminder(reminder_id, now=now, path=self.db_file)
            self.release(reminder_id)
            self.changed.emit()
            return result
        except Exception:  # noqa: BLE001
            logger.exception("确认定位提醒失败 #%s", reminder_id)
            return None

    def notify_changed(self) -> None:
        self.changed.emit()
