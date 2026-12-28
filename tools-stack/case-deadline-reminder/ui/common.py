"""公共常量、全局样式与通用小工具（供各 Tab 模块与主窗口共用）。"""
from __future__ import annotations

from datetime import date, datetime
from PySide6.QtCore import QDate, QDateTime
from PySide6.QtWidgets import QWidget

_WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
BASE_DAY_OPTIONS = [60, 30, 15, 7, 5, 3, 2, 1, 0]

# ---------------------------------------------------------------------------
# 全局样式：统一由 ui.theme 管理（浅色 / 深色双主题 Token）
# MAIN_QSS 保留为浅色默认样式，兼容既有引用；界面运行时按当前主题生成
# ---------------------------------------------------------------------------
from ui.theme import build_main_qss  # noqa: E402

MAIN_QSS = build_main_qss("light")


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------
def _repolish(widget: QWidget) -> None:
    try:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()
    except Exception:  # noqa: BLE001
        pass


def _to_qdate(value: date) -> QDate:
    return QDate(value.year, value.month, value.day)


def _from_qdate(value: QDate) -> date:
    return date(value.year(), value.month(), value.day())


def _qdt_to_py(value: QDateTime) -> datetime:
    d, t = value.date(), value.time()
    return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute())


def _short_dt(value: str | None) -> str:
    if not value:
        return "—"
    return str(value).replace("T", " ")[:16]
