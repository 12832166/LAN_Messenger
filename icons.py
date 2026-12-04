import hashlib
import os
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

AVATAR_PALETTE = [
    "#3584e4",  # GNOME Blue
    "#e66100",  # Warm Orange
    "#33d17a",  # Fresh Green
    "#c061cb",  # Soft Purple
    "#e5a50a",  # Golden Yellow
    "#986a44",  # Earthy Taupe
    "#2ec27e",  # Teal Green
]


def get_avatar_color(seed_text: str) -> QColor:
    digest = hashlib.md5(seed_text.encode("utf-8", errors="ignore")).hexdigest()
    idx = int(digest[:8], 16) % len(AVATAR_PALETTE)
    return QColor(AVATAR_PALETTE[idx])


def create_avatar_pixmap(
    seed_text: str,
    size: int = 42,
    is_online: bool | None = None,
    ring_color: str = "#2b2b2b",
    custom_image_path: str | None = None,
    is_group: bool = False,
) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    circle_rect = QRectF(1, 1, size - 2, size - 2)

    loaded_custom = False
    if custom_image_path and os.path.exists(custom_image_path):
        src = QPixmap(custom_image_path)
        if not src.isNull():
            clip = QPainterPath()
            clip.addEllipse(circle_rect)
            painter.save()
            painter.setClipPath(clip)
            scaled = src.scaled(
                int(size - 2),
                int(size - 2),
                Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation,
            )
            sx = (scaled.width() - (size - 2)) // 2
            sy = (scaled.height() - (size - 2)) // 2
            painter.drawPixmap(1, 1, scaled, sx, sy, int(size - 2), int(size - 2))
            painter.restore()
            loaded_custom = True

    if not loaded_custom:
        bg_color = get_avatar_color(seed_text)
        painter.setPen(Qt.NoPen)
        painter.setBrush(bg_color)
        painter.drawEllipse(circle_rect)

        painter.setBrush(QColor("#ffffff"))
        if is_group:
            r2 = size * 0.125
            painter.setBrush(QColor(255, 255, 255, 210))
            painter.drawEllipse(QPointF(size * 0.62, size * 0.35), r2, r2)
            p2 = QPainterPath()
            p2.addRoundedRect(QRectF(size * 0.44, size * 0.51, size * 0.36, size * 0.19), size * 0.09, size * 0.09)
            painter.drawPath(p2)

            painter.setBrush(QColor("#ffffff"))
            r1 = size * 0.145
            painter.drawEllipse(QPointF(size * 0.40, size * 0.39), r1, r1)
            p1 = QPainterPath()
            p1.addRoundedRect(QRectF(size * 0.19, size * 0.56, size * 0.42, size * 0.22), size * 0.10, size * 0.10)
            painter.drawPath(p1)
        else:
            head_r = size * 0.165
            head_cx = size * 0.5
            head_cy = size * 0.37
            painter.drawEllipse(QPointF(head_cx, head_cy), head_r, head_r)

            shoulders = QPainterPath()
            w = size * 0.52
            h = size * 0.25
            sx = (size - w) / 2.0
            sy = size * 0.57
            shoulders.addRoundedRect(QRectF(sx, sy, w, h), h * 0.48, h * 0.48)
            painter.drawPath(shoulders)

    if is_online is not None:
        dot_d = max(10, int(size * 0.28))
        dot_x = size - dot_d - 1
        dot_y = size - dot_d - 1

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(ring_color))
        painter.drawEllipse(QRectF(dot_x - 1.5, dot_y - 1.5, dot_d + 3, dot_d + 3))

        status_color = QColor("#2ec27e") if is_online else QColor("#77767b")
        painter.setBrush(status_color)
        painter.drawEllipse(QRectF(dot_x, dot_y, dot_d, dot_d))

    painter.end()
    return pixmap


def create_check_badge_pixmap(size: int = 16, bg_hex: str = "#ffffff", check_hex: str = "#2b2b2b") -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(bg_hex))
    painter.drawEllipse(QRectF(0.5, 0.5, size - 1, size - 1))

    pen = QPen(QColor(check_hex), max(1.6, size * 0.13), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(pen)
    p1 = QPointF(size * 0.28, size * 0.52)
    p2 = QPointF(size * 0.44, size * 0.68)
    p3 = QPointF(size * 0.74, size * 0.34)
    painter.drawPolyline([p1, p2, p3])

    painter.end()
    return pixmap


def create_vector_icon(kind: str, size: int = 20, color: str = "#deddda") -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(pen)

    if kind == "menu":
        for y in (size * 0.28, size * 0.50, size * 0.72):
            painter.drawLine(QPointF(size * 0.2, y), QPointF(size * 0.8, y))

    elif kind == "plus":
        painter.drawLine(QPointF(size * 0.50, size * 0.22), QPointF(size * 0.50, size * 0.78))
        painter.drawLine(QPointF(size * 0.22, size * 0.50), QPointF(size * 0.78, size * 0.50))

    elif kind == "search":
        r = size * 0.27
        cx, cy = size * 0.44, size * 0.44
        painter.drawEllipse(QPointF(cx, cy), r, r)
        painter.drawLine(QPointF(cx + r * 0.72, cy + r * 0.72), QPointF(size * 0.82, size * 0.82))

    elif kind == "dots":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color))
        for y in (size * 0.25, size * 0.50, size * 0.75):
            painter.drawEllipse(QPointF(size * 0.50, y), 1.7, 1.7)

    elif kind == "attach":
        path = QPainterPath()
        path.moveTo(size * 0.65, size * 0.32)
        path.lineTo(size * 0.35, size * 0.62)
        path.arcTo(QRectF(size * 0.25, size * 0.52, size * 0.22, size * 0.22), 135, 180)
        path.lineTo(size * 0.72, size * 0.36)
        path.arcTo(QRectF(size * 0.52, size * 0.16, size * 0.28, size * 0.28), 315, 180)
        path.lineTo(size * 0.32, size * 0.56)
        painter.drawPath(path)

    elif kind == "emoji":
        painter.drawEllipse(QRectF(size * 0.15, size * 0.15, size * 0.70, size * 0.70))
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(size * 0.38, size * 0.42), 1.2, 1.2)
        painter.drawEllipse(QPointF(size * 0.62, size * 0.42), 1.2, 1.2)
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(QRectF(size * 0.32, size * 0.42, size * 0.36, size * 0.26), 200 * 16, 140 * 16)

    elif kind == "send":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color))
        poly = QPainterPath()
        poly.moveTo(size * 0.18, size * 0.20)
        poly.lineTo(size * 0.86, size * 0.50)
        poly.lineTo(size * 0.18, size * 0.80)
        poly.lineTo(size * 0.30, size * 0.54)
        poly.lineTo(size * 0.60, size * 0.50)
        poly.lineTo(size * 0.30, size * 0.46)
        poly.closeSubpath()
        painter.drawPath(poly)

    elif kind == "close":
        painter.drawLine(QPointF(size * 0.30, size * 0.30), QPointF(size * 0.70, size * 0.70))
        painter.drawLine(QPointF(size * 0.70, size * 0.30), QPointF(size * 0.30, size * 0.70))

    elif kind == "max":
        painter.drawRect(QRectF(size * 0.28, size * 0.28, size * 0.44, size * 0.44))

    elif kind == "min":
        painter.drawLine(QPointF(size * 0.28, size * 0.52), QPointF(size * 0.72, size * 0.52))

    painter.end()
    return QIcon(pixmap)
