"""配置、分组/连接数据模型与本地持久化。"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import shutil
import sys
import uuid
import winreg
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

APP_NAME = "RDPWorkbench"
APP_DISPLAY_NAME = "RDP 工作台"

GROUP_COLORS = [
    "#3B82F6",
    "#22C55E",
    "#A855F7",
    "#F97316",
    "#14B8A6",
    "#EC4899",
    "#EF4444",
    "#EAB308",
]

_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def app_home() -> Path:
    override = os.environ.get("RDP_WORKBENCH_HOME")
    if override:
        path = Path(override).expanduser()
    elif getattr(sys, "frozen", False):
        # 打包后的 exe：配置放在软件（exe）同目录
        path = Path(sys.executable).resolve().parent
    else:
        # 源码运行：配置放在程序目录
        path = Path(__file__).resolve().parent
    path.mkdir(parents=True, exist_ok=True)
    return path


CONFIG_FILENAME = f"{APP_NAME}_config.json"
REG_SUBKEY = r"Software\RDPWorkbench"
REG_VALUE_NAME = "Config"

DEFAULT_GROUP_NAME = "默认分组"
DEFAULT_GROUP_USERNAME = "administrator"
DEFAULT_PASSWORD_PRESETS = ("root#123456", "root")
DEFAULT_GROUP_PASSWORD = DEFAULT_PASSWORD_PRESETS[0]
DEFAULT_SUBGROUP_SERVER = "服务器"
DEFAULT_SUBGROUP_WORKSTATION = "工作站"
DEFAULT_SERVER_HOSTS = (
    "192.168.111.2", "192.168.111.3", "192.168.111.11", "192.168.111.12",
)
DEFAULT_WORKSTATION_HOSTS = ("192.168.111.91",)


def config_path() -> Path:
    return app_home() / CONFIG_FILENAME


def registry_subkey() -> str:
    return os.environ.get("RDP_WORKBENCH_REG_KEY") or REG_SUBKEY


def config_location_text() -> str:
    return str(config_path())


def _set_hidden(path: Path) -> None:
    """把便携配置文件设为隐藏，避免在桌面显示得杂乱。"""
    try:
        ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x02)  # FILE_ATTRIBUTE_HIDDEN
    except Exception:
        pass


def _registry_read() -> dict | None:
    """读取旧版本写入注册表的配置，仅用于一次性迁移。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_subkey()) as key:
            value, _value_type = winreg.QueryValueEx(key, REG_VALUE_NAME)
        raw = json.loads(str(value))
        return raw if isinstance(raw, dict) else None
    except Exception:
        return None


def _registry_delete() -> None:
    """迁移完成后清理程序自己写入的旧注册表配置。"""
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, registry_subkey())
    except OSError:
        pass


def _exe_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _legacy_config_paths() -> list[Path]:
    """旧版本可能留下的外部配置文件位置（优先 exe 同目录，其次 AppData）。"""
    paths: list[Path] = [_exe_dir() / CONFIG_FILENAME]
    appdata = os.environ.get("APPDATA")
    if appdata:
        legacy_dir = Path(appdata) / APP_NAME
        paths.append(legacy_dir / "config.json")
        paths.append(legacy_dir / CONFIG_FILENAME)
    unique: list[Path] = []
    for path in paths:
        if path not in unique:
            unique.append(path)
    return unique


def _archive_legacy_file(path: Path) -> None:
    """把旧版本遗留的配置文件移到 AppData 备份目录，保持桌面整洁。"""
    appdata = os.environ.get("APPDATA")
    if appdata:
        backup_root = Path(appdata) / APP_NAME / "legacy_backup"
    else:
        backup_root = Path.home() / ".rdpworkbench" / "legacy_backup"
    try:
        backup_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = backup_root / f"{path.stem}_{stamp}{path.suffix}"
        shutil.move(str(path), str(target))
    except Exception:
        pass


def resource_path(relative: str) -> Path:
    """兼容源码运行与 PyInstaller 打包后的资源定位。"""
    bundle_dir = getattr(sys, "_MEIPASS", None)
    base = Path(bundle_dir) if bundle_dir else Path(__file__).resolve().parent
    return base / relative


def default_screenshot_root() -> Path:
    override = os.environ.get("RDP_WORKBENCH_SCREENSHOT_ROOT")
    if override:
        return Path(override).expanduser()
    pictures = Path.home() / "Pictures"
    return (pictures if pictures.exists() else Path.home()) / "RDP截图"


def sanitize_component(value: str, fallback: str = "未命名", max_length: int = 80) -> str:
    """把分组名、IP、连接名转换成合法的 Windows 路径片段。"""
    text = (value or "").strip()
    text = _INVALID_CHARS.sub("_", text)
    text = text.rstrip(" .")
    if not text:
        text = fallback
    if text.upper() in _RESERVED_NAMES:
        text = "_" + text
    if len(text) > max_length:
        text = text[:max_length].rstrip(" .") or fallback
    return text


def host_directory_name(host: str, port: int) -> str:
    clean_host = sanitize_component(host, "unknown-host")
    if int(port or 3389) != 3389:
        return f"{clean_host}_{int(port)}"
    return clean_host


# ---------------------------------------------------------------------------
# 旧版密码兼容：新配置明文保存，旧配置 dpapi: 前缀仍可解密读取
# ---------------------------------------------------------------------------

class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wt.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _make_blob(data: bytes):
    buffer = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(
        len(data),
        ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
    )
    return blob, buffer


def _crypt32():
    lib = ctypes.WinDLL("crypt32", use_last_error=True)
    lib.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob), wt.LPCWSTR, ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_DataBlob),
    ]
    lib.CryptProtectData.restype = wt.BOOL
    lib.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.POINTER(wt.LPWSTR), ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_DataBlob),
    ]
    lib.CryptUnprotectData.restype = wt.BOOL
    return lib


def _free_blob(blob: _DataBlob) -> None:
    try:
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        kernel32.LocalFree(ctypes.cast(blob.pbData, ctypes.c_void_p))
    except Exception:
        pass


def protect_password(password: str) -> str:
    if not password:
        return ""
    try:
        blob_in, _buf_in = _make_blob(password.encode("utf-8"))
        blob_out = _DataBlob()
        ok = _crypt32().CryptProtectData(
            ctypes.byref(blob_in), "RDPWorkbench", None, None, None, 0,
            ctypes.byref(blob_out),
        )
        if not ok:
            return ""
        try:
            encrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _free_blob(blob_out)
        return "dpapi:" + base64.b64encode(encrypted).decode("ascii")
    except Exception:
        return ""


def unprotect_password(token: str) -> str:
    """兼容旧配置：dpapi: 前缀解密，其余按明文密码读取。"""
    if not token:
        return ""
    if not token.startswith("dpapi:"):
        return token
    try:
        raw = base64.b64decode(token[6:].encode("ascii"))
        blob_in, _buf_in = _make_blob(raw)
        blob_out = _DataBlob()
        ok = _crypt32().CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0,
            ctypes.byref(blob_out),
        )
        if not ok:
            return ""
        try:
            plain = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _free_blob(blob_out)
        return plain.decode("utf-8", errors="replace")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------

def _new_id() -> str:
    return uuid.uuid4().hex[:10]


@dataclass
class Group:
    id: str
    name: str
    color: str
    collapsed: bool = False
    completed: bool = False
    username: str = ""
    password: str = ""
    parent_id: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "color": self.color,
            "collapsed": self.collapsed,
            "completed": self.completed,
            "username": self.username,
            "password": self.password,
            "parent_id": self.parent_id,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Group":
        return cls(
            id=str(data.get("id") or _new_id()),
            name=str(data.get("name") or "分组"),
            color=str(data.get("color") or GROUP_COLORS[0]),
            collapsed=bool(data.get("collapsed", False)),
            completed=bool(data.get("completed", False)),
            username=str(data.get("username") or ""),
            password=unprotect_password(str(data.get("password") or "")),
            parent_id=str(data.get("parent_id") or ""),
        )


@dataclass
class Connection:
    id: str
    group_id: str
    name: str
    host: str
    port: int = 3389
    username: str = ""
    domain: str = ""
    password: str = ""
    note: str = ""

    @property
    def display_name(self) -> str:
        """界面显示名称：未填写连接名称时回退为 IP / 主机名。"""
        return (self.name or "").strip() or (self.host or "").strip() or "未命名连接"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "group_id": self.group_id,
            "name": self.name,
            "host": self.host,
            "port": int(self.port),
            "username": self.username,
            "domain": self.domain,
            "password": self.password,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Connection":
        return cls(
            id=str(data.get("id") or _new_id()),
            group_id=str(data.get("group_id") or ""),
            name=str(data.get("name") or ""),
            host=str(data.get("host") or ""),
            port=int(data.get("port") or 3389),
            username=str(data.get("username") or ""),
            domain=str(data.get("domain") or ""),
            password=unprotect_password(str(data.get("password") or "")),
            note=str(data.get("note") or ""),
        )


@dataclass
class Config:
    groups: list[Group] = field(default_factory=list)
    connections: list[Connection] = field(default_factory=list)
    screenshot_root: Path = field(default_factory=default_screenshot_root)
    clipboard_redirect: bool = True
    copy_to_clipboard: bool = False
    window_geometry: str = ""
    theme: str = "auto"
    screenshot_hotkey: str = "Ctrl+Alt+S"
    background_suspend_minutes: int = 10
    password_presets: list[str] = field(
        default_factory=lambda: list(DEFAULT_PASSWORD_PRESETS)
    )

    # ------------------------- 读取 / 保存 -------------------------
    @classmethod
    def _default_config(cls) -> "Config":
        cfg = cls()
        root = cfg.add_group(
            DEFAULT_GROUP_NAME, DEFAULT_GROUP_USERNAME, DEFAULT_GROUP_PASSWORD,
            auto_subgroups=False,
        )
        if root is not None:
            server = cfg.add_group(
                DEFAULT_SUBGROUP_SERVER, parent_id=root.id, auto_subgroups=False,
            )
            workstation = cfg.add_group(
                DEFAULT_SUBGROUP_WORKSTATION, parent_id=root.id, auto_subgroups=False,
            )
            if server is not None:
                for host in DEFAULT_SERVER_HOSTS:
                    cfg.add_connection({
                        "group_id": server.id, "name": "", "host": host,
                        "username": "", "password": "",
                    })
            if workstation is not None:
                for host in DEFAULT_WORKSTATION_HOSTS:
                    cfg.add_connection({
                        "group_id": workstation.id, "name": "", "host": host,
                        "username": "", "password": "",
                    })
        return cfg

    @classmethod
    def load(cls) -> "Config":
        path = config_path()
        if path.exists():
            regenerate = False
            cfg = cls()
            raw_text = ""
            try:
                raw_text = path.read_text(encoding="utf-8")
                raw = json.loads(raw_text)
                cfg._from_dict(raw)
            except Exception:
                cfg = cls()
                regenerate = True
            if not cfg.groups:
                cfg = cls._default_config()
                regenerate = True
            cfg._ensure_valid()
            # 旧版 dpapi 加密配置在读取后自动改写为明文便携配置
            if regenerate or "dpapi:" in raw_text:
                try:
                    cfg.save()
                except OSError:
                    pass
            else:
                _set_hidden(path)
            return cfg

        # 没有便携配置文件时：优先从旧版注册表迁移，其次从旧版 AppData 文件迁移
        raw = _registry_read()
        source: str | Path | None = "registry" if isinstance(raw, dict) else None
        if raw is None:
            for legacy in _legacy_config_paths():
                if legacy == path or not legacy.is_file():
                    continue
                try:
                    data = json.loads(legacy.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(data, dict):
                    raw = data
                    source = legacy
                    break

        cfg = cls()
        if isinstance(raw, dict):
            try:
                cfg._from_dict(raw)
            except Exception:
                cfg = cls()
        if not cfg.groups:
            cfg = cls._default_config()
        cfg._ensure_valid()
        try:
            cfg.save()
        except OSError:
            pass
        if source == "registry":
            _registry_delete()
        elif isinstance(source, Path):
            _archive_legacy_file(source)
        return cfg

    def _from_dict(self, raw: dict) -> None:
        self.groups = [
            Group.from_dict(item)
            for item in raw.get("groups", [])
            if isinstance(item, dict)
        ]
        self.connections = [
            Connection.from_dict(item)
            for item in raw.get("connections", [])
            if isinstance(item, dict)
        ]
        root = raw.get("screenshot_root")
        self.screenshot_root = Path(root).expanduser() if root else default_screenshot_root()
        self.clipboard_redirect = bool(raw.get("clipboard_redirect", True))
        self.copy_to_clipboard = bool(raw.get("copy_to_clipboard", False))
        self.window_geometry = str(raw.get("window_geometry") or "")
        theme = str(raw.get("theme") or "auto")
        self.theme = theme if theme in ("auto", "light", "dark") else "auto"
        hotkey = str(raw.get("screenshot_hotkey") or "Ctrl+Alt+S")
        self.screenshot_hotkey = hotkey
        try:
            suspend_minutes = int(raw.get("background_suspend_minutes", 10))
        except (TypeError, ValueError):
            suspend_minutes = 10
        self.background_suspend_minutes = max(0, min(720, suspend_minutes))
        presets = raw.get("password_presets")
        if isinstance(presets, list):
            cleaned = [str(item) for item in presets if str(item)]
            self.password_presets = cleaned or list(DEFAULT_PASSWORD_PRESETS)
        else:
            self.password_presets = list(DEFAULT_PASSWORD_PRESETS)

    def add_password_preset(self, password: str) -> bool:
        """保存新的自定义密码选项，已存在时返回 False。"""
        value = str(password or "")
        if not value:
            return False
        if value in self.password_presets:
            return False
        self.password_presets.append(value)
        return True

    def _ensure_valid(self) -> None:
        group_ids = {g.id for g in self.groups}
        seen: set[tuple[str, str]] = set()
        for group in self.groups:
            if not group.name.strip():
                group.name = "分组"
            if group.parent_id == group.id or group.parent_id not in group_ids:
                group.parent_id = ""
            parent_key = group.parent_id or ""
            base = group.name
            suffix = 2
            while (parent_key, group.name) in seen:
                group.name = f"{base} {suffix}"
                suffix += 1
            seen.add((parent_key, group.name))
            if not group.color:
                group.color = GROUP_COLORS[0]
        # 打断可能存在的循环父子关系
        for group in self.groups:
            visited = {group.id}
            current = group
            while current.parent_id:
                parent = self.group_by_id(current.parent_id)
                if parent is None or parent.id in visited:
                    current.parent_id = ""
                    break
                visited.add(parent.id)
                current = parent
        for conn in self.connections:
            if self.groups and conn.group_id not in group_ids:
                conn.group_id = self.groups[0].id
            if not (1 <= int(conn.port) <= 65535):
                conn.port = 3389

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "screenshot_root": str(self.screenshot_root),
            "clipboard_redirect": self.clipboard_redirect,
            "copy_to_clipboard": self.copy_to_clipboard,
            "window_geometry": self.window_geometry,
            "theme": self.theme if self.theme in ("auto", "light", "dark") else "auto",
            "screenshot_hotkey": self.screenshot_hotkey or "Ctrl+Alt+S",
            "background_suspend_minutes": max(0, min(720, int(self.background_suspend_minutes))),
            "password_presets": list(self.password_presets),
            "groups": [g.to_dict() for g in self.groups],
            "connections": [c.to_dict() for c in self.connections],
        }

    def save(self) -> None:
        self._ensure_valid()
        data = self.to_dict()
        path = config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        _set_hidden(path)

    def export_to(self, path: str | Path) -> None:
        self._ensure_valid()
        target = Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def from_file(cls, path: str | Path) -> "Config":
        source = Path(path).expanduser()
        raw = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("配置文件格式不正确")
        cfg = cls()
        cfg._from_dict(raw)
        if not cfg.groups:
            raise ValueError("配置文件中没有分组")
        cfg._ensure_valid()
        return cfg

    # ------------------------- 查询 -------------------------
    def group_by_id(self, group_id: str) -> Group | None:
        return next((g for g in self.groups if g.id == group_id), None)

    def group_by_name(self, name: str) -> Group | None:
        return next((g for g in self.groups if g.name == name), None)

    def sibling_group_by_name(self, name: str, parent_id: str = "") -> Group | None:
        pid = parent_id or ""
        return next(
            (
                g for g in self.groups
                if g.name == name and (g.parent_id or "") == pid
            ),
            None,
        )

    def connection_by_id(self, conn_id: str) -> Connection | None:
        return next((c for c in self.connections if c.id == conn_id), None)

    def connections_in_group(self, group_id: str) -> list[Connection]:
        return [c for c in self.connections if c.group_id == group_id]

    def connections_in_group_tree(self, group_id: str) -> list[Connection]:
        """当前分组及所有子分组下的连接，顺序与侧边栏一致。"""
        result = list(self.connections_in_group(group_id))
        for child in self.child_groups(group_id):
            result.extend(self.connections_in_group_tree(child.id))
        return result

    def group_name_for(self, conn: Connection) -> str:
        return self.group_path_text(conn.group_id)

    def group_color_for(self, conn: Connection) -> str:
        group = self.group_by_id(conn.group_id)
        return group.color if group else GROUP_COLORS[0]

    # ------------------------- 分组树 -------------------------
    def child_groups(self, parent_id: str) -> list[Group]:
        pid = parent_id or ""
        return [g for g in self.groups if (g.parent_id or "") == pid]

    def root_groups(self) -> list[Group]:
        return self.child_groups("")

    def group_path(self, group_id: str) -> list[Group]:
        """从根分组到当前分组的路径。"""
        path: list[Group] = []
        seen: set[str] = set()
        group = self.group_by_id(group_id)
        while group is not None and group.id not in seen:
            path.append(group)
            seen.add(group.id)
            group = self.group_by_id(group.parent_id) if group.parent_id else None
        path.reverse()
        return path

    def group_path_text(self, group_id: str) -> str:
        path = self.group_path(group_id)
        return " / ".join(g.name for g in path) if path else "未分组"

    def descendant_group_ids(self, group_id: str) -> list[str]:
        result: list[str] = []
        for child in self.child_groups(group_id):
            result.append(child.id)
            result.extend(self.descendant_group_ids(child.id))
        return result

    def group_tree_connection_count(self, group_id: str) -> int:
        ids = {group_id, *self.descendant_group_ids(group_id)}
        return sum(1 for c in self.connections if c.group_id in ids)

    def group_defaults(self, group_id: str) -> tuple[str, str]:
        """取分组自身的默认账号密码；自身未配置时沿用上级分组。"""
        seen: set[str] = set()
        group = self.group_by_id(group_id)
        while group is not None and group.id not in seen:
            if group.username or group.password:
                return (group.username or "", group.password or "")
            seen.add(group.id)
            group = self.group_by_id(group.parent_id) if group.parent_id else None
        return ("", "")

    # ------------------------- 分组操作 -------------------------
    def add_group(
        self, name: str, username: str = "", password: str = "",
        parent_id: str = "", auto_subgroups: bool = True,
    ) -> Group | None:
        name = name.strip()
        parent = self.group_by_id(parent_id) if parent_id else None
        effective_parent_id = parent.id if parent else ""
        if not name or self.sibling_group_by_name(name, effective_parent_id):
            return None
        color = parent.color if parent else GROUP_COLORS[len(self.groups) % len(GROUP_COLORS)]
        group = Group(
            id=_new_id(), name=name, color=color,
            username=username.strip(), password=password,
            parent_id=effective_parent_id,
        )
        self.groups.append(group)
        if auto_subgroups:
            self.add_group(
                DEFAULT_SUBGROUP_SERVER, parent_id=group.id,
                username=group.username, password=group.password,
                auto_subgroups=False,
            )
            self.add_group(
                DEFAULT_SUBGROUP_WORKSTATION, parent_id=group.id,
                username=group.username, password=group.password,
                auto_subgroups=False,
            )
        return group

    def update_group(
        self, group_id: str, name: str, username: str = "", password: str = "",
    ) -> bool:
        """修改分组名称及默认账号密码；不会改动组内已有连接。"""
        new_name = name.strip()
        group = self.group_by_id(group_id)
        if not group or not new_name:
            return False
        other = self.sibling_group_by_name(new_name, group.parent_id or "")
        if other and other.id != group_id:
            return False
        group.name = new_name
        group.username = username.strip()
        group.password = password
        return True

    def rename_group(self, group_id: str, new_name: str) -> bool:
        group = self.group_by_id(group_id)
        if not group:
            return False
        return self.update_group(group_id, new_name, group.username, group.password)

    def move_group(
        self, group_id: str, target_id: str, position: str = "before",
    ) -> bool:
        """在同一父分组下调整分组顺序；position 为 before 或 after。"""
        group = self.group_by_id(group_id)
        target = self.group_by_id(target_id)
        if not group or not target or group.id == target.id:
            return False
        if (group.parent_id or "") != (target.parent_id or ""):
            return False
        parent_id = group.parent_id or ""
        siblings = self.child_groups(parent_id)
        old_order = [g.id for g in siblings]
        siblings = [g for g in siblings if g.id != group.id]
        if target.id not in [g.id for g in siblings]:
            return False
        index = [g.id for g in siblings].index(target.id)
        if position == "after":
            index += 1
        siblings.insert(index, group)
        new_order = [g.id for g in siblings]
        if new_order == old_order:
            return False
        # 只替换同层分组在列表中的槽位，保持其他层级分组相对位置不变
        slots = [
            i for i, g in enumerate(self.groups)
            if (g.parent_id or "") == parent_id
        ]
        for slot, sibling in zip(slots, siblings):
            self.groups[slot] = sibling
        return True

    def delete_group(self, group_id: str) -> Group | None:
        """删除分组；至少保留一个分组。子分组与连接会移动到合适的位置。"""
        if len(self.groups) <= 1:
            return None
        group = self.group_by_id(group_id)
        if not group:
            return None
        parent = self.group_by_id(group.parent_id) if group.parent_id else None
        children = self.child_groups(group_id)
        if parent is not None:
            # 子分组上移到被删除分组的父级，连接交给父分组
            for child in children:
                child.parent_id = parent.id
            fallback = parent
        else:
            # 删除顶级分组：子分组提升为顶级，连接移动到剩余的第一个顶级分组
            for child in children:
                child.parent_id = ""
            remaining_roots = [
                g for g in self.groups if g.id != group_id and not g.parent_id
            ]
            if not remaining_roots:
                return None
            fallback = remaining_roots[0]
        for conn in self.connections:
            if conn.group_id == group_id:
                conn.group_id = fallback.id
        self.groups = [g for g in self.groups if g.id != group_id]
        return group

    # ------------------------- 连接操作 -------------------------
    def add_connection(self, data: dict) -> Connection:
        conn = Connection(
            id=_new_id(),
            group_id=data["group_id"],
            name=data["name"].strip(),
            host=data["host"].strip(),
            port=int(data.get("port") or 3389),
            username=data.get("username", "").strip(),
            domain=data.get("domain", "").strip(),
            password=data.get("password", ""),
            note=data.get("note", "").strip(),
        )
        self.connections.append(conn)
        return conn

    def update_connection(self, conn_id: str, data: dict) -> Connection | None:
        conn = self.connection_by_id(conn_id)
        if not conn:
            return None
        conn.group_id = data["group_id"]
        conn.name = data["name"].strip()
        conn.host = data["host"].strip()
        conn.port = int(data.get("port") or 3389)
        conn.username = data.get("username", "").strip()
        conn.domain = data.get("domain", "").strip()
        conn.password = data.get("password", "")
        conn.note = data.get("note", "").strip()
        return conn

    def delete_connection(self, conn_id: str) -> Connection | None:
        conn = self.connection_by_id(conn_id)
        if not conn:
            return None
        self.connections = [c for c in self.connections if c.id != conn_id]
        return conn

    def move_connection(self, conn_id: str, group_id: str) -> bool:
        conn = self.connection_by_id(conn_id)
        group = self.group_by_id(group_id)
        if not conn or not group:
            return False
        conn.group_id = group_id
        return True

    def move_connection_order(
        self, conn_id: str, target_id: str, position: str = "before",
    ) -> bool:
        """在同一分组内调整连接顺序；position 为 before 或 after。"""
        conn = self.connection_by_id(conn_id)
        target = self.connection_by_id(target_id)
        if not conn or not target or conn.id == target.id:
            return False
        if conn.group_id != target.group_id:
            return False
        siblings = [c for c in self.connections if c.group_id == conn.group_id]
        old_order = [c.id for c in siblings]
        siblings = [c for c in siblings if c.id != conn.id]
        if target.id not in [c.id for c in siblings]:
            return False
        index = [c.id for c in siblings].index(target.id)
        if position == "after":
            index += 1
        siblings.insert(index, conn)
        if [c.id for c in siblings] == old_order:
            return False
        slots = [
            i for i, c in enumerate(self.connections)
            if c.group_id == conn.group_id
        ]
        for slot, sibling in zip(slots, siblings):
            self.connections[slot] = sibling
        return True

    # ------------------------- 截图路径 -------------------------
    def screenshot_dir_for(self, conn: Connection) -> Path:
        """截图目录：根目录 / 各级分组名称 / 连接名称；未填连接名称时使用 IP。"""
        path_parts = [
            sanitize_component(g.name, "未分组", max_length=60)
            for g in self.group_path(conn.group_id)
        ] or ["未分组"]
        if (conn.name or "").strip():
            conn_dir = sanitize_component(conn.name, "未命名连接", max_length=60)
        else:
            conn_dir = host_directory_name(conn.host, conn.port)
        base = Path(self.screenshot_root).expanduser()
        for part in path_parts:
            base = base / part
        return base / conn_dir

    def screenshot_path_for(self, conn: Connection, when: datetime | None = None) -> Path:
        directory = self.screenshot_dir_for(conn)
        directory.mkdir(parents=True, exist_ok=True)
        when = when or datetime.now()
        if (conn.name or "").strip():
            name_part = sanitize_component(conn.name, "screenshot", max_length=40)
        else:
            name_part = sanitize_component(conn.host, "screenshot", max_length=40)
        stem = f"{when.strftime('%Y%m%d_%H%M%S')}_{name_part}"
        candidate = directory / f"{stem}.png"
        index = 2
        while candidate.exists():
            candidate = directory / f"{stem}_{index}.png"
            index += 1
        return candidate
