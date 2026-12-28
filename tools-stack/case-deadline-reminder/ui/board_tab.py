"""Tab 2「提醒看板」：筛选、搜索、表格操作、编辑对话框与 CSV / HTML 导出。

由 ``ui/main_window.py`` 以 Mixin 方式组合进主窗口（所有 ``self.xxx`` 属性仍挂在 MainWindow 上）。
"""
from __future__ import annotations

import csv
import html
import io
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import db
from db import URGENCY_STYLES, urgency_info
from rules import RULE_NOTE, format_date_cn, parse_iso_date
from ui import theme
from ui.common import _WEEKDAYS, _short_dt
from ui.import_tab import ReminderForm

logger = logging.getLogger(__name__)

FILTER_DEFS = [
    ("overdue", "逾期"),
    ("today", "今日"),
    ("week", "7日内"),
    ("pending", "全部待办"),
    ("completed", "已完成"),
]


# ---------------------------------------------------------------------------
# 导出内容生成
# ---------------------------------------------------------------------------
def build_csv_text(rows: list[dict[str, Any]]) -> str:
    """生成当前看板列表的 CSV 文本（不含 BOM，写入文件时使用 utf-8-sig）。"""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "状态", "紧急度", "案件名称", "事项", "基准日期", "套用规则", "截止日期",
            "剩余天数", "提醒节点", "下次提醒时间", "备注", "原文依据", "来源文件",
            "创建时间", "完成时间",
        ]
    )
    for item in rows:
        status = "已完成" if item.get("status") == "completed" else "待办"
        urgency = item.get("urgency") or urgency_info(
            item.get("due_date", date.today().isoformat()), item.get("status", "pending")
        )
        nodes = str(item.get("remind_days_text") or "无")
        custom = item.get("custom_reminders") or []
        if custom:
            nodes += "；自定义：" + "、".join(_short_dt(t) for t in custom)
        writer.writerow(
            [
                status,
                urgency.get("label", ""),
                item.get("case_name", ""),
                item.get("title", ""),
                item.get("base_date", ""),
                item.get("rule_name", ""),
                item.get("due_date", ""),
                "—" if status == "已完成" else urgency.get("days_left", ""),
                nodes,
                "—" if status == "已完成" else _short_dt(item.get("next_remind_at")),
                item.get("note", ""),
                item.get("source_context", ""),
                item.get("source_file", ""),
                _short_dt(item.get("created_at")),
                _short_dt(item.get("completed_at")),
            ]
        )
    return output.getvalue()


def build_progress_html(rows: list[dict[str, Any]], now: datetime | None = None) -> str:
    """生成可离线打开、可直接打印的单页 HTML 进度表。"""
    now = now or datetime.now()
    total = len(rows)
    pending = sum(1 for r in rows if r.get("status") != "completed")
    completed = total - pending
    overdue = sum(
        1 for r in rows if r.get("status") != "completed" and parse_iso_date(r["due_date"]) < now.date()
    )
    table_rows: list[str] = []
    for index, item in enumerate(rows, 1):
        done = item.get("status") == "completed"
        u = urgency_info(item["due_date"], item.get("status", "pending"), now)
        status_text = "已完成" if done else "待办"
        status_bg = "#F3F4F6" if done else "#EEF2FF"
        status_fg = "#4B5563" if done else "#4338CA"
        remaining = "—" if done else str(u["label"])
        next_time = "—" if done else _short_dt(item.get("next_remind_at"))
        nodes = str(item.get("remind_days_text") or "无")
        custom = item.get("custom_reminders") or []
        if custom:
            nodes += "；自定义：" + "、".join(_short_dt(t) for t in custom)
        note = str(item.get("note") or "")
        context = str(item.get("source_context") or "")
        if len(context) > 140:
            context = context[:137] + "…"
        if len(note) > 90:
            note = note[:87] + "…"
        table_rows.append(
            "<tr>"
            f"<td class=\"num\">{index}</td>"
            f"<td><span class=\"pill\" style=\"background:{status_bg};color:{status_fg};\">{status_text}</span></td>"
            f"<td><span class=\"pill\" style=\"background:{u['bg']};color:{u['fg']};\">{html.escape(u['label'])}</span></td>"
            f"<td class=\"strong\">{html.escape(str(item.get('case_name', '')))}</td>"
            f"<td>{html.escape(str(item.get('title', '')))}</td>"
            f"<td class=\"nowrap\">{html.escape(str(item.get('due_date', '')))}</td>"
            f"<td class=\"nowrap\">{html.escape(remaining)}</td>"
            f"<td class=\"nowrap\">{html.escape(next_time)}</td>"
            f"<td>{html.escape(str(item.get('rule_name', '')))}</td>"
            f"<td class=\"small\">{html.escape(note) or '—'}</td>"
            f"<td class=\"small\">{html.escape(context) or '—'}</td>"
            "</tr>"
        )
    rows_html = "\n".join(table_rows) or (
        '<tr><td colspan="11" class="empty">当前筛选条件下没有提醒事项</td></tr>'
    )
    css = """
    * { box-sizing: border-box; }
    body { margin: 0; padding: 32px 24px 48px; background: #F5F6FA; color: #111827;
           font-family: "PingFang SC", "Microsoft YaHei", "Segoe UI", "Helvetica Neue", Arial, sans-serif; }
    .sheet { max-width: 1320px; margin: 0 auto; background: #FFFFFF; border-radius: 16px;
             box-shadow: 0 10px 30px rgba(17, 24, 39, 0.08); overflow: hidden; }
    .hero { padding: 28px 32px 22px; background: linear-gradient(135deg, #312E81 0%, #4F46E5 55%, #7C3AED 100%); color: #FFFFFF; }
    .hero h1 { margin: 0 0 6px; font-size: 26px; letter-spacing: 0.5px; }
    .hero p { margin: 0; font-size: 13px; color: rgba(255,255,255,0.82); }
    .stats { display: flex; flex-wrap: wrap; gap: 12px; padding: 20px 32px 4px; }
    .stat { flex: 1 1 150px; border: 1px solid #E6E8EF; border-radius: 12px; padding: 12px 16px; background: #FCFCFE; }
    .stat .k { font-size: 12px; color: #6B7280; margin-bottom: 4px; }
    .stat .v { font-size: 24px; font-weight: 800; color: #111827; }
    .stat.overdue .v { color: #7F1D1D; }
    .stat.today .v { color: #DC2626; }
    .stat.done .v { color: #047857; }
    .table-wrap { padding: 18px 24px 8px; overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    thead th { text-align: left; padding: 11px 10px; background: #F9FAFB; color: #6B7280; font-size: 12px;
               font-weight: 700; border-bottom: 1px solid #E5E7EB; white-space: nowrap; }
    tbody td { padding: 12px 10px; border-bottom: 1px solid #F1F2F6; vertical-align: top; line-height: 1.55; }
    tbody tr:hover { background: #FAFAFF; }
    .num { color: #9CA3AF; width: 36px; }
    .strong { font-weight: 700; }
    .nowrap { white-space: nowrap; }
    .small { font-size: 12px; color: #4B5563; max-width: 240px; }
    .pill { display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 12px; font-weight: 700; white-space: nowrap; }
    .empty { text-align: center; color: #9CA3AF; padding: 48px 10px !important; }
    .foot { padding: 14px 32px 24px; color: #6B7280; font-size: 12px; line-height: 1.7; }
    @media print {
      body { background: #FFFFFF; padding: 0; }
      .sheet { box-shadow: none; border-radius: 0; max-width: none; }
      .hero { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
      .table-wrap { overflow: visible; padding: 10px 12px; }
      table { font-size: 11px; }
      thead th, tbody td { padding: 7px 6px; }
      .small { max-width: none; }
      .stat, .pill { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    }
    """
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>案件期限提醒进度表 · {now.strftime('%Y-%m-%d')}</title>
<style>{css}</style>
</head>
<body>
<div class="sheet">
  <div class="hero">
    <h1>案件期限提醒进度表</h1>
    <p>生成时间：{now.strftime('%Y-%m-%d %H:%M')} · 共 {total} 条 · 数据来源：CaseDeadlineReminder 本地数据库</p>
  </div>
  <div class="stats">
    <div class="stat"><div class="k">全部事项</div><div class="v">{total}</div></div>
    <div class="stat"><div class="k">待办事项</div><div class="v">{pending}</div></div>
    <div class="stat overdue"><div class="k">已逾期</div><div class="v">{overdue}</div></div>
    <div class="stat done"><div class="k">已完成</div><div class="v">{completed}</div></div>
  </div>
  <div class="table-wrap">
    <table>
      <thead>
        <tr>
          <th>#</th><th>状态</th><th>紧急度</th><th>案件名称</th><th>事项</th><th>截止日期</th>
          <th>剩余</th><th>下次提醒</th><th>套用规则</th><th>备注</th><th>原文依据</th>
        </tr>
      </thead>
      <tbody>
{rows_html}
      </tbody>
    </table>
  </div>
  <div class="foot">
    重要提示：本进度表中的期限均为规则建议值，需结合原始材料与现行法律规定由承办人员人工确认。<br>
    本页面为离线单页文件，可直接用浏览器打开或按 Ctrl/Cmd + P 打印归档。
  </div>
</div>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 编辑提醒对话框
# ---------------------------------------------------------------------------
class ReminderDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        rules: list[dict[str, Any]],
        reminder: dict[str, Any],
    ) -> None:
        super().__init__(parent)
        self.setObjectName("reminderDialog")
        self.setWindowTitle("编辑提醒事项")
        self.setModal(True)
        self.resize(680, 840)
        self.setMinimumSize(600, 620)
        self._reminder = reminder

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(12)

        title = QLabel("编辑提醒事项")
        title.setObjectName("dialogTitle")
        outer.addWidget(title)
        subtitle = QLabel("保存后将按当前规则与提醒设置重新计算提醒节点；期限为建议值，需人工确认。")
        subtitle.setObjectName("dialogSubtitle")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("dialogContent")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 6, 0)
        content_layout.setSpacing(12)

        form_card = QFrame()
        form_card.setObjectName("panelCard")
        form_layout = QVBoxLayout(form_card)
        form_layout.setContentsMargins(20, 18, 20, 18)
        self.form = ReminderForm(rules)
        self.form.load_data(reminder, preserve_saved_due=True)
        form_layout.addWidget(self.form)
        content_layout.addWidget(form_card)

        context = str(reminder.get("source_context") or "").strip()
        source_text = str(reminder.get("source_text") or "")
        source_file = str(reminder.get("source_file") or "").strip()
        if context or source_text or source_file:
            source_card = QFrame()
            source_card.setObjectName("panelCard")
            source_layout = QVBoxLayout(source_card)
            source_layout.setContentsMargins(20, 16, 20, 18)
            source_layout.setSpacing(9)
            source_title = QLabel("原文依据")
            source_title.setObjectName("cardTitle")
            source_layout.addWidget(source_title)
            meta_parts = []
            if source_file:
                meta_parts.append(f"来源文件：{Path(source_file).name}")
            if reminder.get("base_date"):
                meta_parts.append(f"基准日：{reminder.get('base_date')}")
            meta_parts.append(f"套用规则：{reminder.get('rule_name', '')}")
            meta = QLabel(" · ".join(meta_parts))
            meta.setObjectName("cardDesc")
            meta.setWordWrap(True)
            source_layout.addWidget(meta)
            if context:
                snippet = QLabel(f"“{context}”")
                snippet.setObjectName("evidenceSnippet")
                snippet.setWordWrap(True)
                snippet.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                source_layout.addWidget(snippet)
            if source_text:
                text_view = QPlainTextEdit()
                text_view.setReadOnly(True)
                text_view.setMaximumHeight(160)
                shown = source_text[:6000]
                if len(source_text) > 6000:
                    shown += "\n\n……（原文较长，仅显示前 6000 字）"
                text_view.setPlainText(shown)
                source_layout.addWidget(text_view)
            if source_file and Path(source_file).exists():
                btn_open = QPushButton("打开原文件")
                btn_open.setObjectName("linkButton")
                btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_open.clicked.connect(
                    lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(source_file))
                )
                source_layout.addWidget(btn_open, 0, Qt.AlignmentFlag.AlignLeft)
            content_layout.addWidget(source_card)

        content_layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.setObjectName("secondaryButton")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save = QPushButton("保存修改")
        btn_save.setObjectName("primaryButton")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self._on_save)
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_save)
        outer.addLayout(buttons)

    def _on_save(self) -> None:
        if self.form.validate():
            self.accept()

    def reminder_data(self) -> dict[str, Any]:
        return self.form.to_data()


class BoardTabMixin:
    """Tab 2「提醒看板」的主窗口方法（组合进 MainWindow）。"""

    def _build_board_tab(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 8, 24, 14)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        self.filter_buttons: dict[str, QPushButton] = {}
        for key, text in FILTER_DEFS:
            btn = QPushButton(text)
            btn.setObjectName("filterPill")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self._set_board_filter(k))
            self.filter_group.addButton(btn)
            self.filter_buttons[key] = btn
            toolbar.addWidget(btn)
        self.filter_buttons["pending"].setChecked(True)
        toolbar.addStretch(1)

        self.board_search = QLineEdit()
        self.board_search.setObjectName("searchBox")
        self.board_search.setPlaceholderText("搜索案件、事项或备注…")
        self.board_search.setClearButtonEnabled(True)
        self.board_search.setFixedWidth(250)
        self._search_action = self.board_search.addAction(
            theme.icon("search", size=15, color=theme.current_tokens()["text_muted"]),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.board_search.textChanged.connect(lambda _text: self.refresh_board())
        toolbar.addWidget(self.board_search)

        self.btn_export_csv = QPushButton("导出 CSV")
        self.btn_export_csv.setObjectName("secondaryButton")
        self.btn_export_csv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_csv.clicked.connect(self._export_csv)
        self.btn_export_html = QPushButton("导出 HTML 进度表")
        self.btn_export_html.setObjectName("secondaryButton")
        self.btn_export_html.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_html.clicked.connect(self._export_html)
        toolbar.addWidget(self.btn_export_csv)
        toolbar.addWidget(self.btn_export_html)
        layout.addLayout(toolbar)

        card = QFrame()
        card.setObjectName("panelCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(10, 10, 10, 10)
        card_layout.setSpacing(0)

        self.board_table = QTableWidget(0, 7)
        self.board_table.setObjectName("boardTable")
        self.board_table.setHorizontalHeaderLabels(
            ["紧急度", "案件名称", "事项", "截止日期", "剩余", "下次提醒", "操作"]
        )
        header = self.board_table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.board_table.setColumnWidth(0, 150)
        self.board_table.setColumnWidth(3, 112)
        self.board_table.setColumnWidth(4, 108)
        self.board_table.setColumnWidth(5, 154)
        self.board_table.setColumnWidth(6, 186)
        self.board_table.verticalHeader().setVisible(False)
        self.board_table.verticalHeader().setDefaultSectionSize(44)
        self.board_table.setShowGrid(False)
        self.board_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.board_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.board_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.board_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.board_table.setAlternatingRowColors(False)
        self.board_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.board_table.cellDoubleClicked.connect(lambda _r, _c: self._edit_selected_board_row())
        # 整行悬停高亮：跟踪视口鼠标移动并刷新整行底色
        self._board_hover_row = -1
        self.board_table.setMouseTracking(True)
        self.board_table.viewport().setMouseTracking(True)
        self.board_table.viewport().installEventFilter(self)
        card_layout.addWidget(self.board_table)

        self.board_empty_widget = QWidget()
        empty_layout = QVBoxLayout(self.board_empty_widget)
        empty_layout.setContentsMargins(20, 50, 20, 50)
        empty_layout.setSpacing(8)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.board_empty_title = QLabel("暂无提醒事项")
        self.board_empty_title.setObjectName("emptyTitle")
        self.board_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.board_empty_subtitle = QLabel("在「导入核对」导入材料或手动新建，提醒会出现在这里。")
        self.board_empty_subtitle.setObjectName("emptySubtitle")
        self.board_empty_subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.board_empty_subtitle.setWordWrap(True)
        empty_layout.addWidget(self.board_empty_title)
        empty_layout.addWidget(self.board_empty_subtitle)
        card_layout.addWidget(self.board_empty_widget, 1)

        layout.addWidget(card, 1)
        return page

    # ------------------------------------------------------------------

    def _set_board_filter(self, key: str) -> None:
        self.board_filter = key
        btn = self.filter_buttons.get(key)
        if btn is not None:
            btn.setChecked(True)
        self.refresh_board()

    def refresh_board(self) -> None:
        try:
            now = datetime.now().replace(microsecond=0)
            keyword = self.board_search.text() if hasattr(self, "board_search") else ""
            rows = db.list_reminders(self.board_filter, keyword, now, path=self.db_file)
            stats = db.stats(now, path=self.db_file)
        except Exception:  # noqa: BLE001
            logger.exception("刷新看板失败")
            rows = []
            stats = {"overdue": 0, "today": 0, "week": 0, "pending": 0, "completed": 0}
            self.statusBar().showMessage("刷新看板失败，详情已写入日志", 5000)
        self.board_rows = rows
        self._update_filter_counts(stats)
        self.header_summary_label.setText(
            f"逾期 {stats['overdue']} · 今日 {stats['today']} · 待办 {stats['pending']}"
        )
        self._populate_board_table(rows)
        if rows:
            self.board_table.show()
            self.board_empty_widget.hide()
        else:
            self.board_table.hide()
            self.board_empty_widget.show()
            keyword = self.board_search.text().strip() if hasattr(self, "board_search") else ""
            if keyword:
                title, sub = "没有找到匹配的提醒", "试试更换关键词，或切换到其他筛选条件。"
            elif self.board_filter == "completed":
                title, sub = "还没有已完成的提醒", "完成提醒后会归档到这里，方便回顾与导出。"
            elif self.board_filter == "overdue":
                title, sub = "太棒了，目前没有逾期事项", "继续保持，所有期限都在掌控之中。"
            elif self.board_filter == "today":
                title, sub = "今天没有到期的提醒", "可以切换到「7日内」或「全部待办」查看后续安排。"
            elif self.board_filter == "week":
                title, sub = "未来 7 天没有到期的提醒", "可以切换到「全部待办」查看更远期的安排。"
            else:
                title, sub = "暂无提醒事项", "在「导入核对」导入材料或手动新建，提醒会出现在这里。"
            self.board_empty_title.setText(title)
            self.board_empty_subtitle.setText(sub)
        self._refresh_tray_preview()

    def _update_filter_counts(self, stats: dict[str, int]) -> None:
        counts = {
            "overdue": stats.get("overdue", 0),
            "today": stats.get("today", 0),
            "week": stats.get("week", 0),
            "pending": stats.get("pending", 0),
            "completed": stats.get("completed", 0),
        }
        for key, label in FILTER_DEFS:
            btn = self.filter_buttons.get(key)
            if btn is not None:
                btn.setText(f"{label} {counts[key]}")

    def _populate_board_table(self, rows: list[dict[str, Any]]) -> None:
        self.board_table.setUpdatesEnabled(False)
        self._board_hover_row = -1
        self.board_table.clearContents()
        self.board_table.setRowCount(0)
        try:
            for row_index, item in enumerate(rows):
                self.board_table.insertRow(row_index)
                self.board_table.setRowHeight(row_index, 44)
                rid = int(item["id"])
                done = item.get("status") == "completed"
                urgency = item.get("urgency") or urgency_info(item["due_date"], item["status"])
                style = URGENCY_STYLES[urgency["key"]]
                ucolors = theme.urgency_colors(str(urgency["key"]))
                tokens = theme.current_tokens()

                # 紧急度色条 + 状态胶囊（随主题切换配色）
                urgency_widget = QWidget()
                u_layout = QHBoxLayout(urgency_widget)
                u_layout.setContentsMargins(10, 0, 4, 0)
                u_layout.setSpacing(7)
                bar = QFrame()
                bar.setFixedSize(3, 24)
                bar.setStyleSheet(f"background:{ucolors['bar']}; border-radius:1px; border:none;")
                u_layout.addWidget(bar)
                pill = QLabel(str(urgency["label"]))
                pill.setStyleSheet(
                    f"background:{ucolors['bg']}; color:{ucolors['fg']}; border:1px solid {ucolors['bg']}; "
                    "border-radius:11px; padding:3px 9px; font-size:12px; font-weight:600;"
                )
                u_layout.addWidget(pill)
                u_layout.addStretch(1)
                self.board_table.setCellWidget(row_index, 0, urgency_widget)

                case_item = QTableWidgetItem(str(item.get("case_name") or ""))
                case_item.setToolTip(
                    f"{item.get('case_name', '')}\n规则：{item.get('rule_name', '')}\n备注：{item.get('note') or '无'}"
                )
                self.board_table.setItem(row_index, 1, case_item)

                title_item = QTableWidgetItem(str(item.get("title") or ""))
                title_item.setToolTip(
                    f"{item.get('title', '')}\n提醒节点：{item.get('remind_days_text', '无')}"
                    + (f"\n原文：{item.get('source_context', '')[:160]}" if item.get("source_context") else "")
                )
                self.board_table.setItem(row_index, 2, title_item)

                due = parse_iso_date(item["due_date"])
                due_item = QTableWidgetItem(str(item["due_date"]))
                due_item.setFont(theme.tabular_font(self.board_table.font()))
                due_item.setToolTip(
                    f"{format_date_cn(item['due_date'])}（{_WEEKDAYS[due.weekday()]}）\n基准日：{item.get('base_date', '')}\n套用规则：{item.get('rule_name', '')}"
                )
                self.board_table.setItem(row_index, 3, due_item)

                remaining_item = QTableWidgetItem(str(urgency["label"]))
                remaining_item.setFont(theme.tabular_font(self.board_table.font()))
                remaining_item.setForeground(QColor(ucolors["fg"]))
                remaining_item.setToolTip(f"截止日：{format_date_cn(item['due_date'])}（{RULE_NOTE}）")
                self.board_table.setItem(row_index, 4, remaining_item)

                if done:
                    next_text = "—"
                    next_color = QColor(tokens["text_muted"])
                    next_tip = "事项已完成"
                elif rid in self.notifier.active_ids:
                    next_text = "正在提醒"
                    next_color = QColor(tokens["danger"])
                    next_tip = "强置顶提醒弹窗正在等待人工确认"
                elif item.get("next_remind_at"):
                    next_text = _short_dt(item.get("next_remind_at"))
                    next_color = QColor(tokens["text_secondary"])
                    next_tip = f"下次提醒：{item.get('next_remind_at')}（本机时间）"
                else:
                    # 待办但已无后续未触发节点：统一显示破折号，不留白
                    next_text = "—"
                    next_color = QColor(tokens["text_muted"])
                    next_tip = "无后续提醒"
                next_item = QTableWidgetItem(next_text)
                next_item.setFont(theme.tabular_font(self.board_table.font()))
                next_item.setForeground(next_color)
                next_item.setToolTip(next_tip)
                self.board_table.setItem(row_index, 5, next_item)

                action_widget = QWidget()
                a_layout = QHBoxLayout(action_widget)
                a_layout.setContentsMargins(8, 0, 6, 0)
                a_layout.setSpacing(4)
                if done:
                    btn_primary = QPushButton("恢复")
                    btn_primary.setObjectName("rowButton")
                    btn_primary.setToolTip("恢复为待办并按当前设置重建提醒节点")
                    btn_primary.clicked.connect(
                        lambda _checked=False, r=rid: self._reopen_from_board(r)
                    )
                else:
                    btn_primary = QPushButton("完成")
                    btn_primary.setObjectName("rowButtonPrimary")
                    btn_primary.setToolTip("标记为已完成，取消后续提醒")
                    btn_primary.clicked.connect(
                        lambda _checked=False, r=rid: self._complete_from_board(r)
                    )
                btn_edit = QPushButton("编辑")
                btn_edit.setObjectName("rowButton")
                btn_edit.clicked.connect(lambda _checked=False, r=rid: self._edit_reminder(r))
                btn_delete = QPushButton("删除")
                btn_delete.setObjectName("rowButtonDanger")
                btn_delete.clicked.connect(lambda _checked=False, r=rid: self._delete_reminder(r))
                for btn in (btn_primary, btn_edit, btn_delete):
                    btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn.setFixedHeight(28)
                    btn.setAutoDefault(False)
                    a_layout.addWidget(btn)
                a_layout.addStretch(1)
                self.board_table.setCellWidget(row_index, 6, action_widget)
        finally:
            self.board_table.setUpdatesEnabled(True)

    def eventFilter(self, obj, event) -> bool:  # type: ignore[no-untyped-def]
        """看板表格视口：鼠标悬停时整行高亮为 bg_hover，离开时恢复。"""
        try:
            table = getattr(self, "board_table", None)
            if table is not None and obj is table.viewport():
                etype = event.type()
                if etype == QEvent.Type.MouseMove:
                    index = table.indexAt(event.position().toPoint())
                    self._apply_board_hover_row(index.row() if index.isValid() else -1)
                elif etype == QEvent.Type.Leave:
                    self._apply_board_hover_row(-1)
        except Exception:  # noqa: BLE001
            pass
        return super().eventFilter(obj, event)

    def _apply_board_hover_row(self, row: int) -> None:
        """整行悬停底色（仅视觉，不改变选中态与业务数据）。"""
        try:
            if row == getattr(self, "_board_hover_row", -1):
                return
            tokens = theme.current_tokens()
            hover_brush = QBrush(QColor(tokens["bg_hover"]))
            clear_brush = QBrush()
            prev = getattr(self, "_board_hover_row", -1)
            for r in (prev, row):
                if 0 <= r < self.board_table.rowCount():
                    brush = hover_brush if r == row else clear_brush
                    for col in range(1, 6):
                        cell = self.board_table.item(r, col)
                        if cell is not None:
                            cell.setBackground(brush)
            self._board_hover_row = row
        except Exception:  # noqa: BLE001
            pass

    def _complete_from_board(self, reminder_id: int) -> None:
        ok = self.notifier.complete(reminder_id)
        if ok:
            self._close_popup_for(reminder_id)
            self.refresh_board()
            self.statusBar().showMessage("已标记完成，后续提醒已取消", 5000)
        else:
            QMessageBox.warning(self, "操作失败", "标记完成失败，请稍后重试。")

    def _reopen_from_board(self, reminder_id: int) -> None:
        try:
            db.reopen_reminder(reminder_id, path=self.db_file)
        except Exception as exc:  # noqa: BLE001
            logger.exception("恢复提醒失败")
            QMessageBox.warning(self, "恢复失败", f"无法恢复该提醒：{exc}")
            return
        self.notifier.notify_changed()
        self.refresh_board()
        self.statusBar().showMessage("已恢复为待办，并按当前设置重建提醒节点", 5000)
        QTimer.singleShot(0, self.notifier.check_now)

    def _edit_selected_board_row(self) -> None:
        row = self.board_table.currentRow()
        if 0 <= row < len(self.board_rows):
            self._edit_reminder(int(self.board_rows[row]["id"]))

    def _edit_reminder(self, reminder_id: int) -> bool:
        reminder = db.get_reminder(reminder_id, path=self.db_file)
        if not reminder:
            QMessageBox.information(self, "提醒不存在", "该提醒可能已被删除。")
            self.refresh_board()
            return False
        self._close_popup_for(reminder_id)
        dialog = ReminderDialog(self, self.rules, reminder)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if accepted:
            try:
                db.update_reminder(reminder_id, dialog.reminder_data(), path=self.db_file)
            except Exception as exc:  # noqa: BLE001
                logger.exception("保存提醒修改失败")
                QMessageBox.warning(self, "保存失败", f"无法保存修改：{exc}")
                QTimer.singleShot(0, self.notifier.check_now)
                return False
            self.notifier.notify_changed()
            self.refresh_board()
            self.statusBar().showMessage("修改已保存，提醒节点已重新计算", 5000)
            QTimer.singleShot(0, self.notifier.check_now)
            return True
        QTimer.singleShot(0, self.notifier.check_now)
        return False

    def _delete_reminder(self, reminder_id: int) -> None:
        reminder = next((r for r in self.board_rows if int(r["id"]) == int(reminder_id)), None)
        label = f"{reminder['case_name']} · {reminder['title']}" if reminder else f"#{reminder_id}"
        answer = QMessageBox.question(
            self,
            "删除提醒",
            f"确定删除「{label}」吗？\n\n删除后无法恢复，相关提醒任务将一并移除。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            db.delete_reminder(reminder_id, path=self.db_file)
        except Exception as exc:  # noqa: BLE001
            logger.exception("删除提醒失败")
            QMessageBox.warning(self, "删除失败", f"无法删除该提醒：{exc}")
            return
        self._close_popup_for(reminder_id)
        self.notifier.notify_changed()
        self.refresh_board()
        self.statusBar().showMessage("提醒已删除", 5000)

    def locate_reminder(self, reminder_id: int) -> None:
        """弹窗点击「定位查看原文」后：切换到看板、选中并打开原文详情。"""
        self.show_from_tray()
        self._switch_tab(1)
        self.board_filter = "pending"
        for key, btn in self.filter_buttons.items():
            btn.setChecked(key == "pending")
        if self.board_search.text():
            self.board_search.blockSignals(True)
            self.board_search.clear()
            self.board_search.blockSignals(False)
        self.refresh_board()
        index = next(
            (i for i, item in enumerate(self.board_rows) if int(item["id"]) == int(reminder_id)), -1
        )
        if index >= 0:
            self.board_table.selectRow(index)
            self.board_table.scrollToItem(self.board_table.item(index, 1))
        QTimer.singleShot(0, lambda rid=reminder_id: self._edit_reminder(rid))

    def focus_reminder(self, reminder_id: int) -> None:
        """托盘预览点击某条事项：切换到提醒看板、定位并短暂高亮该行。"""
        reminder = None
        try:
            reminder = db.get_reminder(int(reminder_id), path=self.db_file)
        except Exception:  # noqa: BLE001
            logger.exception("读取待定位提醒失败")
        self.show_from_tray()
        self._switch_tab(1)
        target_filter = (
            "completed" if reminder is not None and reminder.get("status") == "completed" else "pending"
        )
        self.board_filter = target_filter
        for key, btn in self.filter_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == target_filter)
            btn.blockSignals(False)
        if self.board_search.text():
            self.board_search.blockSignals(True)
            self.board_search.clear()
            self.board_search.blockSignals(False)
        self.refresh_board()
        index = next(
            (i for i, item in enumerate(self.board_rows) if int(item["id"]) == int(reminder_id)), -1
        )
        if index < 0:
            self.statusBar().showMessage("未找到该提醒，可能已被删除或完成", 4000)
            return
        self.board_table.selectRow(index)
        self.board_table.setCurrentCell(index, 1)
        anchor = self.board_table.item(index, 1)
        if anchor is not None:
            self.board_table.scrollToItem(anchor, QAbstractItemView.ScrollHint.PositionAtCenter)
        self._flash_board_row(index)

    def _refresh_board_theme(self) -> None:
        """主题切换后刷新搜索图标与表格配色（重绘整表）。"""
        try:
            if hasattr(self, "_search_action"):
                self._search_action.setIcon(
                    theme.icon("search", size=15, color=theme.current_tokens()["text_muted"])
                )
            self.refresh_board()
        except Exception:  # noqa: BLE001
            logger.exception("刷新看板主题失败")

    def _flash_board_row(self, row: int) -> None:
        """短暂高亮指定行（1.6 秒），帮助快速定位。"""
        try:
            flash_bg = QColor(theme.current_tokens()["warning_bg"])
            for col in range(1, 6):
                cell = self.board_table.item(row, col)
                if cell is not None:
                    cell.setData(Qt.ItemDataRole.BackgroundRole, flash_bg)

            def _clear() -> None:
                try:
                    for col in range(self.board_table.columnCount()):
                        cell = self.board_table.item(row, col)
                        if cell is not None:
                            cell.setData(Qt.ItemDataRole.BackgroundRole, None)
                except RuntimeError:
                    pass  # 行已被刷新重建

            QTimer.singleShot(1600, _clear)
        except Exception:  # noqa: BLE001
            pass

    def _default_export_dir(self) -> Path:
        desktop = Path.home() / "Desktop"
        return desktop if desktop.exists() else Path.home()

    def _export_csv(self) -> None:
        if not self.board_rows:
            QMessageBox.information(self, "暂无可导出内容", "当前筛选条件下没有提醒事项。")
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        default_path = self._default_export_dir() / f"案件期限提醒_{stamp}.csv"
        path, _selected = QFileDialog.getSaveFileName(
            self, "导出 CSV", str(default_path), "CSV 文件 (*.csv)"
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".csv":
            target = target.with_suffix(".csv")
        try:
            text = build_csv_text(self.board_rows)
            with open(target, "w", encoding="utf-8-sig", newline="") as handle:
                handle.write(text)
        except Exception as exc:  # noqa: BLE001
            logger.exception("导出 CSV 失败")
            QMessageBox.warning(self, "导出失败", f"无法写入 CSV 文件：{exc}")
            return
        self.statusBar().showMessage(f"已导出 {len(self.board_rows)} 条提醒到 {target}", 6000)
        QMessageBox.information(
            self, "导出成功", f"已导出 {len(self.board_rows)} 条提醒到：\n{target}"
        )

    def _export_html(self) -> None:
        if not self.board_rows:
            QMessageBox.information(self, "暂无可导出内容", "当前筛选条件下没有提醒事项。")
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        default_path = self._default_export_dir() / f"案件期限提醒进度表_{stamp}.html"
        path, _selected = QFileDialog.getSaveFileName(
            self, "导出单页 HTML 进度表", str(default_path), "HTML 文件 (*.html)"
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() not in (".html", ".htm"):
            target = target.with_suffix(".html")
        try:
            page_html = build_progress_html(self.board_rows, datetime.now())
            target.write_text(page_html, encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            logger.exception("导出 HTML 失败")
            QMessageBox.warning(self, "导出失败", f"无法写入 HTML 文件：{exc}")
            return
        self.statusBar().showMessage(f"已导出单页 HTML 进度表到 {target}", 6000)
        QMessageBox.information(
            self,
            "导出成功",
            f"已导出 {len(self.board_rows)} 条提醒到：\n{target}\n\n将用默认浏览器打开该进度表。",
        )
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ==================================================================
    # Tab 3：设置与规则
    # ==================================================================
