"""案件期限提醒（CaseDeadlineReminder）程序入口。

职责：初始化日志与异常兜底 → 单实例锁 → 启动主窗口与系统托盘 → 启动后台提醒检查器。
"""
from __future__ import annotations

import hashlib
import logging
import sys
from pathlib import Path

# 确保从任意工作目录或打包环境启动时都能导入项目模块
ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import config  # noqa: E402

config.setup_logging()
config.install_exception_hooks()

from PySide6.QtCore import QLockFile, QTimer  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import db  # noqa: E402
from config import APP_DISPLAY_NAME, APP_NAME, APP_VERSION  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.tray import create_app_icon  # noqa: E402

logger = logging.getLogger("main")


def _server_name() -> str:
    digest = hashlib.sha1(str(config.get_data_dir()).encode("utf-8")).hexdigest()[:12]
    return f"CaseDeadlineReminder-{digest}"


def _notify_existing_instance(name: str, command: str = "show") -> bool:
    """通知已运行实例显示主窗口或立即检查提醒。"""
    socket = QLocalSocket()
    try:
        socket.connectToServer(name)
        if not socket.waitForConnected(600):
            return False
        socket.write((command + "\n").encode("utf-8"))
        socket.flush()
        socket.waitForBytesWritten(600)
        socket.disconnectFromServer()
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        try:
            socket.abort()
        except Exception:  # noqa: BLE001
            pass


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    start_minimized = "--minimized" in argv or "--hidden" in argv

    config.ensure_data_dirs()
    config.setup_logging()
    config.install_exception_hooks()
    logger.info("========== %s v%s 启动 ==========", APP_NAME, APP_VERSION)
    logger.info("数据目录: %s", config.get_data_dir())

    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setOrganizationName("CaseDeadline")
    app.setApplicationVersion(APP_VERSION)
    app.setStyle("Fusion")
    if sys.platform != "darwin":
        # macOS 的 Dock / 切换器图标由应用包内 app.icns 直接提供（含 1024px 高清代表），
        # 运行时用 QIcon 覆盖会被系统低分辨率上采样而发糊，因此仅在非 macOS 平台设置。
        app.setWindowIcon(create_app_icon(128))
    app.setQuitOnLastWindowClosed(False)

    # ---------------- 单实例锁 ----------------
    lock = QLockFile(str(config.lock_path()))
    lock.setStaleLockTime(15000)
    if not lock.tryLock(120):
        logger.info("检测到已有实例在运行，尝试唤醒已有窗口")
        server_name = _server_name()
        notified = _notify_existing_instance(
            server_name, "check" if start_minimized else "show"
        )
        if not notified and not start_minimized:
            QMessageBox.information(
                None,
                APP_DISPLAY_NAME,
                "案件期限提醒已在运行中。\n请查看系统托盘 / 菜单栏图标，或稍候重试。",
            )
        return 0

    # ---------------- 数据库初始化 ----------------
    try:
        db.init_db()
    except Exception as exc:  # noqa: BLE001
        logger.exception("数据库初始化失败")
        QMessageBox.critical(
            None,
            APP_DISPLAY_NAME,
            f"数据库初始化失败，程序无法启动：\n{exc}\n\n请检查数据目录权限：{config.get_data_dir()}",
        )
        lock.unlock()
        return 1

    # ---------------- 主窗口 ----------------
    try:
        window = MainWindow(start_minimized=start_minimized)
    except Exception as exc:  # noqa: BLE001
        logger.exception("主窗口初始化失败")
        QMessageBox.critical(None, APP_DISPLAY_NAME, f"主窗口初始化失败：\n{exc}")
        lock.unlock()
        return 1

    # ---------------- 本地套接字：接收第二实例的唤醒信号 ----------------
    server_name = _server_name()
    server = QLocalServer()
    try:
        QLocalServer.removeServer(server_name)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(server_name):
            logger.warning("本地唤醒服务监听失败（不影响单实例与提醒）: %s", server.errorString())
        else:
            def _on_new_connection() -> None:
                while server.hasPendingConnections():
                    sock = server.nextPendingConnection()
                    if sock is None:
                        continue
                    data = b""
                    try:
                        if sock.waitForReadyRead(200):
                            data = bytes(sock.readAll())
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        sock.disconnectFromServer()
                        sock.deleteLater()
                    except Exception:  # noqa: BLE001
                        pass
                    if b"check" in data:
                        QTimer.singleShot(0, window._manual_check)
                    else:
                        QTimer.singleShot(0, window.show_from_tray)

            server.newConnection.connect(_on_new_connection)
    except Exception:  # noqa: BLE001
        logger.exception("初始化本地唤醒服务失败")

    app.aboutToQuit.connect(window.shutdown)

    if start_minimized and window.tray_available:
        logger.info("后台静默启动（开机自启模式）")
    else:
        window.show()
        window.raise_()
        window.activateWindow()

    # 启动权限检测：主窗口/托盘初始化完成后执行（均为开启时静默）
    QTimer.singleShot(250, window.maybe_show_permission_guide)

    exit_code = 0
    try:
        exit_code = app.exec()
    except Exception:  # noqa: BLE001
        logger.exception("事件循环异常退出")
        exit_code = 1
    finally:
        try:
            window.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            server.close()
            QLocalServer.removeServer(server_name)
        except Exception:  # noqa: BLE001
            pass
        try:
            lock.unlock()
        except Exception:  # noqa: BLE001
            pass
        logger.info("========== 程序退出（code=%s） ==========", exit_code)
    return int(exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
