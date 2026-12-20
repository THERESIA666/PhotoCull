"""Lightroom-style Develop & Masking panel (Basic, Curve, HSL, Masks, Crop, Presets)."""

from __future__ import annotations

import copy
from typing import Dict, List, Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..edit_models import EditParams, HSL_COLORS, LocalAdjustments, MaskLayer, builtin_presets
from .tone_curve_widget import ToneCurveWidget


_MASK_KIND_CN = {
    "linear": "线性渐变",
    "radial": "径向渐变",
    "brush": "画笔",
    "luma_range": "亮度范围",
    "color_range": "颜色范围",
}

_HSL_DOT_COLORS = {
    "red": "#e74c3c",
    "orange": "#f39c12",
    "yellow": "#f1c40f",
    "green": "#2ecc71",
    "aqua": "#1abc9c",
    "blue": "#3498db",
    "purple": "#9b59b6",
    "magenta": "#e84393",
}


class ParamSlider(QWidget):
    """Compact Lightroom-style slider with double-click reset and live/committed signals."""

    live_changed = pyqtSignal(float)
    committed = pyqtSignal(float)

    def __init__(
        self,
        label: str,
        min_val: float,
        max_val: float,
        default_val: float = 0.0,
        decimals: int = 0,
        step_scale: int = 1,
        dot_color: Optional[str] = None,
        suffix: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._min = min_val
        self._max = max_val
        self._default = default_val
        self._decimals = decimals
        self._scale = step_scale
        self._suffix = suffix
        self._updating = False

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 1, 0, 2)
        v.setSpacing(2)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(5)
        if dot_color:
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {dot_color}; font-size: 10px;")
            top.addWidget(dot, 0)
        self._name_lbl = QLabel(label)
        self._name_lbl.setStyleSheet("color: #cfd5e0; font-size: 12px;")
        self._val_lbl = QLabel()
        self._val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._val_lbl.setStyleSheet("color: #9bb8e8; font-family: Consolas, monospace; font-size: 11px;")
        self._val_lbl.setToolTip("双击滑块或名称可归零重置")
        top.addWidget(self._name_lbl, 1)
        top.addWidget(self._val_lbl, 0)
        v.addLayout(top)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(int(round(min_val * step_scale)), int(round(max_val * step_scale)))
        self._slider.setFixedHeight(18)
        self._slider.setStyleSheet(
            """
            QSlider::groove:horizontal {
                height: 4px;
                background: #2b303b;
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #3b7cff;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #e8ecf4;
                border: 1px solid #4f8cff;
                width: 11px;
                height: 11px;
                margin: -4px 0;
                border-radius: 6px;
            }
            QSlider::handle:horizontal:hover {
                background: #ffffff;
            }
            """
        )
        self._slider.valueChanged.connect(self._on_value_changed)
        self._slider.sliderReleased.connect(self._on_released)
        v.addWidget(self._slider)

        self.set_value(default_val)

    def value(self) -> float:
        return self._slider.value() / float(self._scale)

    def set_value(self, val: float) -> None:
        self._updating = True
        try:
            iv = int(round(max(self._min, min(self._max, val)) * self._scale))
            self._slider.setValue(iv)
            self._update_label(iv / float(self._scale))
        finally:
            self._updating = False

    def _update_label(self, v: float) -> None:
        if self._decimals == 0:
            sign = "+" if (v > 0 and self._min < 0) else ""
            self._val_lbl.setText(f"{sign}{int(round(v))}{self._suffix}")
        else:
            sign = "+" if (v > 0 and self._min < 0) else ""
            self._val_lbl.setText(f"{sign}{v:.{self._decimals}f}{self._suffix}")

    def _on_value_changed(self, iv: int) -> None:
        v = iv / float(self._scale)
        self._update_label(v)
        if not self._updating:
            self.live_changed.emit(v)
            if not self._slider.isSliderDown():
                self.committed.emit(v)

    def _on_released(self) -> None:
        self.committed.emit(self.value())

    def mouseDoubleClickEvent(self, event) -> None:
        if abs(self.value() - self._default) > 1e-4:
            self.set_value(self._default)
            self.live_changed.emit(self._default)
            self.committed.emit(self._default)
        event.accept()


class DevelopPanel(QWidget):
    """Complete Lightroom-style Develop & Masking right-side editor."""

    edits_live_changed = pyqtSignal(object)      # EditParams (fast 960px proxy render)
    edits_committed = pyqtSignal(object)         # EditParams (1600px render + save to DB)
    active_mask_changed = pyqtSignal(object)     # Optional[MaskLayer]
    mask_overlay_toggled = pyqtSignal(bool)
    brush_settings_changed = pyqtSignal(float, float, float, bool)  # radius, feather, flow, erase
    eyedropper_toggled = pyqtSignal(bool)
    crop_mode_toggled = pyqtSignal(bool)
    before_after_toggled = pyqtSignal(bool)
    split_compare_toggled = pyqtSignal(bool)
    copy_edits_requested = pyqtSignal()
    copy_edits_selective_requested = pyqtSignal()
    paste_edits_requested = pyqtSignal()
    batch_paste_edits_requested = pyqtSignal()
    export_requested = pyqtSignal()
    save_user_preset_requested = pyqtSignal(str)
    delete_user_preset_requested = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._params = EditParams()
        self._updating = False
        self._hsl_mode = "h"
        self._selected_mask_id: Optional[str] = None
        self._user_presets: Dict[str, EditParams] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        # ---- Sub-tabs: Basic | Curve/HSL | Masks | Crop/Presets ----
        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(
            """
            QTabBar::tab {
                padding: 5px 8px;
                font-size: 12px;
                margin-right: 2px;
            }
            """
        )
        root.addWidget(self._tabs, 1)

        self._build_basic_tab()
        self._build_curve_hsl_tab()
        self._build_masks_tab()
        self._build_crop_presets_tab()
        self._tabs.currentChanged.connect(self._on_subtab_changed)

        # ---- Bottom Action Bar ----
        action_card = QFrame()
        action_card.setObjectName("SectionCard")
        al = QVBoxLayout(action_card)
        al.setContentsMargins(8, 7, 8, 8)
        al.setSpacing(5)

        self._clipboard_lbl = QLabel("参数剪贴板：空（点「复制参数」可套用到其他照片）")
        self._clipboard_lbl.setStyleSheet("color: #7d8696; font-size: 11px;")
        al.addWidget(self._clipboard_lbl)

        row1 = QHBoxLayout()
        row1.setSpacing(4)
        self._btn_before = QPushButton("对比")
        self._btn_before.setObjectName("ToggleChip")
        self._btn_before.setCheckable(True)
        self._btn_before.setToolTip("原图 / 修后效果对比 (\\)")
        self._btn_before.toggled.connect(self.before_after_toggled.emit)

        self._btn_split = QPushButton("分屏")
        self._btn_split.setObjectName("ToggleChip")
        self._btn_split.setCheckable(True)
        self._btn_split.setToolTip("左右拖动分屏对比 (Shift+\\)")
        self._btn_split.toggled.connect(self.split_compare_toggled.emit)

        btn_copy = QPushButton("复制参数")
        btn_copy.setStyleSheet("padding: 4px 5px; min-width: 0px;")
        btn_copy.setToolTip("一键复制当前照片全部调整参数 (Ctrl+Shift+C)")
        btn_copy.clicked.connect(self.copy_edits_requested.emit)

        btn_copy_sel = QPushButton("选复制")
        btn_copy_sel.setStyleSheet("padding: 4px 5px; min-width: 0px;")
        btn_copy_sel.setToolTip("选择性复制部分调整项，例如不含裁剪 (Ctrl+Alt+C)")
        btn_copy_sel.clicked.connect(self.copy_edits_selective_requested.emit)

        self._btn_paste = QPushButton("粘贴参数")
        self._btn_paste.setStyleSheet("padding: 4px 5px; min-width: 0px;")
        self._btn_paste.setToolTip("将已复制的参数粘贴到当前照片 (Ctrl+Shift+V)")
        self._btn_paste.setEnabled(False)
        self._btn_paste.clicked.connect(self.paste_edits_requested.emit)

        row1.addWidget(self._btn_before, 1)
        row1.addWidget(self._btn_split, 1)
        row1.addWidget(btn_copy, 1)
        row1.addWidget(btn_copy_sel, 1)
        row1.addWidget(self._btn_paste, 1)
        al.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(5)
        btn_batch_paste = QPushButton("应用到其他照片...")
        btn_batch_paste.setStyleSheet("padding: 5px 6px; min-width: 0px;")
        btn_batch_paste.setToolTip("勾选多张其他照片和参数类别，一键批量套用 (Ctrl+Alt+V)")
        btn_batch_paste.clicked.connect(self.batch_paste_edits_requested.emit)

        btn_reset_all = QPushButton("重置")
        btn_reset_all.setStyleSheet("padding: 5px 6px; min-width: 0px;")
        btn_reset_all.clicked.connect(self.reset_all_edits)

        btn_export = QPushButton("导出成片...")
        btn_export.setObjectName("PrimaryButton")
        btn_export.setStyleSheet("padding: 5px 8px; min-width: 0px;")
        btn_export.clicked.connect(self.export_requested.emit)

        row2.addWidget(btn_batch_paste, 2)
        row2.addWidget(btn_reset_all, 0)
        row2.addWidget(btn_export, 1)
        al.addLayout(row2)

        root.addWidget(action_card)

    def _make_scroll_page(self) -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        scroll.setWidget(inner)
        return scroll, layout

    # =========================================================================
    # Tab 1: Basic + Detail
    # =========================================================================
    def _build_basic_tab(self) -> None:
        scroll, layout = self._make_scroll_page()
        self._basic_sliders: Dict[str, ParamSlider] = {}

        groups = [
            (
                "白平衡",
                [
                    ("temp", "色温（蓝 ↔ 黄）", -100, 100, 0, 0, 1, ""),
                    ("tint", "色调（绿 ↔ 品红）", -100, 100, 0, 0, 1, ""),
                ],
            ),
            (
                "光影与曝光",
                [
                    ("exposure", "曝光度", -5.0, 5.0, 0.0, 2, 20, " EV"),
                    ("contrast", "对比度", -100, 100, 0, 0, 1, ""),
                    ("highlights", "高光", -100, 100, 0, 0, 1, ""),
                    ("shadows", "阴影", -100, 100, 0, 0, 1, ""),
                    ("whites", "白色色阶", -100, 100, 0, 0, 1, ""),
                    ("blacks", "黑色色阶", -100, 100, 0, 0, 1, ""),
                ],
            ),
            (
                "质感与色彩",
                [
                    ("clarity", "清晰度", -100, 100, 0, 0, 1, ""),
                    ("dehaze", "去雾", -100, 100, 0, 0, 1, ""),
                    ("vibrance", "自然饱和度", -100, 100, 0, 0, 1, ""),
                    ("saturation", "饱和度", -100, 100, 0, 0, 1, ""),
                ],
            ),
            (
                "细节与暗角",
                [
                    ("sharpen", "锐化", 0, 100, 0, 0, 1, ""),
                    ("denoise_luma", "明度降噪", 0, 100, 0, 0, 1, ""),
                    ("denoise_color", "色彩降噪", 0, 100, 0, 0, 1, ""),
                    ("vignette", "暗角", -100, 100, 0, 0, 1, ""),
                    ("grain", "胶片颗粒", 0, 100, 0, 0, 1, ""),
                ],
            ),
        ]

        for title, items in groups:
            card = QFrame()
            card.setObjectName("SectionCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(9, 8, 9, 8)
            cl.setSpacing(4)
            tl = QLabel(title)
            tl.setObjectName("SectionTitle")
            cl.addWidget(tl)
            for attr, label, mn, mx, df, dec, sc, suf in items:
                sl = ParamSlider(label, mn, mx, df, decimals=dec, step_scale=sc, suffix=suf)
                sl.live_changed.connect(lambda val, a=attr: self._on_basic_slider(a, val, True))
                sl.committed.connect(lambda val, a=attr: self._on_basic_slider(a, val, False))
                self._basic_sliders[attr] = sl
                cl.addWidget(sl)
            layout.addWidget(card)

        layout.addStretch()
        self._tabs.addTab(scroll, "基本")

    def _on_basic_slider(self, attr: str, val: float, live: bool) -> None:
        if self._updating:
            return
        setattr(self._params, attr, val)
        if live:
            self.edits_live_changed.emit(self._params)
        else:
            self.edits_committed.emit(self._params)

    # =========================================================================
    # Tab 2: Tone Curve & HSL
    # =========================================================================
    def _build_curve_hsl_tab(self) -> None:
        scroll, layout = self._make_scroll_page()

        # Curve card
        curve_card = QFrame()
        curve_card.setObjectName("SectionCard")
        cl = QVBoxLayout(curve_card)
        cl.setContentsMargins(9, 8, 9, 8)
        cl.setSpacing(6)
        ct = QLabel("色调曲线")
        ct.setObjectName("SectionTitle")
        cl.addWidget(ct)
        self._curve_widget = ToneCurveWidget()
        self._curve_widget.curve_changed.connect(self._on_curve_changed)
        cl.addWidget(self._curve_widget)
        layout.addWidget(curve_card)

        # HSL card
        hsl_card = QFrame()
        hsl_card.setObjectName("SectionCard")
        hl = QVBoxLayout(hsl_card)
        hl.setContentsMargins(9, 8, 9, 8)
        hl.setSpacing(6)

        hh = QHBoxLayout()
        ht = QLabel("HSL 分色调整")
        ht.setObjectName("SectionTitle")
        hh.addWidget(ht)
        hh.addStretch()
        reset_hsl_btn = QPushButton("重置")
        reset_hsl_btn.setFixedHeight(22)
        reset_hsl_btn.setStyleSheet("padding: 2px 7px; min-width: 0px;")
        reset_hsl_btn.clicked.connect(self._reset_hsl)
        hh.addWidget(reset_hsl_btn)
        hl.addLayout(hh)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(4)
        self._hsl_mode_btns: Dict[str, QPushButton] = {}
        for mid, txt in (("h", "色相 H"), ("s", "饱和度 S"), ("l", "明度 L")):
            btn = QPushButton(txt)
            btn.setObjectName("ToggleChip")
            btn.setCheckable(True)
            btn.setChecked(mid == "h")
            btn.clicked.connect(lambda checked, m=mid: self._select_hsl_mode(m))
            self._hsl_mode_btns[mid] = btn
            mode_row.addWidget(btn, 1)
        hl.addLayout(mode_row)

        self._hsl_sliders: Dict[str, ParamSlider] = {}
        for key, cn_name, _ in HSL_COLORS:
            sl = ParamSlider(cn_name, -100, 100, 0, dot_color=_HSL_DOT_COLORS[key])
            sl.live_changed.connect(lambda val, k=key: self._on_hsl_slider(k, val, True))
            sl.committed.connect(lambda val, k=key: self._on_hsl_slider(k, val, False))
            self._hsl_sliders[key] = sl
            hl.addWidget(sl)

        layout.addWidget(hsl_card)
        layout.addStretch()
        self._tabs.addTab(scroll, "曲线/HSL")

    def _on_curve_changed(self, is_live: bool) -> None:
        if self._updating:
            return
        if is_live:
            self.edits_live_changed.emit(self._params)
        else:
            self.edits_committed.emit(self._params)

    def _select_hsl_mode(self, mode: str) -> None:
        self._hsl_mode = mode
        for k, btn in self._hsl_mode_btns.items():
            btn.setChecked(k == mode)
        self._sync_hsl_sliders()

    def _sync_hsl_sliders(self) -> None:
        self._updating = True
        try:
            for key, sl in self._hsl_sliders.items():
                val = self._params.hsl.get(key, {}).get(self._hsl_mode, 0.0)
                sl.set_value(val)
        finally:
            self._updating = False

    def _on_hsl_slider(self, color_key: str, val: float, live: bool) -> None:
        if self._updating:
            return
        self._params.hsl[color_key][self._hsl_mode] = val
        if live:
            self.edits_live_changed.emit(self._params)
        else:
            self.edits_committed.emit(self._params)

    def _reset_hsl(self) -> None:
        for key in self._params.hsl:
            self._params.hsl[key] = {"h": 0.0, "s": 0.0, "l": 0.0}
        self._sync_hsl_sliders()
        self.edits_committed.emit(self._params)

    # =========================================================================
    # Tab 3: Non-AI Masking System
    # =========================================================================
    def _build_masks_tab(self) -> None:
        scroll, layout = self._make_scroll_page()

        # Create mask buttons card
        add_card = QFrame()
        add_card.setObjectName("SectionCard")
        al = QVBoxLayout(add_card)
        al.setContentsMargins(9, 8, 9, 8)
        al.setSpacing(6)
        at = QLabel("添加局部蒙版（非 AI 精准控制）")
        at.setObjectName("SectionTitle")
        al.addWidget(at)

        grid = QGridLayout()
        grid.setSpacing(4)
        mask_btns = [
            ("linear", "+ 线性渐变", "拖动画布渐变线（适合压暗天空/提亮前景）"),
            ("radial", "+ 径向渐变", "可拖拽椭圆形蒙版（适合突出主体/自定义聚光）"),
            ("brush", "+ 画笔涂抹", "直接在画布涂抹或擦除局部区域"),
            ("luma_range", "+ 亮度范围", "按明暗区间精准选区（高光/暗部）"),
            ("color_range", "+ 颜色范围", "吸管取色选定指定色彩区域"),
        ]
        for idx, (kind, txt, tip) in enumerate(mask_btns):
            btn = QPushButton(txt)
            btn.setToolTip(tip)
            btn.setStyleSheet("padding: 5px 4px; min-width: 0px; font-size: 11px;")
            btn.clicked.connect(lambda checked, k=kind: self._create_mask(k))
            grid.addWidget(btn, idx // 2, idx % 2)
        al.addLayout(grid)

        # Mask list + controls
        self._mask_list = QListWidget()
        self._mask_list.setMinimumHeight(86)
        self._mask_list.setMaximumHeight(125)
        self._mask_list.currentRowChanged.connect(self._on_mask_row_selected)
        self._mask_list.itemChanged.connect(self._on_mask_item_checked)
        al.addWidget(self._mask_list)

        m_ctrl = QHBoxLayout()
        m_ctrl.setSpacing(4)
        self._cb_show_overlay = QCheckBox("红膜预览(O)")
        self._cb_show_overlay.toggled.connect(self.mask_overlay_toggled.emit)
        m_ctrl.addWidget(self._cb_show_overlay)
        m_ctrl.addStretch()

        self._btn_mask_invert = QPushButton("反转")
        self._btn_mask_invert.setObjectName("ToggleChip")
        self._btn_mask_invert.setCheckable(True)
        self._btn_mask_invert.clicked.connect(self._on_mask_invert_toggled)
        m_ctrl.addWidget(self._btn_mask_invert)

        btn_mask_del = QPushButton("删除")
        btn_mask_del.setStyleSheet("padding: 4px 6px; min-width: 0px;")
        btn_mask_del.clicked.connect(self._delete_selected_mask)
        m_ctrl.addWidget(btn_mask_del)
        al.addLayout(m_ctrl)

        self._mask_opacity_sl = ParamSlider("蒙版不透明度", 0, 100, 100, suffix="%")
        self._mask_opacity_sl.live_changed.connect(lambda v: self._on_mask_prop("opacity", v / 100.0, True))
        self._mask_opacity_sl.committed.connect(lambda v: self._on_mask_prop("opacity", v / 100.0, False))
        al.addWidget(self._mask_opacity_sl)

        layout.addWidget(add_card)

        # Kind-specific controls card
        self._mask_props_card = QFrame()
        self._mask_props_card.setObjectName("SectionCard")
        mpl = QVBoxLayout(self._mask_props_card)
        mpl.setContentsMargins(9, 8, 9, 8)
        mpl.setSpacing(6)
        self._mask_props_stack = QStackedWidget()
        mpl.addWidget(self._mask_props_stack)

        # Page 0: Empty
        p_empty = QLabel("点击上方按钮添加一个蒙版即可局部调色")
        p_empty.setObjectName("MutedLabel")
        p_empty.setWordWrap(True)
        self._mask_props_stack.addWidget(p_empty)

        # Page 1: Linear Gradient info
        p_lin = QLabel("线性渐变：在左侧画布上直接拖动起点（满效果）和终点（渐隐）圆点即可调整方向与过渡范围。")
        p_lin.setObjectName("MutedLabel")
        p_lin.setWordWrap(True)
        self._mask_props_stack.addWidget(p_lin)

        # Page 2: Radial Gradient controls
        p_rad = QWidget()
        rl = QVBoxLayout(p_rad)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)
        rl_tip = QLabel("径向渐变：在画布上拖动中心圆点移动，拖动边缘手柄缩放椭圆大小。")
        rl_tip.setObjectName("MutedLabel")
        rl_tip.setWordWrap(True)
        rl.addWidget(rl_tip)
        self._rad_feather_sl = ParamSlider("羽化过渡", 5, 100, 50, suffix="%")
        self._rad_feather_sl.live_changed.connect(lambda v: self._on_mask_prop("feather", v / 100.0, True))
        self._rad_feather_sl.committed.connect(lambda v: self._on_mask_prop("feather", v / 100.0, False))
        rl.addWidget(self._rad_feather_sl)
        self._mask_props_stack.addWidget(p_rad)

        # Page 3: Brush controls
        p_brush = QWidget()
        bl = QVBoxLayout(p_brush)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(5)
        b_row = QHBoxLayout()
        b_row.setSpacing(4)
        self._btn_brush_paint = QPushButton("画笔涂抹")
        self._btn_brush_paint.setObjectName("ToggleChip")
        self._btn_brush_paint.setCheckable(True)
        self._btn_brush_paint.setChecked(True)
        self._btn_brush_erase = QPushButton("橡皮擦")
        self._btn_brush_erase.setObjectName("ToggleChip")
        self._btn_brush_erase.setCheckable(True)
        self._btn_brush_paint.clicked.connect(lambda: self._set_brush_erase(False))
        self._btn_brush_erase.clicked.connect(lambda: self._set_brush_erase(True))
        b_undo = QPushButton("撤一笔")
        b_undo.setStyleSheet("padding: 4px 5px; min-width: 0px;")
        b_undo.clicked.connect(self._undo_brush_stroke)
        b_clear = QPushButton("清空")
        b_clear.setStyleSheet("padding: 4px 5px; min-width: 0px;")
        b_clear.clicked.connect(self._clear_brush_strokes)
        b_row.addWidget(self._btn_brush_paint, 1)
        b_row.addWidget(self._btn_brush_erase, 1)
        b_row.addWidget(b_undo, 0)
        b_row.addWidget(b_clear, 0)
        bl.addLayout(b_row)

        self._brush_size_sl = ParamSlider("画笔大小", 1, 25, 5, suffix="%")
        self._brush_feather_sl = ParamSlider("画笔羽化", 0, 100, 55, suffix="%")
        self._brush_flow_sl = ParamSlider("画笔流量", 10, 100, 75, suffix="%")
        for sl in (self._brush_size_sl, self._brush_feather_sl, self._brush_flow_sl):
            sl.live_changed.connect(lambda _: self._emit_brush_settings())
            bl.addWidget(sl)
        self._mask_props_stack.addWidget(p_brush)

        # Page 4: Luminance Range controls
        p_luma = QWidget()
        ll = QVBoxLayout(p_luma)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(4)
        l_presets = QHBoxLayout()
        l_presets.setSpacing(4)
        for txt, lo, hi in (("暗部", 0, 35), ("中间调", 30, 72), ("高光", 62, 100)):
            b = QPushButton(txt)
            b.setStyleSheet("padding: 3px 5px; min-width: 0px; font-size: 11px;")
            b.clicked.connect(lambda checked, a=lo, z=hi: self._set_luma_preset(a, z))
            l_presets.addWidget(b, 1)
        ll.addLayout(l_presets)

        self._luma_min_sl = ParamSlider("最小亮度", 0, 100, 60)
        self._luma_max_sl = ParamSlider("最大亮度", 0, 100, 100)
        self._luma_feather_sl = ParamSlider("羽化平滑", 1, 50, 15)
        self._luma_min_sl.live_changed.connect(lambda v: self._on_mask_prop("luma_min", v, True))
        self._luma_min_sl.committed.connect(lambda v: self._on_mask_prop("luma_min", v, False))
        self._luma_max_sl.live_changed.connect(lambda v: self._on_mask_prop("luma_max", v, True))
        self._luma_max_sl.committed.connect(lambda v: self._on_mask_prop("luma_max", v, False))
        self._luma_feather_sl.live_changed.connect(lambda v: self._on_mask_prop("luma_feather", v, True))
        self._luma_feather_sl.committed.connect(lambda v: self._on_mask_prop("luma_feather", v, False))
        ll.addWidget(self._luma_min_sl)
        ll.addWidget(self._luma_max_sl)
        ll.addWidget(self._luma_feather_sl)
        self._mask_props_stack.addWidget(p_luma)

        # Page 5: Color Range controls
        p_col = QWidget()
        col_l = QVBoxLayout(p_col)
        col_l.setContentsMargins(0, 0, 0, 0)
        col_l.setSpacing(5)
        cr = QHBoxLayout()
        self._btn_eyedropper = QPushButton("吸管取色（点画布）")
        self._btn_eyedropper.setObjectName("ToggleChip")
        self._btn_eyedropper.setCheckable(True)
        self._btn_eyedropper.toggled.connect(self.eyedropper_toggled.emit)
        self._color_swatch = QLabel()
        self._color_swatch.setFixedSize(26, 24)
        self._color_swatch.setStyleSheet("border: 1px solid #666; border-radius: 4px; background: #3380d9;")
        cr.addWidget(self._btn_eyedropper, 1)
        cr.addWidget(self._color_swatch, 0)
        col_l.addLayout(cr)

        self._col_tol_sl = ParamSlider("颜色容差", 5, 100, 28)
        self._col_feather_sl = ParamSlider("过渡羽化", 1, 50, 18)
        self._col_tol_sl.live_changed.connect(lambda v: self._on_mask_prop("color_tolerance", v, True))
        self._col_tol_sl.committed.connect(lambda v: self._on_mask_prop("color_tolerance", v, False))
        self._col_feather_sl.live_changed.connect(lambda v: self._on_mask_prop("color_feather", v, True))
        self._col_feather_sl.committed.connect(lambda v: self._on_mask_prop("color_feather", v, False))
        col_l.addWidget(self._col_tol_sl)
        col_l.addWidget(self._col_feather_sl)
        self._mask_props_stack.addWidget(p_col)

        layout.addWidget(self._mask_props_card)

        # Local Adjustment Sliders Card
        self._local_adj_card = QFrame()
        self._local_adj_card.setObjectName("SectionCard")
        lac = QVBoxLayout(self._local_adj_card)
        lac.setContentsMargins(9, 8, 9, 8)
        lac.setSpacing(4)

        lah = QHBoxLayout()
        lat = QLabel("局部调整（仅作用于选中蒙版）")
        lat.setObjectName("SectionTitle")
        lah.addWidget(lat)
        lah.addStretch()
        btn_rst_m = QPushButton("归零")
        btn_rst_m.setFixedHeight(22)
        btn_rst_m.setStyleSheet("padding: 2px 6px; min-width: 0px;")
        btn_rst_m.clicked.connect(self._reset_selected_mask_adjust)
        lah.addWidget(btn_rst_m)
        lac.addLayout(lah)

        self._local_sliders: Dict[str, ParamSlider] = {}
        local_defs = [
            ("exposure", "局部曝光", -4.0, 4.0, 0.0, 2, 20, " EV"),
            ("contrast", "局部对比度", -100, 100, 0, 0, 1, ""),
            ("highlights", "局部高光", -100, 100, 0, 0, 1, ""),
            ("shadows", "局部阴影", -100, 100, 0, 0, 1, ""),
            ("whites", "白色色阶", -100, 100, 0, 0, 1, ""),
            ("blacks", "黑色色阶", -100, 100, 0, 0, 1, ""),
            ("temp", "局部色温", -100, 100, 0, 0, 1, ""),
            ("tint", "局部色调", -100, 100, 0, 0, 1, ""),
            ("saturation", "局部饱和度", -100, 100, 0, 0, 1, ""),
            ("clarity", "局部清晰度", -100, 100, 0, 0, 1, ""),
            ("dehaze", "局部去雾", -100, 100, 0, 0, 1, ""),
            ("sharpen", "局部锐化", 0, 100, 0, 0, 1, ""),
        ]
        for attr, lbl, mn, mx, df, dec, sc, suf in local_defs:
            sl = ParamSlider(lbl, mn, mx, df, decimals=dec, step_scale=sc, suffix=suf)
            sl.live_changed.connect(lambda val, a=attr: self._on_local_slider(a, val, True))
            sl.committed.connect(lambda val, a=attr: self._on_local_slider(a, val, False))
            self._local_sliders[attr] = sl
            lac.addWidget(sl)

        self._local_adj_card.setEnabled(False)
        layout.addWidget(self._local_adj_card)
        layout.addStretch()
        self._tabs.addTab(scroll, "蒙版")

    # =========================================================================
    # Tab 4: Crop & Presets
    # =========================================================================
    def _build_crop_presets_tab(self) -> None:
        scroll, layout = self._make_scroll_page()

        # Crop card
        crop_card = QFrame()
        crop_card.setObjectName("SectionCard")
        cl = QVBoxLayout(crop_card)
        cl.setContentsMargins(9, 8, 9, 8)
        cl.setSpacing(6)

        ch = QHBoxLayout()
        ct = QLabel("裁剪与水平拉直")
        ct.setObjectName("SectionTitle")
        ch.addWidget(ct)
        ch.addStretch()
        btn_rst_crop = QPushButton("重置")
        btn_rst_crop.setFixedHeight(22)
        btn_rst_crop.setStyleSheet("padding: 2px 6px; min-width: 0px;")
        btn_rst_crop.clicked.connect(self._reset_crop)
        ch.addWidget(btn_rst_crop)
        cl.addLayout(ch)

        self._btn_crop_edit = QPushButton("开启画布裁剪框（拖动边角）")
        self._btn_crop_edit.setObjectName("ToggleChip")
        self._btn_crop_edit.setCheckable(True)
        self._btn_crop_edit.toggled.connect(self._on_crop_edit_toggled)
        cl.addWidget(self._btn_crop_edit)

        aspect_grid = QGridLayout()
        aspect_grid.setSpacing(4)
        self._aspect_btns: Dict[str, QPushButton] = {}
        aspects = [
            ("free", "自由"),
            ("original", "原图"),
            ("3:2", "3:2"),
            ("4:3", "4:3"),
            ("16:9", "16:9"),
            ("1:1", "1:1"),
            ("4:5", "4:5"),
        ]
        for idx, (aid, txt) in enumerate(aspects):
            b = QPushButton(txt)
            b.setObjectName("ToggleChip")
            b.setCheckable(True)
            b.setChecked(aid == "free")
            b.clicked.connect(lambda checked, a=aid: self._select_aspect(a))
            self._aspect_btns[aid] = b
            aspect_grid.addWidget(b, idx // 4, idx % 4)
        cl.addLayout(aspect_grid)

        self._angle_sl = ParamSlider("角度拉直", -45.0, 45.0, 0.0, decimals=1, step_scale=10, suffix="°")
        self._angle_sl.live_changed.connect(lambda v: self._on_crop_prop("angle", v, True))
        self._angle_sl.committed.connect(lambda v: self._on_crop_prop("angle", v, False))
        cl.addWidget(self._angle_sl)

        geo_row = QHBoxLayout()
        geo_row.setSpacing(4)
        b_rot_l = QPushButton("↺ 90°")
        b_rot_r = QPushButton("↻ 90°")
        b_flip_h = QPushButton("水平翻转")
        b_flip_v = QPushButton("垂直翻转")
        for b in (b_rot_l, b_rot_r, b_flip_h, b_flip_v):
            b.setStyleSheet("padding: 4px 4px; min-width: 0px; font-size: 11px;")
        b_rot_l.clicked.connect(lambda: self._rotate_crop(-90))
        b_rot_r.clicked.connect(lambda: self._rotate_crop(90))
        b_flip_h.clicked.connect(lambda: self._flip_crop(True))
        b_flip_v.clicked.connect(lambda: self._flip_crop(False))
        geo_row.addWidget(b_rot_l)
        geo_row.addWidget(b_rot_r)
        geo_row.addWidget(b_flip_h)
        geo_row.addWidget(b_flip_v)
        cl.addLayout(geo_row)

        layout.addWidget(crop_card)

        # Presets card
        pre_card = QFrame()
        pre_card.setObjectName("SectionCard")
        pl = QVBoxLayout(pre_card)
        pl.setContentsMargins(9, 8, 9, 8)
        pl.setSpacing(6)

        ph = QHBoxLayout()
        pt = QLabel("调色预设")
        pt.setObjectName("SectionTitle")
        ph.addWidget(pt)
        ph.addStretch()
        btn_save_pre = QPushButton("+ 存为预设")
        btn_save_pre.setFixedHeight(22)
        btn_save_pre.setStyleSheet("padding: 2px 7px; min-width: 0px;")
        btn_save_pre.clicked.connect(self._on_save_preset_clicked)
        btn_del_pre = QPushButton("删除")
        btn_del_pre.setFixedHeight(22)
        btn_del_pre.setStyleSheet("padding: 2px 6px; min-width: 0px;")
        btn_del_pre.clicked.connect(self._on_delete_preset_clicked)
        ph.addWidget(btn_save_pre)
        ph.addWidget(btn_del_pre)
        pl.addLayout(ph)

        self._preset_list = QListWidget()
        self._preset_list.setMinimumHeight(150)
        self._preset_list.itemClicked.connect(self._on_preset_clicked)
        pl.addWidget(self._preset_list)

        layout.addWidget(pre_card)
        layout.addStretch()
        self._tabs.addTab(scroll, "裁剪/预设")

        self.set_user_presets({})

    # =========================================================================
    # Public Sync API
    # =========================================================================
    def set_edit_params(self, params: EditParams) -> None:
        """Bind a photo's EditParams to all sliders, curves, HSL, crop, and masks."""
        self._params = params
        self._updating = True
        try:
            for attr, sl in self._basic_sliders.items():
                sl.set_value(float(getattr(params, attr, 0.0)))

            self._curve_widget.set_curves(params.curves)
            self._sync_hsl_sliders()

            # Crop controls
            self._angle_sl.set_value(params.crop.angle)
            for aid, b in self._aspect_btns.items():
                b.setChecked(aid == params.crop.aspect_mode)

            # Masks list
            self._rebuild_mask_list(select_id=self._selected_mask_id)
        finally:
            self._updating = False

        self._emit_active_mask()

    def get_selected_mask(self) -> Optional[MaskLayer]:
        if not self._selected_mask_id:
            return None
        for m in self._params.masks:
            if m.id == self._selected_mask_id:
                return m
        return None

    def set_clipboard_status(self, source_name: Optional[str], cat_count: int = 0) -> None:
        if source_name:
            self._clipboard_lbl.setText(f"已复制参数：{source_name}（{cat_count} 项）")
            self._clipboard_lbl.setStyleSheet("color: #7df5c7; font-size: 11px; font-weight: 600;")
            self._btn_paste.setEnabled(True)
        else:
            self._clipboard_lbl.setText("参数剪贴板：空（点「复制参数」可套用到其他照片）")
            self._clipboard_lbl.setStyleSheet("color: #7d8696; font-size: 11px;")
            self._btn_paste.setEnabled(False)

    def set_compare_states(self, before_after: bool, split: bool) -> None:
        self._btn_before.blockSignals(True)
        self._btn_split.blockSignals(True)
        self._btn_before.setChecked(before_after)
        self._btn_split.setChecked(split)
        self._btn_before.blockSignals(False)
        self._btn_split.blockSignals(False)

    def set_mask_overlay_checked(self, checked: bool) -> None:
        self._cb_show_overlay.blockSignals(True)
        self._cb_show_overlay.setChecked(checked)
        self._cb_show_overlay.blockSignals(False)

    def set_picked_color(self, r: float, g: float, b: float) -> None:
        m = self.get_selected_mask()
        if m is None or m.kind != "color_range":
            return
        m.color_r = r
        m.color_g = g
        m.color_b = b
        self._update_color_swatch(r, g, b)
        self._btn_eyedropper.setChecked(False)
        self.edits_committed.emit(self._params)

    def set_user_presets(self, user_presets: Dict[str, EditParams]) -> None:
        self._user_presets = dict(user_presets)
        self._preset_list.clear()
        for name in builtin_presets().keys():
            it = QListWidgetItem(f"[内置]  {name}")
            it.setData(Qt.ItemDataRole.UserRole, ("builtin", name))
            self._preset_list.addItem(it)
        for name in self._user_presets.keys():
            it = QListWidgetItem(f"[我的]  {name}")
            it.setData(Qt.ItemDataRole.UserRole, ("user", name))
            self._preset_list.addItem(it)

    def reset_all_edits(self) -> None:
        fresh = EditParams()
        self._selected_mask_id = None
        self.set_edit_params(fresh)
        self.edits_committed.emit(self._params)

    # =========================================================================
    # Mask Logic
    # =========================================================================
    def _create_mask(self, kind: str) -> None:
        idx = len(self._params.masks) + 1
        layer = MaskLayer(
            name=f"{_MASK_KIND_CN.get(kind, '蒙版')} {idx}",
            kind=kind,
        )
        # Sensible starter adjustment so user immediately sees effect if desired? Keep 0 EV,
        # and auto-enable red mask overlay briefly or let user see handles right away!
        self._params.masks.append(layer)
        self._selected_mask_id = layer.id
        self._rebuild_mask_list(select_id=layer.id)
        self._emit_active_mask()
        if kind == "brush":
            self._emit_brush_settings()
        elif kind == "color_range":
            self._btn_eyedropper.setChecked(True)
        self.edits_committed.emit(self._params)

    def _rebuild_mask_list(self, select_id: Optional[str] = None) -> None:
        self._mask_list.blockSignals(True)
        try:
            self._mask_list.clear()
            target_row = -1
            for row, m in enumerate(self._params.masks):
                tag = _MASK_KIND_CN.get(m.kind, m.kind)
                inv = " [反]" if m.inverted else ""
                item = QListWidgetItem(f"{m.name} ({tag}){inv}")
                item.setData(Qt.ItemDataRole.UserRole, m.id)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if m.enabled else Qt.CheckState.Unchecked)
                self._mask_list.addItem(item)
                if m.id == select_id:
                    target_row = row

            if target_row < 0 and self._params.masks:
                target_row = len(self._params.masks) - 1
                self._selected_mask_id = self._params.masks[target_row].id
            elif not self._params.masks:
                self._selected_mask_id = None

            if target_row >= 0:
                self._mask_list.setCurrentRow(target_row)
        finally:
            self._mask_list.blockSignals(False)

        self._sync_selected_mask_controls()

    def _on_mask_row_selected(self, row: int) -> None:
        if 0 <= row < len(self._params.masks):
            self._selected_mask_id = self._params.masks[row].id
        else:
            self._selected_mask_id = None
        self._sync_selected_mask_controls()
        self._emit_active_mask()

    def _on_mask_item_checked(self, item: QListWidgetItem) -> None:
        mid = item.data(Qt.ItemDataRole.UserRole)
        for m in self._params.masks:
            if m.id == mid:
                m.enabled = item.checkState() == Qt.CheckState.Checked
                self.edits_committed.emit(self._params)
                break

    def _sync_selected_mask_controls(self) -> None:
        m = self.get_selected_mask()
        self._updating = True
        try:
            if m is None:
                self._mask_props_stack.setCurrentIndex(0)
                self._local_adj_card.setEnabled(False)
                self._btn_mask_invert.setChecked(False)
                self._mask_opacity_sl.set_value(100)
                self._btn_eyedropper.setChecked(False)
                return

            self._local_adj_card.setEnabled(True)
            self._btn_mask_invert.setChecked(m.inverted)
            self._mask_opacity_sl.set_value(m.opacity * 100.0)

            page_map = {"linear": 1, "radial": 2, "brush": 3, "luma_range": 4, "color_range": 5}
            self._mask_props_stack.setCurrentIndex(page_map.get(m.kind, 0))

            if m.kind == "radial":
                self._rad_feather_sl.set_value(m.feather * 100.0)
            elif m.kind == "luma_range":
                self._luma_min_sl.set_value(m.luma_min)
                self._luma_max_sl.set_value(m.luma_max)
                self._luma_feather_sl.set_value(m.luma_feather)
            elif m.kind == "color_range":
                self._update_color_swatch(m.color_r, m.color_g, m.color_b)
                self._col_tol_sl.set_value(m.color_tolerance)
                self._col_feather_sl.set_value(m.color_feather)

            if m.kind != "color_range":
                self._btn_eyedropper.setChecked(False)

            for attr, sl in self._local_sliders.items():
                sl.set_value(float(getattr(m.adjust, attr, 0.0)))
        finally:
            self._updating = False

    def _update_color_swatch(self, r: float, g: float, b: float) -> None:
        c = QColor(int(r * 255), int(g * 255), int(b * 255))
        self._color_swatch.setStyleSheet(
            f"border: 1px solid #999; border-radius: 4px; background: {c.name()};"
        )

    def _on_mask_invert_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        m = self.get_selected_mask()
        if m is None:
            return
        m.inverted = checked
        self._rebuild_mask_list(select_id=m.id)
        self.edits_committed.emit(self._params)

    def _delete_selected_mask(self) -> None:
        m = self.get_selected_mask()
        if m is None:
            return
        self._params.masks = [x for x in self._params.masks if x.id != m.id]
        self._selected_mask_id = None
        self._rebuild_mask_list()
        self._emit_active_mask()
        self.edits_committed.emit(self._params)

    def _on_mask_prop(self, attr: str, val: float, live: bool) -> None:
        if self._updating:
            return
        m = self.get_selected_mask()
        if m is None:
            return
        setattr(m, attr, val)
        if live:
            self.edits_live_changed.emit(self._params)
        else:
            self.edits_committed.emit(self._params)

    def _on_local_slider(self, attr: str, val: float, live: bool) -> None:
        if self._updating:
            return
        m = self.get_selected_mask()
        if m is None:
            return
        setattr(m.adjust, attr, val)
        if live:
            self.edits_live_changed.emit(self._params)
        else:
            self.edits_committed.emit(self._params)

    def _reset_selected_mask_adjust(self) -> None:
        m = self.get_selected_mask()
        if m is None:
            return
        m.adjust = LocalAdjustments()
        self._sync_selected_mask_controls()
        self.edits_committed.emit(self._params)

    def _set_brush_erase(self, erase: bool) -> None:
        self._btn_brush_paint.setChecked(not erase)
        self._btn_brush_erase.setChecked(erase)
        self._emit_brush_settings()

    def _emit_brush_settings(self) -> None:
        self.brush_settings_changed.emit(
            self._brush_size_sl.value() / 100.0,
            self._brush_feather_sl.value() / 100.0,
            self._brush_flow_sl.value() / 100.0,
            self._btn_brush_erase.isChecked(),
        )

    def _undo_brush_stroke(self) -> None:
        m = self.get_selected_mask()
        if m and m.kind == "brush" and m.strokes:
            m.strokes.pop()
            self.edits_committed.emit(self._params)

    def _clear_brush_strokes(self) -> None:
        m = self.get_selected_mask()
        if m and m.kind == "brush" and m.strokes:
            m.strokes.clear()
            self.edits_committed.emit(self._params)

    def _set_luma_preset(self, lo: float, hi: float) -> None:
        m = self.get_selected_mask()
        if m is None or m.kind != "luma_range":
            return
        m.luma_min = lo
        m.luma_max = hi
        self._sync_selected_mask_controls()
        self.edits_committed.emit(self._params)

    def _emit_active_mask(self) -> None:
        # Only activate interactive mask handles when on Masks sub-tab (index 2)
        if self._tabs.currentIndex() == 2:
            self.active_mask_changed.emit(self.get_selected_mask())
        else:
            self.active_mask_changed.emit(None)

    def _on_subtab_changed(self, idx: int) -> None:
        self._emit_active_mask()
        if idx != 2 and self._btn_eyedropper.isChecked():
            self._btn_eyedropper.setChecked(False)
        if idx != 3 and self._btn_crop_edit.isChecked():
            self._btn_crop_edit.setChecked(False)

    # =========================================================================
    # Crop & Presets Logic
    # =========================================================================
    def _on_crop_edit_toggled(self, checked: bool) -> None:
        self.crop_mode_toggled.emit(checked)

    def _select_aspect(self, aspect_id: str) -> None:
        self._params.crop.aspect_mode = aspect_id
        for k, b in self._aspect_btns.items():
            b.setChecked(k == aspect_id)
        if self._btn_crop_edit.isChecked():
            self.crop_mode_toggled.emit(True)

    def _on_crop_prop(self, attr: str, val: float, live: bool) -> None:
        if self._updating:
            return
        setattr(self._params.crop, attr, val)
        if live:
            self.edits_live_changed.emit(self._params)
        else:
            self.edits_committed.emit(self._params)

    def _rotate_crop(self, delta: int) -> None:
        self._params.crop.rotate90 = (self._params.crop.rotate90 + delta) % 360
        self.edits_committed.emit(self._params)

    def _flip_crop(self, horiz: bool) -> None:
        if horiz:
            self._params.crop.flip_h = not self._params.crop.flip_h
        else:
            self._params.crop.flip_v = not self._params.crop.flip_v
        self.edits_committed.emit(self._params)

    def _reset_crop(self) -> None:
        self._params.crop.enabled = False
        self._params.crop.left = 0.0
        self._params.crop.top = 0.0
        self._params.crop.right = 1.0
        self._params.crop.bottom = 1.0
        self._params.crop.angle = 0.0
        self._params.crop.rotate90 = 0
        self._params.crop.flip_h = False
        self._params.crop.flip_v = False
        self._params.crop.aspect_mode = "free"
        self.set_edit_params(self._params)
        self.edits_committed.emit(self._params)

    def _on_preset_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        source, name = data
        if source == "builtin":
            preset = builtin_presets().get(name)
        else:
            preset = self._user_presets.get(name)
        if preset is None:
            return
        # Apply preset while preserving existing crop & local masks
        new_ep = preset.clone()
        new_ep.crop = copy.deepcopy(self._params.crop)
        new_ep.masks = copy.deepcopy(self._params.masks)
        self.set_edit_params(new_ep)
        self.edits_committed.emit(self._params)

    def _on_save_preset_clicked(self) -> None:
        name, ok = QInputDialog.getText(self, "保存自定义预设", "输入预设名称：")
        if ok and name.strip():
            self.save_user_preset_requested.emit(name.strip())

    def _on_delete_preset_clicked(self) -> None:
        it = self._preset_list.currentItem()
        if it is None:
            return
        data = it.data(Qt.ItemDataRole.UserRole)
        if data and data[0] == "user":
            self.delete_user_preset_requested.emit(data[1])
