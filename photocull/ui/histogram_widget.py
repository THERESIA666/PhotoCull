"""Custom QPainter RGB / Luminance / Parade histogram widget with clipping indicators."""

from __future__ import annotations

from typing import Optional

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..image_engine import HistogramData


class _HistogramCanvas(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._data: Optional[HistogramData] = None
        self._mode: str = "rgb"  # "rgb", "luma", "parade"
        self.setMinimumHeight(112)
        self.setMaximumHeight(130)

    def set_data(self, data: Optional[HistogramData]) -> None:
        self._data = data
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.update()

    def _draw_channel(
        self,
        painter: QPainter,
        rect: QRectF,
        bins: np.ndarray,
        max_val: float,
        fill_color: QColor,
        stroke_color: QColor,
    ) -> None:
        if max_val <= 0:
            return
        w = rect.width()
        h = rect.height()
        x0 = rect.left()
        y_bottom = rect.bottom()

        poly = QPolygonF()
        poly.append(QPointF(x0, y_bottom))
        # Slight smoothing for clean photographic histogram look
        for i in range(256):
            norm = min(1.0, float(bins[i]) / max_val)
            x = x0 + (i / 255.0) * w
            y = y_bottom - norm * (h - 4)
            poly.append(QPointF(x, y))
        poly.append(QPointF(x0 + w, y_bottom))

        painter.setPen(QPen(stroke_color, 1.1))
        painter.setBrush(QBrush(fill_color))
        painter.drawPolygon(poly)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        # Background
        painter.setPen(QPen(QColor("#2c303a"), 1))
        painter.setBrush(QColor("#14161a"))
        painter.drawRoundedRect(rect, 6, 6)

        inner = rect.adjusted(4, 6, -4, -4)
        # Vertical tonal zone guide lines (Blacks, Shadows, Exposure, Highlights, Whites)
        grid_pen = QPen(QColor(255, 255, 255, 18), 1, Qt.PenStyle.DashLine)
        painter.setPen(grid_pen)
        for frac in (0.2, 0.4, 0.6, 0.8):
            gx = inner.left() + inner.width() * frac
            painter.drawLine(QPointF(gx, inner.top()), QPointF(gx, inner.bottom()))

        if self._data is None:
            painter.setPen(QColor("#5d6575"))
            painter.drawText(inner, Qt.AlignmentFlag.AlignCenter, "无直方图数据")
            return

        # Ignore extreme 0 & 255 spikes when computing scale so midtones stay readable
        def robust_max(*arrays: np.ndarray) -> float:
            peak = 0.0
            for arr in arrays:
                mid = arr[2:254]
                m = float(np.percentile(mid, 99.2)) if mid.size else 0.0
                if m <= 0:
                    m = float(np.max(arr)) if arr.size else 0.0
                peak = max(peak, m)
            return max(peak * 1.08, 1.0)

        if self._mode == "luma":
            mv = robust_max(self._data.luma)
            self._draw_channel(
                painter,
                inner,
                self._data.luma,
                mv,
                QColor(220, 226, 238, 130),
                QColor(240, 244, 252, 220),
            )
        elif self._mode == "parade":
            band_h = (inner.height() - 6) / 3.0
            for idx, (arr, fc, sc) in enumerate(
                [
                    (self._data.r, QColor(235, 75, 75, 130), QColor(255, 105, 105, 220)),
                    (self._data.g, QColor(70, 205, 115, 130), QColor(100, 235, 145, 220)),
                    (self._data.b, QColor(75, 145, 255, 130), QColor(115, 175, 255, 220)),
                ]
            ):
                band = QRectF(
                    inner.left(),
                    inner.top() + idx * (band_h + 3),
                    inner.width(),
                    band_h,
                )
                self._draw_channel(painter, band, arr, robust_max(arr), fc, sc)
        else:
            # Combined RGB + subtle luminance outline
            mv = robust_max(self._data.r, self._data.g, self._data.b)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            self._draw_channel(
                painter, inner, self._data.r, mv, QColor(210, 55, 55, 95), QColor(245, 85, 85, 190)
            )
            self._draw_channel(
                painter, inner, self._data.g, mv, QColor(50, 190, 95, 95), QColor(85, 225, 125, 190)
            )
            self._draw_channel(
                painter, inner, self._data.b, mv, QColor(55, 120, 235, 95), QColor(95, 160, 255, 190)
            )
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            self._draw_channel(
                painter,
                inner,
                self._data.luma,
                robust_max(self._data.luma),
                QColor(255, 255, 255, 28),
                QColor(225, 230, 240, 150),
            )

        # Clipping indicator triangles in top corners
        if self._data.shadow_clip_pct >= 0.3:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#3d9eff"))
            painter.drawEllipse(QPointF(rect.left() + 8, rect.top() + 8), 3.5, 3.5)
        if self._data.highlight_clip_pct >= 0.3:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ff4757"))
            painter.drawEllipse(QPointF(rect.right() - 8, rect.top() + 8), 3.5, 3.5)


class HistogramWidget(QWidget):
    """Histogram container with mode switcher and clipping stats."""

    mode_changed = pyqtSignal(str)

    def __init__(self, initial_mode: str = "rgb", parent=None) -> None:
        super().__init__(parent)
        self._mode = initial_mode

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        title = QLabel("直方图")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch()

        self._mode_buttons: dict[str, QPushButton] = {}
        for mode_id, text in (("rgb", "RGB"), ("luma", "亮度"), ("parade", "分色")):
            btn = QPushButton(text)
            btn.setObjectName("ToggleChip")
            btn.setCheckable(True)
            btn.setChecked(mode_id == initial_mode)
            btn.setFixedHeight(22)
            btn.clicked.connect(lambda checked, m=mode_id: self.set_mode(m))
            self._mode_buttons[mode_id] = btn
            header.addWidget(btn)

        layout.addLayout(header)

        self._canvas = _HistogramCanvas(self)
        self._canvas.set_mode(initial_mode)
        layout.addWidget(self._canvas)

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        self._shadow_lbl = QLabel("欠曝: —")
        self._shadow_lbl.setObjectName("MutedLabel")
        self._mean_lbl = QLabel("均值: —")
        self._mean_lbl.setObjectName("MutedLabel")
        self._hi_lbl = QLabel("过曝: —")
        self._hi_lbl.setObjectName("MutedLabel")
        footer.addWidget(self._shadow_lbl)
        footer.addStretch()
        footer.addWidget(self._mean_lbl)
        footer.addStretch()
        footer.addWidget(self._hi_lbl)
        layout.addLayout(footer)

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        for m, btn in self._mode_buttons.items():
            btn.setChecked(m == mode)
        self._canvas.set_mode(mode)
        self.mode_changed.emit(mode)

    def set_data(self, data: Optional[HistogramData]) -> None:
        self._canvas.set_data(data)
        if data is None:
            self._shadow_lbl.setText("欠曝: —")
            self._mean_lbl.setText("均值: —")
            self._hi_lbl.setText("过曝: —")
            return

        sh = data.shadow_clip_pct
        hi = data.highlight_clip_pct
        self._shadow_lbl.setText(f"欠曝 {sh:.1f}%")
        self._shadow_lbl.setStyleSheet(
            "color: #5ca8ff; font-size: 11px;" if sh >= 0.5 else "color: #7d8594; font-size: 11px;"
        )
        self._mean_lbl.setText(f"均亮 {data.mean_luma:.0f}")
        self._mean_lbl.setStyleSheet("color: #8b93a1; font-size: 11px;")
        self._hi_lbl.setText(f"过曝 {hi:.1f}%")
        self._hi_lbl.setStyleSheet(
            "color: #ff6b78; font-size: 11px;" if hi >= 0.5 else "color: #7d8594; font-size: 11px;"
        )
