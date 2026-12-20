"""High-performance darkroom photo preview canvas with zoom, pan, HUD, clipping, split compare, crop, and interactive masks."""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QImage,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QTransform,
    QWheelEvent,
)
from PyQt6.QtWidgets import QWidget

from ..edit_models import BrushStroke, CropParams, MaskLayer
from ..image_engine import LoadedPhoto
from ..models import PhotoItem


_ASPECT_RATIOS = {
    "3:2": 3.0 / 2.0,
    "4:3": 4.0 / 3.0,
    "16:9": 16.0 / 9.0,
    "1:1": 1.0,
    "4:5": 4.0 / 5.0,
}


class ImageCanvas(QWidget):
    """Main photo viewer supporting fit/100%/zoom/pan, HUD, clipping, split compare, crop, and interactive masks."""

    folders_dropped = pyqtSignal(list)
    zoom_changed = pyqtSignal(float, bool)        # zoom_factor, is_fit
    mask_geometry_changed = pyqtSignal(bool)      # is_live_drag
    color_picked = pyqtSignal(float, float)       # normalized (nx, ny)
    crop_changed = pyqtSignal(bool)               # is_live_drag

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

        self._photo_item: Optional[PhotoItem] = None
        self._loaded: Optional[LoadedPhoto] = None
        self._pixmap: Optional[QPixmap] = None
        self._before_pixmap: Optional[QPixmap] = None
        self._clip_pixmap: Optional[QPixmap] = None
        self._mask_overlay_pixmap: Optional[QPixmap] = None
        self._loading: bool = False
        self._loading_text: str = ""

        # View state
        self._fit_mode: bool = True
        self._zoom: float = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._rotation: int = 0
        self._dragging_pan: bool = False
        self._drag_last = QPointF()
        self._mouse_pos = QPointF(-1.0, -1.0)

        # Overlays & Compare modes
        self._show_hud: bool = True
        self._show_clipping: bool = False
        self._show_mask_overlay: bool = False
        self._before_only: bool = False
        self._split_compare: bool = False
        self._split_ratio: float = 0.5
        self._dragging_split: bool = False

        # Interactive Mask state
        self._active_mask: Optional[MaskLayer] = None
        self._mask_drag_handle: Optional[str] = None
        self._mask_drag_origin = QPointF()
        self._mask_drag_snapshot: Optional[Tuple[float, ...]] = None
        self._brush_radius: float = 0.05
        self._brush_feather: float = 0.55
        self._brush_flow: float = 0.75
        self._brush_erase: bool = False
        self._active_stroke: Optional[BrushStroke] = None
        self._eyedropper_active: bool = False

        # Interactive Crop state
        self._crop_edit_mode: bool = False
        self._crop_params: Optional[CropParams] = None
        self._crop_drag_handle: Optional[str] = None
        self._crop_drag_start = QPointF()
        self._crop_start_box: Tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)

        # Toast
        self._toast_text: str = ""
        self._toast_color: QColor = QColor("#3b7cff")
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._clear_toast)

    # =========================================================================
    # Public Configuration & Display Setters
    # =========================================================================
    def set_show_hud(self, show: bool) -> None:
        self._show_hud = show
        self.update()

    def set_show_clipping(self, show: bool) -> None:
        self._show_clipping = show
        self.update()

    def set_show_mask_overlay(self, show: bool) -> None:
        self._show_mask_overlay = show
        self.update()

    def set_mask_overlay_qimage(self, qimg: Optional[QImage]) -> None:
        if qimg is None or qimg.isNull():
            self._mask_overlay_pixmap = None
        else:
            pm = QPixmap.fromImage(qimg)
            if self._rotation % 360 != 0:
                pm = pm.transformed(QTransform().rotate(self._rotation))
            self._mask_overlay_pixmap = pm
        self.update()

    def set_active_mask(self, mask: Optional[MaskLayer]) -> None:
        self._active_mask = mask
        self._mask_drag_handle = None
        self._active_stroke = None
        self.update()

    def set_brush_settings(self, radius: float, feather: float, flow: float, erase: bool) -> None:
        self._brush_radius = radius
        self._brush_feather = feather
        self._brush_flow = flow
        self._brush_erase = erase
        self.update()

    def set_eyedropper_active(self, active: bool) -> None:
        self._eyedropper_active = active
        self.setCursor(Qt.CursorShape.CrossCursor if active else Qt.CursorShape.ArrowCursor)
        self.update()

    def set_crop_mode(self, enabled: bool, crop_params: Optional[CropParams] = None) -> None:
        self._crop_edit_mode = enabled
        self._crop_params = crop_params
        self._crop_drag_handle = None
        self.update()

    def set_compare_mode(self, before_only: bool, split_compare: bool) -> None:
        self._before_only = before_only
        self._split_compare = split_compare
        self.update()

    def set_before_qimage(self, qimg: Optional[QImage]) -> None:
        if qimg is None or qimg.isNull():
            self._before_pixmap = None
        else:
            pm = QPixmap.fromImage(qimg)
            if self._rotation % 360 != 0:
                pm = pm.transformed(QTransform().rotate(self._rotation), Qt.TransformationMode.SmoothTransformation)
            self._before_pixmap = pm
        self.update()

    def update_rendered_qimage(self, qimg: QImage, clip_qimg: Optional[QImage] = None) -> None:
        """Fast in-place update of edited pixels without resetting zoom/pan/loaded EXIF."""
        if qimg.isNull():
            return
        pm = QPixmap.fromImage(qimg)
        if self._rotation % 360 != 0:
            pm = pm.transformed(QTransform().rotate(self._rotation), Qt.TransformationMode.SmoothTransformation)
        self._pixmap = pm
        if clip_qimg is not None and not clip_qimg.isNull():
            cpm = QPixmap.fromImage(clip_qimg)
            if self._rotation % 360 != 0:
                cpm = cpm.transformed(QTransform().rotate(self._rotation))
            self._clip_pixmap = cpm
        self.update()

    def show_toast(self, message: str, accent: str = "#3b7cff", duration_ms: int = 2000) -> None:
        self._toast_text = message
        self._toast_color = QColor(accent)
        self._toast_timer.start(duration_ms)
        self.update()

    def _clear_toast(self) -> None:
        self._toast_text = ""
        self.update()

    def set_loading(self, item: Optional[PhotoItem], text: str = "正在加载照片...") -> None:
        self._photo_item = item
        self._loading = True
        self._loading_text = text
        self.update()

    def set_empty(self) -> None:
        self._photo_item = None
        self._loaded = None
        self._pixmap = None
        self._before_pixmap = None
        self._clip_pixmap = None
        self._mask_overlay_pixmap = None
        self._loading = False
        self._rotation = 0
        self.update()

    def set_photo(self, item: PhotoItem, loaded: LoadedPhoto, reset_view: bool = True) -> None:
        self._photo_item = item
        self._loaded = loaded
        self._loading = False
        if reset_view:
            self._rotation = 0
            self._fit_mode = True
            self._pan = QPointF(0.0, 0.0)
        self._rebuild_pixmaps()
        self._emit_zoom_signal()
        self.update()

    def update_item_meta(self, item: PhotoItem) -> None:
        if self._photo_item and self._photo_item.primary_path == item.primary_path:
            self._photo_item = item
            self.update()

    def _rebuild_pixmaps(self) -> None:
        if self._loaded is None or self._loaded.qimage.isNull():
            self._pixmap = None
            self._clip_pixmap = None
            return
        pm = QPixmap.fromImage(self._loaded.qimage)
        if self._rotation % 360 != 0:
            pm = pm.transformed(QTransform().rotate(self._rotation), Qt.TransformationMode.SmoothTransformation)
        self._pixmap = pm

        if self._loaded.clipping_overlay is not None and not self._loaded.clipping_overlay.isNull():
            cpm = QPixmap.fromImage(self._loaded.clipping_overlay)
            if self._rotation % 360 != 0:
                cpm = cpm.transformed(QTransform().rotate(self._rotation))
            self._clip_pixmap = cpm
        else:
            self._clip_pixmap = None

    def rotate_view(self, delta_deg: int) -> None:
        if self._pixmap is None:
            return
        self._rotation = (self._rotation + delta_deg) % 360
        self._rebuild_pixmaps()
        self.update()

    # =========================================================================
    # Coordinate Mapping
    # =========================================================================
    def _fit_scale(self) -> float:
        if self._pixmap is None or self._pixmap.isNull():
            return 1.0
        vw = max(1, self.width() - 24)
        vh = max(1, self.height() - 24)
        return min(vw / self._pixmap.width(), vh / self._pixmap.height())

    def current_scale(self) -> float:
        return self._fit_scale() if self._fit_mode else self._zoom

    def _image_target_rect(self) -> QRectF:
        if self._pixmap is None or self._pixmap.isNull():
            return QRectF()
        scale = self.current_scale()
        draw_w = self._pixmap.width() * scale
        draw_h = self._pixmap.height() * scale
        cx = self.width() / 2.0 + self._pan.x()
        cy = self.height() / 2.0 + self._pan.y()
        return QRectF(cx - draw_w / 2.0, cy - draw_h / 2.0, draw_w, draw_h)

    def _norm_to_widget(self, nx: float, ny: float) -> QPointF:
        r = self._image_target_rect()
        return QPointF(r.left() + nx * r.width(), r.top() + ny * r.height())

    def _widget_to_norm(self, pt: QPointF) -> Tuple[float, float]:
        r = self._image_target_rect()
        if r.width() <= 0 or r.height() <= 0:
            return 0.5, 0.5
        nx = (pt.x() - r.left()) / r.width()
        ny = (pt.y() - r.top()) / r.height()
        return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))

    def _emit_zoom_signal(self) -> None:
        self.zoom_changed.emit(self.current_scale(), self._fit_mode)

    def fit_to_window(self) -> None:
        self._fit_mode = True
        self._pan = QPointF(0.0, 0.0)
        self._emit_zoom_signal()
        self.update()

    def toggle_zoom_100(self) -> None:
        if self._pixmap is None:
            return
        if self._fit_mode or abs(self._zoom - 1.0) > 0.05:
            self._fit_mode = False
            self._zoom = 1.0
            self._pan = QPointF(0.0, 0.0)
        else:
            self._fit_mode = True
            self._pan = QPointF(0.0, 0.0)
        self._emit_zoom_signal()
        self.update()

    def zoom_by(self, factor: float, anchor: Optional[QPointF] = None) -> None:
        if self._pixmap is None:
            return
        old_scale = self.current_scale()
        new_scale = max(0.05, min(8.0, old_scale * factor))
        fit_s = self._fit_scale()

        if abs(new_scale - fit_s) < 0.015 and factor < 1.0:
            self.fit_to_window()
            return

        if anchor is None:
            anchor = QPointF(self.width() / 2.0, self.height() / 2.0)

        center = QPointF(self.width() / 2.0, self.height() / 2.0)
        offset_from_center = anchor - center - self._pan
        ratio = new_scale / max(old_scale, 1e-6)
        self._pan = anchor - center - offset_from_center * ratio
        self._fit_mode = False
        self._zoom = new_scale
        self._clamp_pan()
        self._emit_zoom_signal()
        self.update()

    def _clamp_pan(self) -> None:
        if self._pixmap is None:
            return
        scale = self.current_scale()
        img_w = self._pixmap.width() * scale
        img_h = self._pixmap.height() * scale
        max_x = max(0.0, (img_w - self.width()) / 2.0 + 40.0)
        max_y = max(0.0, (img_h - self.height()) / 2.0 + 40.0)
        self._pan.setX(max(-max_x, min(max_x, self._pan.x())))
        self._pan.setY(max(-max_y, min(max_y, self._pan.y())))

    # =========================================================================
    # Mouse & Drag Interaction
    # =========================================================================
    def wheelEvent(self, event: QWheelEvent) -> None:
        if self._pixmap is None:
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.18 if delta > 0 else (1.0 / 1.18)
        self.zoom_by(factor, event.position())
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self._crop_edit_mode or self._eyedropper_active:
            return
        if self._active_mask is not None and self._active_mask.kind in ("linear", "radial", "brush"):
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_zoom_100()
            event.accept()

    @staticmethod
    def _dist(a: QPointF, b: QPointF) -> float:
        return math.hypot(a.x() - b.x(), a.y() - b.y())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._pixmap is None:
            super().mousePressEvent(event)
            return

        pos = event.position()
        target = self._image_target_rect()

        # 1. Split-compare divider drag
        if self._split_compare and not self._before_only and target.width() > 0:
            split_x = target.left() + self._split_ratio * target.width()
            if abs(pos.x() - split_x) <= 14:
                self._dragging_split = True
                self.setCursor(Qt.CursorShape.SplitHCursor)
                event.accept()
                return

        # 2. Eyedropper color pick
        if self._eyedropper_active and target.contains(pos):
            nx, ny = self._widget_to_norm(pos)
            self.color_picked.emit(nx, ny)
            event.accept()
            return

        # 3. Interactive Crop Box
        if self._crop_edit_mode and self._crop_params is not None:
            cp = self._crop_params
            tl = self._norm_to_widget(cp.left, cp.top)
            tr = self._norm_to_widget(cp.right, cp.top)
            bl = self._norm_to_widget(cp.left, cp.bottom)
            br = self._norm_to_widget(cp.right, cp.bottom)
            for name, pt in (("tl", tl), ("tr", tr), ("bl", bl), ("br", br)):
                if self._dist(pos, pt) <= 14:
                    self._crop_drag_handle = name
                    self._crop_drag_start = pos
                    self._crop_start_box = (cp.left, cp.top, cp.right, cp.bottom)
                    cp.enabled = True
                    event.accept()
                    return
            box_rect = QRectF(tl, br)
            if box_rect.contains(pos):
                self._crop_drag_handle = "move"
                self._crop_drag_start = pos
                self._crop_start_box = (cp.left, cp.top, cp.right, cp.bottom)
                cp.enabled = True
                event.accept()
                return

        # 4. Interactive Mask Handles / Brush Painting
        if self._active_mask is not None and not self._before_only:
            m = self._active_mask
            if m.kind == "linear":
                p1 = self._norm_to_widget(m.x1, m.y1)
                p2 = self._norm_to_widget(m.x2, m.y2)
                pm = QPointF((p1.x() + p2.x()) * 0.5, (p1.y() + p2.y()) * 0.5)
                if self._dist(pos, p1) <= 14:
                    self._mask_drag_handle = "lin_p1"
                elif self._dist(pos, p2) <= 14:
                    self._mask_drag_handle = "lin_p2"
                elif self._dist(pos, pm) <= 14:
                    self._mask_drag_handle = "lin_mid"
                    self._mask_drag_origin = pos
                    self._mask_drag_snapshot = (m.x1, m.y1, m.x2, m.y2)
                if self._mask_drag_handle:
                    event.accept()
                    return

            elif m.kind == "radial":
                pc = self._norm_to_widget(m.cx, m.cy)
                prx = self._norm_to_widget(min(1.0, m.cx + m.rx), m.cy)
                pry = self._norm_to_widget(m.cx, min(1.0, m.cy + m.ry))
                if self._dist(pos, pc) <= 14:
                    self._mask_drag_handle = "rad_center"
                elif self._dist(pos, prx) <= 14:
                    self._mask_drag_handle = "rad_rx"
                elif self._dist(pos, pry) <= 14:
                    self._mask_drag_handle = "rad_ry"
                if self._mask_drag_handle:
                    event.accept()
                    return

            elif m.kind == "brush" and target.contains(pos):
                nx, ny = self._widget_to_norm(pos)
                stroke = BrushStroke(
                    points=[(nx, ny)],
                    radius=self._brush_radius,
                    feather=self._brush_feather,
                    flow=self._brush_flow,
                    erase=self._brush_erase,
                )
                m.strokes.append(stroke)
                self._active_stroke = stroke
                self.mask_geometry_changed.emit(True)
                self.update()
                event.accept()
                return

        # 5. Pan when zoomed
        if not self._fit_mode:
            self._dragging_pan = True
            self._drag_last = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        self._mouse_pos = pos
        target = self._image_target_rect()

        if self._dragging_split and target.width() > 0:
            self._split_ratio = max(0.02, min(0.98, (pos.x() - target.left()) / target.width()))
            self.update()
            event.accept()
            return

        if self._crop_drag_handle and self._crop_params is not None and target.width() > 0 and target.height() > 0:
            self._handle_crop_drag(pos, target)
            self.update()
            self.crop_changed.emit(True)
            event.accept()
            return

        if self._mask_drag_handle and self._active_mask is not None:
            self._handle_mask_drag(pos, target)
            self.update()
            self.mask_geometry_changed.emit(True)
            event.accept()
            return

        if self._active_stroke is not None:
            nx, ny = self._widget_to_norm(pos)
            last_x, last_y = self._active_stroke.points[-1]
            if math.hypot(nx - last_x, ny - last_y) >= 0.004:
                self._active_stroke.points.append((nx, ny))
                self.mask_geometry_changed.emit(True)
            self.update()
            event.accept()
            return

        if self._dragging_pan:
            delta = pos - self._drag_last
            self._drag_last = pos
            self._pan += delta
            self._clamp_pan()
            self.update()
            event.accept()
            return

        # Update cursor feedback
        if self._eyedropper_active:
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif self._split_compare and target.width() > 0 and abs(pos.x() - (target.left() + self._split_ratio * target.width())) <= 12:
            self.setCursor(Qt.CursorShape.SplitHCursor)
        elif self._active_mask is not None and self._active_mask.kind == "brush" and target.contains(pos):
            self.setCursor(Qt.CursorShape.BlankCursor)
            self.update()
        elif not self._fit_mode and self._pixmap is not None:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._dragging_split:
                self._dragging_split = False
                self.setCursor(Qt.CursorShape.ArrowCursor)
                event.accept()
                return
            if self._crop_drag_handle:
                self._crop_drag_handle = None
                self.crop_changed.emit(False)
                event.accept()
                return
            if self._mask_drag_handle:
                self._mask_drag_handle = None
                self._mask_drag_snapshot = None
                self.mask_geometry_changed.emit(False)
                event.accept()
                return
            if self._active_stroke is not None:
                self._active_stroke = None
                self.mask_geometry_changed.emit(False)
                event.accept()
                return
            if self._dragging_pan:
                self._dragging_pan = False
                self.setCursor(Qt.CursorShape.OpenHandCursor if not self._fit_mode else Qt.CursorShape.ArrowCursor)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def _handle_mask_drag(self, pos: QPointF, target: QRectF) -> None:
        m = self._active_mask
        assert m is not None
        nx, ny = self._widget_to_norm(pos)
        if self._mask_drag_handle == "lin_p1":
            m.x1, m.y1 = nx, ny
        elif self._mask_drag_handle == "lin_p2":
            m.x2, m.y2 = nx, ny
        elif self._mask_drag_handle == "lin_mid" and self._mask_drag_snapshot is not None:
            dx = (pos.x() - self._mask_drag_origin.x()) / max(target.width(), 1.0)
            dy = (pos.y() - self._mask_drag_origin.y()) / max(target.height(), 1.0)
            ox1, oy1, ox2, oy2 = self._mask_drag_snapshot
            m.x1 = max(0.0, min(1.0, ox1 + dx))
            m.y1 = max(0.0, min(1.0, oy1 + dy))
            m.x2 = max(0.0, min(1.0, ox2 + dx))
            m.y2 = max(0.0, min(1.0, oy2 + dy))
        elif self._mask_drag_handle == "rad_center":
            m.cx, m.cy = nx, ny
        elif self._mask_drag_handle == "rad_rx":
            m.rx = max(0.03, min(0.95, abs(nx - m.cx)))
        elif self._mask_drag_handle == "rad_ry":
            m.ry = max(0.03, min(0.95, abs(ny - m.cy)))

    def _handle_crop_drag(self, pos: QPointF, target: QRectF) -> None:
        cp = self._crop_params
        assert cp is not None
        nx, ny = self._widget_to_norm(pos)
        ol, ot, or_, ob = self._crop_start_box
        min_sz = 0.08

        if self._crop_drag_handle == "move":
            dx = (pos.x() - self._crop_drag_start.x()) / max(target.width(), 1.0)
            dy = (pos.y() - self._crop_drag_start.y()) / max(target.height(), 1.0)
            bw = or_ - ol
            bh = ob - ot
            nl = max(0.0, min(1.0 - bw, ol + dx))
            nt = max(0.0, min(1.0 - bh, ot + dy))
            cp.left, cp.top, cp.right, cp.bottom = nl, nt, nl + bw, nt + bh
            return

        left, top, right, bottom = cp.left, cp.top, cp.right, cp.bottom
        if "l" in self._crop_drag_handle:
            left = max(0.0, min(right - min_sz, nx))
        if "r" in self._crop_drag_handle:
            right = min(1.0, max(left + min_sz, nx))
        if "t" in self._crop_drag_handle:
            top = max(0.0, min(bottom - min_sz, ny))
        if "b" in self._crop_drag_handle:
            bottom = min(1.0, max(top + min_sz, ny))

        # Enforce locked aspect ratio if requested
        if cp.aspect_mode != "free" and target.width() > 0 and target.height() > 0:
            img_ratio = target.width() / target.height()
            desired = img_ratio if cp.aspect_mode == "original" else _ASPECT_RATIOS.get(cp.aspect_mode, img_ratio)
            # desired = (bw * W) / (bh * H) => bh = (bw * img_ratio) / desired
            bw = right - left
            target_bh = (bw * img_ratio) / max(desired, 0.1)
            if "t" in self._crop_drag_handle:
                top = max(0.0, bottom - target_bh)
            else:
                bottom = min(1.0, top + target_bh)

        cp.left, cp.top, cp.right, cp.bottom = left, top, right, bottom

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fit_mode:
            self._emit_zoom_signal()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths: List[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local:
                paths.append(local)
        if paths:
            self.folders_dropped.emit(paths)

    # =========================================================================
    # Painting
    # =========================================================================
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        painter.fillRect(self.rect(), QColor("#111215"))

        target = self._image_target_rect()
        if self._pixmap is not None and not self._pixmap.isNull():
            if self._before_only and self._before_pixmap is not None:
                painter.drawPixmap(target, self._before_pixmap, QRectF(self._before_pixmap.rect()))
                self._paint_compare_tag(painter, target, "原图 (Before)")
            elif self._split_compare and self._before_pixmap is not None:
                self._paint_split_compare(painter, target)
            else:
                painter.drawPixmap(target, self._pixmap, QRectF(self._pixmap.rect()))

                if self._show_clipping and self._clip_pixmap is not None:
                    painter.drawPixmap(target, self._clip_pixmap, QRectF(self._clip_pixmap.rect()))

                if self._show_mask_overlay and self._mask_overlay_pixmap is not None:
                    painter.drawPixmap(
                        target, self._mask_overlay_pixmap, QRectF(self._mask_overlay_pixmap.rect())
                    )

                if self._active_mask is not None:
                    self._paint_mask_handles(painter, target)

                if self._crop_edit_mode and self._crop_params is not None:
                    self._paint_crop_overlay(painter, target)

        elif self._loaded is not None and self._loaded.error:
            painter.setPen(QColor("#ff6b78"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                f"无法解码照片\n{self._loaded.error}",
            )
        elif not self._loading:
            painter.setPen(QColor("#697282"))
            painter.setFont(QFont("Microsoft YaHei UI", 14))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "点击左上角「+ 添加文件夹」或直接拖拽文件夹到这里开始选片\n支持 JPG / JPEG / PNG / NEF（尼康 RAW）",
            )

        if self._loading:
            pill = QRectF(self.width() / 2.0 - 95, self.height() / 2.0 - 20, 190, 40)
            painter.setPen(QPen(QColor("#3d4556"), 1))
            painter.setBrush(QColor(22, 24, 29, 220))
            painter.drawRoundedRect(pill, 8, 8)
            painter.setPen(QColor("#e4e8f0"))
            painter.setFont(QFont("Microsoft YaHei UI", 10))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, self._loading_text)

        if self._show_hud and self._photo_item is not None and self._loaded is not None:
            self._paint_hud(painter)

        if self._photo_item is not None:
            self._paint_rating_badge(painter)

        if self._toast_text:
            self._paint_toast(painter)

    def _paint_split_compare(self, painter: QPainter, target: QRectF) -> None:
        assert self._before_pixmap is not None and self._pixmap is not None
        split_x = target.left() + self._split_ratio * target.width()

        # Left side: Before (Original)
        painter.save()
        painter.setClipRect(QRectF(target.left(), target.top(), split_x - target.left(), target.height()))
        painter.drawPixmap(target, self._before_pixmap, QRectF(self._before_pixmap.rect()))
        painter.restore()

        # Right side: After (Edited)
        painter.save()
        painter.setClipRect(QRectF(split_x, target.top(), target.right() - split_x, target.height()))
        painter.drawPixmap(target, self._pixmap, QRectF(self._pixmap.rect()))
        painter.restore()

        # Divider line & handle
        painter.setPen(QPen(QColor("#ffffff"), 2.0))
        painter.drawLine(QPointF(split_x, target.top()), QPointF(split_x, target.bottom()))
        mid_y = target.center().y()
        painter.setBrush(QColor("#20242d"))
        painter.drawEllipse(QPointF(split_x, mid_y), 13, 13)
        painter.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        painter.drawText(QRectF(split_x - 13, mid_y - 13, 26, 26), Qt.AlignmentFlag.AlignCenter, "◀▶")

        # Labels
        self._paint_small_pill(painter, QPointF(target.left() + 12, target.bottom() - 32), "原图")
        self._paint_small_pill(painter, QPointF(target.right() - 56, target.bottom() - 32), "修后")

    def _paint_compare_tag(self, painter: QPainter, target: QRectF, text: str) -> None:
        self._paint_small_pill(painter, QPointF(target.left() + 12, target.bottom() - 34), text)

    def _paint_small_pill(self, painter: QPainter, top_left: QPointF, text: str) -> None:
        painter.setFont(QFont("Microsoft YaHei UI", 9, QFont.Weight.DemiBold))
        w = painter.fontMetrics().horizontalAdvance(text) + 18
        r = QRectF(top_left.x(), top_left.y(), w, 24)
        painter.setPen(QPen(QColor(255, 255, 255, 60), 1))
        painter.setBrush(QColor(15, 17, 22, 210))
        painter.drawRoundedRect(r, 12, 12)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_mask_handles(self, painter: QPainter, target: QRectF) -> None:
        m = self._active_mask
        assert m is not None

        if m.kind == "linear":
            p1 = self._norm_to_widget(m.x1, m.y1)
            p2 = self._norm_to_widget(m.x2, m.y2)
            pm = QPointF((p1.x() + p2.x()) * 0.5, (p1.y() + p2.y()) * 0.5)

            # Perpendicular guide lines at p1 and p2
            dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
            dist = max(1.0, math.hypot(dx, dy))
            px, py = -dy / dist * 80.0, dx / dist * 80.0

            painter.setPen(QPen(QColor(79, 155, 255, 190), 1.5, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(p1.x() - px, p1.y() - py), QPointF(p1.x() + px, p1.y() + py))
            painter.setPen(QPen(QColor(255, 255, 255, 150), 1.3, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(p2.x() - px, p2.y() - py), QPointF(p2.x() + px, p2.y() + py))

            painter.setPen(QPen(QColor("#ffffff"), 2.0))
            painter.drawLine(p1, p2)

            # Handles: P1 (blue = full strength), PM (center move), P2 (white = zero)
            for pt, fill in ((p1, QColor("#3b7cff")), (pm, QColor("#222630")), (p2, QColor("#e8ecf4"))):
                painter.setPen(QPen(QColor("#ffffff"), 2.0))
                painter.setBrush(fill)
                painter.drawEllipse(pt, 7.0, 7.0)

        elif m.kind == "radial":
            pc = self._norm_to_widget(m.cx, m.cy)
            rx_px = m.rx * target.width()
            ry_px = m.ry * target.height()
            ell_rect = QRectF(pc.x() - rx_px, pc.y() - ry_px, rx_px * 2.0, ry_px * 2.0)

            painter.setPen(QPen(QColor(79, 155, 255, 220), 1.8, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(ell_rect)

            # Inner feather ellipse
            inner_f = max(0.0, 1.0 - m.feather)
            if inner_f > 0.05:
                in_rect = QRectF(
                    pc.x() - rx_px * inner_f,
                    pc.y() - ry_px * inner_f,
                    rx_px * 2.0 * inner_f,
                    ry_px * 2.0 * inner_f,
                )
                painter.setPen(QPen(QColor(255, 255, 255, 120), 1.1, Qt.PenStyle.DotLine))
                painter.drawEllipse(in_rect)

            prx = self._norm_to_widget(min(1.0, m.cx + m.rx), m.cy)
            pry = self._norm_to_widget(m.cx, min(1.0, m.cy + m.ry))
            for pt, fill in ((pc, QColor("#3b7cff")), (prx, QColor("#ffffff")), (pry, QColor("#ffffff"))):
                painter.setPen(QPen(QColor("#111318"), 1.6))
                painter.setBrush(fill)
                painter.drawEllipse(pt, 6.5, 6.5)

        elif m.kind == "brush" and target.contains(self._mouse_pos):
            rad_px = max(4.0, self._brush_radius * min(target.width(), target.height()))
            pen_col = QColor("#ffffff") if self._brush_erase else QColor("#ff5c7a")
            pen_style = Qt.PenStyle.DashLine if self._brush_erase else Qt.PenStyle.SolidLine
            painter.setPen(QPen(pen_col, 1.8, pen_style))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(self._mouse_pos, rad_px, rad_px)
            # Inner feather ring
            in_rad = rad_px * max(0.15, 1.0 - self._brush_feather * 0.65)
            painter.setPen(QPen(QColor(255, 255, 255, 130), 1.0, Qt.PenStyle.DotLine))
            painter.drawEllipse(self._mouse_pos, in_rad, in_rad)

    def _paint_crop_overlay(self, painter: QPainter, target: QRectF) -> None:
        cp = self._crop_params
        assert cp is not None
        tl = self._norm_to_widget(cp.left, cp.top)
        br = self._norm_to_widget(cp.right, cp.bottom)
        crop_r = QRectF(tl, br)

        # Darken outside crop box
        dim = QColor(0, 0, 0, 150)
        painter.fillRect(QRectF(target.left(), target.top(), target.width(), crop_r.top() - target.top()), dim)
        painter.fillRect(QRectF(target.left(), crop_r.bottom(), target.width(), target.bottom() - crop_r.bottom()), dim)
        painter.fillRect(QRectF(target.left(), crop_r.top(), crop_r.left() - target.left(), crop_r.height()), dim)
        painter.fillRect(QRectF(crop_r.right(), crop_r.top(), target.right() - crop_r.right(), crop_r.height()), dim)

        # Rule of thirds grid
        painter.setPen(QPen(QColor(255, 255, 255, 100), 1.0))
        for f in (1.0 / 3.0, 2.0 / 3.0):
            gx = crop_r.left() + crop_r.width() * f
            gy = crop_r.top() + crop_r.height() * f
            painter.drawLine(QPointF(gx, crop_r.top()), QPointF(gx, crop_r.bottom()))
            painter.drawLine(QPointF(crop_r.left(), gy), QPointF(crop_r.right(), gy))

        # Border & corner handles
        painter.setPen(QPen(QColor("#ffffff"), 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(crop_r)

        painter.setBrush(QColor("#3b7cff"))
        for pt in (crop_r.topLeft(), crop_r.topRight(), crop_r.bottomLeft(), crop_r.bottomRight()):
            painter.drawRect(QRectF(pt.x() - 6, pt.y() - 6, 12, 12))

    def _paint_hud(self, painter: QPainter) -> None:
        item = self._photo_item
        exif = self._loaded.exif
        assert item is not None

        line1 = f"{item.filename}   [{item.format_badge}]"
        if item.has_edits:
            line1 += "  · ±已调色"
        elif self._loaded.decode_mode == "raw_full":
            line1 += "  · RAW精细解码"
        parts = []
        if exif.focal_length:
            parts.append(exif.focal_length)
        if exif.aperture:
            parts.append(exif.aperture)
        if exif.shutter_speed:
            parts.append(exif.shutter_speed)
        if exif.iso:
            parts.append(exif.iso)
        if exif.exposure_bias:
            parts.append(exif.exposure_bias)
        line2 = "  ·  ".join(parts) if parts else "无曝光参数"

        font1 = QFont("Microsoft YaHei UI", 10, QFont.Weight.DemiBold)
        font2 = QFont("Consolas", 10)
        painter.setFont(font1)
        w1 = painter.fontMetrics().horizontalAdvance(line1)
        painter.setFont(font2)
        w2 = painter.fontMetrics().horizontalAdvance(line2)
        box_w = max(w1, w2) + 26
        box_h = 48

        rect = QRectF(14, 14, box_w, box_h)
        painter.setPen(QPen(QColor(255, 255, 255, 28), 1))
        painter.setBrush(QColor(15, 17, 21, 188))
        painter.drawRoundedRect(rect, 8, 8)

        painter.setFont(font1)
        painter.setPen(QColor("#f2f4f8"))
        painter.drawText(QRectF(26, 19, box_w - 20, 20), Qt.AlignmentFlag.AlignVCenter, line1)

        painter.setFont(font2)
        painter.setPen(QColor("#a8b8d0"))
        painter.drawText(QRectF(26, 39, box_w - 20, 18), Qt.AlignmentFlag.AlignVCenter, line2)

    def _paint_rating_badge(self, painter: QPainter) -> None:
        item = self._photo_item
        assert item is not None
        if item.rating == 0 and not item.favorite:
            return

        stars_str = "★" * item.rating + "☆" * (5 - item.rating) if item.rating > 0 else ""
        fav_str = "♥ 已收藏" if item.favorite else ""
        text = "   ".join(t for t in (stars_str, fav_str) if t)

        font = QFont("Microsoft YaHei UI", 12, QFont.Weight.Bold)
        painter.setFont(font)
        tw = painter.fontMetrics().horizontalAdvance(text) + 28
        rect = QRectF(self.width() - tw - 14, 14, tw, 34)

        painter.setPen(QPen(QColor(255, 255, 255, 32), 1))
        painter.setBrush(QColor(18, 20, 25, 205))
        painter.drawRoundedRect(rect, 8, 8)

        x = rect.left() + 14
        if stars_str:
            painter.setPen(QColor("#ffc94d"))
            painter.drawText(QPointF(x, rect.bottom() - 10), stars_str)
            x += painter.fontMetrics().horizontalAdvance(stars_str + "   ")
        if fav_str:
            painter.setPen(QColor("#ff5c7a"))
            painter.drawText(QPointF(x, rect.bottom() - 10), fav_str)

    def _paint_toast(self, painter: QPainter) -> None:
        font = QFont("Microsoft YaHei UI", 11, QFont.Weight.DemiBold)
        painter.setFont(font)
        tw = painter.fontMetrics().horizontalAdvance(self._toast_text) + 34
        rect = QRectF((self.width() - tw) / 2.0, self.height() - 56, tw, 36)

        painter.setPen(QPen(self._toast_color, 1.4))
        painter.setBrush(QColor(20, 23, 29, 232))
        painter.drawRoundedRect(rect, 18, 18)

        painter.setPen(QColor("#ffffff"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._toast_text)
