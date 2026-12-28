"""系统托盘 / 菜单栏图标、待办预览菜单与角标。"""
from __future__ import annotations

import logging
import sys
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

import config
from config import APP_DISPLAY_NAME
from db import URGENCY_STYLES
from ui import theme

logger = logging.getLogger(__name__)

PREVIEW_LIMIT = 6


def create_app_icon(size: int = 64) -> QIcon:
    """优先加载 assets/app.png 高清主图标；资源缺失时回退到代码绘制，避免空图标。"""
    asset = config.asset_path("app.png")
    if asset.exists():
        source = QPixmap(str(asset))
        if not source.isNull():
            icon = QIcon()
            for px in sorted({16, 22, 32, 44, 64, 128, 256, max(16, int(size))}):
                icon.addPixmap(
                    source.scaled(
                        px,
                        px,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            return icon
    icon = QIcon()
    for px in {16, 22, 32, 44, 64, 128, max(16, size)}:
        pixmap = QPixmap(px, px)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        s = float(px)
        margin = s * 0.05
        radius = s * 0.24
        rect = QRectF(margin, margin, s - 2 * margin, s - 2 * margin)
        gradient = QLinearGradient(0, 0, s, s)
        gradient.setColorAt(0.0, QColor("#2563EB"))
        gradient.setColorAt(1.0, QColor("#1D4ED8"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(rect, radius, radius)

        # 白色表盘
        cx, cy = s / 2, s / 2
        clock_r = s * 0.27
        pen = QPen(QColor("#FFFFFF"))
        pen.setWidthF(max(1.2, s * 0.075))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), clock_r, clock_r)

        # 指针
        painter.drawLine(QPointF(cx, cy), QPointF(cx, cy - clock_r * 0.56))
        painter.drawLine(QPointF(cx, cy), QPointF(cx + clock_r * 0.44, cy + clock_r * 0.16))

        # 右上角琥珀色提醒点
        dot_r = s * 0.095
        painter.setPen(QPen(QColor("#2563EB"), max(1.0, s * 0.035)))
        painter.setBrush(QColor("#F59E0B"))
        painter.drawEllipse(QPointF(s * 0.77, s * 0.23), dot_r, dot_r)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def create_tray_template_icon() -> QIcon:
    """单色托盘模板图标（macOS 菜单栏会自动适配浅色 / 深色菜单栏）。"""
    icon = QIcon()
    for px in (16, 18, 20, 22, 24, 28, 32, 36, 40, 44, 64):
        pixmap = theme.icon_pixmap("tray", size=px, color="#000000", scale=1)
        if not pixmap.isNull():
            icon.addPixmap(pixmap)
    try:
        icon.setIsMask(True)
    except Exception:  # noqa: BLE001
        pass
    return icon


def _tray_display_icon() -> QIcon:
    """托盘 / 菜单栏默认图标：macOS 使用单色模板，其他平台使用彩色应用图标。"""
    if sys.platform == "darwin":
        template = create_tray_template_icon()
        if not template.isNull():
            return template
    return create_app_icon(64)


def create_badge_icon(count: int) -> QIcon:
    """带未处理数量角标的托盘图标；count<=0 时返回普通图标。"""
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = 0
    if count <= 0:
        return _tray_display_icon()
    text = "99+" if count > 99 else str(count)
    icon = QIcon()
    for px in (16, 22, 32, 44, 64):
        base = create_app_icon(px).pixmap(px, px)
        painter = QPainter(base)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            height = px * 0.46
            width = px * (0.52 if len(text) == 1 else 0.78)
            x = px - width - px * 0.02
            y = px * 0.02
            painter.setPen(QPen(QColor("#FFFFFF"), max(1.0, px * 0.055)))
            painter.setBrush(QColor("#DC2626"))
            painter.drawRoundedRect(QRectF(x, y, width, height), height / 2, height / 2)
            if px >= 22:
                font = QFont()
                font.setBold(True)
                font.setPixelSize(max(8, int(px * 0.36)))
                painter.setFont(font)
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(QRectF(x, y, width, height), Qt.AlignmentFlag.AlignCenter, text)
        finally:
            painter.end()
        icon.addPixmap(base)
    return icon


def create_bell_pixmap(size: int = 48, color: str | None = None) -> QPixmap:
    """设置页/提示区使用的小铃铛图标。"""
    color = color or theme.current_tokens()["accent"]
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = float(size)
    pen = QPen(QColor(color))
    pen.setWidthF(max(1.6, s * 0.075))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(s * 0.28, s * 0.68)
    path.lineTo(s * 0.72, s * 0.68)
    path.cubicTo(s * 0.66, s * 0.62, s * 0.66, s * 0.52, s * 0.66, s * 0.44)
    path.cubicTo(s * 0.66, s * 0.26, s * 0.58, s * 0.20, s * 0.50, s * 0.20)
    path.cubicTo(s * 0.42, s * 0.20, s * 0.34, s * 0.26, s * 0.34, s * 0.44)
    path.cubicTo(s * 0.34, s * 0.52, s * 0.34, s * 0.62, s * 0.28, s * 0.68)
    painter.drawPath(path)
    painter.drawLine(QPointF(s * 0.50, s * 0.14), QPointF(s * 0.50, s * 0.20))
    painter.drawArc(QRectF(s * 0.42, s * 0.68, s * 0.16, s * 0.14), 180 * 16, 180 * 16)
    painter.end()
    return pixmap


def create_dot_icon(color: str, size: int = 12) -> QIcon:
    """菜单项前的小圆点状态图标。"""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QRectF(size * 0.16, size * 0.16, size * 0.68, size * 0.68))
    painter.end()
    return QIcon(pixmap)


# ---------------------------------------------------------------------------
# 托盘预览数据格式化（纯函数，便于自检）
# ---------------------------------------------------------------------------
def _shorten(text: Any, max_len: int) -> str:
    value = " ".join(str(text or "").split())
    if len(value) <= max_len:
        return value
    return value[: max_len - 1] + "…"


def preview_summary_text(stats: dict[str, Any] | None) -> str:
    stats = stats or {}
    return (
        f"逾期 {int(stats.get('overdue', 0) or 0)} 条 · "
        f"今日 {int(stats.get('today', 0) or 0)} 条 · "
        f"7日内 {int(stats.get('week', 0) or 0)} 条"
    )


def preview_item_text(item: dict[str, Any]) -> str:
    """单条待办预览文本：案件简称 · 事项　截止日期 · 剩余/逾期天数。"""
    case = _shorten(item.get("case_name"), 12) or "未命名案件"
    title = _shorten(item.get("title"), 16) or "未命名事项"
    due = str(item.get("due_date") or "")
    urgency = item.get("urgency") or {}
    label = str(urgency.get("label") or "")
    if not label:
        days = item.get("days_left")
        if isinstance(days, int):
            if days < 0:
                label = f"已逾期 {abs(days)} 天"
            elif days == 0:
                label = "今天截止"
            else:
                label = f"剩余 {days} 天"
    return f"{case} · {title}　截止 {due} · {label}"


def build_tray_preview_model(
    preview: dict[str, Any] | None, limit: int = PREVIEW_LIMIT
) -> dict[str, Any]:
    """将 db.preview_reminders 的结果转为托盘菜单可直接渲染的模型。"""
    preview = preview or {}
    stats = preview.get("stats") or {}
    raw_items = list(preview.get("items") or [])
    items = raw_items[: max(0, int(limit))]
    try:
        total = int(preview.get("total", len(raw_items)) or 0)
    except (TypeError, ValueError):
        total = len(raw_items)
    total = max(total, len(raw_items))
    model: dict[str, Any] = {
        "header": preview_summary_text(stats),
        "empty_text": "暂无待办提醒，点击下方「导入新材料」开始",
        "rows": [],
        "more_text": "",
    }
    for item in items:
        urgency = item.get("urgency") or {}
        key = str(urgency.get("key") or "later")
        color = (URGENCY_STYLES.get(key) or URGENCY_STYLES["later"])["solid"]
        try:
            rid = int(item.get("id") or 0)
        except (TypeError, ValueError):
            rid = 0
        model["rows"].append(
            {
                "id": rid,
                "text": preview_item_text(item),
                "color": color,
                "tooltip": (
                    f"{item.get('case_name', '')} · {item.get('title', '')}\n"
                    f"截止 {item.get('due_date', '')}（{urgency.get('label', '')}）"
                ),
            }
        )
    remaining = total - len(model["rows"])
    if remaining > 0:
        model["more_text"] = f"…还有 {remaining} 条待办，打开主界面查看全部"
    return model


class TrayIcon(QSystemTrayIcon):
    """托盘/菜单栏图标：点击弹出待办预览菜单，双击打开主界面。"""

    show_requested = Signal()
    check_requested = Signal()
    quit_requested = Signal()
    import_requested = Signal()
    reminder_selected = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(_tray_display_icon(), parent)
        self._base_icon = _tray_display_icon()
        self._preview: dict[str, Any] = {}
        self.setToolTip(f"{APP_DISPLAY_NAME} · 后台运行中")
        self._menu = QMenu()
        self._menu.setObjectName("trayPreviewMenu")
        self.apply_theme()
        self._menu.aboutToShow.connect(self._rebuild_menu)
        try:
            theme.bus.changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001
            pass
        self.action_open = QAction("打开主界面", self)
        self.action_import = QAction("导入新材料", self)
        self.action_check = QAction("立即检查提醒", self)
        self.action_quit = QAction("退出程序", self)
        self.action_open.triggered.connect(self.show_requested.emit)
        self.action_import.triggered.connect(self.import_requested.emit)
        self.action_check.triggered.connect(self.check_requested.emit)
        self.action_quit.triggered.connect(self.quit_requested.emit)
        self.setContextMenu(self._menu)
        self.activated.connect(self._on_activated)
        self._rebuild_menu()
        self._apply_preview_visuals()

    # ------------------------------------------------------------------
    def apply_theme(self, theme_name: str | None = None) -> None:
        """按当前主题刷新托盘预览菜单样式与图标。"""
        try:
            self._base_icon = _tray_display_icon()
            self._menu.setStyleSheet(theme.build_tray_menu_qss(theme_name))
        except Exception:  # noqa: BLE001
            logger.exception("刷新托盘主题样式失败")

    def _on_theme_changed(self, theme_name: str) -> None:
        try:
            self.apply_theme(theme_name)
            self._apply_preview_visuals()
        except RuntimeError:
            pass  # 托盘对象已销毁
        except Exception:  # noqa: BLE001
            logger.exception("托盘响应主题切换失败")

    def set_preview(self, preview: dict[str, Any] | None) -> None:
        """更新待办预览数据、Tooltip 与角标数字。"""
        self._preview = dict(preview or {})
        self._apply_preview_visuals()
        self._rebuild_menu()

    def _stats(self) -> dict[str, Any]:
        stats = (self._preview or {}).get("stats")
        return stats if isinstance(stats, dict) else {}

    def badge_count(self) -> int:
        stats = self._stats()
        return int(stats.get("overdue", 0) or 0) + int(stats.get("today", 0) or 0)

    def _apply_preview_visuals(self) -> None:
        stats = self._stats()
        overdue = int(stats.get("overdue", 0) or 0)
        today = int(stats.get("today", 0) or 0)
        pending = int(stats.get("pending", len((self._preview or {}).get("items") or [])) or 0)
        if pending <= 0:
            tooltip = f"{APP_DISPLAY_NAME} · 暂无待办"
        else:
            tooltip = f"{APP_DISPLAY_NAME} · 逾期 {overdue} 条 · 今日 {today} 条 · 待办 {pending} 条"
        self.setToolTip(tooltip)
        badge = self.badge_count()
        try:
            self.setIcon(create_badge_icon(badge) if badge > 0 else self._base_icon)
        except Exception:  # noqa: BLE001 - 图标角标失败不能影响托盘
            pass
        # macOS Dock 角标；Windows/其他平台无此 API 时静默降级
        try:
            app = QApplication.instance()
            if app is not None and hasattr(app, "setBadgeNumber"):
                app.setBadgeNumber(int(badge) if badge > 0 else 0)
        except Exception:  # noqa: BLE001
            pass

    def _rebuild_menu(self) -> None:
        menu = self._menu
        if menu is None:
            return
        menu.clear()
        model = build_tray_preview_model(self._preview, PREVIEW_LIMIT)

        header = QAction(model["header"], menu)
        header.setEnabled(False)
        font = header.font()
        font.setBold(True)
        header.setFont(font)
        menu.addAction(header)
        menu.addSeparator()

        if model["rows"]:
            for row in model["rows"]:
                act = QAction(create_dot_icon(row["color"]), row["text"], menu)
                act.setToolTip(row["tooltip"])
                rid = int(row["id"])
                act.triggered.connect(lambda _checked=False, r=rid: self.reminder_selected.emit(r))
                menu.addAction(act)
            if model["more_text"]:
                more = QAction(model["more_text"], menu)
                more.setEnabled(False)
                menu.addAction(more)
        else:
            empty = QAction(model["empty_text"], menu)
            empty.setEnabled(False)
            menu.addAction(empty)

        menu.addSeparator()
        self.action_open = QAction("打开主界面", menu)
        self.action_open.triggered.connect(self.show_requested.emit)
        self.action_import = QAction("导入新材料", menu)
        self.action_import.triggered.connect(self.import_requested.emit)
        self.action_quit = QAction("退出程序", menu)
        self.action_quit.triggered.connect(self.quit_requested.emit)
        menu.addAction(self.action_open)
        menu.addAction(self.action_import)
        menu.addSeparator()
        menu.addAction(self.action_quit)

    def menu_model(self) -> dict[str, Any]:
        """返回当前预览模型（供测试与调试）。"""
        return build_tray_preview_model(self._preview, PREVIEW_LIMIT)

    def popup_preview(self) -> None:
        """在鼠标位置弹出待办预览菜单。"""
        try:
            self._rebuild_menu()
            self._menu.popup(QCursor.pos())
        except Exception:  # noqa: BLE001
            pass

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.popup_preview()
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_requested.emit()
        elif reason == QSystemTrayIcon.ActivationReason.MiddleClick:
            self.check_requested.emit()

    def show_hint(self, title: str, message: str, msecs: int = 5000) -> None:
        try:
            self.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, msecs)
        except Exception:  # noqa: BLE001
            pass
