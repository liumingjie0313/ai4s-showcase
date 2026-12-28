"""强置顶提醒弹窗：置顶、醒目配色、提示音与必须人工确认的操作按钮。

弹窗不可通过关闭按钮、Esc 或 Alt+F4 忽略，必须点击：
[标记已完成] / [延后 1 小时] / [延后 1 天] / [定位查看原文]。
"""
from __future__ import annotations

import logging
import platform
import subprocess
import sys
from datetime import datetime
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from config import APP_DISPLAY_NAME
from db import urgency_info
from rules import format_date_cn, parse_iso_date
from ui import theme

logger = logging.getLogger(__name__)

_WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def play_alert_sound(enabled: bool = True) -> bool:
    """播放系统提示音，跨平台兜底到 Qt beep。任何失败均不影响弹窗显示。"""
    if not enabled:
        return False
    system = platform.system()
    try:
        if system == "Darwin":
            sound_file = "/System/Library/Sounds/Glass.aiff"
            import os

            if os.path.exists(sound_file):
                subprocess.Popen(
                    ["/usr/bin/afplay", sound_file],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            QApplication.beep()
            return True
        if system == "Windows":
            try:
                import winsound

                winsound.PlaySound(
                    "SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC
                )
                return True
            except Exception:  # noqa: BLE001
                QApplication.beep()
                return True
        QApplication.beep()
        return True
    except Exception:  # noqa: BLE001
        logger.exception("播放提示音失败")
        try:
            QApplication.beep()
        except Exception:  # noqa: BLE001
            pass
        return False


class AlertPopup(QDialog):
    """强置顶提醒弹窗：支持单条或队列（多条到期时排队/切换，避免叠弹遮满屏幕）。

    - 单条：与原行为一致；
    - 多条：顶部显示「待处理提醒 1 / N」，可用左右按钮切换，处理完当前条自动切到下一条；
    - 始终屏蔽关闭按钮 / Esc / Alt+F4，必须点击
      [标记已完成] / [延后 1 小时] / [延后 1 天] / [定位查看原文] 之一。
    """

    locate_requested = Signal(int)
    closed_for = Signal(int, str)  # (reminder_id, action)
    all_handled = Signal()  # 队列全部处理完毕、弹窗即将关闭

    def __init__(
        self,
        reminders: dict[str, Any] | list[dict[str, Any]],
        notifier: Any,
        now: datetime | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if isinstance(reminders, dict):
            items = [dict(reminders)]
        else:
            items = [dict(item) for item in (reminders or []) if item]
        if not items:
            raise ValueError("AlertPopup 至少需要一条提醒")
        self.notifier = notifier
        self._now = now or datetime.now()
        self._queue: list[dict[str, Any]] = items
        self._index = 0
        self._allow_close = False
        self._finished_action = ""
        self._closed = False
        self.reminder: dict[str, Any] = self._queue[0]
        self.reminder_id = int(self.reminder["id"])
        self.urgency = urgency_info(
            self.reminder["due_date"], self.reminder.get("status", "pending"), self._now
        )
        self._build_window()
        self._build_ui()
        self._load_current()
        try:
            theme.bus.changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    def _build_window(self) -> None:
        # 说明：macOS 上 Qt.Tool 对应 NSPanel，应用失焦时会自动隐藏，无法保证“不可忽略”。
        # 因此这里使用独立的 Qt.Window + Frameless + WindowStaysOnTopHint：
        # 弹窗不依附主窗口、跨应用保持置顶，且无法通过关闭按钮 / Esc / Alt+F4 消失。
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setWindowTitle(f"{APP_DISPLAY_NAME} - 到期提醒")
        self.setModal(False)

    def _apply_style(self) -> None:
        """按当前条目紧急度与当前主题（浅色 / 深色）生成配色。"""
        u = self.urgency
        try:
            self.setStyleSheet(theme.alert_theme_qss(str(u.get("key") or "later")))
        except Exception:  # noqa: BLE001
            logger.exception("应用提醒弹窗主题样式失败")

    def _on_theme_changed(self, _theme_name: str) -> None:
        try:
            self._apply_style()
        except RuntimeError:
            pass  # 弹窗已销毁
        except Exception:  # noqa: BLE001
            logger.exception("提醒弹窗响应主题切换失败")

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 22, 22, 22)
        outer.setSpacing(0)

        root = QFrame(self)
        root.setObjectName("alertRoot")
        root.setFixedWidth(600)
        shadow = QGraphicsDropShadowEffect(root)
        shadow.setBlurRadius(26)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 96))
        root.setGraphicsEffect(shadow)
        outer.addWidget(root)

        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 顶部柔和语义色浅底横幅（逾期 danger_bg / 今日 warning_bg / 其余 accent_soft）
        banner = QFrame(root)
        banner.setObjectName("alertBanner")
        layout = QVBoxLayout(banner)
        layout.setContentsMargins(28, 22, 28, 18)
        layout.setSpacing(12)
        root_layout.addWidget(banner)

        # 队列条：仅多条待处理提醒时显示
        self.queue_bar = QFrame(banner)
        self.queue_bar.setObjectName("queueBar")
        queue_layout = QHBoxLayout(self.queue_bar)
        queue_layout.setContentsMargins(12, 8, 12, 8)
        queue_layout.setSpacing(8)
        self.queue_label = QLabel("待处理提醒 1 / 1", self.queue_bar)
        self.queue_label.setObjectName("queueLabel")
        queue_layout.addWidget(self.queue_label)
        queue_layout.addStretch(1)
        self.btn_prev = QPushButton("◀ 上一条", self.queue_bar)
        self.btn_prev.setObjectName("queueBtn")
        self.btn_next = QPushButton("下一条 ▶", self.queue_bar)
        self.btn_next.setObjectName("queueBtn")
        for queue_btn in (self.btn_prev, self.btn_next):
            queue_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            queue_btn.setAutoDefault(False)
            queue_btn.setDefault(False)
            queue_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_prev.clicked.connect(self._prev_item)
        self.btn_next.clicked.connect(self._next_item)
        queue_layout.addWidget(self.btn_prev)
        queue_layout.addWidget(self.btn_next)
        self.queue_bar.hide()
        layout.addWidget(self.queue_bar)

        # 顶部徽标
        top = QHBoxLayout()
        top.setSpacing(10)
        self.badge_label = QLabel("", banner)
        self.badge_label.setObjectName("badge")
        self.badge_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        top.addWidget(self.badge_label)
        top.addStretch(1)
        eyebrow = QLabel(f"{APP_DISPLAY_NAME} · 到期提醒", banner)
        eyebrow.setObjectName("eyebrow")
        top.addWidget(eyebrow)
        layout.addLayout(top)

        # 案件与事项
        self.case_label = QLabel("", banner)
        self.case_label.setObjectName("caseName")
        self.case_label.setWordWrap(True)
        layout.addWidget(self.case_label)

        self.title_label = QLabel("", banner)
        self.title_label.setObjectName("titleLabel")
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        # 正文区（卡片底色）
        body = QFrame(root)
        body.setObjectName("alertBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(28, 18, 28, 24)
        body_layout.setSpacing(14)
        root_layout.addWidget(body)

        # 关键信息（随当前条切换刷新）
        info_frame = QFrame(body)
        info_layout = QGridLayout(info_frame)
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setHorizontalSpacing(18)
        info_layout.setVerticalSpacing(8)
        self._info_values: dict[str, QLabel] = {}
        for row_index, key in enumerate(("截止日期", "提醒节点", "套用规则")):
            key_label = QLabel(key, info_frame)
            key_label.setObjectName("infoKey")
            key_label.setFixedWidth(66)
            key_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            value_label = QLabel("", info_frame)
            value_label.setObjectName("infoValue")
            value_label.setWordWrap(True)
            info_layout.addWidget(key_label, row_index, 0)
            info_layout.addWidget(value_label, row_index, 1)
            self._info_values[key] = value_label
        info_layout.setColumnStretch(1, 1)
        body_layout.addWidget(info_frame)

        # 原文依据（按当前条内容显示 / 隐藏）
        self.evidence_box = QFrame(body)
        self.evidence_box.setObjectName("evidenceBox")
        evidence_layout = QVBoxLayout(self.evidence_box)
        evidence_layout.setContentsMargins(14, 12, 14, 12)
        evidence_layout.setSpacing(4)
        evidence_caption = QLabel("原文依据", self.evidence_box)
        evidence_caption.setObjectName("evidenceCaption")
        evidence_layout.addWidget(evidence_caption)
        self.evidence_label = QLabel("", self.evidence_box)
        self.evidence_label.setObjectName("evidenceLabel")
        self.evidence_label.setWordWrap(True)
        self.evidence_label.setTextFormat(Qt.TextFormat.PlainText)
        evidence_layout.addWidget(self.evidence_label)
        self.evidence_box.hide()
        body_layout.addWidget(self.evidence_box)

        self.note_label = QLabel("", body)
        self.note_label.setObjectName("noteLabel")
        self.note_label.setWordWrap(True)
        self.note_label.hide()
        body_layout.addWidget(self.note_label)

        self.error_label = QLabel("", body)
        self.error_label.setObjectName("errorLabel")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        body_layout.addWidget(self.error_label)

        hint = QLabel("期限为规则建议值，请结合原始材料人工确认后再操作。", body)
        hint.setObjectName("confirmHint")
        hint.setWordWrap(True)
        body_layout.addWidget(hint)

        # 操作按钮：2 × 2，主操作在左上
        buttons = QGridLayout()
        buttons.setHorizontalSpacing(12)
        buttons.setVerticalSpacing(10)
        self.btn_complete = QPushButton("标记已完成", body)
        self.btn_complete.setObjectName("primaryBtn")
        self.btn_locate = QPushButton("定位查看原文", body)
        self.btn_locate.setObjectName("secondaryBtn")
        self.btn_snooze_hour = QPushButton("延后 1 小时", body)
        self.btn_snooze_hour.setObjectName("secondaryBtn")
        self.btn_snooze_day = QPushButton("延后 1 天", body)
        self.btn_snooze_day.setObjectName("secondaryBtn")
        for btn in (
            self.btn_complete,
            self.btn_locate,
            self.btn_snooze_hour,
            self.btn_snooze_day,
        ):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumHeight(46)
            btn.setAutoDefault(False)
            btn.setDefault(False)
            btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        buttons.addWidget(self.btn_complete, 0, 0)
        buttons.addWidget(self.btn_locate, 0, 1)
        buttons.addWidget(self.btn_snooze_hour, 1, 0)
        buttons.addWidget(self.btn_snooze_day, 1, 1)
        buttons.setColumnStretch(0, 1)
        buttons.setColumnStretch(1, 1)
        body_layout.addLayout(buttons)

        self.btn_complete.clicked.connect(self._on_complete)
        self.btn_snooze_hour.clicked.connect(lambda: self._on_snooze(1))
        self.btn_snooze_day.clicked.connect(lambda: self._on_snooze(24))
        self.btn_locate.clicked.connect(self._on_locate)

        self.adjustSize()

    # ------------------------------------------------------------------
    # 队列与内容切换
    # ------------------------------------------------------------------
    def _load_current(self) -> None:
        """按当前队列索引刷新全部展示内容与配色。"""
        self.reminder = self._queue[self._index]
        self.reminder_id = int(self.reminder["id"])
        self.urgency = urgency_info(
            self.reminder["due_date"], self.reminder.get("status", "pending"), self._now
        )
        self._apply_style()
        self.badge_label.setText(str(self.urgency["label"]))
        self.case_label.setText(str(self.reminder.get("case_name") or "未命名案件"))
        self.title_label.setText(str(self.reminder.get("title") or "期限提醒"))
        due = parse_iso_date(self.reminder["due_date"])
        weekday = _WEEKDAYS[due.weekday()]
        self._info_values["截止日期"].setText(f"{format_date_cn(due)}（{weekday}）")
        task_labels = "、".join(
            str(task.get("label") or "到期提醒") for task in self.reminder.get("due_tasks", [])
        ) or "到期提醒"
        self._info_values["提醒节点"].setText(task_labels)
        self._info_values["套用规则"].setText(str(self.reminder.get("rule_name") or "自定义日期"))
        context = str(self.reminder.get("source_context") or "").strip()
        if context:
            snippet = context if len(context) <= 180 else context[:177] + "…"
            self.evidence_label.setText(f"“{snippet}”")
            self.evidence_box.show()
        else:
            self.evidence_label.clear()
            self.evidence_box.hide()
        note = str(self.reminder.get("note") or "").strip()
        if note:
            note_text = note if len(note) <= 160 else note[:157] + "…"
            self.note_label.setText(f"备注：{note_text}")
            self.note_label.show()
        else:
            self.note_label.clear()
            self.note_label.hide()
        self.error_label.clear()
        self.error_label.hide()
        self._refresh_queue_bar()
        self._set_buttons_enabled(True)
        self.adjustSize()
        self._center_on_screen()

    def _refresh_queue_bar(self) -> None:
        total = len(self._queue)
        if total > 1:
            self.queue_label.setText(f"待处理提醒 {self._index + 1} / {total}")
            self.btn_prev.setEnabled(self._index > 0)
            self.btn_next.setEnabled(self._index < total - 1)
            self.queue_bar.show()
        else:
            self.queue_bar.hide()

    def queue_size(self) -> int:
        return len(self._queue)

    def queue_position(self) -> int:
        """当前条在队列中的位置（从 1 开始）；队列为空返回 0。"""
        return self._index + 1 if self._queue else 0

    def queued_ids(self) -> list[int]:
        return [int(item["id"]) for item in self._queue]

    def enqueue(self, reminders: list[dict[str, Any]]) -> int:
        """追加待处理提醒（按 id 去重），返回新增条数。"""
        existing = {int(item["id"]) for item in self._queue}
        added = 0
        for item in reminders or []:
            rid = int(item["id"])
            if rid in existing:
                continue
            self._queue.append(dict(item))
            existing.add(rid)
            added += 1
        if added:
            self._refresh_queue_bar()
            self.adjustSize()
        return added

    def remove_reminder(self, reminder_id: int) -> bool:
        """从队列移除指定提醒（看板完成/删除时同步撤下）；移除当前条则切到下一条或关闭。"""
        rid = int(reminder_id)
        idx = next((i for i, item in enumerate(self._queue) if int(item["id"]) == rid), -1)
        if idx < 0:
            return False
        self._queue.pop(idx)
        if not self._queue:
            self._finish_close()
            return True
        if idx < self._index:
            self._index -= 1
        elif idx == self._index:
            self._index = min(self._index, len(self._queue) - 1)
            self._load_current()
        else:
            self._refresh_queue_bar()
            self.adjustSize()
        return True

    def _switch_to(self, index: int) -> None:
        if not self._queue:
            return
        index = max(0, min(len(self._queue) - 1, int(index)))
        if index == self._index:
            return
        self._index = index
        self._load_current()
        self._enforce_topmost()

    def _prev_item(self) -> None:
        self._switch_to(self._index - 1)

    def _next_item(self) -> None:
        self._switch_to(self._index + 1)

    def is_alive(self) -> bool:
        return (not self._closed) and bool(self._queue)

    # ------------------------------------------------------------------
    # 行为
    # ------------------------------------------------------------------
    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()
        self.adjustSize()

    def _set_buttons_enabled(self, enabled: bool) -> None:
        for btn in (
            self.btn_complete,
            self.btn_snooze_hour,
            self.btn_snooze_day,
            self.btn_locate,
        ):
            btn.setEnabled(enabled)

    def _on_complete(self) -> None:
        self._set_buttons_enabled(False)
        try:
            ok = self.notifier.complete(self.reminder_id)
        except Exception:  # noqa: BLE001
            logger.exception("弹窗标记完成失败")
            ok = False
        if ok:
            self._resolve_current("complete")
        else:
            self._set_buttons_enabled(True)
            self._show_error("标记完成失败，请稍后重试或到主界面处理。")

    def _on_snooze(self, hours: int) -> None:
        self._set_buttons_enabled(False)
        try:
            result = self.notifier.snooze(self.reminder_id, hours)
        except Exception:  # noqa: BLE001
            logger.exception("弹窗延后失败")
            result = None
        if result is not None:
            self._resolve_current("snooze")
        else:
            self._set_buttons_enabled(True)
            self._show_error("延后失败，请稍后重试或到主界面处理。")

    def _on_locate(self) -> None:
        self._set_buttons_enabled(False)
        rid = self.reminder_id
        try:
            self.notifier.locate(rid)
        except Exception:  # noqa: BLE001
            logger.exception("弹窗定位失败")
        self.locate_requested.emit(rid)
        self._resolve_current("locate")

    def _resolve_current(self, action: str) -> None:
        """当前提醒已处理：通知外部、出队，并自动切到下一条或关闭弹窗。"""
        if self._closed:
            return
        rid = self.reminder_id
        try:
            self.closed_for.emit(rid, action)
        except Exception:  # noqa: BLE001
            logger.exception("弹窗关闭通知失败")
        if self._queue and int(self._queue[self._index]["id"]) == rid:
            self._queue.pop(self._index)
        else:
            self._queue = [item for item in self._queue if int(item["id"]) != rid]
        if self._queue:
            self._index = max(0, min(self._index, len(self._queue) - 1))
            self._load_current()
            self._enforce_topmost()
            return
        self._finish_close()

    def _finish_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._finished_action = "done"
        self._allow_close = True
        try:
            self.all_handled.emit()
        except Exception:  # noqa: BLE001
            logger.exception("弹窗队列结束通知失败")
        self.accept()
        self.close()
        self.deleteLater()

    def force_close(self) -> None:
        """仅用于程序退出或数据恢复时强制关闭。"""
        self._closed = True
        self._allow_close = True
        self._queue = []
        self.close()

    def reject(self) -> None:
        # 屏蔽 Esc 键触发的 reject
        if self._allow_close:
            super().reject()

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self._allow_close:
            event.accept()
        else:
            event.ignore()

    def keyPressEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.key() == Qt.Key.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------
    # 置顶与定位
    # ------------------------------------------------------------------
    def showEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        super().showEvent(event)
        QTimer.singleShot(0, self._enforce_topmost)
        QTimer.singleShot(180, self._enforce_topmost)

    def _enforce_topmost(self) -> None:
        if not self.isVisible():
            return
        try:
            self.raise_()
            self.activateWindow()
            if sys.platform == "win32":
                import ctypes

                hwnd = int(self.winId())
                # HWND_TOPMOST=-1, SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE
                ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        except Exception:  # noqa: BLE001
            logger.exception("置顶弹窗失败")

    def _center_on_screen(self) -> None:
        """在鼠标所在屏幕（或主屏）居中显示，切换条目后保持可见。"""
        try:
            self.adjustSize()
            screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
            if screen is None:
                return
            avail: QRect = screen.availableGeometry()
            width, height = self.width(), self.height()
            x = avail.x() + (avail.width() - width) // 2
            y = avail.y() + (avail.height() - height) // 2
            x = max(avail.x() + 8, min(x, avail.x() + avail.width() - width - 8))
            y = max(avail.y() + 8, min(y, avail.y() + avail.height() - height - 8))
            self.move(QPoint(x, y))
        except Exception:  # noqa: BLE001
            logger.exception("定位弹窗失败")

    def position_cascade(self, index: int = 0, total: int = 1) -> None:
        """兼容旧接口：单窗口排队模式下直接居中显示（不再叠弹多个窗口）。"""
        self._center_on_screen()
