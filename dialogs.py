"""对话框：新建/编辑连接、新建/重命名分组、确认框、设置。"""

from __future__ import annotations

import ipaddress
import re
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMenu, QPushButton, QSpinBox, QVBoxLayout,
    QWidget,
)

from config_store import (
    APP_NAME, DEFAULT_GROUP_PASSWORD, DEFAULT_GROUP_USERNAME, DEFAULT_PASSWORD_PRESETS,
    Config, Connection, Group, config_location_text,
)
from icons import make_icon
from styles import is_dark_theme, theme_color
from win32_utils import (
    DEFAULT_HOTKEY, MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN,
    enable_dark_titlebar, format_hotkey, normalize_hotkey,
)


def _attach_password_menu(parent: QWidget, config: Config, password_edit: QLineEdit) -> None:
    """在密码框右侧内嵌下拉按钮，点击选择已保存密码或添加自定义密码。"""
    action = password_edit.addAction(
        make_icon("chevron-down", theme_color("text_muted"), 16),
        QLineEdit.ActionPosition.TrailingPosition,
    )
    action.setToolTip("选择常用密码")
    action.triggered.connect(
        lambda: _show_password_menu(parent, config, password_edit)
    )


def _show_password_menu(parent: QWidget, config: Config, password_edit: QLineEdit) -> None:
    menu = QMenu(parent)
    presets = list(config.password_presets) or list(DEFAULT_PASSWORD_PRESETS)
    for preset in presets:
        act = menu.addAction(preset)
        act.setData(preset)
        if preset == password_edit.text():
            act.setCheckable(True)
            act.setChecked(True)
    menu.addSeparator()
    act_custom = menu.addAction("自定义密码...")
    pos = password_edit.mapToGlobal(
        QPoint(password_edit.width(), password_edit.height())
    )
    chosen = menu.exec(pos)
    if chosen is None:
        return
    if chosen == act_custom:
        custom, ok = QInputDialog.getText(
            parent, "自定义密码", "请输入要保存的自定义密码：",
            QLineEdit.EchoMode.Normal, password_edit.text(),
        )
        custom = custom or ""
        if not ok or not custom:
            return
        if config.add_password_preset(custom):
            try:
                config.save()
            except OSError:
                pass
        password_edit.setText(custom)
        return
    value = str(chosen.data() or "")
    if value:
        password_edit.setText(value)


class BaseDialog(QDialog):
    """统一处理深色/浅色标题栏。"""

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        enable_dark_titlebar(int(self.winId()), dark=is_dark_theme())


def _header(layout: QVBoxLayout, title: str, subtitle: str = "") -> None:
    title_label = QLabel(title)
    title_label.setObjectName("DialogTitle")
    layout.addWidget(title_label)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setObjectName("DialogSubtitle")
        sub.setWordWrap(True)
        layout.addWidget(sub)


def _buttons_row(dialog: QDialog, layout: QVBoxLayout, ok_text: str, danger: bool = False):
    row = QHBoxLayout()
    row.setContentsMargins(0, 6, 0, 0)
    row.setSpacing(10)
    row.addStretch(1)
    cancel_btn = QPushButton("取消", dialog)
    cancel_btn.setObjectName("SecondaryButton")
    cancel_btn.setAutoDefault(False)
    cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    cancel_btn.clicked.connect(dialog.reject)
    ok_btn = QPushButton(ok_text, dialog)
    ok_btn.setObjectName("DangerButton" if danger else "PrimaryButton")
    ok_btn.setDefault(True)
    ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    row.addWidget(cancel_btn)
    row.addWidget(ok_btn)
    layout.addLayout(row)
    return ok_btn


class TextPromptDialog(BaseDialog):
    def __init__(
        self, parent, title: str, prompt: str, initial: str = "",
        existing: tuple[str, ...] = (), ok_text: str = "确定",
    ):
        super().__init__(parent)
        self._existing = {name for name in existing}
        self._value = ""
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(400)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)
        _header(layout, title, prompt)

        self.edit = QLineEdit(self)
        self.edit.setText(initial)
        self.edit.setPlaceholderText("输入名称")
        self.edit.setMaxLength(40)
        self.edit.selectAll()
        self.edit.returnPressed.connect(self._on_ok)
        layout.addWidget(self.edit)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.ok_btn = _buttons_row(self, layout, ok_text)
        self.ok_btn.clicked.connect(self._on_ok)

    def _on_ok(self) -> None:
        value = self.edit.text().strip()
        if not value:
            self.error_label.setText("名称不能为空")
            self.error_label.show()
            self.edit.setFocus()
            return
        if value in self._existing:
            self.error_label.setText("该名称已存在，请换一个")
            self.error_label.show()
            self.edit.setFocus()
            return
        self._value = value
        self.accept()

    @property
    def value(self) -> str:
        return self._value

    @classmethod
    def get_text(
        cls, parent, title: str, prompt: str, initial: str = "",
        existing: tuple[str, ...] = (), ok_text: str = "确定",
    ) -> str | None:
        dialog = cls(parent, title, prompt, initial, existing, ok_text)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            return dialog.value
        return None


class GroupDialog(BaseDialog):
    """新建/编辑分组，并设置该分组下新建连接的默认账号密码。"""

    def __init__(
        self, parent, config: Config, group: Group | None = None,
        parent_group: Group | None = None,
    ):
        super().__init__(parent)
        self.config = config
        self.group = group
        self.parent_group = parent_group
        self.is_edit = group is not None
        self._data: dict | None = None
        if self.is_edit:
            title = "编辑分组"
        elif parent_group is not None:
            title = "新建子分组"
        else:
            title = "新建分组"
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(470)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        if self.is_edit:
            subtitle = "修改分组名称或默认账号密码；新的默认值只对之后新建的连接生效"
        elif parent_group is not None:
            subtitle = (
                f"在「{parent_group.name}」下新建子分组；"
                "子分组同样可以配置默认账号密码"
            )
        else:
            subtitle = "设置分组名称，以及该分组下新建连接默认使用的账号密码"
        _header(layout, title, subtitle)

        form = QFormLayout()
        form.setContentsMargins(0, 2, 0, 0)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        def add_row(label_text: str, widget: QWidget, required: bool = False):
            label = QLabel(("＊ " if required else "") + label_text, self)
            label.setObjectName("FieldLabel")
            form.addRow(label, widget)

        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText(
            "例如：威海工作站" if parent_group is not None else "例如：生产环境"
        )
        self.name_edit.setMaxLength(40)
        add_row("分组名称", self.name_edit, required=True)

        self.user_edit = QLineEdit(self)
        self.user_edit.setPlaceholderText(
            "可选，留空则沿用上级分组默认账号" if parent_group is not None
            else "可选，例如：Administrator"
        )
        self.user_edit.setMaxLength(100)
        add_row("默认账号", self.user_edit)

        pwd_row = QWidget(self)
        pwd_layout = QHBoxLayout(pwd_row)
        pwd_layout.setContentsMargins(0, 0, 0, 0)
        pwd_layout.setSpacing(8)
        self.password_edit = QLineEdit(pwd_row)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Normal)
        self.password_edit.setPlaceholderText(
            "可选，留空则沿用上级分组默认密码" if parent_group is not None
            else "可选，留空则新建连接时不预填密码"
        )
        self.password_edit.setMaxLength(256)
        _attach_password_menu(self, config, self.password_edit)
        self.show_pwd_btn = QPushButton("隐藏", pwd_row)
        self.show_pwd_btn.setObjectName("SecondaryButton")
        self.show_pwd_btn.setCheckable(True)
        self.show_pwd_btn.setChecked(True)
        self.show_pwd_btn.setFixedWidth(62)
        self.show_pwd_btn.setAutoDefault(False)
        self.show_pwd_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_pwd_btn.toggled.connect(self._toggle_password)
        pwd_layout.addWidget(self.password_edit, 1)
        pwd_layout.addWidget(self.show_pwd_btn)
        add_row("默认密码", pwd_row)

        layout.addLayout(form)

        hint_text = (
            "默认账号密码只用于预填该分组（及其子分组）下新建的连接，不会修改已有连接；"
            "在连接里仍可单独修改。密码以明文保存在程序同目录的配置文件中，请妥善保管。"
        )
        if parent_group is not None and not self.is_edit:
            hint_text = (
                "子分组留空的默认账号密码会沿用上级分组；"
                "子分组下新建连接时自动使用这里的默认值，仍可单独修改。"
            )
        hint = QLabel(hint_text, self)
        hint.setObjectName("FormHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.ok_btn = _buttons_row(self, layout, "保存" if self.is_edit else "创建")
        self.ok_btn.clicked.connect(self._on_save)
        if self.is_edit and group is not None:
            self.name_edit.setText(group.name)
            self.user_edit.setText(group.username)
            self.password_edit.setText(group.password)
        elif parent_group is not None:
            default_user, default_pwd = config.group_defaults(parent_group.id)
            self.user_edit.setText(default_user)
            self.password_edit.setText(default_pwd)
        else:
            self.user_edit.setText(DEFAULT_GROUP_USERNAME)
            self.password_edit.setText(DEFAULT_GROUP_PASSWORD)
        self.name_edit.setFocus()

    def _toggle_password(self, checked: bool) -> None:
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.show_pwd_btn.setText("隐藏" if checked else "显示")

    def _on_save(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            self.error_label.setText("请填写分组名称")
            self.error_label.show()
            self.name_edit.setFocus()
            return
        if self.is_edit and self.group is not None:
            parent_id = self.group.parent_id or ""
        elif self.parent_group is not None:
            parent_id = self.parent_group.id
        else:
            parent_id = ""
        existing = {
            g.name for g in self.config.groups
            if (g.parent_id or "") == parent_id
            and (not self.is_edit or self.group is None or g.id != self.group.id)
        }
        if name in existing:
            self.error_label.setText("该分组名称已存在，请换一个")
            self.error_label.show()
            self.name_edit.setFocus()
            return
        self._data = {
            "name": name,
            "username": self.user_edit.text().strip(),
            "password": self.password_edit.text(),
        }
        self.accept()

    @property
    def data(self) -> dict | None:
        return self._data


class ConfirmDialog(BaseDialog):
    def __init__(
        self, parent, title: str, message: str, ok_text: str = "确定", danger: bool = False,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)
        _header(layout, title)
        label = QLabel(message, self)
        label.setObjectName("DialogMessage")
        label.setWordWrap(True)
        layout.addWidget(label)
        ok_btn = _buttons_row(self, layout, ok_text, danger=danger)
        ok_btn.clicked.connect(self.accept)

    @classmethod
    def confirm(
        cls, parent, title: str, message: str, ok_text: str = "确定", danger: bool = False,
    ) -> bool:
        dialog = cls(parent, title, message, ok_text, danger)
        return dialog.exec() == QDialog.DialogCode.Accepted


_HOST_PORT_RE = re.compile(r"^([^:/\s]+):(\d{1,5})$")


class ConnectionDialog(BaseDialog):
    def __init__(
        self, parent, config: Config, connection: Connection | None = None,
        default_group_id: str | None = None,
    ):
        super().__init__(parent)
        self.config = config
        self.connection = connection
        self.is_edit = connection is not None
        self._data: dict | None = None
        title = "编辑连接" if self.is_edit else "新建连接"
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(500)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        subtitle = (
            f"修改「{connection.display_name}」的连接参数" if self.is_edit
            else "填写远程主机信息，保存后即可在标签页中打开 RDP 会话"
        )
        _header(layout, title, subtitle)

        form = QFormLayout()
        form.setContentsMargins(0, 2, 0, 0)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        def add_row(label_text: str, widget: QWidget, required: bool = False):
            label = QLabel(("＊ " if required else "") + label_text, self)
            label.setObjectName("FieldLabel")
            form.addRow(label, widget)

        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("可选，留空时显示 IP / 主机名，截图目录也使用 IP")
        self.name_edit.setMaxLength(60)
        add_row("连接名称", self.name_edit)

        self.group_combo = QComboBox(self)
        for group in config.groups:
            self.group_combo.addItem(group.name, group.id)
        target_group = default_group_id
        if self.is_edit:
            target_group = connection.group_id
        index = self.group_combo.findData(target_group)
        if index >= 0:
            self.group_combo.setCurrentIndex(index)
        add_row("所属分组", self.group_combo)

        host_row = QWidget(self)
        host_layout = QHBoxLayout(host_row)
        host_layout.setContentsMargins(0, 0, 0, 0)
        host_layout.setSpacing(8)
        self.host_edit = QLineEdit(host_row)
        self.host_edit.setPlaceholderText("192.168.1.100 或 server.example.com")
        self.port_spin = QSpinBox(host_row)
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(3389)
        self.port_spin.setFixedWidth(98)
        self.port_spin.setToolTip("RDP 默认端口为 3389")
        self.port_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.port_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        host_layout.addWidget(self.host_edit, 1)
        port_label = QLabel("端口", host_row)
        port_label.setObjectName("FieldLabel")
        host_layout.addWidget(port_label)
        host_layout.addWidget(self.port_spin)
        add_row("IP / 主机名", host_row, required=True)

        self.user_edit = QLineEdit(self)
        self.user_edit.setPlaceholderText("例如：Administrator")
        self.user_edit.setMaxLength(100)
        add_row("用户名", self.user_edit)

        self.domain_edit = QLineEdit(self)
        self.domain_edit.setPlaceholderText("可选，例如：CORP 或留空")
        self.domain_edit.setMaxLength(100)
        add_row("域", self.domain_edit)

        pwd_row = QWidget(self)
        pwd_layout = QHBoxLayout(pwd_row)
        pwd_layout.setContentsMargins(0, 0, 0, 0)
        pwd_layout.setSpacing(8)
        self.password_edit = QLineEdit(pwd_row)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Normal)
        self.password_edit.setPlaceholderText("可选，留空则连接时手动输入")
        self.password_edit.setMaxLength(256)
        _attach_password_menu(self, config, self.password_edit)
        self.show_pwd_btn = QPushButton("隐藏", pwd_row)
        self.show_pwd_btn.setObjectName("SecondaryButton")
        self.show_pwd_btn.setCheckable(True)
        self.show_pwd_btn.setChecked(True)
        self.show_pwd_btn.setFixedWidth(62)
        self.show_pwd_btn.setAutoDefault(False)
        self.show_pwd_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_pwd_btn.toggled.connect(self._toggle_password)
        pwd_layout.addWidget(self.password_edit, 1)
        pwd_layout.addWidget(self.show_pwd_btn)
        add_row("密码", pwd_row)

        self.note_edit = QLineEdit(self)
        self.note_edit.setPlaceholderText("可选，记录用途、机房位置等")
        self.note_edit.setMaxLength(200)
        add_row("备注", self.note_edit)

        layout.addLayout(form)

        hint = QLabel("密码以明文保存在程序同目录的配置文件中，随程序复制到其他电脑也可直接使用，请妥善保管。", self)
        hint.setObjectName("FormHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.connect_now_check = QCheckBox("保存后立即打开连接", self)
        self.connect_now_check.setChecked(True)
        if self.is_edit:
            self.connect_now_check.hide()
        else:
            layout.addWidget(self.connect_now_check)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.ok_btn = _buttons_row(self, layout, "保存")
        self.ok_btn.clicked.connect(self._on_save)

        self.group_combo.currentIndexChanged.connect(self._on_group_changed)
        self._last_defaults = self._group_defaults(self.group_combo.currentData())
        if self.is_edit and connection is not None:
            self.name_edit.setText(connection.name)
            self.host_edit.setText(connection.host)
            self.port_spin.setValue(int(connection.port or 3389))
            self.user_edit.setText(connection.username)
            self.domain_edit.setText(connection.domain)
            self.password_edit.setText(connection.password)
            self.note_edit.setText(connection.note)
        else:
            # 新建连接：默认带入所属分组的账号密码，仍可自由修改
            self.user_edit.setText(self._last_defaults[0])
            self.password_edit.setText(self._last_defaults[1])
        self._syncing_host = False
        self._host_auto_filled = False
        self._auto_host_value = ""
        if not self.is_edit:
            self.name_edit.textChanged.connect(self._on_name_changed)
            self.host_edit.textChanged.connect(self._on_host_edited)
        self.name_edit.setFocus()

    @staticmethod
    def _is_ip_literal(value: str) -> bool:
        if not value:
            return False
        try:
            ipaddress.ip_address(value)
            return True
        except ValueError:
            return False

    def _set_host_from_name(self, value: str) -> None:
        self._syncing_host = True
        self.host_edit.setText(value)
        self._syncing_host = False
        self._host_auto_filled = bool(value)
        self._auto_host_value = value

    def _on_host_edited(self, _text: str) -> None:
        if self._syncing_host:
            return
        self._host_auto_filled = False
        self._auto_host_value = ""

    def _on_name_changed(self, text: str) -> None:
        if self.is_edit:
            return
        name = text.strip()
        if self._is_ip_literal(name):
            if not self.host_edit.text().strip() or self._host_auto_filled:
                if self.host_edit.text() != name:
                    self._set_host_from_name(name)
        elif (
            self._host_auto_filled
            and self.host_edit.text() == self._auto_host_value
        ):
            self._set_host_from_name("")

    def _group_defaults(self, group_id) -> tuple[str, str]:
        if not group_id:
            return ("", "")
        return self.config.group_defaults(str(group_id))

    def _on_group_changed(self, _index: int) -> None:
        new_defaults = self._group_defaults(self.group_combo.currentData())
        if not self.is_edit:
            current_user = self.user_edit.text().strip()
            current_pwd = self.password_edit.text()
            old_user, old_pwd = self._last_defaults
            untouched = (
                (current_user == old_user.strip() and current_pwd == old_pwd)
                or (not current_user and not current_pwd)
            )
            if untouched:
                self.user_edit.setText(new_defaults[0])
                self.password_edit.setText(new_defaults[1])
        self._last_defaults = new_defaults

    def _toggle_password(self, checked: bool) -> None:
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.show_pwd_btn.setText("隐藏" if checked else "显示")

    def _show_error(self, text: str, focus: QWidget | None = None) -> None:
        self.error_label.setText(text)
        self.error_label.show()
        if focus is not None:
            focus.setFocus()

    def _on_save(self) -> None:
        name = self.name_edit.text().strip()
        host = self.host_edit.text().strip()
        port = int(self.port_spin.value())
        if host.lower().startswith("rdp://"):
            host = host[6:]
        if not host:
            self._show_error("请填写 IP 或主机名", self.host_edit)
            return
        if any(ch.isspace() for ch in host):
            self._show_error("IP / 主机名中不能包含空格", self.host_edit)
            return
        match = _HOST_PORT_RE.match(host)
        if match:
            host = match.group(1)
            parsed_port = int(match.group(2))
            if 1 <= parsed_port <= 65535:
                port = parsed_port
        group_id = self.group_combo.currentData()
        if not group_id:
            self._show_error("请先创建一个分组")
            return
        self._data = {
            "group_id": group_id,
            "name": name,
            "host": host,
            "port": port,
            "username": self.user_edit.text().strip(),
            "domain": self.domain_edit.text().strip(),
            "password": self.password_edit.text(),
            "note": self.note_edit.text().strip(),
            "connect_now": bool(self.connect_now_check.isChecked()) and not self.is_edit,
        }
        self.accept()

    @property
    def data(self) -> dict | None:
        return self._data


class PasswordDialog(BaseDialog):
    """连接未保存密码时，用统一的深色弹窗询问远程桌面密码。"""

    def __init__(self, parent, conn: Connection, group_name: str):
        super().__init__(parent)
        self._result: tuple[str, bool] | None = None
        self.setWindowTitle("输入远程桌面密码")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        _header(layout, "输入远程桌面密码", f"连接到「{conn.display_name}」")
        user = conn.username or "未指定用户名"
        if conn.domain:
            user = f"{conn.domain}\\{user}"
        port = f":{conn.port}" if int(conn.port or 3389) != 3389 else ""
        meta = QLabel(f"{user}@{conn.host}{port}  ·  分组：{group_name}", self)
        meta.setObjectName("DialogSubtitle")
        meta.setWordWrap(True)
        layout.addWidget(meta)

        pwd_row = QWidget(self)
        row = QHBoxLayout(pwd_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.password_edit = QLineEdit(pwd_row)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("请输入远程桌面密码")
        self.password_edit.setMaxLength(256)
        self.password_edit.returnPressed.connect(self._on_ok)
        self.show_pwd_btn = QPushButton("显示", pwd_row)
        self.show_pwd_btn.setObjectName("SecondaryButton")
        self.show_pwd_btn.setCheckable(True)
        self.show_pwd_btn.setFixedWidth(62)
        self.show_pwd_btn.setAutoDefault(False)
        self.show_pwd_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_pwd_btn.toggled.connect(self._toggle_password)
        row.addWidget(self.password_edit, 1)
        row.addWidget(self.show_pwd_btn)
        layout.addWidget(pwd_row)

        self.remember_check = QCheckBox("记住密码（明文保存在程序配置文件中）", self)
        self.remember_check.setChecked(True)
        layout.addWidget(self.remember_check)

        hint = QLabel("记住后密码会明文保存在程序同目录的配置文件中，请妥善保管。", self)
        hint.setObjectName("FormHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.ok_btn = _buttons_row(self, layout, "连接")
        self.ok_btn.clicked.connect(self._on_ok)
        self.password_edit.setFocus()

    def _toggle_password(self, checked: bool) -> None:
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.show_pwd_btn.setText("隐藏" if checked else "显示")

    def _on_ok(self) -> None:
        password = self.password_edit.text()
        if not password:
            self.error_label.setText("请输入密码")
            self.error_label.show()
            self.password_edit.setFocus()
            return
        self._result = (password, bool(self.remember_check.isChecked()))
        self.accept()

    @property
    def result(self) -> tuple[str, bool] | None:
        return self._result

    @classmethod
    def get_password(
        cls, parent, conn: Connection, group_name: str,
    ) -> tuple[str, bool] | None:
        dialog = cls(parent, conn, group_name)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            return dialog.result
        return None


class HotkeyEdit(QLineEdit):
    """点击后按下组合键即可录入新的全局快捷键。"""

    hotkey_invalid = pyqtSignal(str)

    _MODIFIER_KEYS = {
        Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta,
        Qt.Key.Key_AltGr, Qt.Key.Key_CapsLock, Qt.Key.Key_NumLock,
        Qt.Key.Key_ScrollLock,
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("HotkeyEdit")
        self.setReadOnly(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setPlaceholderText("点击后按下组合键，例如 Ctrl+Alt+S")
        self.setToolTip("点击输入框后直接按下新的组合键（需包含 Ctrl / Alt / Shift / Win 之一）")

    @staticmethod
    def _qt_key_to_vk(key: int) -> int:
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            return int(key)
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            return int(key)
        if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
            return 0x70 + (int(key) - int(Qt.Key.Key_F1))
        mapping = {
            Qt.Key.Key_Space: 0x20, Qt.Key.Key_Tab: 0x09,
            Qt.Key.Key_Backspace: 0x08, Qt.Key.Key_Return: 0x0D,
            Qt.Key.Key_Enter: 0x0D, Qt.Key.Key_Escape: 0x1B,
            Qt.Key.Key_Insert: 0x2D, Qt.Key.Key_Delete: 0x2E,
            Qt.Key.Key_Home: 0x24, Qt.Key.Key_End: 0x23,
            Qt.Key.Key_PageUp: 0x21, Qt.Key.Key_PageDown: 0x22,
            Qt.Key.Key_Left: 0x25, Qt.Key.Key_Up: 0x26,
            Qt.Key.Key_Right: 0x27, Qt.Key.Key_Down: 0x28,
            Qt.Key.Key_Print: 0x2C, Qt.Key.Key_Pause: 0x13,
            Qt.Key.Key_ScrollLock: 0x91,
        }
        return mapping.get(key, 0)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in self._MODIFIER_KEYS:
            event.accept()
            return
        modifiers = 0
        qt_mods = event.modifiers()
        if qt_mods & Qt.KeyboardModifier.ControlModifier:
            modifiers |= MOD_CONTROL
        if qt_mods & Qt.KeyboardModifier.AltModifier:
            modifiers |= MOD_ALT
        if qt_mods & Qt.KeyboardModifier.ShiftModifier:
            modifiers |= MOD_SHIFT
        if qt_mods & Qt.KeyboardModifier.MetaModifier:
            modifiers |= MOD_WIN
        vk = int(event.nativeVirtualKey() or 0)
        if not vk:
            vk = self._qt_key_to_vk(event.key())
        text = format_hotkey(modifiers, vk) if (modifiers and vk) else None
        if not text:
            self.hotkey_invalid.emit("请按下包含 Ctrl / Alt / Shift / Win 的组合键")
            event.accept()
            return
        self.setText(text)
        event.accept()


class SettingsDialog(BaseDialog):
    def __init__(self, parent, config: Config):
        super().__init__(parent)
        self.config = config
        self._data: dict | None = None
        self._pending_import: Config | None = None
        self.setWindowTitle("设置")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        _header(layout, "设置", "截图归档、全局快捷键与外观选项")

        label = QLabel("截图保存根目录", self)
        label.setObjectName("FieldLabel")
        layout.addWidget(label)
        root_row = QWidget(self)
        row = QHBoxLayout(root_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.root_edit = QLineEdit(root_row)
        self.root_edit.setText(str(config.screenshot_root))
        self.root_edit.setPlaceholderText("选择截图保存的根目录")
        browse_btn = QPushButton("浏览…", root_row)
        browse_btn.setObjectName("SecondaryButton")
        browse_btn.setAutoDefault(False)
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.clicked.connect(self._browse)
        row.addWidget(self.root_edit, 1)
        row.addWidget(browse_btn)
        layout.addWidget(root_row)

        archive_hint = QLabel(
            "截图会按「根目录 / 分组名称 / 连接名称 / 时间_连接名.png」自动归档；"
            "连接未填写名称时，目录和文件名使用 IP（非 3389 端口时附带端口）。",
            self,
        )
        archive_hint.setObjectName("FormHint")
        archive_hint.setWordWrap(True)
        layout.addWidget(archive_hint)

        hotkey_label = QLabel("一键截图全局快捷键", self)
        hotkey_label.setObjectName("FieldLabel")
        layout.addWidget(hotkey_label)
        hotkey_row = QWidget(self)
        hk_layout = QHBoxLayout(hotkey_row)
        hk_layout.setContentsMargins(0, 0, 0, 0)
        hk_layout.setSpacing(8)
        self.hotkey_edit = HotkeyEdit(hotkey_row)
        self.hotkey_edit.setText(normalize_hotkey(config.screenshot_hotkey))
        self.hotkey_edit.hotkey_invalid.connect(self._show_error)
        reset_hk_btn = QPushButton("恢复默认", hotkey_row)
        reset_hk_btn.setObjectName("SecondaryButton")
        reset_hk_btn.setAutoDefault(False)
        reset_hk_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_hk_btn.clicked.connect(lambda: self.hotkey_edit.setText(DEFAULT_HOTKEY))
        hk_layout.addWidget(self.hotkey_edit, 1)
        hk_layout.addWidget(reset_hk_btn)
        layout.addWidget(hotkey_row)
        hotkey_hint = QLabel(
            "点击输入框后直接按下新的组合键（需包含 Ctrl / Alt / Shift / Win 之一）；"
            "若组合键被其他程序占用，启动时会提示注册失败。",
            self,
        )
        hotkey_hint.setObjectName("FormHint")
        hotkey_hint.setWordWrap(True)
        layout.addWidget(hotkey_hint)

        appearance_card = QFrame(self)
        appearance_card.setObjectName("DialogCard")
        appearance_layout = QHBoxLayout(appearance_card)
        appearance_layout.setContentsMargins(14, 12, 14, 12)
        appearance_layout.setSpacing(12)
        theme_label = QLabel("界面主题", appearance_card)
        theme_label.setObjectName("FieldLabel")
        self.theme_combo = QComboBox(appearance_card)
        self.theme_combo.addItem("跟随时间自动切换（06:00–18:00 白天，其余黑夜）", "auto")
        self.theme_combo.addItem("白天模式（浅色）", "light")
        self.theme_combo.addItem("黑夜模式（深色）", "dark")
        theme_index = self.theme_combo.findData(config.theme or "auto")
        self.theme_combo.setCurrentIndex(theme_index if theme_index >= 0 else 0)
        appearance_layout.addWidget(theme_label)
        appearance_layout.addWidget(self.theme_combo, 1)
        layout.addWidget(appearance_card)

        suspend_card = QFrame(self)
        suspend_card.setObjectName("DialogCard")
        suspend_layout = QHBoxLayout(suspend_card)
        suspend_layout.setContentsMargins(14, 12, 14, 12)
        suspend_layout.setSpacing(12)
        suspend_label = QLabel("后台标签自动休眠", suspend_card)
        suspend_label.setObjectName("FieldLabel")
        self.suspend_spin = QSpinBox(suspend_card)
        self.suspend_spin.setRange(0, 720)
        self.suspend_spin.setValue(max(0, min(720, int(config.background_suspend_minutes))))
        self.suspend_spin.setSpecialValueText("关闭")
        self.suspend_spin.setSuffix(" 分钟")
        self.suspend_spin.setFixedWidth(120)
        self.suspend_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.suspend_spin.setToolTip("后台标签超过该时间未查看时自动断开连接以释放内存，切换回来自动重连")
        suspend_layout.addWidget(suspend_label)
        suspend_layout.addWidget(self.suspend_spin)
        suspend_layout.addStretch(1)
        layout.addWidget(suspend_card)
        suspend_hint = QLabel(
            "后台标签超过设定时间未查看时自动断开连接以释放内存和 CPU，"
            "切换回该标签会自动重连；设为 0 表示关闭。",
            self,
        )
        suspend_hint.setObjectName("FormHint")
        suspend_hint.setWordWrap(True)
        layout.addWidget(suspend_hint)

        card = QFrame(self)
        card.setObjectName("DialogCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(10)
        self.clipboard_check = QCheckBox("连接时共享剪贴板（远程与本地可互相复制粘贴）", card)
        self.clipboard_check.setChecked(config.clipboard_redirect)
        self.copy_check = QCheckBox("一键截图后同时复制到剪贴板", card)
        self.copy_check.setChecked(config.copy_to_clipboard)
        card_layout.addWidget(self.clipboard_check)
        card_layout.addWidget(self.copy_check)
        layout.addWidget(card)

        backup_label = QLabel("配置备份与迁移", self)
        backup_label.setObjectName("FieldLabel")
        layout.addWidget(backup_label)
        backup_row = QWidget(self)
        backup_layout = QHBoxLayout(backup_row)
        backup_layout.setContentsMargins(0, 0, 0, 0)
        backup_layout.setSpacing(8)
        self.export_btn = QPushButton("导出配置…", backup_row)
        self.export_btn.setObjectName("SecondaryButton")
        self.export_btn.setAutoDefault(False)
        self.export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_btn.clicked.connect(self._export_config)
        self.import_btn = QPushButton("导入配置…", backup_row)
        self.import_btn.setObjectName("SecondaryButton")
        self.import_btn.setAutoDefault(False)
        self.import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_btn.clicked.connect(self._import_config)
        backup_layout.addWidget(self.export_btn)
        backup_layout.addWidget(self.import_btn)
        backup_layout.addStretch(1)
        layout.addWidget(backup_row)
        backup_hint = QLabel(
            "配置保存在程序同目录的隐藏配置文件中，密码为明文保存；"
            "更换电脑时把 exe 与该配置文件一起复制即可，也可用导出/导入迁移。请妥善保管配置文件。",
            self,
        )
        backup_hint.setObjectName("FormHint")
        backup_hint.setWordWrap(True)
        layout.addWidget(backup_hint)
        self.config_status = QLabel("", self)
        self.config_status.setObjectName("FormHint")
        self.config_status.setWordWrap(True)
        self.config_status.hide()
        layout.addWidget(self.config_status)

        cfg_label = QLabel(f"配置文件（已隐藏）：{config_location_text()}", self)
        cfg_label.setObjectName("FormHint")
        cfg_label.setWordWrap(True)
        cfg_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(cfg_label)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.ok_btn = _buttons_row(self, layout, "保存设置")
        self.ok_btn.clicked.connect(self._on_save)

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()

    def _export_config(self) -> None:
        default_name = f"{APP_NAME}_配置备份_{datetime.now():%Y%m%d_%H%M%S}.json"
        chosen, _filter = QFileDialog.getSaveFileName(
            self, "导出配置", str(Path.home() / default_name), "JSON 配置文件 (*.json)",
        )
        if not chosen:
            return
        target = Path(chosen)
        if target.suffix.lower() != ".json":
            target = target.with_suffix(".json")
        try:
            self.config.export_to(target)
        except Exception as exc:
            self._show_error(f"导出失败：{exc}")
            return
        self.error_label.hide()
        self.config_status.setText(f"已导出配置：{target}")
        self.config_status.show()

    def _import_config(self) -> None:
        chosen, _filter = QFileDialog.getOpenFileName(
            self, "导入配置", str(Path.home()),
            "JSON 配置文件 (*.json);;所有文件 (*.*)",
        )
        if not chosen:
            return
        try:
            imported = Config.from_file(chosen)
        except Exception as exc:
            self._show_error(f"导入失败：{exc}")
            return
        self._pending_import = imported
        self.error_label.hide()
        self.root_edit.setText(str(imported.screenshot_root))
        self.hotkey_edit.setText(normalize_hotkey(imported.screenshot_hotkey))
        theme_index = self.theme_combo.findData(imported.theme or "auto")
        self.theme_combo.setCurrentIndex(theme_index if theme_index >= 0 else 0)
        self.clipboard_check.setChecked(imported.clipboard_redirect)
        self.copy_check.setChecked(imported.copy_to_clipboard)
        self.suspend_spin.setValue(max(0, min(720, int(imported.background_suspend_minutes))))
        self.config_status.setText(
            f"已读取配置：{len(imported.groups)} 个分组，{len(imported.connections)} 个连接。"
            "点击「保存设置」后应用并覆盖当前配置。"
        )
        self.config_status.show()

    def _browse(self) -> None:
        start = self.root_edit.text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "选择截图保存根目录", start)
        if chosen:
            self.root_edit.setText(chosen)

    def _on_save(self) -> None:
        text = self.root_edit.text().strip()
        if not text:
            self._show_error("截图保存根目录不能为空")
            return
        path = Path(text).expanduser()
        try:
            path.mkdir(parents=True, exist_ok=True)
            if not path.is_dir():
                raise NotADirectoryError(str(path))
        except Exception as exc:
            self._show_error(f"无法使用该目录：{exc}")
            return
        hotkey = normalize_hotkey(self.hotkey_edit.text().strip())
        if hotkey != self.hotkey_edit.text().strip():
            self.hotkey_edit.setText(hotkey)
        self._data = {
            "screenshot_root": path,
            "clipboard_redirect": bool(self.clipboard_check.isChecked()),
            "copy_to_clipboard": bool(self.copy_check.isChecked()),
            "theme": self.theme_combo.currentData() or "auto",
            "screenshot_hotkey": hotkey,
            "background_suspend_minutes": int(self.suspend_spin.value()),
        }
        if self._pending_import is not None:
            imported = self._pending_import
            imported.screenshot_root = path
            imported.clipboard_redirect = self._data["clipboard_redirect"]
            imported.copy_to_clipboard = self._data["copy_to_clipboard"]
            imported.theme = self._data["theme"]
            imported.screenshot_hotkey = hotkey
            imported.background_suspend_minutes = self._data["background_suspend_minutes"]
            self._data["import_config"] = imported
        self.accept()

    @property
    def data(self) -> dict | None:
        return self._data
