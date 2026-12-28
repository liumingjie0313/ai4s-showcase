"""日期 / 时间输入控件：点击展开主题化日历、拦截滚轮误触。

- ``NoWheelDateEdit`` / ``NoWheelDateTimeEdit``：继承 QDateEdit / QDateTimeEdit；
- 点击输入框的日期部分或右侧日历图标即可弹出年月日日历（时间部分仍可点击编辑）；
- 滚轮事件一律忽略并交还给父级滚动区域，避免滚动页面时误改日期 / 时间；
- ``attach_calendar_theme()`` 把当前浅色 / 深色主题应用到弹出的 QCalendarWidget。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QDateEdit, QDateTimeEdit, QWidget

from ui import theme

_DROP_ZONE = 34  # 右侧下拉 / 日历图标区域宽度（与 QSS 中 drop-down width 对应）


class _CalendarClickMixin:
    """点击日期部分或日历图标即展开日历弹窗，同时屏蔽滚轮改值。"""

    _DROP_ZONE = _DROP_ZONE

    def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*args, **kwargs)
        try:
            line_edit = self.lineEdit()
            if line_edit is not None:
                line_edit.installEventFilter(self)
        except Exception:  # noqa: BLE001
            pass

    def eventFilter(self, obj, event) -> bool:  # type: ignore[no-untyped-def]
        # 内部编辑框收到滚轮时忽略并继续向上传递，避免 QAbstractSpinBox 步进改值
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return False
        return super().eventFilter(obj, event)

    def wheelEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        event.ignore()

    def _is_date_section(self, pos: QPoint) -> bool:
        """点击位置是否属于日期部分（含输入框空白处）；时间文本区返回 False 以保留时间编辑。"""
        try:
            line_edit = self.lineEdit()
            text = self.text() or ""
            if line_edit is None or not text:
                return True
            date_part = text.split(" ", 1)[0]
            if date_part == text:
                return True  # QDateEdit 只有日期部分
            le_pos = line_edit.mapFrom(self, pos)
            char_index = line_edit.cursorPositionAt(le_pos)
            text_width = line_edit.fontMetrics().horizontalAdvance(text)
            # 点击落在时间文本上：交给原生时间区段编辑，不弹日历
            if 0 <= le_pos.x() <= text_width + 2 and char_index > len(date_part):
                return False
            return True
        except Exception:  # noqa: BLE001
            return True

    def _open_calendar_popup(self) -> None:
        """向右侧下拉区域转发一次合成点击，触发 Qt 原生日历弹窗。"""
        arrow = QPoint(self.width() - 16, self.height() // 2)
        global_pos = self.mapToGlobal(arrow)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(arrow),
            QPointF(global_pos),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        super().mousePressEvent(press)
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(arrow),
            QPointF(global_pos),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        super().mouseReleaseEvent(release)

    def mousePressEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        try:
            if (
                self.calendarPopup()
                and event.button() == Qt.MouseButton.LeftButton
                and event.position().x() < self.width() - self._DROP_ZONE
                and self._is_date_section(event.position().toPoint())
            ):
                self._open_calendar_popup()
                return
        except Exception:  # noqa: BLE001
            pass
        super().mousePressEvent(event)


class NoWheelDateEdit(_CalendarClickMixin, QDateEdit):
    """点击即展开日历、滚轮不改值的日期输入框。"""


class NoWheelDateTimeEdit(_CalendarClickMixin, QDateTimeEdit):
    """点击日期部分展开日历、时间部分可编辑、滚轮不改值的日期时间输入框。"""


def attach_calendar_theme(date_edit: QDateEdit | QDateTimeEdit, theme_name: str | None = None) -> QWidget | None:
    """为日期控件弹出的 QCalendarWidget 应用当前主题，返回该日历控件。"""
    try:
        calendar = date_edit.calendarWidget()
    except Exception:  # noqa: BLE001
        calendar = None
    if calendar is not None:
        theme.apply_calendar_theme(calendar, theme_name)
    return calendar
