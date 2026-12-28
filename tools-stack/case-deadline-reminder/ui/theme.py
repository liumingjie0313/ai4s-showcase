"""浅色 / 深色双主题设计系统与图标资源管理（Gemini 极简高级风格）。

- 统一维护两套配色 Token（`ThemeTokens`：`LIGHT` / `DARK`），界面代码不再硬编码颜色；
- `build_main_qss()` / `build_permission_qss()` / `build_tray_menu_qss()` / `build_calendar_qss()`
  生成各界面样式表；
- `bus.changed` 主题事件总线：切换主题时主窗口、看板、置顶弹窗、托盘菜单、权限弹窗、
  日期日历即时生效；
- SVG 线性图标按当前主题文字色渲染（`icon()` / `icon_pixmap()`）。
"""
from __future__ import annotations

import logging
import re
import string
import subprocess
import sys
from typing import Any

from PySide6.QtCore import QByteArray, QDate, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QStyledItemDelegate
from PySide6.QtSvg import QSvgRenderer

import config

logger = logging.getLogger(__name__)

THEME_MODES = ("system", "light", "dark")
THEME_LABELS: dict[str, str] = {"system": "跟随系统", "light": "浅色", "dark": "深色"}
DEFAULT_MODE = "system"

FONT_FAMILY = (
    '"PingFang SC", "-apple-system", "SF Pro Text", '
    '"Microsoft YaHei UI", "Segoe UI", "Helvetica Neue", sans-serif'
)

# ---------------------------------------------------------------------------
# 配色 Token（Gemini 极简高级风格：浅色温润纸感 / 深色温润深炭灰）
# ---------------------------------------------------------------------------
LIGHT_BASE: dict[str, str] = {
    "bg_canvas": "#F8FAFD",
    "bg_surface": "#F0F4F9",
    "bg_card": "#FFFFFF",
    "bg_hover": "#E9EEF6",
    "bg_pressed": "#DCE4F0",
    "bg_selected": "#D3E3FD",
    "border_subtle": "#E1E3E1",
    "border_focus": "#0B57D0",
    "text_primary": "#1F1F1F",
    "text_secondary": "#444746",
    "text_muted": "#747775",
    "accent": "#0B57D0",
    "accent_hover": "#0842A0",
    "accent_text": "#FFFFFF",
    "danger_fg": "#B3261E",
    "danger_bg": "#F9DEDC",
    "warning_fg": "#8F5A00",
    "warning_bg": "#FEF7E0",
    "success_fg": "#146C2E",
    "success_bg": "#E6F4EA",
    "distractor_bg": "#F3F5F8",
    "distractor_fg": "#8E918F",
}

DARK_BASE: dict[str, str] = {
    "bg_canvas": "#131314",
    "bg_surface": "#1E1F20",
    "bg_card": "#1E1F20",
    "bg_hover": "#282A2C",
    "bg_pressed": "#333537",
    "bg_selected": "#004A77",
    "border_subtle": "#2D2F31",
    "border_focus": "#A8C7FA",
    "text_primary": "#E3E3E3",
    "text_secondary": "#C4C7C5",
    "text_muted": "#8E918F",
    "accent": "#A8C7FA",
    "accent_hover": "#C2E7FF",
    "accent_text": "#062E6F",
    "danger_fg": "#F2B8B5",
    "danger_bg": "#412423",
    "warning_fg": "#FDE293",
    "warning_bg": "#3A3118",
    "success_fg": "#A8DAB5",
    "success_bg": "#1B3523",
    "distractor_bg": "#18191A",
    "distractor_fg": "#6E7072",
}

LIGHT_EXTRA: dict[str, str] = {
    "border_strong": "#C4C7C5",
    "accent_soft": "#E8F0FE",
    "accent_soft_fg": "#0B57D0",
    "accent_border": "#A8C7FA",
    "accent_disabled_bg": "#DCE4F0",
    "accent_disabled_fg": "#8E918F",
    "danger_hover": "#8C1D18",
    "danger_border": "#EBB6B0",
    "warning_border": "#E8C97F",
    "warning_soft": "#FEF7E0",
    "warning_soft_border": "#E8C97F",
    "success_border": "#B7DFC2",
    "card_alt": "#F0F4F9",
    "card_selected_bg": "#EEF4FF",
    "scroll_handle": "#C4C7C5",
    "scroll_handle_hover": "#8E918F",
    "tooltip_bg": "#1F1F1F",
    "tooltip_fg": "#FFFFFF",
    "highlight_bg": "#FFE8A3",
    "highlight_fg": "#7A4B00",
    "disabled_bg": "#F0F4F9",
    "disabled_fg": "#B4B7B5",
    "llm_bg": "#F1E8FD",
    "llm_fg": "#6B3FA0",
    "today_bg": "#E8F0FE",
    "today_fg": "#0B57D0",
    "weekend_fg": "#8F5A00",
}

DARK_EXTRA: dict[str, str] = {
    "border_strong": "#444746",
    "accent_soft": "#1F3760",
    "accent_soft_fg": "#D3E3FD",
    "accent_border": "#3A5587",
    "accent_disabled_bg": "#333537",
    "accent_disabled_fg": "#6E7072",
    "danger_hover": "#FFDAD6",
    "danger_border": "#5C3433",
    "warning_border": "#5A4B24",
    "warning_soft": "#332B16",
    "warning_soft_border": "#5A4B24",
    "success_border": "#2E5239",
    "card_alt": "#282A2C",
    "card_selected_bg": "#1C2C44",
    "scroll_handle": "#444746",
    "scroll_handle_hover": "#5E6060",
    "tooltip_bg": "#282A2C",
    "tooltip_fg": "#E3E3E3",
    "highlight_bg": "#5A4A1A",
    "highlight_fg": "#FDE293",
    "disabled_bg": "#18191A",
    "disabled_fg": "#6E7072",
    "llm_bg": "#2C2440",
    "llm_fg": "#E2D4FF",
    "today_bg": "#1F3760",
    "today_fg": "#D3E3FD",
    "weekend_fg": "#E8C97F",
}

# 圆角语言：弹窗 / 主容器 16px、内容卡片 / 预览框 12px、输入框 / 普通按钮 8px、胶囊 18px
RADIUS_TOKENS: dict[str, str] = {
    "radius_dialog": "16px",
    "radius_card": "12px",
    "radius_control": "8px",
    "radius_pill": "16px",
}

# 任务约定的核心语义 Token（两套主题均必须存在且色值合法）
REQUIRED_SEMANTIC_KEYS: tuple[str, ...] = tuple(LIGHT_BASE.keys())
REQUIRED_LAYOUT_KEYS: tuple[str, ...] = tuple(RADIUS_TOKENS.keys()) + (
    "font_family",
    "check_icon",
    "calendar_icon",
)
REQUIRED_TOKEN_KEYS: tuple[str, ...] = REQUIRED_SEMANTIC_KEYS + REQUIRED_LAYOUT_KEYS

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_PX_RE = re.compile(r"^\d+px$")

# 兼容旧 Token 名的别名键（统一映射到新的语义色，避免界面散落硬编码）
_ALIAS_KEYS: tuple[str, ...] = (
    "bg",
    "sidebar",
    "card",
    "card_alt",
    "card_selected_bg",
    "border",
    "border_strong",
    "text",
    "text_secondary",
    "text_muted",
    "accent_soft",
    "accent_soft_fg",
    "accent_border",
    "accent_disabled_bg",
    "accent_disabled_fg",
    "on_accent",
    "danger",
    "danger_hover",
    "danger_border",
    "warning",
    "warning_text",
    "warning_border",
    "warning_soft",
    "warning_soft_border",
    "success",
    "success_text",
    "success_border",
    "muted_card",
    "muted_border",
    "muted_text",
    "input_bg",
    "input_border",
    "hover_bg",
    "selected_bg",
    "selection_bg",
    "selection_fg",
    "table_header_bg",
    "table_hover",
    "scroll_handle",
    "scroll_handle_hover",
    "tooltip_bg",
    "tooltip_fg",
    "highlight_bg",
    "highlight_fg",
    "disabled_bg",
    "disabled_fg",
    "progress_bg",
    "llm_bg",
    "llm_fg",
    "alert_overdue_bg",
    "alert_today_bg",
    "alert_soon_bg",
    "alert_later_bg",
    "calendar_selection_bg",
    "calendar_selection_fg",
    "today_bg",
    "today_fg",
    "weekend_fg",
    "outside_fg",
)

COLOR_TOKEN_KEYS: tuple[str, ...] = REQUIRED_SEMANTIC_KEYS + (
    "accent_soft",
    "accent_soft_fg",
    "accent_border",
    "accent_disabled_bg",
    "accent_disabled_fg",
    "border_strong",
    "danger_hover",
    "danger_border",
    "warning_border",
    "warning_soft",
    "warning_soft_border",
    "success_border",
    "card_alt",
    "card_selected_bg",
    "scroll_handle",
    "scroll_handle_hover",
    "tooltip_bg",
    "tooltip_fg",
    "highlight_bg",
    "highlight_fg",
    "disabled_bg",
    "disabled_fg",
    "llm_bg",
    "llm_fg",
    "today_bg",
    "today_fg",
    "weekend_fg",
    "outside_fg",
    "calendar_selection_bg",
    "calendar_selection_fg",
    "alert_overdue_bg",
    "alert_today_bg",
    "alert_soon_bg",
    "alert_later_bg",
    "progress_bg",
)


class ThemeTokens(dict):
    """统一主题 Token 容器：规范语义键 + 兼容别名键（只读语义，供 QSS 模板与界面读取）。"""

    def __init__(self, name: str, values: dict[str, str]) -> None:
        super().__init__(values)
        self.name = name

    def color(self, key: str, fallback: str = "#000000") -> str:
        return str(self.get(key) or fallback)


def _build_tokens(name: str, base: dict[str, str], extra: dict[str, str]) -> ThemeTokens:
    values: dict[str, str] = {}
    values.update(base)
    values.update(extra)
    values.update(RADIUS_TOKENS)
    values.update(
        {
            "font_family": FONT_FAMILY,
            # 兼容别名 → 新语义 Token
            "bg": base["bg_canvas"],
            "sidebar": base["bg_surface"],
            "card": base["bg_card"],
            "border": base["border_subtle"],
            "border_strong": extra["border_strong"],
            "text": base["text_primary"],
            "on_accent": base["accent_text"],
            "danger": base["danger_fg"],
            "danger_hover": extra["danger_hover"],
            "danger_border": extra["danger_border"],
            "warning": base["warning_fg"],
            "warning_text": base["warning_fg"],
            "warning_border": extra["warning_border"],
            "warning_soft": extra["warning_soft"],
            "warning_soft_border": extra["warning_soft_border"],
            "success": base["success_fg"],
            "success_text": base["success_fg"],
            "success_border": extra["success_border"],
            "muted_card": base["distractor_bg"],
            "muted_border": base["border_subtle"],
            "muted_text": base["distractor_fg"],
            "input_bg": base["bg_surface"],
            "input_border": base["border_subtle"],
            "hover_bg": base["bg_hover"],
            "selected_bg": base["bg_selected"],
            "selection_bg": base["bg_selected"],
            "selection_fg": base["text_primary"],
            "table_header_bg": base["bg_canvas"],
            "table_hover": base["bg_hover"],
            "progress_bg": base["bg_hover"],
            "alert_overdue_bg": base["danger_bg"],
            "alert_today_bg": base["warning_bg"],
            "alert_soon_bg": base["warning_bg"],
            "alert_later_bg": extra["accent_soft"],
            "calendar_selection_bg": base["accent"],
            "calendar_selection_fg": base["accent_text"],
            "outside_fg": base["text_muted"],
        }
    )
    values["check_icon"] = (
        f'url("{config.asset_path("icons", "check-white.svg").as_posix()}")'
        if name == "light"
        else f'url("{config.asset_path("icons", "check-dark.svg").as_posix()}")'
    )
    values["calendar_icon"] = (
        f'url("{config.asset_path("icons", "calendar-light.svg").as_posix()}")'
        if name == "light"
        else f'url("{config.asset_path("icons", "calendar-dark.svg").as_posix()}")'
    )
    return ThemeTokens(name, values)


LIGHT: ThemeTokens = _build_tokens("light", LIGHT_BASE, LIGHT_EXTRA)
DARK: ThemeTokens = _build_tokens("dark", DARK_BASE, DARK_EXTRA)

TOKENS: dict[str, ThemeTokens] = {"light": LIGHT, "dark": DARK}
REQUIRED_TOKENS: tuple[str, ...] = tuple(LIGHT.keys())


# ---------------------------------------------------------------------------
# 样式表模板（使用 $token 占位，避免与 QSS 花括号冲突）
# ---------------------------------------------------------------------------
MAIN_QSS_TEMPLATE = """
QMainWindow, QDialog#reminderDialog, QDialog#ruleDialog, QDialog#sourcePreviewDialog, QDialog#emailGuideDialog, QDialog#emailLogDialog, QDialog#emailLogDetailDialog { background: $bg_canvas; }
QWidget { color: $text_primary; font-family: $font_family; font-size: 13px; }
QWidget#appRoot, QWidget#page, QWidget#transparentPane, QWidget#dialogContent { background: transparent; }

/* ---------- 顶部栏 / 胶囊分段导航 ---------- */
QFrame#appHeader { background: $bg_canvas; border: none; border-bottom: 1px solid $border_subtle; }
QLabel#appTitle { font-size: 17px; font-weight: 600; color: $text_primary; }
QLabel#appSubtitle { font-size: 12px; color: $text_muted; }
QLabel#summaryPill { background: $bg_surface; color: $text_secondary; border: 1px solid $border_subtle; border-radius: $radius_pill; padding: 5px 14px; font-size: 12px; font-weight: 500; }
QFrame#navBar, QFrame#navCapsule { background: $bg_surface; border: 1px solid $border_subtle; border-radius: $radius_pill; }
QFrame#navBar { border: none; background: transparent; }
QPushButton#navTab { background: transparent; color: $text_secondary; border: none; border-radius: $radius_pill; padding: 6px 16px; font-size: 13px; font-weight: 500; }
QPushButton#navTab:hover:!checked { background: $bg_hover; color: $text_primary; }
QPushButton#navTab:checked { background: $bg_selected; color: $text_primary; font-weight: 600; }
QPushButton#themeToggle { background: $bg_surface; color: $text_secondary; border: 1px solid $border_subtle; border-radius: 16px; padding: 0; }
QPushButton#themeToggle:hover { background: $bg_hover; color: $text_primary; border-color: $border_strong; }
QPushButton#themeToggle:pressed { background: $bg_pressed; }
QLabel#bgHint { color: $text_muted; font-size: 12px; }

/* ---------- 卡片与标题层级 ---------- */
QFrame#panelCard, QFrame#settingsCard { background: $bg_card; border: 1px solid $border_subtle; border-radius: $radius_dialog; }
QLabel#sectionTitle { font-size: 16px; font-weight: 600; color: $text_primary; }
QLabel#cardTitle { font-size: 15px; font-weight: 600; color: $text_primary; }
QLabel#cardDesc { font-size: 12px; color: $text_muted; }
QLabel#fieldLabel { font-size: 13px; font-weight: 500; color: $text_secondary; }
QLabel#fieldHint { font-size: 12px; color: $text_muted; }
QLabel#countBadge { background: $accent_soft; color: $accent_soft_fg; border-radius: 12px; padding: 3px 10px; font-size: 12px; font-weight: 600; }
QLabel#modeBadge { background: $success_bg; color: $success_fg; border-radius: 12px; padding: 3px 10px; font-size: 12px; font-weight: 600; }
QLabel#emptyTitle { font-size: 16px; font-weight: 600; color: $text_secondary; }
QLabel#emptySubtitle { font-size: 13px; color: $text_muted; }

/* ---------- 截止日期高光子卡片 ---------- */
QFrame#dueCard { background: $card_alt; border: 1px solid $border_subtle; border-radius: $radius_card; }
QLabel#dueValue { font-size: 21px; font-weight: 600; color: $text_primary; }
QLabel#dueBadge { background: $warning_bg; color: $warning_fg; border-radius: 11px; padding: 4px 10px; font-size: 11px; font-weight: 600; }
QLabel#dueHint { font-size: 12px; color: $text_muted; }
QLabel#duePostponeHint { font-size: 12px; font-weight: 500; color: $warning_fg; }
QPushButton#postponeButton { background: $warning_bg; color: $warning_fg; border: 1px solid $warning_border; border-radius: 12px; padding: 5px 12px; font-size: 12px; font-weight: 600; }
QPushButton#postponeButton:hover { background: $warning_bg; border-color: $warning_fg; }
QPushButton#postponeButton:pressed { background: $bg_pressed; }
QLabel#formError { background: $danger_bg; color: $danger_fg; border: none; border-radius: $radius_control; padding: 8px 12px; font-size: 13px; font-weight: 500; }

/* ---------- 拖拽上传区 ---------- */
QFrame#dropZone { background: $bg_surface; border: 1.5px dashed $border_subtle; border-radius: $radius_card; }
QFrame#dropZone:hover { background: $accent_soft; border-color: $border_focus; }
QFrame#dropZone[dragActive="true"] { background: $accent_soft; border: 2px dashed $border_focus; }
QFrame#dropZone[disabled="true"] { background: $distractor_bg; border-color: $border_subtle; }
QFrame#dropZone[disabled="true"] QLabel#dropTitle { color: $distractor_fg; }
QFrame#dropZone[disabled="true"] QLabel#dropSubtitle { color: $distractor_fg; }
QLabel#dropIcon { background: $accent_soft; border-radius: 12px; }
QLabel#dropTitle { font-size: 14px; font-weight: 600; color: $text_primary; }
QLabel#dropSubtitle { font-size: 12px; color: $text_muted; }

/* ---------- 状态横幅 / 进度条 ---------- */
QFrame#statusBanner { background: $accent_soft; border: none; border-radius: $radius_card; }
QFrame#statusBanner[state="error"] { background: $danger_bg; }
QFrame#statusBanner[state="success"] { background: $success_bg; }
QFrame#statusBanner[state="warning"] { background: $warning_bg; }
QLabel#statusText { color: $accent_soft_fg; font-size: 13px; font-weight: 500; }
QFrame#statusBanner[state="error"] QLabel#statusText { color: $danger_fg; }
QFrame#statusBanner[state="success"] QLabel#statusText { color: $success_fg; }
QFrame#statusBanner[state="warning"] QLabel#statusText { color: $warning_fg; }
QProgressBar#extractProgress { background: $progress_bg; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }
QProgressBar#extractProgress::chunk { background: $accent; border-radius: 3px; }

/* ---------- 左侧日期卡片 ---------- */
QFrame#dateCard { background: $bg_card; border: 1px solid $border_subtle; border-radius: $radius_card; }
QFrame#dateCard:hover { background: $bg_hover; }
QFrame#dateCard[selected="true"] { border: 1.5px solid $border_focus; background: $card_selected_bg; }
QFrame#dateCard[added="true"] { border: 1px solid $success_border; }
QFrame#dateCard[added="true"][selected="true"] { border: 1.5px solid $border_focus; background: $card_selected_bg; }
QFrame#dateCard[distractor="true"] { background: $distractor_bg; border-color: $border_subtle; }
QFrame#dateCard[distractor="true"] QLabel#dateValue,
QFrame#dateCard[distractor="true"] QLabel#dateHint { color: $distractor_fg; }
QFrame#dateCard[distractor="true"] QLabel#dateMeta { color: $distractor_fg; }
QFrame#dateCard[distractor="true"] QLabel#dateSnippet { background: transparent; color: $distractor_fg; }
QFrame#dateCardBar { background: $accent; border: none; border-radius: 1px; }
QFrame#dateCardBar[kind="danger"] { background: $danger_fg; }
QFrame#dateCardBar[kind="warning"] { background: $warning_fg; }
QFrame#dateCardBar[kind="success"] { background: $success_fg; }
QFrame#dateCardBar[kind="muted"] { background: $distractor_fg; }
QLabel#dateValue { font-size: 18px; font-weight: 600; color: $text_primary; }
QLabel#dateHint { font-size: 14px; font-weight: 500; color: $text_primary; }
QLabel#dateMeta { font-size: 12px; color: $text_muted; }
QLabel#dateSourceLocal { background: $bg_surface; color: $text_secondary; border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 500; }
QLabel#dateSourceLlm { background: $llm_bg; color: $llm_fg; border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 600; }
QLabel#dateAdded { background: $success_bg; color: $success_fg; border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 600; }
QLabel#dateSnippet { background: $card_alt; border-radius: $radius_control; padding: 9px 11px; color: $text_secondary; font-size: 13px; }
QFrame#dateCard[selected="true"] QLabel#dateSnippet { background: $bg_card; }
QPushButton#cardDeleteButton { background: transparent; color: $text_muted; border: none; border-radius: 13px; padding: 0; font-size: 16px; font-weight: 600; }
QPushButton#cardDeleteButton:hover { background: $danger_bg; color: $danger_fg; }
QPushButton#cardDeleteButton:pressed { background: $danger_border; color: $danger_hover; }
QPushButton#clearListButton { background: transparent; color: $text_secondary; border: 1px solid $border_subtle; border-radius: 12px; padding: 4px 12px; font-size: 12px; font-weight: 500; }
QPushButton#clearListButton:hover { background: $danger_bg; color: $danger_fg; border-color: transparent; }
QPushButton#clearListButton:pressed { background: $danger_bg; }
QPushButton#clearListButton:disabled { color: $disabled_fg; border-color: $border_subtle; background: transparent; }
QPushButton#sourcePreviewButton { background: transparent; color: $accent; border: none; border-radius: 12px; padding: 4px 10px; font-size: 12px; font-weight: 500; }
QPushButton#sourcePreviewButton:hover { background: $accent_soft; color: $accent_soft_fg; }
QPushButton#sourcePreviewButton:pressed { background: $bg_pressed; }

/* ---------- 表单控件（扁平 bg_surface） ---------- */
QLineEdit, QDateEdit, QDateTimeEdit, QComboBox, QSpinBox, QPlainTextEdit, QListWidget {
    background: $bg_surface; border: 1px solid $border_subtle; border-radius: $radius_control; padding: 7px 10px; color: $text_primary; font-size: 13px;
    selection-background-color: $bg_selected; selection-color: $selection_fg;
}
QLineEdit:focus, QDateEdit:focus, QDateTimeEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus, QListWidget:focus { border: 2px solid $border_focus; padding: 6px 9px; }
QLineEdit:disabled, QDateEdit:disabled, QDateTimeEdit:disabled, QComboBox:disabled { background: $disabled_bg; color: $disabled_fg; border-color: $border_subtle; }
QComboBox::drop-down, QDateEdit::drop-down, QDateTimeEdit::drop-down { border: none; width: 34px; }
QDateEdit::down-arrow, QDateTimeEdit::down-arrow { image: $calendar_icon; width: 15px; height: 15px; }
QComboBox QAbstractItemView { background: $bg_card; border: 1px solid $border_subtle; border-radius: $radius_control; selection-background-color: $bg_selected; selection-color: $selection_fg; outline: 0; padding: 4px; }
QDateEdit::calendarWidget, QDateTimeEdit::calendarWidget { background: $bg_card; }
QCalendarWidget QWidget { alternate-background-color: $bg_card; color: $text_primary; }
QCheckBox { color: $text_secondary; font-size: 13px; spacing: 7px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 5px; border: 1px solid $border_strong; background: $bg_card; }
QCheckBox::indicator:hover { border-color: $border_focus; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: $check_icon; }
QCheckBox::indicator:disabled { background: $disabled_bg; border-color: $border_subtle; }
QCheckBox#dayChip { background: $card_alt; color: $text_secondary; border: 1px solid $border_subtle; border-radius: $radius_pill; padding: 5px 8px; font-size: 12px; font-weight: 500; spacing: 5px; }
QCheckBox#dayChip:hover { background: $bg_hover; border-color: $border_strong; }
QCheckBox#dayChip:checked { background: $bg_selected; color: $text_primary; border-color: $accent; font-weight: 600; }
QCheckBox#dayChip::indicator { width: 14px; height: 14px; border-radius: 4px; }

/* ---------- 按钮 ---------- */
QPushButton { font-family: $font_family; }
QPushButton#primaryButton { background: $accent; color: $accent_text; border: none; border-radius: $radius_pill; padding: 10px 20px; font-size: 13px; font-weight: 600; }
QPushButton#primaryButton:hover { background: $accent_hover; }
QPushButton#primaryButton:pressed { background: $accent_hover; }
QPushButton#primaryButton:disabled { background: $accent_disabled_bg; color: $accent_disabled_fg; }
QPushButton#secondaryButton { background: $bg_card; color: $text_secondary; border: 1px solid $border_subtle; border-radius: $radius_pill; padding: 9px 16px; font-size: 13px; font-weight: 500; }
QPushButton#secondaryButton:hover { background: $bg_hover; color: $text_primary; border-color: $border_strong; }
QPushButton#secondaryButton:pressed { background: $bg_pressed; }
QPushButton#secondaryButton:disabled { color: $disabled_fg; background: $disabled_bg; border-color: $border_subtle; }
QPushButton#miniButton { background: $accent_soft; color: $accent_soft_fg; border: none; border-radius: $radius_pill; padding: 7px 14px; font-size: 12px; font-weight: 600; }
QPushButton#miniButton:hover { background: $accent; color: $accent_text; }
QPushButton#miniButton:pressed { background: $accent_hover; }
QPushButton#linkButton { background: transparent; border: none; color: $accent; font-size: 12px; font-weight: 500; padding: 3px 2px; text-align: left; }
QPushButton#linkButton:hover { color: $accent_hover; text-decoration: underline; }
QPushButton#filterPill { background: $bg_card; color: $text_secondary; border: 1px solid $border_subtle; border-radius: $radius_pill; padding: 6px 11px; font-size: 13px; font-weight: 500; }
QPushButton#filterPill:hover { background: $bg_hover; color: $text_primary; }
QPushButton#filterPill:checked { background: $bg_selected; border-color: $bg_selected; color: $text_primary; font-weight: 600; }
QPushButton#quickTimeButton { background: $bg_surface; color: $text_secondary; border: 1px solid $border_subtle; border-radius: 12px; padding: 4px 12px; font-size: 12px; font-weight: 500; }
QPushButton#quickTimeButton:hover { background: $bg_hover; color: $text_primary; border-color: $border_focus; }
QPushButton#quickTimeButton:pressed { background: $bg_pressed; }
QLineEdit#searchBox { background: $bg_surface; border: 1px solid $border_subtle; border-radius: $radius_control; padding: 8px 11px; font-size: 13px; }

/* ---------- 预计提醒时间预览 ---------- */
QFrame#previewBox { background: $card_alt; border: 1px solid $border_subtle; border-radius: $radius_card; }
QLabel#previewTitle { font-size: 12px; font-weight: 600; color: $text_secondary; }
QLabel#previewContent { font-size: 12px; color: $text_secondary; }

/* ---------- 看板表格（仅横向分割线） ---------- */
QTableWidget#boardTable, QTableWidget#rulesTable, QTableWidget#emailLogTable { background: $bg_card; border: none; outline: 0; gridline-color: transparent; }
QTableWidget#boardTable::item, QTableWidget#rulesTable::item, QTableWidget#emailLogTable::item { padding: 0 8px 0 12px; border: none; border-bottom: 1px solid $border_subtle; color: $text_primary; font-size: 13px; }
QTableWidget#boardTable::item:hover, QTableWidget#rulesTable::item:hover, QTableWidget#emailLogTable::item:hover { background: $bg_hover; }
QTableWidget#boardTable::item:selected, QTableWidget#rulesTable::item:selected, QTableWidget#emailLogTable::item:selected { background: $bg_hover; color: $text_primary; }
QHeaderView::section { background: $table_header_bg; color: $text_muted; border: none; border-bottom: 1px solid $border_subtle; padding: 11px 12px; font-size: 12px; font-weight: 500; }
QTableCornerButton::section { background: $table_header_bg; border: none; }
QPushButton#rowButton { background: transparent; color: $text_secondary; border: 1px solid $border_subtle; border-radius: 12px; padding: 3px 11px; font-size: 12px; font-weight: 500; }
QPushButton#rowButton:hover { background: $bg_hover; color: $text_primary; border-color: $border_strong; }
QPushButton#rowButtonPrimary { background: $accent_soft; color: $accent_soft_fg; border: 1px solid transparent; border-radius: 12px; padding: 3px 11px; font-size: 12px; font-weight: 600; }
QPushButton#rowButtonPrimary:hover { background: $accent; color: $accent_text; border-color: $accent; }
QPushButton#rowButtonDanger { background: transparent; color: $danger_fg; border: 1px solid $border_subtle; border-radius: 12px; padding: 3px 11px; font-size: 12px; font-weight: 500; }
QPushButton#rowButtonDanger:hover { background: $danger_bg; border-color: transparent; }

/* ---------- 设置页 ---------- */
QLabel#settingsPath { background: $bg_surface; border: 1px solid $border_subtle; border-radius: $radius_control; padding: 9px 11px; color: $text_secondary; font-size: 12px; }
QLabel#inlineStatus { font-size: 13px; color: $text_muted; }
QFrame#themeSegment { background: $bg_surface; border: 1px solid $border_subtle; border-radius: $radius_pill; }
QPushButton#themeSegmentBtn { background: transparent; color: $text_secondary; border: none; border-radius: $radius_pill; padding: 7px 18px; font-size: 13px; font-weight: 500; }
QPushButton#themeSegmentBtn:hover:!checked { background: $bg_hover; color: $text_primary; }
QPushButton#themeSegmentBtn:checked { background: $bg_selected; color: $text_primary; font-weight: 600; }

/* ---------- 弹窗 ---------- */
QLabel#dialogTitle { font-size: 20px; font-weight: 600; color: $text_primary; }
QLabel#dialogSubtitle { font-size: 13px; color: $text_muted; }
QLabel#evidenceSnippet { background: $card_alt; border: 1px solid $border_subtle; border-radius: $radius_card; padding: 11px 13px; color: $text_secondary; font-size: 13px; }
QDialog#sourcePreviewDialog { background: $bg_canvas; }
QFrame#sourcePreviewBox { background: $bg_card; border: 1px solid $border_subtle; border-radius: $radius_card; }
QTextBrowser#sourcePreviewText { background: transparent; border: none; color: $text_primary; selection-background-color: $bg_selected; selection-color: $selection_fg; font-size: 14px; }
QDialog#emailGuideDialog { background: $bg_canvas; }
QFrame#emailGuideBox { background: $bg_card; border: 1px solid $border_subtle; border-radius: $radius_card; }
QTextBrowser#emailGuideText { background: transparent; border: none; color: $text_primary; selection-background-color: $bg_selected; selection-color: $selection_fg; font-size: 13px; }
QDialog#emailLogDialog, QDialog#emailLogDetailDialog { background: $bg_canvas; }
QFrame#emailLogBox { background: $bg_card; border: 1px solid $border_subtle; border-radius: $radius_card; }
QLabel#logPill { background: $bg_surface; color: $text_secondary; border: 1px solid $border_subtle; border-radius: 12px; padding: 4px 12px; font-size: 12px; font-weight: 600; }
QLabel#logPillSent { background: $success_bg; color: $success_fg; border: 1px solid transparent; border-radius: 12px; padding: 4px 12px; font-size: 12px; font-weight: 600; }
QLabel#logPillFailed { background: $danger_bg; color: $danger_fg; border: 1px solid transparent; border-radius: 12px; padding: 4px 12px; font-size: 12px; font-weight: 600; }
QLabel#logPillSkipped { background: $warning_bg; color: $warning_fg; border: 1px solid transparent; border-radius: 12px; padding: 4px 12px; font-size: 12px; font-weight: 600; }
QLabel#emailLogValue { color: $text_primary; font-size: 13px; }
QLabel#emailLogFeedback { font-size: 13px; color: $text_muted; }

/* ---------- 滚动条（6px 透明轨道圆角胶囊） ---------- */
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 6px; margin: 2px 0; }
QScrollBar::handle:vertical { background: $scroll_handle; min-height: 32px; border-radius: 3px; }
QScrollBar::handle:vertical:hover { background: $scroll_handle_hover; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; background: transparent; border: none; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 6px; margin: 0 2px; }
QScrollBar::handle:horizontal { background: $scroll_handle; min-width: 32px; border-radius: 3px; }
QScrollBar::handle:horizontal:hover { background: $scroll_handle_hover; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; background: transparent; border: none; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* ---------- 状态栏 / 提示 ---------- */
QStatusBar { background: $bg_canvas; color: $text_muted; border-top: 1px solid $border_subtle; font-size: 12px; }
QStatusBar::item { border: none; }
QToolTip { background: $tooltip_bg; color: $tooltip_fg; border: none; padding: 6px 9px; font-size: 12px; }
"""

PERMISSION_QSS_TEMPLATE = """
QDialog#permissionDialog { background: $bg_canvas; }
QWidget { color: $text_primary; font-family: $font_family; font-size: 13px; }
QLabel#permTitle { font-size: 20px; font-weight: 600; color: $text_primary; }
QLabel#permSubtitle { font-size: 13px; color: $text_muted; }
QFrame#permCard { background: $bg_card; border: 1px solid $border_subtle; border-radius: $radius_dialog; }
QLabel#permCardTitle { font-size: 15px; font-weight: 600; color: $text_primary; }
QLabel#permState { font-size: 13px; font-weight: 600; }
QLabel#permDetail { font-size: 12px; color: $text_muted; }
QLabel#permFeedback { font-size: 12px; color: $success_fg; }
QLabel#permFeedback[error="true"] { color: $danger_fg; }
QCheckBox { color: $text_secondary; font-size: 13px; spacing: 7px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 5px; border: 1px solid $border_strong; background: $bg_card; }
QCheckBox::indicator:hover { border-color: $border_focus; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: $check_icon; }
QCheckBox::indicator:disabled { background: $disabled_bg; border-color: $border_subtle; }
QPushButton#permPrimary { background: $accent; color: $accent_text; border: none; border-radius: $radius_pill; padding: 10px 22px; font-size: 13px; font-weight: 600; }
QPushButton#permPrimary:hover { background: $accent_hover; }
QPushButton#permPrimary:pressed { background: $accent_hover; }
QPushButton#permSecondary { background: $bg_card; color: $text_secondary; border: 1px solid $border_subtle; border-radius: $radius_pill; padding: 9px 18px; font-size: 13px; font-weight: 500; }
QPushButton#permSecondary:hover { background: $bg_hover; color: $text_primary; border-color: $border_strong; }
QPushButton#permAction { background: $accent_soft; color: $accent_soft_fg; border: none; border-radius: $radius_pill; padding: 8px 16px; font-size: 13px; font-weight: 600; }
QPushButton#permAction:hover { background: $accent; color: $accent_text; }
QPushButton#permAction:disabled { background: $disabled_bg; color: $disabled_fg; border: 1px solid $border_subtle; }
"""

CALENDAR_QSS_TEMPLATE = """
QCalendarWidget {
    background: $bg_card;
    border: 1px solid $border_subtle;
    border-radius: $radius_dialog;
}
QCalendarWidget QWidget#qt_calendar_navigationbar {
    background: $bg_surface;
    border: none;
    border-top-left-radius: $radius_dialog;
    border-top-right-radius: $radius_dialog;
    padding: 8px 8px 6px 8px;
}
QCalendarWidget QToolButton {
    color: $text_primary;
    background: transparent;
    border: none;
    border-radius: $radius_control;
    padding: 6px 12px;
    margin: 0 2px;
    font-size: 14px;
    font-weight: 600;
    min-height: 30px;
}
QCalendarWidget QToolButton:hover { background: $bg_hover; }
QCalendarWidget QToolButton:pressed { background: $bg_pressed; }
QCalendarWidget QToolButton::menu-indicator { image: none; width: 0px; }
QCalendarWidget QToolButton#qt_calendar_prevmonth, QCalendarWidget QToolButton#qt_calendar_nextmonth {
    min-width: 34px;
    min-height: 34px;
    padding: 0;
    margin: 0 3px;
    border-radius: 17px;
    qproperty-iconSize: 18px 18px;
}
QCalendarWidget QSpinBox {
    background: $bg_card;
    color: $text_primary;
    border: 1px solid $border_subtle;
    border-radius: $radius_control;
    padding: 4px 8px;
    font-size: 14px;
    font-weight: 600;
    selection-background-color: $bg_selected;
    selection-color: $selection_fg;
}
QCalendarWidget QSpinBox:focus { border: 1px solid $border_focus; }
QCalendarWidget QSpinBox::up-button, QCalendarWidget QSpinBox::down-button { width: 18px; border: none; background: transparent; }
QCalendarWidget QAbstractItemView {
    background: $bg_card;
    alternate-background-color: $bg_card;
    color: $text_primary;
    border: none;
    outline: 0;
    selection-background-color: $calendar_selection_bg;
    selection-color: $calendar_selection_fg;
    font-size: 13px;
}
QCalendarWidget QAbstractItemView::item { padding: 4px; }
QCalendarWidget QAbstractItemView:disabled { color: $outside_fg; }
QCalendarWidget QHeaderView::section {
    background: $bg_card;
    color: $text_muted;
    border: none;
    padding: 4px 0;
    font-size: 12px;
    font-weight: 500;
}
QCalendarWidget QWidget { alternate-background-color: $bg_card; color: $text_primary; }
"""

TRAY_MENU_QSS_TEMPLATE = """
QMenu { background: $bg_card; border: 1px solid $border_subtle; border-radius: $radius_card; padding: 6px; }
QMenu::item { padding: 7px 22px 7px 10px; border-radius: $radius_control; color: $text_primary; font-size: 13px; }
QMenu::item:selected { background: $bg_selected; color: $text_primary; }
QMenu::item:disabled { color: $text_muted; background: transparent; }
QMenu::icon { padding-left: 8px; }
QMenu::separator { height: 1px; background: $border_subtle; margin: 5px 8px; }
"""

TEMPLATES: dict[str, str] = {
    "main": MAIN_QSS_TEMPLATE,
    "permission": PERMISSION_QSS_TEMPLATE,
    "tray": TRAY_MENU_QSS_TEMPLATE,
    "calendar": CALENDAR_QSS_TEMPLATE,
}


# ---------------------------------------------------------------------------
# 主题状态与解析
# ---------------------------------------------------------------------------
_current_theme = "light"


class _ThemeBus(QObject):
    """主题切换事件总线：所有顶层窗口 / 弹窗 / 托盘订阅后即时刷新。"""

    changed = Signal(str)


bus = _ThemeBus()


def normalize_mode(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if text in THEME_MODES else DEFAULT_MODE


def current_theme() -> str:
    return _current_theme


def current_tokens() -> ThemeTokens:
    return TOKENS[_current_theme]


def tokens_for(theme_name: str | None = None) -> ThemeTokens:
    name = theme_name if theme_name in TOKENS else _current_theme
    return TOKENS[name]


def detect_system_theme() -> str:
    """检测系统深浅色：优先 Qt colorScheme，其次调色板明度，最后系统命令回退。"""
    app = QGuiApplication.instance()
    if app is not None:
        try:
            scheme = app.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return "dark"
            if scheme == Qt.ColorScheme.Light:
                return "light"
        except Exception:  # noqa: BLE001
            pass
        try:
            if app.palette().window().color().lightness() < 128:
                return "dark"
        except Exception:  # noqa: BLE001
            pass
    if sys.platform == "darwin":
        try:
            proc = subprocess.run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if proc.returncode == 0 and "dark" in (proc.stdout or "").lower():
                return "dark"
        except Exception:  # noqa: BLE001
            pass
    elif sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                0,
                winreg.KEY_READ,
            ) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return "light" if int(value) else "dark"
        except Exception:  # noqa: BLE001
            pass
    return "light"


def build_palette(theme_name: str | None = None) -> QPalette:
    """构造与主题 Token 一致的应用调色板（让 Fusion 原生箭头 / 复选框 / 日历弹窗同步配色）。"""
    tokens = tokens_for(theme_name)
    palette = QPalette()
    roles = QPalette.ColorRole
    pairs = [
        (roles.Window, tokens["bg_canvas"]),
        (roles.WindowText, tokens["text_primary"]),
        (roles.Base, tokens["bg_card"]),
        (roles.AlternateBase, tokens["bg_surface"]),
        (roles.Text, tokens["text_primary"]),
        (roles.Button, tokens["bg_surface"]),
        (roles.ButtonText, tokens["text_primary"]),
        (roles.BrightText, tokens["accent_text"]),
        (roles.ToolTipBase, tokens["tooltip_bg"]),
        (roles.ToolTipText, tokens["tooltip_fg"]),
        (roles.Highlight, tokens["accent"]),
        (roles.HighlightedText, tokens["accent_text"]),
        (roles.PlaceholderText, tokens["text_muted"]),
        (roles.Link, tokens["accent"]),
        (roles.Mid, tokens["border_subtle"]),
        (roles.Dark, tokens["border_strong"]),
    ]
    for role, color in pairs:
        palette.setColor(role, QColor(color))
    try:
        palette.setColor(QPalette.ColorGroup.Disabled, roles.Text, QColor(tokens["disabled_fg"]))
        palette.setColor(QPalette.ColorGroup.Disabled, roles.ButtonText, QColor(tokens["disabled_fg"]))
        palette.setColor(QPalette.ColorGroup.Disabled, roles.WindowText, QColor(tokens["disabled_fg"]))
    except Exception:  # noqa: BLE001
        pass
    return palette


def apply_app_palette(theme_name: str | None = None) -> None:
    """将主题调色板应用到 QApplication（失败只记录日志，不影响界面）。"""
    try:
        app = QGuiApplication.instance()
        if app is not None:
            app.setPalette(build_palette(theme_name))
    except Exception:  # noqa: BLE001
        logger.exception("应用主题调色板失败")


def resolve_theme(mode: str | None) -> str:
    """把配置模式（system/light/dark）解析为实际主题名（light/dark）。"""
    normalized = normalize_mode(mode)
    if normalized in ("light", "dark"):
        return normalized
    return detect_system_theme()


def set_current_theme(theme_name: str, emit: bool = True) -> str:
    """设置当前生效主题；发生变化且 emit=True 时通知所有订阅者。"""
    global _current_theme
    name = theme_name if theme_name in TOKENS else "light"
    changed = name != _current_theme
    _current_theme = name
    if emit and changed:
        try:
            bus.changed.emit(name)
        except Exception:  # noqa: BLE001
            logger.exception("派发主题切换事件失败")
    return name


# ---------------------------------------------------------------------------
# 样式表生成与 Token 校验
# ---------------------------------------------------------------------------
def _substitute(template: str, theme_name: str) -> str:
    tokens = tokens_for(theme_name)
    return string.Template(template).substitute(tokens)


def build_main_qss(theme_name: str | None = None) -> str:
    return _substitute(MAIN_QSS_TEMPLATE, theme_name or _current_theme)


def build_permission_qss(theme_name: str | None = None) -> str:
    return _substitute(PERMISSION_QSS_TEMPLATE, theme_name or _current_theme)


def build_tray_menu_qss(theme_name: str | None = None) -> str:
    return _substitute(TRAY_MENU_QSS_TEMPLATE, theme_name or _current_theme)


def build_calendar_qss(theme_name: str | None = None) -> str:
    return _substitute(CALENDAR_QSS_TEMPLATE, theme_name or _current_theme)


def template_tokens(template: str) -> set[str]:
    return set(string.Template(template).get_identifiers())


def missing_tokens() -> dict[str, list[str]]:
    """返回各主题缺失的 Token（模板占位符未在配色表中定义）。空字典表示完整。"""
    missing: dict[str, list[str]] = {}
    for theme_name in TOKENS:
        tokens = TOKENS[theme_name]
        absent: set[str] = set()
        for template in TEMPLATES.values():
            for name in template_tokens(template):
                if name not in tokens:
                    absent.add(name)
        if absent:
            missing[theme_name] = sorted(absent)
    return missing


def validate_theme_tokens() -> list[str]:
    """校验两套主题：必需键齐全、色值 / 圆角 / 图标资源合法、模板占位符均有定义。"""
    problems: list[str] = []
    base = set(LIGHT.keys())
    for theme_name, tokens in TOKENS.items():
        if not isinstance(tokens, ThemeTokens):
            problems.append(f"{theme_name} is not ThemeTokens")
        if set(tokens.keys()) != base:
            problems.append(f"{theme_name} token keys mismatch")
        absent = [key for key in REQUIRED_TOKEN_KEYS if not str(tokens.get(key, "")).strip()]
        if absent:
            problems.append(f"{theme_name} missing required tokens: {absent}")
        for key in COLOR_TOKEN_KEYS:
            value = str(tokens.get(key, ""))
            if not _HEX_COLOR_RE.match(value):
                problems.append(f"{theme_name} invalid color token {key}={value!r}")
        for key in RADIUS_TOKENS:
            value = str(tokens.get(key, ""))
            if not _PX_RE.match(value):
                problems.append(f"{theme_name} invalid radius token {key}={value!r}")
        for key in ("check_icon", "calendar_icon"):
            value = str(tokens.get(key, ""))
            if not (value.startswith('url("') and value.endswith('.svg")')):
                problems.append(f"{theme_name} invalid icon token {key}={value!r}")
        if not str(tokens.get("font_family", "")).strip():
            problems.append(f"{theme_name} empty font_family")
    for theme_name, names in missing_tokens().items():
        problems.append(f"{theme_name} template missing tokens: {names}")
    return problems


# ---------------------------------------------------------------------------
# 语义辅助
# ---------------------------------------------------------------------------
_STATUS_TOKEN_MAP = {
    "info": "accent",
    "loading": "accent",
    "success": "success_fg",
    "ok": "success_fg",
    "error": "danger_fg",
    "warning": "warning_fg",
    "normal": "text_muted",
    "danger": "danger_fg",
    "muted": "text_muted",
}


def status_color(kind: str, theme_name: str | None = None) -> str:
    tokens = tokens_for(theme_name)
    token_name = _STATUS_TOKEN_MAP.get(str(kind or "").strip().lower(), "text_muted")
    return tokens.get(token_name, tokens["text_muted"])


def email_log_colors(status: str, theme_name: str | None = None) -> dict[str, str]:
    """邮件发送痕迹状态徽章配色：sent（绿）/ failed（红）/ skipped（黄）。"""
    tokens = tokens_for(theme_name)
    key = str(status or "").strip().lower()
    if key == "sent":
        return {"fg": tokens["success_fg"], "bg": tokens["success_bg"]}
    if key == "failed":
        return {"fg": tokens["danger_fg"], "bg": tokens["danger_bg"]}
    return {"fg": tokens["warning_fg"], "bg": tokens["warning_bg"]}


def urgency_colors(key: str, theme_name: str | None = None) -> dict[str, str]:
    """看板紧急度胶囊 / 剩余天数的主题配色。"""
    tokens = tokens_for(theme_name)
    if key in ("overdue", "today", "urgent"):
        return {"fg": tokens["danger_fg"], "bg": tokens["danger_bg"], "bar": tokens["danger_fg"]}
    if key in ("soon3", "soon7"):
        return {"fg": tokens["warning_fg"], "bg": tokens["warning_bg"], "bar": tokens["warning_fg"]}
    if key == "later":
        return {"fg": tokens["accent_soft_fg"], "bg": tokens["accent_soft"], "bar": tokens["accent"]}
    return {"fg": tokens["distractor_fg"], "bg": tokens["distractor_bg"], "bar": tokens["distractor_fg"]}


def alert_palette(urgency_key: str, theme_name: str | None = None) -> dict[str, str]:
    """置顶弹窗配色：卡片底色 + 顶部柔和语义色浅底横幅（逾期 danger_bg / 今日 warning_bg）。"""
    name = theme_name if theme_name in TOKENS else _current_theme
    tokens = TOKENS[name]
    if urgency_key == "overdue":
        banner_bg, banner_fg = tokens["danger_bg"], tokens["danger_fg"]
    elif urgency_key in ("today", "urgent", "soon3", "soon7"):
        banner_bg, banner_fg = tokens["warning_bg"], tokens["warning_fg"]
    else:
        banner_bg, banner_fg = tokens["accent_soft"], tokens["accent_soft_fg"]
    return {
        "solid": banner_bg,
        "on_solid": banner_fg,
        "strong": banner_fg,
        "accent": tokens["accent"],
        "mode": name,
    }


def alert_theme_qss(urgency_key: str, theme_name: str | None = None) -> str:
    """生成强置顶弹窗的完整 QSS（由 alert_popup 调用，随当前主题变化）。"""
    name = theme_name if theme_name in TOKENS else _current_theme
    tokens = TOKENS[name]
    p = alert_palette(urgency_key, name)
    banner_bg = p["solid"]
    banner_fg = p["strong"]
    return f"""
            QDialog {{ background: transparent; }}
            #alertRoot {{
                background-color: {tokens["bg_card"]};
                border: 1px solid {tokens["border_subtle"]};
                border-radius: {tokens["radius_dialog"]};
            }}
            #alertBanner {{
                background-color: {banner_bg};
                border: none;
                border-top-left-radius: {tokens["radius_dialog"]};
                border-top-right-radius: {tokens["radius_dialog"]};
            }}
            #alertBody {{ background: transparent; }}
            QLabel {{
                color: {tokens["text_primary"]};
                font-family: {tokens["font_family"]};
                background: transparent;
            }}
            #badge {{
                background-color: transparent;
                color: {banner_fg};
                border: 1px solid {banner_fg};
                border-radius: 12px;
                padding: 3px 12px;
                font-size: 12px;
                font-weight: 600;
            }}
            #eyebrow {{
                color: {banner_fg};
                font-size: 12px;
                font-weight: 500;
            }}
            #caseName {{
                color: {banner_fg};
                font-size: 13px;
                font-weight: 500;
            }}
            #titleLabel {{
                color: {banner_fg};
                font-size: 22px;
                font-weight: 600;
            }}
            #evidenceCaption {{
                color: {tokens["text_muted"]};
                font-size: 12px;
                font-weight: 500;
            }}
            #infoKey {{
                color: {tokens["text_muted"]};
                font-size: 12px;
                font-weight: 500;
            }}
            #infoValue {{
                color: {tokens["text_primary"]};
                font-size: 14px;
                font-weight: 600;
            }}
            #evidenceBox {{
                background-color: {tokens["card_alt"]};
                border-radius: {tokens["radius_card"]};
            }}
            #evidenceLabel {{
                color: {tokens["text_secondary"]};
                font-size: 13px;
            }}
            #noteLabel {{
                color: {tokens["text_secondary"]};
                font-size: 13px;
            }}
            #confirmHint {{
                color: {tokens["text_muted"]};
                font-size: 12px;
            }}
            #errorLabel {{
                color: {tokens["danger_fg"]};
                background-color: {tokens["danger_bg"]};
                border-radius: {tokens["radius_control"]};
                padding: 8px 11px;
                font-size: 13px;
                font-weight: 500;
            }}
            #queueBar {{
                background-color: {tokens["bg_card"]};
                border: 1px solid {tokens["border_subtle"]};
                border-radius: {tokens["radius_control"]};
            }}
            #queueLabel {{
                color: {tokens["text_primary"]};
                font-size: 12px;
                font-weight: 600;
            }}
            #queueBtn {{
                background-color: {tokens["bg_surface"]};
                color: {tokens["text_secondary"]};
                border: 1px solid {tokens["border_subtle"]};
                border-radius: 12px;
                padding: 4px 11px;
                font-size: 12px;
                font-weight: 500;
            }}
            #queueBtn:hover {{ background-color: {tokens["bg_hover"]}; color: {tokens["text_primary"]}; }}
            #queueBtn:disabled {{ color: {tokens["disabled_fg"]}; border-color: {tokens["border_subtle"]}; background-color: transparent; }}
            QPushButton {{
                border-radius: {tokens["radius_pill"]};
                padding: 12px 16px;
                font-size: 13px;
                font-weight: 600;
                font-family: {tokens["font_family"]};
            }}
            #primaryBtn {{
                background-color: {tokens["accent"]};
                color: {tokens["accent_text"]};
                border: none;
            }}
            #primaryBtn:hover {{ background-color: {tokens["accent_hover"]}; }}
            #primaryBtn:pressed {{ background-color: {tokens["accent_hover"]}; }}
            #secondaryBtn {{
                background-color: {tokens["bg_surface"]};
                color: {tokens["text_primary"]};
                border: 1px solid {tokens["border_subtle"]};
            }}
            #secondaryBtn:hover {{ background-color: {tokens["bg_hover"]}; border-color: {tokens["border_strong"]}; }}
            #secondaryBtn:pressed {{ background-color: {tokens["bg_pressed"]}; }}
            """


# ---------------------------------------------------------------------------
# 日历弹窗主题
# ---------------------------------------------------------------------------
class _CalendarPillDelegate(QStyledItemDelegate):
    """在原生日历绘制之上把选中日期画成强调色圆形胶囊、今天画成细描边圆环。"""

    def __init__(self, calendar: Any, original: Any) -> None:
        super().__init__(calendar)
        self._calendar = calendar
        self._original = original
        self.sel_bg = "#0B57D0"
        self.sel_fg = "#FFFFFF"
        self.today_fg = "#0B57D0"

    def set_colors(self, bg: str, fg: str, today_fg: str = "") -> None:
        self.sel_bg = bg
        self.sel_fg = fg
        self.today_fg = today_fg or bg

    def _cell_date(self, index: Any) -> QDate | None:
        try:
            # 第 0 行为星期表头，日期网格从第 1 行开始
            row, col = index.row() - 1, index.column()
            if row < 0 or col < 0:
                return None
            first = QDate(self._calendar.yearShown(), self._calendar.monthShown(), 1)
            if not first.isValid():
                return None
            offset = first.dayOfWeek() - 1  # 周一起始
            return first.addDays(-offset + row * 7 + col)
        except Exception:  # noqa: BLE001
            return None

    def paint(self, painter: Any, option: Any, index: Any) -> None:
        try:
            from PySide6.QtCore import QRectF
            from PySide6.QtWidgets import QStyle, QStyleOptionViewItem

            opt = QStyleOptionViewItem(option)
            selected = bool(opt.state & QStyle.StateFlag.State_Selected)
            cell_date = self._cell_date(index)
            is_today = bool(cell_date is not None and cell_date == QDate.currentDate())
            if not selected:
                self._original.paint(painter, option, index)
                if is_today:
                    painter.save()
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    pen = QPen(QColor(self.today_fg))
                    pen.setWidthF(1.4)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    rect = QRectF(option.rect).adjusted(3.0, 3.0, -3.0, -3.0)
                    radius = min(rect.width(), rect.height()) / 2.0
                    painter.drawRoundedRect(rect, radius, radius)
                    painter.restore()
                return
            # 先让原生日历委托绘制（含周末 / 非本月配色），再覆盖强调色圆形胶囊与选中文字
            opt.state &= ~QStyle.StateFlag.State_Selected
            opt.state &= ~QStyle.StateFlag.State_HasFocus
            self._original.paint(painter, opt, index)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.sel_bg))
            rect = QRectF(option.rect).adjusted(2.5, 2.5, -2.5, -2.5)
            radius = min(rect.width(), rect.height()) / 2.0
            painter.drawRoundedRect(rect, radius, radius)
            painter.setPen(QColor(self.sel_fg))
            font = QFont(opt.font)
            if is_today:
                font.setBold(True)
            painter.setFont(font)
            painter.drawText(option.rect, Qt.AlignmentFlag.AlignCenter, str(index.data() or ""))
            painter.restore()
            return
        except Exception:  # noqa: BLE001
            pass
        try:
            self._original.paint(painter, option, index)
        except Exception:  # noqa: BLE001
            super().paint(painter, option, index)

def apply_calendar_theme(calendar: Any, theme_name: str | None = None) -> None:
    """为 QCalendarWidget 应用当前主题：隐藏周数列、高亮今天、区分周末与非本月日期。"""
    name = theme_name if theme_name in TOKENS else _current_theme
    tokens = TOKENS[name]
    try:
        from PySide6.QtGui import QTextCharFormat
        from PySide6.QtWidgets import QCalendarWidget, QToolButton

        calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        calendar.setHorizontalHeaderFormat(QCalendarWidget.HorizontalHeaderFormat.ShortDayNames)
        calendar.setGridVisible(False)
        calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        calendar.setNavigationBarVisible(True)

        palette = QPalette()
        roles = QPalette.ColorRole
        palette.setColor(roles.Window, QColor(tokens["bg_card"]))
        palette.setColor(roles.WindowText, QColor(tokens["text_primary"]))
        palette.setColor(roles.Base, QColor(tokens["bg_card"]))
        palette.setColor(roles.AlternateBase, QColor(tokens["bg_card"]))
        palette.setColor(roles.Text, QColor(tokens["text_primary"]))
        palette.setColor(roles.Button, QColor(tokens["bg_surface"]))
        palette.setColor(roles.ButtonText, QColor(tokens["text_primary"]))
        palette.setColor(roles.Highlight, QColor(tokens["calendar_selection_bg"]))
        palette.setColor(roles.HighlightedText, QColor(tokens["calendar_selection_fg"]))
        palette.setColor(roles.ToolTipBase, QColor(tokens["tooltip_bg"]))
        palette.setColor(roles.ToolTipText, QColor(tokens["tooltip_fg"]))
        for role in (roles.Text, roles.WindowText, roles.ButtonText):
            palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(tokens["outside_fg"]))
        calendar.setPalette(palette)

        weekday_fmt = QTextCharFormat()
        weekday_fmt.setForeground(QColor(tokens["text_primary"]))
        for day in (
            Qt.DayOfWeek.Monday,
            Qt.DayOfWeek.Tuesday,
            Qt.DayOfWeek.Wednesday,
            Qt.DayOfWeek.Thursday,
            Qt.DayOfWeek.Friday,
        ):
            calendar.setWeekdayTextFormat(day, weekday_fmt)
        weekend_fmt = QTextCharFormat()
        weekend_fmt.setForeground(QColor(tokens["weekend_fg"]))
        calendar.setWeekdayTextFormat(Qt.DayOfWeek.Saturday, weekend_fmt)
        calendar.setWeekdayTextFormat(Qt.DayOfWeek.Sunday, weekend_fmt)

        today = QDate.currentDate()
        today_iso = today.toString(Qt.DateFormat.ISODate)
        previous_today = str(calendar.property("_cdrToday") or "")
        if previous_today and previous_today != today_iso:
            prev_date = QDate.fromString(previous_today, Qt.DateFormat.ISODate)
            if prev_date.isValid():
                calendar.setDateTextFormat(prev_date, QTextCharFormat())
        today_fmt = QTextCharFormat()
        today_fmt.setForeground(QColor(tokens["today_fg"]))
        today_fmt.setFontWeight(QFont.Weight.DemiBold)
        calendar.setDateTextFormat(today, today_fmt)
        calendar.setProperty("_cdrToday", today_iso)

        for obj_name, icon_name in (
            ("qt_calendar_prevmonth", "chevron-left"),
            ("qt_calendar_nextmonth", "chevron-right"),
        ):
            btn = calendar.findChild(QToolButton, obj_name)
            if btn is not None:
                btn.setIcon(icon(icon_name, size=18, color=tokens["text_secondary"], theme_name=name))
                btn.setIconSize(QSize(18, 18))
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                btn.setAutoRaise(True)
        for obj_name in ("qt_calendar_monthbutton", "qt_calendar_yearbutton"):
            btn = calendar.findChild(QToolButton, obj_name)
            if btn is not None:
                btn.setAutoRaise(True)
        # 选中日期圆角胶囊 + 更宽大的日历弹窗（保证星期表头与日期清晰可点）
        try:
            from PySide6.QtWidgets import QTableView

            calendar.setMinimumSize(340, 300)
            view = calendar.findChild(QTableView)
            if view is not None:
                delegate = calendar.property("_cdrPillDelegate")
                if delegate is None:
                    original = view.itemDelegate()
                    delegate = _CalendarPillDelegate(calendar, original)
                    calendar.setProperty("_cdrPillDelegate", delegate)
                    view.setItemDelegate(delegate)
                delegate.set_colors(tokens["calendar_selection_bg"], tokens["calendar_selection_fg"], tokens["today_fg"])
        except Exception:  # noqa: BLE001
            logger.exception("设置日历选中胶囊样式失败")
        calendar.setStyleSheet(build_calendar_qss(name))
    except Exception:  # noqa: BLE001
        logger.exception("应用日历主题样式失败")


# ---------------------------------------------------------------------------
# 图标资源
# ---------------------------------------------------------------------------
def _color_for(theme_name: str | None) -> str:
    return tokens_for(theme_name)["text_secondary"]


def icon_pixmap(
    name: str,
    size: int = 18,
    color: str | None = None,
    theme_name: str | None = None,
    scale: int = 2,
) -> QPixmap:
    """把 assets/icons/{name}.svg 按指定颜色渲染为高清 QPixmap（2x 适配 Retina）。"""
    path = config.asset_path("icons", f"{name}.svg")
    px = max(1, int(size))
    factor = max(1, int(scale))
    pixmap = QPixmap(px * factor, px * factor)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(float(factor))
    if not path.exists():
        return pixmap
    try:
        paint_color = color or _color_for(theme_name)
        svg_text = path.read_text(encoding="utf-8").replace("currentColor", paint_color)
        renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
        if not renderer.isValid():
            return pixmap
        painter = QPainter(pixmap)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(painter, QRectF(0, 0, px, px))
        finally:
            painter.end()
    except Exception:  # noqa: BLE001
        logger.exception("渲染图标失败: %s", name)
    return pixmap


def icon(
    name: str,
    size: int = 18,
    color: str | None = None,
    theme_name: str | None = None,
) -> QIcon:
    """按当前主题文字色返回 QIcon。"""
    return QIcon(icon_pixmap(name, size=size, color=color, theme_name=theme_name))


def tabular_font(base_font: QFont) -> QFont:
    """为数字 / 日期列启用等宽数字（tnum），避免行间抖动。"""
    font = QFont(base_font)
    try:
        font.setFeature(QFont.Tag("tnum"), 1)
    except Exception:  # noqa: BLE001
        pass
    return font
