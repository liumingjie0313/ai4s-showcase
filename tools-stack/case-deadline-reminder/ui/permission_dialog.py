"""启动引导授权对话框：开机自启动 + 系统通知权限。"""
from __future__ import annotations

import logging
from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import config
from config import APP_DISPLAY_NAME

logger = logging.getLogger(__name__)

# 兼容旧引用：浅色默认样式；实际样式由 ui.theme.build_permission_qss 按当前主题生成
from ui import theme  # noqa: E402

DIALOG_QSS = theme.build_permission_qss("light")

_STATE_KINDS = {"enabled": "success", "disabled": "warning", "unknown": "normal"}


class PermissionDialog(QDialog):
    """逐项展示 开机自启动 / 通知权限 状态，并提供一键开启与打开系统设置。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        report: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("permissionDialog")
        self.setWindowTitle(f"{APP_DISPLAY_NAME} · 启动检查")
        self.setModal(True)
        self.setMinimumWidth(560)
        self.apply_theme()
        self.report: dict[str, Any] = report if isinstance(report, dict) else config.collect_permission_statuses()
        self.suppressed_saved = False
        self._build_ui()
        self._refresh_status()
        try:
            theme.bus.changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    def apply_theme(self, theme_name: str | None = None) -> None:
        """按当前主题刷新对话框样式。"""
        try:
            self.setStyleSheet(theme.build_permission_qss(theme_name))
        except Exception:  # noqa: BLE001
            logger.exception("刷新启动检查对话框主题失败")

    def _on_theme_changed(self, theme_name: str) -> None:
        try:
            self.apply_theme(theme_name)
            if hasattr(self, "auto_state_label"):
                self._refresh_status()
        except RuntimeError:
            pass
        except Exception:  # noqa: BLE001
            logger.exception("启动检查对话框响应主题切换失败")

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)

        title = QLabel("启动检查", self)
        title.setObjectName("permTitle")
        root.addWidget(title)
        subtitle = QLabel(
            "为了让期限提醒在后台可靠运行，建议完成以下两项设置；两项均已开启时会自动跳过本提示。",
            self,
        )
        subtitle.setObjectName("permSubtitle")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        (
            self.auto_card,
            self.auto_state_label,
            self.auto_detail_label,
            self.btn_autostart,
        ) = self._make_card("开机自启动", "登录系统后自动在后台静默启动，确保不漏提醒", "一键开启")
        self.btn_autostart.clicked.connect(self._on_enable_autostart)
        root.addWidget(self.auto_card)

        (
            self.notif_card,
            self.notif_state_label,
            self.notif_detail_label,
            self.btn_notif,
        ) = self._make_card("系统通知权限", "允许系统通知，确保提醒能在后台及时出现", "打开系统设置")
        self.btn_notif.clicked.connect(self._on_open_notification_settings)
        root.addWidget(self.notif_card)

        self.feedback_label = QLabel("", self)
        self.feedback_label.setObjectName("permFeedback")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.hide()
        root.addWidget(self.feedback_label)

        self.chk_suppress = QCheckBox("本次环境不再主动提示（仍可在「设置与规则」中随时开启）", self)
        root.addWidget(self.chk_suppress)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        bottom.addStretch(1)
        self.btn_later = QPushButton("稍后再说", self)
        self.btn_later.setObjectName("permSecondary")
        self.btn_later.setAutoDefault(False)
        self.btn_later.clicked.connect(self.accept)
        self.btn_done = QPushButton("完成", self)
        self.btn_done.setObjectName("permPrimary")
        self.btn_done.setDefault(True)
        self.btn_done.clicked.connect(self.accept)
        bottom.addWidget(self.btn_later)
        bottom.addWidget(self.btn_done)
        root.addLayout(bottom)

    def _make_card(
        self, title: str, description: str, action_text: str
    ) -> tuple[QFrame, QLabel, QLabel, QPushButton]:
        card = QFrame(self)
        card.setObjectName("permCard")
        outer = QHBoxLayout(card)
        outer.setContentsMargins(16, 13, 16, 13)
        outer.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(8)
        head_title = QLabel(title, card)
        head_title.setObjectName("permCardTitle")
        state = QLabel("", card)
        state.setObjectName("permState")
        head.addWidget(head_title)
        head.addWidget(state)
        head.addStretch(1)
        text_col.addLayout(head)
        desc = QLabel(description, card)
        desc.setObjectName("permDetail")
        desc.setWordWrap(True)
        text_col.addWidget(desc)
        detail = QLabel("", card)
        detail.setObjectName("permDetail")
        detail.setWordWrap(True)
        text_col.addWidget(detail)
        outer.addLayout(text_col, 1)

        button = QPushButton(action_text, card)
        button.setObjectName("permAction")
        button.setCursor(self.cursor())
        button.setAutoDefault(False)
        outer.addWidget(button, 0)
        return card, state, detail, button

    # ------------------------------------------------------------------
    def _refresh_status(self) -> None:
        auto = self.report.get("autostart") or {}
        notif = self.report.get("notification") or {}
        self._apply_state(
            self.auto_state_label, self.auto_detail_label, self.btn_autostart, auto, "一键开启", "已开启"
        )
        self._apply_state(
            self.notif_state_label, self.notif_detail_label, self.btn_notif, notif, "打开系统设置", "打开系统设置"
        )

    def _apply_state(
        self,
        state_label: QLabel,
        detail_label: QLabel,
        button: QPushButton,
        status: dict[str, Any],
        action_text: str,
        done_text: str,
    ) -> None:
        state = str(status.get("state") or "unknown")
        state_label.setText(config.PERMISSION_STATE_TEXT.get(state, "ℹ️ 待确认"))
        color = theme.status_color(_STATE_KINDS.get(state, "normal"))
        state_label.setStyleSheet(f"color:{color}; font-size:13px; font-weight:700; background:transparent;")
        detail_label.setText(str(status.get("detail") or ""))
        if state == "enabled" and done_text != action_text:
            button.setText(done_text)
            button.setEnabled(False)
        else:
            button.setText(action_text)
            button.setEnabled(True)

    def showEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        super().showEvent(event)
        self._fit_wrapped_labels()

    def _fit_wrapped_labels(self) -> None:
        """按当前宽度为自动换行的说明标签计算最小高度，避免长文本被裁切。"""
        try:
            layout = self.layout()
            if layout is not None:
                layout.activate()
            for lbl in self.findChildren(QLabel):
                if not lbl.wordWrap() or not lbl.text():
                    continue
                width = lbl.width()
                if width <= 0:
                    continue
                need = lbl.heightForWidth(width)
                if need > 0:
                    lbl.setMinimumHeight(need)
            if layout is not None:
                layout.activate()
            self.adjustSize()
        except Exception:  # noqa: BLE001
            logger.exception("调整启动检查对话框高度失败")

    def _set_feedback(self, text: str, ok: bool = True) -> None:
        self.feedback_label.setText(text)
        self.feedback_label.setProperty("error", not ok)
        self.feedback_label.style().unpolish(self.feedback_label)
        self.feedback_label.style().polish(self.feedback_label)
        self.feedback_label.show()
        if self.isVisible():
            self._fit_wrapped_labels()

    # ------------------------------------------------------------------
    def _on_enable_autostart(self) -> None:
        try:
            ok, message = config.set_autostart(True)
        except Exception as exc:  # noqa: BLE001
            logger.exception("一键开启开机自启异常")
            ok, message = False, f"开启失败：{exc}"
        if not ok:
            self._set_feedback(message, ok=False)
            return
        try:
            status = config.autostart_status()
        except Exception:  # noqa: BLE001
            status = {"state": "enabled", "enabled": True, "detail": message}
        if status.get("state") != "enabled":
            status = {"state": "enabled", "enabled": True, "detail": message or "已开启"}
        self.report["autostart"] = status
        self._refresh_status()
        self._set_feedback("已开启开机自启动，将在下次登录系统后自动后台启动。", ok=True)

    def _on_open_notification_settings(self) -> None:
        try:
            ok, message = config.open_notification_settings()
        except Exception as exc:  # noqa: BLE001
            logger.exception("打开系统通知设置异常")
            ok, message = False, f"打开系统设置失败：{exc}"
        if ok:
            self._set_feedback("已打开系统设置，请确认允许「案件期限提醒」发送通知。", ok=True)
        else:
            self._set_feedback(message, ok=False)

    def done(self, result: int) -> None:  # noqa: D401
        try:
            if self.chk_suppress.isChecked():
                config.update_config(permission_prompt_suppressed=True)
                self.suppressed_saved = True
        except Exception:  # noqa: BLE001
            logger.exception("保存启动引导偏好失败")
        super().done(result)
