"""路径管理、配置读写、日志与跨平台开机自启。

数据固定保存在用户目录 ~/CaseDeadlineReminder/ 下，应用升级或替换程序文件不会影响历史数据。
开发/测试时可通过环境变量 CDR_DATA_DIR 临时覆盖数据目录。
"""
from __future__ import annotations

import json
import logging
import os
import platform
import plistlib
import subprocess
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

APP_NAME = "CaseDeadlineReminder"
APP_DISPLAY_NAME = "案件期限提醒"
APP_VERSION = "1.5"
AUTOSTART_LABEL = "com.casedeadline.reminder"
APP_BUNDLE_ID = "com.casedeadline.reminder"

DEFAULT_CONFIG: dict[str, Any] = {
    "sound_enabled": True,
    "llm_enabled": False,
    "llm_base_url": "https://api.deepseek.com/v1",
    "llm_api_key": "",
    "llm_model": "deepseek-chat",
    "close_hint_shown": False,
    "permission_prompt_suppressed": False,
    "theme": "system",  # 外观主题：system（跟随系统）/ light（浅色）/ dark（深色）
    # ---- 邮件提醒（可选）：仅支持 QQ 邮箱 / 163 邮箱，SMTP 授权码仅保存在本机 config.json，备份时自动排除 ----
    "email_enabled": False,
    "email_preset": "qq",  # qq（smtp.qq.com:465 SSL）/ 163（smtp.163.com:465 SSL）
    "email_sender": "",
    "email_password": "",
    "email_summary_only": True,
    "email_last_status": "",  # ok / error / ""（仅保存脱敏后的最近一次结果）
    "email_last_message": "",
    "email_last_at": "",
}

THEME_MODES = ("system", "light", "dark")
EMAIL_PRESET_KEYS = ("qq", "163")
SECRET_CONFIG_KEYS = ("llm_api_key", "email_password")

_config_lock = threading.RLock()
_logger_ready = False


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------
def get_data_dir() -> Path:
    """返回数据目录。默认固定为用户主目录下的 CaseDeadlineReminder。"""
    override = os.environ.get("CDR_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / APP_NAME).resolve()


def db_path() -> Path:
    return get_data_dir() / "data.db"


def config_path() -> Path:
    return get_data_dir() / "config.json"


def rules_path() -> Path:
    return get_data_dir() / "rules.json"


def log_path() -> Path:
    return get_data_dir() / "app.log"


def backups_dir() -> Path:
    return get_data_dir() / "backups"


def lock_path() -> Path:
    return get_data_dir() / "app.lock"


def project_root() -> Path:
    """源码运行时的项目根目录；打包后为可执行文件所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def ensure_data_dirs() -> None:
    get_data_dir().mkdir(parents=True, exist_ok=True)
    backups_dir().mkdir(parents=True, exist_ok=True)


def asset_path(*parts: str) -> Path:
    """定位打包资源（assets/ 下）：兼容源码运行与 PyInstaller 打包后的 .app / exe。"""
    rel = Path("assets", *parts)
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass))
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([exe_dir, exe_dir.parent / "Resources"])
    candidates.append(project_root())
    candidates.append(Path(__file__).resolve().parent)
    for base in candidates:
        candidate = base / rel
        if candidate.exists():
            return candidate
    return project_root() / rel


# ---------------------------------------------------------------------------
# 配置读写
# ---------------------------------------------------------------------------
def load_config() -> dict[str, Any]:
    """读取 config.json；文件不存在或损坏时安全回退到默认值。"""
    cfg = dict(DEFAULT_CONFIG)
    path = config_path()
    if not path.exists():
        return cfg
    try:
        with _config_lock:
            raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for key in DEFAULT_CONFIG:
                if key in raw:
                    cfg[key] = raw[key]
    except Exception:  # noqa: BLE001 - 配置损坏不能阻止程序启动
        logging.getLogger(__name__).exception("读取配置失败，已使用默认配置: %s", path)
    # 类型兜底
    cfg["sound_enabled"] = bool(cfg.get("sound_enabled", True))
    cfg["llm_enabled"] = bool(cfg.get("llm_enabled", False))
    cfg["llm_base_url"] = str(cfg.get("llm_base_url") or "").strip()
    cfg["llm_api_key"] = str(cfg.get("llm_api_key") or "").strip()
    cfg["llm_model"] = str(cfg.get("llm_model") or "").strip()
    cfg["close_hint_shown"] = bool(cfg.get("close_hint_shown", False))
    cfg["permission_prompt_suppressed"] = bool(cfg.get("permission_prompt_suppressed", False))
    theme = str(cfg.get("theme") or "system").strip().lower()
    cfg["theme"] = theme if theme in THEME_MODES else "system"
    # 邮件提醒配置兜底：旧版 Outlook / 自定义 SMTP 配置自动回退为 QQ 邮箱预设
    cfg["email_enabled"] = bool(cfg.get("email_enabled", False))
    preset = str(cfg.get("email_preset") or "qq").strip().lower()
    cfg["email_preset"] = preset if preset in EMAIL_PRESET_KEYS else "qq"
    cfg["email_sender"] = str(cfg.get("email_sender") or "").strip()
    cfg["email_password"] = str(cfg.get("email_password") or "").strip()
    cfg["email_summary_only"] = bool(cfg.get("email_summary_only", True))
    cfg["email_last_status"] = str(cfg.get("email_last_status") or "").strip().lower()
    cfg["email_last_message"] = str(cfg.get("email_last_message") or "").strip()
    cfg["email_last_at"] = str(cfg.get("email_last_at") or "").strip()
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    """原子写入配置文件。"""
    ensure_data_dirs()
    merged = dict(DEFAULT_CONFIG)
    merged.update({k: v for k, v in cfg.items() if k in DEFAULT_CONFIG})
    path = config_path()
    tmp = path.with_suffix(".json.tmp")
    with _config_lock:
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)


def update_config(**kwargs: Any) -> dict[str, Any]:
    with _config_lock:
        cfg = load_config()
        cfg.update({k: v for k, v in kwargs.items() if k in DEFAULT_CONFIG})
        save_config(cfg)
        return cfg


# ---------------------------------------------------------------------------
# 日志与异常兜底
# ---------------------------------------------------------------------------
def setup_logging() -> None:
    """初始化滚动日志 ~/CaseDeadlineReminder/app.log。重复调用不会叠加 handler。"""
    global _logger_ready
    if _logger_ready:
        return
    ensure_data_dirs()
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    try:
        file_handler = RotatingFileHandler(
            log_path(), maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except Exception:  # noqa: BLE001
        pass
    # 打包为窗口程序时 stderr 可能为 None
    if sys.stderr is not None:
        try:
            stream_handler = logging.StreamHandler(sys.stderr)
            stream_handler.setFormatter(fmt)
            root.addHandler(stream_handler)
        except Exception:  # noqa: BLE001
            pass
    logging.captureWarnings(True)
    _logger_ready = True


def install_exception_hooks() -> None:
    """捕获主线程与子线程未处理异常，只记录日志，避免静默崩溃。"""
    log = logging.getLogger("crash")

    def _sys_hook(exc_type, exc_value, exc_tb):  # type: ignore[no-untyped-def]
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        log.error("未捕获异常", exc_info=(exc_type, exc_value, exc_tb))

    def _thread_hook(args):  # type: ignore[no-untyped-def]
        log.error(
            "子线程未捕获异常: %s",
            getattr(args.thread, "name", "unknown"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


# ---------------------------------------------------------------------------
# 开机自启：macOS LaunchAgent / Windows 注册表
# ---------------------------------------------------------------------------
def autostart_command() -> list[str]:
    """生成开机自启时执行的命令。

    注意：不能对 sys.executable 调用 resolve()，否则虚拟环境里的 python 符号链接会被解析成
    系统基础解释器，导致找不到 .venv 中安装的依赖。
    """
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).absolute()), "--minimized"]
    return [str(Path(sys.executable).absolute()), str(project_root() / "main.py"), "--minimized"]


def autostart_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{AUTOSTART_LABEL}.plist"


def build_autostart_plist() -> bytes:
    """构造 LaunchAgent plist 内容（单独暴露便于测试）。"""
    cmd = autostart_command()
    payload: dict[str, Any] = {
        "Label": AUTOSTART_LABEL,
        "ProgramArguments": cmd,
        "RunAtLoad": True,
        "KeepAlive": False,
        "WorkingDirectory": str(project_root()),
        "StandardOutPath": str(log_path()),
        "StandardErrorPath": str(log_path()),
    }
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=False)


def _run_launchctl(args: list[str]) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["/bin/launchctl", *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return proc.returncode == 0, (proc.stderr or proc.stdout or "").strip()
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def _mac_autostart_program_args() -> list[str] | None:
    """读取现有 LaunchAgent plist 的 ProgramArguments；不存在或损坏返回 None。"""
    path = autostart_plist_path()
    if not path.exists():
        return None
    try:
        data = plistlib.loads(path.read_bytes())
        args = data.get("ProgramArguments")
        if isinstance(args, list):
            return [str(a) for a in args]
    except Exception:  # noqa: BLE001
        return None
    return None


def _autostart_enabled_mac() -> bool:
    """已配置 LaunchAgent 且启动命令与当前程序路径一致才算已开启。"""
    args = _mac_autostart_program_args()
    return bool(args) and args == autostart_command()


def _set_autostart_mac(enabled: bool) -> tuple[bool, str]:
    plist_path = autostart_plist_path()
    uid = os.getuid()
    if enabled:
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        plist_path.write_bytes(build_autostart_plist())
        # 立即加载，无需等下次登录；失败也不影响下次登录自动加载
        _run_launchctl(["bootout", f"gui/{uid}", str(plist_path)])
        ok, detail = _run_launchctl(["bootstrap", f"gui/{uid}", str(plist_path)])
        if not ok:
            logging.getLogger(__name__).warning("launchctl bootstrap 未成功（将在下次登录生效）: %s", detail)
        return True, "开机自启已开启"
    try:
        if plist_path.exists():
            _run_launchctl(["bootout", f"gui/{uid}", str(plist_path)])
            plist_path.unlink()
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).exception("关闭开机自启失败")
        return False, f"关闭开机自启失败：{exc}"
    return True, "开机自启已关闭"


def _windows_autostart_raw() -> str | None:
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_READ,
        ) as key:
            value, _ = winreg.QueryValueEx(key, APP_NAME)
            return str(value).strip()
    except FileNotFoundError:
        return None
    except Exception:  # noqa: BLE001
        return None


def _autostart_enabled_windows() -> bool:
    """注册表 Run 项存在且指向当前程序路径才算已开启。"""
    actual = _windows_autostart_raw()
    if not actual:
        return False
    return actual.lower() == _windows_autostart_command().lower()


def _windows_autostart_command() -> str:
    exe = Path(sys.executable).absolute()
    if getattr(sys, "frozen", False):
        return f'"{exe}" --minimized'
    return f'"{exe}" "{project_root() / "main.py"}" --minimized'


def _set_autostart_windows(enabled: bool) -> tuple[bool, str]:
    try:
        import winreg

        run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(
                    key, APP_NAME, 0, winreg.REG_SZ, _windows_autostart_command()
                )
                return True, "开机自启已开启"
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
        return True, "开机自启已关闭"
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).exception("设置 Windows 开机自启失败")
        return False, f"设置开机自启失败：{exc}"


def is_autostart_enabled() -> bool:
    system = platform.system()
    if system == "Darwin":
        return _autostart_enabled_mac()
    if system == "Windows":
        return _autostart_enabled_windows()
    return False


def set_autostart(enabled: bool) -> tuple[bool, str]:
    """开启/关闭开机自启，返回 (是否成功, 提示信息)。"""
    system = platform.system()
    if system == "Darwin":
        return _set_autostart_mac(enabled)
    if system == "Windows":
        return _set_autostart_windows(enabled)
    return False, "当前系统暂不支持开机自启设置（仅支持 macOS / Windows）"


# ---------------------------------------------------------------------------
# 启动权限检测：开机自启动 + 系统通知权限（尽力而为，绝不抛异常阻塞启动）
# ---------------------------------------------------------------------------
PERMISSION_STATE_TEXT = {
    "enabled": "✅ 已开启",
    "disabled": "⚠️ 未开启",
    "unknown": "ℹ️ 待确认",
}


def autostart_status() -> dict[str, Any]:
    """返回开机自启状态：{"state": enabled/disabled/unknown, "enabled": bool, "detail": str}。"""
    system = platform.system()
    if system not in ("Darwin", "Windows"):
        return {"state": "unknown", "enabled": False, "detail": "当前系统暂不支持开机自启设置"}
    try:
        if system == "Darwin":
            enabled = _autostart_enabled_mac()
            if enabled:
                return {
                    "state": "enabled",
                    "enabled": True,
                    "detail": f"已开启开机自启（LaunchAgent：{autostart_plist_path().name}）",
                }
            if _mac_autostart_program_args() is not None:
                return {
                    "state": "disabled",
                    "enabled": False,
                    "detail": "启动项指向旧程序路径，请点击「一键开启」更新",
                }
            return {"state": "disabled", "enabled": False, "detail": "未开启开机自启"}
        raw = _windows_autostart_raw()
        if _autostart_enabled_windows():
            return {
                "state": "enabled",
                "enabled": True,
                "detail": "已开启开机自启（当前用户注册表 Run 项）",
            }
        if raw:
            return {
                "state": "disabled",
                "enabled": False,
                "detail": "启动项指向旧程序路径，请点击「一键开启」更新",
            }
        return {"state": "disabled", "enabled": False, "detail": "未开启开机自启"}
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).exception("检测开机自启状态失败")
        return {"state": "unknown", "enabled": False, "detail": f"无法读取开机自启状态：{exc}"}


def notification_status() -> dict[str, Any]:
    """尽力而为检测系统通知权限；无法精确读取时返回 unknown（待确认）。"""
    system = platform.system()
    if system == "Windows":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\PushNotifications",
                0,
                winreg.KEY_READ,
            ) as key:
                try:
                    value, _ = winreg.QueryValueEx(key, "ToastEnabled")
                except FileNotFoundError:
                    return {
                        "state": "unknown",
                        "detail": "无法读取系统通知开关，请在系统设置中确认已允许通知",
                    }
                if int(value) == 0:
                    return {
                        "state": "disabled",
                        "detail": "系统通知总开关已关闭，建议在系统设置中开启通知",
                    }
                return {"state": "enabled", "detail": "系统通知已开启"}
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("检测 Windows 通知状态失败")
        return {
            "state": "unknown",
            "detail": "无法读取系统通知状态，请在系统设置中确认已允许通知",
        }
    # macOS 未提供稳定的命令行接口查询单应用通知授权状态，标记为待确认并提供设置入口
    return {
        "state": "unknown",
        "detail": "macOS 暂无法自动读取通知授权，请在系统设置中确认已允许「案件期限提醒」发送通知",
    }


def collect_permission_statuses() -> dict[str, Any]:
    """汇总启动检查结果：need_prompt 为 True 表示任一项未开启或待确认。"""
    auto = autostart_status()
    notif = notification_status()
    need_prompt = auto.get("state") != "enabled" or notif.get("state") != "enabled"
    return {"autostart": auto, "notification": notif, "need_prompt": need_prompt}


def notification_settings_target() -> str:
    system = platform.system()
    if system == "Darwin":
        return "x-apple.systempreferences:com.apple.Notifications-Settings.extension"
    if system == "Windows":
        return "ms-settings:notifications"
    return ""


def open_notification_settings() -> tuple[bool, str]:
    """打开系统通知设置页；失败只返回提示，不抛异常。"""
    target = notification_settings_target()
    if not target:
        return False, "当前系统不支持跳转通知设置"
    try:
        if platform.system() == "Darwin":
            subprocess.Popen(["/usr/bin/open", target])
        else:
            os.startfile(target)  # type: ignore[attr-defined]
        return True, "已打开系统通知设置"
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).exception("打开系统通知设置失败")
        return False, f"打开系统设置失败：{exc}"
