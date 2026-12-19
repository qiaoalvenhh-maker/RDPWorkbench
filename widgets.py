"""主界面用到的自定义控件：侧边栏、分组卡片、标签页覆盖层、空状态、Toast 等。"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PyQt6.QtCore import (
    QEasingCurve, QEvent, QMimeData, QPoint, QPointF, QPropertyAnimation, QRect,
    QRectF, QSize, Qt, QTimer, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QDrag, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter,
    QPen, QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit,
    QMenu, QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from config_store import Config, Connection, Group
from icons import (
    STATE_COLORS, make_app_pixmap, make_icon, make_pixmap, make_status_icon,
)
from styles import is_light_theme, theme_color


CONN_MIME = "application/x-rdp-connection"
GROUP_MIME = "application/x-rdp-group"
TAB_MIME = "application/x-rdp-tab"


def repolish(widget: QWidget) -> None:
    style = widget.style()
    if style:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


class ElidedLabel(QLabel):
    """单行省略文本标签，避免长名称撑破侧边栏。"""

    def __init__(
        self, text: str = "", color: str = "#E8F0FA", parent=None,
        fit_full: bool = False,
    ):
        super().__init__(parent)
        self._full_text = text
        self._color = QColor(color)
        self._fit_full = fit_full
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setToolTip(text)

    def set_full_text(self, text: str) -> None:
        self._full_text = text
        self.setToolTip(text)
        self.update()

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    @property
    def full_text(self) -> str:
        return self._full_text

    def _fitted_font(self) -> QFont:
        font = self.font()
        if not self._fit_full:
            return font
        width = max(0, self.width())
        if QFontMetrics(font).horizontalAdvance(self._full_text) <= width:
            return font
        font = QFont(font)
        size = font.pixelSize() if font.pixelSize() > 0 else max(
            9, int(round(font.pointSizeF() * 96 / 72)),
        )
        while size > 9:
            size -= 1
            font.setPixelSize(size)
            if QFontMetrics(font).horizontalAdvance(self._full_text) <= width:
                break
        return font

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setPen(QPen(self._color))
        font = self._fitted_font()
        painter.setFont(font)
        elided = QFontMetrics(font).elidedText(
            self._full_text, Qt.TextElideMode.ElideRight, max(0, self.width())
        )
        painter.drawText(
            self.rect(),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elided,
        )
        painter.end()


class Spinner(QWidget):
    def __init__(self, parent=None, size: int = 48):
        super().__init__(parent)
        self._angle = 0
        self.setFixedSize(size, size)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def _tick(self) -> None:
        self._angle = (self._angle + 7) % 360
        self.update()

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(6, 6, self.width() - 12, self.height() - 12)
        pen = QPen(QColor(theme_color("spinner_track")), 4.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)
        pen.setColor(QColor(theme_color("accent")))
        p.setPen(pen)
        p.drawArc(rect, int(-self._angle * 16), int(110 * 16))
        p.end()


class SessionOverlay(QWidget):
    """标签页里的连接中 / 已断开提示层，避免直接暴露空白 RDP 控件。"""

    reconnect_requested = pyqtSignal()
    close_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SessionOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(36, 28, 36, 28)
        root.setSpacing(0)
        root.addStretch(1)

        self.spinner = Spinner(self, 52)
        root.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(16)

        self.icon_holder = QFrame(self)
        self.icon_holder.setObjectName("OverlayIconCircle")
        self.icon_holder.setFixedSize(84, 84)
        icon_layout = QVBoxLayout(self.icon_holder)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        self.icon_label = QLabel(self.icon_holder)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_layout.addWidget(self.icon_label)
        root.addWidget(self.icon_holder, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(18)

        self.title_label = QLabel("正在连接远程桌面", self)
        self.title_label.setObjectName("OverlayTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.title_label)
        root.addSpacing(8)

        self.subtitle_label = QLabel("", self)
        self.subtitle_label.setObjectName("OverlaySubtitle")
        self.subtitle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setFixedWidth(520)
        root.addWidget(self.subtitle_label, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(8)

        self.meta_label = QLabel("", self)
        self.meta_label.setObjectName("OverlayMeta")
        self.meta_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meta_label.setWordWrap(True)
        self.meta_label.setFixedWidth(520)
        root.addWidget(self.meta_label, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(14)

        self.badge_label = QLabel("", self)
        self.badge_label.setObjectName("OverlayBadge")
        self.badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.badge_label, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(18)

        self.button_row = QWidget(self)
        row = QHBoxLayout(self.button_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.reconnect_button = QPushButton("重新连接", self.button_row)
        self.reconnect_button.setObjectName("PrimaryButton")
        self.reconnect_button.setIcon(make_icon("refresh", "#052E2B", 16))
        self.reconnect_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reconnect_button.clicked.connect(self.reconnect_requested.emit)
        self.close_button = QPushButton("关闭标签", self.button_row)
        self.close_button.setObjectName("SecondaryButton")
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.close_requested.emit)
        row.addWidget(self.reconnect_button)
        row.addWidget(self.close_button)
        root.addWidget(self.button_row, 0, Qt.AlignmentFlag.AlignHCenter)

        root.addStretch(2)
        self.set_connecting_texts("", "", "")

    # ------------------------------------------------------------------ 状态切换
    def _meta_text(self, conn: Connection | None, group_name: str) -> str:
        if conn is None:
            return ""
        user = conn.username or "未指定用户名"
        if conn.domain:
            user = f"{conn.domain}\\{user}"
        port = f":{conn.port}" if int(conn.port or 3389) != 3389 else ""
        group = f"分组：{group_name}" if group_name else ""
        parts = [f"{user}@{conn.host}{port}"]
        if group:
            parts.append(group)
        return "  ·  ".join(parts)

    def set_connecting_texts(self, name: str, meta: str, badge: str = "") -> None:
        self.title_label.setText("正在连接远程桌面")
        self.subtitle_label.setText(name or "请稍候…")
        self.meta_label.setText(meta)
        self.badge_label.setText(badge or "正在建立安全连接，请稍候")
        self.badge_label.setVisible(True)
        self.spinner.setVisible(True)
        self.spinner.start()
        self.icon_holder.setVisible(False)
        self.button_row.setVisible(False)

    def show_connecting(self, conn: Connection, group_name: str) -> None:
        self.set_connecting_texts(conn.display_name, self._meta_text(conn, group_name))

    def show_disconnected(
        self, conn: Connection, group_name: str, message: str = "",
        title: str = "连接已断开",
    ) -> None:
        self.spinner.stop()
        self.spinner.setVisible(False)
        self.icon_holder.setVisible(True)
        self.icon_label.setPixmap(make_pixmap("monitor", theme_color("overlay_icon"), 38))
        self.title_label.setText(title)
        self.subtitle_label.setText(message or "远程会话已结束，可以重新连接或关闭标签。")
        self.meta_label.setText(self._meta_text(conn, group_name))
        self.badge_label.setVisible(False)
        self.button_row.setVisible(True)

    def apply_theme(self) -> None:
        if self.icon_holder.isVisible():
            self.icon_label.setPixmap(make_pixmap("monitor", theme_color("overlay_icon"), 38))
        self.spinner.update()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        gradient = QLinearGradient(0, 0, self.width(), self.height())
        gradient.setColorAt(0.0, QColor(theme_color("overlay_bg1")))
        gradient.setColorAt(0.55, QColor(theme_color("overlay_bg2")))
        gradient.setColorAt(1.0, QColor(theme_color("overlay_bg3")))
        p.fillRect(self.rect(), gradient)

        # 淡色光晕与网格点，增加一点层次感
        p.setPen(Qt.PenStyle.NoPen)
        light = is_light_theme()
        glow = QColor(theme_color("accent"))
        glow.setAlpha(24 if light else 16)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(self.width() * 0.5, self.height() * 0.42), 240, 240)
        glow2 = QColor("#0EA5E9")
        glow2.setAlpha(20 if light else 12)
        p.setBrush(QBrush(glow2))
        p.drawEllipse(QPointF(self.width() * 0.78, self.height() * 0.16), 150, 150)
        p.setBrush(Qt.BrushStyle.NoBrush)
        dot = QColor(theme_color("overlay_dot"))
        dot.setAlpha(110 if light else 70)
        p.setPen(QPen(dot, 1.2))
        step = 32
        for y in range(24, self.height(), step):
            for x in range(24, self.width(), step):
                p.drawPoint(x, y)
        p.end()


class ConnectionItem(QFrame):
    clicked = pyqtSignal(str)
    double_clicked = pyqtSignal(str)
    context_menu = pyqtSignal(str, QPoint)
    reorder_requested = pyqtSignal(str, str, str)

    def __init__(
        self, conn: Connection, state: str = "idle", selected: bool = False, parent=None,
    ):
        super().__init__(parent)
        self.conn_id = conn.id
        self.group_id = conn.group_id
        self._drag_ids: list[str] = []
        self._press_pos: QPoint | None = None
        self._drag_started = False
        self.setObjectName("ConnectionItem")
        self.setProperty("selected", "true" if selected else "false")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(50)
        self.setAcceptDrops(True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 4, 1, 4)
        layout.setSpacing(5)

        self.dot = QLabel(self)
        self.dot.setFixedSize(12, 12)
        self.dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)
        self.name_label = ElidedLabel(conn.display_name, theme_color("conn_name"), self)
        self.name_label.setObjectName("ConnName")
        self.name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.host_label = ElidedLabel("", theme_color("conn_host"), self)
        self.host_label.setObjectName("ConnHost")
        self.host_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text_col.addWidget(self.name_label)
        text_col.addWidget(self.host_label)
        layout.addLayout(text_col, 1)

        host_text = conn.host
        if int(conn.port or 3389) != 3389:
            host_text += f":{conn.port}"
        self.host_label.set_full_text(host_text)
        if conn.display_name == host_text:
            # 未单独命名或名称就是 IP 时，不重复显示第二行
            self.host_label.hide()
            text_col.insertStretch(0, 1)
            text_col.addStretch(1)
        self.set_state(state)
        self.setToolTip("")

    def set_state(self, state: str) -> None:
        icon = make_status_icon(state, 12)
        self.dot.setPixmap(icon.pixmap(QSize(12, 12)))

    def set_selected(self, selected: bool) -> None:
        value = "true" if selected else "false"
        if self.property("selected") != value:
            self.setProperty("selected", value)
            repolish(self)

    def set_drag_ids(self, conn_ids: list[str]) -> None:
        self._drag_ids = list(conn_ids)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._drag_started = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if (
            self._press_pos is not None
            and not self._drag_started
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._press_pos).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            self._drag_started = True
            drag = QDrag(self)
            mime = QMimeData()
            ids = [cid for cid in self._drag_ids if cid]
            if self.conn_id not in ids:
                ids = [self.conn_id]
            payload_data = {"id": self.conn_id, "group_id": self.group_id}
            if len(ids) > 1:
                payload_data["ids"] = ids
            payload = json.dumps(payload_data, ensure_ascii=False)
            mime.setData(CONN_MIME, payload.encode("utf-8"))
            drag.setMimeData(mime)
            pixmap = self.grab()
            drag.setPixmap(pixmap)
            drag.setHotSpot(self._press_pos)
            drag.exec(Qt.DropAction.MoveAction)
            self._press_pos = None
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        was_drag = self._drag_started
        self._press_pos = None
        self._drag_started = False
        if (
            event.button() == Qt.MouseButton.LeftButton
            and not was_drag
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit(self.conn_id)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self.conn_id)
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.context_menu.emit(self.conn_id, event.globalPos())

    def _set_conn_drop(self, position: str) -> None:
        if self.property("connDrop") != position:
            self.setProperty("connDrop", position)
            self.update()

    def _conn_payload(self, event) -> tuple[str, str] | None:
        try:
            raw = bytes(event.mimeData().data(CONN_MIME)).decode("utf-8", errors="ignore")
            try:
                data = json.loads(raw)
                if isinstance(data, dict) and data.get("id"):
                    return str(data["id"]), str(data.get("group_id") or "")
            except Exception:
                pass
            if raw:
                return raw, ""
        except Exception:
            pass
        return None

    def _drop_position(self, y: float) -> str:
        return "before" if y < self.height() / 2 else "after"

    def _can_drop_conn(self, event) -> tuple[str, str] | None:
        if not event.mimeData().hasFormat(CONN_MIME):
            return None
        payload = self._conn_payload(event)
        if not payload:
            return None
        try:
            raw = bytes(event.mimeData().data(CONN_MIME)).decode("utf-8", errors="ignore")
            data = json.loads(raw)
            if isinstance(data, dict) and isinstance(data.get("ids"), list) and len(data["ids"]) > 1:
                return None
        except Exception:
            pass
        source_id, source_group = payload
        if not source_id or source_id == self.conn_id:
            return None
        if source_group != self.group_id:
            return None
        return payload

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._can_drop_conn(event):
            self._set_conn_drop(self._drop_position(event.position().y()))
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._can_drop_conn(event):
            self._set_conn_drop(self._drop_position(event.position().y()))
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._set_conn_drop("")
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_conn_drop("")
        payload = self._can_drop_conn(event)
        if payload:
            source_id, _source_group = payload
            position = self._drop_position(event.position().y())
            self.reorder_requested.emit(source_id, self.conn_id, position)
            event.acceptProposedAction()
        else:
            event.ignore()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        position = self.property("connDrop")
        if position in ("before", "after"):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pen = QPen(QColor(theme_color("accent")), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            y = 1.5 if position == "before" else self.height() - 1.5
            p.drawLine(10, int(y), self.width() - 10, int(y))
            p.end()


class GroupHeader(QFrame):
    clicked = pyqtSignal()
    context_menu = pyqtSignal(QPoint)
    connections_dropped = pyqtSignal(list, str)
    group_dropped = pyqtSignal(str, str, str)

    def __init__(self, group: Group, count: int, parent=None):
        super().__init__(parent)
        self.group_id = group.id
        self.parent_id = group.parent_id or ""
        self._press_pos: QPoint | None = None
        self._drag_started = False
        self.setObjectName("GroupHeader")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFixedHeight(38)
        self.setAcceptDrops(True)
        self.setToolTip("")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(7)

        self.chevron = QLabel(self)
        self.chevron.setFixedSize(14, 14)
        self.chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.chevron.setPixmap(
            make_icon(
                "chevron-down" if not group.collapsed else "chevron-right",
                theme_color("text_muted"), 14,
            ).pixmap(QSize(14, 14))
        )
        layout.addWidget(self.chevron)

        dot = QLabel(self)
        dot.setFixedSize(9, 9)
        dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        dot.setStyleSheet(f"background-color: {group.color}; border-radius: 4px;")
        layout.addWidget(dot)

        self.name_label = ElidedLabel(group.name, theme_color("group_name"), self)
        self.name_label.setObjectName("GroupName")
        self.name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.name_label, 1)

        self.count_label = QLabel(str(count), self)
        self.count_label.setObjectName("GroupCount")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.count_label)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._drag_started = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if (
            self._press_pos is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and not self._drag_started
        ):
            distance = (event.position().toPoint() - self._press_pos).manhattanLength()
            if distance >= QApplication.startDragDistance():
                self._drag_started = True
                drag = QDrag(self)
                mime = QMimeData()
                payload = json.dumps(
                    {"id": self.group_id, "parent_id": self.parent_id},
                    ensure_ascii=False,
                )
                mime.setData(GROUP_MIME, payload.encode("utf-8"))
                drag.setMimeData(mime)
                pixmap = self.grab()
                drag.setPixmap(pixmap)
                drag.setHotSpot(self._press_pos)
                drag.exec(Qt.DropAction.MoveAction)
                self._press_pos = None
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        was_dragging = self._drag_started
        self._press_pos = None
        self._drag_started = False
        if (
            not was_dragging
            and event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.context_menu.emit(event.globalPos())

    def set_selected(self, selected: bool) -> None:
        value = "true" if selected else "false"
        if self.property("selected") != value:
            self.setProperty("selected", value)
            repolish(self)

    def _set_drag_over(self, active: bool) -> None:
        value = "true" if active else "false"
        if self.property("dragOver") != value:
            self.setProperty("dragOver", value)
            repolish(self)

    def _set_group_drop(self, position: str) -> None:
        if self.property("groupDrop") != position:
            self.setProperty("groupDrop", position)
            repolish(self)

    def _group_drag_payload(self, event) -> dict | None:
        try:
            raw = bytes(event.mimeData().data(GROUP_MIME)).decode("utf-8")
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return None

    def _group_drop_position(self, y: float) -> str:
        return "before" if y < self.height() / 2 else "after"

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(CONN_MIME):
            event.acceptProposedAction()
            self._set_drag_over(True)
            return
        if event.mimeData().hasFormat(GROUP_MIME):
            data = self._group_drag_payload(event)
            if (
                data
                and data.get("id") != self.group_id
                and str(data.get("parent_id") or "") == self.parent_id
            ):
                event.acceptProposedAction()
                self._set_group_drop(
                    self._group_drop_position(event.position().y())
                )
            else:
                event.ignore()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(CONN_MIME):
            event.acceptProposedAction()
            return
        if event.mimeData().hasFormat(GROUP_MIME):
            data = self._group_drag_payload(event)
            if (
                data
                and data.get("id") != self.group_id
                and str(data.get("parent_id") or "") == self.parent_id
            ):
                self._set_group_drop(
                    self._group_drop_position(event.position().y())
                )
                event.acceptProposedAction()
            else:
                event.ignore()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)
        self._set_group_drop("")
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)
        self._set_group_drop("")
        if event.mimeData().hasFormat(CONN_MIME):
            raw = bytes(event.mimeData().data(CONN_MIME)).decode("utf-8", errors="ignore")
            ids: list[str] = []
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    raw_ids = data.get("ids")
                    if isinstance(raw_ids, list):
                        ids = [str(cid) for cid in raw_ids if cid]
                    if not ids and data.get("id"):
                        ids = [str(data["id"])]
            except Exception:
                pass
            if not ids and raw:
                ids = [raw]
            if ids:
                self.connections_dropped.emit(ids, self.group_id)
            event.acceptProposedAction()
            return
        if event.mimeData().hasFormat(GROUP_MIME):
            data = self._group_drag_payload(event)
            if (
                data
                and data.get("id") != self.group_id
                and str(data.get("parent_id") or "") == self.parent_id
            ):
                source_id = str(data.get("id") or "")
                position = self._group_drop_position(event.position().y())
                if source_id:
                    self.group_dropped.emit(source_id, self.group_id, position)
                event.acceptProposedAction()
            else:
                event.ignore()
            return
        event.ignore()


class GroupSection(QWidget):
    subgroup_requested = pyqtSignal(str)
    new_connection_requested = pyqtSignal(str)

    def __init__(
        self, group: Group, connections: list[Connection], selected_conn_id: str | None,
        states: dict[str, str], total_count: int | None = None,
        show_empty_hint: bool = True, completed: bool = False, parent=None,
    ):
        super().__init__(parent)
        self.group_id = group.id
        self.completed = bool(completed)
        self._expanded = not group.collapsed
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        count = len(connections) if total_count is None else int(total_count)
        self.header = GroupHeader(group, count, self)
        layout.addWidget(self.header)

        self.content = QWidget(self)
        content_layout = QVBoxLayout(self.content)
        # 二级目录比一级分组标题更靠右，形成清晰的树形层级
        content_layout.setContentsMargins(6, 0, 0, 6)
        content_layout.setSpacing(3)
        self.content_layout = content_layout
        if connections:
            for conn in connections:
                item = ConnectionItem(
                    conn, states.get(conn.id, "idle"), conn.id == selected_conn_id, self.content,
                )
                content_layout.addWidget(item)
        elif show_empty_hint:
            if self.completed:
                hint = QLabel("暂无连接", self.content)
                hint.setObjectName("EmptyGroupHint")
                content_layout.addWidget(hint)
            else:
                add_btn = QPushButton("＋ 新增链接", self.content)
                add_btn.setObjectName("SubgroupAddButton")
                add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                add_btn.setToolTip("在该分组下新增连接，自动使用该分组的默认配置")
                add_btn.clicked.connect(
                    lambda: self.new_connection_requested.emit(self.group_id)
                )
                content_layout.addWidget(add_btn)

        self.add_subgroup_btn = None
        if not self.completed:
            self.add_subgroup_btn = QPushButton("＋ 新建子分组", self.content)
            self.add_subgroup_btn.setObjectName("SubgroupAddButton")
            self.add_subgroup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.add_subgroup_btn.setToolTip("在该分组下新建子分组，可配置名称与默认账号密码")
            self.add_subgroup_btn.clicked.connect(
                lambda: self.subgroup_requested.emit(self.group_id)
            )
            content_layout.addWidget(self.add_subgroup_btn)
        self.content.setVisible(self._expanded)
        layout.addWidget(self.content)

    def add_child_section(self, section: QWidget) -> None:
        """把子分组插入到「新建子分组」按钮之前。"""
        if self.add_subgroup_btn is not None:
            self.content_layout.insertWidget(self.content_layout.count() - 1, section)
        else:
            self.content_layout.addWidget(section)


class TabRow(QFrame):
    """左侧标签列表中的一行：状态点、名称与关闭按钮，支持拖动排序。"""

    clicked = pyqtSignal(str)
    double_clicked = pyqtSignal(str)
    close_clicked = pyqtSignal(str)
    context_menu = pyqtSignal(str, QPoint)
    reorder_requested = pyqtSignal(str, str, bool)  # 源连接、目标连接、是否插到前面

    def __init__(self, text: str = "", icon: QIcon | None = None, tooltip: str = "", parent=None):
        super().__init__(parent)
        self.conn_id = ""
        self._press_pos: QPoint | None = None
        self._drag_started = False
        self.setObjectName("TabRow")
        self.setProperty("selected", "false")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(38)
        self.setAcceptDrops(True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 4, 0)
        layout.setSpacing(6)

        self.dot = QLabel(self)
        self.dot.setFixedSize(12, 12)
        self.dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)

        self.name_label = ElidedLabel(
            text, theme_color("conn_name"), self, fit_full=True,
        )
        self.name_label.setObjectName("TabRowName")
        self.name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.name_label, 1)

        self.close_btn = QToolButton(self)
        self.close_btn.setObjectName("TabCloseButton")
        self.close_btn.setIcon(make_icon("close", theme_color("text_dim"), 12))
        self.close_btn.setIconSize(QSize(12, 12))
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.setToolTip("关闭标签页")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self._on_close)
        layout.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        if icon is not None:
            self.set_icon(icon)
        self.set_tooltip(tooltip or text)

    def _on_close(self) -> None:
        if self.conn_id:
            self.close_clicked.emit(self.conn_id)

    def set_icon(self, icon: QIcon) -> None:
        if icon is not None:
            self.dot.setPixmap(icon.pixmap(QSize(12, 12)))

    def set_text(self, text: str) -> None:
        self.name_label.set_full_text(text)

    def set_tooltip(self, text: str) -> None:
        self.setToolTip(text)
        self.name_label.setToolTip(text)
        self.dot.setToolTip(text)

    def set_selected(self, selected: bool) -> None:
        value = "true" if selected else "false"
        if self.property("selected") != value:
            self.setProperty("selected", value)
            repolish(self)

    def apply_theme(self) -> None:
        self.name_label.set_color(theme_color("conn_name"))
        self.close_btn.setIcon(make_icon("close", theme_color("text_dim"), 12))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._drag_started = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if (
            self._press_pos is not None
            and not self._drag_started
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._press_pos).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            self._drag_started = True
            if self.conn_id:
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(TAB_MIME, self.conn_id.encode("utf-8"))
                drag.setMimeData(mime)
                drag.setPixmap(self.grab())
                drag.setHotSpot(self._press_pos)
                drag.exec(Qt.DropAction.MoveAction)
            self._press_pos = None
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        was_drag = self._drag_started
        self._press_pos = None
        self._drag_started = False
        if (
            event.button() == Qt.MouseButton.LeftButton
            and not was_drag
            and self.rect().contains(event.position().toPoint())
            and self.conn_id
        ):
            self.clicked.emit(self.conn_id)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.conn_id:
            self._press_pos = None
            self._drag_started = False
            self.double_clicked.emit(self.conn_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        if self.conn_id:
            self.context_menu.emit(self.conn_id, event.globalPos())
        event.accept()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(TAB_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(TAB_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        try:
            source_id = bytes(event.mimeData().data(TAB_MIME)).decode("utf-8", errors="ignore")
        except Exception:
            source_id = ""
        if not source_id or source_id == self.conn_id:
            event.ignore()
            return
        before = event.position().y() < self.height() / 2
        self.reorder_requested.emit(source_id, self.conn_id, before)
        event.acceptProposedAction()


class TabListPanel(QWidget):
    """左侧纵向标签列表面板：上下展示所有标签，底部提供关闭全部。"""

    currentChanged = pyqtSignal(int)
    tabCloseRequested = pyqtSignal(int)
    tabDoubleClicked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TabPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(236)

        self._rows: list[TabRow] = []
        self._current_index = -1

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 12, 8, 10)
        root.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 4, 0)
        header.setSpacing(6)
        title = QLabel("标签页", self)
        title.setObjectName("SectionTitle")
        self.count_label = QLabel("0 个", self)
        self.count_label.setObjectName("BrandSubtitle")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.count_label)
        root.addLayout(header)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.viewport().setStyleSheet("background: transparent;")
        self.list_host = QWidget(self.scroll)
        self.list_host.setStyleSheet("background: transparent;")
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 2, 0, 2)
        self.list_layout.setSpacing(4)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)

        divider = QFrame(self)
        divider.setObjectName("SidebarDivider")
        divider.setFixedHeight(1)
        root.addWidget(divider)

        self.close_all_btn = QPushButton("关闭全部", self)
        self.close_all_btn.setObjectName("GhostButton")
        self.close_all_btn.setIcon(make_icon("close", theme_color("icon"), 16))
        self.close_all_btn.setIconSize(QSize(16, 16))
        self.close_all_btn.setToolTip("关闭所有标签页")
        self.close_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_all_btn.setEnabled(False)
        root.addWidget(self.close_all_btn)

    # ------------------------------------------------------------------ QTabBar 兼容接口
    def count(self) -> int:
        return len(self._rows)

    def currentIndex(self) -> int:
        return self._current_index

    def tabData(self, index: int) -> str | None:
        row = self._row(index)
        return row.conn_id if row is not None else None

    def tabText(self, index: int) -> str:
        row = self._row(index)
        return row.name_label.full_text if row is not None else ""

    def tabAt(self, pos: QPoint) -> int:
        for i, row in enumerate(self._rows):
            top_left = row.mapTo(self, QPoint(0, 0))
            if QRect(top_left, row.size()).contains(pos):
                return i
        return -1

    def tabRect(self, index: int) -> QRect:
        row = self._row(index)
        if row is None:
            return QRect()
        return QRect(row.mapTo(self, QPoint(0, 0)), row.size())

    def insertTab(self, index: int, icon: QIcon, text: str) -> int:
        if index < 0 or index > len(self._rows):
            index = len(self._rows)
        row = TabRow(text, icon, text, self.list_host)
        row.clicked.connect(self._on_row_clicked)
        row.double_clicked.connect(self._on_row_double_clicked)
        row.close_clicked.connect(self._on_row_close)
        row.reorder_requested.connect(self._on_row_reorder)
        row.context_menu.connect(self._on_row_context_menu)
        self._rows.insert(index, row)
        self.list_layout.insertWidget(index, row)
        if self._current_index >= 0 and self._current_index >= index:
            self._current_index += 1
        self._refresh_header()
        self._update_selection_visuals()
        return index

    def removeTab(self, index: int) -> None:
        row = self._row(index)
        if row is None:
            return
        self._rows.pop(index)
        self.list_layout.removeWidget(row)
        row.hide()
        row.deleteLater()
        changed = False
        if self._current_index == index:
            self._current_index = min(index, len(self._rows) - 1)
            changed = True
        elif self._current_index > index:
            self._current_index -= 1
        self._refresh_header()
        self._update_selection_visuals()
        if changed and not self.signalsBlocked():
            self.currentChanged.emit(self._current_index)

    def setCurrentIndex(self, index: int) -> None:
        if index < 0 or index >= len(self._rows):
            index = -1
        if index == self._current_index:
            return
        self._current_index = index
        self._update_selection_visuals()
        self._scroll_to_current()
        if not self.signalsBlocked():
            self.currentChanged.emit(index)

    def setTabData(self, index: int, data) -> None:
        row = self._row(index)
        if row is not None:
            row.conn_id = str(data or "")

    def setTabIcon(self, index: int, icon: QIcon) -> None:
        row = self._row(index)
        if row is not None:
            row.set_icon(icon)

    def setTabText(self, index: int, text: str) -> None:
        row = self._row(index)
        if row is not None:
            row.set_text(text)

    def setTabToolTip(self, index: int, text: str) -> None:
        row = self._row(index)
        if row is not None:
            row.set_tooltip(text)

    # ------------------------------------------------------------------ 内部逻辑
    def _row(self, index: int) -> TabRow | None:
        if 0 <= index < len(self._rows):
            return self._rows[index]
        return None

    def _index_of(self, conn_id: str) -> int:
        for i, row in enumerate(self._rows):
            if row.conn_id == conn_id:
                return i
        return -1

    def _refresh_header(self) -> None:
        self.count_label.setText(f"{len(self._rows)} 个")
        self.close_all_btn.setEnabled(bool(self._rows))

    def _update_selection_visuals(self) -> None:
        for i, row in enumerate(self._rows):
            row.set_selected(i == self._current_index)

    def _scroll_to_current(self) -> None:
        row = self._row(self._current_index)
        if row is not None:
            QTimer.singleShot(0, lambda r=row: self._ensure_visible(r))

    def _ensure_visible(self, row: TabRow) -> None:
        if row in self._rows:
            self.scroll.ensureWidgetVisible(row, 0, 12)

    def _on_row_clicked(self, conn_id: str) -> None:
        index = self._index_of(conn_id)
        if index >= 0:
            self.setCurrentIndex(index)

    def _on_row_double_clicked(self, conn_id: str) -> None:
        if not self.signalsBlocked():
            self.tabDoubleClicked.emit(conn_id)

    def _on_row_close(self, conn_id: str) -> None:
        index = self._index_of(conn_id)
        if index >= 0:
            self.tabCloseRequested.emit(index)

    def _on_row_context_menu(self, conn_id: str, global_pos: QPoint) -> None:
        if not self.signalsBlocked():
            self.customContextMenuRequested.emit(self.mapFromGlobal(global_pos))

    def _on_row_reorder(self, source_id: str, target_id: str, before: bool) -> None:
        src = self._index_of(source_id)
        dst = self._index_of(target_id)
        if src < 0 or dst < 0 or src == dst:
            return
        current_row = self._row(self._current_index)
        row = self._rows.pop(src)
        if src < dst:
            dst -= 1
        if not before:
            dst += 1
        self._rows.insert(dst, row)
        for item in self._rows:
            self.list_layout.removeWidget(item)
        for i, item in enumerate(self._rows):
            self.list_layout.insertWidget(i, item)
        if current_row is not None and current_row in self._rows:
            self._current_index = self._rows.index(current_row)
        self._update_selection_visuals()

    def apply_theme(self) -> None:
        self.close_all_btn.setIcon(make_icon("close", theme_color("icon"), 16))
        for row in self._rows:
            row.apply_theme()


class Sidebar(QWidget):
    connection_selected = pyqtSignal(str)
    connection_activated = pyqtSignal(str)
    new_connection_requested = pyqtSignal()
    new_group_requested = pyqtSignal()
    edit_connection_requested = pyqtSignal(str)
    delete_connection_requested = pyqtSignal(str)
    move_connection_requested = pyqtSignal(str, str)
    delete_connections_requested = pyqtSignal(list)
    move_connections_requested = pyqtSignal(list, str)
    connection_reorder_requested = pyqtSignal(str, str, str)
    new_connection_in_group_requested = pyqtSignal(str)
    new_subgroup_requested = pyqtSignal(str)
    open_group_connections_requested = pyqtSignal(str)
    edit_group_requested = pyqtSignal(str)
    delete_group_requested = pyqtSignal(str)
    group_move_requested = pyqtSignal(str, str, str)
    group_collapsed_changed = pyqtSignal(str, bool)
    collapse_all_groups_requested = pyqtSignal()
    group_completed_requested = pyqtSignal(str, bool)
    group_selected = pyqtSignal(str)
    connection_deselected = pyqtSignal()
    settings_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(232)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._config: Config | None = None
        self._selected_conn_id: str | None = None
        self._selected_group_id: str | None = None
        self._multi_selected: set[str] = set()
        self._states: dict[str, str] = {}
        self._search_text = ""
        self._items: dict[str, ConnectionItem] = {}
        self._sections: dict[str, GroupSection] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 14, 10, 8)
        root.setSpacing(8)

        # 品牌区
        brand = QHBoxLayout()
        brand.setContentsMargins(2, 0, 2, 0)
        brand.setSpacing(10)
        logo = QLabel(self)
        logo_pixmap = make_app_pixmap(72)
        logo_pixmap.setDevicePixelRatio(2.0)
        logo.setPixmap(logo_pixmap)
        logo.setFixedSize(36, 36)
        brand.addWidget(logo)
        title = QLabel("RDP 工作台", self)
        title.setObjectName("BrandTitle")
        brand.addWidget(title, 1, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(brand)

        # 搜索框
        self.search_edit = QLineEdit(self)
        self.search_edit.setObjectName("SearchEdit")
        self.search_edit.setPlaceholderText("搜索连接名称、IP 或分组")
        self.search_edit.setClearButtonEnabled(True)
        self._search_action = self.search_edit.addAction(
            make_icon("search", theme_color("text_dim"), 16),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.search_edit.textChanged.connect(self._on_search_changed)
        root.addWidget(self.search_edit)

        # 新建按钮（上下摆放）
        buttons = QVBoxLayout()
        buttons.setSpacing(6)
        self.new_conn_btn = QPushButton("新建连接", self)
        self.new_conn_btn.setObjectName("PrimaryButton")
        self.new_conn_btn.setIcon(make_icon("plus", theme_color("accent_text"), 16))
        self.new_conn_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_conn_btn.clicked.connect(self.new_connection_requested.emit)
        self.new_group_btn = QPushButton("新建分组", self)
        self.new_group_btn.setObjectName("SecondaryButton")
        self.new_group_btn.setIcon(make_icon("plus", theme_color("icon"), 15))
        self.new_group_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_group_btn.clicked.connect(self.new_group_requested.emit)
        buttons.addWidget(self.new_conn_btn)
        buttons.addWidget(self.new_group_btn)
        root.addLayout(buttons)

        # 分组标题
        section_row = QHBoxLayout()
        section_row.setContentsMargins(2, 4, 2, 0)
        self.section_title = QLabel("连接分组", self)
        self.section_title.setObjectName("SectionTitle")
        self.total_label = QLabel("0 个连接", self)
        self.total_label.setObjectName("BrandSubtitle")
        section_row.addWidget(self.section_title)
        section_row.addStretch(1)
        section_row.addWidget(self.total_label)
        root.addLayout(section_row)

        # 归档分组按钮（位于默认分组上方，点击覆盖左侧分组界面）
        self.completed_btn = QPushButton("已归档项目就分组", self)
        self.completed_btn.setObjectName("GhostButton")
        self.completed_btn.setIcon(make_icon("chevron-right", theme_color("icon"), 16))
        self.completed_btn.setIconSize(QSize(16, 16))
        self.completed_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.completed_btn.clicked.connect(self._toggle_completed_view)
        root.addWidget(self.completed_btn)
        self._show_completed = False
        self._completed_count = 0

        # 滚动分组列表
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.viewport().setStyleSheet("background: transparent;")
        self.list_host = QWidget(self.scroll)
        self.list_host.setStyleSheet("background: transparent;")
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 2, 0, 8)
        self.list_layout.setSpacing(4)
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)

        # 已完成分组覆盖视图
        self.completed_scroll = QScrollArea(self)
        self.completed_scroll.setWidgetResizable(True)
        self.completed_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.completed_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.completed_scroll.viewport().setStyleSheet("background: transparent;")
        self.completed_host = QWidget(self.completed_scroll)
        self.completed_host.setStyleSheet("background: transparent;")
        self.completed_layout = QVBoxLayout(self.completed_host)
        self.completed_layout.setContentsMargins(0, 2, 0, 8)
        self.completed_layout.setSpacing(4)
        self.completed_scroll.setWidget(self.completed_host)
        self.completed_scroll.setVisible(False)
        root.addWidget(self.completed_scroll, 1)

        # 一键关闭全部分组
        self.collapse_all_btn = QPushButton("一键关闭全部分组", self)
        self.collapse_all_btn.setObjectName("GhostButton")
        self.collapse_all_btn.setIcon(make_icon("chevron-up", theme_color("icon"), 16))
        self.collapse_all_btn.setIconSize(QSize(16, 16))
        self.collapse_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_all_btn.clicked.connect(self.collapse_all_groups_requested.emit)
        root.addWidget(self.collapse_all_btn)

        # 底部设置
        divider = QFrame(self)
        divider.setObjectName("SidebarDivider")
        divider.setFixedHeight(1)
        root.addWidget(divider)
        self.settings_btn = QPushButton("设置", self)
        self.settings_btn.setObjectName("GhostButton")
        self.settings_btn.setIcon(make_icon("settings", theme_color("icon"), 16))
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self.settings_requested.emit)
        root.addWidget(self.settings_btn)
        self.shortcut_label = QLabel("Ctrl+Alt+S  一键截图", self)
        self.shortcut_label.setObjectName("BrandSubtitle")
        self.shortcut_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.shortcut_label)
        self._hotkey_text = "Ctrl+Alt+S"

    def set_hotkey_text(self, hotkey: str) -> None:
        self._hotkey_text = hotkey
        self.shortcut_label.setText(f"{hotkey}  一键截图")

    def apply_theme(self) -> None:
        self.new_conn_btn.setIcon(make_icon("plus", theme_color("accent_text"), 16))
        self.new_group_btn.setIcon(make_icon("plus", theme_color("icon"), 15))
        self.collapse_all_btn.setIcon(make_icon("chevron-up", theme_color("icon"), 16))
        self.completed_btn.setIcon(make_icon(
            "chevron-left" if self._show_completed else "chevron-right",
            theme_color("icon"), 16,
        ))
        self.settings_btn.setIcon(make_icon("settings", theme_color("icon"), 16))
        self._search_action.setIcon(make_icon("search", theme_color("text_dim"), 16))
        if self._config is not None:
            self.refresh(self._config, self._selected_conn_id)

    # ------------------------------------------------------------------ 数据刷新
    def refresh(
        self, config: Config, selected_conn_id: str | None,
        states: dict[str, str] | None = None,
    ) -> None:
        self._config = config
        self._selected_conn_id = selected_conn_id
        self._multi_selected &= {c.id for c in config.connections}
        if states is not None:
            self._states = dict(states)
        scroll_value = self.scroll.verticalScrollBar().value()

        for layout in (self.list_layout, self.completed_layout):
            while layout.count():
                item = layout.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
        self._items.clear()
        self._sections.clear()
        if self._selected_group_id and config.group_by_id(self._selected_group_id) is None:
            self._selected_group_id = None

        query = self._search_text.strip().lower()

        def conn_matches(conn: Connection) -> bool:
            return (
                query in conn.display_name.lower()
                or query in conn.host.lower()
                or query in conn.username.lower()
                or query in conn.note.lower()
            )

        def build_group(
            group: Group, force_include: bool = False, completed: bool = False,
            host: QWidget | None = None,
        ) -> GroupSection | None:
            host = host if host is not None else self.list_host
            in_completed = completed or group.completed
            conns = config.connections_in_group(group.id)
            group_matches = force_include or (bool(query) and query in group.name.lower())
            if not query or group_matches:
                shown_conns = conns
            else:
                shown_conns = [c for c in conns if conn_matches(c)]
            child_sections: list[GroupSection] = []
            for child in config.child_groups(group.id):
                if not in_completed and child.completed:
                    continue
                child_section = build_group(
                    child, force_include=group_matches,
                    completed=in_completed, host=host,
                )
                if child_section is not None:
                    child_sections.append(child_section)
            if query and not group_matches and not shown_conns and not child_sections:
                return None

            section = GroupSection(
                group, shown_conns, selected_conn_id, self._states,
                total_count=config.group_tree_connection_count(group.id),
                show_empty_hint=not shown_conns and not query,
                completed=in_completed,
                parent=host,
            )
            section.header.set_selected(group.id == self._selected_group_id)
            section.header.clicked.connect(
                lambda gid=group.id, sec=section: self._on_group_clicked(gid, sec)
            )
            section.header.context_menu.connect(
                lambda pos, gid=group.id: self._show_group_menu(gid, pos)
            )
            section.header.connections_dropped.connect(self._on_connections_dropped)
            section.header.group_dropped.connect(self.group_move_requested.emit)
            section.subgroup_requested.connect(self.new_subgroup_requested.emit)
            section.new_connection_requested.connect(
                self.new_connection_in_group_requested.emit
            )
            # 先连接本层直接子连接，再插入子分组，避免重复绑定
            for widget in section.content.findChildren(ConnectionItem):
                self._items[widget.conn_id] = widget
                widget.clicked.connect(self._on_conn_clicked)
                widget.double_clicked.connect(self.connection_activated.emit)
                widget.context_menu.connect(self._show_conn_menu)
                widget.reorder_requested.connect(
                    self.connection_reorder_requested.emit
                )
            for child_section in child_sections:
                section.add_child_section(child_section)
            self._sections[group.id] = section
            return section

        visible_sections = 0
        for group in config.root_groups():
            if group.completed:
                continue
            section = build_group(group)
            if section is not None:
                self.list_layout.addWidget(section)
                visible_sections += 1

        if visible_sections == 0 and query:
            empty = QLabel("未找到匹配的连接", self.list_host)
            empty.setObjectName("EmptyGroupHint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.list_layout.addWidget(empty)

        self.list_layout.addStretch(1)

        # 已完成分组区域
        completed_roots = []
        for group in config.groups:
            if not group.completed:
                continue
            parent = config.group_by_id(group.parent_id) if group.parent_id else None
            if parent is not None and parent.completed:
                continue
            completed_roots.append(group)
        completed_visible = 0
        for group in completed_roots:
            section = build_group(group, completed=True, host=self.completed_host)
            if section is not None:
                self.completed_layout.addWidget(section)
                completed_visible += 1
        if completed_visible == 0:
            hint_text = "未找到匹配的连接" if query else "暂无归档分组"
            empty = QLabel(hint_text, self.completed_host)
            empty.setObjectName("EmptyGroupHint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.completed_layout.addWidget(empty)
        self.completed_layout.addStretch(1)
        self._completed_count = len(completed_roots)
        self._update_completed_view()

        self._update_selection_visuals()
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(scroll_value))

    def _toggle_completed_view(self) -> None:
        self._show_completed = not self._show_completed
        self._update_completed_view()

    def _update_completed_view(self) -> None:
        show = self._show_completed
        self.scroll.setVisible(not show)
        self.completed_scroll.setVisible(show)
        self.section_title.setText("归档分组" if show else "连接分组")
        if show:
            self.total_label.setText(f"{self._completed_count} 个分组")
            self.completed_btn.setText("返回常用分组")
            icon_kind = "chevron-left"
        else:
            count = len(self._config.connections) if self._config is not None else 0
            self.total_label.setText(f"{count} 个连接")
            self.completed_btn.setText("归档分组")
            icon_kind = "chevron-right"
        self.completed_btn.setIcon(make_icon(icon_kind, theme_color("icon"), 16))

    def update_states(self, states: dict[str, str]) -> None:
        self._states = dict(states)
        for conn_id, item in self._items.items():
            item.set_state(states.get(conn_id, "idle"))

    def set_selected(self, conn_id: str | None) -> None:
        self._selected_conn_id = conn_id
        self._multi_selected.clear()
        self._update_selection_visuals()

    def _update_selection_visuals(self) -> None:
        selected = set(self._multi_selected)
        if self._selected_conn_id:
            selected.add(self._selected_conn_id)
        if len(selected) > 1 and self._config is not None:
            drag_ids = [c.id for c in self._config.connections if c.id in selected]
        else:
            drag_ids = list(selected) if len(selected) > 1 else []
        for cid, item in self._items.items():
            item.set_selected(cid in selected)
            item.set_drag_ids(drag_ids if cid in selected else [])

    # ------------------------------------------------------------------ 交互
    def _on_search_changed(self, text: str) -> None:
        self._search_text = text
        if self._config is not None:
            self.refresh(self._config, self._selected_conn_id)

    def selected_group_id(self) -> str | None:
        if self._config is not None and self._selected_group_id:
            if self._config.group_by_id(self._selected_group_id) is not None:
                return self._selected_group_id
        return None

    def _update_group_selection_visuals(self) -> None:
        for gid, section in self._sections.items():
            section.header.set_selected(gid == self._selected_group_id)

    def _on_group_clicked(self, group_id: str, section: GroupSection) -> None:
        self._selected_group_id = group_id
        self._update_group_selection_visuals()
        if self._selected_conn_id is not None or self._multi_selected:
            self._selected_conn_id = None
            self._multi_selected.clear()
            self._update_selection_visuals()
            self.connection_deselected.emit()
        self.group_selected.emit(group_id)
        self._toggle_group(group_id, section)

    def _toggle_group(self, group_id: str, section: GroupSection) -> None:
        section._expanded = not section._expanded
        section.content.setVisible(section._expanded)
        section.header.chevron.setPixmap(
            make_icon(
                "chevron-down" if section._expanded else "chevron-right",
                theme_color("text_muted"), 14,
            ).pixmap(QSize(14, 14))
        )
        self.group_collapsed_changed.emit(group_id, not section._expanded)

    def _on_conn_clicked(self, conn_id: str) -> None:
        """单击连接只选中高亮，不自动打开；Alt+单击切换多选；双击才触发 connection_activated。"""
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier:
            if conn_id in self._multi_selected:
                self._multi_selected.discard(conn_id)
            else:
                self._multi_selected.add(conn_id)
            self._update_selection_visuals()
            return
        self._selected_conn_id = conn_id
        self._multi_selected.clear()
        if self._config is not None:
            conn = self._config.connection_by_id(conn_id)
            if conn is not None and self._selected_group_id != conn.group_id:
                self._selected_group_id = conn.group_id
                self._update_group_selection_visuals()
        self._update_selection_visuals()
        self.connection_selected.emit(conn_id)

    def _on_connections_dropped(self, conn_ids: list[str], group_id: str) -> None:
        if not self._config:
            return
        ids = [
            cid for cid in conn_ids
            if (conn := self._config.connection_by_id(cid)) is not None
            and conn.group_id != group_id
        ]
        if not ids:
            return
        self._multi_selected.clear()
        self._selected_conn_id = None
        self._update_selection_visuals()
        if len(ids) == 1:
            self.move_connection_requested.emit(ids[0], group_id)
        else:
            self.move_connections_requested.emit(ids, group_id)

    def _show_conn_menu(self, conn_id: str, global_pos: QPoint) -> None:
        if not self._config:
            return
        conn = self._config.connection_by_id(conn_id)
        if not conn:
            return
        if conn_id in self._multi_selected and len(self._multi_selected) > 1:
            self._show_multi_conn_menu(global_pos)
            return
        if self._multi_selected:
            self._multi_selected.clear()
            self._update_selection_visuals()
        menu = QMenu(self)
        icon_color = theme_color("icon")
        act_open = menu.addAction(make_icon("play", icon_color, 15), "打开连接")
        act_edit = menu.addAction(make_icon("settings", icon_color, 15), "编辑连接")
        move_menu = menu.addMenu(make_icon("folder", icon_color, 15), "移动到分组")
        for group, depth in self._iter_group_tree():
            label = ("　" * depth) + ("└ " if depth else "") + group.name
            act_group = move_menu.addAction(label)
            act_group.setData(group.id)
            if group.id == conn.group_id:
                act_group.setCheckable(True)
                act_group.setChecked(True)
                act_group.setEnabled(False)
        menu.addSeparator()
        act_copy = menu.addAction(make_icon("copy", icon_color, 15), "复制 IP / 主机名")
        act_folder = menu.addAction(make_icon("folder", icon_color, 15), "打开本机截图目录")
        menu.addSeparator()
        act_delete = menu.addAction("删除连接")
        chosen = menu.exec(global_pos)
        if chosen == act_open:
            self.connection_activated.emit(conn_id)
        elif chosen == act_edit:
            self.edit_connection_requested.emit(conn_id)
        elif chosen is not None and chosen.data():
            self.move_connection_requested.emit(conn_id, str(chosen.data()))
        elif chosen == act_copy:
            QApplication.clipboard().setText(conn.host)
        elif chosen == act_folder:
            path = self._config.screenshot_dir_for(conn)
            path.mkdir(parents=True, exist_ok=True)
            try:
                os.startfile(str(path))
            except Exception:
                pass
        elif chosen == act_delete:
            self.delete_connection_requested.emit(conn_id)

    def _show_multi_conn_menu(self, global_pos: QPoint) -> None:
        if not self._config:
            return
        ids = [c.id for c in self._config.connections if c.id in self._multi_selected]
        conns = [c for c in (self._config.connection_by_id(cid) for cid in ids) if c is not None]
        if len(conns) < 2:
            return
        menu = QMenu(self)
        icon_color = theme_color("icon")
        header = menu.addAction(f"已选择 {len(conns)} 个连接")
        header.setEnabled(False)
        menu.addSeparator()
        move_menu = menu.addMenu(
            make_icon("folder", icon_color, 15), f"批量移动 {len(conns)} 个连接到分组"
        )
        for group, depth in self._iter_group_tree():
            label = ("　" * depth) + ("└ " if depth else "") + group.name
            act_group = move_menu.addAction(label)
            act_group.setData(group.id)
            if all(c.group_id == group.id for c in conns):
                act_group.setEnabled(False)
        menu.addSeparator()
        act_delete = menu.addAction(f"批量删除 {len(conns)} 个连接")
        chosen = menu.exec(global_pos)
        if chosen is None or chosen == header:
            return
        if chosen == act_delete:
            self._multi_selected.clear()
            self._update_selection_visuals()
            self.delete_connections_requested.emit(ids)
        elif chosen.data():
            target = str(chosen.data())
            self._multi_selected.clear()
            self._update_selection_visuals()
            self.move_connections_requested.emit(ids, target)

    def _iter_group_tree(self, parent_id: str = "", depth: int = 0):
        if not self._config:
            return
        for group in self._config.child_groups(parent_id):
            yield group, depth
            yield from self._iter_group_tree(group.id, depth + 1)

    def _show_group_menu(self, group_id: str, global_pos: QPoint) -> None:
        if not self._config:
            return
        group = self._config.group_by_id(group_id)
        if not group:
            return
        menu = QMenu(self)
        icon_color = theme_color("icon")
        group_connections = self._config.connections_in_group_tree(group_id)
        act_new = None
        act_sub = None
        if not group.completed:
            act_new = menu.addAction(make_icon("plus", icon_color, 15), "在此分组新建连接")
            act_sub = menu.addAction(make_icon("folder", icon_color, 15), "新建子分组")
        act_open_all = menu.addAction(
            make_icon("monitor", icon_color, 15),
            f"批量打开全部链接（{len(group_connections)}）",
        )
        act_open_all.setEnabled(bool(group_connections))
        act_edit = menu.addAction("编辑分组")
        act_complete = menu.addAction("移回常用分组" if group.completed else "移入归档分组")
        menu.addSeparator()
        act_delete = menu.addAction("删除分组")
        act_delete.setEnabled(len(self._config.groups) > 1)
        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen == act_new:
            self.new_connection_in_group_requested.emit(group_id)
        elif chosen == act_sub:
            self.new_subgroup_requested.emit(group_id)
        elif chosen == act_open_all:
            self.open_group_connections_requested.emit(group_id)
        elif chosen == act_edit:
            self.edit_group_requested.emit(group_id)
        elif chosen == act_complete:
            self.group_completed_requested.emit(group_id, not group.completed)
        elif chosen == act_delete:
            self.delete_group_requested.emit(group_id)


class EmptyState(QWidget):
    new_connection_requested = pyqtSignal()
    new_group_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 32, 32, 32)
        root.setSpacing(0)
        root.addStretch(2)

        circle = QFrame(self)
        circle.setObjectName("EmptyIconCircle")
        circle.setFixedSize(108, 108)
        circle_layout = QVBoxLayout(circle)
        circle_layout.setContentsMargins(0, 0, 0, 0)
        self.icon_label = QLabel(circle)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setPixmap(make_pixmap("monitor", theme_color("empty_icon"), 50))
        circle_layout.addWidget(self.icon_label)
        root.addWidget(circle, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(22)

        self.title_label = QLabel("开始远程桌面", self)
        self.title_label.setObjectName("EmptyTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.title_label)
        root.addSpacing(10)

        self.subtitle_label = QLabel(
            "从左侧选择一个连接开始，或创建一个新的 RDP 连接。", self,
        )
        self.subtitle_label.setObjectName("EmptySubtitle")
        self.subtitle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setFixedWidth(520)
        self.subtitle_label.setMinimumHeight(44)
        root.addWidget(self.subtitle_label, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(24)

        buttons = QWidget(self)
        row = QHBoxLayout(buttons)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.btn_new = QPushButton("新建连接", buttons)
        self.btn_new.setObjectName("PrimaryButton")
        self.btn_new.setIcon(make_icon("plus", theme_color("accent_text"), 16))
        self.btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new.clicked.connect(self.new_connection_requested.emit)
        self.btn_group = QPushButton("新建分组", buttons)
        self.btn_group.setObjectName("SecondaryButton")
        self.btn_group.setIcon(make_icon("plus", theme_color("icon"), 15))
        self.btn_group.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_group.clicked.connect(self.new_group_requested.emit)
        row.addWidget(self.btn_new)
        row.addWidget(self.btn_group)
        root.addWidget(buttons, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(28)

        self._hotkey_text = "Ctrl+Alt+S"
        self.tips_label = QLabel("", self)
        self.tips_label.setObjectName("EmptyTip")
        self.tips_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.tips_label)
        root.addStretch(3)
        self.set_hotkey_text(self._hotkey_text)

    def set_hotkey_text(self, hotkey: str) -> None:
        self._hotkey_text = hotkey
        self.tips_label.setText(
            f"快捷键 {hotkey} 一键截图  ·  截图自动按「分组 / 连接名」归档"
        )

    def apply_theme(self) -> None:
        self.icon_label.setPixmap(make_pixmap("monitor", theme_color("empty_icon"), 50))
        self.btn_new.setIcon(make_icon("plus", theme_color("accent_text"), 16))
        self.btn_group.setIcon(make_icon("plus", theme_color("icon"), 15))

    def set_has_connections(self, has_connections: bool) -> None:
        if has_connections:
            self.title_label.setText("开始远程桌面")
            self.subtitle_label.setText(
                "在左侧单击选中连接，双击打开标签页，每个标签页都是一个独立的 RDP 会话。"
            )
        else:
            self.title_label.setText("还没有远程连接")
            self.subtitle_label.setText(
                "点击「新建连接」添加第一台服务器，然后就可以在标签页中打开远程桌面。"
            )


class Toast(QFrame):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 11, 18, 11)
        layout.setSpacing(8)
        self.label = QLabel("", self)
        self.label.setObjectName("ToastText")
        layout.addWidget(self.label)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)
        self._animation = QPropertyAnimation(self._effect, b"opacity", self)
        self._animation.setDuration(220)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.finished.connect(self._on_fade_finished)
        self._hiding = False
        self.hide()

    def popup(self, text: str, kind: str = "info", duration: int = 2800) -> None:
        if is_light_theme():
            colors = {
                "info": "#0D9488",
                "success": "#16A34A",
                "warning": "#D97706",
                "error": "#DC2626",
            }
        else:
            colors = {
                "info": "#2C6E77",
                "success": "#2F855A",
                "warning": "#92651C",
                "error": "#9B3548",
            }
        border = colors.get(kind, colors["info"])
        self.setStyleSheet(
            f"QFrame#Toast {{ background-color: {theme_color('toast_bg')}; "
            f"border: 1px solid {border}; border-radius: 10px; }}"
        )
        self.label.setText(text)
        self._hiding = False
        self._animation.stop()
        self._effect.setOpacity(1.0)
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self._timer.start(duration)

    def dismiss(self) -> None:
        """立即隐藏提示，避免提示条被一起截进远程桌面截图。"""
        self._timer.stop()
        self._animation.stop()
        self._hiding = False
        self._effect.setOpacity(1.0)
        self.hide()

    def reposition(self) -> None:
        parent = self.parentWidget()
        if not parent:
            return
        max_width = max(240, parent.width() - 80)
        if self.width() > max_width:
            self.setMaximumWidth(max_width)
        self.adjustSize()
        x = max(20, (parent.width() - self.width()) // 2)
        y = max(20, parent.height() - self.height() - 58)
        self.move(x, y)

    def _fade_out(self) -> None:
        self._hiding = True
        self._animation.stop()
        self._animation.setStartValue(1.0)
        self._animation.setEndValue(0.0)
        self._animation.start()

    def _on_fade_finished(self) -> None:
        if self._hiding:
            self.hide()
            self._effect.setOpacity(1.0)
            self._hiding = False
