"""Right sidebar: Pinned live Histogram + mode switcher between [Info & Culling] and [Develop & Masks]."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import AppConfig
from ..image_engine import HistogramData
from ..models import ExifInfo, PhotoItem
from .develop_panel import DevelopPanel
from .histogram_widget import HistogramWidget


class ExifPanel(QFrame):
    """Unified right sidebar with pinned Histogram, Info/Culling view, and Lightroom-style Develop/Masking view."""

    rating_clicked = pyqtSignal(int)
    favorite_clicked = pyqtSignal()
    slot_triggered = pyqtSignal(str, str)       # slot_id, action ("copy" or "move")
    open_settings_slots_requested = pyqtSignal()
    histogram_mode_changed = pyqtSignal(str)
    panel_mode_changed = pyqtSignal(str)        # "info" or "develop"

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SidebarPanel")
        self.setMinimumWidth(325)
        self.setMaximumWidth(410)
        self._config = config
        self._panel_mode = "info"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(8)

        # ---- Top Mode Switcher: Info/Culling vs Develop/Masks ----
        mode_row = QHBoxLayout()
        mode_row.setSpacing(5)
        self._btn_mode_info = QPushButton("信息与分拣")
        self._btn_mode_info.setObjectName("ToggleChip")
        self._btn_mode_info.setCheckable(True)
        self._btn_mode_info.setChecked(True)
        self._btn_mode_info.setFixedHeight(30)
        self._btn_mode_info.clicked.connect(lambda: self.set_panel_mode("info"))

        self._btn_mode_dev = QPushButton("调色与蒙版 (E)")
        self._btn_mode_dev.setObjectName("ToggleChip")
        self._btn_mode_dev.setCheckable(True)
        self._btn_mode_dev.setFixedHeight(30)
        self._btn_mode_dev.clicked.connect(lambda: self.set_panel_mode("develop"))

        mode_row.addWidget(self._btn_mode_info, 1)
        mode_row.addWidget(self._btn_mode_dev, 1)
        outer.addLayout(mode_row)

        # ---- Pinned Live Histogram Card (always visible in both modes!) ----
        hist_card = QFrame()
        hist_card.setObjectName("SectionCard")
        hl = QVBoxLayout(hist_card)
        hl.setContentsMargins(9, 8, 9, 8)
        self.histogram = HistogramWidget(initial_mode=config.histogram_mode, parent=hist_card)
        self.histogram.mode_changed.connect(self.histogram_mode_changed.emit)
        hl.addWidget(self.histogram)
        outer.addWidget(hist_card)

        # ---- Mode Stack ----
        self._stack = QStackedWidget()
        outer.addWidget(self._stack, 1)

        # Page 0: Info & Quick Culling
        info_scroll = QScrollArea(self)
        info_scroll.setWidgetResizable(True)
        info_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        info_scroll.setFrameShape(QFrame.Shape.NoFrame)
        info_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        info_scroll.setWidget(container)

        # Exposure Hero Pills + Rating/Fav Card
        exp_card = QFrame()
        exp_card.setObjectName("SectionCard")
        el = QVBoxLayout(exp_card)
        el.setContentsMargins(10, 9, 10, 9)
        el.setSpacing(8)

        etitle = QLabel("曝光参数")
        etitle.setObjectName("SectionTitle")
        el.addWidget(etitle)

        pills_grid = QGridLayout()
        pills_grid.setSpacing(6)
        pills_grid.setColumnStretch(0, 1)
        pills_grid.setColumnStretch(1, 1)
        self._pill_aperture = self._make_pill("光圈", "—")
        self._pill_shutter = self._make_pill("快门", "—")
        self._pill_iso = self._make_pill("ISO", "—")
        self._pill_ev = self._make_pill("曝光补偿", "—")
        pills_grid.addWidget(self._pill_aperture[0], 0, 0)
        pills_grid.addWidget(self._pill_shutter[0], 0, 1)
        pills_grid.addWidget(self._pill_iso[0], 1, 0)
        pills_grid.addWidget(self._pill_ev[0], 1, 1)
        el.addLayout(pills_grid)

        rf_title = QLabel("快速打分与收藏")
        rf_title.setObjectName("SectionTitle")
        el.addWidget(rf_title)

        star_row = QHBoxLayout()
        star_row.setSpacing(4)
        self._clear_star_btn = QPushButton("0")
        self._clear_star_btn.setObjectName("StarButton")
        self._clear_star_btn.setToolTip("清除评分")
        self._clear_star_btn.setFixedWidth(28)
        self._clear_star_btn.clicked.connect(lambda: self.rating_clicked.emit(0))
        star_row.addWidget(self._clear_star_btn)

        self._star_btns: List[QPushButton] = []
        for s in range(1, 6):
            btn = QPushButton("★")
            btn.setObjectName("StarButton")
            btn.setToolTip(f"评为 {s} 星")
            btn.clicked.connect(lambda checked, val=s: self.rating_clicked.emit(val))
            self._star_btns.append(btn)
            star_row.addWidget(btn, 1)
        el.addLayout(star_row)

        self._fav_btn = QPushButton("♥  收藏此照片")
        self._fav_btn.setObjectName("FavButton")
        self._fav_btn.clicked.connect(self.favorite_clicked.emit)
        el.addWidget(self._fav_btn)

        layout.addWidget(exp_card)

        # Quick Copy/Move Target Folders Card
        slots_card = QFrame()
        slots_card.setObjectName("SectionCard")
        self._slots_layout = QVBoxLayout(slots_card)
        self._slots_layout.setContentsMargins(10, 9, 10, 9)
        self._slots_layout.setSpacing(6)

        sh = QHBoxLayout()
        stitle = QLabel("快捷分拣文件夹")
        stitle.setObjectName("SectionTitle")
        sh.addWidget(stitle)
        sh.addStretch()
        cfg_btn = QPushButton("配置")
        cfg_btn.setFixedHeight(22)
        cfg_btn.clicked.connect(self.open_settings_slots_requested.emit)
        sh.addWidget(cfg_btn)
        self._slots_layout.addLayout(sh)

        self._slots_container = QVBoxLayout()
        self._slots_container.setSpacing(5)
        self._slots_layout.addLayout(self._slots_container)
        layout.addWidget(slots_card)

        # Detailed EXIF Metadata Card
        meta_card = QFrame()
        meta_card.setObjectName("SectionCard")
        ml = QVBoxLayout(meta_card)
        ml.setContentsMargins(10, 9, 10, 9)
        ml.setSpacing(6)

        mtitle = QLabel("详细拍摄信息")
        mtitle.setObjectName("SectionTitle")
        ml.addWidget(mtitle)

        self._meta_fields: Dict[str, QLabel] = {}
        meta_grid = QGridLayout()
        meta_grid.setHorizontalSpacing(8)
        meta_grid.setVerticalSpacing(5)
        rows = [
            ("filename", "文件名"),
            ("format", "格式"),
            ("camera", "相机"),
            ("lens", "镜头"),
            ("focal", "焦距"),
            ("program", "曝光模式"),
            ("metering", "测光模式"),
            ("wb", "白平衡"),
            ("flash", "闪光灯"),
            ("date", "拍摄时间"),
            ("resolution", "分辨率"),
            ("size", "文件大小"),
            ("folder", "所在文件夹"),
        ]
        for r_idx, (key, label_txt) in enumerate(rows):
            k_lbl = QLabel(label_txt)
            k_lbl.setObjectName("MutedLabel")
            k_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            v_lbl = QLabel("—")
            v_lbl.setWordWrap(True)
            v_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            v_lbl.setMinimumWidth(0)
            v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v_lbl.setStyleSheet("color: #dfe4ee; font-size: 12px;")
            meta_grid.addWidget(k_lbl, r_idx, 0)
            meta_grid.addWidget(v_lbl, r_idx, 1)
            self._meta_fields[key] = v_lbl
        meta_grid.setColumnStretch(0, 0)
        meta_grid.setColumnStretch(1, 1)
        ml.addLayout(meta_grid)

        layout.addWidget(meta_card)
        layout.addStretch()

        self._stack.addWidget(info_scroll)

        # Page 1: Lightroom-style Develop & Masking Panel
        self.develop_panel = DevelopPanel(self)
        self._stack.addWidget(self.develop_panel)

        self.rebuild_slots(config)

    def panel_mode(self) -> str:
        return self._panel_mode

    def set_panel_mode(self, mode: str) -> None:
        if mode not in ("info", "develop"):
            return
        self._panel_mode = mode
        is_dev = mode == "develop"
        self._btn_mode_info.setChecked(not is_dev)
        self._btn_mode_dev.setChecked(is_dev)
        self._stack.setCurrentIndex(1 if is_dev else 0)
        self.panel_mode_changed.emit(mode)

    def _make_pill(self, caption: str, value: str) -> tuple[QFrame, QLabel]:
        frame = QFrame()
        frame.setStyleSheet(
            "QFrame { background-color: #191c22; border: 1px solid #2e333e; border-radius: 6px; }"
        )
        v = QVBoxLayout(frame)
        v.setContentsMargins(8, 5, 8, 6)
        v.setSpacing(1)
        cap = QLabel(caption)
        cap.setStyleSheet("color: #7c8596; font-size: 10px; border: none;")
        val = QLabel(value)
        val.setStyleSheet("color: #f3f6fb; font-size: 13px; font-weight: 700; font-family: Consolas, monospace; border: none;")
        v.addWidget(cap)
        v.addWidget(val)
        return frame, val

    def rebuild_slots(self, config: AppConfig) -> None:
        """Rebuild the quick copy/move buttons according to current config & usage mode."""
        self._config = config
        while self._slots_container.count():
            child = self._slots_container.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()

        enabled_slots = [s for s in config.target_slots if s.enabled]
        if not enabled_slots:
            lbl = QLabel("未启用目标文件夹，点击右上角「配置」添加")
            lbl.setObjectName("MutedLabel")
            lbl.setWordWrap(True)
            self._slots_container.addWidget(lbl)
            return

        mode = config.slot_usage_mode
        for slot in enabled_slots:
            has_path = bool(slot.path.strip())
            path_hint = Path(slot.path).name if has_path else "未指定路径"

            if mode == "dual_key":
                row_w = QWidget()
                rl = QHBoxLayout(row_w)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.setSpacing(4)

                c_key = f"[{slot.copy_shortcut}]" if slot.copy_shortcut else "[未设键]"
                m_key = f"[{slot.move_shortcut}]" if slot.move_shortcut else "[未设键]"

                btn_copy = QPushButton(f"复制→{slot.name} {c_key}")
                btn_copy.setObjectName("SlotButton")
                btn_copy.setToolTip(f"复制到：{slot.path or '请先在设置中指定路径'}")
                btn_copy.clicked.connect(lambda checked, sid=slot.id: self.slot_triggered.emit(sid, "copy"))

                btn_move = QPushButton(f"移动 {m_key}")
                btn_move.setObjectName("SlotButton")
                btn_move.setFixedWidth(92)
                btn_move.setToolTip(f"移动到：{slot.path or '请先在设置中指定路径'}")
                btn_move.clicked.connect(lambda checked, sid=slot.id: self.slot_triggered.emit(sid, "move"))

                rl.addWidget(btn_copy, 1)
                rl.addWidget(btn_move, 0)
                self._slots_container.addWidget(row_w)
            else:
                action = config.global_transfer_action if mode == "global_mode" else slot.action
                act_tag = "复制" if action == "copy" else "移动"
                key_tag = f"  [{slot.shortcut}]" if slot.shortcut else "  [无快捷键]"
                btn = QPushButton(f"{act_tag} → {slot.name}{key_tag}")
                btn.setObjectName("SlotButton")
                if not has_path:
                    btn.setToolTip("尚未设置目标文件夹路径，点击将引导前往设置")
                    btn.setStyleSheet("QPushButton#SlotButton { color: #8c95a6; }")
                else:
                    btn.setToolTip(f"{act_tag}到：{slot.path}\n({path_hint})")
                btn.clicked.connect(
                    lambda checked, sid=slot.id, act=action: self.slot_triggered.emit(sid, act)
                )
                self._slots_container.addWidget(btn)

    def clear_photo(self) -> None:
        self.histogram.set_data(None)
        for _, lbl in (self._pill_aperture, self._pill_shutter, self._pill_iso, self._pill_ev):
            lbl.setText("—")
        for lbl in self._meta_fields.values():
            lbl.setText("—")
        self.update_rating_favorite(0, False)

    def set_photo_info(
        self,
        item: PhotoItem,
        exif: ExifInfo,
        hist: Optional[HistogramData],
    ) -> None:
        self.histogram.set_data(hist)
        self._pill_aperture[1].setText(exif.aperture or "—")
        self._pill_shutter[1].setText(exif.shutter_speed or "—")
        self._pill_iso[1].setText(exif.iso or "—")
        self._pill_ev[1].setText(exif.exposure_bias or "—")

        self.update_rating_favorite(item.rating, item.favorite)

        focal = exif.focal_length or "—"
        if exif.focal_length_35mm and exif.focal_length_35mm != exif.focal_length:
            focal = f"{focal}（等效 {exif.focal_length_35mm}）"

        self._meta_fields["filename"].setText(item.filename)
        fmt_txt = item.format_badge
        if item.is_paired and item.companion_path:
            fmt_txt += f"（配对 {Path(item.companion_path).name}）"
        self._meta_fields["format"].setText(fmt_txt)
        self._meta_fields["camera"].setText(exif.camera_display)
        self._meta_fields["lens"].setText(exif.lens or "—")
        self._meta_fields["focal"].setText(focal)
        self._meta_fields["program"].setText(exif.exposure_program or "—")
        self._meta_fields["metering"].setText(exif.metering_mode or "—")
        self._meta_fields["wb"].setText(exif.white_balance or "—")
        self._meta_fields["flash"].setText(exif.flash or "—")
        self._meta_fields["date"].setText(exif.date_taken or "—")
        self._meta_fields["resolution"].setText(exif.resolution_display)
        self._meta_fields["size"].setText(exif.file_size_display)
        self._meta_fields["folder"].setText(item.folder_path)

    def update_rating_favorite(self, rating: int, favorite: bool) -> None:
        for idx, btn in enumerate(self._star_btns, start=1):
            active = idx <= rating
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        self._fav_btn.setProperty("active", "true" if favorite else "false")
        self._fav_btn.setText("♥  已收藏" if favorite else "♡  收藏此照片")
        self._fav_btn.style().unpolish(self._fav_btn)
        self._fav_btn.style().polish(self._fav_btn)
