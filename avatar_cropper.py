import os
import tempfile
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
)
from themes import build_dialog_stylesheet, get_theme
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)


class CropViewport(QWidget):
    """Інтерактивне вікно кадрування аватара з перетягуванням, масштабуванням і круглою маскою."""

    crop_changed = Signal()

    def __init__(self, image: QImage, canvas_bg: str = '#181818', parent=None):
        super().__init__(parent)
        self._canvas_bg = canvas_bg
        self.setFixedSize(320, 320)
        self.setCursor(Qt.OpenHandCursor)

        self._orig_image = image
        self._image = image
        self._zoom = 1.0
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._last_mouse = QPointF()

        self._crop_margin = 24.0
        self._crop_diameter = self.width() - 2 * self._crop_margin

    def set_image(self, image: QImage):
        self._orig_image = image
        self._image = image
        self.reset_transform()

    def rotate_90(self):
        transform = QTransform().rotate(90)
        self._image = self._image.transformed(transform, Qt.SmoothTransformation)
        self._clamp_offset()
        self.update()
        self.crop_changed.emit()

    def reset_transform(self):
        self._zoom = 1.0
        self._offset = QPointF(0.0, 0.0)
        self.update()
        self.crop_changed.emit()

    def set_zoom(self, zoom_val: float):
        self._zoom = max(1.0, min(4.0, zoom_val))
        self._clamp_offset()
        self.update()
        self.crop_changed.emit()

    def get_zoom(self) -> float:
        return self._zoom

    def _base_scaled_size(self) -> tuple[float, float]:
        iw = max(1, self._image.width())
        ih = max(1, self._image.height())
        scale = max(self._crop_diameter / iw, self._crop_diameter / ih) * self._zoom
        return iw * scale, ih * scale

    def _clamp_offset(self):
        disp_w, disp_h = self._base_scaled_size()
        max_dx = max(0.0, (disp_w - self._crop_diameter) / 2.0)
        max_dy = max(0.0, (disp_h - self._crop_diameter) / 2.0)
        clamped_x = max(-max_dx, min(max_dx, self._offset.x()))
        clamped_y = max(-max_dy, min(max_dy, self._offset.y()))
        self._offset = QPointF(clamped_x, clamped_y)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._last_mouse = event.position()
            self.setCursor(Qt.ClosedHandCursor)
            self.update()

    def mouseMoveEvent(self, event):
        if self._dragging:
            delta = event.position() - self._last_mouse
            self._last_mouse = event.position()
            self._offset += delta
            self._clamp_offset()
            self.update()
            self.crop_changed.emit()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor)
            self.update()

    def wheelEvent(self, event):
        step = 0.12 if event.angleDelta().y() > 0 else -0.12
        self.set_zoom(self._zoom + step)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        painter.fillRect(self.rect(), QColor(self._canvas_bg))

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        disp_w, disp_h = self._base_scaled_size()
        target_rect = QRectF(
            cx - disp_w / 2.0 + self._offset.x(),
            cy - disp_h / 2.0 + self._offset.y(),
            disp_w,
            disp_h,
        )
        painter.drawImage(target_rect, self._image)

        crop_rect = QRectF(
            self._crop_margin,
            self._crop_margin,
            self._crop_diameter,
            self._crop_diameter,
        )
        overlay = QPainterPath()
        overlay.addRect(QRectF(self.rect()))
        hole = QPainterPath()
        hole.addEllipse(crop_rect)
        mask_path = overlay.subtracted(hole)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(18, 18, 18, 185))
        painter.drawPath(mask_path)

        if self._dragging:
            grid_pen = QPen(QColor(255, 255, 255, 70), 1.0, Qt.DashLine)
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(cx, crop_rect.top()), QPointF(cx, crop_rect.bottom()))
            painter.drawLine(QPointF(crop_rect.left(), cy), QPointF(crop_rect.right(), cy))

        ring_pen = QPen(QColor("#ffffff"), 2.0)
        painter.setPen(ring_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(crop_rect)

        painter.end()

    def render_cropped_square(self, output_size: int = 256) -> QImage:
        out = QImage(output_size, output_size, QImage.Format_ARGB32)
        out.fill(Qt.transparent)

        ratio = output_size / self._crop_diameter
        disp_w, disp_h = self._base_scaled_size()

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        img_left = cx - disp_w / 2.0 + self._offset.x()
        img_top = cy - disp_h / 2.0 + self._offset.y()

        rel_x = (img_left - self._crop_margin) * ratio
        rel_y = (img_top - self._crop_margin) * ratio
        rel_w = disp_w * ratio
        rel_h = disp_h * ratio

        painter = QPainter(out)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        clip = QPainterPath()
        clip.addEllipse(QRectF(0, 0, output_size, output_size))
        painter.setClipPath(clip)

        painter.drawImage(QRectF(rel_x, rel_y, rel_w, rel_h), self._image)
        painter.end()
        return out


class AvatarCropDialog(QDialog):
    """Діалог вибору та кадрування власного аватару користувача."""

    def __init__(
        self,
        image_path: str,
        has_existing_avatar: bool = False,
        theme_name: str = "dark",
        parent=None,
    ):
        super().__init__(parent)
        self.theme = get_theme(theme_name)
        self.setWindowTitle("Кадрування аватару")
        self.setModal(True)
        self.setFixedWidth(440)
        self.saved_png_path: str | None = None
        self.reset_requested: bool = False

        img = QImage(image_path)
        if img.isNull():
            raise ValueError("Не вдалося відкрити вибране зображення.")

        self.setStyleSheet(
            build_dialog_stylesheet(self.theme)
            + f"""
            QSlider::groove:horizontal {{
                height: 6px;
                background: {self.theme['slider_groove']};
                border-radius: 3px;
            }}
            QSlider::handle:horizontal {{
                background: #3584e4;
                width: 16px;
                height: 16px;
                margin: -5px 0;
                border-radius: 8px;
            }}
        """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        lbl_title = QLabel("Налаштування аватару")
        lbl_title.setFont(QFont("Segoe UI", 12, QFont.Bold))
        lbl_hint = QLabel("Перетягуйте фото мишею та змінюйте масштаб коліщатком або повзунком")
        lbl_hint.setWordWrap(True)
        lbl_hint.setStyleSheet(f"color: {self.theme['text_secondary']}; font-size: 11px; background: transparent; border: none;")

        layout.addWidget(lbl_title)
        layout.addWidget(lbl_hint)

        center_row = QHBoxLayout()
        center_row.setSpacing(14)

        viewport_frame = QFrame()
        viewport_frame.setObjectName("ViewportFrame")
        viewport_frame.setStyleSheet(f"QFrame#ViewportFrame {{ border: 1px solid {self.theme['input_border']}; border-radius: 8px; }}")
        vf_layout = QVBoxLayout(viewport_frame)
        vf_layout.setContentsMargins(2, 2, 2, 2)

        self.viewport = CropViewport(img, canvas_bg=self.theme['cropper_canvas_bg'])
        self.viewport.crop_changed.connect(self._update_preview)
        vf_layout.addWidget(self.viewport)
        center_row.addWidget(viewport_frame)

        preview_col = QVBoxLayout()
        preview_col.setSpacing(10)
        preview_col.setAlignment(Qt.AlignTop | Qt.AlignHCenter)

        lbl_prev_title = QLabel("Попередній\nперегляд")
        lbl_prev_title.setAlignment(Qt.AlignCenter)
        lbl_prev_title.setStyleSheet(f"color: {self.theme['text_secondary']}; font-size: 11px; background: transparent; border: none;")
        preview_col.addWidget(lbl_prev_title)

        self.lbl_preview_lg = QLabel()
        self.lbl_preview_lg.setFixedSize(64, 64)
        self.lbl_preview_lg.setAlignment(Qt.AlignCenter)
        preview_col.addWidget(self.lbl_preview_lg, 0, Qt.AlignHCenter)

        self.lbl_preview_sm = QLabel()
        self.lbl_preview_sm.setFixedSize(38, 38)
        self.lbl_preview_sm.setAlignment(Qt.AlignCenter)
        preview_col.addWidget(self.lbl_preview_sm, 0, Qt.AlignHCenter)

        btn_rotate = QPushButton("↻ 90°")
        btn_rotate.setToolTip("Повернути зображення на 90 градусів")
        btn_rotate.clicked.connect(self.viewport.rotate_90)
        preview_col.addWidget(btn_rotate)

        btn_other = QPushButton("Інше фото")
        btn_other.clicked.connect(self._choose_another_image)
        preview_col.addWidget(btn_other)

        center_row.addLayout(preview_col)
        layout.addLayout(center_row)

        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(10)
        lbl_z_min = QLabel("100%")
        lbl_z_min.setStyleSheet(f"color: {self.theme['text_secondary']}; font-size: 11px; background: transparent; border: none;")

        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(100, 400)
        self.zoom_slider.setValue(100)
        self.zoom_slider.valueChanged.connect(self._on_slider_changed)

        self.lbl_z_val = QLabel("100%")
        self.lbl_z_val.setFixedWidth(38)
        self.lbl_z_val.setStyleSheet(f"color: {self.theme['text_secondary']}; font-size: 11px; background: transparent; border: none;")

        zoom_row.addWidget(lbl_z_min)
        zoom_row.addWidget(self.zoom_slider, 1)
        zoom_row.addWidget(self.lbl_z_val)
        layout.addLayout(zoom_row)

        buttons_row = QHBoxLayout()
        buttons_row.setSpacing(8)

        if has_existing_avatar:
            btn_reset = QPushButton("Видалити аватар")
            btn_reset.setObjectName("DangerBtn")
            btn_reset.clicked.connect(self._on_reset_avatar)
            buttons_row.addWidget(btn_reset)

        buttons_row.addStretch()

        btn_cancel = QPushButton("Скасувати")
        btn_cancel.clicked.connect(self.reject)

        btn_save = QPushButton("Зберегти аватар")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.clicked.connect(self._on_save)

        buttons_row.addWidget(btn_cancel)
        buttons_row.addWidget(btn_save)
        layout.addLayout(buttons_row)

        self._update_preview()

    def _on_slider_changed(self, value: int):
        self.lbl_z_val.setText(f"{value}%")
        self.viewport.set_zoom(value / 100.0)

    def _update_preview(self):
        z_pct = int(round(self.viewport.get_zoom() * 100))
        if self.zoom_slider.value() != z_pct:
            self.zoom_slider.blockSignals(True)
            self.zoom_slider.setValue(z_pct)
            self.zoom_slider.blockSignals(False)
            self.lbl_z_val.setText(f"{z_pct}%")

        cropped = self.viewport.render_cropped_square(128)
        pm = QPixmap.fromImage(cropped)
        self.lbl_preview_lg.setPixmap(pm.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.lbl_preview_sm.setPixmap(pm.scaled(38, 38, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _choose_another_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Оберіть зображення для аватару",
            "",
            "Зображення (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if not path:
            return
        new_img = QImage(path)
        if new_img.isNull():
            QMessageBox.warning(self, "Помилка", "Не вдалося завантажити вибраний файл.")
            return
        self.viewport.set_image(new_img)

    def _on_reset_avatar(self):
        self.reset_requested = True
        self.accept()

    def _on_save(self):
        cropped_img = self.viewport.render_cropped_square(256)
        fd, tmp_path = tempfile.mkstemp(prefix="avatar_crop_", suffix=".png")
        os.close(fd)
        if cropped_img.save(tmp_path, "PNG"):
            self.saved_png_path = tmp_path
            self.accept()
        else:
            QMessageBox.warning(self, "Помилка", "Не вдалося зберегти обрізане зображення.")