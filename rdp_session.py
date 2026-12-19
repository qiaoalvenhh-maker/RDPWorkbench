"""单个 RDP 会话：启动原生宿主进程、嵌入窗口并同步连接状态。"""

from __future__ import annotations

import base64
import copy
import subprocess
import threading

from PyQt6.QtCore import QObject, pyqtSignal

from config_store import Connection, resource_path
from win32_utils import (
    embed_child, fit_child, focus_window, set_process_background_mode, show_child,
    user32,
)

# 远程服务器常见分辨率，固定请求 1920x1080 后由 RDP 控件等比缩放到窗口
DEFAULT_DESKTOP_WIDTH = 1920
DEFAULT_DESKTOP_HEIGHT = 1080


class RdpSession(QObject):
    state_changed = pyqtSignal(str, str)      # conn_id, state
    error_occurred = pyqtSignal(str, str)     # conn_id, message
    _line_received = pyqtSignal(int, str)     # generation, line（跨线程事件驱动）

    def __init__(
        self,
        connection: Connection,
        desktop_width: int = DEFAULT_DESKTOP_WIDTH,
        desktop_height: int = DEFAULT_DESKTOP_HEIGHT,
        clipboard_redirect: bool = True,
        password_override: str | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.conn = copy.copy(connection)
        self.conn_id = connection.id
        self.desktop_width = max(800, int(desktop_width))
        self.desktop_height = max(600, int(desktop_height))
        self.clipboard_redirect = clipboard_redirect
        self._password = password_override if password_override is not None else (connection.password or "")

        self.state = "idle"
        self.error_message = ""
        self.hwnd = 0
        self.proc: subprocess.Popen | None = None
        self._container_hwnd = 0
        self._embedded = False
        self._want_visible = False
        self._closing = False
        self._generation = 0
        self._background_mode: bool | None = None
        self._reader: threading.Thread | None = None
        self._line_received.connect(self._handle_line)

    # ------------------------------------------------------------------ 启动
    def start(self, container_hwnd: int) -> None:
        if self._closing:
            return
        if self.proc is not None and self.proc.poll() is None:
            return
        self._container_hwnd = int(container_hwnd or 0)
        exe = resource_path("native/rdp_host.exe")
        if not exe.exists():
            self._fail("找不到原生 RDP 宿主程序 rdp_host.exe")
            return

        args = [
            str(exe),
            "--title", self.conn.display_name,
            "--server", self.conn.host,
            "--port", str(int(self.conn.port or 3389)),
            "--username", self.conn.username or "",
            "--domain", self.conn.domain or "",
            "--desktop-width", str(self.desktop_width),
            "--desktop-height", str(self.desktop_height),
            "--clipboard", "1" if self.clipboard_redirect else "0",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.proc = subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                cwd=str(exe.parent),
                creationflags=creationflags,
                bufsize=0,
            )
        except Exception as exc:
            self._fail(f"启动远程桌面宿主失败：{exc}")
            return

        self.hwnd = 0
        self._embedded = False
        self._background_mode = None
        self._generation += 1
        generation = self._generation
        self._reader = threading.Thread(
            target=self._read_stdout, args=(self.proc, generation), daemon=True,
        )
        self._reader.start()
        self._apply_background_mode(not self._want_visible)
        self._set_state("connecting")

    def _read_stdout(self, proc: subprocess.Popen, generation: int) -> None:
        if not proc or not proc.stdout:
            return
        try:
            for raw in iter(proc.stdout.readline, b""):
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    self._line_received.emit(generation, line)
        except Exception:
            pass
        finally:
            self._line_received.emit(generation, "__EOF__")

    # ------------------------------------------------------------------ 事件处理
    def _handle_line(self, generation: int, line: str) -> None:
        if self._closing or generation != self._generation:
            return
        if line == "__EOF__":
            self._on_eof()
        elif line.startswith("HWND "):
            self._on_hwnd(line)
        elif line == "STATE 1":
            self._set_state("connected")
        elif line == "STATE 2":
            self._set_state("connecting")
        elif line == "STATE 0":
            if self.state != "disconnected":
                self._set_state("disconnected")
            self._terminate_helper()
        elif line.startswith("ERROR "):
            self.error_message = line[6:].strip()
            self.error_occurred.emit(self.conn_id, self.error_message)

    def _on_hwnd(self, line: str) -> None:
        try:
            self.hwnd = int(line.split()[1])
        except (ValueError, IndexError):
            self._fail("远程桌面宿主返回了无效的窗口句柄")
            return
        if self._container_hwnd and user32.IsWindow(self.hwnd):
            embed_child(self.hwnd, self._container_hwnd)
            self._embedded = True
            self.set_visible(self._want_visible)
        password = self._password or ""
        if password:
            token = base64.b64encode(password.encode("utf-8")).decode("ascii")
            self._send(f"GO {token}")
        else:
            self._send("GO")

    def _on_eof(self) -> None:
        if self._closing or self.state == "disconnected":
            return
        if self.state in ("connecting", "connected"):
            self._set_state("disconnected")
        self._terminate_helper()

    def _set_state(self, state: str) -> None:
        if self.state == state:
            return
        self.state = state
        self.state_changed.emit(self.conn_id, state)

    def _fail(self, message: str) -> None:
        self.error_message = message
        self.error_occurred.emit(self.conn_id, message)
        self._set_state("disconnected")

    def _send(self, text: str) -> None:
        proc = self.proc
        if not proc or proc.poll() is not None or not proc.stdin:
            return
        try:
            proc.stdin.write((text + "\n").encode("utf-8"))
            proc.stdin.flush()
        except Exception:
            pass

    # ------------------------------------------------------------------ 嵌入与显示
    def _apply_background_mode(self, background: bool) -> None:
        """后台标签降低宿主进程优先级并启用 EcoQoS，前台标签恢复正常。"""
        if self._background_mode == background:
            return
        proc = self.proc
        if not proc or proc.poll() is not None:
            return
        self._background_mode = background
        set_process_background_mode(proc.pid, background)

    def set_visible(self, visible: bool) -> None:
        self._want_visible = bool(visible)
        self._apply_background_mode(not self._want_visible)
        if self.hwnd and user32.IsWindow(self.hwnd):
            show_child(self.hwnd, self._want_visible and self.state == "connected")
            if self._want_visible and self.state == "connected":
                self.fit_to_container()

    def fit_to_container(self) -> None:
        if self.hwnd and self._container_hwnd and user32.IsWindow(self.hwnd):
            fit_child(self.hwnd, self._container_hwnd)

    def focus(self) -> None:
        if not self.hwnd or self.state != "connected":
            return
        self._send("FOCUS")
        focus_window(self.hwnd)

    # ------------------------------------------------------------------ 休眠与恢复
    def suspend(self) -> None:
        """断开后台空闲标签的 RDP 宿主进程以释放内存和 CPU，保留会话对象便于恢复。"""
        if self._closing or self.state not in ("connected", "connecting"):
            return
        self._send("DISCONNECT")
        self._terminate_helper()
        self.error_message = ""
        self._set_state("suspended")

    def resume(self, container_hwnd: int) -> None:
        if self._closing or self.state != "suspended":
            return
        self._container_hwnd = int(container_hwnd or 0)
        self.start(self._container_hwnd)

    # ------------------------------------------------------------------ 关闭
    def _terminate_helper(self) -> None:
        self._generation += 1
        self._background_mode = None
        proc = self.proc
        self.proc = None
        self.hwnd = 0
        self._embedded = False
        if not proc:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        # 后台回收宿主进程，避免关闭标签时阻塞界面线程
        threading.Thread(
            target=self._reap_process, args=(proc,), daemon=False,
        ).start()

    @staticmethod
    def _reap_process(proc: subprocess.Popen) -> None:
        try:
            proc.wait(timeout=1.5)
            return
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=0.5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._send("DISCONNECT")
        self._terminate_helper()
        self.state = "disconnected"
