"""Tab 3「设置与规则」：启动与提醒、数据备份恢复、大模型配置与规则库管理。

由 ``ui/main_window.py`` 以 Mixin 方式组合进主窗口（所有 ``self.xxx`` 属性仍挂在 MainWindow 上）。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

import config
import db
import extractor
import mailer
import rules as rules_module
from config import APP_DISPLAY_NAME, APP_VERSION, backups_dir, get_data_dir
from rules import (
    RuleError,
    UNIT_LABELS,
    load_rules,
    rule_offset_label,
    rule_summary,
)
from ui import theme
from ui.alert_popup import play_alert_sound
from ui.email_log_dialog import EmailLogDialog

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 规则编辑对话框
# ---------------------------------------------------------------------------
class RuleEditDialog(QDialog):
    def __init__(self, parent: QWidget | None, rule: dict[str, Any] | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ruleDialog")
        self.setWindowTitle("新增规则" if rule is None else "编辑规则")
        self.setModal(True)
        self.setMinimumWidth(560)
        self._original = rule

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)

        title = QLabel("新增法定期限规则" if rule is None else "编辑法定期限规则")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        subtitle = QLabel("规则仅用于计算建议截止日；所有推演结果都会标注「建议值，需人工确认」。")
        subtitle.setObjectName("dialogSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(11)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        def lbl(text: str) -> QLabel:
            label = QLabel(text)
            label.setObjectName("fieldLabel")
            return label

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("如：行政处罚听证申请期限届满")
        form.addRow(lbl("规则名称"), self.name_edit)

        offset_row = QHBoxLayout()
        offset_row.setSpacing(8)
        self.offset_spin = QSpinBox()
        self.offset_spin.setRange(0, 1000)
        self.offset_spin.setValue(15)
        self.offset_spin.setSuffix(" ")
        self.offset_unit = QComboBox()
        for unit, text in UNIT_LABELS.items():
            self.offset_unit.addItem(text, unit)
        offset_row.addWidget(self.offset_spin, 1)
        offset_row.addWidget(self.offset_unit, 1)
        form.addRow(lbl("期限计算"), offset_row)

        foreign_row = QHBoxLayout()
        foreign_row.setSpacing(8)
        self.foreign_check = QCheckBox("提供涉外可选期限：基准日 +")
        self.foreign_spin = QSpinBox()
        self.foreign_spin.setRange(1, 1000)
        self.foreign_spin.setValue(30)
        self.foreign_unit = QComboBox()
        for unit, text in UNIT_LABELS.items():
            self.foreign_unit.addItem(text, unit)
        foreign_row.addWidget(self.foreign_check)
        foreign_row.addWidget(self.foreign_spin)
        foreign_row.addWidget(self.foreign_unit)
        foreign_row.addStretch(1)
        form.addRow(lbl("涉外宽展期"), foreign_row)

        self.remind_edit = QLineEdit()
        self.remind_edit.setPlaceholderText("例如：7,3,1,0（0 表示当天，留空表示无默认提醒）")
        form.addRow(lbl("默认提前提醒"), self.remind_edit)
        remind_hint = QLabel("多个天数用英文或中文逗号分隔，范围 0–3650；0 表示截止日当天。")
        remind_hint.setObjectName("fieldHint")
        remind_hint.setWordWrap(True)
        form.addRow("", remind_hint)

        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText("可选：规则说明、适用条件或法律依据摘要")
        form.addRow(lbl("规则说明"), self.desc_edit)
        layout.addLayout(form)

        self.error_label = QLabel("")
        self.error_label.setObjectName("formError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.setObjectName("secondaryButton")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save = QPushButton("保存规则")
        btn_save.setObjectName("primaryButton")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self._on_save)
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_save)
        layout.addLayout(buttons)

        if rule:
            self.name_edit.setText(str(rule.get("name") or ""))
            self.offset_spin.setValue(int(rule.get("offset_value", 0)))
            idx = self.offset_unit.findData(str(rule.get("offset_unit", "days")))
            self.offset_unit.setCurrentIndex(max(0, idx))
            self.foreign_check.setChecked(bool(rule.get("foreign_optional")))
            self.foreign_spin.setValue(int(rule.get("foreign_offset_value", 30)))
            fidx = self.foreign_unit.findData(str(rule.get("foreign_offset_unit", "days")))
            self.foreign_unit.setCurrentIndex(max(0, fidx))
            self.remind_edit.setText(",".join(str(d) for d in rule.get("default_remind_days", [])))
            self.desc_edit.setText(str(rule.get("description") or ""))
        else:
            self.remind_edit.setText("7,3,1,0")
        self._update_foreign_enabled()
        self.foreign_check.toggled.connect(self._update_foreign_enabled)
        self.name_edit.setFocus()

    def _update_foreign_enabled(self, _checked: bool = False) -> None:
        enabled = self.foreign_check.isChecked()
        self.foreign_spin.setEnabled(enabled)
        self.foreign_unit.setEnabled(enabled)

    def _on_save(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            self._show_error("请填写规则名称")
            return
        raw_days = self.remind_edit.text().replace("，", ",").replace(" ", ",")
        days: list[int] = []
        for part in raw_days.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                value = int(part)
            except ValueError:
                self._show_error(f"提前提醒天数格式不正确：{part!r}")
                return
            if value < 0 or value > 3650:
                self._show_error("提前提醒天数需在 0–3650 之间")
                return
            if value not in days:
                days.append(value)
        self.accept()

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()

    def rule_data(self) -> dict[str, Any]:
        raw_days = self.remind_edit.text().replace("，", ",").replace(" ", ",")
        days: list[int] = []
        for part in raw_days.split(","):
            part = part.strip()
            if part:
                try:
                    value = int(part)
                except ValueError:
                    continue
                if 0 <= value <= 3650 and value not in days:
                    days.append(value)
        data: dict[str, Any] = {
            "name": self.name_edit.text().strip(),
            "offset_value": int(self.offset_spin.value()),
            "offset_unit": str(self.offset_unit.currentData()),
            "foreign_optional": bool(self.foreign_check.isChecked()),
            "foreign_offset_value": int(self.foreign_spin.value()),
            "foreign_offset_unit": str(self.foreign_unit.currentData()),
            "default_remind_days": sorted(days, reverse=True),
            "description": self.desc_edit.text().strip(),
        }
        if self._original and self._original.get("id"):
            data["id"] = self._original["id"]
        return data


# ---------------------------------------------------------------------------
# 后台线程桥接（测试大模型连接）
# ---------------------------------------------------------------------------
class _ConnectionBridge(QObject):
    done = Signal(bool, str)


class _MailTestBridge(QObject):
    """后台线程桥接：发送测试邮件完成后回到主线程更新界面。"""

    done = Signal(bool, str)


def _display_path(path: Any) -> str:
    """把主目录下的路径缩写为 ~/...，便于在设置页阅读。"""
    try:
        resolved = Path(path).expanduser().resolve()
        home = Path.home().resolve()
        return "~/" + resolved.relative_to(home).as_posix()
    except Exception:
        return str(path)


EMAIL_GUIDE_TITLE = "邮件提醒使用教程"
EMAIL_GUIDE_SECTIONS = (
    "一、功能说明",
    "二、如何开启 SMTP 授权并填写",
    "三、断网或发送失败时的处理",
)


def build_email_guide_html() -> str:
    """构造「使用教程」只读弹窗的三部分文案（浅色 / 深色主题均随主题 QSS 自适应）。"""
    return f"""
<html>
<body>
<h2>{EMAIL_GUIDE_SECTIONS[0]}</h2>
<ul>
<li>到达提醒时间点时，桌面强置顶弹窗与提示音照常触发；同时后台线程会向您填写的 QQ / 163 邮箱发送一封提醒邮件，作为手机端兜底。</li>
<li>默认开启脱敏摘要模式：邮件只包含案件名称、事项标题、截止日期、剩余 / 逾期天数和「{mailer.SUMMARY_DISCLAIMER}」提示，不含原文摘录与敏感备注；仅当您主动关闭摘要开关时，才会附带原文与备注。</li>
<li>同一提醒节点仅发送一次邮件：点击「延后 1 小时 / 延后 1 天」或电脑重启后补检，都不会重复发送，不会重复轰炸。</li>
<li>SMTP 授权码仅保存在本机 config.json（密码框默认遮蔽）；导出 .zip 备份时会与 API Key 一并排除，不随备份泄露。</li>
</ul>

<h2>{EMAIL_GUIDE_SECTIONS[1]}</h2>
<h3>QQ 邮箱</h3>
<ol>
<li>登录网页版 QQ 邮箱，进入「设置」→「账户」。</li>
<li>找到「POP3/IMAP/SMTP/Exchange/CardDAV/CalDAV 服务」，开启「IMAP/SMTP 服务」。</li>
<li>按提示发送短信完成验证，生成 <b>16 位授权码</b>。</li>
<li>回到本软件：邮箱类型选择「QQ 邮箱」，填入完整邮箱地址（如 name@qq.com）与该授权码。<b>注意：授权码不是 QQ 登录密码。</b></li>
</ol>
<h3>163 邮箱</h3>
<ol>
<li>登录网页版 163 邮箱，进入「设置」→「POP3/SMTP/IMAP」。</li>
<li>开启「IMAP/SMTP 服务」。</li>
<li>按提示完成短信验证，并新增<b>授权密码</b>。</li>
<li>回到本软件：邮箱类型选择「163 邮箱」，填入完整邮箱地址（如 name@163.com）与该授权密码。<b>注意：授权密码不是邮箱登录密码。</b></li>
</ol>
<p>填写完成后点击「发送测试邮件」，收到测试信即表示配置成功。</p>

<h2>{EMAIL_GUIDE_SECTIONS[2]}</h2>
<ul>
<li><b>不影响本地提醒：</b>断网、公司内网限制或授权码失效时，桌面强置顶弹窗与提示音仍会准时弹出，绝不会漏提醒或卡死软件。</li>
<li><b>错误记录与排查：</b>本次发送失败会在设置页状态提示及 ~/CaseDeadlineReminder/app.log 中记录脱敏原因（不会写入授权码）；若提示认证失败，请核对是否误填了登录密码，或授权码是否已过期，必要时在邮箱网页版重新生成。</li>
<li><b>网络恢复说明：</b>软件不会在断网时反复弹窗报错。当前版本不提供联网自动补发队列，发送失败的节点不会自动重发；联网后可点击「发送测试邮件」确认通道恢复，之后新到期的提醒会正常发送。</li>
</ul>
</body>
</html>
"""


class EmailGuideDialog(QDialog):
    """「邮件提醒使用教程」只读帮助弹窗（适配浅色 / 深色主题）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("emailGuideDialog")
        self.setWindowTitle(EMAIL_GUIDE_TITLE)
        self.setModal(True)
        self.resize(760, 680)
        self.setMinimumSize(580, 480)
        self.setStyleSheet(theme.build_main_qss(theme.current_theme()))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 18)
        outer.setSpacing(10)

        title = QLabel(EMAIL_GUIDE_TITLE, self)
        title.setObjectName("dialogTitle")
        outer.addWidget(title)

        subtitle = QLabel(
            "仅支持 QQ 邮箱与 163 邮箱（smtp.qq.com:465 / smtp.163.com:465，SSL/TLS），"
            "默认自发自收，只需填写邮箱地址与网页版生成的 SMTP 授权码。",
            self,
        )
        subtitle.setObjectName("dialogSubtitle")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)

        box = QFrame(self)
        box.setObjectName("emailGuideBox")
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(16, 14, 16, 14)
        box_layout.setSpacing(0)
        self.text_browser = QTextBrowser(box)
        self.text_browser.setObjectName("emailGuideText")
        self.text_browser.setFrameShape(QFrame.Shape.NoFrame)
        self.text_browser.setOpenExternalLinks(False)
        self.text_browser.setReadOnly(True)
        self.text_browser.setMinimumHeight(300)
        self.guide_html = build_email_guide_html()
        self.text_browser.setHtml(self.guide_html)
        box_layout.addWidget(self.text_browser)
        outer.addWidget(box, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.btn_close_guide = QPushButton("我知道了", self)
        self.btn_close_guide.setObjectName("primaryButton")
        self.btn_close_guide.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close_guide.clicked.connect(self.close)
        footer.addWidget(self.btn_close_guide)
        outer.addLayout(footer)


class SettingsTabMixin:
    """Tab 3「设置与规则」的主窗口方法（组合进 MainWindow）。"""

    def _build_settings_tab(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("transparentPane")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 8, 24, 18)
        layout.setSpacing(14)

        # ---- 顶部：外观主题（浅色 / 深色 / 跟随系统）----
        appearance_card = QFrame()
        appearance_card.setObjectName("settingsCard")
        ac = QVBoxLayout(appearance_card)
        ac.setContentsMargins(20, 16, 20, 18)
        ac.setSpacing(10)
        ac.addWidget(
            self._card_title(
                "外观主题",
                "切换后主窗口、提醒看板、强置顶弹窗与托盘菜单即时生效，无需重启程序。",
            )
        )
        theme_row = QHBoxLayout()
        theme_row.setSpacing(12)
        theme_label = QLabel("主题模式")
        theme_label.setObjectName("fieldLabel")
        theme_row.addWidget(theme_label)
        self.theme_segment = QFrame()
        self.theme_segment.setObjectName("themeSegment")
        seg_layout = QHBoxLayout(self.theme_segment)
        seg_layout.setContentsMargins(3, 3, 3, 3)
        seg_layout.setSpacing(2)
        self.theme_group = QButtonGroup(self)
        self.theme_group.setExclusive(True)
        self.theme_buttons: dict[str, QPushButton] = {}
        for mode in theme.THEME_MODES:
            btn = QPushButton(theme.THEME_LABELS[mode])
            btn.setObjectName("themeSegmentBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _checked=False, m=mode: self._on_theme_selected(m))
            self.theme_group.addButton(btn)
            self.theme_buttons[mode] = btn
            seg_layout.addWidget(btn)
        theme_row.addWidget(self.theme_segment)
        self.theme_status_label = QLabel("")
        self.theme_status_label.setObjectName("fieldHint")
        theme_row.addWidget(self.theme_status_label)
        theme_row.addStretch(1)
        ac.addLayout(theme_row)
        layout.addWidget(appearance_card)

        # ---- 第一行：启动与提醒 + 数据与备份 ----
        top_grid = QGridLayout()
        top_grid.setHorizontalSpacing(14)
        top_grid.setVerticalSpacing(14)

        startup_card = QFrame()
        startup_card.setObjectName("settingsCard")
        sc = QVBoxLayout(startup_card)
        sc.setContentsMargins(20, 16, 20, 18)
        sc.setSpacing(9)
        sc.addWidget(self._card_title("启动与提醒", "关闭主窗口后仍在托盘后台运行，到期强置顶弹窗提醒。"))
        self.autostart_check = QCheckBox("开机自动启动（后台静默运行）")
        self.autostart_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.autostart_check.toggled.connect(self._on_autostart_toggled)
        sc.addWidget(self.autostart_check)
        self.autostart_status_label = QLabel("")
        self.autostart_status_label.setObjectName("inlineStatus")
        self.autostart_status_label.setWordWrap(True)
        sc.addWidget(self.autostart_status_label)
        notif_row = QHBoxLayout()
        notif_row.setSpacing(8)
        self.notif_perm_label = QLabel("")
        self.notif_perm_label.setObjectName("inlineStatus")
        self.notif_perm_label.setWordWrap(True)
        notif_row.addWidget(self.notif_perm_label, 1)
        self.btn_notif_settings = QPushButton("打开系统通知设置")
        self.btn_notif_settings.setObjectName("secondaryButton")
        self.btn_notif_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_notif_settings.setToolTip("打开系统通知设置页，确认允许「案件期限提醒」发送通知")
        self.btn_notif_settings.clicked.connect(self._open_notification_settings)
        notif_row.addWidget(self.btn_notif_settings, 0, Qt.AlignmentFlag.AlignTop)
        sc.addLayout(notif_row)
        sound_row = QHBoxLayout()
        sound_row.setSpacing(10)
        self.sound_check = QCheckBox("到期提示音")
        self.sound_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sound_check.toggled.connect(self._on_sound_toggled)
        sound_row.addWidget(self.sound_check)
        self.btn_preview_sound = QPushButton("试听提示音")
        self.btn_preview_sound.setObjectName("secondaryButton")
        self.btn_preview_sound.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_preview_sound.clicked.connect(self._preview_sound)
        sound_row.addWidget(self.btn_preview_sound)
        sound_row.addStretch(1)
        sc.addLayout(sound_row)
        sound_hint = QLabel("使用系统提示音；若系统处于静音或勿扰模式，可能听不到声音，但弹窗仍会置顶显示。")
        sound_hint.setObjectName("fieldHint")
        sound_hint.setWordWrap(True)
        sc.addWidget(sound_hint)
        sc.addStretch(1)

        data_card = QFrame()
        data_card.setObjectName("settingsCard")
        dc = QVBoxLayout(data_card)
        dc.setContentsMargins(20, 16, 20, 18)
        dc.setSpacing(9)
        dc.addWidget(self._card_title("数据与备份", "数据固定保存在用户目录，替换程序文件不会丢失历史数据。"))
        self.data_path_label = QLabel("")
        self.data_path_label.setObjectName("settingsPath")
        self.data_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.data_path_label.setWordWrap(True)
        dc.addWidget(self.data_path_label)
        self.backup_info_label = QLabel("尚未在本机执行过备份")
        self.backup_info_label.setObjectName("fieldHint")
        self.backup_info_label.setWordWrap(True)
        dc.addWidget(self.backup_info_label)
        self.backup_include_config = QCheckBox("同时备份脱敏后的 config.json（不含 API Key 与 SMTP 授权码）")
        self.backup_include_config.setCursor(Qt.CursorShape.PointingHandCursor)
        self.backup_include_config.setChecked(False)
        self.backup_include_config.setToolTip(
            "默认不包含配置文件；勾选后写入快照的 config.json 已清空 API Key 与 SMTP 授权码，可安全迁移"
        )
        dc.addWidget(self.backup_include_config)
        self.backup_safe_hint = QLabel(
            "备份文件不含 API Key，可安全迁移；同样不含 SMTP 授权码"
        )
        self.backup_safe_hint.setObjectName("fieldHint")
        self.backup_safe_hint.setWordWrap(True)
        dc.addWidget(self.backup_safe_hint)
        data_buttons = QHBoxLayout()
        data_buttons.setSpacing(8)
        btn_open_dir = QPushButton("打开数据目录")
        btn_open_dir.setObjectName("secondaryButton")
        btn_open_dir.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open_dir.clicked.connect(self._open_data_dir)
        btn_backup = QPushButton("一键备份快照 (.zip)")
        btn_backup.setObjectName("secondaryButton")
        btn_backup.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_backup.setToolTip("导出单个 .zip 快照：data.db + rules.json（可选脱敏 config.json，不含 API Key 与 SMTP 授权码）")
        btn_backup.clicked.connect(self._backup_now)
        btn_restore = QPushButton("从备份恢复")
        btn_restore.setObjectName("secondaryButton")
        btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_restore.setToolTip("支持新版 .zip 快照与旧版单文件 .db 备份；恢复前自动创建回滚备份")
        btn_restore.clicked.connect(self._restore_now)
        data_buttons.addWidget(btn_open_dir)
        data_buttons.addWidget(btn_backup)
        data_buttons.addWidget(btn_restore)
        data_buttons.addStretch(1)
        dc.addLayout(data_buttons)
        dc.addStretch(1)

        top_grid.addWidget(startup_card, 0, 0)
        top_grid.addWidget(data_card, 0, 1)
        top_grid.setColumnStretch(0, 1)
        top_grid.setColumnStretch(1, 1)
        layout.addLayout(top_grid)

        # ---- 大模型 API ----
        llm_card = QFrame()
        llm_card.setObjectName("settingsCard")
        lc = QVBoxLayout(llm_card)
        lc.setContentsMargins(20, 16, 20, 18)
        lc.setSpacing(10)
        lc.addWidget(
            self._card_title(
                "大模型 API 增强（可选）",
                "兼容 OpenAI 格式（DeepSeek、内网转发端点等）。仅发送提取出的纯文本；超时 15 秒；未配置、断网或解析失败时自动无感降级为本地规则。",
            )
        )
        self.llm_enable_check = QCheckBox("启用大模型增强提取（失败自动降级本地规则）")
        self.llm_enable_check.setCursor(Qt.CursorShape.PointingHandCursor)
        lc.addWidget(self.llm_enable_check)

        llm_grid = QGridLayout()
        llm_grid.setHorizontalSpacing(12)
        llm_grid.setVerticalSpacing(9)
        llm_grid.setColumnStretch(1, 1)
        llm_grid.setColumnStretch(3, 1)

        def llm_label(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setObjectName("fieldLabel")
            return lbl

        self.llm_base_url = QLineEdit()
        self.llm_base_url.setPlaceholderText("https://api.deepseek.com/v1")
        self.llm_base_url.setClearButtonEnabled(True)
        llm_grid.addWidget(llm_label("Base URL"), 0, 0)
        llm_grid.addWidget(self.llm_base_url, 0, 1, 1, 3)

        self.llm_api_key = QLineEdit()
        self.llm_api_key.setPlaceholderText("sk-...")
        self.llm_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        llm_grid.addWidget(llm_label("API Key"), 1, 0)
        llm_grid.addWidget(self.llm_api_key, 1, 1)
        self.llm_show_key = QCheckBox("显示 API Key")
        self.llm_show_key.setCursor(Qt.CursorShape.PointingHandCursor)
        self.llm_show_key.toggled.connect(
            lambda checked: self.llm_api_key.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        llm_grid.addWidget(self.llm_show_key, 1, 2)

        self.llm_model = QLineEdit()
        self.llm_model.setPlaceholderText("deepseek-chat")
        self.llm_model.setClearButtonEnabled(True)
        llm_grid.addWidget(llm_label("Model"), 2, 0)
        llm_grid.addWidget(self.llm_model, 2, 1, 1, 3)
        lc.addLayout(llm_grid)

        llm_buttons = QHBoxLayout()
        llm_buttons.setSpacing(8)
        self.btn_save_llm = QPushButton("保存 API 配置")
        self.btn_save_llm.setObjectName("primaryButton")
        self.btn_save_llm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_llm.clicked.connect(self._save_llm_config)
        self.btn_test_llm = QPushButton("测试连接")
        self.btn_test_llm.setObjectName("secondaryButton")
        self.btn_test_llm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_test_llm.clicked.connect(self._test_llm_connection)
        llm_buttons.addWidget(self.btn_save_llm)
        llm_buttons.addWidget(self.btn_test_llm)
        llm_buttons.addStretch(1)
        lc.addLayout(llm_buttons)
        self.llm_status_label = QLabel("未测试。API Key 仅保存在本机数据目录的 config.json 中，不会上传到其他服务。")
        self.llm_status_label.setObjectName("inlineStatus")
        self.llm_status_label.setWordWrap(True)
        lc.addWidget(self.llm_status_label)
        layout.addWidget(llm_card)

        # ---- 邮件提醒（可选）----
        email_card = QFrame()
        email_card.setObjectName("settingsCard")
        ec = QVBoxLayout(email_card)
        ec.setContentsMargins(20, 16, 20, 18)
        ec.setSpacing(10)
        email_header = QHBoxLayout()
        email_header.setSpacing(10)
        email_header.addWidget(
            self._card_title(
                "邮件提醒（可选）",
                "仅支持 QQ 邮箱与 163 邮箱（默认自发自收）：到达提醒时间点先立即弹出本地强置顶弹窗与提示音，"
                "再在后台线程发送提醒邮件；断网、超时或授权码错误都不会阻塞弹窗与后台监控。",
            ),
            1,
        )
        self.btn_email_logs = QPushButton("发送记录")
        self.btn_email_logs.setObjectName("secondaryButton")
        self.btn_email_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_email_logs.setToolTip("查看所有已发送 / 未发送失败 / 已跳过的邮件发送痕迹，支持筛选、重试与导出 CSV")
        self.btn_email_logs.clicked.connect(self._open_email_logs)
        email_header.addWidget(self.btn_email_logs, 0, Qt.AlignmentFlag.AlignTop)
        self.btn_email_guide = QPushButton("使用教程")
        self.btn_email_guide.setObjectName("secondaryButton")
        self.btn_email_guide.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_email_guide.setToolTip("查看 QQ / 163 邮箱开启 SMTP 授权码、填写步骤与失败处理说明")
        self.btn_email_guide.clicked.connect(self._open_email_guide)
        email_header.addWidget(self.btn_email_guide, 0, Qt.AlignmentFlag.AlignTop)
        ec.addLayout(email_header)

        self.email_enable_check = QCheckBox("弹窗提醒时同步发送邮件")
        self.email_enable_check.setCursor(Qt.CursorShape.PointingHandCursor)
        ec.addWidget(self.email_enable_check)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(10)
        preset_label = QLabel("邮箱类型")
        preset_label.setObjectName("fieldLabel")
        preset_row.addWidget(preset_label)
        preset_frame = QFrame()
        preset_frame.setObjectName("themeSegment")
        preset_layout = QHBoxLayout(preset_frame)
        preset_layout.setContentsMargins(3, 3, 3, 3)
        preset_layout.setSpacing(2)
        self.email_preset_group = QButtonGroup(self)
        self.email_preset_group.setExclusive(True)
        self.email_preset_buttons: dict[str, QPushButton] = {}
        for preset_key in mailer.EMAIL_PRESET_ORDER:
            preset = mailer.MAIL_PRESETS[preset_key]
            preset_btn = QPushButton(str(preset["label"]))
            preset_btn.setObjectName("themeSegmentBtn")
            preset_btn.setCheckable(True)
            preset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            preset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            preset_btn.clicked.connect(
                lambda _checked=False, k=preset_key: self._on_email_preset_clicked(k)
            )
            self.email_preset_group.addButton(preset_btn)
            self.email_preset_buttons[preset_key] = preset_btn
            preset_layout.addWidget(preset_btn)
        preset_row.addWidget(preset_frame)
        preset_row.addStretch(1)
        ec.addLayout(preset_row)

        self.email_channel_hint = QLabel("")
        self.email_channel_hint.setObjectName("fieldHint")
        self.email_channel_hint.setWordWrap(True)
        ec.addWidget(self.email_channel_hint)

        email_grid = QGridLayout()
        email_grid.setHorizontalSpacing(12)
        email_grid.setVerticalSpacing(9)
        email_grid.setColumnStretch(1, 1)

        def email_label(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setObjectName("fieldLabel")
            return lbl

        self.email_sender_edit = QLineEdit()
        self.email_sender_edit.setPlaceholderText("name@qq.com / name@163.com")
        self.email_sender_edit.setClearButtonEnabled(True)
        email_grid.addWidget(email_label("邮箱地址"), 0, 0)
        email_grid.addWidget(self.email_sender_edit, 0, 1)

        self.email_password_edit = QLineEdit()
        self.email_password_edit.setPlaceholderText("请填写网页版生成的授权码，非登录密码")
        self.email_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.email_password_edit.setToolTip(
            "网页版邮箱生成的 SMTP 授权码 / 授权密码（非登录密码），仅保存在本机 config.json"
        )
        email_grid.addWidget(email_label("SMTP 授权码"), 1, 0)
        pwd_row = QHBoxLayout()
        pwd_row.setSpacing(10)
        pwd_row.addWidget(self.email_password_edit, 1)
        self.email_show_password = QCheckBox("显示")
        self.email_show_password.setCursor(Qt.CursorShape.PointingHandCursor)
        self.email_show_password.setToolTip("切换显示 / 隐藏 SMTP 授权码")
        self.email_show_password.toggled.connect(self._on_email_show_password_toggled)
        pwd_row.addWidget(self.email_show_password)
        email_grid.addLayout(pwd_row, 1, 1)
        ec.addLayout(email_grid)

        self.email_summary_check = QCheckBox(
            "邮件仅发送摘要（推荐，不含原文摘录与敏感备注）"
        )
        self.email_summary_check.setChecked(True)
        self.email_summary_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.email_summary_check.setToolTip(
            "默认开启：仅包含案件名称/简称、事项标题、截止日期、剩余或逾期天数与「建议值，请结合原始材料人工确认」提示；"
            "关闭后才会在正文附带原文摘录与备注。"
        )
        ec.addWidget(self.email_summary_check)

        self.email_password_hint = QLabel("")
        self.email_password_hint.setObjectName("fieldHint")
        self.email_password_hint.setWordWrap(True)
        ec.addWidget(self.email_password_hint)

        email_buttons = QHBoxLayout()
        email_buttons.setSpacing(8)
        self.btn_save_email = QPushButton("保存邮件配置")
        self.btn_save_email.setObjectName("primaryButton")
        self.btn_save_email.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_email.clicked.connect(self._save_email_config)
        self.btn_test_email = QPushButton("发送测试邮件")
        self.btn_test_email.setObjectName("secondaryButton")
        self.btn_test_email.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_test_email.setToolTip("在后台线程发送一封测试邮件（最长等待 15 秒），不会阻塞界面")
        self.btn_test_email.clicked.connect(self._test_email)
        email_buttons.addWidget(self.btn_save_email)
        email_buttons.addWidget(self.btn_test_email)
        email_buttons.addStretch(1)
        ec.addLayout(email_buttons)

        self.email_status_label = QLabel(
            "未测试。SMTP 授权码仅保存在本机数据目录的 config.json，备份与导出时自动排除。"
        )
        self.email_status_label.setObjectName("inlineStatus")
        self.email_status_label.setWordWrap(True)
        ec.addWidget(self.email_status_label)
        layout.addWidget(email_card)

        # ---- 规则库 ----
        rules_card = QFrame()
        rules_card.setObjectName("settingsCard")
        rc = QVBoxLayout(rules_card)
        rc.setContentsMargins(20, 16, 20, 18)
        rc.setSpacing(10)
        rc.addWidget(
            self._card_title(
                "法定期限规则库",
                "支持新增、编辑、删除与恢复默认。所有推演结果均标注「建议值，需人工确认」；修改或删除规则不会改变已加入看板的提醒截止日。",
            )
        )
        self.rules_table = QTableWidget(0, 4)
        self.rules_table.setObjectName("rulesTable")
        self.rules_table.setHorizontalHeaderLabels(["规则名称", "期限设置", "默认提醒", "属性"])
        rheader = self.rules_table.horizontalHeader()
        rheader.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        rheader.setHighlightSections(False)
        rheader.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        rheader.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        rheader.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        rheader.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.rules_table.setColumnWidth(1, 250)
        self.rules_table.setColumnWidth(2, 220)
        self.rules_table.setColumnWidth(3, 86)
        self.rules_table.verticalHeader().setVisible(False)
        self.rules_table.verticalHeader().setDefaultSectionSize(52)
        self.rules_table.setShowGrid(False)
        self.rules_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rules_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.rules_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rules_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.rules_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.rules_table.setMinimumHeight(220)
        self.rules_table.setMaximumHeight(360)
        self.rules_table.cellDoubleClicked.connect(lambda _r, _c: self._edit_selected_rule())
        rc.addWidget(self.rules_table)

        rule_buttons = QHBoxLayout()
        rule_buttons.setSpacing(8)
        btn_add_rule = QPushButton("新增规则")
        btn_add_rule.setObjectName("primaryButton")
        btn_add_rule.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_rule.clicked.connect(self._add_rule)
        btn_edit_rule = QPushButton("编辑选中")
        btn_edit_rule.setObjectName("secondaryButton")
        btn_edit_rule.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_edit_rule.clicked.connect(self._edit_selected_rule)
        btn_delete_rule = QPushButton("删除选中")
        btn_delete_rule.setObjectName("secondaryButton")
        btn_delete_rule.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_delete_rule.clicked.connect(self._delete_selected_rule)
        btn_reset_rules = QPushButton("恢复默认规则")
        btn_reset_rules.setObjectName("secondaryButton")
        btn_reset_rules.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reset_rules.clicked.connect(self._reset_rules)
        rule_buttons.addWidget(btn_add_rule)
        rule_buttons.addWidget(btn_edit_rule)
        rule_buttons.addWidget(btn_delete_rule)
        rule_buttons.addWidget(btn_reset_rules)
        rule_buttons.addStretch(1)
        rc.addLayout(rule_buttons)
        layout.addWidget(rules_card)

        about = QLabel(
            f"{APP_DISPLAY_NAME} v{APP_VERSION} · 本地优先 · 单实例运行 · 数据与日志均保存在本机用户目录"
        )
        about.setObjectName("fieldHint")
        about.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(about)
        layout.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        return page

    @staticmethod
    def _card_title(title: str, description: str = "") -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 2)
        layout.setSpacing(3)
        title_label = QLabel(title)
        title_label.setObjectName("cardTitle")
        layout.addWidget(title_label)
        if description:
            desc = QLabel(description)
            desc.setObjectName("cardDesc")
            desc.setWordWrap(True)
            layout.addWidget(desc)
        return box

    # ==================================================================
    # 托盘与通知器
    # ==================================================================

    def _load_settings_into_ui(self) -> None:
        self._loading_settings = True
        try:
            self.cfg = config.load_config()
            self.sound_check.setChecked(bool(self.cfg.get("sound_enabled", True)))
            self._refresh_permission_settings_ui()
            self.llm_enable_check.setChecked(bool(self.cfg.get("llm_enabled", False)))
            self.llm_base_url.setText(str(self.cfg.get("llm_base_url") or ""))
            self.llm_api_key.setText(str(self.cfg.get("llm_api_key") or ""))
            self.llm_model.setText(str(self.cfg.get("llm_model") or ""))
            self.llm_show_key.setChecked(False)
            self._load_email_settings_into_ui()
            self._sync_theme_controls()
            self.data_path_label.setText(
                f"数据目录：{_display_path(get_data_dir())}\n数据库：{_display_path(config.db_path())}\n日志：{_display_path(config.log_path())}\n规则库：{_display_path(config.rules_path())}"
            )
        finally:
            self._loading_settings = False

    def _sync_theme_controls(self) -> None:
        """同步设置页外观主题分段控件与当前生效主题说明。"""
        try:
            mode = theme.normalize_mode(getattr(self, "theme_mode", None) or self.cfg.get("theme"))
            for key, btn in getattr(self, "theme_buttons", {}).items():
                btn.blockSignals(True)
                btn.setChecked(key == mode)
                btn.blockSignals(False)
            if hasattr(self, "theme_status_label"):
                resolved = theme.current_theme()
                resolved_label = "深色" if resolved == "dark" else "浅色"
                if mode == "system":
                    self.theme_status_label.setText(f"当前生效：{resolved_label}（跟随系统自动检测）")
                else:
                    self.theme_status_label.setText(f"当前生效：{resolved_label}")
        except Exception:  # noqa: BLE001
            logger.exception("同步外观主题控件失败")

    def _on_theme_selected(self, mode: str) -> None:
        if self._loading_settings:
            return
        normalized = theme.normalize_mode(mode)
        try:
            self.apply_theme(normalized)
            self.statusBar().showMessage(
                f"外观主题已切换为「{theme.THEME_LABELS[normalized]}」", 4000
            )
        except Exception:  # noqa: BLE001
            logger.exception("切换外观主题失败")
            self._sync_theme_controls()

    def _on_sound_toggled(self, checked: bool) -> None:
        if self._loading_settings:
            return
        try:
            self.cfg = config.update_config(sound_enabled=bool(checked))
            self.statusBar().showMessage("到期提示音已开启" if checked else "到期提示音已关闭", 4000)
        except Exception:  # noqa: BLE001
            logger.exception("保存提示音设置失败")
            QMessageBox.warning(self, "保存失败", "无法保存提示音设置，请检查数据目录权限。")

    def _preview_sound(self) -> None:
        play_alert_sound(True)
        self.statusBar().showMessage("已播放提示音；若系统处于静音或勿扰模式可能听不到声音", 5000)

    def _on_autostart_toggled(self, checked: bool) -> None:
        if self._loading_settings:
            return
        try:
            ok, message = config.set_autostart(bool(checked))
        except Exception as exc:  # noqa: BLE001
            logger.exception("设置开机自启异常")
            ok, message = False, f"设置开机自启失败：{exc}"
        if not ok:
            self.autostart_check.blockSignals(True)
            self.autostart_check.setChecked(not checked)
            self.autostart_check.blockSignals(False)
            self.autostart_status_label.setText(message)
            QMessageBox.warning(self, "开机自启", message)
            return
        self.statusBar().showMessage(message, 5000)
        self._refresh_permission_settings_ui()

    def _refresh_permission_settings_ui(self) -> None:
        """刷新设置页中的开机自启与系统通知权限状态。"""
        try:
            auto = config.autostart_status()
        except Exception:  # noqa: BLE001
            auto = {"state": "unknown", "enabled": False, "detail": "无法读取开机自启状态"}
        enabled = auto.get("state") == "enabled"
        self.autostart_check.blockSignals(True)
        self.autostart_check.setChecked(enabled)
        self.autostart_check.blockSignals(False)
        self.autostart_status_label.setText(f"当前状态：{auto.get('detail') or ('已开启' if enabled else '未开启')}")
        try:
            notif = config.notification_status()
        except Exception:  # noqa: BLE001
            notif = {"state": "unknown", "detail": "无法读取系统通知状态"}
        state_text = config.PERMISSION_STATE_TEXT.get(str(notif.get("state") or "unknown"), "ℹ️ 待确认")
        self.notif_perm_label.setText(f"系统通知权限：{state_text} — {notif.get('detail') or ''}")

    def _open_notification_settings(self) -> None:
        try:
            ok, message = config.open_notification_settings()
        except Exception as exc:  # noqa: BLE001
            ok, message = False, f"打开系统设置失败：{exc}"
        self.statusBar().showMessage(message, 5000)
        if not ok:
            QMessageBox.warning(self, "系统通知设置", message)

    def _open_data_dir(self) -> None:
        try:
            path = get_data_dir()
            path.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开失败", f"无法打开数据目录：{exc}")

    def _backup_now(self) -> None:
        """一键备份：导出单个 .zip 完整快照（data.db + rules.json + 可选脱敏 config.json）。"""
        include_config = bool(self.backup_include_config.isChecked())
        try:
            target = db.backup_snapshot(include_config=include_config, path=self.db_file)
        except Exception as exc:  # noqa: BLE001
            logger.exception("备份快照失败")
            QMessageBox.warning(self, "备份失败", f"快照备份失败：{exc}")
            return
        self.backup_info_label.setText(
            f"上次备份：{target.name}（{datetime.now().strftime('%Y-%m-%d %H:%M')}，"
            + ("含脱敏配置" if include_config else "不含配置文件")
            + "）"
        )
        self.statusBar().showMessage(f"快照已备份到 {target}", 6000)
        detail = "含 data.db、rules.json" + ("、脱敏 config.json" if include_config else "")
        QMessageBox.information(
            self,
            "备份成功",
            f"完整快照已备份到：\n{target}\n\n包含：{detail}\n"
            "备份文件不含 API Key 与 SMTP 授权码，可安全迁移。",
        )

    def _restore_now(self) -> None:
        start_dir = backups_dir() if backups_dir().exists() else get_data_dir()
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "选择备份文件（.zip 快照或旧版 .db）",
            str(start_dir),
            "备份文件 (*.zip *.db);;新版快照 (*.zip);;旧版数据库备份 (*.db);;所有文件 (*)",
        )
        if not path:
            return
        is_zip = Path(path).suffix.lower() == ".zip"
        scope = (
            "将用所选 .zip 快照覆盖当前全部提醒数据，并恢复快照内的规则库与脱敏配置"
            "（不会覆盖本机 API Key 与 SMTP 授权码）。"
            if is_zip
            else "将用所选旧版 .db 备份覆盖当前全部提醒数据（规则库与配置保持不变）。"
        )
        answer = QMessageBox.question(
            self,
            "确认恢复备份",
            f"{scope}\n\n恢复前会自动备份当前数据库，若校验失败不会改动现有数据。\n\n确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._close_all_popups()
        try:
            result = db.restore_database(path, path=self.db_file)
        except Exception as exc:  # noqa: BLE001
            logger.exception("恢复数据库失败")
            QMessageBox.warning(self, "恢复失败", f"恢复失败，现有数据未被破坏：{exc}")
            return
        self.notifier.clear_active()
        self.rules = load_rules()
        self._refresh_rules_ui()
        if result.get("restored_config"):
            self._load_settings_into_ui()
        self.notifier.notify_changed()
        self.refresh_board()
        extra = []
        if result.get("restored_rules"):
            extra.append("规则库")
        if result.get("restored_config"):
            extra.append("脱敏配置（API Key 与 SMTP 授权码保持不变）")
        extra_text = ("；已恢复" + "、".join(extra)) if extra else ""
        self.backup_info_label.setText(
            f"已从备份恢复 {result['reminder_count']} 条提醒{extra_text}；恢复前自动备份：{Path(result['safety_backup']).name}"
        )
        self.statusBar().showMessage(
            f"已从备份恢复 {result['reminder_count']} 条提醒{extra_text}；原数据库已自动备份", 7000
        )
        QMessageBox.information(
            self,
            "恢复成功",
            f"已从备份恢复 {result['reminder_count']} 条提醒{extra_text}。\n\n"
            f"恢复前的数据库已自动备份到：\n{result['safety_backup']}",
        )
        QTimer.singleShot(0, self.notifier.check_now)

    # ---- 大模型 API 配置 ----

    def _collect_llm_fields(self) -> dict[str, Any]:
        return {
            "llm_enabled": bool(self.llm_enable_check.isChecked()),
            "llm_base_url": self.llm_base_url.text().strip(),
            "llm_api_key": self.llm_api_key.text().strip(),
            "llm_model": self.llm_model.text().strip(),
        }

    def _set_llm_status(self, text: str, kind: str = "normal") -> None:
        self._llm_status_kind = kind
        self.llm_status_label.setText(text)
        self.llm_status_label.setStyleSheet(
            f"color:{theme.status_color(kind)}; font-size:13px; background:transparent; "
            f"font-weight:{'700' if kind != 'normal' else '400'};"
        )

    def _refresh_llm_status_theme(self) -> None:
        """主题切换后刷新大模型测试状态文字颜色（不改变文字内容）。"""
        try:
            kind = getattr(self, "_llm_status_kind", "normal")
            self.llm_status_label.setStyleSheet(
                f"color:{theme.status_color(kind)}; font-size:13px; background:transparent; "
                f"font-weight:{'700' if kind != 'normal' else '400'};"
            )
        except Exception:  # noqa: BLE001
            logger.exception("刷新大模型状态主题颜色失败")

    def _save_llm_config(self) -> None:
        fields = self._collect_llm_fields()
        if fields["llm_enabled"] and not all(
            [fields["llm_base_url"], fields["llm_api_key"], fields["llm_model"]]
        ):
            self._set_llm_status("启用大模型增强时，请完整填写 Base URL、API Key 与 Model。", "error")
            QMessageBox.warning(
                self, "配置不完整", "启用大模型增强时，请完整填写 Base URL、API Key 与 Model。"
            )
            return
        try:
            self.cfg = config.update_config(**fields)
        except Exception as exc:  # noqa: BLE001
            logger.exception("保存 API 配置失败")
            QMessageBox.warning(self, "保存失败", f"无法保存 API 配置：{exc}")
            return
        self._set_llm_status(
            "API 配置已保存。"
            + ("大模型增强已启用；调用失败时会自动降级为本地规则。" if fields["llm_enabled"] else "大模型增强当前关闭，使用本地规则提取。"),
            "ok",
        )
        self.statusBar().showMessage("大模型 API 配置已保存", 4000)

    def _test_llm_connection(self) -> None:
        fields = self._collect_llm_fields()
        if not all([fields["llm_base_url"], fields["llm_api_key"], fields["llm_model"]]):
            self._set_llm_status("请先完整填写 Base URL、API Key 与 Model，再测试连接。", "error")
            return
        if self._conn_thread is not None and self._conn_thread.is_alive():
            return
        self.btn_test_llm.setEnabled(False)
        self._set_llm_status("正在测试连接（最长等待 15 秒）…", "loading")
        bridge = _ConnectionBridge(self)
        bridge.done.connect(self._on_connection_tested)
        self._conn_bridge = bridge
        test_cfg = dict(fields)
        test_cfg["llm_enabled"] = True

        def _worker() -> None:
            try:
                ok, message = extractor.test_connection(test_cfg)
            except Exception as exc:  # noqa: BLE001
                logger.exception("测试连接线程异常")
                ok, message = False, f"连接失败：{exc}"
            try:
                bridge.done.emit(ok, message)
            except RuntimeError:
                pass  # 窗口已关闭

        thread = threading.Thread(target=_worker, name="cdr-conn-test", daemon=True)
        self._conn_thread = thread
        thread.start()

    def _on_connection_tested(self, ok: bool, message: str) -> None:
        self.btn_test_llm.setEnabled(True)
        if self._conn_bridge is not None:
            self._conn_bridge.deleteLater()
        self._conn_bridge = None
        self._conn_thread = None
        self._set_llm_status(message, "ok" if ok else "error")
        self.statusBar().showMessage(message, 6000)

    # ---- 邮件提醒（可选）----

    _EMAIL_PASSWORD_PLACEHOLDER = "请填写网页版生成的授权码，非登录密码"

    def _email_ui_busy(self) -> bool:
        return bool(
            getattr(self, "_loading_settings", False)
            or getattr(self, "_applying_email_preset", False)
        )

    def _current_email_preset(self) -> str:
        for key, btn in getattr(self, "email_preset_buttons", {}).items():
            if btn.isChecked():
                return key
        return mailer.coerce_preset(getattr(self, "_email_preset_key", "qq"))

    def _update_email_preset_ui(self, key: str) -> None:
        """切换 QQ / 163 邮箱时同步通道说明、占位提示与授权码提示。"""
        key = mailer.coerce_preset(key)
        self._email_preset_key = key
        preset = mailer.preset_values(key)
        self.email_channel_hint.setText(
            f"当前通道：{preset['host']}:{preset['port']}（SSL/TLS），发件与收件均为同一邮箱（自发自收）。"
        )
        self.email_password_hint.setText(str(preset.get("hint") or ""))
        self.email_password_edit.setPlaceholderText(self._EMAIL_PASSWORD_PLACEHOLDER)
        self.email_sender_edit.setPlaceholderText(
            "name@qq.com" if key == "qq" else "name@163.com"
        )

    def _open_email_logs(self) -> None:
        """打开「邮件发送记录」独立弹窗（随当前主题渲染）。"""
        dialog = None
        try:
            dialog = EmailLogDialog(self.window(), db_file=getattr(self, "db_file", None))
            center = getattr(self, "email_center", None)
            if center is not None:
                try:
                    center.result.connect(dialog.refresh_from_signal)
                except Exception:  # noqa: BLE001
                    logger.exception("连接邮件发送记录自动刷新失败")
            try:
                dialog.exec()
            finally:
                if center is not None:
                    try:
                        center.result.disconnect(dialog.refresh_from_signal)
                    except Exception:  # noqa: BLE001
                        pass
        except Exception:  # noqa: BLE001 - 记录弹窗异常不影响设置页
            logger.exception("打开邮件发送记录失败")
        finally:
            if dialog is not None:
                dialog.deleteLater()

    def _open_email_guide(self) -> None:
        """打开只读的「邮件提醒使用教程」弹窗（随当前主题渲染）。"""
        try:
            dialog = EmailGuideDialog(self.window())
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
        except Exception:  # noqa: BLE001 - 帮助弹窗异常不影响设置页
            logger.exception("打开邮件使用教程失败")

    def _load_email_settings_into_ui(self) -> None:
        """把 config.json 中的邮件设置载入设置页（不触发自动保存）。"""
        settings = mailer.get_settings(self.cfg)
        self._applying_email_preset = True
        try:
            self.email_enable_check.setChecked(bool(settings["enabled"]))
            preset_key = mailer.coerce_preset(settings["preset"])
            preset_btn = self.email_preset_buttons.get(preset_key)
            if preset_btn is not None:
                preset_btn.setChecked(True)
            self.email_sender_edit.setText(settings["sender"])
            self.email_password_edit.setText(settings["password"])
            self.email_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.email_show_password.blockSignals(True)
            self.email_show_password.setChecked(False)
            self.email_show_password.blockSignals(False)
            self.email_summary_check.setChecked(bool(settings["summary_only"]))
            self._update_email_preset_ui(preset_key)
        finally:
            self._applying_email_preset = False
        last_status = str(self.cfg.get("email_last_status") or "")
        last_message = str(self.cfg.get("email_last_message") or "")
        last_at = str(self.cfg.get("email_last_at") or "")
        if last_message:
            kind = "ok" if last_status == "ok" else "warning"
            stamp = f"（{last_at}）" if last_at else ""
            self._set_email_status(f"最近一次邮件发送{stamp}：{last_message}", kind)
        else:
            self._set_email_status(
                "未测试。SMTP 授权码仅保存在本机数据目录的 config.json，备份与导出时自动排除。",
                "normal",
            )

    def _on_email_preset_clicked(self, key: str) -> None:
        key = mailer.coerce_preset(key)
        self._applying_email_preset = True
        try:
            preset_btn = self.email_preset_buttons.get(key)
            if preset_btn is not None:
                preset_btn.setChecked(True)
            self._update_email_preset_ui(key)
        finally:
            self._applying_email_preset = False

    def _on_email_show_password_toggled(self, checked: bool) -> None:
        self.email_password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _collect_email_fields(self) -> dict[str, Any]:
        return {
            "email_enabled": bool(self.email_enable_check.isChecked()),
            "email_preset": mailer.coerce_preset(self._current_email_preset()),
            "email_sender": self.email_sender_edit.text().strip(),
            "email_password": self.email_password_edit.text().strip(),
            "email_summary_only": bool(self.email_summary_check.isChecked()),
        }

    def _set_email_status(self, text: str, kind: str = "normal") -> None:
        self._email_status_kind = kind
        self.email_status_label.setText(text)
        self.email_status_label.setStyleSheet(
            f"color:{theme.status_color(kind)}; font-size:13px; background:transparent; "
            f"font-weight:{'700' if kind != 'normal' else '400'};"
        )

    def _refresh_email_status_theme(self) -> None:
        """主题切换后刷新邮件状态文字颜色（不改变文字内容）。"""
        try:
            kind = getattr(self, "_email_status_kind", "normal")
            self.email_status_label.setStyleSheet(
                f"color:{theme.status_color(kind)}; font-size:13px; background:transparent; "
                f"font-weight:{'700' if kind != 'normal' else '400'};"
            )
        except Exception:  # noqa: BLE001
            logger.exception("刷新邮件状态主题颜色失败")

    def _save_email_config(self) -> None:
        fields = self._collect_email_fields()
        settings = mailer.get_settings({**config.load_config(), **fields})
        if fields["email_enabled"] or fields["email_sender"] or fields["email_password"]:
            ok, message = mailer.validate_settings(settings)
            if not ok and fields["email_enabled"]:
                self._set_email_status(message, "error")
                QMessageBox.warning(self, "邮件配置不完整", message)
                return
        try:
            self.cfg = config.update_config(**fields)
        except Exception as exc:  # noqa: BLE001
            logger.exception("保存邮件配置失败")
            QMessageBox.warning(self, "保存失败", f"无法保存邮件配置：{exc}")
            return
        if fields["email_enabled"]:
            tip = "邮件提醒已开启：到达提醒时间点会先弹出本地弹窗，再在后台异步发送提醒邮件。"
        else:
            tip = "邮件提醒当前关闭，配置已保存（仅本地弹窗提醒）。"
        mode = (
            "仅发送摘要（不含原文摘录与备注）"
            if fields["email_summary_only"]
            else "附带原文摘录与备注"
        )
        self._set_email_status(f"邮件配置已保存。{tip} 当前内容模式：{mode}。", "ok")
        self.statusBar().showMessage("邮件配置已保存", 4000)

    def _test_email(self) -> None:
        fields = self._collect_email_fields()
        settings = mailer.get_settings({**config.load_config(), **fields})
        ok, message = mailer.validate_settings(settings)
        if not ok:
            self._set_email_status(message, "error")
            return
        if self._email_test_thread is not None and self._email_test_thread.is_alive():
            return
        self.btn_test_email.setEnabled(False)
        self._set_email_status("正在后台发送测试邮件（最长等待 15 秒，不会阻塞界面）…", "loading")
        bridge = _MailTestBridge(self)
        bridge.done.connect(self._on_email_tested)
        self._email_bridge = bridge
        test_settings = dict(settings)

        def _worker() -> None:
            try:
                sent_ok, text = mailer.send_test_email(
                    test_settings, db_file=getattr(self, "db_file", None)
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("测试邮件线程异常")
                sent_ok, text = False, f"测试邮件发送失败：{mailer.redact_secret(exc, test_settings)}"
            try:
                bridge.done.emit(sent_ok, text)
            except RuntimeError:
                pass  # 窗口已关闭

        thread = threading.Thread(target=_worker, name="cdr-email-test", daemon=True)
        self._email_test_thread = thread
        thread.start()

    def _on_email_tested(self, ok: bool, message: str) -> None:
        self.btn_test_email.setEnabled(True)
        if self._email_bridge is not None:
            self._email_bridge.deleteLater()
        self._email_bridge = None
        self._email_test_thread = None
        self._set_email_status(message, "ok" if ok else "error")
        self.statusBar().showMessage(message, 7000)

    # ---- 规则库 ----

    def _refresh_rules_ui(self) -> None:
        self.rules = load_rules()
        self._populate_rules_table()
        if hasattr(self, "import_form"):
            self.import_form.set_rules(self.rules, preserve=True)

    def _populate_rules_table(self) -> None:
        self.rules_table.setUpdatesEnabled(False)
        self.rules_table.clearContents()
        self.rules_table.setRowCount(0)
        try:
            for row_index, rule in enumerate(self.rules):
                self.rules_table.insertRow(row_index)
                self.rules_table.setRowHeight(row_index, 52)
                name_item = QTableWidgetItem(str(rule.get("name") or ""))
                name_item.setData(Qt.ItemDataRole.UserRole, rule["id"])
                name_item.setToolTip(str(rule.get("description") or rule.get("name") or ""))
                self.rules_table.setItem(row_index, 0, name_item)
                offset_item = QTableWidgetItem(rule_offset_label(rule))
                offset_item.setToolTip(rule_summary(rule))
                self.rules_table.setItem(row_index, 1, offset_item)
                days = rule.get("default_remind_days") or []
                if rule.get("is_custom"):
                    days_text = "由用户自选"
                elif days:
                    days_text = " / ".join("当天" if d == 0 else f"提前{d}天" for d in days)
                else:
                    days_text = "无"
                self.rules_table.setItem(row_index, 2, QTableWidgetItem(days_text))
                if rule.get("is_custom"):
                    attr = "系统保留"
                elif rule.get("builtin"):
                    attr = "内置"
                else:
                    attr = "自建"
                self.rules_table.setItem(row_index, 3, QTableWidgetItem(attr))
        finally:
            self.rules_table.setUpdatesEnabled(True)

    def _selected_rule(self) -> dict[str, Any] | None:
        row = self.rules_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "请选择规则", "请先在规则列表中选中一条规则。")
            return None
        item = self.rules_table.item(row, 0)
        if item is None:
            return None
        rule_id = item.data(Qt.ItemDataRole.UserRole)
        for rule in self.rules:
            if rule["id"] == rule_id:
                return rule
        return None

    def _add_rule(self) -> None:
        dialog = RuleEditDialog(self, None)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            rule = rules_module.add_rule(dialog.rule_data())
        except RuleError as exc:
            QMessageBox.warning(self, "新增规则失败", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("新增规则失败")
            QMessageBox.warning(self, "新增规则失败", f"无法保存规则：{exc}")
            return
        self._refresh_rules_ui()
        self.statusBar().showMessage(f"已新增规则：{rule['name']}", 5000)

    def _edit_selected_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            return
        if rule.get("is_custom"):
            QMessageBox.information(self, "系统保留规则", "「自定义日期」为系统保留项，不可修改或删除。")
            return
        dialog = RuleEditDialog(self, rule)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            updated = rules_module.update_rule(rule["id"], dialog.rule_data())
        except RuleError as exc:
            QMessageBox.warning(self, "保存规则失败", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("保存规则失败")
            QMessageBox.warning(self, "保存规则失败", f"无法保存规则：{exc}")
            return
        self._refresh_rules_ui()
        self.statusBar().showMessage(f"已更新规则：{updated['name']}（不影响已加入看板的截止日）", 5000)

    def _delete_selected_rule(self) -> None:
        rule = self._selected_rule()
        if rule is None:
            return
        if rule.get("is_custom"):
            QMessageBox.information(self, "系统保留规则", "「自定义日期」为系统保留项，不可修改或删除。")
            return
        answer = QMessageBox.question(
            self,
            "删除规则",
            f"确定删除规则「{rule['name']}」吗？\n\n已加入看板的提醒不会受影响；之后编辑这些提醒时需重新选择规则。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            rules_module.delete_rule(rule["id"])
        except RuleError as exc:
            QMessageBox.warning(self, "删除规则失败", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("删除规则失败")
            QMessageBox.warning(self, "删除规则失败", f"无法删除规则：{exc}")
            return
        self._refresh_rules_ui()
        self.statusBar().showMessage(f"已删除规则：{rule['name']}", 5000)

    def _reset_rules(self) -> None:
        answer = QMessageBox.question(
            self,
            "恢复默认规则",
            "将恢复内置默认规则，你新增或修改的规则会被覆盖（不影响已加入看板的提醒事项）。\n\n确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            rules_module.reset_default_rules()
        except Exception as exc:  # noqa: BLE001
            logger.exception("恢复默认规则失败")
            QMessageBox.warning(self, "恢复失败", f"无法恢复默认规则：{exc}")
            return
        self._refresh_rules_ui()
        self.statusBar().showMessage("已恢复内置默认规则", 5000)
