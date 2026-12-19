"""RDP 工作台主窗口：分组侧边栏、多标签 RDP 会话、一键截图与配置管理。"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import os
import time
from pathlib import Path

from PyQt6.QtCore import (
    QAbstractNativeEventFilter, QByteArray, QEvent, QPoint, QSize, Qt, QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import QGuiApplication, QImage, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QMainWindow, QMenu,
    QPushButton, QScrollArea, QStackedLayout, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from config_store import Config, Connection, APP_DISPLAY_NAME, resource_path
from dialogs import (
    ConfirmDialog, ConnectionDialog, GroupDialog, PasswordDialog, SettingsDialog,
)
from icons import make_app_icon, make_icon, make_status_icon
from rdp_session import DEFAULT_DESKTOP_HEIGHT, DEFAULT_DESKTOP_WIDTH, RdpSession
from styles import (
    build_palette, build_stylesheet, is_dark_theme, resolve_theme,
    set_current_theme, theme_color,
)
from widgets import EmptyState, SessionOverlay, Sidebar, TabListPanel, Toast
from win32_utils import (
    MOD_NOREPEAT, capture_window, client_to_screen, enable_dark_titlebar,
    force_foreground, is_foreground, normalize_hotkey, parse_hotkey, user32,
)

HOTKEY_ID = 0x5250
FULLSCREEN_HOTKEY_ID = 0x5251
VK_F11 = 0x7A
WM_HOTKEY = 0x0312

_SHUTTER_WAV_PATH: str | None = None


def _find_system_shutter_sound() -> str | None:
    """查找系统自带的相机快门音效。"""
    import glob

    windir = os.environ.get("WINDIR", r"C:\Windows")
    patterns = [
        os.path.join(
            windir, "SystemApps", "MicrosoftWindows.Client.Core_*",
            "ScreenClipping", "Assets", "Sounds", "camerashutter.wav",
        ),
        os.path.join(
            windir, "SystemApps", "Microsoft.WindowsCamera_*",
            "Assets", "Sounds", "camerashutter.wav",
        ),
        os.path.join(
            windir, "SystemApps", "*Camera*", "**", "camerashutter.wav",
        ),
        os.path.join(windir, "Media", "camerashutter.wav"),
        os.path.join(windir, "Media", "Windows Camera Shutter.wav"),
    ]
    for pattern in patterns:
        matches = sorted(glob.glob(pattern, recursive=True), reverse=True)
        for path in matches:
            if os.path.isfile(path):
                return path
    return None


def _shutter_wav_path() -> str:
    """优先使用内置快门音效，找不到时回退到系统音效或内置合成音效。"""
    global _SHUTTER_WAV_PATH
    if _SHUTTER_WAV_PATH and os.path.exists(_SHUTTER_WAV_PATH):
        return _SHUTTER_WAV_PATH
    bundled = resource_path("assets/shutter.wav")
    if bundled.is_file():
        _SHUTTER_WAV_PATH = str(bundled)
        return _SHUTTER_WAV_PATH
    system_sound = _find_system_shutter_sound()
    if system_sound:
        _SHUTTER_WAV_PATH = system_sound
        return system_sound
    import io
    import math
    import random
    import struct
    import tempfile
    import wave

    sample_rate = 44100
    duration = 0.16
    frames = int(sample_rate * duration)
    rng = random.Random(42)
    samples = []
    for i in range(frames):
        t = i / sample_rate
        if t < 0.018:
            env = (1 - t / 0.018) ** 2
            value = rng.uniform(-1, 1) * env
        elif 0.055 <= t < 0.105:
            dt = t - 0.055
            env = (1 - dt / 0.05) ** 2
            value = (
                rng.uniform(-1, 1) * 0.9
                + 0.25 * math.sin(2 * math.pi * 1800 * dt)
            ) * env
        else:
            value = 0.0
        samples.append(int(max(-1.0, min(1.0, value)) * 0.6 * 32767))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(struct.pack("<" + "h" * len(samples), *samples))
    path = os.path.join(tempfile.gettempdir(), "rdpworkbench_shutter.wav")
    with open(path, "wb") as fh:
        fh.write(buf.getvalue())
    _SHUTTER_WAV_PATH = path
    return path


def _play_shutter_sound() -> None:
    try:
        import winsound

        winsound.PlaySound(
            _shutter_wav_path(),
            winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
        )
    except Exception:
        pass


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        try:
            if bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = ctypes.cast(int(message), ctypes.POINTER(wt.MSG)).contents
                if msg.message == WM_HOTKEY and int(msg.wParam) in (
                    HOTKEY_ID, FULLSCREEN_HOTKEY_ID,
                ):
                    self._callback(int(msg.wParam))
                    return True, 0
        except Exception:
            pass
        return False, 0


class SessionPage(QWidget):
    """一个标签页：底层是原生 RDP 子窗口容器，上层是连接中/断开提示层。"""

    reconnect_requested = pyqtSignal()
    close_requested = pyqtSignal()

    def __init__(self, conn: Connection, group_name: str, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.group_name = group_name
        self._session: RdpSession | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.stack = QStackedLayout()
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.stack.setStackingMode(QStackedLayout.StackingMode.StackOne)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("RdpScroll")
        self.scroll.setWidgetResizable(False)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.scroll.setStyleSheet(
            "QScrollArea#RdpScroll { background-color: #000000; border: none; }"
            "QScrollArea#RdpScroll > QWidget { background-color: #000000; }"
            "QScrollArea#RdpScroll > QWidget > QWidget { background-color: #000000; }"
        )
        self.container = QWidget()
        self.container.setObjectName("RdpContainer")
        self.container.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.container.setStyleSheet("background-color: #000000;")
        self.container.setAutoFillBackground(True)
        self.container.setFixedSize(DEFAULT_DESKTOP_WIDTH, DEFAULT_DESKTOP_HEIGHT)
        self.scroll.setWidget(self.container)
        self.overlay = SessionOverlay(self)
        self.stack.addWidget(self.scroll)
        self.stack.addWidget(self.overlay)
        layout.addLayout(self.stack)

        self.overlay.reconnect_requested.connect(self.reconnect_requested.emit)
        self.overlay.close_requested.connect(self.close_requested.emit)
        self.container.installEventFilter(self)
        self.show_connecting()

    def container_hwnd(self) -> int:
        return int(self.container.winId())

    def set_desktop_size(self, width: int, height: int) -> None:
        """固定远程桌面的像素尺寸，窗口缩放时仅通过滚动条平移，不再缩放内容。"""
        width = max(640, int(width))
        height = max(480, int(height))
        ratio = float(self.devicePixelRatioF() or 1.0)
        logical_w = max(1, int(round(width / ratio)))
        logical_h = max(1, int(round(height / ratio)))
        if self.container.width() == logical_w and self.container.height() == logical_h:
            return
        self.container.setFixedSize(logical_w, logical_h)

    def show_connecting(self) -> None:
        self.stack.setCurrentWidget(self.overlay)
        self.overlay.show_connecting(self.conn, self.group_name)

    def show_rdp(self) -> None:
        self.stack.setCurrentWidget(self.scroll)

    def show_disconnected(self, message: str = "", title: str = "连接已断开") -> None:
        self.stack.setCurrentWidget(self.overlay)
        self.overlay.show_disconnected(self.conn, self.group_name, message, title)

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.container and event.type() == QEvent.Type.Resize:
            window = self.window()
            if self._session is not None and not getattr(window, "_suppress_session_fit", False):
                self._session.fit_to_container()
        return super().eventFilter(obj, event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = Config.load()
        # 启动时默认收起所有分组
        for group in self.config.groups:
            group.collapsed = True
        self.sessions: dict[str, RdpSession] = {}
        self.pages: dict[str, SessionPage] = {}
        self.states: dict[str, str] = {}
        self.ever_connected: set[str] = set()
        self._last_active_at: dict[str, float] = {}
        self.active_conn_id: str | None = None
        self.selected_conn_id: str | None = None
        self._capture_pending = False
        self._closing = False
        self._hotkey_registered = False
        self._hotkey_filter: HotkeyFilter | None = None
        self._hotkey_retry = 0
        self._hotkey_failed = False
        self.config.screenshot_hotkey = normalize_hotkey(self.config.screenshot_hotkey)
        self._theme_mode = self.config.theme or "auto"
        self._applied_theme = ""
        self._theme_timer: QTimer | None = None
        self._batch_open_queue: list[str] = []
        self._batch_open_timer: QTimer | None = None
        self._batch_open_count = 0
        self._fullscreen = False
        self._fullscreen_hotkey_registered = False
        self._fullscreen_hotkey_retry = 0
        self._was_maximized = False
        self._fullscreen_shortcut: QShortcut | None = None
        self._panels_hidden = False
        self._panels_shortcut: QShortcut | None = None
        self._suppress_session_fit = False

        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setWindowIcon(make_app_icon())
        self.setMinimumSize(700, 640)
        self.resize(1280, 800)
        if not self._restore_geometry():
            self._fit_initial_size()

        # 先应用主题，确保后续构建的控件使用正确的明暗配色
        self._apply_theme(self._theme_mode, force=True)
        self._build_ui()
        self._connect_signals()
        self._install_hotkey_filter()
        self._refresh_sidebar()
        self._update_empty_state()
        self._update_action_states()
        self._update_status()
        self._update_hotkey_texts()
        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(30000)
        self._theme_timer.timeout.connect(self._check_auto_theme)
        self._theme_timer.start()
        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(30000)
        self._idle_timer.timeout.connect(self._check_idle_tabs)
        self._idle_timer.start()
        self._batch_open_timer = QTimer(self)
        self._batch_open_timer.setInterval(250)
        self._batch_open_timer.timeout.connect(self._open_next_batch_connection)

    # ------------------------------------------------------------------ 界面搭建
    def _restore_geometry(self) -> bool:
        data = self.config.window_geometry
        if not data:
            return False
        try:
            return bool(self.restoreGeometry(QByteArray.fromBase64(data.encode("ascii"))))
        except Exception:
            return False

    def _local_desktop_size(self) -> tuple[int, int]:
        """获取当前屏幕的物理分辨率，用于设置远程桌面分辨率。"""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return DEFAULT_DESKTOP_WIDTH, DEFAULT_DESKTOP_HEIGHT
        size = screen.size()
        ratio = float(screen.devicePixelRatio() or 1.0)
        return (
            max(640, int(round(size.width() * ratio))),
            max(480, int(round(size.height() * ratio))),
        )

    def _dpi_scale_factors(self) -> tuple[int, int]:
        """根据本机显示缩放比例计算远程桌面的文本与设备缩放因子。"""
        ratio = float(self.devicePixelRatioF() or 1.0)
        percent = int(round(ratio * 100))
        if percent <= 100:
            return 100, 100
        if percent < 150:
            return 125, 140
        if percent < 200:
            return 150, 140
        return 200, 180

    def _available_desktop_size(self) -> tuple[int, int]:
        """按当前远程显示区域大小计算远程桌面分辨率，保证完整显示且不拉伸。"""
        ratio = float(self.devicePixelRatioF() or 1.0)
        width = self.stack.width()
        height = self.stack.height()
        if width <= 0 or height <= 0:
            return self._local_desktop_size()
        return (
            max(640, int(round(width * ratio))),
            max(480, int(round(height * ratio))),
        )

    def _fit_initial_size(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        width = min(1880, max(1000, avail.width() - 40))
        height = min(1040, max(640, avail.height() - 60))
        self.resize(width, height)
        self.move(
            avail.x() + max(0, (avail.width() - width) // 2),
            avail.y() + max(0, (avail.height() - height) // 2),
        )

    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("Root")
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.sidebar = Sidebar(root)
        root_layout.addWidget(self.sidebar)

        right = QWidget(root)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        body = QWidget(right)
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # 左侧纵向标签列表（含关闭全部）
        self.tab_bar = TabListPanel(body)
        self.tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.close_all_btn = self.tab_bar.close_all_btn
        body_layout.addWidget(self.tab_bar)

        content = QWidget(body)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # 顶部操作按钮
        self.topbar = QWidget(content)
        self.topbar.setObjectName("TopBar")
        self.topbar.setFixedHeight(58)
        top_layout = QGridLayout(self.topbar)
        top_layout.setContentsMargins(12, 6, 12, 7)
        top_layout.setHorizontalSpacing(8)
        top_layout.setColumnStretch(0, 1)
        top_layout.setColumnStretch(1, 1)
        top_layout.setColumnStretch(2, 1)

        self.panels_btn = QPushButton("收起侧栏", self.topbar)
        self.panels_btn.setObjectName("GhostButton")
        self.panels_btn.setIcon(make_icon("chevron-left", theme_color("icon"), 16))
        self.panels_btn.setIconSize(QSize(16, 16))
        self.panels_btn.setToolTip("收起 / 展开左侧连接栏（Ctrl+B）")
        self.panels_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        top_layout.addWidget(
            self.panels_btn, 0, 0,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )

        self.fullscreen_btn = QPushButton("全屏", self.topbar)
        self.fullscreen_btn.setObjectName("GhostButton")
        self.fullscreen_btn.setIcon(make_icon("monitor", theme_color("icon"), 16))
        self.fullscreen_btn.setIconSize(QSize(16, 16))
        self.fullscreen_btn.setToolTip("全屏显示当前远程桌面，快捷键 F11")
        self.fullscreen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        top_layout.addWidget(
            self.fullscreen_btn, 0, 1,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        )

        right_actions = QWidget(self.topbar)
        actions_layout = QHBoxLayout(right_actions)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        actions_layout.setSpacing(8)

        self.screenshot_btn = QPushButton("一键截图", right_actions)
        self.screenshot_btn.setObjectName("PrimaryButton")
        self.screenshot_btn.setIcon(make_icon("camera", theme_color("accent_text"), 17))
        self.screenshot_btn.setIconSize(QSize(17, 17))
        self.screenshot_btn.setToolTip("截取当前远程桌面标签页")
        self.screenshot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        actions_layout.addWidget(self.screenshot_btn)

        self.folder_btn = QToolButton(right_actions)
        self.folder_btn.setIcon(make_icon("folder", theme_color("icon"), 18))
        self.folder_btn.setIconSize(QSize(18, 18))
        self.folder_btn.setFixedSize(34, 34)
        self.folder_btn.setToolTip("打开当前连接截图目录，无连接时打开截图根目录")
        self.folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        actions_layout.addWidget(self.folder_btn)
        top_layout.addWidget(
            right_actions, 0, 2,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        content_layout.addWidget(self.topbar)

        # 内容区
        self.stack = QStackedWidget(content)
        self.empty_state = EmptyState(self.stack)
        self.stack.addWidget(self.empty_state)
        content_layout.addWidget(self.stack, 1)

        # 最大化/全屏时悬浮在远程桌面右上角的透明截图按钮
        self.floating_capture_btn = QPushButton("一键截图", self)
        self.floating_capture_btn.setObjectName("FloatingCaptureButton")
        self.floating_capture_btn.setIcon(make_icon("camera", "#E6EDF7", 16))
        self.floating_capture_btn.setIconSize(QSize(16, 16))
        self.floating_capture_btn.setFixedSize(104, 34)
        self.floating_capture_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.floating_capture_btn.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.floating_capture_btn.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True
        )
        self.floating_capture_btn.setAttribute(
            Qt.WidgetAttribute.WA_ShowWithoutActivating, True
        )
        self.floating_capture_btn.clicked.connect(self.take_screenshot)
        self.floating_capture_btn.hide()

        # 全屏时悬浮在右上角的退出全屏按钮，替代易冲突的全局 ESC 热键
        self.floating_exit_btn = QPushButton("退出全屏", self)
        self.floating_exit_btn.setObjectName("FloatingExitButton")
        self.floating_exit_btn.setIcon(make_icon("chevron-left", "#E6EDF7", 16))
        self.floating_exit_btn.setIconSize(QSize(16, 16))
        self.floating_exit_btn.setFixedSize(104, 34)
        self.floating_exit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.floating_exit_btn.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.floating_exit_btn.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True
        )
        self.floating_exit_btn.setAttribute(
            Qt.WidgetAttribute.WA_ShowWithoutActivating, True
        )
        self.floating_exit_btn.clicked.connect(self.exit_fullscreen)
        self.floating_exit_btn.hide()

        body_layout.addWidget(content, 1)
        right_layout.addWidget(body, 1)

        # 底部状态栏
        self.footer = QWidget(right)
        self.footer.setObjectName("FooterBar")
        self.footer.setFixedHeight(30)
        footer_layout = QHBoxLayout(self.footer)
        footer_layout.setContentsMargins(14, 0, 14, 0)
        footer_layout.setSpacing(10)
        self.status_label = QLabel("", self.footer)
        self.status_label.setObjectName("FooterText")
        footer_layout.addWidget(self.status_label, 1)
        right_layout.addWidget(self.footer)

        root_layout.addWidget(right, 1)
        self.toast = Toast(self)

    def _connect_signals(self) -> None:
        self.sidebar.connection_selected.connect(self._on_connection_selected)
        self.sidebar.connection_activated.connect(self.open_connection)
        self.sidebar.new_connection_requested.connect(lambda: self.add_connection_dialog())
        self.sidebar.new_group_requested.connect(self.add_group_dialog)
        self.sidebar.new_connection_in_group_requested.connect(
            lambda gid: self.add_connection_dialog(gid)
        )
        self.sidebar.new_subgroup_requested.connect(self.add_group_dialog)
        self.sidebar.open_group_connections_requested.connect(self.open_group_connections)
        self.sidebar.edit_connection_requested.connect(self.edit_connection_dialog)
        self.sidebar.delete_connection_requested.connect(self.delete_connection)
        self.sidebar.move_connection_requested.connect(self.move_connection)
        self.sidebar.delete_connections_requested.connect(self.delete_connections)
        self.sidebar.move_connections_requested.connect(self.move_connections)
        self.sidebar.connection_reorder_requested.connect(self.reorder_connection)
        self.sidebar.group_move_requested.connect(self.move_group)
        self.sidebar.edit_group_requested.connect(self.edit_group_dialog)
        self.sidebar.delete_group_requested.connect(self.delete_group)
        self.sidebar.group_collapsed_changed.connect(self._on_group_collapsed_changed)
        self.sidebar.collapse_all_groups_requested.connect(self.collapse_all_groups)
        self.sidebar.group_completed_requested.connect(self.set_group_completed)
        self.sidebar.connection_deselected.connect(self._on_connection_deselected)
        self.sidebar.settings_requested.connect(self.open_settings)

        self.empty_state.new_connection_requested.connect(lambda: self.add_connection_dialog())
        self.empty_state.new_group_requested.connect(self.add_group_dialog)

        self.tab_bar.currentChanged.connect(self._on_current_tab_changed)
        self.tab_bar.tabCloseRequested.connect(self.close_tab)
        self.tab_bar.tabDoubleClicked.connect(self._on_tab_double_clicked)
        self.tab_bar.customContextMenuRequested.connect(self._show_tab_menu)

        self.close_all_btn.clicked.connect(self.close_all_tabs)
        self.panels_btn.clicked.connect(self.toggle_side_panels)
        self.fullscreen_btn.clicked.connect(self.enter_fullscreen)
        self.screenshot_btn.clicked.connect(self.take_screenshot)
        self.folder_btn.clicked.connect(self.open_screenshot_dir)

    # ------------------------------------------------------------------ 主题
    def _apply_theme(self, mode: str, force: bool = False) -> None:
        mode = mode if mode in ("auto", "light", "dark") else "auto"
        self._theme_mode = mode
        resolved = resolve_theme(mode)
        if not force and resolved == self._applied_theme:
            return
        self._applied_theme = resolved
        set_current_theme(resolved)
        app = QApplication.instance()
        if app is not None:
            app.setPalette(build_palette(resolved))
            app.setStyleSheet(build_stylesheet(resolved))
        if hasattr(self, "toast"):
            self.toast.dismiss()
        if hasattr(self, "sidebar"):
            self.sidebar.apply_theme()
        if hasattr(self, "tab_bar"):
            self.tab_bar.apply_theme()
        if hasattr(self, "empty_state"):
            self.empty_state.apply_theme()
        self._update_theme_icons()
        for page in getattr(self, "pages", {}).values():
            overlay = getattr(page, "overlay", None)
            if overlay is not None and hasattr(overlay, "apply_theme"):
                overlay.apply_theme()
        if self.isVisible():
            enable_dark_titlebar(int(self.winId()), dark=is_dark_theme())

    def _update_theme_icons(self) -> None:
        if not hasattr(self, "close_all_btn"):
            return
        icon_color = theme_color("icon")
        self.close_all_btn.setIcon(make_icon("close", icon_color, 16))
        self.panels_btn.setIcon(make_icon(
            "chevron-right" if self._panels_hidden else "chevron-left",
            icon_color, 16,
        ))
        self.fullscreen_btn.setIcon(make_icon("monitor", icon_color, 16))
        self.screenshot_btn.setIcon(make_icon("camera", theme_color("accent_text"), 17))
        self.folder_btn.setIcon(make_icon("folder", icon_color, 18))

    def _check_auto_theme(self) -> None:
        if self._closing or self._theme_mode != "auto":
            return
        if resolve_theme("auto") != self._applied_theme:
            self._apply_theme("auto")

    # ------------------------------------------------------------------ 全局快捷键
    def _install_hotkey_filter(self) -> None:
        self._hotkey_filter = HotkeyFilter(self._on_hotkey)
        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._hotkey_filter)
        self._fullscreen_shortcut = QShortcut(QKeySequence("F11"), self)
        self._fullscreen_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._fullscreen_shortcut.activated.connect(self.toggle_fullscreen)
        self._panels_shortcut = QShortcut(QKeySequence("Ctrl+B"), self)
        self._panels_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._panels_shortcut.activated.connect(self.toggle_side_panels)

    def _register_hotkey(self) -> None:
        if self._hotkey_registered:
            return
        hotkey = normalize_hotkey(self.config.screenshot_hotkey)
        parsed = parse_hotkey(hotkey)
        if parsed is None:
            return
        modifiers, vk = parsed
        ok = user32.RegisterHotKey(
            int(self.winId()), HOTKEY_ID, modifiers | MOD_NOREPEAT, vk,
        )
        self._hotkey_registered = bool(ok)
        if ok:
            self._hotkey_retry = 0
            self._hotkey_failed = False
            self._update_hotkey_texts()
            return
        # 极少数情况下窗口句柄尚未稳定，重试几次；仍失败则提示使用按钮。
        self._hotkey_retry += 1
        if self._hotkey_retry <= 5:
            QTimer.singleShot(300, self._register_hotkey)
        else:
            self._hotkey_failed = True
            self._update_hotkey_texts()
            if hasattr(self, "toast"):
                self.toast.popup(
                    f"快捷键 {hotkey} 注册失败，可能被其他程序占用", "warning", 3200,
                )

    def _unregister_hotkey(self) -> None:
        if self._hotkey_registered:
            try:
                user32.UnregisterHotKey(int(self.winId()), HOTKEY_ID)
            except Exception:
                pass
            self._hotkey_registered = False

    def _reregister_hotkey(self) -> None:
        self._unregister_hotkey()
        self._hotkey_retry = 0
        self._hotkey_failed = False
        self._register_hotkey()
        self._update_hotkey_texts()

    def _update_hotkey_texts(self) -> None:
        hotkey = normalize_hotkey(self.config.screenshot_hotkey)
        if hasattr(self, "screenshot_btn"):
            self.screenshot_btn.setToolTip(f"截取当前远程桌面标签页（全局快捷键 {hotkey}）")
        if hasattr(self, "sidebar"):
            self.sidebar.set_hotkey_text(hotkey)
        if hasattr(self, "empty_state"):
            self.empty_state.set_hotkey_text(hotkey)

    def _on_hotkey(self, hotkey_id: int = HOTKEY_ID) -> None:
        if self._closing:
            return
        if hotkey_id == FULLSCREEN_HOTKEY_ID:
            self.toggle_fullscreen()
        else:
            self.take_screenshot()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        enable_dark_titlebar(int(self.winId()), dark=is_dark_theme())
        if not self._hotkey_registered:
            QTimer.singleShot(80, self._register_hotkey)
        if not self._fullscreen_hotkey_registered:
            QTimer.singleShot(80, self._register_fullscreen_hotkey)
        QTimer.singleShot(0, self._update_floating_buttons)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "toast"):
            self.toast.reposition()
        self._update_floating_buttons()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self._update_floating_buttons()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            QTimer.singleShot(0, self._update_floating_buttons)
            if self.isMaximized() and not self._fullscreen:
                QTimer.singleShot(220, self._sync_all_session_resolutions)

    def _sync_session_resolution(self, conn_id: str) -> None:
        if self._closing:
            return
        page = self.pages.get(conn_id)
        session = self.sessions.get(conn_id)
        if page is None or session is None or session.state != "connected":
            return
        width, height = self._available_desktop_size()
        page.set_desktop_size(width, height)
        session.resize_desktop(width, height)

    def _sync_all_session_resolutions(self) -> None:
        if self._closing:
            return
        for conn_id in list(self.sessions.keys()):
            self._sync_session_resolution(conn_id)

    def _update_floating_buttons(self) -> None:
        capture_btn = getattr(self, "floating_capture_btn", None)
        exit_btn = getattr(self, "floating_exit_btn", None)
        if capture_btn is None or exit_btn is None:
            return
        if hasattr(self, "screenshot_btn"):
            self.screenshot_btn.setVisible(True)
        base_visible = (
            not self._closing and self.isVisible() and not self.isMinimized()
        )
        conn_id = self.active_conn_id
        show_capture = (
            base_visible
            and self._fullscreen
            and conn_id in self.sessions
            and self.states.get(conn_id) == "connected"
        )
        show_exit = base_visible and self._fullscreen
        stack_tl = self.stack.mapToGlobal(QPoint(0, 0))
        right = stack_tl.x() + self.stack.width() - 16
        top = max(stack_tl.y() + 8, stack_tl.y() + 16)
        if show_capture:
            capture_btn.setEnabled(not self._capture_pending)
            capture_btn.move(
                max(stack_tl.x() + 8, right - capture_btn.width()), top,
            )
            if not capture_btn.isVisible():
                capture_btn.show()
            capture_btn.raise_()
        else:
            capture_btn.hide()
        if show_exit:
            center_x = stack_tl.x() + (self.stack.width() - exit_btn.width()) // 2
            exit_btn.move(max(stack_tl.x() + 8, center_x), top)
            if not exit_btn.isVisible():
                exit_btn.show()
            exit_btn.raise_()
        else:
            exit_btn.hide()

    # ------------------------------------------------------------------ 标签页辅助
    def _tab_index(self, conn_id: str) -> int:
        for i in range(self.tab_bar.count()):
            if self.tab_bar.tabData(i) == conn_id:
                return i
        return -1

    def _tab_tooltip(self, conn: Connection, state: str | None = None) -> str:
        group_name = self.config.group_name_for(conn)
        user = conn.username or "未指定用户名"
        if conn.domain:
            user = f"{conn.domain}\\{user}"
        port = f":{conn.port}" if int(conn.port or 3389) != 3389 else ""
        lines = [
            f"{conn.display_name}",
            f"分组：{group_name}",
            f"目标：{user}@{conn.host}{port}",
        ]
        if state == "connected":
            lines.append("状态：已连接")
        elif state == "connecting":
            lines.append("状态：正在连接")
        elif state == "disconnected":
            lines.append("状态：未连接")
        elif state == "suspended":
            lines.append("状态：已休眠（切换回来自动重连）")
        return "\n".join(lines)

    # ------------------------------------------------------------------ 会话管理
    def open_connection(
        self, conn_id: str, force_reconnect: bool = False,
        activate: bool = True, refresh_sidebar: bool = True,
    ) -> None:
        conn = self.config.connection_by_id(conn_id)
        if conn is None:
            return
        if conn_id in self.sessions:
            if not force_reconnect:
                self._activate_connection(conn_id)
                return
        # 没有保存密码时：优先沿用分组默认密码；否则弹窗询问
        password_override = None
        if not conn.password:
            _default_user, default_password = self.config.group_defaults(conn.group_id)
            if default_password:
                password_override = default_password
            else:
                result = PasswordDialog.get_password(
                    self, conn, self.config.group_name_for(conn),
                )
                if result is None:
                    return
                password, remember = result
                if remember:
                    conn.password = password
                    self.config.save()
                else:
                    password_override = password

        insert_at = self._tab_index(conn_id) if force_reconnect else -1
        if conn_id in self.sessions:
            self._close_session(conn_id, exit_fullscreen=False)

        desktop_w, desktop_h = self._available_desktop_size()
        desktop_scale, device_scale = self._dpi_scale_factors()
        page = SessionPage(conn, self.config.group_name_for(conn), self.stack)
        page.set_desktop_size(desktop_w, desktop_h)
        session = RdpSession(
            conn, desktop_w, desktop_h, self.config.clipboard_redirect,
            desktop_scale=desktop_scale, device_scale=device_scale,
            password_override=password_override, parent=self,
        )
        page._session = session
        session.state_changed.connect(self._on_session_state)
        session.error_occurred.connect(self._on_session_error)
        page.reconnect_requested.connect(
            lambda cid=conn_id: self.open_connection(cid, force_reconnect=True)
        )
        page.close_requested.connect(lambda cid=conn_id: self.close_connection_tab(cid))

        self.sessions[conn_id] = session
        self.pages[conn_id] = page
        self.states[conn_id] = "connecting"
        self.ever_connected.discard(conn_id)
        self.stack.addWidget(page)

        index = insert_at if 0 <= insert_at <= self.tab_bar.count() else self.tab_bar.count()
        index = self.tab_bar.insertTab(
            index, make_status_icon("connecting"), conn.display_name,
        )
        self.tab_bar.setTabData(index, conn_id)
        self.tab_bar.setTabToolTip(index, self._tab_tooltip(conn, "connecting"))
        if activate:
            self.tab_bar.setCurrentIndex(index)
        if refresh_sidebar:
            self._refresh_sidebar()
        if activate:
            self._on_current_tab_changed(self.tab_bar.currentIndex())

        # 确保原生容器句柄已创建后再启动宿主进程
        container_hwnd = page.container_hwnd()
        self._last_active_at[conn_id] = time.monotonic()
        session.start(container_hwnd)
        if force_reconnect:
            self.toast.popup(f"正在重新连接：{conn.display_name}", "info", 1600)

    def open_group_connections(self, group_id: str) -> None:
        """批量打开分组（含子分组）下尚未打开的链接，逐个错峰启动避免卡顿。"""
        group = self.config.group_by_id(group_id)
        if group is None:
            return
        connections = self.config.connections_in_group_tree(group_id)
        if not connections:
            self.toast.popup("该分组下没有链接", "info", 1800)
            return
        pending = [c.id for c in connections if c.id not in self.sessions]
        if not pending:
            self.toast.popup("该分组下的链接已全部打开", "info", 1800)
            return
        if self._batch_open_timer is None:
            self._batch_open_timer = QTimer(self)
            self._batch_open_timer.setInterval(250)
            self._batch_open_timer.timeout.connect(self._open_next_batch_connection)
        was_active = self._batch_open_timer.isActive()
        if not was_active:
            self._batch_open_count = 0
        self._batch_open_queue.extend(pending)
        self.toast.popup(f"正在批量打开 {len(pending)} 个链接…", "info", 2000)
        if not was_active:
            self._open_next_batch_connection()
            self._batch_open_timer.start()

    def _open_next_batch_connection(self) -> None:
        if self._closing:
            self._stop_batch_open()
            return
        # 有模态对话框（如询问密码）时先等待，避免连续弹出多个对话框
        if QApplication.activeModalWidget() is not None:
            return
        while self._batch_open_queue:
            conn_id = self._batch_open_queue.pop(0)
            if self.config.connection_by_id(conn_id) is None or conn_id in self.sessions:
                continue
            # 批量打开时后台建标签，不切换当前标签，也不重建侧边栏，避免界面卡顿
            activate = self.active_conn_id not in self.sessions
            self.open_connection(conn_id, activate=activate, refresh_sidebar=False)
            if conn_id in self.sessions:
                self._batch_open_count += 1
            return
        self._stop_batch_open()

    def _stop_batch_open(self) -> None:
        if self._batch_open_timer is not None:
            self._batch_open_timer.stop()
        self._batch_open_queue.clear()
        if self._closing:
            self._batch_open_count = 0
            return
        if self._batch_open_count > 0:
            count = self._batch_open_count
            self._batch_open_count = 0
            self.toast.popup(f"已批量打开 {count} 个链接", "success", 1800)

    def _activate_connection(self, conn_id: str) -> None:
        index = self._tab_index(conn_id)
        if index >= 0:
            if self.tab_bar.currentIndex() == index:
                self._on_current_tab_changed(index)
            else:
                self.tab_bar.setCurrentIndex(index)

    def _on_connection_selected(self, conn_id: str) -> None:
        """侧边栏单击选中连接（不打开），仅更新选中态和状态栏提示。"""
        if self.config.connection_by_id(conn_id) is None:
            return
        self.selected_conn_id = conn_id
        self._update_status()

    def _on_connection_deselected(self) -> None:
        self.selected_conn_id = None
        self._update_status()

    def _on_current_tab_changed(self, index: int) -> None:
        if self._closing:
            return
        conn_id = self.tab_bar.tabData(index) if index >= 0 else None
        if not conn_id or conn_id not in self.sessions:
            self.active_conn_id = None
            self.stack.setCurrentWidget(self.empty_state)
            if self.selected_conn_id and self.config.connection_by_id(self.selected_conn_id) is None:
                self.selected_conn_id = None
            self.sidebar.set_selected(self.selected_conn_id)
            for session in self.sessions.values():
                session.set_visible(False)
            self._update_action_states()
            self._update_status()
            return

        self.active_conn_id = conn_id
        self.selected_conn_id = conn_id
        page = self.pages[conn_id]
        session = self.sessions[conn_id]
        self._last_active_at[conn_id] = time.monotonic()
        self.stack.setCurrentWidget(page)
        self.sidebar.set_selected(conn_id)

        if session.state == "suspended":
            page.show_connecting()
            session.resume(page.container_hwnd())
        for cid, other in self.sessions.items():
            other.set_visible(cid == conn_id and other.state == "connected")
        if session.state == "connected":
            page.show_rdp()
            session.fit_to_container()
            QTimer.singleShot(80, session.focus)

        self._update_action_states()
        self._update_status()

    def _on_session_state(self, conn_id: str, state: str) -> None:
        if conn_id not in self.sessions or self._closing:
            return
        self.states[conn_id] = state
        conn = self.config.connection_by_id(conn_id)
        page = self.pages.get(conn_id)
        session = self.sessions.get(conn_id)
        index = self._tab_index(conn_id)
        if index >= 0:
            icon_state = (
                state if state in ("connected", "connecting", "disconnected", "suspended")
                else "idle"
            )
            self.tab_bar.setTabIcon(index, make_status_icon(icon_state))
            if conn is not None:
                self.tab_bar.setTabText(index, conn.display_name)
                self.tab_bar.setTabToolTip(index, self._tab_tooltip(conn, state))

        if page is not None and session is not None:
            if state == "connected":
                self.ever_connected.add(conn_id)
                page.show_rdp()
                if conn_id == self.active_conn_id:
                    session.fit_to_container()
                    session.set_visible(True)
                    QTimer.singleShot(80, session.focus)
                    if conn is not None:
                        self.toast.popup(f"已连接到 {conn.display_name}", "success", 1800)
                else:
                    session.set_visible(False)
                if self.isMaximized() or self._fullscreen:
                    QTimer.singleShot(120, lambda cid=conn_id: self._sync_session_resolution(cid))
            elif state == "connecting":
                page.show_connecting()
                session.set_visible(False)
            elif state == "suspended":
                page.show_disconnected(
                    "后台标签长时间未使用，已断开连接释放资源。切换到此标签会自动重新连接。",
                    "已休眠",
                )
                session.set_visible(False)
            elif state == "disconnected":
                was_connected = conn_id in self.ever_connected
                title = "连接已断开" if was_connected else "连接失败"
                default_msg = (
                    "远程会话已结束，可以重新连接或关闭标签。"
                    if was_connected
                    else "未能建立远程桌面连接，请检查 IP、端口、账号密码及网络后重试。"
                )
                message = session.error_message or default_msg
                page.show_disconnected(message, title)
                session.set_visible(False)
                if conn_id == self.active_conn_id and conn is not None:
                    self.toast.popup(
                        f"{title}：{conn.display_name}",
                        "warning" if was_connected else "error", 2800,
                    )

        self.sidebar.update_states(self.states)
        self._update_action_states()
        self._update_status()

    def _on_session_error(self, conn_id: str, message: str) -> None:
        if self._closing or conn_id not in self.sessions:
            return
        if conn_id == self.active_conn_id and message:
            self.toast.popup(f"连接提示：{message}", "warning", 2600)

    def _check_idle_tabs(self) -> None:
        """后台标签空闲超过设定时间后断开 RDP 宿主，释放内存和 CPU。"""
        if self._closing or self._capture_pending:
            return
        minutes = int(getattr(self.config, "background_suspend_minutes", 0) or 0)
        if minutes <= 0:
            return
        threshold = minutes * 60
        now = time.monotonic()
        for conn_id, session in list(self.sessions.items()):
            if conn_id == self.active_conn_id or session.state != "connected":
                continue
            last = self._last_active_at.get(conn_id)
            if last is None:
                self._last_active_at[conn_id] = now
                continue
            if now - last >= threshold:
                session.suspend()

    def _close_session(self, conn_id: str, exit_fullscreen: bool = True) -> None:
        self._close_sessions([conn_id], exit_fullscreen=exit_fullscreen)

    def _close_sessions(self, conn_ids: list[str], exit_fullscreen: bool = True) -> None:
        """批量关闭标签：一次性清理界面，只刷新一次侧边栏，避免逐个关闭造成卡顿。"""
        targets = [cid for cid in conn_ids if cid in self.sessions or cid in self.pages]
        if not targets:
            return
        target_set = set(targets)
        sessions: list[RdpSession] = []
        pages: list[SessionPage] = []
        for conn_id in targets:
            session = self.sessions.pop(conn_id, None)
            page = self.pages.pop(conn_id, None)
            self.states.pop(conn_id, None)
            self.ever_connected.discard(conn_id)
            self._last_active_at.pop(conn_id, None)
            if session is not None:
                sessions.append(session)
            if page is not None:
                pages.append(page)
        self.tab_bar.blockSignals(True)
        for i in range(self.tab_bar.count() - 1, -1, -1):
            if self.tab_bar.tabData(i) in target_set:
                self.tab_bar.removeTab(i)
        self.tab_bar.blockSignals(False)
        for session in sessions:
            try:
                session.close()
            except Exception:
                pass
        for page in pages:
            self.stack.removeWidget(page)
            page.deleteLater()
        if self.active_conn_id in target_set:
            self.active_conn_id = None
        self.sidebar.update_states(self.states)
        self._on_current_tab_changed(self.tab_bar.currentIndex())
        if exit_fullscreen and self._fullscreen and not self.sessions:
            self.exit_fullscreen()

    def _cancel_batch_open(self) -> None:
        if self._batch_open_timer is not None:
            self._batch_open_timer.stop()
        self._batch_open_queue.clear()
        self._batch_open_count = 0

    def close_tab(self, index: int) -> None:
        conn_id = self.tab_bar.tabData(index)
        if conn_id:
            self._close_session(conn_id)

    def close_connection_tab(self, conn_id: str) -> None:
        if conn_id in self.sessions:
            self._close_session(conn_id)

    def close_all_tabs(self) -> None:
        self._cancel_batch_open()
        self._close_sessions(list(self.sessions.keys()))

    def close_other_tabs(self, keep_conn_id: str) -> None:
        self._cancel_batch_open()
        self._close_sessions(
            [cid for cid in self.sessions.keys() if cid != keep_conn_id]
        )

    def _show_tab_menu(self, pos: QPoint) -> None:
        index = self.tab_bar.tabAt(pos)
        if index < 0:
            return
        conn_id = self.tab_bar.tabData(index)
        if not conn_id:
            return
        self.tab_bar.setCurrentIndex(index)
        menu = QMenu(self)
        icon_color = theme_color("icon")
        act_reconnect = menu.addAction(make_icon("refresh", icon_color, 15), "重新连接")
        act_fullscreen = menu.addAction(make_icon("monitor", icon_color, 15), "全屏显示")
        act_close = menu.addAction(make_icon("close", icon_color, 15), "关闭当前标签页")
        act_close_others = menu.addAction(make_icon("close", icon_color, 15), "关闭其他标签页")
        act_close_others.setEnabled(self.tab_bar.count() > 1)
        chosen = menu.exec(self.tab_bar.mapToGlobal(pos))
        if chosen == act_reconnect:
            self.open_connection(conn_id, force_reconnect=True)
        elif chosen == act_fullscreen:
            self.enter_fullscreen()
        elif chosen == act_close:
            self.close_connection_tab(conn_id)
        elif chosen == act_close_others:
            self.close_other_tabs(conn_id)

    # ------------------------------------------------------------------ 侧栏显示 / 全屏
    def toggle_side_panels(self) -> None:
        self._panels_hidden = not self._panels_hidden
        self._suppress_session_fit = True
        try:
            self._apply_panel_visibility()
            self._adjust_window_for_sidebar(self._panels_hidden)
        finally:
            self._suppress_session_fit = False
        QTimer.singleShot(0, self._fit_active_session)
        if self.isMaximized() and not self._fullscreen and self._panels_hidden:
            QTimer.singleShot(120, self._sync_all_session_resolutions)

    def _adjust_window_for_sidebar(self, collapsed: bool) -> None:
        """收起/展开连接栏时同步缩窄/放宽主窗口，保持右侧标签栏与远程窗口大小不变。"""
        if self._fullscreen or self.isMaximized() or self.isFullScreen():
            return
        delta = self.sidebar.width()
        if delta <= 0:
            return
        geom = self.geometry()
        if collapsed:
            new_width = max(self.minimumWidth(), geom.width() - delta)
            actual = geom.width() - new_width
            self.setGeometry(geom.x() + actual, geom.y(), new_width, geom.height())
        else:
            self.setGeometry(geom.x() - delta, geom.y(), geom.width() + delta, geom.height())

    def _apply_panel_visibility(self) -> None:
        show_sidebar = (not self._panels_hidden) and (not self._fullscreen)
        show_tabs = not self._fullscreen
        self.sidebar.setVisible(show_sidebar)
        self.tab_bar.setVisible(show_tabs)
        if hasattr(self, "panels_btn"):
            self.panels_btn.setText("展开侧栏" if self._panels_hidden else "收起侧栏")
            self.panels_btn.setIcon(make_icon(
                "chevron-right" if self._panels_hidden else "chevron-left",
                theme_color("icon"), 16,
            ))

    def toggle_fullscreen(self) -> None:
        if self._fullscreen:
            self.exit_fullscreen()
        else:
            self.enter_fullscreen()

    def _on_tab_double_clicked(self, conn_id: str) -> None:
        index = self._tab_index(conn_id)
        if index < 0:
            return
        self.tab_bar.setCurrentIndex(index)
        self.enter_fullscreen()

    def enter_fullscreen(self) -> None:
        if self._fullscreen:
            return
        if not self.active_conn_id or self.active_conn_id not in self.sessions:
            self.toast.popup("请先打开一个远程桌面标签", "warning", 2000)
            return
        self._fullscreen = True
        self._was_maximized = self.isMaximized()
        self._apply_panel_visibility()
        self.topbar.hide()
        self.footer.hide()
        self.showFullScreen()
        self._register_fullscreen_hotkey()
        QTimer.singleShot(120, self._fit_active_session)
        QTimer.singleShot(120, self._update_floating_buttons)
        QTimer.singleShot(220, self._sync_all_session_resolutions)
        self.toast.popup("已进入全屏，按 F11 或点击右上角按钮退出", "info", 1800)

    def exit_fullscreen(self) -> None:
        if not self._fullscreen:
            return
        self._fullscreen = False
        self._apply_panel_visibility()
        self.topbar.show()
        self.footer.show()
        if self._was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
        QTimer.singleShot(120, self._fit_active_session)
        QTimer.singleShot(120, self._update_floating_buttons)
        if self._was_maximized:
            QTimer.singleShot(220, self._sync_all_session_resolutions)
        self.toast.popup("已退出全屏", "info", 1500)

    def _fit_active_session(self) -> None:
        if self._closing:
            return
        conn_id = self.active_conn_id
        if not conn_id or conn_id not in self.sessions:
            return
        page = self.pages.get(conn_id)
        session = self.sessions.get(conn_id)
        if page is not None and session is not None:
            session.fit_to_container()

    def _register_fullscreen_hotkey(self) -> None:
        if self._fullscreen_hotkey_registered or self._closing:
            return
        try:
            ok = user32.RegisterHotKey(
                int(self.winId()), FULLSCREEN_HOTKEY_ID, MOD_NOREPEAT, VK_F11,
            )
        except Exception:
            ok = False
        if ok:
            self._fullscreen_hotkey_registered = True
            self._fullscreen_hotkey_retry = 0
            return
        # 窗口句柄尚未稳定时重试几次；注册失败时仍可使用 Qt 快捷键
        self._fullscreen_hotkey_retry += 1
        if self._fullscreen_hotkey_retry <= 5:
            QTimer.singleShot(300, self._register_fullscreen_hotkey)

    def _unregister_fullscreen_hotkey(self) -> None:
        if self._fullscreen_hotkey_registered:
            try:
                user32.UnregisterHotKey(int(self.winId()), FULLSCREEN_HOTKEY_ID)
            except Exception:
                pass
            self._fullscreen_hotkey_registered = False

    # ------------------------------------------------------------------ 一键截图
    def take_screenshot(self) -> None:
        if self._capture_pending or self._closing:
            return
        if QApplication.activeModalWidget() is not None:
            return
        conn_id = self.active_conn_id
        if not conn_id or conn_id not in self.sessions:
            self.toast.popup("请先打开一个远程桌面标签", "warning", 2200)
            return
        session = self.sessions[conn_id]
        conn = self.config.connection_by_id(conn_id)
        if conn is None:
            return
        if session.state != "connected":
            self.toast.popup("当前标签尚未连接，无法截图", "warning", 2200)
            return

        _play_shutter_sound()
        self._capture_pending = True
        self._update_action_states()
        # 截图区域与主窗口的 Toast 重叠，截图前先隐藏提示
        self.toast.dismiss()
        # 悬浮按钮不参与截图
        self.floating_capture_btn.hide()
        self.floating_exit_btn.hide()
        # 全局快捷键可能在其他程序前台时触发：先恢复并激活本程序
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        force_foreground(int(self.winId()))
        page = self.pages[conn_id]
        self.stack.setCurrentWidget(page)
        page.show_rdp()
        session.set_visible(True)
        session.fit_to_container()
        QApplication.processEvents()
        QTimer.singleShot(420, lambda: self._finish_screenshot(conn_id))

    def _finish_screenshot(self, conn_id: str) -> None:
        try:
            if self._closing or conn_id not in self.sessions:
                return
            session = self.sessions[conn_id]
            conn = self.config.connection_by_id(conn_id)
            if conn is None or not session.hwnd:
                self.toast.popup("截图失败：当前没有可截取的远程桌面窗口", "error", 2600)
                return

            hwnd = session.hwnd
            foreground = is_foreground(int(self.winId()))
            if not foreground:
                force_foreground(int(self.winId()))
                QApplication.processEvents()
                time.sleep(0.15)
                QApplication.processEvents()
                foreground = is_foreground(int(self.winId()))

            page = self.pages.get(conn_id)
            clip_rect = self._session_visible_rect(page) if page is not None else None
            image = capture_window(hwnd, prefer_screen=foreground, clip_rect=clip_rect)
            if image is None:
                self.toast.popup("截图失败：无法读取远程桌面画面", "error", 2600)
                return

            path = self.config.screenshot_path_for(conn)
            image.save(str(path), "PNG")
            if self.config.copy_to_clipboard:
                qimage = QImage(str(path))
                if not qimage.isNull():
                    QApplication.clipboard().setImage(qimage)

            self.status_label.setText(f"截图已保存 · {path}")
            self.status_label.setToolTip(str(path))
        except Exception as exc:
            self.toast.popup(f"截图失败：{exc}", "error", 3000)
        finally:
            self._capture_pending = False
            self._update_action_states()
            QTimer.singleShot(60, lambda cid=conn_id: self._restore_session_focus(cid))

    def _session_visible_rect(self, page: SessionPage) -> tuple[int, int, int, int] | None:
        """远程桌面在屏幕上的可见区域，避免滚动或窗口缩放时截到区域外的本机画面。"""
        viewport = page.scroll.viewport()
        if viewport.width() <= 0 or viewport.height() <= 0:
            return None
        ratio = float(self.devicePixelRatioF() or 1.0)
        top_left = viewport.mapTo(self, QPoint(0, 0))
        origin_x, origin_y = client_to_screen(int(self.winId()))
        left = origin_x + int(round(top_left.x() * ratio))
        top = origin_y + int(round(top_left.y() * ratio))
        right = left + int(round(viewport.width() * ratio))
        bottom = top + int(round(viewport.height() * ratio))
        return (left, top, right, bottom)

    def _restore_session_focus(self, conn_id: str) -> None:
        if self._closing or conn_id != self.active_conn_id:
            return
        session = self.sessions.get(conn_id)
        if session is None or session.state != "connected" or self.isMinimized():
            return
        force_foreground(int(self.winId()))
        session.focus()

    def open_screenshot_dir(self) -> None:
        conn_id = self.active_conn_id
        conn = self.config.connection_by_id(conn_id) if conn_id else None
        if conn is not None:
            directory = self.config.screenshot_dir_for(conn)
        else:
            directory = Path(self.config.screenshot_root).expanduser()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            os.startfile(str(directory))
        except Exception as exc:
            self.toast.popup(f"无法打开截图目录：{exc}", "error", 2800)

    # ------------------------------------------------------------------ 连接 / 分组管理
    def add_connection_dialog(self, group_id: str | None = None) -> None:
        if group_id is None:
            group_id = self.sidebar.selected_group_id()
            if group_id is None and self.selected_conn_id:
                conn = self.config.connection_by_id(self.selected_conn_id)
                group_id = conn.group_id if conn is not None else None
            if group_id is None and self.config.groups:
                group_id = self.config.groups[0].id
        dialog = ConnectionDialog(self, self.config, default_group_id=group_id)
        if dialog.exec() == ConnectionDialog.DialogCode.Accepted and dialog.data:
            data = dialog.data
            conn = self.config.add_connection(data)
            self.config.save()
            self._refresh_sidebar()
            self._update_empty_state()
            self.toast.popup(f"已创建连接：{conn.display_name}", "success", 1800)
            if data.get("connect_now"):
                QTimer.singleShot(0, lambda cid=conn.id: self.open_connection(cid))

    def edit_connection_dialog(self, conn_id: str) -> None:
        conn = self.config.connection_by_id(conn_id)
        if conn is None:
            return
        dialog = ConnectionDialog(self, self.config, connection=conn)
        if dialog.exec() != ConnectionDialog.DialogCode.Accepted or not dialog.data:
            return
        self.config.update_connection(conn_id, dialog.data)
        self.config.save()
        self._refresh_sidebar()
        index = self._tab_index(conn_id)
        if index >= 0:
            self.tab_bar.setTabText(index, conn.display_name)
            state = self.states.get(conn_id)
            self.tab_bar.setTabToolTip(index, self._tab_tooltip(conn, state))
        page = self.pages.get(conn_id)
        if page is not None:
            page.conn = conn
            page.group_name = self.config.group_name_for(conn)
            session = self.sessions.get(conn_id)
            if session is not None and session.state == "disconnected":
                page.show_disconnected(session.error_message or "", "连接已断开")
        self._update_status()
        if conn_id in self.sessions:
            self.toast.popup("连接信息已保存，重新连接后生效", "info", 2400)
        else:
            self.toast.popup("连接信息已保存", "success", 1800)

    def delete_connection(self, conn_id: str) -> None:
        conn = self.config.connection_by_id(conn_id)
        if conn is None:
            return
        message = (
            f"确定要删除连接「{conn.display_name}」（{conn.host}）吗？\n"
            "此操作不可撤销，已保存的截图文件不会受影响。"
        )
        if not ConfirmDialog.confirm(self, "删除连接", message, "删除", danger=True):
            return
        if conn_id in self.sessions:
            self._close_session(conn_id)
        self.config.delete_connection(conn_id)
        self.config.save()
        if self.selected_conn_id == conn_id:
            self.selected_conn_id = (
                self.active_conn_id if self.active_conn_id in self.sessions else None
            )
        self._refresh_sidebar()
        self._update_empty_state()
        self._update_status()
        self.toast.popup(f"已删除连接：{conn.display_name}", "info", 2000)

    def move_connection(self, conn_id: str, group_id: str) -> None:
        conn = self.config.connection_by_id(conn_id)
        group = self.config.group_by_id(group_id)
        if conn is None or group is None or conn.group_id == group_id:
            return
        old_group = self.config.group_name_for(conn)
        self.config.move_connection(conn_id, group_id)
        group.collapsed = False
        self.config.save()
        page = self.pages.get(conn_id)
        if page is not None:
            page.group_name = group.name
        index = self._tab_index(conn_id)
        if index >= 0:
            self.tab_bar.setTabToolTip(index, self._tab_tooltip(conn, self.states.get(conn_id)))
        self._refresh_sidebar()
        self._update_status()
        self.toast.popup(
            f"已将「{conn.display_name}」从 {old_group} 移动到 {group.name}", "success", 2200,
        )

    def delete_connections(self, conn_ids: list[str]) -> None:
        conns = [
            c for c in (self.config.connection_by_id(cid) for cid in conn_ids)
            if c is not None
        ]
        if not conns:
            return
        if len(conns) == 1:
            self.delete_connection(conns[0].id)
            return
        names = "、".join(f"「{c.display_name}」" for c in conns[:5])
        if len(conns) > 5:
            names += f" 等 {len(conns)} 个"
        message = (
            f"确定要删除选中的 {len(conns)} 个连接吗？\n{names}\n"
            "此操作不可撤销，已保存的截图文件不会受影响。"
        )
        if not ConfirmDialog.confirm(self, "批量删除连接", message, "删除", danger=True):
            return
        for conn in conns:
            if conn.id in self.sessions:
                self._close_session(conn.id)
            self.config.delete_connection(conn.id)
        self.config.save()
        if self.selected_conn_id and self.selected_conn_id in conn_ids:
            self.selected_conn_id = (
                self.active_conn_id if self.active_conn_id in self.sessions else None
            )
        self._refresh_sidebar()
        self._update_empty_state()
        self._update_status()
        self.toast.popup(f"已删除 {len(conns)} 个连接", "info", 2000)

    def move_connections(self, conn_ids: list[str], group_id: str) -> None:
        group = self.config.group_by_id(group_id)
        if group is None:
            return
        conns = [
            c for c in (self.config.connection_by_id(cid) for cid in conn_ids)
            if c is not None and c.group_id != group_id
        ]
        if not conns:
            return
        for conn in conns:
            self.config.move_connection(conn.id, group_id)
        group.collapsed = False
        self.config.save()
        for conn in conns:
            page = self.pages.get(conn.id)
            if page is not None:
                page.group_name = group.name
            index = self._tab_index(conn.id)
            if index >= 0:
                self.tab_bar.setTabToolTip(
                    index, self._tab_tooltip(conn, self.states.get(conn.id))
                )
        self._refresh_sidebar()
        self._update_status()
        self.toast.popup(
            f"已将 {len(conns)} 个连接移动到 {self.config.group_path_text(group_id)}",
            "success", 2200,
        )

    def add_group_dialog(self, parent_id: str | None = None) -> None:
        parent_group = self.config.group_by_id(parent_id) if parent_id else None
        dialog = GroupDialog(self, self.config, parent_group=parent_group)
        if dialog.exec() != GroupDialog.DialogCode.Accepted or not dialog.data:
            return
        data = dialog.data
        group = self.config.add_group(
            data["name"], data.get("username", ""), data.get("password", ""),
            parent_id=parent_group.id if parent_group else "",
        )
        if group is None:
            self.toast.popup("分组名称已存在", "warning", 2200)
            return
        if parent_group is not None:
            parent_group.collapsed = False
        self.config.save()
        self._refresh_sidebar()
        path_text = self.config.group_path_text(group.id)
        if group.username:
            self.toast.popup(
                f"已创建分组：{path_text}（默认账号：{group.username}）", "success", 2400,
            )
        else:
            self.toast.popup(f"已创建分组：{path_text}", "success", 2000)

    def collapse_all_groups(self) -> None:
        """一键折叠左侧所有分组。"""
        if not self.config.groups:
            return
        changed = False
        for group in self.config.groups:
            if not group.collapsed:
                group.collapsed = True
                changed = True
        if changed:
            self.config.save()
            self._refresh_sidebar()
        self.toast.popup("已关闭全部分组", "info", 1400)

    def set_group_completed(self, group_id: str, completed: bool) -> None:
        """将分组移入或移出左侧的「归档分组」区域。"""
        group = self.config.group_by_id(group_id)
        if group is None:
            return
        group.completed = bool(completed)
        self.config.save()
        self._refresh_sidebar()
        self.toast.popup(
            "已移入归档分组" if completed else "已移回常用分组", "info", 1600,
        )

    def reorder_connection(self, conn_id: str, target_id: str, position: str) -> None:
        conn = self.config.connection_by_id(conn_id)
        if conn is None:
            return
        if not self.config.move_connection_order(conn_id, target_id, position):
            return
        self.config.save()
        # 延迟到拖放事件结束后再重建侧边栏，避免在 dropEvent 中销毁接收控件
        QTimer.singleShot(0, self._refresh_sidebar)
        self.toast.popup(f"已调整连接顺序：{conn.display_name}", "success", 1400)

    def move_group(self, group_id: str, target_id: str, position: str) -> None:
        group = self.config.group_by_id(group_id)
        if group is None:
            return
        if not self.config.move_group(group_id, target_id, position):
            return
        self.config.save()
        # 延迟到拖放事件结束后再重建侧边栏，避免在 dropEvent 中销毁接收控件
        QTimer.singleShot(0, self._refresh_sidebar)
        self.toast.popup(f"已调整分组顺序：{group.name}", "success", 1600)

    def edit_group_dialog(self, group_id: str) -> None:
        group = self.config.group_by_id(group_id)
        if group is None:
            return
        dialog = GroupDialog(self, self.config, group=group)
        if dialog.exec() != GroupDialog.DialogCode.Accepted or not dialog.data:
            return
        data = dialog.data
        if not self.config.update_group(
            group_id, data["name"], data.get("username", ""), data.get("password", ""),
        ):
            self.toast.popup("保存失败：分组名称无效或已存在", "warning", 2200)
            return
        self.config.save()
        self._refresh_sidebar()
        for i in range(self.tab_bar.count()):
            cid = self.tab_bar.tabData(i)
            conn = self.config.connection_by_id(cid) if cid else None
            if conn is not None:
                self.tab_bar.setTabToolTip(i, self._tab_tooltip(conn, self.states.get(cid)))
        for cid, page in self.pages.items():
            conn = self.config.connection_by_id(cid)
            if conn is not None:
                page.group_name = self.config.group_name_for(conn)
        self._update_status()
        self.toast.popup(
            f"分组已更新：{self.config.group_path_text(group_id)}（默认账号密码仅对新建连接生效）",
            "success", 2600,
        )

    def delete_group(self, group_id: str) -> None:
        group = self.config.group_by_id(group_id)
        if group is None:
            return
        if len(self.config.groups) <= 1:
            self.toast.popup("至少需要保留一个分组", "warning", 2200)
            return
        conns = self.config.connections_in_group(group_id)
        children = self.config.child_groups(group_id)
        parent = self.config.group_by_id(group.parent_id) if group.parent_id else None
        message = f"确定要删除分组「{self.config.group_path_text(group_id)}」吗？"
        if conns or children:
            if parent is not None:
                target = f"上级分组「{parent.name}」"
            else:
                remaining_roots = [
                    g for g in self.config.groups if g.id != group_id and not g.parent_id
                ]
                target = f"分组「{remaining_roots[0].name}」" if remaining_roots else "其他分组"
            parts = []
            if conns:
                parts.append(f"组内 {len(conns)} 个连接将移动到{target}")
            if children:
                parts.append(f"组内 {len(children)} 个子分组将保留并上移")
            message += "\n" + "，".join(parts) + "，不会被删除。已保存的旧截图仍保留在原文件夹中。"
        if not ConfirmDialog.confirm(self, "删除分组", message, "删除分组", danger=True):
            return
        path_text = self.config.group_path_text(group_id)
        self.config.delete_group(group_id)
        self.config.save()
        self._refresh_sidebar()
        self._update_empty_state()
        for cid, page in self.pages.items():
            conn = self.config.connection_by_id(cid)
            if conn is not None:
                page.group_name = self.config.group_name_for(conn)
        self._update_status()
        self.toast.popup(f"已删除分组：{path_text}", "info", 2200)

    def _on_group_collapsed_changed(self, group_id: str, collapsed: bool) -> None:
        group = self.config.group_by_id(group_id)
        if group is not None:
            group.collapsed = bool(collapsed)
            try:
                self.config.save()
            except Exception:
                pass

    def open_settings(self) -> None:
        dialog = SettingsDialog(self, self.config)
        if dialog.exec() != SettingsDialog.DialogCode.Accepted or not dialog.data:
            return
        data = dialog.data
        old_hotkey = normalize_hotkey(self.config.screenshot_hotkey)
        imported = data.get("import_config")
        if imported is not None:
            for conn_id in list(self.sessions.keys()):
                self._close_session(conn_id)
            imported.screenshot_root = data["screenshot_root"]
            imported.clipboard_redirect = data["clipboard_redirect"]
            imported.copy_to_clipboard = data["copy_to_clipboard"]
            imported.theme = data.get("theme", imported.theme)
            imported.screenshot_hotkey = normalize_hotkey(
                data.get("screenshot_hotkey", imported.screenshot_hotkey)
            )
            imported.background_suspend_minutes = max(
                0, min(720, int(data.get("background_suspend_minutes", imported.background_suspend_minutes))),
            )
            self.config = imported
            self.selected_conn_id = None
            self.active_conn_id = None
            self.states.clear()
            self.ever_connected.clear()
            self.config.save()
            self._apply_theme(self.config.theme, force=True)
            if normalize_hotkey(self.config.screenshot_hotkey) != old_hotkey:
                self._reregister_hotkey()
            else:
                self._update_hotkey_texts()
            self._refresh_sidebar()
            self._update_empty_state()
            self._update_action_states()
            self._update_status()
            self.toast.popup("配置已导入", "success", 2200)
            return
        self.config.screenshot_root = data["screenshot_root"]
        self.config.clipboard_redirect = data["clipboard_redirect"]
        self.config.copy_to_clipboard = data["copy_to_clipboard"]
        self.config.theme = data.get("theme", self.config.theme)
        self.config.screenshot_hotkey = normalize_hotkey(
            data.get("screenshot_hotkey", self.config.screenshot_hotkey)
        )
        self.config.background_suspend_minutes = max(
            0, min(720, int(data.get("background_suspend_minutes", self.config.background_suspend_minutes))),
        )
        self.config.save()
        self._apply_theme(self.config.theme, force=True)
        if self.config.screenshot_hotkey != old_hotkey:
            self._reregister_hotkey()
        else:
            self._update_hotkey_texts()
        self.toast.popup("设置已保存", "success", 1800)

    # ------------------------------------------------------------------ 界面状态
    def _refresh_sidebar(self) -> None:
        if self.selected_conn_id and self.config.connection_by_id(self.selected_conn_id) is None:
            self.selected_conn_id = None
        self.sidebar.refresh(self.config, self.selected_conn_id, self.states)

    def _update_empty_state(self) -> None:
        self.empty_state.set_has_connections(bool(self.config.connections))

    def _update_action_states(self) -> None:
        has_active = self.active_conn_id in self.sessions
        self.fullscreen_btn.setEnabled(has_active)
        self.screenshot_btn.setEnabled(has_active and not self._capture_pending)
        self.close_all_btn.setEnabled(bool(self.sessions))
        self._update_floating_buttons()

    def _update_status(self) -> None:
        conn_id = self.active_conn_id
        selected = (
            self.config.connection_by_id(self.selected_conn_id)
            if self.selected_conn_id else None
        )
        if not conn_id or conn_id not in self.sessions:
            if selected is not None:
                group = self.config.group_name_for(selected)
                self.status_label.setText(f"已选择 · {selected.display_name}  ·  {group}")
            else:
                self.status_label.setText("")
            return
        conn = self.config.connection_by_id(conn_id)
        if conn is None:
            return
        if selected is not None and selected.id != conn_id:
            self.status_label.setText(
                f"已选择 · {selected.display_name}  ·  当前标签：{conn.display_name}"
            )
            return
        state = self.states.get(conn_id, "idle")
        group = self.config.group_name_for(conn)
        user = conn.username or "未指定用户名"
        target = f"{user}@{conn.host}"
        if state == "connected":
            self.status_label.setText(f"已连接 · {conn.display_name}  ·  {group}  ·  {target}")
        elif state == "connecting":
            self.status_label.setText(f"正在连接 · {conn.display_name}  ·  {target}")
        elif state == "disconnected":
            self.status_label.setText(f"未连接 · {conn.display_name}  ·  {target}")
        elif state == "suspended":
            self.status_label.setText(f"已休眠 · {conn.display_name}  ·  {target}")
        else:
            self.status_label.setText(f"就绪 · {conn.display_name}  ·  {target}")

    # ------------------------------------------------------------------ 退出
    def closeEvent(self, event) -> None:  # noqa: N802
        self._closing = True
        if hasattr(self, "floating_capture_btn"):
            self.floating_capture_btn.hide()
        if hasattr(self, "floating_exit_btn"):
            self.floating_exit_btn.hide()
        if self._theme_timer is not None:
            self._theme_timer.stop()
        if self._idle_timer is not None:
            self._idle_timer.stop()
        if self._batch_open_timer is not None:
            self._batch_open_timer.stop()
        self._batch_open_queue.clear()
        self._unregister_fullscreen_hotkey()
        if not self._fullscreen:
            if self._panels_hidden and not self.isMaximized():
                self._suppress_session_fit = True
                geom = self.geometry()
                delta = self.sidebar.width()
                self.setGeometry(
                    geom.x() - delta, geom.y(), geom.width() + delta, geom.height(),
                )
                self._panels_hidden = False
                self._suppress_session_fit = False
            try:
                self.config.window_geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
            except Exception:
                pass
        try:
            self.config.save()
        except Exception:
            pass
        self._unregister_hotkey()
        app = QApplication.instance()
        if app is not None and self._hotkey_filter is not None:
            try:
                app.removeNativeEventFilter(self._hotkey_filter)
            except Exception:
                pass
        for conn_id in list(self.sessions.keys()):
            session = self.sessions.get(conn_id)
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
        self.sessions.clear()
        super().closeEvent(event)
