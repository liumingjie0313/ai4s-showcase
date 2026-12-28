"""主窗口：顶部导航、托盘、提醒调度与弹窗队列；三个 Tab 由独立模块以 Mixin 方式组合。

- Tab 1 导入核对：``ui/import_tab.py``
- Tab 2 提醒看板：``ui/board_tab.py``
- Tab 3 设置与规则：``ui/settings_tab.py``
- 公共常量 / 样式 / 小工具：``ui/common.py``

为兼容既有引用（如 self_check.py），本模块继续导出原有顶层名称。
"""
from __future__ import annotations

import logging
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,  # 兼容旧引用与自检 mock（ui.main_window.QMessageBox）
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import config
import db
import mailer
from config import APP_DISPLAY_NAME
from notifier import ReminderNotifier
from rules import load_rules
from ui import theme
from ui.alert_popup import AlertPopup, play_alert_sound
from ui.board_tab import (
    FILTER_DEFS,
    BoardTabMixin,
    ReminderDialog,
    build_csv_text,
    build_progress_html,
)
from ui.common import (
    BASE_DAY_OPTIONS,
    MAIN_QSS,
    _WEEKDAYS,
    _from_qdate,
    _qdt_to_py,
    _repolish,
    _short_dt,
    _to_qdate,
)
from ui.import_tab import (
    PREVIEW_DUE_TODAY_NOTE,
    PREVIEW_EMPTY_TEXT,
    PREVIEW_OVERDUE_NOTE,
    PREVIEW_SKIP_NOTE,
    DateCard,
    DropZone,
    ImportTabMixin,
    ReminderForm,
    _ExtractionBridge,
    build_highlight_html,
    build_preview_html,
    build_reminder_preview,
)
from ui.permission_dialog import PermissionDialog
from ui.settings_tab import RuleEditDialog, SettingsTabMixin, _ConnectionBridge
from ui.tray import TrayIcon, create_app_icon

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 主窗口（由三个 Tab Mixin 组合而成）
# ---------------------------------------------------------------------------
class MainWindow(ImportTabMixin, BoardTabMixin, SettingsTabMixin, QMainWindow):
    def __init__(
        self,
        start_minimized: bool = False,
        notifier: ReminderNotifier | None = None,
        auto_start: bool = True,
        db_file: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db_file = db_file
        self.cfg = config.load_config()
        self.rules = load_rules()
        self.notifier = notifier or ReminderNotifier(db_file=db_file, parent=self)
        if self.notifier.parent() is None:
            self.notifier.setParent(self)
        self.popups: dict[int, AlertPopup] = {}
        # 单窗口队列弹窗：所有到期提醒进入同一个 AlertPopup，多条时排队切换，不再叠弹
        self.popup: AlertPopup | None = None
        self.current_doc: dict[str, Any] | None = None
        self.extraction_items: list[dict[str, Any]] = []
        self.selected_item_index: int | None = None
        self.added_item_indices: set[int] = set()
        self._list_cleared = False
        self.board_filter = "pending"
        self.board_rows: list[dict[str, Any]] = []
        self._quitting = False
        self._loading_settings = False
        self._extract_bridge: _ExtractionBridge | None = None
        self._extract_thread: threading.Thread | None = None
        self._conn_bridge: _ConnectionBridge | None = None
        self._conn_thread: threading.Thread | None = None
        self._email_bridge = None
        self._email_test_thread: threading.Thread | None = None
        # 邮件提醒后台派发器：弹窗展示后异步发信，绝不阻塞主线程
        self.email_center = mailer.EmailCenter(db_file=db_file, parent=self)

        self.setWindowTitle(APP_DISPLAY_NAME)
        if sys.platform != "darwin":
            # macOS 保留应用包内 app.icns 作为 Dock 图标，避免运行时覆盖导致发糊
            self.setWindowIcon(create_app_icon())
        self.resize(1200, 840)
        # 兼顾 13/14 寸笔记本与 Windows 125%/150% 缩放后的逻辑分辨率（如 1366×768@125% ≈ 1093×614）
        self.setMinimumSize(980, 600)
        # 读取外观主题配置并在构建界面前确定生效主题，避免首屏闪烁
        self.theme_mode = theme.normalize_mode(self.cfg.get("theme"))
        self._resolved_theme = theme.resolve_theme(self.theme_mode)
        theme.set_current_theme(self._resolved_theme, emit=False)
        theme.apply_app_palette(self._resolved_theme)
        self.setStyleSheet(theme.build_main_qss(self._resolved_theme))

        self._build_ui()
        self._build_tray()
        self._connect_notifier()
        self.email_center.result.connect(self._on_email_result)
        try:
            theme.bus.changed.connect(self._on_theme_changed)
            app = QApplication.instance()
            if app is not None:
                app.styleHints().colorSchemeChanged.connect(self._on_system_scheme_changed)
        except Exception:  # noqa: BLE001
            logger.exception("注册主题切换监听失败")
        self._load_settings_into_ui()
        self._refresh_rules_ui()
        self.refresh_board()
        self._populate_date_cards()
        self._start_manual_new(focus=False)
        self._switch_tab(0)
        self._sync_theme_controls()
        self._update_theme_toggle()
        self.statusBar().showMessage("本地数据已就绪 · 后台每 30 秒自动检查提醒")
        if auto_start:
            self.notifier.start()

    # ==================================================================
    # 界面搭建
    # ==================================================================

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("appRoot")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶部栏：第一行品牌 + 统计胶囊 / 主题按钮，第二行居中胶囊分段导航
        header = QFrame()
        header.setObjectName("appHeader")
        header.setFixedHeight(98)
        header_col = QVBoxLayout(header)
        header_col.setContentsMargins(22, 8, 22, 8)
        header_col.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        logo = QLabel()
        # 按屏幕缩放倍率取图，Retina / 高分屏下标题栏图标也保持锐利
        app = QApplication.instance()
        screen = app.primaryScreen() if app is not None else None
        dpr = max(1.0, float(screen.devicePixelRatio()) if screen is not None else 1.0)
        logo.setPixmap(create_app_icon(128).pixmap(QSize(34, 34), dpr))
        logo.setFixedSize(34, 34)
        top_row.addWidget(logo)

        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title_label = QLabel(APP_DISPLAY_NAME)
        title_label.setObjectName("appTitle")
        subtitle_label = QLabel("关键期限，提前守住 · 推演结果均为建议值，需人工确认")
        subtitle_label.setObjectName("appSubtitle")
        title_box.addWidget(title_label)
        title_box.addWidget(subtitle_label)
        top_row.addLayout(title_box)
        top_row.addStretch(1)

        self.header_summary_label = QLabel("逾期 0 · 今日 0 · 待办 0")
        self.header_summary_label.setObjectName("summaryPill")
        self.header_summary_label.setFixedHeight(32)
        self.header_summary_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        top_row.addWidget(self.header_summary_label, 0, Qt.AlignmentFlag.AlignVCenter)
        # 紧凑的太阳 / 月亮一键切换按钮（位于顶部栏右侧）
        self.btn_theme_toggle = QPushButton()
        self.btn_theme_toggle.setObjectName("themeToggle")
        self.btn_theme_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme_toggle.setFixedSize(32, 32)
        self.btn_theme_toggle.setIconSize(QSize(16, 16))
        self.btn_theme_toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_theme_toggle.setAccessibleName("一键切换浅色 / 深色主题")
        self.btn_theme_toggle.clicked.connect(self._toggle_theme)
        top_row.addWidget(self.btn_theme_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        header_col.addLayout(top_row)

        # 居中胶囊分段导航（选中项使用 bg_selected，不再使用矩形下划线 Tab）
        nav = QFrame()
        nav.setObjectName("navCapsule")
        nav_layout = QHBoxLayout(nav)
        nav_layout.setContentsMargins(4, 4, 4, 4)
        nav_layout.setSpacing(2)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_buttons: list[QPushButton] = []
        self._nav_icon_names = ("import-check", "board", "settings")
        for index, text in enumerate(("导入核对", "提醒看板", "设置与规则")):
            btn = QPushButton(text)
            btn.setObjectName("navTab")
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIconSize(QSize(16, 16))
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _checked=False, i=index: self._switch_tab(i))
            self.tab_group.addButton(btn, index)
            self.tab_buttons.append(btn)
            nav_layout.addWidget(btn)
        nav_row = QHBoxLayout()
        nav_row.setContentsMargins(0, 0, 0, 0)
        nav_row.addStretch(1)
        nav_row.addWidget(nav, 0, Qt.AlignmentFlag.AlignHCenter)
        nav_row.addStretch(1)
        header_col.addLayout(nav_row)
        root.addWidget(header)

        self.stack = QStackedWidget()
        self.stack.setObjectName("tabStack")
        self.page_import = self._build_import_tab()
        self.page_board = self._build_board_tab()
        self.page_settings = self._build_settings_tab()
        self.stack.addWidget(self.page_import)
        self.stack.addWidget(self.page_board)
        self.stack.addWidget(self.page_settings)
        root.addWidget(self.stack, 1)

        self.setCentralWidget(central)
        status = self.statusBar()
        status.setSizeGripEnabled(False)
        status.setFixedHeight(28)
        # 后台监控提示移至状态栏右侧，保持顶部栏轻量极简
        self.bg_hint_label = QLabel("● 后台监控运行中 · 每 30 秒检查")
        self.bg_hint_label.setObjectName("bgHint")
        status.addPermanentWidget(self.bg_hint_label)

    # ------------------------------------------------------------------

    def _build_tray(self) -> None:
        self.tray = TrayIcon(self)
        self.tray_available = bool(self.tray.isSystemTrayAvailable())
        self.tray.show_requested.connect(self.show_from_tray)
        self.tray.check_requested.connect(self._manual_check)
        self.tray.import_requested.connect(self._on_tray_import)
        self.tray.reminder_selected.connect(self.focus_reminder)
        self.tray.quit_requested.connect(self.quit_app)
        if self.tray_available:
            self.tray.show()
        # 定时刷新托盘预览（跨天/时间推移时统计与角标保持最新）
        self._tray_refresh_timer = QTimer(self)
        self._tray_refresh_timer.setInterval(60000)
        self._tray_refresh_timer.timeout.connect(self._refresh_tray_preview)
        self._tray_refresh_timer.start()

    def _refresh_tray_preview(self) -> None:
        try:
            preview = db.preview_reminders(limit=6, path=self.db_file)
        except Exception:  # noqa: BLE001
            logger.exception("查询托盘预览数据失败")
            return
        try:
            self.tray.set_preview(preview)
        except Exception:  # noqa: BLE001
            logger.exception("更新托盘预览失败")

    def _on_tray_import(self) -> None:
        """托盘菜单「导入新材料」：打开主界面导入页并唤起文件选择。"""
        self.show_from_tray()
        self._switch_tab(0)
        QTimer.singleShot(0, self._choose_file)

    def _connect_notifier(self) -> None:
        self.notifier.due.connect(self._on_due)
        self.notifier.changed.connect(self._on_notifier_changed)

    def _on_notifier_changed(self) -> None:
        self.refresh_board()

    def _manual_check(self) -> None:
        due = self.notifier.check_now()
        if due:
            self.statusBar().showMessage(f"发现 {len(due)} 条到期提醒，请处理提醒弹窗", 6000)
        else:
            self.statusBar().showMessage("已检查，暂无到期提醒", 5000)
            if not self.isVisible() and self.tray_available:
                self.tray.show_hint(APP_DISPLAY_NAME, "已检查，暂无到期提醒")

    def _on_due(self, reminders: list[dict[str, Any]]) -> None:
        """到期提醒统一进入单个队列弹窗：多条时排队/切换，避免休眠唤醒后叠弹遮满屏幕。"""
        fresh: list[dict[str, Any]] = []
        for reminder in reminders or []:
            try:
                rid = int(reminder["id"])
            except (KeyError, TypeError, ValueError):
                continue
            if rid in self.notifier.active_ids:
                continue
            self.notifier.mark_active(rid)
            fresh.append(reminder)
        popup = self.popup if (self.popup is not None and self.popup.is_alive()) else None
        if not fresh:
            if popup is not None:
                try:
                    popup.show()
                    popup.raise_()
                    popup.activateWindow()
                except Exception:  # noqa: BLE001
                    pass
            return
        if popup is None:
            try:
                popup = AlertPopup(fresh, self.notifier, now=datetime.now(), parent=None)
            except Exception:  # noqa: BLE001
                logger.exception("创建提醒弹窗失败")
                for item in fresh:
                    self.notifier.release(int(item["id"]))
                return
            popup.closed_for.connect(self._on_popup_closed)
            popup.locate_requested.connect(self._on_popup_locate)
            popup.all_handled.connect(self._on_popup_finished)
            self.popup = popup
            for item in fresh:
                self.popups[int(item["id"])] = popup
            # 先定位再显示，避免弹窗在屏幕左上角闪现
            popup.position_cascade(0, 1)
            popup.show()
            popup.raise_()
            popup.activateWindow()
        else:
            # 已有弹窗：新到期的提醒追加到队列尾部，不另开窗口
            popup.enqueue(fresh)
            for item in fresh:
                self.popups[int(item["id"])] = popup
            popup.show()
            popup.raise_()
            popup.activateWindow()
        if self.cfg.get("sound_enabled", True):
            play_alert_sound(True)
        # 本地强置顶弹窗与提示音已立即呈现；提醒邮件放到后台线程异步发送，绝不阻塞主线程
        self._dispatch_reminder_emails(fresh)
        self.refresh_board()

    def _dispatch_reminder_emails(self, reminders: list[dict[str, Any]]) -> int:
        """派发提醒邮件（后台线程发送，立即返回）。任何异常都只记日志，不影响弹窗与监控循环。"""
        try:
            center = getattr(self, "email_center", None)
            if center is None:
                return 0
            return int(center.dispatch_reminders(reminders))
        except Exception:  # noqa: BLE001
            logger.exception("派发提醒邮件失败（已忽略，不影响本地弹窗）")
            return 0

    def _on_email_result(self, result: dict[str, Any]) -> None:
        """后台邮件线程回传结果（主线程槽）：给出温和提示并记录脱敏后的最近状态。"""
        try:
            if str(result.get("kind") or "") != "reminder":
                return
            ok = bool(result.get("ok"))
            message = str(result.get("message") or "")
            if ok:
                short = f"提醒邮件已发送至 {result.get('recipient') or '收件邮箱'}"
                kind = "ok"
                status_color_kind = "ok"
            else:
                short = f"提醒邮件未发送：{message}（本地弹窗不受影响）"
                kind = "error"
                status_color_kind = "warning"
            status_text = short if ok else f"最近一次邮件发送失败：{message}（本地弹窗与提醒不受影响）"
            if hasattr(self, "email_status_label"):
                self._set_email_status(status_text, status_color_kind)
            self.statusBar().showMessage(short, 6000 if ok else 8000)
            try:
                stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
                self.cfg = config.update_config(
                    email_last_status=kind,
                    email_last_message=message if not ok else short,
                    email_last_at=stamp,
                )
            except Exception:  # noqa: BLE001
                logger.exception("记录最近邮件发送状态失败")
        except Exception:  # noqa: BLE001
            logger.exception("处理邮件发送结果失败")

    def _on_popup_finished(self) -> None:
        """队列弹窗全部处理完毕并关闭后的清理。"""
        popup = self.popup
        self.popup = None
        for rid in [k for k, v in self.popups.items() if v is popup]:
            self.popups.pop(rid, None)
            self.notifier.release(rid)
        if popup is not None:
            try:
                popup.deleteLater()
            except Exception:  # noqa: BLE001
                pass
        self.refresh_board()

    def _on_popup_closed(self, reminder_id: int, action: str) -> None:
        self.popups.pop(reminder_id, None)
        self.notifier.release(reminder_id)
        messages = {
            "complete": "已标记完成",
            "snooze": "已延后提醒，稍后会再次弹出",
            "locate": "已确认提醒，正在定位到原文",
        }
        message = messages.get(action, "提醒已处理")
        if self.popup is not None and self.popup.is_alive():
            remaining = max(0, self.popup.queue_size() - 1)
            if remaining > 0:
                message = f"{message} · 还有 {remaining} 条待处理提醒"
        self.statusBar().showMessage(message, 5000)
        self.refresh_board()

    def _on_popup_locate(self, reminder_id: int) -> None:
        # 弹窗尚未完成关闭，延迟到下一轮事件循环再打开主界面与编辑对话框
        QTimer.singleShot(0, lambda rid=reminder_id: self.locate_reminder(rid))

    def _close_popup_for(self, reminder_id: int) -> None:
        rid = int(reminder_id)
        popup = self.popups.pop(rid, None)
        if popup is None and self.popup is not None and rid in self.popup.queued_ids():
            popup = self.popup
        if popup is not None:
            try:
                popup.remove_reminder(rid)
            except Exception:  # noqa: BLE001
                logger.exception("从弹窗队列移除提醒失败")
        self.notifier.release(rid)

    def _close_all_popups(self) -> None:
        popup = self.popup
        self.popup = None
        released = set(self.popups.keys())
        if popup is not None:
            released.update(popup.queued_ids())
        self.popups.clear()
        for rid in released:
            self.notifier.release(rid)
        if popup is not None:
            try:
                popup.force_close()
                popup.deleteLater()
            except Exception:  # noqa: BLE001
                pass

    # ==================================================================
    # Tab 切换与窗口显示
    # ==================================================================

    def _switch_tab(self, index: int) -> None:
        index = max(0, min(2, int(index)))
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.tab_buttons):
            btn.blockSignals(True)
            btn.setChecked(i == index)
            btn.blockSignals(False)
        self._update_nav_icons()
        if index == 1:
            self.refresh_board()
        elif index == 2:
            self._populate_rules_table()

    # ==================================================================
    # 外观主题（浅色 / 深色 / 跟随系统）
    # ==================================================================

    def _update_nav_icons(self) -> None:
        """导航 Tab 图标：激活项用强调色（浅 #0B57D0 / 深 #A8C7FA），其余用次文字色。"""
        try:
            tokens = theme.current_tokens()
            current = self.stack.currentIndex() if hasattr(self, "stack") else 0
            for i, btn in enumerate(self.tab_buttons):
                name = self._nav_icon_names[i]
                color = tokens["accent"] if i == current else tokens["text_secondary"]
                btn.setIcon(theme.icon(name, size=16, color=color))
        except Exception:  # noqa: BLE001
            logger.exception("更新导航图标失败")

    def _update_theme_toggle(self) -> None:
        """更新太阳 / 月亮一键切换按钮的图标与提示。"""
        try:
            tokens = theme.current_tokens()
            dark = theme.current_theme() == "dark"
            icon_name = "sun" if dark else "moon"
            tip = "切换到浅色主题" if dark else "切换到深色主题"
            self.btn_theme_toggle.setIcon(
                theme.icon(icon_name, size=17, color=tokens["text_secondary"])
            )
            self.btn_theme_toggle.setToolTip(tip)
        except Exception:  # noqa: BLE001
            logger.exception("更新主题切换按钮失败")

    def _toggle_theme(self) -> None:
        """太阳 / 月亮按钮：在浅色与深色之间一键切换（写入显式模式）。"""
        target = "light" if theme.current_theme() == "dark" else "dark"
        self.apply_theme(target)
        self.statusBar().showMessage(
            f"外观主题已切换为「{theme.THEME_LABELS[target]}」", 4000
        )

    def apply_theme(self, mode: str, persist: bool = True) -> str:
        """切换外观主题：system / light / dark。

        - 持久化到 config.json（persist=True）；
        - 解析实际主题后通过事件总线即时刷新主窗口、看板、弹窗、托盘与权限弹窗。
        """
        normalized = theme.normalize_mode(mode)
        self.theme_mode = normalized
        if persist:
            try:
                self.cfg = config.update_config(theme=normalized)
            except Exception:  # noqa: BLE001
                logger.exception("保存外观主题配置失败")
        resolved = theme.resolve_theme(normalized)
        before = theme.current_theme()
        self._resolved_theme = resolved
        if before == resolved:
            # 生效主题未变化（如仅切换「跟随系统 → 浅色」）时总线不会派发，本地仍需同步控件
            self._on_theme_changed(resolved)
        else:
            theme.set_current_theme(resolved, emit=True)
        return resolved

    def _on_theme_changed(self, theme_name: str) -> None:
        """主题事件总线回调：同步刷新主窗口及其所有随主题着色的界面元素。"""
        try:
            self._resolved_theme = theme_name
            theme.apply_app_palette(theme_name)
            self.setStyleSheet(theme.build_main_qss(theme_name))
            self._update_nav_icons()
            self._update_theme_toggle()
            self._sync_theme_controls()
            self._refresh_import_theme()
            self._refresh_board_theme()
            self._refresh_llm_status_theme()
            self._refresh_email_status_theme()
            if hasattr(self, "tray"):
                self.tray.apply_theme(theme_name)
                self.tray._apply_preview_visuals()
        except Exception:  # noqa: BLE001
            logger.exception("刷新界面主题失败")

    def _on_system_scheme_changed(self, *_args) -> None:  # type: ignore[no-untyped-def]
        """系统深浅色变化：仅当用户选择「跟随系统」时自动切换。"""
        if getattr(self, "theme_mode", "system") != "system":
            return
        resolved = theme.resolve_theme("system")
        if resolved == theme.current_theme():
            return
        self._resolved_theme = resolved
        theme.set_current_theme(resolved, emit=True)

    def show_from_tray(self) -> None:
        try:
            self.setWindowState(
                (self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
            )
            self.show()
            self.raise_()
            self.activateWindow()
            QApplication.setActiveWindow(self)
        except Exception:  # noqa: BLE001
            logger.exception("显示主窗口失败")

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self._quitting:
            event.accept()
            return
        if self.tray_available and self.tray.isVisible():
            event.ignore()
            self.hide()
            if not self.cfg.get("close_hint_shown"):
                self.cfg = config.update_config(close_hint_shown=True)
            self.tray.show_hint(
                "仍在后台运行",
                "案件期限提醒已隐藏到系统托盘 / 菜单栏，到期仍会强置顶弹窗。可在托盘菜单选择「退出程序」真正退出。",
            )
            return
        # 极端情况下系统托盘不可用：不隐藏成无法恢复的后台进程，改为最小化
        event.ignore()
        self.showMinimized()

    def quit_app(self) -> None:
        self._quitting = True
        self.shutdown()
        QApplication.quit()

    def shutdown(self) -> None:
        self._quitting = True
        try:
            self.notifier.stop()
        except Exception:  # noqa: BLE001
            pass
        self._close_all_popups()
        try:
            self.tray.hide()
        except Exception:  # noqa: BLE001
            pass

    # ==================================================================
    # Tab 1：导入核对
    # ==================================================================

    def maybe_show_permission_guide(self) -> None:
        """启动时检测开机自启与通知权限；均已开启则静默，否则弹出引导对话框。"""
        try:
            cfg = config.load_config()
            self.cfg = cfg
            if bool(cfg.get("permission_prompt_suppressed", False)):
                return
            report = config.collect_permission_statuses()
            if not report.get("need_prompt"):
                return
            dialog = PermissionDialog(self, report)
            dialog.exec()
            self.cfg = config.load_config()
            self._refresh_permission_settings_ui()
        except Exception:  # noqa: BLE001 - 启动检查失败绝不阻塞使用
            logger.exception("启动权限检测/引导失败（已忽略）")
