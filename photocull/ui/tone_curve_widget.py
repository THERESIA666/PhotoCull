"""Interactive Lightroom-style Tone Curve widget (RGB / R / G / B monotone spline)."""

from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QMouseEvent, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..develop_engine import build_monotone_curve_lut
from ..edit_models import default_curves_dict


_CHANNEL_COLORS = {
    "rgb": QColor("#eef2f8"),
    "r": QColor("#ff5c5c"),
    "g": QColor("#4cd97b"),
    "b": QColor("#4f9bff"),
}


class _CurveCanvas(QWidget):
    curve_changed = pyqtSignal(bool)  # is_live_drag

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(168)
        self.setMaximumHeight(185)
        self.setMouseTracking(True)
        self._curves: Dict[str, List[List[float]]] = default_curves_dict()
        self._channel: str = "rgb"
        self._drag_idx: Optional[int] = None
        self._hover_idx: Optional[int] = None

    def set_curves(self, curves: Dict[str, List[List[float]]]) -> None:
        self._curves = curves
        self.update()

    def set_channel(self, channel: str) -> None:
        self._channel = channel
        self._drag_idx = None
        self._hover_idx = None
        self.update()

    def _plot_rect(self) -> QRectF:
        return QRectF(10, 10, self.width() - 20, self.height() - 20)

    def _norm_to_px(self, x: float, y: float) -> QPointF:
        r = self._plot_rect()
        return QPointF(r.left() + x * r.width(), r.bottom() - y * r.height())

    def _px_to_norm(self, pt: QPointF) -> tuple[float, float]:
        r = self._plot_rect()
        x = (pt.x() - r.left()) / max(r.width(), 1.0)
        y = (r.bottom() - pt.y()) / max(r.height(), 1.0)
        return max(0.0, min(1.0, x)), max(0.0, min(1.0, y))

    def _find_point_near(self, pos: QPointF, radius: float = 11.0) -> Optional[int]:
        pts = self._curves[self._channel]
        best_idx = None
        best_d = radius
        for i, p in enumerate(pts):
            px = self._norm_to_px(p[0], p[1])
            d = ((px.x() - pos.x()) ** 2 + (px.y() - pos.y()) ** 2) ** 0.5
            if d <= best_d:
                best_d = d
                best_idx = i
        return best_idx

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        pts = self._curves[self._channel]
        idx = self._find_point_near(pos)

        if event.button() == Qt.MouseButton.RightButton:
            if idx is not None and 0 < idx < len(pts) - 1:
                pts.pop(idx)
                self.update()
                self.curve_changed.emit(False)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            if idx is not None:
                self._drag_idx = idx
            else:
                nx, ny = self._px_to_norm(pos)
                if 0.02 < nx < 0.98 and len(pts) < 12:
                    pts.append([nx, ny])
                    pts.sort(key=lambda p: p[0])
                    self._drag_idx = self._find_point_near(pos, radius=20.0)
                    self.update()
                    self.curve_changed.emit(True)
            event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        pts = self._curves[self._channel]
        idx = self._find_point_near(event.position())
        if idx is not None and 0 < idx < len(pts) - 1:
            pts.pop(idx)
            self._drag_idx = None
            self.update()
            self.curve_changed.emit(False)
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        pts = self._curves[self._channel]
        if self._drag_idx is not None and 0 <= self._drag_idx < len(pts):
            nx, ny = self._px_to_norm(pos)
            if self._drag_idx == 0:
                nx = 0.0
            elif self._drag_idx == len(pts) - 1:
                nx = 1.0
            else:
                lo = pts[self._drag_idx - 1][0] + 0.02
                hi = pts[self._drag_idx + 1][0] - 0.02
                nx = max(lo, min(hi, nx))
            pts[self._drag_idx] = [nx, ny]
            self.update()
            self.curve_changed.emit(True)
        else:
            new_hover = self._find_point_near(pos)
            if new_hover != self._hover_idx:
                self._hover_idx = new_hover
                self.setCursor(
                    Qt.CursorShape.PointingHandCursor if new_hover is not None else Qt.CursorShape.CrossCursor
                )
                self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_idx is not None:
            self._drag_idx = None
            self.update()
            self.curve_changed.emit(False)
            event.accept()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor("#2f3440"), 1))
        painter.setBrush(QColor("#14161a"))
        painter.drawRoundedRect(outer, 6, 6)

        r = self._plot_rect()
        # 4x4 grid
        grid_pen = QPen(QColor(255, 255, 255, 20), 1)
        painter.setPen(grid_pen)
        for frac in (0.25, 0.5, 0.75):
            gx = r.left() + r.width() * frac
            gy = r.top() + r.height() * frac
            painter.drawLine(QPointF(gx, r.top()), QPointF(gx, r.bottom()))
            painter.drawLine(QPointF(r.left(), gy), QPointF(r.right(), gy))

        # Diagonal identity reference
        painter.setPen(QPen(QColor(255, 255, 255, 36), 1, Qt.PenStyle.DashLine))
        painter.drawLine(self._norm_to_px(0.0, 0.0), self._norm_to_px(1.0, 1.0))

        # Draw subtle inactive curves in background
        for ch_key in ("rgb", "r", "g", "b"):
            if ch_key == self._channel:
                continue
            pts = self._curves[ch_key]
            if len(pts) == 2 and pts[0] == [0.0, 0.0] and pts[1] == [1.0, 1.0]:
                continue
            lut = build_monotone_curve_lut(pts, size=128)
            col = QColor(_CHANNEL_COLORS[ch_key])
            col.setAlpha(70)
            self._stroke_lut(painter, lut, QPen(col, 1.2))

        # Active curve
        lut = build_monotone_curve_lut(self._curves[self._channel], size=256)
        active_col = _CHANNEL_COLORS[self._channel]
        self._stroke_lut(painter, lut, QPen(active_col, 2.0))

        # Control points
        for i, p in enumerate(self._curves[self._channel]):
            pt = self._norm_to_px(p[0], p[1])
            is_hi = i == self._drag_idx or i == self._hover_idx
            painter.setPen(QPen(active_col, 1.8))
            painter.setBrush(QBrush(active_col if is_hi else QColor("#181b21")))
            painter.drawEllipse(pt, 5.2 if is_hi else 4.2, 5.2 if is_hi else 4.2)

    def _stroke_lut(self, painter: QPainter, lut: np.ndarray, pen: QPen) -> None:
        path = QPainterPath()
        n = len(lut)
        for i in range(n):
            p = self._norm_to_px(i / (n - 1), float(lut[i]))
            if i == 0:
                path.moveTo(p)
            else:
                path.lineTo(p)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)


class ToneCurveWidget(QWidget):
    """Tone curve panel with channel selector and reset."""

    curve_changed = pyqtSignal(bool)  # is_live_drag

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._curves = default_curves_dict()
        self._channel = "rgb"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(4)
        self._ch_btns: Dict[str, QPushButton] = {}
        for ch_id, text in (("rgb", "RGB"), ("r", "红"), ("g", "绿"), ("b", "蓝")):
            btn = QPushButton(text)
            btn.setObjectName("ToggleChip")
            btn.setCheckable(True)
            btn.setChecked(ch_id == "rgb")
            btn.setFixedHeight(22)
            btn.clicked.connect(lambda checked, c=ch_id: self._select_channel(c))
            self._ch_btns[ch_id] = btn
            hdr.addWidget(btn)
        hdr.addStretch()
        reset_btn = QPushButton("重置")
        reset_btn.setFixedHeight(22)
        reset_btn.setStyleSheet("padding: 2px 7px; min-width: 0px;")
        reset_btn.clicked.connect(self._reset_current_channel)
        hdr.addWidget(reset_btn)
        layout.addLayout(hdr)

        self._canvas = _CurveCanvas(self)
        self._canvas.curve_changed.connect(self.curve_changed.emit)
        layout.addWidget(self._canvas)

        hint = QLabel("左键点击加点并拖动，右键或双击控制点删除")
        hint.setObjectName("MutedLabel")
        hint.setStyleSheet("color: #707887; font-size: 11px;")
        layout.addWidget(hint)

    def set_curves(self, curves: Dict[str, List[List[float]]]) -> None:
        self._curves = curves
        self._canvas.set_curves(curves)

    def _select_channel(self, ch: str) -> None:
        self._channel = ch
        for k, btn in self._ch_btns.items():
            btn.setChecked(k == ch)
        self._canvas.set_channel(ch)

    def _reset_current_channel(self) -> None:
        self._curves[self._channel] = [[0.0, 0.0], [1.0, 1.0]]
        self._canvas.update()
        self.curve_changed.emit(False)
