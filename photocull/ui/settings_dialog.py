"""Comprehensive Settings dialog for custom shortcuts, target folder slots/modes, and RAW/XMP preferences."""

from __future__ import annotations

import copy
import uuid
from typing import Dict, List, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import AppConfig, BUILTIN_SHORTCUTS, TargetFolderSlot
from .key_recorder import KeyRecorderWidget, normalize_shortcut_str


class SettingsDialog(QDialog):
    """Tabbed settings dialog: Shortcuts, Target Folder Slots & Usage Modes, and General Workflow."""

    def __init__(self, config: AppConfig, initial_tab: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置与快捷键自定义 — PhotoCull")
        self.resize(920, 640)
        self.setMinimumSize(780, 540)

        self._cfg = copy.deepcopy(config)
        self._shortcut_recorders: Dict[str, Tuple[KeyRecorderWidget, KeyRecorderWidget]] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # Conflict warning banner (hidden when no conflicts)
        self._conflict_banner = QLabel("")
        self._conflict_banner.setWordWrap(True)
        self._conflict_banner.setStyleSheet(
            "QLabel { background-color: #4d261a; border: 1px solid #d96b43; color: #ffd4c4; "
            "border-radius: 6px; padding: 7px 10px; font-size: 12px; }"
        )
        self._conflict_banner.setVisible(False)
        root.addWidget(self._conflict_banner)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs, 1)

        self._build_shortcuts_tab()
        self._build_slots_tab()
        self._build_general_tab()

        self._tabs.setCurrentIndex(max(0, min(2, initial_tab)))

        # Footer buttons
        footer = QHBoxLayout()
        tip = QLabel("提示：点击任意按键框后直接按单键或组合键（如 Ctrl+1 / Shift+D），点 × 或按 Backspace 可设为「不使用」")
        tip.setObjectName("MutedLabel")
        footer.addWidget(tip)
        footer.addStretch()

        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("保存并应用")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._on_save)
        footer.addWidget(cancel_btn)
        footer.addWidget(save_btn)
        root.addLayout(footer)

        self._refresh_conflicts()

    def get_config(self) -> AppConfig:
        return self._cfg

    # =========================================================================
    # Tab 1: Built-in Shortcuts
    # =========================================================================
    def _build_shortcuts_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        self._sc_search = QLineEdit()
        self._sc_search.setPlaceholderText("搜索功能名称或分类...")
        self._sc_search.setClearButtonEnabled(True)
        self._sc_search.textChanged.connect(self._filter_shortcuts_table)
        top_row.addWidget(self._sc_search, 1)

        reset_btn = QPushButton("恢复默认快捷键")
        reset_btn.clicked.connect(self._reset_builtin_shortcuts)
        top_row.addWidget(reset_btn)
        layout.addLayout(top_row)

        self._sc_table = QTableWidget(len(BUILTIN_SHORTCUTS), 4)
        self._sc_table.setHorizontalHeaderLabels(["分类", "功能", "主快捷键", "备用快捷键"])
        self._sc_table.verticalHeader().setVisible(False)
        self._sc_table.setAlternatingRowColors(True)
        self._sc_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        hdr = self._sc_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self._sc_table.setColumnWidth(2, 175)
        self._sc_table.setColumnWidth(3, 175)

        for row, sc_def in enumerate(BUILTIN_SHORTCUTS):
            self._sc_table.setRowHeight(row, 38)
            cat_item = QTableWidgetItem(sc_def.category)
            cat_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            cat_item.setForeground(Qt.GlobalColor.lightGray)
            self._sc_table.setItem(row, 0, cat_item)

            lbl_item = QTableWidgetItem(sc_def.label)
            lbl_item.setToolTip(sc_def.description)
            lbl_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self._sc_table.setItem(row, 1, lbl_item)

            pri, sec = self._cfg.get_shortcut(sc_def.action_id)
            rec_pri = KeyRecorderWidget(pri)
            rec_sec = KeyRecorderWidget(sec)
            rec_pri.shortcut_changed.connect(
                lambda val, aid=sc_def.action_id: self._on_builtin_sc_changed(aid, True, val)
            )
            rec_sec.shortcut_changed.connect(
                lambda val, aid=sc_def.action_id: self._on_builtin_sc_changed(aid, False, val)
            )
            self._shortcut_recorders[sc_def.action_id] = (rec_pri, rec_sec)
            self._sc_table.setCellWidget(row, 2, rec_pri)
            self._sc_table.setCellWidget(row, 3, rec_sec)

        layout.addWidget(self._sc_table, 1)
        self._tabs.addTab(tab, "快捷键设置")

    def _filter_shortcuts_table(self, query: str) -> None:
        q = query.strip().lower()
        for row, sc_def in enumerate(BUILTIN_SHORTCUTS):
            visible = (
                not q
                or q in sc_def.label.lower()
                or q in sc_def.category.lower()
                or q in sc_def.description.lower()
            )
            self._sc_table.setRowHidden(row, not visible)

    def _on_builtin_sc_changed(self, action_id: str, is_primary: bool, val: str) -> None:
        pri, sec = self._cfg.get_shortcut(action_id)
        if is_primary:
            self._cfg.set_shortcut(action_id, val, sec)
        else:
            self._cfg.set_shortcut(action_id, pri, val)
        self._refresh_conflicts()

    def _reset_builtin_shortcuts(self) -> None:
        self._cfg.reset_shortcuts()
        for sc_def in BUILTIN_SHORTCUTS:
            pri, sec = self._cfg.get_shortcut(sc_def.action_id)
            r1, r2 = self._shortcut_recorders[sc_def.action_id]
            r1.set_shortcut(pri)
            r2.set_shortcut(sec)
        self._refresh_conflicts()

    # =========================================================================
    # Tab 2: Target Folder Slots & Usage Modes
    # =========================================================================
    def _build_slots_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # Usage Mode selector card
        mode_card = QFrame()
        mode_card.setObjectName("SectionCard")
        ml = QVBoxLayout(mode_card)
        ml.setContentsMargins(12, 10, 12, 10)
        ml.setSpacing(6)

        mtitle = QLabel("分拣快捷键使用方式（可随时切换）")
        mtitle.setObjectName("SectionTitle")
        ml.addWidget(mtitle)

        self._mode_group = QButtonGroup(self)
        modes = [
            (
                "global_mode",
                "模式 1：全局复制/移动切换（推荐） — 每个目标文件夹设 1 个快捷键，通过顶部开关或切换键（默认 M）一键切换「复制 / 移动」",
            ),
            (
                "per_slot",
                "模式 2：每槽位独立动作 — 每个目标文件夹各自固定设为「复制」或「移动」，按该槽位快捷键直接执行对应动作",
            ),
            (
                "dual_key",
                "模式 3：独立双键直达 — 每个目标文件夹可同时绑定「复制快捷键」和「移动快捷键」（任意一项可留空不使用）",
            ),
        ]
        self._mode_radios: Dict[str, QRadioButton] = {}
        for idx, (mid, desc) in enumerate(modes):
            rb = QRadioButton(desc)
            rb.setChecked(self._cfg.slot_usage_mode == mid)
            rb.toggled.connect(lambda checked, m=mid: self._on_slot_mode_changed(m) if checked else None)
            self._mode_group.addButton(rb, idx)
            self._mode_radios[mid] = rb
            ml.addWidget(rb)

        layout.addWidget(mode_card)

        # Toolbar row for slots
        bar = QHBoxLayout()
        add_slot_btn = QPushButton("+ 添加目标文件夹槽位")
        add_slot_btn.setObjectName("PrimaryButton")
        add_slot_btn.clicked.connect(self._add_slot_row)
        bar.addWidget(add_slot_btn)

        bar.addStretch()
        bar.addWidget(QLabel("同名文件冲突策略："))
        self._conflict_cb = QComboBox()
        self._conflict_cb.addItem("自动重命名（推荐）", "rename")
        self._conflict_cb.addItem("跳过已存在文件", "skip")
        self._conflict_cb.addItem("覆盖目标文件", "overwrite")
        c_idx = self._conflict_cb.findData(self._cfg.conflict_policy)
        if c_idx >= 0:
            self._conflict_cb.setCurrentIndex(c_idx)
        self._conflict_cb.currentIndexChanged.connect(
            lambda: setattr(self._cfg, "conflict_policy", self._conflict_cb.currentData())
        )
        bar.addWidget(self._conflict_cb)
        layout.addLayout(bar)

        # Slots table
        self._slots_table = QTableWidget(0, 7)
        self._slots_table.verticalHeader().setVisible(False)
        self._slots_table.setAlternatingRowColors(True)
        self._slots_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        layout.addWidget(self._slots_table, 1)

        self._rebuild_slots_table()
        self._tabs.addTab(tab, "目标文件夹与分拣模式")

    def _on_slot_mode_changed(self, mode: str) -> None:
        self._cfg.slot_usage_mode = mode
        self._update_slots_table_columns()
        self._refresh_conflicts()

    def _rebuild_slots_table(self) -> None:
        self._slots_table.setRowCount(0)
        for slot in self._cfg.target_slots:
            self._insert_slot_row(slot)
        self._update_slots_table_columns()

    def _update_slots_table_columns(self) -> None:
        mode = self._cfg.slot_usage_mode
        if mode == "dual_key":
            headers = ["启用", "名称", "目标文件夹路径", "默认动作", "复制快捷键", "移动快捷键", "操作"]
        else:
            headers = ["启用", "名称", "目标文件夹路径", "槽位动作", "快捷键", "移动快捷键", "操作"]
        self._slots_table.setHorizontalHeaderLabels(headers)

        hdr = self._slots_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)

        self._slots_table.setColumnWidth(0, 44)
        self._slots_table.setColumnWidth(1, 110)
        self._slots_table.setColumnWidth(3, 86)
        self._slots_table.setColumnWidth(4, 150)
        self._slots_table.setColumnWidth(5, 150)
        self._slots_table.setColumnWidth(6, 58)

        # Show/hide columns depending on active usage mode
        self._slots_table.setColumnHidden(3, mode != "per_slot")
        self._slots_table.setColumnHidden(5, mode != "dual_key")

        # Update recorder bindings for col 4 depending on dual_key vs single shortcut
        for row, slot in enumerate(self._cfg.target_slots):
            rec4 = self._slots_table.cellWidget(row, 4)
            if isinstance(rec4, KeyRecorderWidget):
                rec4.set_shortcut(slot.copy_shortcut if mode == "dual_key" else slot.shortcut)

    def _insert_slot_row(self, slot: TargetFolderSlot) -> None:
        row = self._slots_table.rowCount()
        self._slots_table.insertRow(row)
        self._slots_table.setRowHeight(row, 40)

        # Col 0: Enabled checkbox
        cb_wrap = QWidget()
        cbl = QHBoxLayout(cb_wrap)
        cbl.setContentsMargins(0, 0, 0, 0)
        cbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cb = QCheckBox()
        cb.setChecked(slot.enabled)
        cb.toggled.connect(lambda checked, s=slot: (setattr(s, "enabled", checked), self._refresh_conflicts()))
        cbl.addWidget(cb)
        self._slots_table.setCellWidget(row, 0, cb_wrap)

        # Col 1: Name edit
        name_edit = QLineEdit(slot.name)
        name_edit.textChanged.connect(lambda txt, s=slot: setattr(s, "name", txt))
        self._slots_table.setCellWidget(row, 1, name_edit)

        # Col 2: Path + Browse button
        path_wrap = QWidget()
        pl = QHBoxLayout(path_wrap)
        pl.setContentsMargins(2, 2, 2, 2)
        pl.setSpacing(4)
        path_edit = QLineEdit(slot.path)
        path_edit.setPlaceholderText("点击右侧「浏览」选择目标文件夹...")
        path_edit.textChanged.connect(lambda txt, s=slot: setattr(s, "path", txt.strip()))
        browse_btn = QPushButton("浏览")
        browse_btn.setFixedWidth(50)
        browse_btn.clicked.connect(lambda checked, pe=path_edit, s=slot: self._browse_slot_folder(pe, s))
        pl.addWidget(path_edit, 1)
        pl.addWidget(browse_btn, 0)
        self._slots_table.setCellWidget(row, 2, path_wrap)

        # Col 3: Action combo (per_slot mode)
        act_cb = QComboBox()
        act_cb.addItem("复制", "copy")
        act_cb.addItem("移动", "move")
        act_cb.setCurrentIndex(0 if slot.action == "copy" else 1)
        act_cb.currentIndexChanged.connect(
            lambda idx, cb_=act_cb, s=slot: setattr(s, "action", cb_.currentData())
        )
        self._slots_table.setCellWidget(row, 3, act_cb)

        # Col 4: Main shortcut OR copy shortcut
        init_key4 = slot.copy_shortcut if self._cfg.slot_usage_mode == "dual_key" else slot.shortcut
        rec4 = KeyRecorderWidget(init_key4)
        rec4.shortcut_changed.connect(lambda val, s=slot: self._on_slot_key4_changed(s, val))
        self._slots_table.setCellWidget(row, 4, rec4)

        # Col 5: Move shortcut (dual_key mode)
        rec5 = KeyRecorderWidget(slot.move_shortcut)
        rec5.shortcut_changed.connect(
            lambda val, s=slot: (setattr(s, "move_shortcut", val), self._refresh_conflicts())
        )
        self._slots_table.setCellWidget(row, 5, rec5)

        # Col 6: Delete button
        del_btn = QPushButton("删除")
        del_btn.clicked.connect(lambda checked, sid=slot.id: self._delete_slot(sid))
        self._slots_table.setCellWidget(row, 6, del_btn)

    def _on_slot_key4_changed(self, slot: TargetFolderSlot, val: str) -> None:
        if self._cfg.slot_usage_mode == "dual_key":
            slot.copy_shortcut = val
        else:
            slot.shortcut = val
        self._refresh_conflicts()

    def _browse_slot_folder(self, path_edit: QLineEdit, slot: TargetFolderSlot) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择目标文件夹", slot.path or "")
        if folder:
            path_edit.setText(folder)
            slot.path = folder

    def _add_slot_row(self) -> None:
        n = len(self._cfg.target_slots) + 1
        new_slot = TargetFolderSlot(
            id=uuid.uuid4().hex[:8],
            name=f"文件夹 {n}",
            path="",
            enabled=True,
            action="copy",
            shortcut=f"Ctrl+{n}" if n <= 9 else "",
            copy_shortcut=f"Ctrl+{n}" if n <= 9 else "",
            move_shortcut=f"Alt+{n}" if n <= 9 else "",
        )
        self._cfg.target_slots.append(new_slot)
        self._insert_slot_row(new_slot)
        self._update_slots_table_columns()
        self._refresh_conflicts()

    def _delete_slot(self, slot_id: str) -> None:
        self._cfg.target_slots = [s for s in self._cfg.target_slots if s.id != slot_id]
        self._rebuild_slots_table()
        self._refresh_conflicts()

    # =========================================================================
    # Tab 3: General & RAW/XMP Settings
    # =========================================================================
    def _build_general_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        def add_card(title: str, checks: List[Tuple[str, str, str]]) -> None:
            card = QFrame()
            card.setObjectName("SectionCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(10)
            tl = QLabel(title)
            tl.setObjectName("SectionTitle")
            cl.addWidget(tl)
            for attr, label, hint in checks:
                cb = QCheckBox(label)
                cb.setChecked(bool(getattr(self._cfg, attr)))
                cb.toggled.connect(lambda v, a=attr: setattr(self._cfg, a, v))
                cl.addWidget(cb)
                if hint:
                    hl = QLabel("    " + hint)
                    hl.setObjectName("MutedLabel")
                    hl.setWordWrap(True)
                    cl.addWidget(hl)
            layout.addWidget(card)

        add_card(
            "RAW + JPG 与后期软件协同",
            [
                (
                    "pair_raw_jpg",
                    "开启 RAW+JPG 配对联动",
                    "同一文件夹内的同名 .NEF 和 .JPG 将合并显示为一张（标有 NEF+JPG），打分、收藏、复制和移动操作会同步处理两个文件。",
                ),
                (
                    "auto_sync_xmp",
                    "打分 / 收藏时自动写入 XMP 伴随文件",
                    "开启后会在原图旁生成标准 .xmp 文件，Adobe Lightroom / Bridge / Camera Raw 导入时自动保留星级和红色收藏标签。",
                ),
                (
                    "nef_full_decode",
                    "NEF 默认使用 LibRaw 全量精细解码（较慢）",
                    "默认关闭时优先读取 NEF 内嵌全尺寸预览图，切图延迟低于 30ms；需要检验 RAW 极限细节时也可随时按 Shift+D 切换。",
                ),
            ],
        )

        add_card(
            "高效选片行为",
            [
                (
                    "auto_advance_on_rate",
                    "打分（1–5 星）后自动切换到下一张",
                    "适合单手快速连续打分筛选，配合方向键效率翻倍。",
                ),
                (
                    "auto_advance_on_copy",
                    "快捷复制到目标文件夹后自动切换到下一张",
                    "移动操作由于原图已移出当前文件夹，会自动显示下一张；此项控制复制后是否自动前进。",
                ),
                (
                    "include_subfolders",
                    "添加文件夹时默认扫描包含子文件夹",
                    "适合按日期或相机卡分目录存放的照片库。",
                ),
                (
                    "show_hud_overlay",
                    "在预览画布左上角显示曝光参数 HUD 浮层",
                    "浏览时也可随时按 I 键快速显示或隐藏。",
                ),
            ],
        )

        layout.addStretch()
        self._tabs.addTab(tab, "常规与 RAW / XMP")

    # =========================================================================
    # Conflict Detection & Save
    # =========================================================================
    def _collect_conflicts(self) -> Dict[str, List[str]]:
        used: Dict[str, List[str]] = {}

        def register(key_str: str, owner: str) -> None:
            norm = normalize_shortcut_str(key_str)
            if not norm:
                return
            used.setdefault(norm, []).append(owner)

        for sc_def in BUILTIN_SHORTCUTS:
            pri, sec = self._cfg.get_shortcut(sc_def.action_id)
            register(pri, sc_def.label)
            if sec and normalize_shortcut_str(sec) != normalize_shortcut_str(pri):
                register(sec, f"{sc_def.label}(备用)")

        mode = self._cfg.slot_usage_mode
        for slot in self._cfg.target_slots:
            if not slot.enabled:
                continue
            if mode == "dual_key":
                register(slot.copy_shortcut, f"复制→{slot.name}")
                register(slot.move_shortcut, f"移动→{slot.name}")
            else:
                register(slot.shortcut, f"分拣→{slot.name}")

        return {k: owners for k, owners in used.items() if len(owners) > 1}

    def _refresh_conflicts(self) -> None:
        conflicts = self._collect_conflicts()
        if not conflicts:
            self._conflict_banner.setVisible(False)
            return
        lines = [f"「{k}」被重复绑定到：{'、'.join(owners)}" for k, owners in conflicts.items()]
        self._conflict_banner.setText("⚠ 检测到快捷键冲突：" + "； ".join(lines))
        self._conflict_banner.setVisible(True)

    def _on_save(self) -> None:
        conflicts = self._collect_conflicts()
        if conflicts:
            reply = QMessageBox.warning(
                self,
                "存在快捷键冲突",
                "检测到有重复绑定的快捷键（见顶部提示），仍然保存吗？\n冲突时将优先触发系统内置操作或排在前面的槽位。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self.accept()
