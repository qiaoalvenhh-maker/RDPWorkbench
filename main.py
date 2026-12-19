"""RDP 工作台入口。"""

from __future__ import annotations

import ctypes
import sys
import time
import traceback
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _is_dll_lock_error(exc: BaseException) -> bool:
    """判断是否为杀毒软件/系统索引短暂占用解压出的 DLL 导致的加载失败。"""
    text = str(exc)
    lower = text.lower()
    return (
        "dll load failed" in lower
        or "winerror 32" in lower
        or "winerror 5" in lower
        or "另一个程序正在使用此文件" in text
        or "being used by another process" in lower
    )


def _load_runtime() -> None:
    """加载 PyQt6 与业务模块；首次启动 DLL 被短暂占用时自动重试。"""
    deadline = time.monotonic() + 30.0
    while True:
        try:
            from PyQt6.QtCore import Qt
            from PyQt6.QtGui import QFont, QPalette
            from PyQt6.QtWidgets import QApplication, QMessageBox

            from config_store import APP_DISPLAY_NAME, APP_NAME, Config, app_home
            from icons import make_app_icon
            from main_window import MainWindow
            from styles import (
                build_palette, build_stylesheet, resolve_theme, set_current_theme,
            )
            break
        except ImportError as exc:
            if not _is_dll_lock_error(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(0.3)

    globals().update({
        "Qt": Qt,
        "QFont": QFont,
        "QPalette": QPalette,
        "QApplication": QApplication,
        "QMessageBox": QMessageBox,
        "APP_DISPLAY_NAME": APP_DISPLAY_NAME,
        "APP_NAME": APP_NAME,
        "Config": Config,
        "app_home": app_home,
        "make_app_icon": make_app_icon,
        "MainWindow": MainWindow,
        "build_palette": build_palette,
        "build_stylesheet": build_stylesheet,
        "resolve_theme": resolve_theme,
        "set_current_theme": set_current_theme,
    })


def _dark_palette() -> QPalette:
    return build_palette("dark")


def _light_palette() -> QPalette:
    return build_palette("light")


def _install_excepthook() -> None:
    def hook(exc_type, exc_value, exc_tb):
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            log_dir = app_home() / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            with (log_dir / "error.log").open("a", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except Exception:
            pass
        try:
            if QApplication.instance() is not None:
                QMessageBox.critical(None, "程序错误", f"发生未处理的错误：\n{exc_value}")
        except Exception:
            pass

    sys.excepthook = hook


def main() -> int:
    _load_runtime()
    _install_excepthook()
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RDPWorkbench.App.1")
        except Exception:
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setOrganizationName("RDPWorkbench")
    app.setStyle("Fusion")
    initial_config = Config.load()
    resolved_theme = resolve_theme(initial_config.theme or "auto")
    set_current_theme(resolved_theme)
    app.setPalette(build_palette(resolved_theme))
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setWindowIcon(make_app_icon())
    app.setStyleSheet(build_stylesheet(resolved_theme))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
