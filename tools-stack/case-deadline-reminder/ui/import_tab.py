"""Tab 1「导入核对」：拖拽上传、日期卡片、确认表单与预计提醒时间预览。

由 ``ui/main_window.py`` 以 Mixin 方式组合进主窗口（所有 ``self.xxx`` 属性仍挂在 MainWindow 上）。
"""
from __future__ import annotations

import html
import logging
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDate, QDateTime, QObject, QSize, QTime, Qt, QTimer, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

import db
import extractor
from extractor import SUPPORTED_EXTENSIONS, SUPPORTED_FILTER, ExtractionError
from rules import (
    RULE_CUSTOM,
    RULE_NOTE,
    UNIT_LABELS,
    compute_due_date,
    format_date_cn,
    get_rule,
    parse_iso_date,
    postpone_suggestion,
    rule_offset_label,
)
from ui import theme
from ui.date_inputs import NoWheelDateEdit, NoWheelDateTimeEdit, attach_calendar_theme
from ui.common import (
    BASE_DAY_OPTIONS,
    _WEEKDAYS,
    _from_qdate,
    _qdt_to_py,
    _repolish,
    _to_qdate,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 日期高亮与预计提醒时间预览
# ---------------------------------------------------------------------------
def build_highlight_html(item: dict[str, Any]) -> str:
    """把日期原文在上下文片段中高亮显示（HTML）。"""
    prefix = str(item.get("prefix") or "")
    suffix = str(item.get("suffix") or "")
    raw = str(item.get("raw") or item.get("date") or "")
    snippet = str(item.get("snippet") or "")
    if not prefix and not suffix and snippet and raw not in snippet:
        prefix = snippet + " ｜ 日期："
    tokens = theme.current_tokens()
    return (
        html.escape(prefix)
        + f'<span style="background-color:{tokens["highlight_bg"]}; color:{tokens["highlight_fg"]}; font-weight:700;">'
        + html.escape(raw)
        + "</span>"
        + html.escape(suffix)
    )


def build_source_preview_html(item: dict[str, Any], theme_name: str | None = None) -> str:
    """原文预览富文本：完整展示扩展上下文，并高亮目标日期本身。"""
    tokens = theme.tokens_for(theme_name) if theme_name in theme.TOKENS else theme.current_tokens()
    raw = str(item.get("raw") or item.get("date") or "")
    has_full = "full_prefix" in item or "full_suffix" in item
    if has_full:
        prefix = str(item.get("full_prefix") or "")
        suffix = str(item.get("full_suffix") or "")
    else:
        prefix = str(item.get("prefix") or "")
        suffix = str(item.get("suffix") or "")
    full_context = str(item.get("full_context") or "")
    if not prefix and not suffix and full_context:
        idx = full_context.find(raw) if raw else -1
        if idx >= 0:
            prefix, suffix = full_context[:idx], full_context[idx + len(raw):]
        else:
            prefix = full_context + " ｜ 日期："
    if not prefix and not suffix:
        snippet = str(item.get("snippet") or "")
        if snippet and raw and raw not in snippet:
            prefix = snippet + " ｜ 日期："
        elif snippet and raw in snippet:
            idx = snippet.find(raw)
            prefix, suffix = snippet[:idx], snippet[idx + len(raw):]
        elif not snippet:
            prefix = raw
    return (
        f'<div style="color:{tokens["text"]}; font-size:14px; line-height:180%;">'
        + html.escape(prefix)
        + f'<span style="background-color:{tokens["highlight_bg"]}; color:{tokens["highlight_fg"]}; font-weight:700;">'
        + html.escape(raw)
        + "</span>"
        + html.escape(suffix)
        + "</div>"
    )


def preview_plain_text(item: dict[str, Any]) -> str:
    """预览 / 复制的纯文本：优先扩展原文 full_context，旧数据回退 snippet。"""
    full = str(item.get("full_context") or "").strip()
    if full:
        return full
    snippet = str(item.get("snippet") or "").strip()
    if snippet:
        return snippet
    prefix = str(item.get("prefix") or "")
    suffix = str(item.get("suffix") or "")
    raw = str(item.get("raw") or item.get("date") or "")
    return f"{prefix}{raw}{suffix}"


def build_reminder_preview(
    due_date: str | date | None,
    remind_days: list[int] | None,
    custom_times: list[str] | None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """计算预计提醒时间列表：按时间升序、自动去重，并按真实调度规则精确标注已过节点。

    标注规则与保存后 ``db._rebuild_schedule`` 的实际处理保持一致：
    - 提前 N 天节点已过 09:00：保存后不会补弹 → ``（已过，将跳过）``；
    - 截止当天节点已过 09:00（截止日即今天）：保存后立即提醒 → ``（已过 09:00，保存后将立即提醒）``；
    - 截止日已早于今天：当天节点转为立即触发的逾期提醒 → ``（截止日已过，保存后将立即提醒）``；
    - 自定义时间已过：保存后不补弹 → ``（已过，将跳过）``。
    """
    now = (now or datetime.now()).replace(microsecond=0)
    if not due_date:
        return []
    try:
        due = due_date if isinstance(due_date, date) and not isinstance(due_date, datetime) else parse_iso_date(due_date)
    except Exception:  # noqa: BLE001
        return []
    today = now.date()

    entries: dict[datetime, dict[str, Any]] = {}

    def _add(trigger: datetime, label: str, kind: str) -> None:
        trigger = trigger.replace(second=0, microsecond=0)
        if trigger in entries:
            return
        # 与 db._rebuild_schedule 一致：trigger <= now 视为已过
        past = trigger <= now
        past_note = ""
        immediate = False
        if past:
            if kind == "due":
                past_note = PREVIEW_OVERDUE_NOTE if due < today else PREVIEW_DUE_TODAY_NOTE
                immediate = True
            else:
                past_note = PREVIEW_SKIP_NOTE
        entries[trigger] = {
            "dt": trigger,
            "time_text": trigger.strftime("%Y-%m-%d %H:%M"),
            "label": label,
            "kind": kind,
            "past": past,
            "past_note": past_note,
            "immediate": immediate,
        }

    days = sorted({int(d) for d in (remind_days or []) if int(d) >= 0}, reverse=True)
    for day in days:
        target_date = due - timedelta(days=day)
        trigger = datetime.combine(target_date, time(9, 0))
        _add(trigger, "截止当天" if day == 0 else f"提前 {day} 天", "due" if day == 0 else "advance")

    for raw in custom_times or []:
        text = str(raw or "").strip()
        if not text:
            continue
        trigger: datetime | None = None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
            try:
                trigger = datetime.strptime(text, fmt)
                break
            except ValueError:
                trigger = None
        if trigger is None:
            try:
                trigger = db.parse_dt(text)
            except Exception:  # noqa: BLE001
                continue
        _add(trigger, "自定义", "custom")

    return [entries[key] for key in sorted(entries)]


PREVIEW_SKIP_NOTE = "（已过，将跳过）"
PREVIEW_DUE_TODAY_NOTE = "（已过 09:00，保存后将立即提醒）"
PREVIEW_OVERDUE_NOTE = "（截止日已过，保存后将立即提醒）"
PREVIEW_EMPTY_TEXT = "请至少勾选一个提前天数或添加自定义时间"


def build_preview_html(entries: list[dict[str, Any]]) -> str:
    """把预览条目渲染为富文本行：每条配状态小胶囊（已过将跳过 / 立即提醒 / 即将触发）。"""
    tokens = theme.current_tokens()
    if not entries:
        return f'<span style="color:{tokens["text_muted"]};">{html.escape(PREVIEW_EMPTY_TEXT)}</span>'
    parts: list[str] = []
    for entry in entries:
        time_text = html.escape(str(entry.get("time_text") or ""))
        label = html.escape(str(entry.get("label") or ""))
        if entry.get("past"):
            note = html.escape(str(entry.get("past_note") or PREVIEW_SKIP_NOTE))
            if entry.get("immediate"):
                pill_bg, pill_fg = tokens["danger_bg"], tokens["danger_fg"]
                time_color = tokens["danger_fg"]
            else:
                pill_bg, pill_fg = tokens["warning_bg"], tokens["warning_fg"]
                time_color = tokens["warning_fg"]
            parts.append(
                '<div style="margin:4px 0;">'
                f'<span style="color:{time_color}; font-weight:600;">{time_text}</span>'
                f'<span style="color:{tokens["text_muted"]};">&nbsp;·&nbsp;{label}&nbsp;</span>'
                f'<span style="background-color:{pill_bg}; color:{pill_fg}; font-weight:600;">'
                f"&nbsp;{note}&nbsp;</span>"
                "</div>"
            )
        else:
            parts.append(
                '<div style="margin:4px 0;">'
                f'<span style="color:{tokens["text_primary"]}; font-weight:600;">{time_text}</span>'
                f'<span style="color:{tokens["text_muted"]};">&nbsp;·&nbsp;{label}&nbsp;</span>'
                f'<span style="background-color:{tokens["accent_soft"]}; color:{tokens["accent_soft_fg"]}; '
                'font-weight:600;">&nbsp;即将触发&nbsp;</span>'
                "</div>"
            )
    return "".join(parts)


# ---------------------------------------------------------------------------
# 拖拽上传区域 / 日期卡片 / 确认表单
# ---------------------------------------------------------------------------
class DropZone(QFrame):
    file_dropped = Signal(str)
    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(100)
        self._enabled = True

        layout = QHBoxLayout(self)
        layout.setContentsMargins(22, 14, 22, 14)
        layout.setSpacing(14)

        self.btn_manual = None  # 先占位，稍后赋值（apply_theme 可能在构造中触发）
        self.icon_label = QLabel(self)
        self.icon_label.setObjectName("dropIcon")
        self.icon_label.setFixedSize(44, 44)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._apply_icon_theme()
        layout.addWidget(self.icon_label)
        try:
            theme.bus.changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001
            pass

        text_box = QVBoxLayout()
        text_box.setSpacing(3)
        title = QLabel("拖拽案件材料到此处，或点击选择文件", self)
        title.setObjectName("dropTitle")
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        subtitle = QLabel(
            "支持 PDF、DOCX、JPG、JPEG、PNG · 本地离线解析，扫描件自动 OCR", self
        )
        subtitle.setObjectName("dropSubtitle")
        subtitle.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text_box.addWidget(title)
        text_box.addWidget(subtitle)
        layout.addLayout(text_box, 1)

        self.btn_manual = QPushButton("手动新建", self)
        self.btn_manual.setObjectName("secondaryButton")
        self.btn_manual.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manual.setToolTip("不使用材料，直接手动填写提醒事项")
        layout.addWidget(self.btn_manual)

    def _apply_icon_theme(self) -> None:
        """上传图标随主题强调色重新着色。"""
        try:
            self.icon_label.setPixmap(
                theme.icon_pixmap("upload", size=24, color=theme.current_tokens()["accent"])
            )
        except Exception:  # noqa: BLE001
            pass

    def apply_theme(self) -> None:
        self._apply_icon_theme()

    def _on_theme_changed(self, _theme_name: str) -> None:
        self._apply_icon_theme()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.setProperty("disabled", not enabled)
        self.setAcceptDrops(enabled)
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor
        )
        self.btn_manual.setEnabled(enabled)
        _repolish(self)

    @staticmethod
    def _supported_paths(mime: Any) -> list[str]:
        paths: list[str] = []
        if not mime.hasUrls():
            return paths
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if Path(path).suffix.lower() in SUPPORTED_EXTENSIONS:
                paths.append(path)
        return paths

    def dragEnterEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self._enabled and self._supported_paths(event.mimeData()):
            self.setProperty("dragActive", True)
            _repolish(self)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self._enabled and self._supported_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        self.setProperty("dragActive", False)
        _repolish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        self.setProperty("dragActive", False)
        _repolish(self)
        if not self._enabled:
            event.ignore()
            return
        paths = self._supported_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        self.file_dropped.emit(paths[0])

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if (
            self._enabled
            and event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


# ---------------------------------------------------------------------------
# 日期卡片
# ---------------------------------------------------------------------------
def is_distractor_item(item: dict[str, Any]) -> bool:
    """纯视觉判定：低置信度的通用「日期事项」视为干扰日期并弱化展示（不影响业务逻辑）。"""
    try:
        confidence = float(item.get("confidence", 1.0))
    except (TypeError, ValueError):
        confidence = 1.0
    rule_id = str(item.get("suggested_rule_id") or "custom").strip()
    hint = str(item.get("event_hint") or "").strip()
    return rule_id == "custom" and hint in ("", "日期事项") and confidence <= 0.55


def _card_bar_kind(item: dict[str, Any], added: bool, distractor: bool) -> str:
    """左侧 3px 语义色条：已加入=成功绿 / 干扰=置灰 / 逾期=红 / 7 天内=琥珀 / 其余=强调蓝。"""
    if added:
        return "success"
    if distractor:
        return "muted"
    try:
        due = parse_iso_date(str(item.get("date") or ""))
    except Exception:  # noqa: BLE001
        return "accent"
    delta = (due - date.today()).days
    if delta < 0:
        return "danger"
    if delta <= 7:
        return "warning"
    return "accent"


class DateCard(QFrame):
    selected = Signal(int)
    delete_requested = Signal(int)
    preview_requested = Signal(int)

    def __init__(
        self,
        index: int,
        item: dict[str, Any],
        added: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.index = index
        self.item = item
        self._selected = False
        self._added = added
        self._distractor = is_distractor_item(item)
        self.setObjectName("dateCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("selected", False)
        self.setProperty("added", added)
        self.setProperty("distractor", self._distractor)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)
        # 左侧 3px 语义色条（随紧急度 / 已加入 / 干扰状态变化）
        self.accent_bar = QFrame(self)
        self.accent_bar.setObjectName("dateCardBar")
        self.accent_bar.setFixedWidth(3)
        self.accent_bar.setProperty("kind", _card_bar_kind(item, added, self._distractor))
        self.accent_bar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        outer.addWidget(self.accent_bar)

        body = QWidget(self)
        body.setObjectName("transparentPane")
        outer.addWidget(body, 1)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)

        # 第一行：日期 + 事件 + 右上角直删按钮（按钮固定宽度，不挤压文字）
        top = QHBoxLayout()
        top.setSpacing(8)
        date_label = QLabel(str(item.get("date", "")), body)
        date_label.setObjectName("dateValue")
        date_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        top.addWidget(date_label, 0, Qt.AlignmentFlag.AlignTop)

        hint_label = QLabel(str(item.get("event_hint") or "日期事项"), body)
        hint_label.setObjectName("dateHint")
        hint_label.setWordWrap(True)
        hint_label.setMinimumWidth(60)
        hint_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hint_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        top.addWidget(hint_label, 1)

        self.btn_delete = QPushButton("", body)
        self.btn_delete.setObjectName("cardDeleteButton")
        self.btn_delete.setIcon(theme.icon("delete", size=13, color=theme.current_tokens()["text_muted"]))
        self.btn_delete.setIconSize(QSize(13, 13))
        self.btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete.setFixedSize(26, 26)
        self.btn_delete.setToolTip("移除此条日期")
        self.btn_delete.setAccessibleName("移除此条日期")
        self.btn_delete.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_delete.clicked.connect(self._emit_delete)
        top.addWidget(self.btn_delete, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)

        # 第二行：建议规则 + 来源/已加入标签
        badges = QHBoxLayout()
        badges.setSpacing(6)
        meta = QLabel(
            f"建议规则：{item.get('suggested_rule_name') or '自定义日期'} · 建议值，需人工确认",
            body,
        )
        meta.setObjectName("dateMeta")
        meta.setWordWrap(True)
        meta.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        meta.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        badges.addWidget(meta, 1)

        source = str(item.get("source") or "local")
        source_label = QLabel("大模型" if source == "llm" else "本地规则", body)
        source_label.setObjectName("dateSourceLlm" if source == "llm" else "dateSourceLocal")
        source_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        badges.addWidget(source_label, 0, Qt.AlignmentFlag.AlignVCenter)

        if added:
            added_label = QLabel("已加入", body)
            added_label.setObjectName("dateAdded")
            added_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            badges.addWidget(added_label, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(badges)

        snippet_label = QLabel(body)
        snippet_label.setObjectName("dateSnippet")
        snippet_label.setTextFormat(Qt.TextFormat.RichText)
        snippet_label.setText(build_highlight_html(item))
        snippet_label.setWordWrap(True)
        snippet_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(snippet_label)
        self._snippet_label = snippet_label

        # 第三行：预览原文（只读弹窗展示扩展上下文并高亮目标日期）
        preview_row = QHBoxLayout()
        preview_row.setContentsMargins(0, 0, 0, 0)
        preview_row.setSpacing(6)
        preview_row.addStretch(1)
        self.btn_preview_source = QPushButton("预览原文", body)
        self.btn_preview_source.setObjectName("sourcePreviewButton")
        self.btn_preview_source.setIcon(theme.icon("eye", size=12, color=theme.current_tokens()["accent"]))
        self.btn_preview_source.setIconSize(QSize(12, 12))
        self.btn_preview_source.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_preview_source.setToolTip("查看该日期所在的扩展原文（目标日期高亮）")
        self.btn_preview_source.setAccessibleName("预览原文")
        self.btn_preview_source.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_preview_source.clicked.connect(self._emit_preview)
        preview_row.addWidget(self.btn_preview_source, 0)
        layout.addLayout(preview_row)

    def _emit_delete(self) -> None:
        self.delete_requested.emit(self.index)

    def _emit_preview(self) -> None:
        self.preview_requested.emit(self.index)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self.setProperty("selected", selected)
        self._snippet_label.setProperty("selected", selected)
        _repolish(self)
        _repolish(self._snippet_label)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.selected.emit(self.index)
        super().mouseReleaseEvent(event)


# ---------------------------------------------------------------------------
# 可复用的提醒事项表单（导入核对 + 编辑对话框）
# ---------------------------------------------------------------------------
class ReminderForm(QWidget):
    def __init__(self, rules: list[dict[str, Any]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rules: list[dict[str, Any]] = [dict(r) for r in rules]
        self._loading = False
        self._custom_times: list[str] = []
        self._day_checks: dict[int, QCheckBox] = {}
        self._due_iso = ""
        # 人工点击「一键顺延」后的截止日覆盖值（仅对当前规则推演结果生效，不自动改写）
        self._due_override: date | None = None
        self._override_for = ""
        self._build_ui()

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(11)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self._form_layout = form

        def label(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setObjectName("fieldLabel")
            return lbl

        self.case_edit = QLineEdit()
        self.case_edit.setPlaceholderText("如：张某诉李某买卖合同纠纷案")
        self.case_edit.setClearButtonEnabled(True)
        form.addRow(label("案件名称"), self.case_edit)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("如：上诉期届满 / 开庭时间 / 续冻提醒")
        self.title_edit.setClearButtonEnabled(True)
        form.addRow(label("事件标题"), self.title_edit)

        self.base_date = NoWheelDateEdit()
        self.base_date.setCalendarPopup(True)
        self.base_date.setToolTip("点击输入框或右侧日历图标展开日历选择日期（滚轮不会误改数值）")
        self.base_date.setDisplayFormat("yyyy-MM-dd")
        self.base_date.setDate(QDate.currentDate())
        self.base_date.setMinimumDate(QDate(1900, 1, 1))
        self.base_date.setMaximumDate(QDate(2100, 12, 31))
        form.addRow(label("基准日期"), self.base_date)

        self.rule_combo = QComboBox()
        self.rule_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.rule_combo.setMinimumContentsLength(12)
        self.rule_combo.view().setMinimumWidth(400)
        for rule in self._rules:
            self.rule_combo.addItem(rule["name"], rule["id"])
        form.addRow(label("套用规则"), self.rule_combo)

        self.foreign_check = QCheckBox("适用涉外 30 日宽展期")
        self.foreign_check.hide()
        form.addRow(self.foreign_check)

        # 截止日期高光子卡片：大号日期 + 「建议值，需人工确认」柔和琥珀胶囊 + 顺延提示
        self.due_card = QFrame()
        self.due_card.setObjectName("dueCard")
        due_box = QVBoxLayout(self.due_card)
        due_box.setContentsMargins(14, 12, 14, 12)
        due_box.setSpacing(6)
        due_top = QHBoxLayout()
        due_top.setSpacing(8)
        self.due_value_label = QLabel("—")
        self.due_value_label.setObjectName("dueValue")
        self.due_value_label.setWordWrap(True)
        self.due_value_label.setFont(theme.tabular_font(self.due_value_label.font()))
        self.due_badge_label = QLabel("建议值，需人工确认")
        self.due_badge_label.setObjectName("dueBadge")
        self.due_badge_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        due_top.addWidget(self.due_value_label, 1)
        due_top.addWidget(self.due_badge_label, 0, Qt.AlignmentFlag.AlignTop)
        self.due_hint_label = QLabel("")
        self.due_hint_label.setObjectName("dueHint")
        self.due_hint_label.setWordWrap(True)
        # 届满日落在周末/法定休假日时的顺延提示 + 「一键顺延」小按钮（纯建议，由律师主动点击确认）
        self.due_postpone_widget = QWidget()
        postpone_layout = QHBoxLayout(self.due_postpone_widget)
        postpone_layout.setContentsMargins(0, 0, 0, 0)
        postpone_layout.setSpacing(8)
        self.due_postpone_label = QLabel("")
        self.due_postpone_label.setObjectName("duePostponeHint")
        self.due_postpone_label.setWordWrap(True)
        self.btn_postpone_due = QPushButton("一键顺延")
        self.btn_postpone_due.setObjectName("postponeButton")
        self.btn_postpone_due.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_postpone_due.setAutoDefault(False)
        self.btn_postpone_due.setDefault(False)
        self.btn_postpone_due.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_postpone_due.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_postpone_due.clicked.connect(self._postpone_due)
        postpone_layout.addWidget(self.due_postpone_label, 1)
        postpone_layout.addWidget(self.btn_postpone_due, 0, Qt.AlignmentFlag.AlignTop)
        self.due_postpone_widget.hide()
        due_box.addLayout(due_top)
        due_box.addWidget(self.due_hint_label)
        due_box.addWidget(self.due_postpone_widget)
        form.addRow(label("截止日期"), self.due_card)

        days_box = QVBoxLayout()
        days_box.setSpacing(4)
        self.days_widget = QWidget()
        self.days_grid = QGridLayout(self.days_widget)
        self.days_grid.setContentsMargins(0, 0, 0, 0)
        self.days_grid.setHorizontalSpacing(6)
        self.days_grid.setVerticalSpacing(6)
        days_box.addWidget(self.days_widget)
        days_hint = QLabel("默认每天 09:00 触发；当天节点若已过 09:00 将立即提醒。")
        days_hint.setObjectName("fieldHint")
        days_hint.setWordWrap(True)
        days_box.addWidget(days_hint)
        form.addRow(label("提前提醒"), days_box)

        custom_box = QVBoxLayout()
        custom_box.setSpacing(5)
        custom_row = QHBoxLayout()
        custom_row.setSpacing(6)
        self.custom_dt_edit = NoWheelDateTimeEdit()
        self.custom_dt_edit.setCalendarPopup(True)
        self.custom_dt_edit.setToolTip("点击日期部分或右侧日历图标展开日历；小时 / 分钟可直接点击修改或使用下方快捷时刻")
        self.custom_dt_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        default_dt = QDateTime.currentDateTime().addSecs(3600)
        self.custom_dt_edit.setDateTime(default_dt)
        self.custom_dt_edit.setMinimumDate(QDate(1900, 1, 1))
        self.custom_dt_edit.setMaximumDate(QDate(2100, 12, 31))
        self.btn_add_time = QPushButton("添加")
        self.btn_add_time.setObjectName("miniButton")
        self.btn_add_time.setCursor(Qt.CursorShape.PointingHandCursor)
        # 小屏 / 高缩放下固定按钮尺寸并允许时间输入框收缩，避免按钮被挤出表单或文字被截断
        self.btn_add_time.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_add_time.setMinimumWidth(56)
        self.custom_dt_edit.setMinimumWidth(140)
        self.custom_dt_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        custom_row.addWidget(self.custom_dt_edit, 1)
        custom_row.addWidget(self.btn_add_time, 0)
        custom_box.addLayout(custom_row)
        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        quick_hint = QLabel("快捷时刻")
        quick_hint.setObjectName("fieldHint")
        quick_row.addWidget(quick_hint)
        self.quick_time_buttons: dict[str, QPushButton] = {}
        for label_text in ("09:00", "14:00", "17:30"):
            quick_btn = QPushButton(label_text)
            quick_btn.setObjectName("quickTimeButton")
            quick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            quick_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            quick_btn.setAutoDefault(False)
            quick_btn.setToolTip(f"将自定义提醒时间设为 {label_text}")
            quick_btn.clicked.connect(
                lambda _checked=False, t=label_text: self._apply_quick_time(t)
            )
            quick_row.addWidget(quick_btn)
            self.quick_time_buttons[label_text] = quick_btn
        quick_row.addStretch(1)
        custom_box.addLayout(quick_row)
        self.custom_empty_label = QLabel("未添加自定义提醒时间点（可选）")
        self.custom_empty_label.setObjectName("fieldHint")
        custom_box.addWidget(self.custom_empty_label)
        self.custom_list = QListWidget()
        self.custom_list.setObjectName("customList")
        self.custom_list.setFixedHeight(66)
        self.custom_list.setToolTip("双击可移除所选时间点")
        custom_box.addWidget(self.custom_list)
        self.btn_remove_time = QPushButton("移除选中的自定义时间点")
        self.btn_remove_time.setObjectName("linkButton")
        self.btn_remove_time.setCursor(Qt.CursorShape.PointingHandCursor)
        custom_box.addWidget(self.btn_remove_time, 0, Qt.AlignmentFlag.AlignLeft)
        form.addRow(label("自定义提醒"), custom_box)

        # 预计提醒时间预览（随基准日/规则/截止日/提前天数/自定义时间实时联动）
        self.preview_box = QFrame()
        self.preview_box.setObjectName("previewBox")
        preview_layout = QVBoxLayout(self.preview_box)
        preview_layout.setContentsMargins(14, 12, 14, 12)
        preview_layout.setSpacing(6)
        self.preview_title = QLabel("预计提醒时间预览（共 0 次）", self.preview_box)
        self.preview_title.setObjectName("previewTitle")
        self.preview_content = QLabel(self.preview_box)
        self.preview_content.setObjectName("previewContent")
        self.preview_content.setWordWrap(True)
        self.preview_content.setTextFormat(Qt.TextFormat.RichText)
        self.preview_content.setText(build_preview_html([]))
        preview_layout.addWidget(self.preview_title)
        preview_layout.addWidget(self.preview_content)
        form.addRow(self.preview_box)
        self._preview_entries: list[dict[str, Any]] = []

        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("可选，如：需携带证据原件 / 联系承办法官")
        self.note_edit.setClearButtonEnabled(True)
        form.addRow(label("备注"), self.note_edit)

        layout.addLayout(form)
        self.error_label = QLabel("")
        self.error_label.setObjectName("formError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        # 信号
        self.base_date.dateChanged.connect(self._on_base_changed)
        self.foreign_check.toggled.connect(self._on_foreign_toggled)
        self.rule_combo.currentIndexChanged.connect(self._on_rule_changed)
        self.btn_add_time.clicked.connect(self._add_custom_time)
        self.btn_remove_time.clicked.connect(self._remove_custom_time)
        self.custom_list.itemDoubleClicked.connect(lambda _item: self._remove_custom_time())
        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(60000)
        self._preview_timer.timeout.connect(self._update_preview)
        self._preview_timer.start()
        self._update_custom_list()
        self._apply_rule(reset_reminders=True)
        self._attach_calendars()

    # ------------------------------------------------------------------
    def _attach_calendars(self) -> None:
        """为基准日期 / 自定义时间弹出的日历应用主题，并订阅主题切换事件。"""
        self._calendars: list[Any] = []
        for edit in (self.base_date, self.custom_dt_edit):
            cal = attach_calendar_theme(edit)
            if cal is not None:
                self._calendars.append(cal)
        try:
            theme.bus.changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001
            pass

    def apply_theme(self, theme_name: str | None = None) -> None:
        for cal in getattr(self, "_calendars", []):
            try:
                theme.apply_calendar_theme(cal, theme_name)
            except RuntimeError:
                pass

    def _on_theme_changed(self, theme_name: str) -> None:
        try:
            self.apply_theme(theme_name)
            self._update_preview()
        except RuntimeError:
            pass  # 表单已销毁

    def _apply_quick_time(self, hhmm: str) -> None:
        """快捷时刻按钮：只填时刻，保留当前选择的日期。"""
        try:
            hour, minute = (int(part) for part in str(hhmm).split(":", 1))
            self.custom_dt_edit.setTime(QTime(hour, minute))
        except Exception:  # noqa: BLE001
            return
        self.hide_error()

    def _current_rule(self) -> dict[str, Any]:
        rule_id = self.rule_combo.currentData()
        for rule in self._rules:
            if rule["id"] == rule_id:
                return rule
        return get_rule(RULE_CUSTOM, self._rules)

    def _rebuild_day_checks(self, selected_days: list[int]) -> None:
        while self.days_grid.count():
            item = self.days_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # 必须先脱离父级，否则 deleteLater 生效前旧复选框会与新复选框重叠显示
                widget.setParent(None)
                widget.deleteLater()
        self._day_checks = {}
        rule = self._current_rule()
        options = set(BASE_DAY_OPTIONS) | {int(d) for d in selected_days}
        if not rule.get("is_custom"):
            options |= {int(d) for d in rule.get("default_remind_days", [])}
        options_sorted = sorted(options, reverse=True)
        selected_set = {int(d) for d in selected_days}
        for idx, day in enumerate(options_sorted):
            cb = QCheckBox("当天" if day == 0 else f"提前 {day} 天")
            cb.setObjectName("dayChip")
            cb.setChecked(day in selected_set)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.toggled.connect(self._on_day_toggled)
            self.days_grid.addWidget(cb, idx // 3, idx % 3)
            self._day_checks[day] = cb
        for col in range(3):
            self.days_grid.setColumnStretch(col, 1)

    def _apply_rule(self, reset_reminders: bool = True) -> None:
        rule = self._current_rule()
        if rule.get("foreign_optional"):
            fv = int(rule.get("foreign_offset_value", 30))
            fu = str(rule.get("foreign_offset_unit", "days"))
            self.foreign_check.setText(f"适用涉外 {fv} {UNIT_LABELS.get(fu, fu)}宽展期")
            self.foreign_check.show()
        else:
            self.foreign_check.blockSignals(True)
            self.foreign_check.setChecked(False)
            self.foreign_check.blockSignals(False)
            self.foreign_check.hide()
        selected = list(rule.get("default_remind_days", [])) if reset_reminders else self.get_remind_days()
        self._rebuild_day_checks(selected)
        self._update_due()

    def _update_due(self) -> None:
        rule = self._current_rule()
        base = _from_qdate(self.base_date.date())
        foreign = bool(self.foreign_check.isChecked() and rule.get("foreign_optional"))
        base_due = compute_due_date(base, rule, foreign=foreign)
        # 仅在基准日 / 规则 / 涉外选项未变化时保留「一键顺延」得到的截止日
        if self._due_override is not None and self._override_for != base_due.isoformat():
            self._due_override = None
            self._override_for = ""
        due = self._due_override or base_due
        self._due_iso = due.isoformat()
        self.due_value_label.setText(f"{format_date_cn(due)}（{_WEEKDAYS[due.weekday()]}）")
        hint = f"{rule_offset_label(rule)} · {RULE_NOTE}"
        if rule.get("is_custom"):
            hint = f"不自动推演，截止日即所选基准日 · {RULE_NOTE}"
        if due < date.today():
            hint += " · 该日期已早于今天"
        self.due_hint_label.setText(hint)
        self._update_postpone_hint(base_due, due)
        self._update_preview()

    def _update_postpone_hint(self, base_due: date, due: date) -> None:
        """届满日落在周末/法定休假日时给出顺延提示与「一键顺延」按钮（不自动改写截止日）。"""
        if self._due_override is not None and self._due_override != base_due:
            self.due_postpone_label.setText(
                f"已按人工确认顺延：原届满日 {base_due.isoformat()}（{_WEEKDAYS[base_due.weekday()]}）"
                f" → 截止日 {due.isoformat()}（{_WEEKDAYS[due.weekday()]}）· {RULE_NOTE}"
            )
            self.btn_postpone_due.hide()
            self.due_postpone_widget.show()
            return
        try:
            suggestion = postpone_suggestion(base_due)
        except Exception:  # noqa: BLE001 - 顺延建议失败不能影响表单
            logger.exception("计算顺延建议失败")
            suggestion = None
        if suggestion:
            self.due_postpone_label.setText(str(suggestion["hint"]))
            self.btn_postpone_due.setToolTip(
                f"原届满日：{suggestion['due_date']}（{suggestion['weekday']}，{suggestion['reason']}）\n"
                f"点击后截止日改为 {suggestion['suggested_iso']}（{suggestion['suggested_weekday']}）；"
                "顺延结果仍属建议值，请人工确认。"
            )
            self.btn_postpone_due.show()
            self.due_postpone_widget.show()
        else:
            self.due_postpone_widget.hide()

    def _postpone_due(self) -> None:
        """律师主动点击「一键顺延」：把截止日改为建议的下一个工作日。"""
        rule = self._current_rule()
        base = _from_qdate(self.base_date.date())
        foreign = bool(self.foreign_check.isChecked() and rule.get("foreign_optional"))
        base_due = compute_due_date(base, rule, foreign=foreign)
        try:
            suggestion = postpone_suggestion(base_due)
        except Exception:  # noqa: BLE001
            logger.exception("计算顺延建议失败")
            suggestion = None
        if not suggestion:
            self._update_due()
            return
        self._due_override = suggestion["suggested"]
        self._override_for = base_due.isoformat()
        self.hide_error()
        self._update_due()

    def _update_preview(self) -> None:
        """根据当前截止日、提前天数与自定义时间刷新预览框。"""
        try:
            entries = build_reminder_preview(
                self._due_iso or None,
                self.get_remind_days(),
                list(self._custom_times),
                now=datetime.now(),
            )
        except Exception:  # noqa: BLE001 - 预览失败不能影响表单
            logger.exception("刷新提醒时间预览失败")
            entries = []
        self._preview_entries = entries
        self.preview_title.setText(f"预计提醒时间预览（共 {len(entries)} 次）")
        self.preview_content.setText(build_preview_html(entries))

    def preview_entries(self) -> list[dict[str, Any]]:
        return [dict(e) for e in self._preview_entries]

    def _on_day_toggled(self, _checked: bool) -> None:
        if self._loading:
            return
        self._update_preview()

    # ------------------------------------------------------------------
    def _on_rule_changed(self, _index: int) -> None:
        if self._loading:
            return
        self.hide_error()
        self._apply_rule(reset_reminders=True)

    def _on_base_changed(self, _date: QDate) -> None:
        if self._loading:
            return
        self._update_due()

    def _on_foreign_toggled(self, _checked: bool) -> None:
        if self._loading:
            return
        self._update_due()

    def _add_custom_time(self) -> None:
        dt = _qdt_to_py(self.custom_dt_edit.dateTime())
        if dt <= datetime.now().replace(second=0, microsecond=0):
            self.set_error("自定义提醒时间需晚于当前时间")
            return
        text = dt.strftime("%Y-%m-%d %H:%M")
        if text not in self._custom_times:
            self._custom_times.append(text)
            self._custom_times.sort()
        self._update_custom_list()
        self.hide_error()

    def _remove_custom_time(self) -> None:
        row = self.custom_list.currentRow()
        if 0 <= row < len(self._custom_times):
            self._custom_times.pop(row)
            self._update_custom_list()

    def _update_custom_list(self) -> None:
        self.custom_list.blockSignals(True)
        self.custom_list.clear()
        for text in self._custom_times:
            self.custom_list.addItem(QListWidgetItem(text))
        self.custom_list.blockSignals(False)
        has_items = bool(self._custom_times)
        self.custom_list.setVisible(has_items)
        self.custom_empty_label.setVisible(not has_items)
        self.btn_remove_time.setVisible(has_items)
        self.btn_remove_time.setEnabled(has_items)
        self._update_preview()

    # ------------------------------------------------------------------
    def set_rules(self, rules: list[dict[str, Any]], preserve: bool = True) -> None:
        current_id = self.rule_combo.currentData() if preserve else RULE_CUSTOM
        current_days = self.get_remind_days() if preserve else []
        self._rules = [dict(r) for r in rules]
        self._loading = True
        self.rule_combo.clear()
        for rule in self._rules:
            self.rule_combo.addItem(rule["name"], rule["id"])
        idx = self.rule_combo.findData(current_id)
        if idx < 0:
            idx = self.rule_combo.findData(RULE_CUSTOM)
        if idx < 0:
            idx = 0
        self.rule_combo.setCurrentIndex(idx)
        self._loading = False
        rule = self._current_rule()
        if preserve and current_id == rule["id"]:
            self._apply_rule(reset_reminders=False)
        else:
            self._apply_rule(reset_reminders=True)

    def get_remind_days(self) -> list[int]:
        return sorted([day for day, cb in self._day_checks.items() if cb.isChecked()], reverse=True)

    def set_checked_days(self, days: list[int]) -> None:
        selected = {int(d) for d in days}
        self._rebuild_day_checks(list(selected))
        self._update_preview()

    def load_data(self, data: dict[str, Any], preserve_saved_due: bool = False) -> None:
        """把数据填入表单。

        ``preserve_saved_due=True`` 仅用于编辑已保存的提醒：当已保存截止日与规则推演结果不同
        （例如曾人工「一键顺延」）时保留原截止日；从提取卡片新建时保持默认 ``False``，
        始终按基准日与规则重新推演，避免把基准日误当人工顺延结果。
        """
        self._loading = True
        try:
            self.case_edit.setText(str(data.get("case_name") or ""))
            self.title_edit.setText(str(data.get("title") or ""))
            try:
                base = parse_iso_date(data.get("base_date") or data.get("due_date") or date.today())
            except Exception:  # noqa: BLE001
                base = date.today()
            self.base_date.setDate(_to_qdate(base))
            rule_id = str(data.get("rule_id") or RULE_CUSTOM)
            idx = self.rule_combo.findData(rule_id)
            if idx < 0 and rule_id != RULE_CUSTOM:
                # 规则已被删除：构造临时规则以保持原截止日不变
                try:
                    due_d = parse_iso_date(data.get("due_date") or base)
                    offset = max(0, (due_d - base).days)
                except Exception:  # noqa: BLE001
                    offset = 0
                legacy = {
                    "id": rule_id,
                    "name": str(data.get("rule_name") or "原规则（已删除）"),
                    "description": "",
                    "offset_value": offset,
                    "offset_unit": "days",
                    "foreign_optional": False,
                    "foreign_offset_value": 30,
                    "foreign_offset_unit": "days",
                    "default_remind_days": list(data.get("remind_days") or []),
                    "is_custom": False,
                    "builtin": False,
                }
                self._rules.append(legacy)
                self.rule_combo.addItem(legacy["name"], rule_id)
                idx = self.rule_combo.findData(rule_id)
            if idx < 0:
                idx = self.rule_combo.findData(RULE_CUSTOM)
            self.rule_combo.setCurrentIndex(max(0, idx))
            rule = self._current_rule()
            self.foreign_check.blockSignals(True)
            if rule.get("foreign_optional"):
                fv = int(rule.get("foreign_offset_value", 30))
                fu = str(rule.get("foreign_offset_unit", "days"))
                self.foreign_check.setText(f"适用涉外 {fv} {UNIT_LABELS.get(fu, fu)}宽展期")
                self.foreign_check.setChecked(bool(data.get("foreign_applied")))
                self.foreign_check.show()
            else:
                self.foreign_check.setChecked(False)
                self.foreign_check.hide()
            self.foreign_check.blockSignals(False)
            self._rebuild_day_checks(list(data.get("remind_days") or []))
            times: list[str] = []
            for raw in data.get("custom_reminders") or []:
                try:
                    times.append(db.parse_dt(raw).strftime("%Y-%m-%d %H:%M"))
                except Exception:  # noqa: BLE001
                    continue
            self._custom_times = sorted(set(times))
            self._update_custom_list()
            self.note_edit.setText(str(data.get("note") or ""))
            self.hide_error()
            # 编辑已保存提醒时：已保存的截止日若与规则推演结果不同（例如曾人工顺延），作为覆盖值保留，避免被静默改回
            saved_due = None
            if preserve_saved_due and data.get("due_date"):
                try:
                    saved_due = parse_iso_date(data.get("due_date"))
                except Exception:  # noqa: BLE001
                    saved_due = None
            foreign_now = bool(self.foreign_check.isChecked() and rule.get("foreign_optional"))
            base_due = compute_due_date(_from_qdate(self.base_date.date()), rule, foreign=foreign_now)
            if saved_due is not None and saved_due != base_due:
                self._due_override = saved_due
                self._override_for = base_due.isoformat()
            else:
                self._due_override = None
                self._override_for = ""
            self._update_due()
        finally:
            self._loading = False

    def clear(
        self,
        case_name: str = "",
        title: str = "",
        base_date: date | None = None,
        rule_id: str = RULE_CUSTOM,
    ) -> None:
        self._loading = True
        try:
            self.case_edit.setText(case_name)
            self.title_edit.setText(title)
            self.base_date.setDate(_to_qdate(base_date or date.today()))
            idx = self.rule_combo.findData(rule_id)
            if idx < 0:
                idx = self.rule_combo.findData(RULE_CUSTOM)
            self.rule_combo.setCurrentIndex(max(0, idx))
            self.foreign_check.blockSignals(True)
            self.foreign_check.setChecked(False)
            self.foreign_check.blockSignals(False)
            self._custom_times = []
            self._update_custom_list()
            self.note_edit.setText("")
            self.hide_error()
            self._due_override = None
            self._override_for = ""
            self._apply_rule(reset_reminders=True)
        finally:
            self._loading = False

    def validate(self) -> bool:
        if not self.case_edit.text().strip():
            self.set_error("请填写案件名称")
            self.case_edit.setFocus()
            return False
        if not self.title_edit.text().strip():
            self.set_error("请填写事件标题")
            self.title_edit.setFocus()
            return False
        if not self._due_iso:
            self.set_error("截止日期无效，请检查基准日期与规则")
            return False
        if not self.get_remind_days() and not self._custom_times:
            self.set_error("请至少勾选一个提前提醒天数，或添加一个自定义提醒时间点")
            return False
        self.hide_error()
        return True

    def to_data(self) -> dict[str, Any]:
        rule = self._current_rule()
        return {
            "case_name": self.case_edit.text().strip(),
            "title": self.title_edit.text().strip(),
            "base_date": _from_qdate(self.base_date.date()).isoformat(),
            "rule_id": rule["id"],
            "rule_name": rule["name"],
            "due_date": self._due_iso,
            "remind_days": self.get_remind_days(),
            "custom_reminders": list(self._custom_times),
            "note": self.note_edit.text().strip(),
            "foreign_applied": bool(self.foreign_check.isChecked() and rule.get("foreign_optional")),
            "rule_note": RULE_NOTE,
        }

    def get_due_date(self) -> str:
        return self._due_iso

    def set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()

    def hide_error(self) -> None:
        self.error_label.clear()
        self.error_label.hide()


class SourcePreviewDialog(QDialog):
    """原文预览弹窗：完整展示日期所在扩展上下文，高亮目标日期，支持复制与打开原文件。"""

    def __init__(
        self,
        item: dict[str, Any],
        source_file: str = "",
        case_name: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("sourcePreviewDialog")
        self.setWindowTitle("原文预览")
        self.setModal(True)
        self.resize(680, 540)
        self.setMinimumSize(520, 380)
        self._item = dict(item)
        self._source_file = str(source_file or "").strip()
        self._context_text = preview_plain_text(self._item)
        self._raw = str(self._item.get("raw") or self._item.get("date") or "")
        self.setStyleSheet(theme.build_main_qss(theme.current_theme()))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 18)
        outer.setSpacing(10)

        title = QLabel("原文预览", self)
        title.setObjectName("dialogTitle")
        outer.addWidget(title)

        meta_parts: list[str] = []
        if case_name:
            meta_parts.append(str(case_name))
        date_text = str(self._item.get("date") or "")
        if date_text:
            meta_parts.append(f"目标日期：{date_text}")
        hint = str(self._item.get("event_hint") or "").strip()
        if hint:
            meta_parts.append(hint)
        subtitle = QLabel(" · ".join(meta_parts), self)
        subtitle.setObjectName("dialogSubtitle")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)

        source_hint = (
            f"来源文件：{Path(self._source_file).name}"
            if self._source_file
            else "来源：手动填写 / 无来源文件"
        )
        source_label = QLabel(source_hint, self)
        source_label.setObjectName("fieldHint")
        source_label.setWordWrap(True)
        source_label.setToolTip(self._source_file or "无来源文件")
        outer.addWidget(source_label)

        box = QFrame(self)
        box.setObjectName("sourcePreviewBox")
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(16, 14, 16, 14)
        box_layout.setSpacing(0)
        self.text_browser = QTextBrowser(box)
        self.text_browser.setObjectName("sourcePreviewText")
        self.text_browser.setFrameShape(QFrame.Shape.NoFrame)
        self.text_browser.setOpenExternalLinks(False)
        self.text_browser.setMinimumHeight(220)
        self.text_browser.setHtml(build_source_preview_html(self._item))
        box_layout.addWidget(self.text_browser)
        outer.addWidget(box, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self.btn_copy = QPushButton("复制原文", self)
        self.btn_copy.setObjectName("primaryButton")
        self.btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy.setToolTip("复制完整原文上下文到剪贴板")
        self.btn_copy.clicked.connect(self._copy_text)
        footer.addWidget(self.btn_copy)

        self.btn_open = QPushButton("打开原文件", self)
        self.btn_open.setObjectName("secondaryButton")
        self.btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open.setToolTip(self._source_file or "无来源文件")
        self.btn_open.clicked.connect(self._open_source)
        self._source_exists = bool(self._source_file) and Path(self._source_file).exists()
        self.btn_open.setVisible(self._source_exists)
        footer.addWidget(self.btn_open)

        self.btn_close = QPushButton("关闭", self)
        self.btn_close.setObjectName("secondaryButton")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.close)
        footer.addWidget(self.btn_close)
        outer.addLayout(footer)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.setInterval(1600)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button)
        self._refresh_theme_icons(theme.current_theme())
        try:
            theme.bus.changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001
            pass

    def _refresh_theme_icons(self, theme_name: str | None = None) -> None:
        tokens = theme.tokens_for(theme_name)
        self.btn_copy.setIcon(theme.icon("copy", size=14, color=tokens["on_accent"], theme_name=theme_name))
        self.btn_copy.setIconSize(QSize(14, 14))
        self.btn_open.setIcon(
            theme.icon("open-external", size=14, color=tokens["text_secondary"], theme_name=theme_name)
        )
        self.btn_open.setIconSize(QSize(14, 14))

    def _copy_text(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._context_text)
        self.btn_copy.setText("已复制")
        self._copy_reset_timer.start()

    def _reset_copy_button(self) -> None:
        try:
            self.btn_copy.setText("复制原文")
        except RuntimeError:
            pass

    def _open_source(self) -> None:
        if self._source_exists:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._source_file))

    def _on_theme_changed(self, theme_name: str) -> None:
        try:
            self.setStyleSheet(theme.build_main_qss(theme_name))
            self.text_browser.setHtml(build_source_preview_html(self._item, theme_name))
            self._refresh_theme_icons(theme_name)
        except RuntimeError:
            pass  # 弹窗已关闭销毁

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        try:
            self._copy_reset_timer.stop()
        except Exception:  # noqa: BLE001
            pass
        super().closeEvent(event)


class _ExtractionBridge(QObject):
    ok = Signal(dict)
    failed = Signal(str)


class ImportTabMixin:
    """Tab 1「导入核对」的主窗口方法（组合进 MainWindow）。"""

    def _build_import_tab(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 8, 24, 14)
        layout.setSpacing(12)

        self.drop_zone = DropZone()
        self.drop_zone.file_dropped.connect(self._start_extraction)
        self.drop_zone.clicked.connect(self._choose_file)
        self.drop_zone.btn_manual.clicked.connect(lambda: self._start_manual_new())
        layout.addWidget(self.drop_zone)

        # 状态提示条
        self.status_banner = QFrame()
        self.status_banner.setObjectName("statusBanner")
        banner_layout = QHBoxLayout(self.status_banner)
        banner_layout.setContentsMargins(14, 8, 14, 8)
        banner_layout.setSpacing(10)
        self._banner_state = "info"
        self.banner_dot = QLabel("●")
        self.banner_dot.setStyleSheet(
            f"color:{theme.status_color('info')}; font-size:11px; background:transparent;"
        )
        banner_layout.addWidget(self.banner_dot)
        self.banner_label = QLabel("")
        self.banner_label.setObjectName("statusText")
        self.banner_label.setWordWrap(True)
        banner_layout.addWidget(self.banner_label, 1)
        self.extract_progress = QProgressBar()
        self.extract_progress.setObjectName("extractProgress")
        self.extract_progress.setRange(0, 0)
        self.extract_progress.setTextVisible(False)
        self.extract_progress.setFixedWidth(110)
        self.extract_progress.hide()
        banner_layout.addWidget(self.extract_progress)
        self.status_banner.hide()
        layout.addWidget(self.status_banner)

        split = QHBoxLayout()
        split.setSpacing(16)

        # 左侧：日期卡片
        left_card = QFrame()
        left_card.setObjectName("panelCard")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(18, 14, 18, 14)
        left_layout.setSpacing(10)
        left_header = QHBoxLayout()
        left_header.setSpacing(8)
        left_title = QLabel("提取到的日期")
        left_title.setObjectName("sectionTitle")
        left_header.addWidget(left_title)
        self.date_count_label = QLabel("0 个")
        self.date_count_label.setObjectName("countBadge")
        left_header.addWidget(self.date_count_label)
        left_header.addStretch(1)
        left_tip = QLabel("点击卡片填入右侧表单")
        left_tip.setObjectName("fieldHint")
        left_tip.setToolTip("点击卡片填入右侧表单，日期已在原文中高亮")
        left_header.addWidget(left_tip)
        self.btn_clear_dates = QPushButton("清空列表")
        self.btn_clear_dates.setObjectName("clearListButton")
        self.btn_clear_dates.setIcon(theme.icon("clear", size=13, color=theme.current_tokens()["text_secondary"]))
        self.btn_clear_dates.setIconSize(QSize(13, 13))
        self.btn_clear_dates.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_dates.setToolTip("清空当前提取到的全部日期（不影响已加入看板的提醒）")
        self.btn_clear_dates.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_clear_dates.setEnabled(False)
        self.btn_clear_dates.clicked.connect(self._clear_extraction_items)
        left_header.addWidget(self.btn_clear_dates)
        left_layout.addLayout(left_header)

        self.date_scroll = QScrollArea()
        self.date_scroll.setWidgetResizable(True)
        self.date_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.date_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.date_container = QWidget()
        self.date_container.setObjectName("transparentPane")
        self.date_layout = QVBoxLayout(self.date_container)
        self.date_layout.setContentsMargins(0, 2, 4, 2)
        self.date_layout.setSpacing(10)
        self.date_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.date_scroll.setWidget(self.date_container)
        left_layout.addWidget(self.date_scroll, 1)

        # 右侧：确认表单
        self.form_scroll = QScrollArea()
        self.form_scroll.setWidgetResizable(True)
        self.form_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        form_inner = QWidget()
        form_inner.setObjectName("transparentPane")
        form_inner_layout = QVBoxLayout(form_inner)
        form_inner_layout.setContentsMargins(0, 0, 4, 0)
        form_inner_layout.setSpacing(0)
        form_card = QFrame()
        form_card.setObjectName("panelCard")
        form_layout = QVBoxLayout(form_card)
        form_layout.setContentsMargins(20, 14, 20, 18)
        form_layout.setSpacing(12)
        form_header = QHBoxLayout()
        form_header.setSpacing(8)
        form_title = QLabel("确认信息")
        form_title.setObjectName("sectionTitle")
        form_header.addWidget(form_title)
        self.form_mode_label = QLabel("手动新建")
        self.form_mode_label.setObjectName("modeBadge")
        form_header.addWidget(self.form_mode_label)
        form_header.addStretch(1)
        form_layout.addLayout(form_header)

        self.import_form = ReminderForm(self.rules)
        form_layout.addWidget(self.import_form)

        confirm_row = QHBoxLayout()
        confirm_row.setSpacing(10)
        self.btn_confirm = QPushButton("确认加入提醒")
        self.btn_confirm.setObjectName("primaryButton")
        self.btn_confirm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_confirm.setMinimumHeight(42)
        self.btn_confirm.clicked.connect(self._confirm_add_reminder)
        self.btn_reset_form = QPushButton("重置表单")
        self.btn_reset_form.setObjectName("secondaryButton")
        self.btn_reset_form.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_form.setMinimumHeight(42)
        self.btn_reset_form.clicked.connect(self._reset_current_form)
        confirm_row.addWidget(self.btn_confirm, 2)
        confirm_row.addWidget(self.btn_reset_form, 1)
        form_layout.addLayout(confirm_row)

        form_inner_layout.addWidget(form_card)
        form_inner_layout.addStretch(1)
        self.form_scroll.setWidget(form_inner)
        split.addWidget(left_card, 11)
        split.addWidget(self.form_scroll, 10)
        layout.addLayout(split, 1)
        return page

    # ------------------------------------------------------------------

    def _refresh_import_theme(self) -> None:
        """主题切换后刷新导入页中随主题着色的元素（横幅圆点、图标、预览、日期卡片高亮）。"""
        try:
            state = getattr(self, "_banner_state", "info")
            if hasattr(self, "banner_dot"):
                self.banner_dot.setStyleSheet(
                    f"color:{theme.status_color(state)}; font-size:11px; background:transparent;"
                )
            if hasattr(self, "drop_zone"):
                self.drop_zone.apply_theme()
            if hasattr(self, "btn_clear_dates"):
                self.btn_clear_dates.setIcon(
                    theme.icon("clear", size=13, color=theme.current_tokens()["text_secondary"])
                )
            if hasattr(self, "import_form"):
                self.import_form.apply_theme(theme.current_theme())
                self.import_form._update_preview()
            if hasattr(self, "date_layout"):
                self._populate_date_cards()
        except Exception:  # noqa: BLE001
            logger.exception("刷新导入页主题失败")

    def _clear_layout(self, layout) -> None:  # type: ignore[no-untyped-def]
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    def _populate_date_cards(self) -> None:
        self._clear_layout(self.date_layout)
        self.date_count_label.setText(f"{len(self.extraction_items)} 个")
        self.btn_clear_dates.setEnabled(bool(self.extraction_items))
        if not self.extraction_items:
            empty = QWidget()
            empty_layout = QVBoxLayout(empty)
            empty_layout.setContentsMargins(16, 36, 16, 28)
            empty_layout.setSpacing(8)
            if self.current_doc is None:
                title_text = "尚未导入材料"
                sub_text = "拖入或选择 PDF / DOCX / 图片后，识别到的日期会显示在这里。\n也可以点击「手动新建」直接填写提醒事项。"
            elif self._list_cleared:
                title_text = "日期列表已清空"
                sub_text = "已移除全部识别到的日期，右侧表单已重置。\n可重新拖入材料，或点击「手动新建」直接填写提醒事项。"
            else:
                title_text = "未识别到日期"
                sub_text = "可在右侧手动填写基准日期与截止日，或重新导入更清晰的材料。"
            title = QLabel(title_text)
            title.setObjectName("emptyTitle")
            title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            sub = QLabel(sub_text)
            sub.setObjectName("emptySubtitle")
            sub.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            sub.setWordWrap(True)
            sub.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            empty_layout.addStretch(1)
            empty_layout.addWidget(title)
            empty_layout.addWidget(sub)
            empty_layout.addStretch(1)
            self.date_layout.addWidget(empty)
            return
        for index, item in enumerate(self.extraction_items):
            card = DateCard(index, item, added=index in self.added_item_indices)
            card.set_selected(index == self.selected_item_index)
            card.selected.connect(self._select_date_card)
            card.delete_requested.connect(self._remove_extraction_item)
            card.preview_requested.connect(self._show_source_preview)
            self.date_layout.addWidget(card)

    def _date_card_widgets(self) -> list[DateCard]:
        cards: list[DateCard] = []
        for i in range(self.date_layout.count()):
            widget = self.date_layout.itemAt(i).widget()
            if isinstance(widget, DateCard):
                cards.append(widget)
        return cards

    def _refresh_date_card_states(self) -> None:
        for widget in self._date_card_widgets():
            widget.set_selected(widget.index == self.selected_item_index)

    def _update_form_mode_label(self) -> None:
        if self.selected_item_index is not None and self.selected_item_index < len(self.extraction_items):
            self.form_mode_label.setText(
                f"已选日期 {self.selected_item_index + 1} / {len(self.extraction_items)}"
            )
            self.form_mode_label.setObjectName("countBadge")
        else:
            self.form_mode_label.setText("手动新建")
            self.form_mode_label.setObjectName("modeBadge")
        _repolish(self.form_mode_label)

    def _remove_extraction_item(self, index: int) -> None:
        """直接移除左侧某条日期卡片，并联动右侧表单与选中项。"""
        if index < 0 or index >= len(self.extraction_items):
            return
        removed = self.extraction_items.pop(index)
        self.added_item_indices = {
            (i if i < index else i - 1)
            for i in self.added_item_indices
            if i != index
        }
        was_selected = self.selected_item_index == index
        if self.selected_item_index is not None and self.selected_item_index > index:
            self.selected_item_index -= 1
        if was_selected:
            self.selected_item_index = None

        removed_label = f"{removed.get('date', '')} · {removed.get('event_hint') or '日期事项'}"
        if not self.extraction_items:
            self._list_cleared = True
            self._populate_date_cards()
            self._start_manual_new(focus=False)
            self._set_banner(
                "info",
                "日期列表已清空，右侧表单已重置。可重新拖入材料，或使用「手动新建」。",
            )
            self.statusBar().showMessage(f"已移除日期：{removed_label}，列表已清空", 5000)
            return

        self._populate_date_cards()
        if was_selected:
            # 删除的是当前编辑项：优先选中原位置的下一条，若是最后一条则选上一条
            next_index = min(index, len(self.extraction_items) - 1)
            self._select_date_card(next_index)
        elif self.selected_item_index is not None:
            self._refresh_date_card_states()
            self._update_form_mode_label()
        self.statusBar().showMessage(f"已移除日期：{removed_label}", 4000)

    def _clear_extraction_items(self) -> None:
        """清空左侧待核对日期列表（需二次确认）。"""
        count = len(self.extraction_items)
        if count == 0:
            return
        answer = QMessageBox.question(
            self,
            "清空日期列表",
            f"确定清空当前提取到的 {count} 条日期吗？\n\n仅重置待核对列表与右侧表单，不会影响已加入提醒看板的提醒。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.extraction_items = []
        self.selected_item_index = None
        self.added_item_indices = set()
        self._list_cleared = True
        self._populate_date_cards()
        self._start_manual_new(focus=False)
        self._set_banner(
            "info",
            "日期列表已清空，右侧表单已重置。可重新拖入材料，或使用「手动新建」。",
        )
        self.statusBar().showMessage("已清空日期列表", 4000)

    def _set_banner(self, state: str, text: str, loading: bool = False, tooltip: str = "") -> None:
        self._banner_state = state
        self.status_banner.setProperty("state", state)
        self.banner_dot.setStyleSheet(
            f"color:{theme.status_color(state)}; font-size:11px; background:transparent;"
        )
        self.banner_label.setText(text)
        self.banner_label.setToolTip(tooltip)
        self.extract_progress.setVisible(loading)
        _repolish(self.status_banner)
        self.status_banner.show()

    def _hide_banner(self) -> None:
        self.status_banner.hide()

    def _choose_file(self) -> None:
        start_dir = str(Path.home())
        path, _selected = QFileDialog.getOpenFileName(
            self, "选择案件材料", start_dir, SUPPORTED_FILTER
        )
        if path:
            self._start_extraction(path)

    def _start_extraction(self, path: str) -> None:
        source = Path(path).expanduser()
        if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            self._set_banner("error", "不支持的文件类型，仅支持 PDF、DOCX、JPG、JPEG、PNG。")
            return
        if not source.exists() or not source.is_file():
            self._set_banner("error", f"文件不存在：{source}")
            return
        if self._extract_thread is not None and self._extract_thread.is_alive():
            self.statusBar().showMessage("正在解析上一份材料，请稍候…", 4000)
            return

        self.drop_zone.set_enabled(False)
        self._set_banner(
            "loading",
            f"正在解析：{source.name} … 扫描件 OCR 可能需要几秒，请稍候",
            loading=True,
        )
        bridge = _ExtractionBridge(self)
        bridge.ok.connect(self._on_extraction_finished)
        bridge.failed.connect(self._on_extraction_failed)
        self._extract_bridge = bridge
        cfg_snapshot = dict(self.cfg)
        rules_snapshot = [dict(r) for r in self.rules]

        def _worker() -> None:
            try:
                result = extractor.analyze_document(
                    source, config=cfg_snapshot, rules=rules_snapshot, use_llm=True
                )
            except ExtractionError as exc:
                try:
                    bridge.failed.emit(str(exc))
                except RuntimeError:
                    pass
                return
            except Exception as exc:  # noqa: BLE001
                logger.exception("解析文档时发生未预期错误")
                try:
                    bridge.failed.emit(f"解析失败：{exc}")
                except RuntimeError:
                    pass
                return
            try:
                bridge.ok.emit(result)
            except RuntimeError:
                pass  # 窗口已关闭

        thread = threading.Thread(target=_worker, name="cdr-extract", daemon=True)
        self._extract_thread = thread
        thread.start()

    def _finish_extraction_common(self) -> None:
        self.drop_zone.set_enabled(True)
        self.extract_progress.hide()
        if self._extract_bridge is not None:
            self._extract_bridge.deleteLater()
        self._extract_bridge = None
        self._extract_thread = None

    def _on_extraction_finished(self, result: dict[str, Any]) -> None:
        self._finish_extraction_common()
        self.current_doc = result
        self.extraction_items = list(result.get("items") or [])
        self.selected_item_index = None
        self.added_item_indices = set()
        self._list_cleared = False
        self._populate_date_cards()
        message = str(result.get("message") or "已使用本地规则提取")
        detail_parts = [f"识别到 {len(self.extraction_items)} 个日期"]
        engine = str(result.get("engine") or "")
        if engine:
            detail_parts.append(f"引擎：{engine}")
        ocr_pages = result.get("ocr_pages") or []
        if ocr_pages:
            detail_parts.append("OCR 第 " + "、".join(str(p) for p in ocr_pages) + " 页")
        warnings = list(result.get("warnings") or [])
        if warnings:
            detail_parts.append(f"{len(warnings)} 条提示")
        text = f"{message} · " + " · ".join(detail_parts)
        if not self.extraction_items:
            self._set_banner("info", text, tooltip="\n".join(warnings))
            self._start_manual_new(focus=False)
            self.import_form.case_edit.setText(str(result.get("suggested_case_name") or ""))
            return
        state = "success" if result.get("llm_used") else "info"
        self._set_banner(state, text, tooltip="\n".join(warnings))
        self._select_date_card(0)

    def _on_extraction_failed(self, message: str) -> None:
        self._finish_extraction_common()
        self.current_doc = None
        self.extraction_items = []
        self.selected_item_index = None
        self.added_item_indices = set()
        self._list_cleared = False
        self._populate_date_cards()
        self._start_manual_new(focus=False)
        self._set_banner("error", f"解析失败：{message}。可重试、更换文件，或使用「手动新建」。")
        self.statusBar().showMessage("材料解析失败，详情已记录到日志", 6000)

    def _show_source_preview(self, index: int) -> None:
        """点击卡片「预览原文」：弹出只读预览浮窗，完整展示扩展上下文并高亮目标日期。"""
        if index < 0 or index >= len(self.extraction_items):
            return
        item = self.extraction_items[index]
        source_file = ""
        case_name = ""
        if self.current_doc:
            source_file = str(self.current_doc.get("file_path") or "")
            case_name = str(self.current_doc.get("suggested_case_name") or "")
        old = getattr(self, "_source_preview_dialog", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        dialog = SourcePreviewDialog(
            item, source_file=source_file, case_name=case_name, parent=self
        )
        self._source_preview_dialog = dialog
        dialog.show()

    def _select_date_card(self, index: int) -> None:
        if index < 0 or index >= len(self.extraction_items):
            return
        self.selected_item_index = index
        item = self.extraction_items[index]
        self._refresh_date_card_states()
        rule_id = str(item.get("suggested_rule_id") or RULE_CUSTOM)
        rule = get_rule(rule_id, self.rules)
        case_name = ""
        if self.current_doc:
            case_name = str(self.current_doc.get("suggested_case_name") or "")
        self.import_form.load_data(
            {
                "case_name": case_name or "未命名案件",
                "title": str(item.get("event_hint") or "日期事项"),
                "base_date": item.get("date"),
                "rule_id": rule["id"],
                "rule_name": rule["name"],
                "remind_days": list(rule.get("default_remind_days") or []),
                "custom_reminders": [],
                "note": "",
                "foreign_applied": False,
            }
        )
        self.form_mode_label.setText(f"已选日期 {index + 1} / {len(self.extraction_items)}")
        self.form_mode_label.setObjectName("countBadge")
        _repolish(self.form_mode_label)

    def _start_manual_new(self, focus: bool = True) -> None:
        self.selected_item_index = None
        self._refresh_date_card_states()
        self.import_form.clear()
        self.form_mode_label.setText("手动新建")
        self.form_mode_label.setObjectName("modeBadge")
        _repolish(self.form_mode_label)
        if focus:
            QTimer.singleShot(0, self.import_form.case_edit.setFocus)

    def _reset_current_form(self) -> None:
        if self.selected_item_index is not None:
            self._select_date_card(self.selected_item_index)
            self.statusBar().showMessage("已重置为所选日期的原始提取内容", 4000)
        else:
            self._start_manual_new(focus=False)
            self.statusBar().showMessage("表单已清空", 3000)

    def _confirm_add_reminder(self) -> None:
        if not self.import_form.validate():
            return
        data = self.import_form.to_data()
        selected_index = self.selected_item_index
        if selected_index is not None and self.current_doc is not None and selected_index < len(self.extraction_items):
            item = self.extraction_items[selected_index]
            data.update(
                {
                    "source_file": str(self.current_doc.get("file_path") or ""),
                    "source_context": str(item.get("snippet") or ""),
                    "source_text": str(self.current_doc.get("text") or ""),
                }
            )
        else:
            data.update({"source_file": "", "source_context": "", "source_text": ""})
        try:
            reminder = db.add_reminder(data, path=self.db_file)
        except ValueError as exc:
            self.import_form.set_error(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("加入提醒失败")
            QMessageBox.warning(self, "加入失败", f"无法保存提醒事项：{exc}")
            return
        if selected_index is not None:
            self.added_item_indices.add(selected_index)
        self._populate_date_cards()
        self._start_manual_new(focus=False)
        self._set_banner(
            "success",
            f"已加入提醒看板：{reminder['case_name']} · {reminder['title']}（截止 {format_date_cn(reminder['due_date'])}，建议值需人工确认）",
        )
        self.refresh_board()
        self.statusBar().showMessage("已加入提醒看板，后台将按提醒节点自动检查", 5000)
        QTimer.singleShot(0, self.notifier.check_now)

    # ==================================================================
    # Tab 2：提醒看板
    # ==================================================================
