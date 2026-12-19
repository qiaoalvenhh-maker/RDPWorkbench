"""Windows 窗口嵌入、前台激活与截图相关的 Win32 封装。"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
LONG_PTR = ctypes.c_ssize_t

GWL_STYLE = -16
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_CLIPCHILDREN = 0x02000000
WS_CLIPSIBLINGS = 0x04000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_BORDER = 0x00800000
WS_DLGFRAME = 0x00400000

SW_HIDE = 0
SW_SHOW = 5
SW_SHOWNA = 8
SW_RESTORE = 9

HWND_TOP = 0
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

PW_RENDERFULLCONTENT = 2

user32.SetParent.argtypes = [wt.HWND, wt.HWND]
user32.SetParent.restype = wt.HWND
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = LONG_PTR
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, LONG_PTR]
user32.SetWindowLongPtrW.restype = LONG_PTR
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL
user32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.BOOL]
user32.MoveWindow.restype = wt.BOOL
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetWindowPos.restype = wt.BOOL
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetClientRect.restype = wt.BOOL
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowRect.restype = wt.BOOL
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindow.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.IsIconic.restype = wt.BOOL
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.GetForegroundWindow.restype = wt.HWND
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.BringWindowToTop.restype = wt.BOOL
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.AttachThreadInput.restype = wt.BOOL
user32.SetFocus.argtypes = [wt.HWND]
user32.SetFocus.restype = wt.HWND
user32.GetFocus.restype = wt.HWND
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wt.BOOL
user32.GetWindowDC.argtypes = [wt.HWND]
user32.GetWindowDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
user32.PrintWindow.restype = wt.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

kernel32.GetCurrentThreadId.restype = wt.DWORD

gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteObject.restype = wt.BOOL
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.DeleteDC.restype = wt.BOOL
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
gdi32.GetDIBits.restype = ctypes.c_int


def embed_child(child_hwnd: int, parent_hwnd: int) -> bool:
    """把外部进程的顶层窗口变成 Qt 容器的子窗口。"""
    if not child_hwnd or not parent_hwnd:
        return False
    user32.SetParent(child_hwnd, parent_hwnd)
    style = user32.GetWindowLongPtrW(child_hwnd, GWL_STYLE)
    style &= ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME | WS_SYSMENU |
               WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_BORDER | WS_DLGFRAME)
    style |= WS_CHILD | WS_CLIPCHILDREN | WS_CLIPSIBLINGS
    user32.SetWindowLongPtrW(child_hwnd, GWL_STYLE, style)
    rect = wt.RECT()
    user32.GetClientRect(parent_hwnd, ctypes.byref(rect))
    w, h = max(1, rect.right - rect.left), max(1, rect.bottom - rect.top)
    user32.SetWindowPos(
        child_hwnd, HWND_TOP, 0, 0, w, h,
        SWP_FRAMECHANGED | SWP_NOACTIVATE,
    )
    return True


def fit_child(child_hwnd: int, parent_hwnd: int) -> tuple[int, int]:
    """让子窗口铺满父容器，返回父容器客户区尺寸（物理像素）。"""
    if not child_hwnd or not parent_hwnd:
        return (0, 0)
    rect = wt.RECT()
    user32.GetClientRect(parent_hwnd, ctypes.byref(rect))
    w, h = max(1, rect.right - rect.left), max(1, rect.bottom - rect.top)
    if user32.IsWindow(child_hwnd):
        user32.MoveWindow(child_hwnd, 0, 0, w, h, True)
    return (w, h)


def show_child(child_hwnd: int, visible: bool) -> None:
    if child_hwnd and user32.IsWindow(child_hwnd):
        user32.ShowWindow(child_hwnd, SW_SHOWNA if visible else SW_HIDE)


def is_foreground(hwnd: int) -> bool:
    return bool(hwnd) and user32.GetForegroundWindow() == int(hwnd)


def force_foreground(hwnd: int) -> bool:
    """尽量可靠地把主窗口激活到前台（用于全局快捷键触发截图）。"""
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)
    user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    fg = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    return user32.GetForegroundWindow() == int(hwnd)


def enable_dark_titlebar(hwnd: int, dark: bool = True) -> None:
    """Windows 10/11 标题栏深色/浅色（DWMWA_USE_IMMERSIVE_DARK_MODE）。"""
    if not hwnd:
        return
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD,
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):
            if dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value),
            ) == 0:
                break
    except Exception:
        pass


def focus_window(hwnd: int) -> bool:
    """把键盘焦点交给嵌入的宿主窗口（跨进程时临时附加输入队列）。"""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    fg = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)
    attached_fg = False
    attached_target = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if target_tid and target_tid != cur_tid:
            attached_target = bool(user32.AttachThreadInput(cur_tid, target_tid, True))
        user32.SetFocus(hwnd)
    finally:
        if attached_target:
            user32.AttachThreadInput(cur_tid, target_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    return user32.GetFocus() == hwnd


def _print_window(hwnd: int):
    """PrintWindow 截图（作为窗口不可见/被遮挡时的兜底方案）。"""
    from PIL import Image

    rect = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None
    hwnd_dc = user32.GetWindowDC(hwnd)
    if not hwnd_dc:
        return None
    mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
    bitmap = gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
    old = gdi32.SelectObject(mem_dc, bitmap)
    try:
        ok = user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)
        if not ok:
            user32.PrintWindow(hwnd, mem_dc, 0)

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wt.DWORD),
                ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long),
                ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD),
            ]

        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(header)
        header.biWidth = width
        header.biHeight = -height
        header.biPlanes = 1
        header.biBitCount = 32
        buf = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(mem_dc, bitmap, 0, height, buf, ctypes.byref(header), 0)
        return Image.frombuffer("RGBA", (width, height), buf, "raw", "BGRA", 0, 1).convert("RGB")
    finally:
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, hwnd_dc)


def capture_window(hwnd: int, prefer_screen: bool = True):
    """截取指定窗口。窗口完整可见且前台时直接抓屏，否则回退到 PrintWindow。"""
    from PIL import ImageGrab

    if not hwnd or not user32.IsWindow(hwnd):
        return None
    rect = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    left, top, right, bottom = rect.left, rect.top, rect.right, rect.bottom
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return None

    if prefer_screen and user32.IsWindowVisible(hwnd):
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        fully_on_screen = left >= vx and top >= vy and right <= vx + vw and bottom <= vy + vh
        if fully_on_screen:
            try:
                image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
                if image is not None and image.size == (width, height):
                    return image.convert("RGB")
            except Exception:
                pass
    return _print_window(hwnd)


# ---------------------------------------------------------------------------
# 进程资源优化：后台标签降低优先级并启用 EcoQoS
# ---------------------------------------------------------------------------

PROCESS_SET_INFORMATION = 0x0200
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
NORMAL_PRIORITY_CLASS = 0x00000020
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
PROCESS_POWER_THROTTLING = 4
PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 1

kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.SetPriorityClass.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.SetPriorityClass.restype = wt.BOOL
kernel32.SetProcessInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
kernel32.SetProcessInformation.restype = wt.BOOL


class _PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
    _fields_ = [
        ("Version", wt.ULONG),
        ("ControlMask", wt.ULONG),
        ("StateMask", wt.ULONG),
    ]


def set_process_background_mode(pid: int, background: bool) -> None:
    """后台进程使用 Below Normal 优先级并开启 EcoQoS；前台恢复正常。"""
    if not pid:
        return
    handle = kernel32.OpenProcess(
        PROCESS_SET_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid),
    )
    if not handle:
        return
    try:
        kernel32.SetPriorityClass(
            handle, BELOW_NORMAL_PRIORITY_CLASS if background else NORMAL_PRIORITY_CLASS,
        )
        try:
            state = _PROCESS_POWER_THROTTLING_STATE(
                1, PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
                PROCESS_POWER_THROTTLING_EXECUTION_SPEED if background else 0,
            )
            kernel32.SetProcessInformation(
                handle, PROCESS_POWER_THROTTLING, ctypes.byref(state), ctypes.sizeof(state),
            )
        except Exception:
            pass
    finally:
        kernel32.CloseHandle(handle)


# ---------------------------------------------------------------------------
# 全局截图快捷键：文本格式与 Windows 修饰键 / 虚拟键互转
# ---------------------------------------------------------------------------

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

DEFAULT_HOTKEY = "Ctrl+Alt+S"

_MODIFIER_ALIASES = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
    "meta": MOD_WIN,
    "super": MOD_WIN,
}

_VK_NAME_TO_CODE = {
    **{chr(code): code for code in range(0x41, 0x5B)},          # A-Z
    **{str(num): 0x30 + num for num in range(10)},              # 0-9
    **{f"F{i}": 0x6F + i for i in range(1, 25)},                # F1-F24
    "Backspace": 0x08,
    "Tab": 0x09,
    "Enter": 0x0D,
    "Return": 0x0D,
    "Pause": 0x13,
    "Esc": 0x1B,
    "Escape": 0x1B,
    "Space": 0x20,
    "PageUp": 0x21,
    "PageDown": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "Left": 0x25,
    "Up": 0x26,
    "Right": 0x27,
    "Down": 0x28,
    "PrintScreen": 0x2C,
    "Insert": 0x2D,
    "Delete": 0x2E,
    "ScrollLock": 0x91,
}
_VK_CODE_TO_NAME = {}
for _name, _code in _VK_NAME_TO_CODE.items():
    if _name in ("Return", "Escape"):
        continue
    _VK_CODE_TO_NAME.setdefault(_code, _name)


def format_hotkey(modifiers: int, vk: int) -> str | None:
    key_name = _VK_CODE_TO_NAME.get(int(vk))
    if not key_name or not int(modifiers):
        return None
    parts = []
    if modifiers & MOD_CONTROL:
        parts.append("Ctrl")
    if modifiers & MOD_ALT:
        parts.append("Alt")
    if modifiers & MOD_SHIFT:
        parts.append("Shift")
    if modifiers & MOD_WIN:
        parts.append("Win")
    parts.append(key_name)
    return "+".join(parts)


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """把 'Ctrl+Alt+S' 解析为 (modifiers, vk)；无效时返回 None。"""
    raw = (text or "").strip()
    if not raw:
        return None
    tokens = [part.strip() for part in raw.split("+")]
    if len(tokens) < 2 or any(not part for part in tokens):
        return None
    modifiers = 0
    for token in tokens[:-1]:
        flag = _MODIFIER_ALIASES.get(token.lower())
        if flag is None:
            return None
        modifiers |= flag
    key_token = tokens[-1]
    vk = _VK_NAME_TO_CODE.get(key_token.upper()) if len(key_token) == 1 else None
    if vk is None:
        vk = _VK_NAME_TO_CODE.get(key_token)
    if vk is None and len(key_token) > 1:
        lowered = {name.lower(): name for name in _VK_NAME_TO_CODE}
        canonical = lowered.get(key_token.lower())
        if canonical:
            vk = _VK_NAME_TO_CODE[canonical]
    if vk is None or not modifiers:
        return None
    formatted = format_hotkey(modifiers, vk)
    if formatted is None:
        return None
    return modifiers, vk


def normalize_hotkey(text: str, default: str = DEFAULT_HOTKEY) -> str:
    parsed = parse_hotkey(text)
    if parsed is None:
        parsed = parse_hotkey(default) or (MOD_CONTROL | MOD_ALT, 0x53)
    return format_hotkey(*parsed) or default
