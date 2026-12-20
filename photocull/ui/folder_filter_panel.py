"""Left sidebar: Multi-folder manager, built-in rating/favorite/format filters, search, sort, and batch actions."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Set

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..models import FilterState


class FolderFilterPanel(QFrame):
    """Left panel for managing opened folders and filtering photos."""

    add_folder_requested = pyqtSignal()
    remove_folder_requested = pyqtSignal(str)
    refresh_requested = pyqtSignal()
    include_subfolders_changed = pyqtSignal(bool)
    filter_changed = pyqtSignal(object)  # FilterState
    batch_transfer_requested = pyqtSignal(str)  # "copy" or "move"
    batch_export_xmp_requested = pyqtSignal()

    def __init__(self, include_subfolders: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SidebarPanel")
        self.setMinimumWidth(268)
        self.setMaximumWidth(360)

        self._updating = False
        self._filter = FilterState()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        outer.addWidget(scroll)

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        scroll.setWidget(container)

        # ---- 1. Opened Folders Section ----
        folder_card = QFrame()
        folder_card.setObjectName("SectionCard")
        fl = QVBoxLayout(folder_card)
        fl.setContentsMargins(10, 10, 10, 10)
        fl.setSpacing(8)

        fh = QHBoxLayout()
        ftitle = QLabel("已打开文件夹（勾选参与筛选）")
        ftitle.setObjectName("SectionTitle")
        fh.addWidget(ftitle)
        fh.addStretch()
        fl.addLayout(fh)

        fbtn_row = QHBoxLayout()
        fbtn_row.setSpacing(4)
        self._add_btn = QPushButton("+ 添加")
        self._add_btn.setToolTip("添加照片文件夹")
        self._add_btn.setObjectName("PrimaryButton")
        self._add_btn.setStyleSheet("padding: 5px 8px; min-width: 0px;")
        self._add_btn.clicked.connect(self.add_folder_requested.emit)

        self._remove_btn = QPushButton("移除")
        self._remove_btn.setStyleSheet("padding: 5px 6px; min-width: 0px;")
        self._remove_btn.clicked.connect(self._on_remove_selected_folder)

        self._refresh_btn = QPushButton("刷新")
        self._refresh_btn.setStyleSheet("padding: 5px 6px; min-width: 0px;")
        self._refresh_btn.clicked.connect(self.refresh_requested.emit)

        fbtn_row.addWidget(self._add_btn, 2)
        fbtn_row.addWidget(self._remove_btn, 1)
        fbtn_row.addWidget(self._refresh_btn, 1)
        fl.addLayout(fbtn_row)

        self._folder_list = QListWidget()
        self._folder_list.setMinimumHeight(96)
        self._folder_list.setMaximumHeight(165)
        self._folder_list.itemChanged.connect(self._on_folder_check_changed)
        fl.addWidget(self._folder_list)

        fcheck_row = QHBoxLayout()
        self._subfolders_cb = QCheckBox("包含子文件夹")
        self._subfolders_cb.setChecked(include_subfolders)
        self._subfolders_cb.toggled.connect(self.include_subfolders_changed.emit)
        fcheck_row.addWidget(self._subfolders_cb)
        fcheck_row.addStretch()
        self._all_folders_btn = QPushButton("全选")
        self._all_folders_btn.setFixedHeight(22)
        self._all_folders_btn.clicked.connect(self._check_all_folders)
        fcheck_row.addWidget(self._all_folders_btn)
        fl.addLayout(fcheck_row)

        layout.addWidget(folder_card)

        # ---- 2. Rating & Favorite Filter Section ----
        filter_card = QFrame()
        filter_card.setObjectName("SectionCard")
        rl = QVBoxLayout(filter_card)
        rl.setContentsMargins(10, 10, 10, 10)
        rl.setSpacing(9)

        rheader = QHBoxLayout()
        rtitle = QLabel("条件筛选")
        rtitle.setObjectName("SectionTitle")
        rheader.addWidget(rtitle)
        rheader.addStretch()
        self._reset_btn = QPushButton("重置")
        self._reset_btn.setFixedHeight(22)
        self._reset_btn.clicked.connect(self.reset_filters)
        rheader.addWidget(self._reset_btn)
        rl.addLayout(rheader)

        # Rating mode combo
        rmode_row = QHBoxLayout()
        rmode_lbl = QLabel("星级规则")
        rmode_lbl.setObjectName("MutedLabel")
        self._rating_mode_cb = QComboBox()
        self._rating_mode_cb.addItem("全部星级", "all")
        self._rating_mode_cb.addItem("多选指定星级", "multi")
        self._rating_mode_cb.addItem("≥ 至少此星级", "gte")
        self._rating_mode_cb.addItem("= 仅此星级", "exact")
        self._rating_mode_cb.currentIndexChanged.connect(self._on_rating_mode_changed)
        rmode_row.addWidget(rmode_lbl)
        rmode_row.addWidget(self._rating_mode_cb, 1)
        rl.addLayout(rmode_row)

        # Rating chips (0..5)
        star_grid = QGridLayout()
        star_grid.setSpacing(5)
        self._star_chips: Dict[int, QPushButton] = {}
        labels = {0: "未评", 1: "1★", 2: "2★", 3: "3★", 4: "4★", 5: "5★"}
        for idx, val in enumerate((0, 1, 2, 3, 4, 5)):
            btn = QPushButton(labels[val])
            btn.setObjectName("ToggleChip")
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.clicked.connect(lambda checked, v=val: self._on_star_chip_clicked(v))
            self._star_chips[val] = btn
            star_grid.addWidget(btn, idx // 3, idx % 3)
        rl.addLayout(star_grid)

        # Favorite filter chips
        fav_lbl = QLabel("收藏状态")
        fav_lbl.setObjectName("MutedLabel")
        rl.addWidget(fav_lbl)

        fav_row = QHBoxLayout()
        fav_row.setSpacing(5)
        self._fav_chips: Dict[str, QPushButton] = {}
        for fid, text in (("all", "全部"), ("fav_only", "♥ 仅收藏"), ("unfav_only", "未收藏")):
            btn = QPushButton(text)
            btn.setObjectName("ToggleChip")
            btn.setCheckable(True)
            btn.setChecked(fid == "all")
            btn.clicked.connect(lambda checked, f=fid: self._on_fav_chip_clicked(f))
            self._fav_chips[fid] = btn
            fav_row.addWidget(btn, 1)
        rl.addLayout(fav_row)

        # Format filter chips
        fmt_lbl = QLabel("文件格式")
        fmt_lbl.setObjectName("MutedLabel")
        rl.addWidget(fmt_lbl)

        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(4)
        self._fmt_chips: Dict[str, QPushButton] = {}
        for fmt_id, text in (("all", "全部"), ("jpg", "JPG"), ("png", "PNG"), ("nef", "NEF")):
            btn = QPushButton(text)
            btn.setObjectName("ToggleChip")
            btn.setCheckable(True)
            btn.setChecked(fmt_id == "all")
            btn.clicked.connect(lambda checked, fm=fmt_id: self._on_fmt_chip_clicked(fm))
            self._fmt_chips[fmt_id] = btn
            fmt_row.addWidget(btn, 1)
        rl.addLayout(fmt_row)

        # Search & Sort
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("按文件名搜索...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._on_search_changed)
        rl.addWidget(self._search_edit)

        sort_row = QHBoxLayout()
        sort_lbl = QLabel("排序")
        sort_lbl.setObjectName("MutedLabel")
        self._sort_cb = QComboBox()
        self._sort_cb.addItem("文件名 A → Z", "name_asc")
        self._sort_cb.addItem("文件名 Z → A", "name_desc")
        self._sort_cb.addItem("星级 高 → 低", "rating_desc")
        self._sort_cb.addItem("修改时间 新 → 旧", "mtime_desc")
        self._sort_cb.addItem("修改时间 旧 → 新", "mtime_asc")
        self._sort_cb.addItem("文件体积 大 → 小", "size_desc")
        self._sort_cb.currentIndexChanged.connect(self._on_sort_changed)
        sort_row.addWidget(sort_lbl)
        sort_row.addWidget(self._sort_cb, 1)
        rl.addLayout(sort_row)

        layout.addWidget(filter_card)

        # ---- 3. Stats & Batch Operations ----
        batch_card = QFrame()
        batch_card.setObjectName("SectionCard")
        bl = QVBoxLayout(batch_card)
        bl.setContentsMargins(10, 10, 10, 10)
        bl.setSpacing(8)

        btitle = QLabel("筛选结果与批量操作")
        btitle.setObjectName("SectionTitle")
        bl.addWidget(btitle)

        self._stats_lbl = QLabel("当前显示：0 / 0 张")
        self._stats_lbl.setStyleSheet("color: #dce3f0; font-weight: 600;")
        bl.addWidget(self._stats_lbl)

        self._summary_lbl = QLabel("收藏：0  ·  已评分：0")
        self._summary_lbl.setObjectName("MutedLabel")
        bl.addWidget(self._summary_lbl)

        brow = QHBoxLayout()
        brow.setSpacing(5)
        self._batch_copy_btn = QPushButton("批量复制...")
        self._batch_copy_btn.setStyleSheet("padding: 5px 6px; min-width: 0px;")
        self._batch_copy_btn.clicked.connect(lambda: self.batch_transfer_requested.emit("copy"))
        self._batch_move_btn = QPushButton("批量移动...")
        self._batch_move_btn.setStyleSheet("padding: 5px 6px; min-width: 0px;")
        self._batch_move_btn.clicked.connect(lambda: self.batch_transfer_requested.emit("move"))
        brow.addWidget(self._batch_copy_btn)
        brow.addWidget(self._batch_move_btn)
        bl.addLayout(brow)

        self._batch_xmp_btn = QPushButton("导出筛选结果 XMP 伴随文件")
        self._batch_xmp_btn.clicked.connect(self.batch_export_xmp_requested.emit)
        bl.addWidget(self._batch_xmp_btn)

        layout.addWidget(batch_card)
        layout.addStretch()

        self._sync_star_chips_visual()

    def get_filter_state(self) -> FilterState:
        return self._filter

    def set_folders(self, folders: List[str], counts: Dict[str, int]) -> None:
        self._updating = True
        try:
            prev_checked: Dict[str, bool] = {}
            for i in range(self._folder_list.count()):
                it = self._folder_list.item(i)
                prev_checked[it.data(Qt.ItemDataRole.UserRole)] = (
                    it.checkState() == Qt.CheckState.Checked
                )

            self._folder_list.clear()
            active: Set[str] = set()
            for folder in folders:
                name = Path(folder).name or folder
                cnt = counts.get(folder, 0)
                item = QListWidgetItem(f"{name}  ({cnt})")
                item.setToolTip(folder)
                item.setData(Qt.ItemDataRole.UserRole, folder)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                checked = prev_checked.get(folder, True)
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                self._folder_list.addItem(item)
                if checked:
                    active.add(folder)

            self._filter.active_folders = active
        finally:
            self._updating = False

    def update_stats(self, shown: int, total: int, fav_count: int, rated_count: int) -> None:
        self._stats_lbl.setText(f"当前显示：{shown} / {total} 张")
        self._summary_lbl.setText(f"收藏：{fav_count}  ·  已评分：{rated_count}")
        has_items = shown > 0
        self._batch_copy_btn.setEnabled(has_items)
        self._batch_move_btn.setEnabled(has_items)
        self._batch_xmp_btn.setEnabled(has_items)

    def _on_remove_selected_folder(self) -> None:
        it = self._folder_list.currentItem()
        if it is not None:
            folder = it.data(Qt.ItemDataRole.UserRole)
            if folder:
                self.remove_folder_requested.emit(folder)

    def _check_all_folders(self) -> None:
        self._updating = True
        try:
            active = set()
            for i in range(self._folder_list.count()):
                it = self._folder_list.item(i)
                it.setCheckState(Qt.CheckState.Checked)
                active.add(it.data(Qt.ItemDataRole.UserRole))
            self._filter.active_folders = active
        finally:
            self._updating = False
        self.filter_changed.emit(self._filter)

    def _on_folder_check_changed(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        active = set()
        for i in range(self._folder_list.count()):
            it = self._folder_list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                active.add(it.data(Qt.ItemDataRole.UserRole))
        # Distinguish "all unchecked" -> match none by using a sentinel if folders exist
        if self._folder_list.count() > 0 and not active:
            self._filter.active_folders = {"__NONE__"}
        else:
            self._filter.active_folders = active
        self.filter_changed.emit(self._filter)

    def _on_rating_mode_changed(self) -> None:
        if self._updating:
            return
        mode = self._rating_mode_cb.currentData()
        self._filter.rating_mode = mode
        if mode in ("gte", "exact") and self._filter.min_rating == 0:
            self._filter.min_rating = 3
        self._sync_star_chips_visual()
        self.filter_changed.emit(self._filter)

    def _on_star_chip_clicked(self, star: int) -> None:
        if self._updating:
            return
        mode = self._filter.rating_mode
        if mode == "all":
            # Clicking a star chip when in "all" smoothly switches to "multi" selecting ONLY that star!
            self._updating = True
            self._filter.rating_mode = "multi"
            self._filter.selected_ratings = {star}
            idx = self._rating_mode_cb.findData("multi")
            if idx >= 0:
                self._rating_mode_cb.setCurrentIndex(idx)
            self._updating = False
        elif mode == "multi":
            if star in self._filter.selected_ratings:
                self._filter.selected_ratings.discard(star)
            else:
                self._filter.selected_ratings.add(star)
        elif mode in ("gte", "exact"):
            self._filter.min_rating = star

        self._sync_star_chips_visual()
        self.filter_changed.emit(self._filter)

    def _sync_star_chips_visual(self) -> None:
        self._updating = True
        try:
            mode = self._filter.rating_mode
            for star, btn in self._star_chips.items():
                if mode == "all":
                    btn.setChecked(True)
                elif mode == "multi":
                    btn.setChecked(star in self._filter.selected_ratings)
                elif mode == "gte":
                    btn.setChecked(star >= self._filter.min_rating)
                elif mode == "exact":
                    btn.setChecked(star == self._filter.min_rating)
        finally:
            self._updating = False

    def _on_fav_chip_clicked(self, fid: str) -> None:
        self._filter.favorite_filter = fid
        for k, btn in self._fav_chips.items():
            btn.setChecked(k == fid)
        self.filter_changed.emit(self._filter)

    def _on_fmt_chip_clicked(self, fmt_id: str) -> None:
        self._filter.format_filter = fmt_id
        for k, btn in self._fmt_chips.items():
            btn.setChecked(k == fmt_id)
        self.filter_changed.emit(self._filter)

    def _on_search_changed(self, text: str) -> None:
        self._filter.search_text = text
        self.filter_changed.emit(self._filter)

    def _on_sort_changed(self) -> None:
        self._filter.sort_by = self._sort_cb.currentData()
        self.filter_changed.emit(self._filter)

    def reset_filters(self) -> None:
        self._updating = True
        try:
            self._filter.rating_mode = "all"
            self._filter.min_rating = 0
            self._filter.selected_ratings = {0, 1, 2, 3, 4, 5}
            self._filter.favorite_filter = "all"
            self._filter.format_filter = "all"
            self._filter.search_text = ""
            self._rating_mode_cb.setCurrentIndex(0)
            self._search_edit.clear()
            for k, btn in self._fav_chips.items():
                btn.setChecked(k == "all")
            for k, btn in self._fmt_chips.items():
                btn.setChecked(k == "all")
            # Re-check all folders
            active = set()
            for i in range(self._folder_list.count()):
                it = self._folder_list.item(i)
                it.setCheckState(Qt.CheckState.Checked)
                active.add(it.data(Qt.ItemDataRole.UserRole))
            self._filter.active_folders = active
        finally:
            self._updating = False
        self._sync_star_chips_visual()
        self.filter_changed.emit(self._filter)
