"""用 QPainter 绘制的轻量图标，避免依赖外部图标资源。"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)

STATE_COLORS = {
    "idle": "#475569",
    "connecting": "#F59E0B",
    "connected": "#22C55E",
    "disconnected": "#EF4444",
    "suspended": "#64748B",
}


def _canvas(size: int) -> tuple[QPixmap, QPainter]:
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2.0)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pixmap, painter


def make_pixmap(kind: str, color: str = "#E5EDF7", size: int = 18) -> QPixmap:
    pixmap, p = _canvas(size)
    c = QColor(color)
    pen = QPen(c, max(1.5, size / 11.0))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    s = size / 18.0
    p.scale(s, s)

    if kind == "plus":
        p.drawLine(QPointF(9, 4), QPointF(9, 14))
        p.drawLine(QPointF(4, 9), QPointF(14, 9))
    elif kind == "camera":
        path = QPainterPath()
        path.addRoundedRect(QRectF(2.2, 5.4, 13.6, 9.4), 2.2, 2.2)
        p.drawPath(path)
        bump = QPainterPath()
        bump.moveTo(6.2, 5.4)
        bump.lineTo(7.5, 3.4)
        bump.lineTo(10.5, 3.4)
        bump.lineTo(11.8, 5.4)
        p.drawPath(bump)
        p.drawEllipse(QPointF(9, 10.1), 2.6, 2.6)
    elif kind == "folder":
        path = QPainterPath()
        path.moveTo(2.4, 5.2)
        path.lineTo(2.4, 4.4)
        path.quadTo(2.4, 3.5, 3.3, 3.5)
        path.lineTo(6.8, 3.5)
        path.lineTo(8.4, 5.1)
        path.lineTo(14.7, 5.1)
        path.quadTo(15.6, 5.1, 15.6, 6.0)
        path.lineTo(15.6, 13.5)
        path.quadTo(15.6, 14.5, 14.6, 14.5)
        path.lineTo(3.4, 14.5)
        path.quadTo(2.4, 14.5, 2.4, 13.5)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "refresh":
        rect = QRectF(3.2, 3.2, 11.6, 11.6)
        p.drawArc(rect, 35 * 16, 285 * 16)
        arrow = QPainterPath()
        arrow.moveTo(14.6, 3.4)
        arrow.lineTo(14.8, 7.6)
        arrow.lineTo(10.8, 6.6)
        p.drawPath(arrow)
    elif kind == "settings":
        for y, knob in ((4.8, 6.6), (9.0, 11.6), (13.2, 7.8)):
            p.drawLine(QPointF(2.8, y), QPointF(15.2, y))
            p.setBrush(QBrush(QColor("#111C2E")))
            p.drawEllipse(QPointF(knob, y), 2.0, 2.0)
            p.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "search":
        p.drawEllipse(QPointF(8.0, 8.0), 4.4, 4.4)
        p.drawLine(QPointF(11.3, 11.3), QPointF(14.6, 14.6))
    elif kind == "monitor":
        path = QPainterPath()
        path.addRoundedRect(QRectF(2.2, 3.0, 13.6, 9.6), 2.0, 2.0)
        p.drawPath(path)
        p.drawLine(QPointF(9, 12.6), QPointF(9, 15.2))
        p.drawLine(QPointF(5.8, 15.4), QPointF(12.2, 15.4))
    elif kind == "chevron-down":
        p.drawPolyline([QPointF(4.8, 6.8), QPointF(9, 11), QPointF(13.2, 6.8)])
    elif kind == "chevron-up":
        p.drawPolyline([QPointF(4.8, 11.2), QPointF(9, 7), QPointF(13.2, 11.2)])
    elif kind == "chevron-right":
        p.drawPolyline([QPointF(6.8, 4.8), QPointF(11, 9), QPointF(6.8, 13.2)])
    elif kind == "chevron-left":
        p.drawPolyline([QPointF(11.2, 4.8), QPointF(7, 9), QPointF(11.2, 13.2)])
    elif kind == "close":
        p.drawLine(QPointF(5, 5), QPointF(13, 13))
        p.drawLine(QPointF(13, 5), QPointF(5, 13))
    elif kind == "play":
        path = QPainterPath()
        path.moveTo(6.2, 4.2)
        path.lineTo(14.0, 9.0)
        path.lineTo(6.2, 13.8)
        path.closeSubpath()
        p.setBrush(QBrush(c))
        p.drawPath(path)
    elif kind == "copy":
        p.drawRoundedRect(QRectF(6.2, 6.2, 8.6, 8.6), 1.8, 1.8)
        p.drawPolyline([QPointF(11.8, 4.2), QPointF(3.2, 4.2), QPointF(3.2, 12.8)])
    elif kind == "disconnect":
        p.drawLine(QPointF(4, 4), QPointF(14, 14))
        p.drawLine(QPointF(14, 4), QPointF(4, 14))
    p.end()
    return pixmap


def make_icon(kind: str, color: str = "#E5EDF7", size: int = 18) -> QIcon:
    icon = QIcon()
    icon.addPixmap(make_pixmap(kind, color, size))
    icon.addPixmap(make_pixmap(kind, "#64748B", size), QIcon.Mode.Disabled)
    return icon


def make_status_icon(state: str, size: int = 10) -> QIcon:
    color = QColor(STATE_COLORS.get(state, STATE_COLORS["idle"]))
    icon = QIcon()
    for scale in (1, 2):
        pixmap = QPixmap(size * 2 * scale, size * 2 * scale)
        pixmap.setDevicePixelRatio(2.0 * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        halo = QColor(color)
        halo.setAlpha(55)
        p.setBrush(QBrush(halo))
        p.drawEllipse(QPointF(size / 2.0, size / 2.0), size * 0.5, size * 0.5)
        p.setBrush(QBrush(color))
        p.drawEllipse(QPointF(size / 2.0, size / 2.0), size * 0.33, size * 0.33)
        p.end()
        icon.addPixmap(pixmap)
    return icon


def make_app_pixmap(size: int = 64) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor("#0EA5E9"))
    gradient.setColorAt(1.0, QColor("#14B8A6"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(gradient))
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.24, size * 0.24)

    # 显示器轮廓
    pen = QPen(QColor("#FFFFFF"), size * 0.075)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    body = QRectF(size * 0.20, size * 0.24, size * 0.60, size * 0.42)
    p.drawRoundedRect(body, size * 0.08, size * 0.08)
    p.drawLine(QPointF(size * 0.5, size * 0.66), QPointF(size * 0.5, size * 0.78))
    p.drawLine(QPointF(size * 0.34, size * 0.80), QPointF(size * 0.66, size * 0.80))

    # 屏幕内的连接箭头
    p.setPen(QPen(QColor("#FFFFFF"), size * 0.065))
    p.drawLine(QPointF(size * 0.36, size * 0.45), QPointF(size * 0.62, size * 0.45))
    p.drawLine(QPointF(size * 0.55, size * 0.36), QPointF(size * 0.64, size * 0.45))
    p.drawLine(QPointF(size * 0.55, size * 0.54), QPointF(size * 0.64, size * 0.45))

    # 右下角在线状态点
    p.setPen(QPen(QColor("#0F766E"), size * 0.04))
    p.setBrush(QBrush(QColor("#A7F3D0")))
    p.drawEllipse(QPointF(size * 0.79, size * 0.79), size * 0.10, size * 0.10)
    p.end()
    return pixmap


def make_app_icon() -> QIcon:
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(make_app_pixmap(s))
    return icon
