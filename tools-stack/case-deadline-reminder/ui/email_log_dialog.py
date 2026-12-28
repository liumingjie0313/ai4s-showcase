"""「邮件发送记录」对话框：展示 email_logs 痕迹、筛选搜索、失败重试、CSV 导出与清理。

沿用 Gemini 风格与浅色 / 深色双主题：所有配色取自 ``ui.theme`` 的语义 token。
合规底线：界面与导出只展示痕迹表中的标题 / 摘要字段，绝不展示 SMTP 授权码或原文备注。
"""
from __future__ import annotations

import csv
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import config
import db
import mailer
from ui import theme

logger = logging.getLogger(__name__)

EMAIL_LOG_DIALOG_TITLE = "邮件发送记录"
EMAIL_LOG_FILTERS: tuple[tuple[str, str], ...] = (
    ("all", "全部"),
    ("sent", "已发送"),
    ("failed", "未发送(失败)"),
    ("skipped", "已跳过"),
)
EMAIL_LOG_COLUMNS = ("状态", "触发时间", "案件 / 事项", "收件邮箱", "模式", "说明 / 失败原因", "操作")
CLEAR_OPTIONS: tuple[tuple[str, int | None], ...] = (
    ("清理 30 天前", 30),
    ("清理 90 天前", 90),
    ("清理全部记录", None),
)


class _RetryBridge(QObject):
    """后台重试线程桥接：发送完成后回到主线程更新界面。"""

    done = Signal(int, bool, str)


def _status_label(status: str) -> str:
    return db.EMAIL_LOG_STATUS_LABELS.get(str(status or "").lower(), "已跳过")


def _mode_label(summary_only: bool) -> str:
    return "摘要" if summary_only else "完整"


class EmailLogDetailDialog(QDialog):
    """单条邮件发送痕迹只读详情弹窗（浅色 / 深色主题同步适配）。"""

    def __init__(self, parent: QWidget | None, log: dict[str, Any]) -> None:
        super().__init__(parent)
        self.log = dict(log)
        self.setObjectName("emailLogDetailDialog")
        self.setWindowTitle("邮件发送痕迹详情")
        self.setModal(True)
        self.resize(640, 560)
        self.setMinimumSize(540, 460)
        self.setStyleSheet(theme.build_main_qss(theme.current_theme()))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 18)
        outer.setSpacing(10)

        title = QLabel(f"发送记录 #{self.log.get('id', '')}", self)
        title.setObjectName("dialogTitle")
        outer.addWidget(title)
        subtitle = QLabel(
            "痕迹仅保存标题与摘要信息；不包含 SMTP 授权码、API Key、原文摘录与敏感备注。",
            self,
        )
        subtitle.setObjectName("dialogSubtitle")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)

        box = QFrame(self)
        box.setObjectName("emailLogBox")
        form = QFormLayout(box)
        form.setContentsMargins(16, 14, 16, 14)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        def value_label(text: str) -> QLabel:
            label = QLabel(str(text or "—"), box)
            label.setObjectName("emailLogValue")
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            return label

        status = str(self.log.get("status") or "")
        colors = theme.email_log_colors(status)
        status_badge = QLabel(_status_label(status), box)
        status_badge.setStyleSheet(
            f"background:{colors['bg']}; color:{colors['fg']}; border-radius:10px; "
            "padding:3px 10px; font-size:12px; font-weight:600;"
        )
        status_badge.setSizePolicy(status_badge.sizePolicy().horizontalPolicy(), status_badge.sizePolicy().verticalPolicy())
        status_row = QWidget(box)
        status_layout = QHBoxLayout(status_row)
        status_layout.setContentsMargins(0, 0, 0, 0)
        status_layout.addWidget(status_badge)
        status_layout.addStretch(1)

        reminder_id = self.log.get("reminder_id")
        node_key = str(self.log.get("node_key") or "")
        kind_text = "测试邮件 / 独立记录" if node_key == mailer.LOG_NODE_TEST else "提醒节点"
        rows: list[tuple[str, Any]] = [
            ("状态", status_row),
            ("触发时间", value_label(str(self.log.get("created_at") or ""))),
            (
                "发送成功时间",
                value_label(str(self.log.get("sent_at") or "未发送（无成功时间）")),
            ),
            ("案件名称", value_label(str(self.log.get("case_name") or ""))),
            ("事项标题", value_label(str(self.log.get("event_title") or ""))),
            ("关联提醒", value_label(f"#{reminder_id}" if reminder_id is not None else "无")),
            ("提醒节点", value_label(f"{node_key or '—'}（{kind_text}）")),
            ("收件邮箱", value_label(str(self.log.get("recipient") or ""))),
            (
                "内容模式",
                value_label(
                    "仅发送摘要（不含原文摘录与备注）"
                    if self.log.get("is_summary_only", True)
                    else "完整（附带原文摘录与备注）"
                ),
            ),
            ("邮件标题", value_label(str(self.log.get("subject") or ""))),
            ("说明 / 失败原因", value_label(str(self.log.get("error_reason") or ""))),
        ]
        for label_text, widget in rows:
            lbl = QLabel(label_text, box)
            lbl.setObjectName("fieldLabel")
            form.addRow(lbl, widget)
        outer.addWidget(box, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.btn_close_detail = QPushButton("关闭", self)
        self.btn_close_detail.setObjectName("primaryButton")
        self.btn_close_detail.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close_detail.clicked.connect(self.close)
        footer.addWidget(self.btn_close_detail)
        outer.addLayout(footer)


class EmailLogDialog(QDialog):
    """「邮件发送记录」独立弹窗。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        db_file: str | Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.db_file = db_file
        self._status_filter = "all"
        self._rows: list[dict[str, Any]] = []
        self._retry_buttons: dict[int, QPushButton] = {}
        self._retry_thread: threading.Thread | None = None
        self._retry_bridge: _RetryBridge | None = None
        self._feedback_kind = "normal"

        self.setObjectName("emailLogDialog")
        self.setWindowTitle(EMAIL_LOG_DIALOG_TITLE)
        self.setModal(True)
        self.resize(1120, 700)
        self.setMinimumSize(920, 560)
        self.setStyleSheet(theme.build_main_qss(theme.current_theme()))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 18)
        outer.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title = QLabel(EMAIL_LOG_DIALOG_TITLE, self)
        title.setObjectName("dialogTitle")
        title_box.addWidget(title)
        subtitle = QLabel(
            "记录每次提醒与测试邮件的发送结果（已发送 / 未发送失败 / 已跳过）。"
            "痕迹只保存标题与摘要信息，绝不写入 SMTP 授权码、API Key 或原文备注。",
            self,
        )
        subtitle.setObjectName("dialogSubtitle")
        subtitle.setWordWrap(True)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)
        self.btn_close = QPushButton("关闭", self)
        self.btn_close.setObjectName("secondaryButton")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.close)
        header.addWidget(self.btn_close, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(header)

        # ---- 顶部统计胶囊 ----
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        self.pill_all = QLabel("全部 0", self)
        self.pill_all.setObjectName("logPill")
        self.pill_sent = QLabel("已发送 0", self)
        self.pill_sent.setObjectName("logPillSent")
        self.pill_failed = QLabel("未发送/失败 0", self)
        self.pill_failed.setObjectName("logPillFailed")
        self.pill_skipped = QLabel("已跳过 0", self)
        self.pill_skipped.setObjectName("logPillSkipped")
        self.stats_pills: dict[str, QLabel] = {
            "all": self.pill_all,
            "sent": self.pill_sent,
            "failed": self.pill_failed,
            "skipped": self.pill_skipped,
        }
        for pill in self.stats_pills.values():
            stats_row.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
        stats_row.addStretch(1)
        outer.addLayout(stats_row)

        # ---- 状态筛选 + 搜索 ----
        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)
        segment = QFrame(self)
        segment.setObjectName("themeSegment")
        seg_layout = QHBoxLayout(segment)
        seg_layout.setContentsMargins(3, 3, 3, 3)
        seg_layout.setSpacing(2)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        self.filter_buttons: dict[str, QPushButton] = {}
        for key, text in EMAIL_LOG_FILTERS:
            btn = QPushButton(text, segment)
            btn.setObjectName("themeSegmentBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setChecked(key == "all")
            btn.clicked.connect(lambda _checked=False, k=key: self._on_filter_clicked(k))
            self.filter_group.addButton(btn)
            self.filter_buttons[key] = btn
            seg_layout.addWidget(btn)
        filter_row.addWidget(segment)

        self.search_edit = QLineEdit(self)
        self.search_edit.setObjectName("searchBox")
        self.search_edit.setPlaceholderText("搜索案件名称、事项标题、收件邮箱或原因")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search_changed)
        filter_row.addWidget(self.search_edit, 1)
        outer.addLayout(filter_row)

        # ---- 记录表格 ----
        box = QFrame(self)
        box.setObjectName("emailLogBox")
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(1, 1, 1, 1)
        box_layout.setSpacing(0)
        self.table = QTableWidget(0, len(EMAIL_LOG_COLUMNS), box)
        self.table.setObjectName("emailLogTable")
        self.table.setHorizontalHeaderLabels(list(EMAIL_LOG_COLUMNS))
        header_view = self.table.horizontalHeader()
        header_view.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header_view.setHighlightSections(False)
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 138)
        self.table.setColumnWidth(1, 158)
        self.table.setColumnWidth(3, 190)
        self.table.setColumnWidth(4, 76)
        self.table.setColumnWidth(6, 116)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(54)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setMinimumHeight(320)
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)
        box_layout.addWidget(self.table)
        outer.addWidget(box, 1)

        # ---- 底部操作 ----
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.feedback_label = QLabel("", self)
        self.feedback_label.setObjectName("emailLogFeedback")
        self.feedback_label.setWordWrap(True)
        footer.addWidget(self.feedback_label, 1)
        self.btn_refresh = QPushButton("刷新", self)
        self.btn_refresh.setObjectName("secondaryButton")
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.clicked.connect(self.refresh_all)
        self.btn_export_csv = QPushButton("导出 CSV", self)
        self.btn_export_csv.setObjectName("secondaryButton")
        self.btn_export_csv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_csv.setToolTip("将当前筛选结果导出为 CSV（UTF-8 带 BOM，可直接用 Excel 打开）")
        self.btn_export_csv.clicked.connect(self._export_csv)
        self.btn_clear_logs = QPushButton("清理旧记录", self)
        self.btn_clear_logs.setObjectName("secondaryButton")
        self.btn_clear_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_logs.setToolTip("二次确认后可清理 30 天前、90 天前或全部邮件发送记录")
        self.btn_clear_logs.clicked.connect(self._clear_logs)
        footer.addWidget(self.btn_refresh)
        footer.addWidget(self.btn_export_csv)
        footer.addWidget(self.btn_clear_logs)
        outer.addLayout(footer)

        self.refresh_all()

    # ------------------------------------------------------------------
    # 数据刷新与渲染
    # ------------------------------------------------------------------
    def _refresh_stats(self) -> None:
        try:
            stats = db.get_email_log_stats(path=self.db_file)
        except Exception:  # noqa: BLE001
            logger.exception("读取邮件发送统计失败")
            stats = {"total": 0, "sent": 0, "failed": 0, "skipped": 0}
        self.pill_all.setText(f"全部 {stats['total']}")
        self.pill_sent.setText(f"已发送 {stats['sent']}")
        self.pill_failed.setText(f"未发送/失败 {stats['failed']}")
        self.pill_skipped.setText(f"已跳过 {stats['skipped']}")

    def _load_rows(self) -> list[dict[str, Any]]:
        try:
            rows = db.list_email_logs(
                status_filter=self._status_filter,
                keyword=self.search_edit.text(),
                limit=500,
                path=self.db_file,
            )
        except Exception:  # noqa: BLE001
            logger.exception("读取邮件发送记录失败")
            rows = []
        self._rows = rows
        return rows

    def _set_feedback(self, text: str, kind: str = "normal") -> None:
        self._feedback_kind = kind
        self.feedback_label.setText(text)
        self.feedback_label.setStyleSheet(
            f"color:{theme.status_color(kind)}; font-size:13px; background:transparent; "
            f"font-weight:{'600' if kind != 'normal' else '400'};"
        )

    def refresh_all(self, message: str | None = None, kind: str = "normal") -> None:
        """重新读取统计与记录并重绘表格；可传入自定义反馈文案。"""
        self._refresh_stats()
        rows = self._load_rows()
        self._populate_table(rows)
        if message is None:
            if rows:
                message = f"共 {len(rows)} 条记录（双击某行查看详情；仅「未发送/失败」记录支持重试发送）。"
            else:
                message = "暂无符合条件的邮件发送记录。"
            kind = "normal"
        self._set_feedback(message, kind)

    def _populate_table(self, rows: list[dict[str, Any]]) -> None:
        self.table.setRowCount(0)
        self._retry_buttons.clear()
        self.table.setRowCount(len(rows))
        for row_index, log in enumerate(rows):
            status = str(log.get("status") or "skipped").lower()
            # 0 状态徽章
            badge_holder = QWidget(self.table)
            badge_holder.setStyleSheet("background: transparent;")
            badge_holder.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            badge_layout = QHBoxLayout(badge_holder)
            badge_layout.setContentsMargins(10, 0, 8, 0)
            badge_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            colors = theme.email_log_colors(status)
            badge = QLabel(_status_label(status), badge_holder)
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            badge.setStyleSheet(
                f"background:{colors['bg']}; color:{colors['fg']}; border-radius:10px; "
                "padding:3px 9px; font-size:12px; font-weight:600;"
            )
            badge_layout.addWidget(badge)
            self.table.setCellWidget(row_index, 0, badge_holder)

            created_at = str(log.get("created_at") or "").replace("T", " ")[:19]
            case_name = str(log.get("case_name") or "").strip() or "未命名案件"
            event_title = str(log.get("event_title") or "").strip() or "期限事项"
            subject_line = f"{case_name} · {event_title}"
            recipient = str(log.get("recipient") or "").strip() or "—"
            mode_text = _mode_label(bool(log.get("is_summary_only", True)))
            reason = str(log.get("error_reason") or "").strip()
            if status == "sent":
                reason_text = "已发送成功"
            else:
                reason_text = reason or ("发送失败" if status == "failed" else "已跳过")

            texts = {
                1: (created_at or "—", created_at),
                2: (subject_line, f"{case_name}\n{event_title}\n邮件标题：{log.get('subject') or '—'}"),
                3: (recipient, recipient),
                4: (mode_text, "仅发送摘要（不含原文摘录与敏感备注）" if mode_text == "摘要" else "完整内容（含原文摘录与备注）"),
                5: (reason_text, reason_text),
            }
            for column, (text, tip) in texts.items():
                item = QTableWidgetItem(text)
                item.setToolTip(tip)
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row_index, column, item)

            log_id = int(log.get("id"))
            if status == "failed":
                holder = QWidget(self.table)
                holder.setStyleSheet("background: transparent;")
                holder_layout = QHBoxLayout(holder)
                holder_layout.setContentsMargins(6, 0, 6, 0)
                holder_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                retry_btn = QPushButton("重试发送", holder)
                retry_btn.setObjectName("rowButtonPrimary")
                retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                retry_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                retry_btn.setToolTip("在后台线程重新发送该条失败邮件（不会阻塞界面）")
                retry_btn.clicked.connect(lambda _checked=False, lid=log_id: self._retry_log(lid))
                holder_layout.addWidget(retry_btn)
                self._retry_buttons[log_id] = retry_btn
                self.table.setCellWidget(row_index, 6, holder)
            else:
                action_item = QTableWidgetItem("—")
                action_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row_index, 6, action_item)

    # ------------------------------------------------------------------
    # 筛选 / 搜索 / 详情
    # ------------------------------------------------------------------
    def _on_filter_clicked(self, key: str) -> None:
        key = key if key in dict(EMAIL_LOG_FILTERS) else "all"
        self._status_filter = key
        btn = self.filter_buttons.get(key)
        if btn is not None and not btn.isChecked():
            btn.setChecked(True)
        self.refresh_all()

    def _on_search_changed(self, _text: str = "") -> None:
        self.refresh_all()

    def refresh_from_signal(self, _result: Any = None) -> None:
        """主窗口邮件派发回传结果时自动刷新记录（弹窗打开期间）。"""
        try:
            self.refresh_all()
        except Exception:  # noqa: BLE001
            logger.exception("刷新邮件发送记录失败")

    def _on_row_double_clicked(self, row: int, _column: int = 0) -> None:
        if 0 <= row < len(self._rows):
            dialog = EmailLogDetailDialog(self, self._rows[row])
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()

    # ------------------------------------------------------------------
    # 失败重试（后台线程）
    # ------------------------------------------------------------------
    def _retry_log(self, log_id: int) -> None:
        if self._retry_thread is not None and self._retry_thread.is_alive():
            return
        btn = self._retry_buttons.get(int(log_id))
        if btn is not None:
            btn.setEnabled(False)
            btn.setText("发送中…")
        self._set_feedback(
            f"正在后台重试发送记录 #{log_id}（最长等待 {mailer.SMTP_TIMEOUT} 秒，不会阻塞界面）…",
            "loading",
        )
        bridge = _RetryBridge(self)
        bridge.done.connect(self._on_retry_done)
        self._retry_bridge = bridge

        def _worker() -> None:
            try:
                ok, message = mailer.retry_email_log(int(log_id), db_file=self.db_file)
            except Exception as exc:  # noqa: BLE001
                logger.exception("重试发送线程异常 #%s", log_id)
                ok, message = False, f"重试发送失败：{mailer.redact_secret(exc)}"
            try:
                bridge.done.emit(int(log_id), bool(ok), str(message))
            except RuntimeError:
                pass  # 对话框已关闭

        thread = threading.Thread(
            target=_worker, name=f"cdr-email-retry-{log_id}", daemon=True
        )
        self._retry_thread = thread
        thread.start()

    def _on_retry_done(self, log_id: int, ok: bool, message: str) -> None:
        if self._retry_bridge is not None:
            self._retry_bridge.deleteLater()
        self._retry_bridge = None
        self._retry_thread = None
        prefix = "重试发送成功" if ok else "重试发送失败"
        self.refresh_all(
            message=f"记录 #{log_id}：{message or prefix}（界面与发送状态已刷新）",
            kind="ok" if ok else "error",
        )

    # ------------------------------------------------------------------
    # CSV 导出
    # ------------------------------------------------------------------
    def _default_export_path(self) -> Path:
        try:
            base = config.get_data_dir()
        except Exception:  # noqa: BLE001
            base = Path.home()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return Path(base) / f"email-logs-{stamp}.csv"

    def _write_csv(self, target: str | Path) -> int:
        """把当前筛选结果写入 CSV（UTF-8 带 BOM），返回写入条数。"""
        path = Path(target).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = self._rows
        headers = [
            "序号",
            "状态",
            "触发时间",
            "发送成功时间",
            "案件名称",
            "事项标题",
            "提醒节点",
            "收件邮箱",
            "模式",
            "邮件标题",
            "说明/失败原因",
            "关联提醒ID",
        ]
        with open(path, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            for log in rows:
                writer.writerow(
                    [
                        log.get("id") or "",
                        _status_label(str(log.get("status") or "")),
                        str(log.get("created_at") or ""),
                        str(log.get("sent_at") or ""),
                        str(log.get("case_name") or ""),
                        str(log.get("event_title") or ""),
                        str(log.get("node_key") or ""),
                        str(log.get("recipient") or ""),
                        _mode_label(bool(log.get("is_summary_only", True))),
                        str(log.get("subject") or ""),
                        str(log.get("error_reason") or ""),
                        "" if log.get("reminder_id") is None else log.get("reminder_id"),
                    ]
                )
        return len(rows)

    def _export_csv(self) -> None:
        default_path = str(self._default_export_path())
        selected, _filter = QFileDialog.getSaveFileName(
            self, "导出邮件发送记录（当前筛选结果）", default_path, "CSV 文件 (*.csv)"
        )
        if not selected:
            return
        target = Path(selected)
        if target.suffix.lower() != ".csv":
            target = target.with_suffix(".csv")
        try:
            count = self._write_csv(target)
        except Exception as exc:  # noqa: BLE001
            logger.exception("导出邮件发送记录 CSV 失败")
            self._set_feedback(f"导出 CSV 失败：{exc}", "error")
            QMessageBox.warning(self, "导出失败", f"无法写入 CSV 文件：\n{exc}")
            return
        self._set_feedback(f"已导出 {count} 条记录到：{target}", "ok")
        QMessageBox.information(
            self,
            "导出成功",
            f"已将 {count} 条邮件发送记录导出到：\n{target}\n\nCSV 不含 SMTP 授权码、API Key 或原文备注。",
        )

    # ------------------------------------------------------------------
    # 清理旧记录（二次确认）
    # ------------------------------------------------------------------
    def _clear_logs_by_days(self, days: int | None) -> int:
        removed = db.clear_email_logs(before_days=days, path=self.db_file)
        if days is None:
            scope = "全部邮件发送记录"
        else:
            scope = f"{int(days)} 天前的邮件发送记录"
        self.refresh_all(message=f"已清理{scope}，共删除 {removed} 条。", kind="ok")
        return removed

    def _clear_logs(self) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("清理旧记录")
        box.setText("请选择要清理的邮件发送记录范围：")
        box.setInformativeText(
            "清理后不可恢复；提醒事项、规则库、邮件配置与历史备份文件不会受影响。"
        )
        buttons: dict[str, QPushButton] = {}
        for label, days in CLEAR_OPTIONS:
            role = (
                QMessageBox.ButtonRole.DestructiveRole
                if days is None
                else QMessageBox.ButtonRole.AcceptRole
            )
            buttons[str(days)] = box.addButton(label, role)
        btn_cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is None or clicked is btn_cancel:
            return
        for key, btn in buttons.items():
            if clicked is btn:
                days = None if key == "None" else int(key)
                try:
                    self._clear_logs_by_days(days)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("清理邮件发送记录失败")
                    self._set_feedback(f"清理失败：{exc}", "error")
                    QMessageBox.warning(self, "清理失败", f"无法清理邮件发送记录：\n{exc}")
                return
