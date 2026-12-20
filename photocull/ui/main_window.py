"""Main application window for PhotoCull (Culling + Lightroom-style Develop & Non-AI Masking)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import QEvent, QObject, QRunnable, QThreadPool, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import AppConfig, BUILTIN_SHORTCUTS, TargetFolderSlot
from ..database import MetadataDB, normalize_path, write_xmp_sidecar
from ..develop_engine import (
    DevelopProxyCache,
    apply_crop_and_geometry,
    float_rgb_to_uint8,
    render_develop_pipeline,
    render_mask_overlay_qimage,
    uint8_rgb_to_qimage,
)
from ..edit_models import EditParams, MaskLayer, default_copy_categories
from ..file_ops import UndoEntry, execute_transfer, undo_transfer_records
from ..image_engine import ImageEngine, LoadedPhoto, compute_histogram_and_clipping
from ..models import (
    FilterState,
    PhotoItem,
    SUPPORTED_EXTS,
    SUPPORTED_JPG_EXTS,
    SUPPORTED_RAW_EXTS,
)
from .copy_edits_dialog import ApplyEditsDialog, CopySettingsDialog
from .exif_panel import ExifPanel
from .export_dialog import ExportDialog
from .filmstrip import PhotoFilmstripView, PhotoGridView, PhotoListModel
from .folder_filter_panel import FolderFilterPanel
from .image_canvas import ImageCanvas
from .key_recorder import key_event_to_portable_str, normalize_shortcut_str
from .settings_dialog import SettingsDialog


class _ProxySignals(QObject):
    ready = pyqtSignal(str, object)  # path, (hi, lo) or Exception


class _ProxyBuildTask(QRunnable):
    def __init__(self, path: str, cache: DevelopProxyCache) -> None:
        super().__init__()
        self.path = path
        self.cache = cache
        self.signals = _ProxySignals()

    def run(self) -> None:
        try:
            pair = self.cache.get_or_build(self.path)
            self.signals.ready.emit(self.path, pair)
        except Exception as exc:
            self.signals.ready.emit(self.path, exc)


class MainWindow(QMainWindow):
    """PhotoCull main window coordinating folder scanning, culling, develop proxy pipeline, and masks."""

    def __init__(self, config: Optional[AppConfig] = None, db: Optional[MetadataDB] = None) -> None:
        super().__init__()
        self.setWindowTitle(f"PhotoCull v{__version__} 选片与调色助手")
        self.resize(1500, 900)
        self.setMinimumSize(1080, 700)

        self.config = config or AppConfig.load()
        self.db = db or MetadataDB()
        self.engine = ImageEngine(parent=self)
        self.engine.photo_loaded.connect(self._on_photo_loaded)

        # Develop proxy cache & worker pool
        self.proxy_cache = DevelopProxyCache(max_entries=10)
        self._proxy_pool = QThreadPool(self)
        self._proxy_pool.setMaxThreadCount(2)
        self._inflight_proxies: set[str] = set()

        self._all_items: List[PhotoItem] = []
        self._filtered_items: List[PhotoItem] = []
        self._current_index: int = -1
        self._view_mode: str = "loupe"
        self._undo_stack: List[UndoEntry] = []
        self._shortcut_map: Dict[str, Callable[[], None]] = {}

        # Develop / Masking state
        self._current_edits: EditParams = EditParams()
        self._last_saved_edit_json: str = ""
        self._copied_edits: Optional[EditParams] = None
        self._copied_source_name: str = ""
        self._copied_source_path: str = ""
        self._copied_categories: Dict[str, bool] = default_copy_categories(True)
        self._active_mask: Optional[MaskLayer] = None
        self._show_mask_overlay: bool = False
        self._before_only: bool = False
        self._split_compare: bool = False
        self._crop_edit_mode: bool = False

        # Coalesced live render timer (Lightroom-style ~50fps proxy updates during slider/brush drag)
        self._live_render_timer = QTimer(self)
        self._live_render_timer.setSingleShot(True)
        self._live_render_timer.setInterval(20)
        self._live_render_timer.timeout.connect(self._run_live_develop_render)

        self._build_ui()
        self._rebuild_shortcut_map()
        self._sync_toolbar_state()
        self.exif_panel.develop_panel.set_user_presets(self.db.list_presets())

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

        valid_folders = [f for f in self.config.opened_folders if os.path.isdir(f)]
        if valid_folders != self.config.opened_folders:
            self.config.opened_folders = valid_folders
            self.config.save()
        if valid_folders:
            self._rescan_folders()

    # =========================================================================
    # UI Construction
    # =========================================================================
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        main_v = QVBoxLayout(central)
        main_v.setContentsMargins(0, 0, 0, 0)
        main_v.setSpacing(0)

        # ---- Top Toolbar ----
        toolbar = QFrame()
        toolbar.setObjectName("TopToolbar")
        toolbar.setFixedHeight(48)
        tl = QHBoxLayout(toolbar)
        tl.setContentsMargins(12, 6, 12, 6)
        tl.setSpacing(6)

        open_btn = QPushButton("+ 打开文件夹")
        open_btn.setObjectName("PrimaryButton")
        open_btn.clicked.connect(self.add_folder_dialog)
        tl.addWidget(open_btn)

        self._btn_loupe = QPushButton("单图")
        self._btn_loupe.setObjectName("ToggleChip")
        self._btn_loupe.setCheckable(True)
        self._btn_loupe.setChecked(True)
        self._btn_loupe.clicked.connect(lambda: self.set_view_mode("loupe"))

        self._btn_grid = QPushButton("网格")
        self._btn_grid.setObjectName("ToggleChip")
        self._btn_grid.setCheckable(True)
        self._btn_grid.clicked.connect(lambda: self.set_view_mode("grid"))

        tl.addWidget(self._btn_loupe)
        tl.addWidget(self._btn_grid)

        self._btn_zoom = QPushButton("适应窗口")
        self._btn_zoom.setToolTip("切换 100% (1:1) 与适应窗口（也可双击图片）")
        self._btn_zoom.clicked.connect(self._toggle_zoom_100)
        tl.addWidget(self._btn_zoom)

        self._btn_clip = QPushButton("溢出警告")
        self._btn_clip.setObjectName("ToggleChip")
        self._btn_clip.setCheckable(True)
        self._btn_clip.setChecked(self.config.show_clipping_overlay)
        self._btn_clip.setToolTip("高光过曝(红) / 阴影欠曝(蓝) 溢出提示 (H)")
        self._btn_clip.clicked.connect(self._toggle_clipping)
        tl.addWidget(self._btn_clip)

        self._btn_raw_mode = QPushButton("NEF极速")
        self._btn_raw_mode.setObjectName("ToggleChip")
        self._btn_raw_mode.setCheckable(True)
        self._btn_raw_mode.setChecked(self.config.nef_full_decode)
        self._btn_raw_mode.setToolTip("关闭：内嵌全尺寸极速预览；开启：LibRaw全量精细解码 (Shift+D)")
        self._btn_raw_mode.clicked.connect(self._toggle_raw_decode)
        tl.addWidget(self._btn_raw_mode)

        self._btn_pair = QPushButton("RAW+JPG配对")
        self._btn_pair.setObjectName("ToggleChip")
        self._btn_pair.setCheckable(True)
        self._btn_pair.setChecked(self.config.pair_raw_jpg)
        self._btn_pair.setToolTip("同名 NEF 与 JPG 合并浏览并同步打分/收藏/复制/移动")
        self._btn_pair.clicked.connect(self._toggle_raw_jpg_pair)
        tl.addWidget(self._btn_pair)

        self._btn_auto_adv = QPushButton("打分自动切图")
        self._btn_auto_adv.setObjectName("ToggleChip")
        self._btn_auto_adv.setCheckable(True)
        self._btn_auto_adv.setChecked(self.config.auto_advance_on_rate)
        self._btn_auto_adv.clicked.connect(self._toggle_auto_advance)
        tl.addWidget(self._btn_auto_adv)

        self._btn_dev_mode = QPushButton("调色 / 蒙版")
        self._btn_dev_mode.setObjectName("ToggleChip")
        self._btn_dev_mode.setCheckable(True)
        self._btn_dev_mode.setToolTip("切换到 Lightroom 风格调色与局部蒙版面板 (E)")
        self._btn_dev_mode.clicked.connect(self._toggle_develop_panel)
        tl.addWidget(self._btn_dev_mode)

        self._btn_tb_copy = QPushButton("复制参数")
        self._btn_tb_copy.setStyleSheet("padding: 4px 8px; min-width: 0px;")
        self._btn_tb_copy.setToolTip("复制当前照片的全部调整参数 (Ctrl+Shift+C)")
        self._btn_tb_copy.clicked.connect(lambda: self.copy_current_edits(selective=False))
        tl.addWidget(self._btn_tb_copy)

        self._btn_tb_paste = QPushButton("粘贴参数")
        self._btn_tb_paste.setStyleSheet("padding: 4px 8px; min-width: 0px;")
        self._btn_tb_paste.setToolTip("将已复制的参数粘贴到当前照片 (Ctrl+Shift+V)")
        self._btn_tb_paste.setEnabled(False)
        self._btn_tb_paste.clicked.connect(lambda: self.paste_edits_to_current())
        tl.addWidget(self._btn_tb_paste)

        tl.addStretch()

        self._btn_transfer_mode = QPushButton("分拣模式：复制")
        self._btn_transfer_mode.setToolTip("点击切换全局 复制/移动 模式（或在设置中更改分拣方式）")
        self._btn_transfer_mode.clicked.connect(self._on_transfer_mode_btn_clicked)
        tl.addWidget(self._btn_transfer_mode)

        self._btn_undo = QPushButton("撤销")
        self._btn_undo.setEnabled(False)
        self._btn_undo.clicked.connect(self.undo_last_action)
        tl.addWidget(self._btn_undo)

        settings_btn = QPushButton("⚙ 设置")
        settings_btn.setToolTip("打开快捷键、目标文件夹与偏好设置 (Ctrl+,)")
        settings_btn.clicked.connect(lambda: self.open_settings_dialog(0))
        tl.addWidget(settings_btn)

        main_v.addWidget(toolbar)

        # ---- Main 3-Pane Splitter ----
        splitter = QSplitter(Qt.Orientation.Horizontal)
        main_v.addWidget(splitter, 1)

        # Left Panel
        self.filter_panel = FolderFilterPanel(
            include_subfolders=self.config.include_subfolders, parent=self
        )
        self.filter_panel.add_folder_requested.connect(self.add_folder_dialog)
        self.filter_panel.remove_folder_requested.connect(self.remove_folder)
        self.filter_panel.refresh_requested.connect(self._rescan_folders)
        self.filter_panel.include_subfolders_changed.connect(self._on_include_subfolders_changed)
        self.filter_panel.filter_changed.connect(self._apply_filter_and_sort)
        self.filter_panel.batch_transfer_requested.connect(self._batch_transfer_filtered)
        self.filter_panel.batch_export_xmp_requested.connect(self._batch_export_xmp_filtered)
        splitter.addWidget(self.filter_panel)

        # Center Panel
        center_w = QWidget()
        center_v = QVBoxLayout(center_w)
        center_v.setContentsMargins(0, 0, 0, 0)
        center_v.setSpacing(0)

        self.photo_model = PhotoListModel(self.engine, parent=self)

        self.view_stack = QStackedWidget()
        self.canvas = ImageCanvas(self)
        self.canvas.set_show_hud(self.config.show_hud_overlay)
        self.canvas.set_show_clipping(self.config.show_clipping_overlay)
        self.canvas.folders_dropped.connect(self._on_paths_dropped)
        self.canvas.zoom_changed.connect(self._on_zoom_changed)
        self.canvas.mask_geometry_changed.connect(self._on_canvas_mask_geometry_changed)
        self.canvas.color_picked.connect(self._on_canvas_color_picked)
        self.canvas.crop_changed.connect(self._on_canvas_crop_changed)

        self.grid_view = PhotoGridView(self.photo_model, self)
        self.grid_view.photo_selected.connect(self.select_index)
        self.grid_view.photo_activated.connect(self._on_grid_double_clicked)
        self.grid_view.copy_edits_for_row.connect(lambda r: self._copy_edits_by_row(r, False))
        self.grid_view.copy_edits_selective_for_row.connect(lambda r: self._copy_edits_by_row(r, True))
        self.grid_view.paste_edits_for_row.connect(self._paste_edits_by_row)
        self.grid_view.batch_apply_edits_requested.connect(self.open_batch_apply_edits_dialog)
        self.grid_view.reset_edits_for_row.connect(self._reset_edits_by_row)

        self.view_stack.addWidget(self.canvas)
        self.view_stack.addWidget(self.grid_view)
        center_v.addWidget(self.view_stack, 1)

        self.filmstrip = PhotoFilmstripView(self.photo_model, self)
        self.filmstrip.photo_selected.connect(self.select_index)
        self.filmstrip.copy_edits_for_row.connect(lambda r: self._copy_edits_by_row(r, False))
        self.filmstrip.copy_edits_selective_for_row.connect(lambda r: self._copy_edits_by_row(r, True))
        self.filmstrip.paste_edits_for_row.connect(self._paste_edits_by_row)
        self.filmstrip.batch_apply_edits_requested.connect(self.open_batch_apply_edits_dialog)
        self.filmstrip.reset_edits_for_row.connect(self._reset_edits_by_row)
        self.filmstrip.setVisible(self.config.filmstrip_visible)
        center_v.addWidget(self.filmstrip, 0)

        splitter.addWidget(center_w)

        # Right Panel (Info + Develop & Masks)
        self.exif_panel = ExifPanel(self.config, parent=self)
        self.exif_panel.rating_clicked.connect(self.rate_current)
        self.exif_panel.favorite_clicked.connect(self.toggle_favorite_current)
        self.exif_panel.slot_triggered.connect(self._transfer_current_to_slot)
        self.exif_panel.open_settings_slots_requested.connect(lambda: self.open_settings_dialog(1))
        self.exif_panel.histogram_mode_changed.connect(self._on_histogram_mode_changed)
        self.exif_panel.panel_mode_changed.connect(self._on_right_panel_mode_changed)

        dev = self.exif_panel.develop_panel
        dev.edits_live_changed.connect(self._on_edits_live_changed)
        dev.edits_committed.connect(self._on_edits_committed)
        dev.active_mask_changed.connect(self._on_active_mask_changed)
        dev.mask_overlay_toggled.connect(self._set_mask_overlay)
        dev.brush_settings_changed.connect(self.canvas.set_brush_settings)
        dev.eyedropper_toggled.connect(self.canvas.set_eyedropper_active)
        dev.crop_mode_toggled.connect(self._on_crop_mode_toggled)
        dev.before_after_toggled.connect(self._set_before_after)
        dev.split_compare_toggled.connect(self._set_split_compare)
        dev.copy_edits_requested.connect(lambda: self.copy_current_edits(selective=False))
        dev.copy_edits_selective_requested.connect(lambda: self.copy_current_edits(selective=True))
        dev.paste_edits_requested.connect(lambda: self.paste_edits_to_current())
        dev.batch_paste_edits_requested.connect(self.open_batch_apply_edits_dialog)
        dev.export_requested.connect(self.open_export_dialog)
        dev.save_user_preset_requested.connect(self._save_user_preset)
        dev.delete_user_preset_requested.connect(self._delete_user_preset)

        splitter.addWidget(self.exif_panel)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([275, 865, 360])

        # ---- Status Bar ----
        sb = QStatusBar(self)
        self.setStatusBar(sb)
        self._status_pos = QLabel("就绪")
        self._status_file = QLabel("")
        self._status_hint = QLabel("")
        self._status_hint.setStyleSheet("color: #7c8596;")
        sb.addWidget(self._status_pos)
        sb.addWidget(self._status_file, 1)
        sb.addPermanentWidget(self._status_hint)
        self._refresh_status_hint()

    # =========================================================================
    # Shortcut Engine
    # =========================================================================
    def _rebuild_shortcut_map(self) -> None:
        action_handlers: Dict[str, Callable[[], None]] = {
            "nav_next": self.next_photo,
            "nav_prev": self.prev_photo,
            "nav_first": lambda: self.select_index(0),
            "nav_last": lambda: self.select_index(len(self._filtered_items) - 1),
            "view_zoom_toggle": self._toggle_zoom_100,
            "view_zoom_in": lambda: self.canvas.zoom_by(1.25),
            "view_zoom_out": lambda: self.canvas.zoom_by(1.0 / 1.25),
            "view_rotate_cw": lambda: self.canvas.rotate_view(90),
            "view_rotate_ccw": lambda: self.canvas.rotate_view(-90),
            "view_grid_toggle": self._toggle_grid_view,
            "view_hud_toggle": self._toggle_hud,
            "view_clipping_toggle": self._toggle_clipping,
            "view_raw_decode_toggle": self._toggle_raw_decode,
            "view_fullscreen": self._toggle_fullscreen,
            "rate_1": lambda: self.rate_current(1),
            "rate_2": lambda: self.rate_current(2),
            "rate_3": lambda: self.rate_current(3),
            "rate_4": lambda: self.rate_current(4),
            "rate_5": lambda: self.rate_current(5),
            "rate_0": lambda: self.rate_current(0),
            "toggle_favorite": self.toggle_favorite_current,
            "toggle_transfer_mode": self._toggle_global_transfer_mode,
            "toggle_raw_jpg_pair": self._toggle_raw_jpg_pair,
            "undo_action": self.undo_last_action,
            "open_settings": lambda: self.open_settings_dialog(0),
            "reveal_in_explorer": self.reveal_current_in_explorer,
            # Develop & Masking shortcuts
            "toggle_develop_panel": self._toggle_develop_panel,
            "toggle_before_after": lambda: self._set_before_after(not self._before_only),
            "toggle_split_compare": lambda: self._set_split_compare(not self._split_compare),
            "toggle_mask_overlay": lambda: self._set_mask_overlay(not self._show_mask_overlay),
            "copy_edits": lambda: self.copy_current_edits(selective=False),
            "copy_edits_selective": lambda: self.copy_current_edits(selective=True),
            "paste_edits": lambda: self.paste_edits_to_current(),
            "batch_apply_edits": self.open_batch_apply_edits_dialog,
            "export_photo": self.open_export_dialog,
        }

        smap: Dict[str, Callable[[], None]] = {}
        for sc_def in BUILTIN_SHORTCUTS:
            handler = action_handlers.get(sc_def.action_id)
            if handler is None:
                continue
            pri, sec = self.config.get_shortcut(sc_def.action_id)
            for raw_k in (pri, sec):
                norm = normalize_shortcut_str(raw_k)
                if norm and norm not in smap:
                    smap[norm] = handler

        mode = self.config.slot_usage_mode
        for slot in self.config.target_slots:
            if not slot.enabled:
                continue
            if mode == "dual_key":
                ck = normalize_shortcut_str(slot.copy_shortcut)
                mk = normalize_shortcut_str(slot.move_shortcut)
                if ck and ck not in smap:
                    smap[ck] = lambda sid=slot.id: self._transfer_current_to_slot(sid, "copy")
                if mk and mk not in smap:
                    smap[mk] = lambda sid=slot.id: self._transfer_current_to_slot(sid, "move")
            else:
                k = normalize_shortcut_str(slot.shortcut)
                if k and k not in smap:
                    if mode == "global_mode":
                        smap[k] = lambda sid=slot.id: self._transfer_current_to_slot(
                            sid, self.config.global_transfer_action
                        )
                    else:
                        smap[k] = lambda sid=slot.id, act=slot.action: self._transfer_current_to_slot(
                            sid, act
                        )

        self._shortcut_map = smap
        self._refresh_status_hint()

    def _refresh_status_hint(self) -> None:
        nxt, _ = self.config.get_shortcut("nav_next")
        prv, _ = self.config.get_shortcut("nav_prev")
        fav, _ = self.config.get_shortcut("toggle_favorite")
        dev, _ = self.config.get_shortcut("toggle_develop_panel")
        parts = []
        if prv or nxt:
            parts.append(f"切换:{prv or '—'}/{nxt or '—'}")
        parts.append("打分:1-5")
        if fav:
            parts.append(f"收藏:{fav}")
        if dev:
            parts.append(f"调色:{dev}")
        self._status_hint.setText("  ·  ".join(parts))

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.KeyPress and self.isActiveWindow():
            if QApplication.activeModalWidget() is not None:
                return False

            focus_w = QApplication.focusWidget()
            if isinstance(focus_w, QLineEdit):
                if isinstance(event, QKeyEvent) and event.key() == Qt.Key.Key_Escape:
                    focus_w.clearFocus()
                    self.canvas.setFocus()
                    return True
                return False

            if isinstance(event, QKeyEvent):
                seq = key_event_to_portable_str(event)
                if seq and seq in self._shortcut_map:
                    self._shortcut_map[seq]()
                    return True
        return super().eventFilter(obj, event)

    # =========================================================================
    # Folder Management & Scanning
    # =========================================================================
    def add_folder_dialog(self) -> None:
        start_dir = self.config.opened_folders[-1] if self.config.opened_folders else ""
        folder = QFileDialog.getExistingDirectory(self, "选择照片文件夹", start_dir)
        if folder:
            self.add_folders([folder])

    def _on_paths_dropped(self, paths: List[str]) -> None:
        folders = []
        for p in paths:
            if os.path.isdir(p):
                folders.append(p)
            elif os.path.isfile(p):
                folders.append(str(Path(p).parent))
        if folders:
            self.add_folders(folders)

    def add_folders(self, folders: List[str]) -> None:
        changed = False
        existing_norm = {normalize_path(f) for f in self.config.opened_folders}
        for folder in folders:
            abs_f = os.path.abspath(folder)
            if not os.path.isdir(abs_f):
                continue
            nf = normalize_path(abs_f)
            if nf not in existing_norm:
                self.config.opened_folders.append(abs_f)
                existing_norm.add(nf)
                changed = True
        if changed:
            self.config.save()
        self._rescan_folders()

    def remove_folder(self, folder: str) -> None:
        nf = normalize_path(folder)
        self.config.opened_folders = [
            f for f in self.config.opened_folders if normalize_path(f) != nf
        ]
        self.config.save()
        self._rescan_folders()

    def _on_include_subfolders_changed(self, checked: bool) -> None:
        self.config.include_subfolders = checked
        self.config.save()
        self._rescan_folders()

    def _rescan_folders(self, keep_path: Optional[str] = None) -> None:
        if keep_path is None and 0 <= self._current_index < len(self._filtered_items):
            keep_path = self._filtered_items[self._current_index].primary_path

        discovered: List[Tuple[str, str, float, int]] = []
        seen_files: set[str] = set()

        for root_folder in self.config.opened_folders:
            if not os.path.isdir(root_folder):
                continue
            if self.config.include_subfolders:
                for dirpath, _, filenames in os.walk(root_folder):
                    for fn in filenames:
                        ext = os.path.splitext(fn)[1].lower()
                        if ext in SUPPORTED_EXTS:
                            fp = os.path.join(dirpath, fn)
                            nfp = normalize_path(fp)
                            if nfp in seen_files:
                                continue
                            seen_files.add(nfp)
                            try:
                                st = os.stat(fp)
                                discovered.append((fp, root_folder, st.st_mtime, st.st_size))
                            except OSError:
                                pass
            else:
                try:
                    with os.scandir(root_folder) as it:
                        for entry in it:
                            if not entry.is_file():
                                continue
                            ext = os.path.splitext(entry.name)[1].lower()
                            if ext in SUPPORTED_EXTS:
                                fp = entry.path
                                nfp = normalize_path(fp)
                                if nfp in seen_files:
                                    continue
                                seen_files.add(nfp)
                                try:
                                    st = entry.stat()
                                    discovered.append((fp, root_folder, st.st_mtime, st.st_size))
                                except OSError:
                                    pass
                except OSError:
                    pass

        all_paths = [d[0] for d in discovered]
        meta_map = self.db.get_bulk(all_paths)
        edited_keys = self.db.get_edited_keys_bulk(all_paths)

        items: List[PhotoItem] = []
        folder_counts: Dict[str, int] = {f: 0 for f in self.config.opened_folders}

        if self.config.pair_raw_jpg:
            groups: Dict[Tuple[str, str], List[Tuple[str, str, float, int]]] = {}
            for rec in discovered:
                p_obj = Path(rec[0])
                gkey = (normalize_path(str(p_obj.parent)), p_obj.stem.lower())
                groups.setdefault(gkey, []).append(rec)

            for recs in groups.values():
                nefs = [r for r in recs if Path(r[0]).suffix.lower() in SUPPORTED_RAW_EXTS]
                jpgs = [r for r in recs if Path(r[0]).suffix.lower() in SUPPORTED_JPG_EXTS]
                if nefs and jpgs:
                    nef = nefs[0]
                    jpg = jpgs[0]
                    nk1, nk2 = normalize_path(nef[0]), normalize_path(jpg[0])
                    r1, f1 = meta_map.get(nk1, (0, False))
                    r2, f2 = meta_map.get(nk2, (0, False))
                    items.append(
                        PhotoItem(
                            primary_path=nef[0],
                            folder_path=nef[1],
                            companion_path=jpg[0],
                            rating=max(r1, r2),
                            favorite=(f1 or f2),
                            has_edits=(nk1 in edited_keys or nk2 in edited_keys),
                            mtime=max(nef[2], jpg[2]),
                            file_size=nef[3],
                        )
                    )
                    folder_counts[nef[1]] = folder_counts.get(nef[1], 0) + 1
                    for extra in nefs[1:] + jpgs[1:]:
                        nk = normalize_path(extra[0])
                        r, f = meta_map.get(nk, (0, False))
                        items.append(
                            PhotoItem(
                                primary_path=extra[0],
                                folder_path=extra[1],
                                rating=r,
                                favorite=f,
                                has_edits=(nk in edited_keys),
                                mtime=extra[2],
                                file_size=extra[3],
                            )
                        )
                        folder_counts[extra[1]] = folder_counts.get(extra[1], 0) + 1
                else:
                    for rec in recs:
                        nk = normalize_path(rec[0])
                        r, f = meta_map.get(nk, (0, False))
                        items.append(
                            PhotoItem(
                                primary_path=rec[0],
                                folder_path=rec[1],
                                rating=r,
                                favorite=f,
                                has_edits=(nk in edited_keys),
                                mtime=rec[2],
                                file_size=rec[3],
                            )
                        )
                        folder_counts[rec[1]] = folder_counts.get(rec[1], 0) + 1
        else:
            for fp, root_folder, mtime, size in discovered:
                nk = normalize_path(fp)
                r, f = meta_map.get(nk, (0, False))
                items.append(
                    PhotoItem(
                        primary_path=fp,
                        folder_path=root_folder,
                        rating=r,
                        favorite=f,
                        has_edits=(nk in edited_keys),
                        mtime=mtime,
                        file_size=size,
                    )
                )
                folder_counts[root_folder] = folder_counts.get(root_folder, 0) + 1

        self._all_items = items
        self.filter_panel.set_folders(self.config.opened_folders, folder_counts)
        self._apply_filter_and_sort(keep_path=keep_path)

    # =========================================================================
    # Filtering & Sorting
    # =========================================================================
    def _apply_filter_and_sort(
        self, filter_state: Optional[FilterState] = None, keep_path: Optional[str] = None
    ) -> None:
        fs = filter_state or self.filter_panel.get_filter_state()
        if keep_path is None and 0 <= self._current_index < len(self._filtered_items):
            keep_path = self._filtered_items[self._current_index].primary_path

        filtered = [it for it in self._all_items if fs.matches(it)]

        if fs.sort_by == "name_asc":
            filtered.sort(key=lambda x: x.filename.lower())
        elif fs.sort_by == "name_desc":
            filtered.sort(key=lambda x: x.filename.lower(), reverse=True)
        elif fs.sort_by == "rating_desc":
            filtered.sort(key=lambda x: (-x.rating, not x.favorite, x.filename.lower()))
        elif fs.sort_by == "mtime_desc":
            filtered.sort(key=lambda x: (-x.mtime, x.filename.lower()))
        elif fs.sort_by == "mtime_asc":
            filtered.sort(key=lambda x: (x.mtime, x.filename.lower()))
        elif fs.sort_by == "size_desc":
            filtered.sort(key=lambda x: (-x.file_size, x.filename.lower()))

        self._filtered_items = filtered
        self.photo_model.set_items(filtered)
        self._update_filter_stats()

        if not filtered:
            self._current_index = -1
            self.canvas.set_empty()
            self.exif_panel.clear_photo()
            self._update_status_bar()
            return

        target_idx = 0
        if keep_path:
            row = self.photo_model.row_of_path(keep_path)
            if row >= 0:
                target_idx = row
            elif self._current_index >= 0:
                target_idx = min(self._current_index, len(filtered) - 1)
        self.select_index(target_idx, force_reload=True)

    def _update_filter_stats(self) -> None:
        fav_cnt = sum(1 for it in self._filtered_items if it.favorite)
        rated_cnt = sum(1 for it in self._filtered_items if it.rating > 0)
        self.filter_panel.update_stats(
            len(self._filtered_items), len(self._all_items), fav_cnt, rated_cnt
        )

    # =========================================================================
    # Navigation & Photo Loading
    # =========================================================================
    def current_item(self) -> Optional[PhotoItem]:
        if 0 <= self._current_index < len(self._filtered_items):
            return self._filtered_items[self._current_index]
        return None

    def next_photo(self) -> None:
        if not self._filtered_items:
            return
        if self._current_index + 1 < len(self._filtered_items):
            self.select_index(self._current_index + 1)
        else:
            self.canvas.show_toast("已经是最后一张照片", "#6c7587", 1200)

    def prev_photo(self) -> None:
        if not self._filtered_items:
            return
        if self._current_index > 0:
            self.select_index(self._current_index - 1)
        else:
            self.canvas.show_toast("已经是第一张照片", "#6c7587", 1200)

    def select_index(self, index: int, force_reload: bool = False) -> None:
        if not self._filtered_items:
            self._current_index = -1
            self.canvas.set_empty()
            self.exif_panel.clear_photo()
            self._update_status_bar()
            return

        index = max(0, min(index, len(self._filtered_items) - 1))
        if index == self._current_index and not force_reload:
            return

        self._current_index = index
        item = self._filtered_items[index]

        # Reset transient compare/crop overlays on photo change
        self._before_only = False
        self._split_compare = False
        self.canvas.set_compare_mode(False, False)
        self.exif_panel.develop_panel.set_compare_states(False, False)
        self.canvas.set_mask_overlay_qimage(None)

        # Load persisted EditParams for this photo
        saved_ep = self.db.get_edit(item.primary_path)
        if saved_ep is None and item.companion_path:
            saved_ep = self.db.get_edit(item.companion_path)
        self._current_edits = saved_ep if saved_ep is not None else EditParams()
        self._last_saved_edit_json = "" if self._current_edits.is_identity() else self._current_edits.to_json()
        item.has_edits = not self._current_edits.is_identity()
        self.exif_panel.develop_panel.set_edit_params(self._current_edits)
        if self._crop_edit_mode:
            self.canvas.set_crop_mode(True, self._current_edits.crop)

        self.filmstrip.select_row(index)
        self.grid_view.select_row(index)
        self._update_status_bar()

        full_raw = self.config.nef_full_decode and item.is_raw
        loaded = self.engine.request_photo(item.primary_path, full_raw=full_raw, priority=20)
        if loaded is not None:
            self._display_loaded_photo(item, loaded)
        else:
            msg = "正在进行 NEF 全量精细解码..." if full_raw else "正在加载照片..."
            self.canvas.set_loading(item, msg)
            self.exif_panel.update_rating_favorite(item.rating, item.favorite)

        # If photo has edits or Develop panel is open, ensure 16-bit float proxy is ready
        if item.has_edits or self.exif_panel.panel_mode() == "develop":
            self._ensure_proxy_for_current()

        neighbors: List[str] = []
        for delta in (1, 2, -1, 3, -2):
            ni = index + delta
            if 0 <= ni < len(self._filtered_items):
                neighbors.append(self._filtered_items[ni].primary_path)
        self.engine.prefetch_neighbors(neighbors, full_raw=self.config.nef_full_decode)

    def _on_photo_loaded(self, path: str, full_raw: bool, loaded: LoadedPhoto) -> None:
        item = self.current_item()
        if item is None or item.primary_path != path:
            return
        expected_raw = self.config.nef_full_decode and item.is_raw
        if full_raw != expected_raw:
            return
        self._display_loaded_photo(item, loaded)

    def _display_loaded_photo(self, item: PhotoItem, loaded: LoadedPhoto) -> None:
        self.canvas.set_photo(item, loaded, reset_view=True)
        self.exif_panel.set_photo_info(item, loaded.exif, loaded.histogram)
        if item.has_edits or self.exif_panel.panel_mode() == "develop":
            pair = self.proxy_cache.get(item.primary_path)
            if pair is not None:
                self._render_develop_now(use_lo_proxy=False)
            else:
                self._ensure_proxy_for_current()

    def _update_status_bar(self) -> None:
        item = self.current_item()
        if item is None:
            self._status_pos.setText(f"0 / {len(self._filtered_items)}")
            self._status_file.setText("未加载照片")
            return
        self._status_pos.setText(f"  {self._current_index + 1} / {len(self._filtered_items)}  ")
        stars = f"  {'★' * item.rating}" if item.rating else ""
        fav = "  ♥" if item.favorite else ""
        ed = "  [已调色]" if item.has_edits else ""
        self._status_file.setText(f"  [{item.format_badge}]  {item.primary_path}{stars}{fav}{ed}")

    # =========================================================================
    # Lightroom-Style Develop & Non-AI Masking Engine Integration
    # =========================================================================
    def _toggle_develop_panel(self) -> None:
        new_mode = "info" if self.exif_panel.panel_mode() == "develop" else "develop"
        self.exif_panel.set_panel_mode(new_mode)

    def _on_right_panel_mode_changed(self, mode: str) -> None:
        is_dev = mode == "develop"
        self._btn_dev_mode.setChecked(is_dev)
        if is_dev:
            if self._view_mode == "grid":
                self.set_view_mode("loupe")
            self._ensure_proxy_for_current()
            self._on_active_mask_changed(self.exif_panel.develop_panel.get_selected_mask())
        else:
            self._active_mask = None
            self.canvas.set_active_mask(None)
            self.canvas.set_show_mask_overlay(False)
            self.canvas.set_eyedropper_active(False)
            if self._crop_edit_mode:
                self._on_crop_mode_toggled(False)

    def _ensure_proxy_for_current(self) -> None:
        item = self.current_item()
        if item is None:
            return
        path = item.primary_path
        pair = self.proxy_cache.get(path)
        if pair is not None:
            self._render_develop_now(use_lo_proxy=False)
            return
        if path in self._inflight_proxies:
            return
        self._inflight_proxies.add(path)
        task = _ProxyBuildTask(path, self.proxy_cache)
        task.signals.ready.connect(self._on_proxy_ready)
        self._proxy_pool.start(task)

    def _on_proxy_ready(self, path: str, result) -> None:
        self._inflight_proxies.discard(path)
        item = self.current_item()
        if item is None or item.primary_path != path:
            return
        if isinstance(result, Exception):
            self.canvas.show_toast(f"16-bit 调色代理构建失败：{result}", "#e74c3c", 2500)
            return
        self._render_develop_now(use_lo_proxy=False)

    def _on_edits_live_changed(self, params: EditParams) -> None:
        self._current_edits = params
        if not self._live_render_timer.isActive():
            self._live_render_timer.start()

    def _run_live_develop_render(self) -> None:
        self._render_develop_now(use_lo_proxy=True)

    def _on_edits_committed(self, params: EditParams) -> None:
        self._live_render_timer.stop()
        self._current_edits = params
        self._render_develop_now(use_lo_proxy=False)
        self._save_current_edits(record_undo=True)

    def _render_develop_now(self, use_lo_proxy: bool) -> None:
        item = self.current_item()
        if item is None:
            return
        pair = self.proxy_cache.get(item.primary_path)
        if pair is None:
            self._ensure_proxy_for_current()
            return

        hi, lo = pair
        base = lo if use_lo_proxy else hi
        apply_crop = not self._crop_edit_mode

        # Render edited image
        out_f32 = render_develop_pipeline(base, self._current_edits, apply_crop=apply_crop)
        out_u8 = float_rgb_to_uint8(out_f32)
        hist, clip_qimg = compute_histogram_and_clipping(out_u8, build_clipping=True)
        qimg = uint8_rgb_to_qimage(out_u8)

        # Update Before reference (same geometry/crop so split-screen aligns 1:1!)
        if not use_lo_proxy:
            before_f32 = apply_crop_and_geometry(base, self._current_edits.crop, apply_crop_rect=apply_crop)
            self.canvas.set_before_qimage(uint8_rgb_to_qimage(float_rgb_to_uint8(before_f32)))

        self.canvas.update_rendered_qimage(qimg, clip_qimg=clip_qimg)
        self.exif_panel.histogram.set_data(hist)

        # Update translucent red mask overlay if active
        if self._show_mask_overlay and self._active_mask is not None:
            ov = render_mask_overlay_qimage(self._active_mask, out_f32)
            self.canvas.set_mask_overlay_qimage(ov)
        else:
            self.canvas.set_mask_overlay_qimage(None)

    def _save_current_edits(self, record_undo: bool) -> None:
        item = self.current_item()
        if item is None:
            return
        new_json = "" if self._current_edits.is_identity() else self._current_edits.to_json()
        old_json = self._last_saved_edit_json
        if new_json == old_json:
            return

        changes = []
        for p in item.all_paths:
            self.db.set_edit(p, self._current_edits)
            changes.append((p, old_json, new_json))
            if self.config.auto_sync_xmp:
                try:
                    write_xmp_sidecar(p, item.rating, item.favorite, edits=self._current_edits)
                except Exception:
                    pass

        self._last_saved_edit_json = new_json
        item.has_edits = bool(new_json)
        self.canvas.update_item_meta(item)
        self.photo_model.notify_item_changed(item.primary_path)
        self._update_status_bar()

        if record_undo:
            self._push_undo(
                UndoEntry(
                    kind="edit",
                    description=f"调整 {item.filename} 调色/蒙版",
                    edit_changes=changes,
                )
            )

    def _on_active_mask_changed(self, mask: Optional[MaskLayer]) -> None:
        self._active_mask = mask if self.exif_panel.panel_mode() == "develop" else None
        self.canvas.set_active_mask(self._active_mask)
        if self._show_mask_overlay:
            self._render_develop_now(use_lo_proxy=False)

    def _set_mask_overlay(self, show: bool) -> None:
        self._show_mask_overlay = show
        self.exif_panel.develop_panel.set_mask_overlay_checked(show)
        self.canvas.set_show_mask_overlay(show)
        self._render_develop_now(use_lo_proxy=False)

    def _on_canvas_mask_geometry_changed(self, live: bool) -> None:
        if live:
            self._on_edits_live_changed(self._current_edits)
        else:
            self._on_edits_committed(self._current_edits)

    def _on_canvas_color_picked(self, nx: float, ny: float) -> None:
        item = self.current_item()
        if item is None:
            return
        pair = self.proxy_cache.get(item.primary_path)
        if pair is None:
            return
        hi, _ = pair
        base = apply_crop_and_geometry(hi, self._current_edits.crop, apply_crop_rect=(not self._crop_edit_mode))
        h, w = base.shape[:2]
        ix = max(0, min(w - 1, int(round(nx * (w - 1)))))
        iy = max(0, min(h - 1, int(round(ny * (h - 1)))))
        # Average a small 5x5 patch for stable color picking
        patch = base[max(0, iy - 2) : min(h, iy + 3), max(0, ix - 2) : min(w, ix + 3)]
        mean_rgb = patch.mean(axis=(0, 1))
        self.exif_panel.develop_panel.set_picked_color(
            float(mean_rgb[0]), float(mean_rgb[1]), float(mean_rgb[2])
        )
        self.canvas.show_toast("已吸取目标颜色范围", "#3b7cff", 1400)

    def _on_crop_mode_toggled(self, enabled: bool) -> None:
        self._crop_edit_mode = enabled
        self.canvas.set_crop_mode(enabled, self._current_edits.crop if enabled else None)
        self._render_develop_now(use_lo_proxy=False)
        if not enabled:
            self._save_current_edits(record_undo=True)

    def _on_canvas_crop_changed(self, live: bool) -> None:
        if not live:
            self._save_current_edits(record_undo=True)

    def _set_before_after(self, enabled: bool) -> None:
        self._before_only = enabled
        if enabled:
            self._split_compare = False
        self.exif_panel.develop_panel.set_compare_states(self._before_only, self._split_compare)
        self.canvas.set_compare_mode(self._before_only, self._split_compare)

    def _set_split_compare(self, enabled: bool) -> None:
        self._split_compare = enabled
        if enabled:
            self._before_only = False
        self.exif_panel.develop_panel.set_compare_states(self._before_only, self._split_compare)
        self.canvas.set_compare_mode(self._before_only, self._split_compare)

    def _get_item_edits(self, item: PhotoItem) -> EditParams:
        cur = self.current_item()
        if cur is not None and cur.primary_path == item.primary_path:
            return self._current_edits.clone()
        ep = self.db.get_edit(item.primary_path)
        if ep is None and item.companion_path:
            ep = self.db.get_edit(item.companion_path)
        return ep if ep is not None else EditParams()

    def _update_clipboard_ui(self) -> None:
        if self._copied_edits is None:
            self._btn_tb_paste.setEnabled(False)
            self._btn_tb_paste.setToolTip("请先点击「复制参数」复制某张照片的调整")
            self.exif_panel.develop_panel.set_clipboard_status(None, 0)
        else:
            cnt = sum(1 for v in self._copied_categories.values() if v)
            self._btn_tb_paste.setEnabled(True)
            self._btn_tb_paste.setToolTip(
                f"粘贴来自「{self._copied_source_name}」的 {cnt} 项调整参数到当前照片 (Ctrl+Shift+V)"
            )
            self.exif_panel.develop_panel.set_clipboard_status(self._copied_source_name, cnt)

    def copy_current_edits(
        self, selective: bool = False, source_item: Optional[PhotoItem] = None
    ) -> None:
        item = source_item or self.current_item()
        if item is None:
            return
        ep = self._get_item_edits(item)

        if selective:
            dlg = CopySettingsDialog(
                source_name=item.filename,
                initial_categories=self._copied_categories,
                parent=self,
            )
            if dlg.exec() != CopySettingsDialog.DialogCode.Accepted:
                return
            cats = dlg.selected_categories()
            if not any(cats.values()):
                self.canvas.show_toast("未勾选任何参数类别，已取消复制", "#7c8596", 1600)
                return
            self._copied_categories = cats
        else:
            self._copied_categories = default_copy_categories(True)

        self._copied_edits = ep.clone()
        self._copied_source_name = item.filename
        self._copied_source_path = item.primary_path
        self._update_clipboard_ui()

        cnt = sum(1 for v in self._copied_categories.values() if v)
        self.canvas.show_toast(
            f"已复制「{item.filename}」的 {cnt} 类调整参数", "#3b7cff", 1800
        )

    def apply_edits_to_items(
        self,
        items: List[PhotoItem],
        source_params: EditParams,
        categories: Dict[str, bool],
        description: Optional[str] = None,
    ) -> int:
        """Apply selected categories from `source_params` onto one or more PhotoItems with full Undo."""
        if not items or not any(categories.values()):
            return 0

        changes: List[Tuple[str, str, str]] = []
        cur = self.current_item()
        cur_updated_ep: Optional[EditParams] = None

        for it in items:
            old_ep = self._get_item_edits(it)
            old_json = "" if old_ep.is_identity() else old_ep.to_json()
            merged = old_ep.apply_selected_from(source_params, categories)
            new_json = "" if merged.is_identity() else merged.to_json()
            if new_json == old_json:
                continue

            for p in it.all_paths:
                self.db.set_edit(p, merged)
                changes.append((p, old_json, new_json))
                if self.config.auto_sync_xmp:
                    try:
                        write_xmp_sidecar(p, it.rating, it.favorite, edits=merged)
                    except Exception:
                        pass

            it.has_edits = bool(new_json)
            self.photo_model.notify_item_changed(it.primary_path)
            if cur is not None and cur.primary_path == it.primary_path:
                cur_updated_ep = merged

        if cur_updated_ep is not None and cur is not None:
            self._current_edits = cur_updated_ep
            self._last_saved_edit_json = (
                "" if cur_updated_ep.is_identity() else cur_updated_ep.to_json()
            )
            self.exif_panel.develop_panel.set_edit_params(self._current_edits)
            self.canvas.update_item_meta(cur)
            self._update_status_bar()
            self._ensure_proxy_for_current()

        if changes:
            desc = description or f"粘贴调整参数到 {len(items)} 张照片"
            self._push_undo(UndoEntry(kind="edit", description=desc, edit_changes=changes))

        return len(items)

    def paste_edits_to_current(self, target_item: Optional[PhotoItem] = None) -> None:
        item = target_item or self.current_item()
        if item is None:
            return
        if self._copied_edits is None:
            self.canvas.show_toast("剪贴板为空，请先点击「复制参数」", "#7c8596", 1700)
            return

        self.apply_edits_to_items(
            [item],
            self._copied_edits,
            self._copied_categories,
            description=f"粘贴参数到 {item.filename}",
        )
        self.canvas.show_toast(
            f"已将「{self._copied_source_name}」的调整参数应用到 {item.filename}", "#2ecc71", 1800
        )

    def open_batch_apply_edits_dialog(self) -> None:
        if not self._filtered_items:
            return
        # If clipboard is empty, automatically copy from current photo so 1-click works smoothly
        if self._copied_edits is None:
            cur = self.current_item()
            if cur is None:
                return
            self.copy_current_edits(selective=False, source_item=cur)
        assert self._copied_edits is not None

        dlg = ApplyEditsDialog(
            source_name=self._copied_source_name,
            source_path=self._copied_source_path,
            copied_params=self._copied_edits,
            copied_categories=self._copied_categories,
            candidate_items=self._filtered_items,
            parent=self,
        )
        if dlg.exec() != ApplyEditsDialog.DialogCode.Accepted:
            return

        targets = dlg.selected_items()
        cats = dlg.selected_categories()
        if not targets or not any(cats.values()):
            return

        self.apply_edits_to_items(
            targets,
            self._copied_edits,
            cats,
            description=f"批量应用「{self._copied_source_name}」参数到 {len(targets)} 张照片",
        )
        self.canvas.show_toast(
            f"已将调整参数批量应用到 {len(targets)} 张照片（支持 Ctrl+Z 撤销）", "#2ecc71", 2400
        )

    def _copy_edits_by_row(self, row: int, selective: bool) -> None:
        it = self.photo_model.item_at(row)
        if it is not None:
            self.copy_current_edits(selective=selective, source_item=it)

    def _paste_edits_by_row(self, row: int) -> None:
        it = self.photo_model.item_at(row)
        if it is not None:
            self.paste_edits_to_current(target_item=it)

    def _reset_edits_by_row(self, row: int) -> None:
        it = self.photo_model.item_at(row)
        if it is None:
            return
        self.apply_edits_to_items(
            [it],
            EditParams(),
            default_copy_categories(True),
            description=f"重置 {it.filename} 全部调色",
        )
        self.canvas.show_toast(f"已重置 {it.filename} 的全部调整参数", "#7c8596", 1600)

    def _save_user_preset(self, name: str) -> None:
        self.db.save_preset(name, self._current_edits)
        self.exif_panel.develop_panel.set_user_presets(self.db.list_presets())
        self.canvas.show_toast(f"已保存预设：{name}", "#3b7cff", 1800)

    def _delete_user_preset(self, name: str) -> None:
        self.db.delete_preset(name)
        self.exif_panel.develop_panel.set_user_presets(self.db.list_presets())
        self.canvas.show_toast(f"已删除预设：{name}", "#7c8596", 1500)

    def open_export_dialog(self) -> None:
        item = self.current_item()
        if item is None:
            self.canvas.show_toast("请先打开照片文件夹", "#7c8596", 1600)
            return
        dlg = ExportDialog(
            current_item=item,
            filtered_items=self._filtered_items,
            edits_lookup=self.db.get_edit,
            parent=self,
        )
        dlg.exec()

    # =========================================================================
    # Rating & Favorite Actions
    # =========================================================================
    def rate_current(self, stars: int) -> None:
        item = self.current_item()
        if item is None:
            return
        stars = max(0, min(5, int(stars)))
        if item.rating == stars:
            if stars > 0 and self.config.auto_advance_on_rate:
                self.next_photo()
            return

        self._apply_meta_to_item(item, stars, item.favorite, record_undo=True)
        if stars == 0:
            self.canvas.show_toast("已清除星级评分", "#7c8596", 1300)
        else:
            self.canvas.show_toast(f"已评 {'★' * stars} ({stars} 星)", "#f5b942", 1300)

        if stars > 0 and self.config.auto_advance_on_rate:
            self.next_photo()

    def toggle_favorite_current(self) -> None:
        item = self.current_item()
        if item is None:
            return
        new_fav = not item.favorite
        self._apply_meta_to_item(item, item.rating, new_fav, record_undo=True)
        if new_fav:
            self.canvas.show_toast("♥ 已添加到收藏", "#ff5c7a", 1300)
        else:
            self.canvas.show_toast("♡ 已取消收藏", "#7c8596", 1300)

    def _apply_meta_to_item(
        self, item: PhotoItem, new_rating: int, new_fav: bool, record_undo: bool
    ) -> None:
        changes = []
        for p in item.all_paths:
            old_r, old_f = self.db.get(p)
            changes.append((p, old_r, old_f, new_rating, new_fav))
            self.db.set_meta(p, new_rating, new_fav)
            if self.config.auto_sync_xmp:
                try:
                    write_xmp_sidecar(p, new_rating, new_fav, edits=self._current_edits)
                except Exception:
                    pass

        item.rating = new_rating
        item.favorite = new_fav

        if record_undo:
            self._push_undo(
                UndoEntry(
                    kind="meta",
                    description=f"修改 {item.filename} 评分/收藏",
                    meta_changes=changes,
                )
            )

        self.canvas.update_item_meta(item)
        self.exif_panel.update_rating_favorite(item.rating, item.favorite)
        self.photo_model.notify_item_changed(item.primary_path)
        self._update_filter_stats()
        self._update_status_bar()

    # =========================================================================
    # Quick Copy / Move to Target Folder Slots + Batch Transfer
    # =========================================================================
    def _find_slot(self, slot_id: str) -> Optional[TargetFolderSlot]:
        for s in self.config.target_slots:
            if s.id == slot_id:
                return s
        return None

    def _transfer_current_to_slot(self, slot_id: str, action: str) -> None:
        item = self.current_item()
        if item is None:
            return
        slot = self._find_slot(slot_id)
        if slot is None:
            return
        if not slot.path.strip():
            self.canvas.show_toast(f"请先为「{slot.name}」指定目标文件夹", "#e67e22", 2200)
            self.open_settings_dialog(1)
            return

        try:
            records, warnings = execute_transfer(
                item.all_paths,
                slot.path,
                action=action,
                conflict_policy=self.config.conflict_policy,
                db=self.db,
            )
        except Exception as exc:
            QMessageBox.critical(self, "文件操作失败", str(exc))
            return

        if not records:
            msg = warnings[0] if warnings else "未执行文件操作"
            self.canvas.show_toast(msg, "#e67e22", 2200)
            return

        act_cn = "复制" if action == "copy" else "移动"
        pair_tag = " (+配对文件)" if len(records) > 1 else ""
        desc = f"{act_cn} {item.filename}{pair_tag} → {slot.name}"
        self._push_undo(UndoEntry(kind="transfer", description=desc, records=records))

        accent = "#2ecc71" if action == "copy" else "#f39c12"
        self.canvas.show_toast(f"已{desc}", accent, 2000)

        if action == "move":
            for p in item.all_paths:
                self.engine.invalidate_path(p)
                self.proxy_cache.invalidate(p)
            old_idx = self._current_index
            self._all_items = [it for it in self._all_items if it.primary_path != item.primary_path]
            self._filtered_items = [
                it for it in self._filtered_items if it.primary_path != item.primary_path
            ]
            self.photo_model.set_items(self._filtered_items)
            self._update_folder_counts_ui()
            self._update_filter_stats()
            if self._filtered_items:
                next_idx = min(old_idx, len(self._filtered_items) - 1)
                self._current_index = -1
                self.select_index(next_idx, force_reload=True)
            else:
                self._current_index = -1
                self.canvas.set_empty()
                self.exif_panel.clear_photo()
                self._update_status_bar()
        elif action == "copy" and self.config.auto_advance_on_copy:
            self.next_photo()

    def _update_folder_counts_ui(self) -> None:
        counts: Dict[str, int] = {f: 0 for f in self.config.opened_folders}
        for it in self._all_items:
            counts[it.folder_path] = counts.get(it.folder_path, 0) + 1
        self.filter_panel.set_folders(self.config.opened_folders, counts)

    def _batch_transfer_filtered(self, action: str) -> None:
        if not self._filtered_items:
            return
        act_cn = "复制" if action == "copy" else "移动"
        dest = QFileDialog.getExistingDirectory(
            self, f"选择批量{act_cn}的目标文件夹（共 {len(self._filtered_items)} 张）"
        )
        if not dest:
            return

        if action == "move":
            reply = QMessageBox.question(
                self,
                "确认批量移动",
                f"确定要将当前筛选出的 {len(self._filtered_items)} 张照片移动到以下文件夹吗？\n{dest}\n（操作后可通过 Ctrl+Z 撤销）",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        all_records = []
        all_warnings = []
        for item in list(self._filtered_items):
            try:
                recs, warns = execute_transfer(
                    item.all_paths,
                    dest,
                    action=action,
                    conflict_policy=self.config.conflict_policy,
                    db=self.db,
                )
                all_records.extend(recs)
                all_warnings.extend(warns)
            except Exception as exc:
                all_warnings.append(f"{item.filename}: {exc}")

        if all_records:
            desc = f"批量{act_cn} {len(all_records)} 个文件 → {Path(dest).name}"
            self._push_undo(UndoEntry(kind="transfer", description=desc, records=all_records))
            self.canvas.show_toast(f"已完成：{desc}", "#2ecc71", 2600)
            if action == "move":
                self._rescan_folders()
        else:
            QMessageBox.information(
                self,
                f"批量{act_cn}结果",
                "未处理任何文件。\n" + ("\n".join(all_warnings[:8]) if all_warnings else ""),
            )

    def _batch_export_xmp_filtered(self) -> None:
        if not self._filtered_items:
            return
        exported = 0
        for item in self._filtered_items:
            ep = self.db.get_edit(item.primary_path)
            has_ed = ep is not None and not ep.is_identity()
            if item.rating == 0 and not item.favorite and not has_ed:
                continue
            for p in item.all_paths:
                try:
                    write_xmp_sidecar(p, item.rating, item.favorite, edits=ep)
                    exported += 1
                except Exception:
                    pass
        if exported == 0:
            self.canvas.show_toast("当前筛选结果中没有已评分、收藏或调色的照片", "#7c8596", 2200)
        else:
            self.canvas.show_toast(
                f"已导出 {exported} 个 XMP 伴随文件（含星级与基础调色参数）", "#3b7cff", 2600
            )

    # =========================================================================
    # Undo Stack
    # =========================================================================
    def _push_undo(self, entry: UndoEntry) -> None:
        self._undo_stack.append(entry)
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)
        self._btn_undo.setEnabled(True)
        self._btn_undo.setToolTip(f"撤销：{entry.description}")

    def undo_last_action(self) -> None:
        if not self._undo_stack:
            self.canvas.show_toast("没有可撤销的操作", "#7c8596", 1400)
            return

        entry = self._undo_stack.pop()
        self._btn_undo.setEnabled(bool(self._undo_stack))
        if self._undo_stack:
            self._btn_undo.setToolTip(f"撤销：{self._undo_stack[-1].description}")

        if entry.kind == "transfer":
            ok, msg = undo_transfer_records(entry.records, self.db)
            if ok:
                restore_path = entry.records[0].src_path if entry.records else None
                self._rescan_folders(keep_path=restore_path)
                self.canvas.show_toast(f"已撤销：{entry.description}", "#4f8cff", 2200)
            else:
                QMessageBox.warning(self, "撤销失败", msg)

        elif entry.kind == "meta":
            for path, old_r, old_f, _, _ in entry.meta_changes:
                self.db.set_meta(path, old_r, old_f)
                if self.config.auto_sync_xmp:
                    try:
                        write_xmp_sidecar(path, old_r, old_f, edits=self.db.get_edit(path))
                    except Exception:
                        pass
            target_paths = {normalize_path(c[0]): (c[1], c[2]) for c in entry.meta_changes}
            for it in self._all_items:
                np = normalize_path(it.primary_path)
                if np in target_paths:
                    it.rating, it.favorite = target_paths[np]
                    self.photo_model.notify_item_changed(it.primary_path)
                    self.canvas.update_item_meta(it)
            cur = self.current_item()
            if cur is not None:
                self.exif_panel.update_rating_favorite(cur.rating, cur.favorite)
            self._update_filter_stats()
            self._update_status_bar()
            self.canvas.show_toast(f"已撤销：{entry.description}", "#4f8cff", 1800)

        elif entry.kind == "edit":
            changed_map: Dict[str, str] = {}
            for path, old_json, _ in entry.edit_changes:
                ep = EditParams.from_json(old_json) if old_json else EditParams()
                self.db.set_edit(path, ep)
                changed_map[normalize_path(path)] = old_json
            for it in self._all_items:
                np = normalize_path(it.primary_path)
                if np in changed_map:
                    it.has_edits = bool(changed_map[np])
                    self.photo_model.notify_item_changed(it.primary_path)
            cur = self.current_item()
            if cur is not None and normalize_path(cur.primary_path) in changed_map:
                old_j = changed_map[normalize_path(cur.primary_path)]
                self._current_edits = EditParams.from_json(old_j) if old_j else EditParams()
                self._last_saved_edit_json = old_j
                self.exif_panel.develop_panel.set_edit_params(self._current_edits)
                self._render_develop_now(use_lo_proxy=False)
                self.canvas.update_item_meta(cur)
                self._update_status_bar()
            self.canvas.show_toast(f"已撤销：{entry.description}", "#4f8cff", 1800)

    # =========================================================================
    # Toolbar & View Controls
    # =========================================================================
    def set_view_mode(self, mode: str) -> None:
        self._view_mode = mode
        is_grid = mode == "grid"
        self.view_stack.setCurrentWidget(self.grid_view if is_grid else self.canvas)
        self.filmstrip.setVisible((not is_grid) and self.config.filmstrip_visible)
        self._btn_loupe.setChecked(not is_grid)
        self._btn_grid.setChecked(is_grid)
        if 0 <= self._current_index < len(self._filtered_items):
            if is_grid:
                self.grid_view.select_row(self._current_index)
            else:
                self.filmstrip.select_row(self._current_index)

    def _toggle_grid_view(self) -> None:
        self.set_view_mode("grid" if self._view_mode == "loupe" else "loupe")

    def _on_grid_double_clicked(self, row: int) -> None:
        self.select_index(row)
        self.set_view_mode("loupe")

    def _toggle_zoom_100(self) -> None:
        if self._view_mode == "grid":
            self.set_view_mode("loupe")
        self.canvas.toggle_zoom_100()

    def _on_zoom_changed(self, scale: float, is_fit: bool) -> None:
        if is_fit:
            self._btn_zoom.setText("适应窗口")
        else:
            self._btn_zoom.setText(f"{int(round(scale * 100))}%")

    def _toggle_hud(self) -> None:
        self.config.show_hud_overlay = not self.config.show_hud_overlay
        self.config.save()
        self.canvas.set_show_hud(self.config.show_hud_overlay)

    def _toggle_clipping(self) -> None:
        self.config.show_clipping_overlay = not self.config.show_clipping_overlay
        self.config.save()
        self.canvas.set_show_clipping(self.config.show_clipping_overlay)
        self._btn_clip.setChecked(self.config.show_clipping_overlay)
        self.canvas.show_toast(
            "高光/阴影溢出警告：已开启" if self.config.show_clipping_overlay else "高光/阴影溢出警告：已关闭",
            "#ff6b78" if self.config.show_clipping_overlay else "#7c8596",
            1400,
        )

    def _toggle_raw_decode(self) -> None:
        self.config.nef_full_decode = not self.config.nef_full_decode
        self.config.save()
        self._sync_toolbar_state()
        self.canvas.show_toast(
            "NEF 切换到：LibRaw 全量精细解码" if self.config.nef_full_decode else "NEF 切换到：内嵌全尺寸极速预览",
            "#4f8cff",
            1800,
        )
        if self._current_index >= 0:
            self.select_index(self._current_index, force_reload=True)

    def _toggle_raw_jpg_pair(self) -> None:
        self.config.pair_raw_jpg = not self.config.pair_raw_jpg
        self.config.save()
        self._sync_toolbar_state()
        self.canvas.show_toast(
            "RAW+JPG 配对联动：已开启" if self.config.pair_raw_jpg else "RAW+JPG 配对联动：已关闭（独立浏览）",
            "#9b72ff",
            1800,
        )
        self._rescan_folders()

    def _toggle_auto_advance(self) -> None:
        self.config.auto_advance_on_rate = not self.config.auto_advance_on_rate
        self.config.save()
        self._sync_toolbar_state()

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _on_histogram_mode_changed(self, mode: str) -> None:
        self.config.histogram_mode = mode
        self.config.save()

    def _on_transfer_mode_btn_clicked(self) -> None:
        if self.config.slot_usage_mode == "global_mode":
            self._toggle_global_transfer_mode()
        else:
            self.open_settings_dialog(1)

    def _toggle_global_transfer_mode(self) -> None:
        if self.config.slot_usage_mode != "global_mode":
            self.canvas.show_toast("当前分拣方式非「全局切换模式」，可在设置中修改", "#7c8596", 2000)
            return
        self.config.global_transfer_action = (
            "move" if self.config.global_transfer_action == "copy" else "copy"
        )
        self.config.save()
        self._sync_toolbar_state()
        self._rebuild_shortcut_map()
        self.exif_panel.rebuild_slots(self.config)
        is_copy = self.config.global_transfer_action == "copy"
        self.canvas.show_toast(
            "全局分拣已切换为：复制模式" if is_copy else "全局分拣已切换为：移动模式",
            "#2ecc71" if is_copy else "#f39c12",
            1700,
        )

    def _sync_toolbar_state(self) -> None:
        self._btn_clip.setChecked(self.config.show_clipping_overlay)
        self._btn_raw_mode.setChecked(self.config.nef_full_decode)
        self._btn_raw_mode.setText("NEF精细" if self.config.nef_full_decode else "NEF极速")
        self._btn_pair.setChecked(self.config.pair_raw_jpg)
        self._btn_auto_adv.setChecked(self.config.auto_advance_on_rate)
        self._btn_dev_mode.setChecked(self.exif_panel.panel_mode() == "develop")

        mode = self.config.slot_usage_mode
        if mode == "global_mode":
            is_copy = self.config.global_transfer_action == "copy"
            self._btn_transfer_mode.setObjectName("CopyModeBtn" if is_copy else "MoveModeBtn")
            self._btn_transfer_mode.setText("分拣：复制模式" if is_copy else "分拣：移动模式")
        elif mode == "per_slot":
            self._btn_transfer_mode.setObjectName("ToggleChip")
            self._btn_transfer_mode.setText("分拣：每槽位独立")
        else:
            self._btn_transfer_mode.setObjectName("ToggleChip")
            self._btn_transfer_mode.setText("分拣：双键直达")

        self._btn_transfer_mode.style().unpolish(self._btn_transfer_mode)
        self._btn_transfer_mode.style().polish(self._btn_transfer_mode)

    def reveal_current_in_explorer(self) -> None:
        item = self.current_item()
        if item is None:
            return
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(item.primary_path)])
        else:
            os.startfile(item.folder_path)  # type: ignore

    # =========================================================================
    # Settings Dialog
    # =========================================================================
    def open_settings_dialog(self, initial_tab: int = 0) -> None:
        old_pair = self.config.pair_raw_jpg
        old_sub = self.config.include_subfolders
        old_raw = self.config.nef_full_decode

        dlg = SettingsDialog(self.config, initial_tab=initial_tab, parent=self)
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            self.config = dlg.get_config()
            self.config.save()
            self.canvas.set_show_hud(self.config.show_hud_overlay)
            self._sync_toolbar_state()
            self._rebuild_shortcut_map()
            self.exif_panel.rebuild_slots(self.config)
            self.canvas.show_toast("设置与快捷键已保存生效", "#3b7cff", 1800)

            if self.config.pair_raw_jpg != old_pair or self.config.include_subfolders != old_sub:
                self._rescan_folders()
            elif self.config.nef_full_decode != old_raw and self._current_index >= 0:
                self.select_index(self._current_index, force_reload=True)
