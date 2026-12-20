"""Full-resolution edited photo export dialog (single photo or batch filtered export)."""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
)

from ..develop_engine import export_edited_photo
from ..edit_models import EditParams
from ..models import PhotoItem


class _ExportWorker(QThread):
    progress = pyqtSignal(int, int, str)
    finished_all = pyqtSignal(int, list)

    def __init__(
        self,
        jobs: List[Tuple[str, EditParams]],
        out_dir: str,
        fmt: str,
        quality: int,
        max_edge: int,
        suffix: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._out_dir = out_dir
        self._fmt = fmt
        self._quality = quality
        self._max_edge = max_edge
        self._suffix = suffix

    def run(self) -> None:
        ok_count = 0
        errors: List[str] = []
        total = len(self._jobs)
        ext = ".png" if self._fmt == "png" else ".jpg"

        for idx, (src_path, params) in enumerate(self._jobs, start=1):
            p = Path(src_path)
            self.progress.emit(idx, total, p.name)
            dst = Path(self._out_dir) / f"{p.stem}{self._suffix}{ext}"
            n = 1
            while dst.exists():
                dst = Path(self._out_dir) / f"{p.stem}{self._suffix} ({n}){ext}"
                n += 1
            try:
                export_edited_photo(
                    src_path,
                    str(dst),
                    params,
                    fmt=self._fmt,
                    jpg_quality=self._quality,
                    max_long_edge=self._max_edge,
                )
                ok_count += 1
            except Exception as exc:
                errors.append(f"{p.name}: {exc}")

        self.finished_all.emit(ok_count, errors)


class ExportDialog(QDialog):
    """Export current or all filtered photos with full-res 16-bit NEF rendering."""

    def __init__(
        self,
        current_item: PhotoItem,
        filtered_items: List[PhotoItem],
        edits_lookup,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("导出修后成片 — PhotoCull")
        self.resize(500, 320)
        self._current_item = current_item
        self._filtered_items = filtered_items
        self._edits_lookup = edits_lookup
        self._worker = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        # Scope
        scope_row = QHBoxLayout()
        self._rb_current = QRadioButton(f"仅导出当前照片 ({current_item.filename})")
        self._rb_current.setChecked(True)
        self._rb_filtered = QRadioButton(f"批量导出当前筛选结果 ({len(filtered_items)} 张)")
        scope_row.addWidget(self._rb_current)
        scope_row.addWidget(self._rb_filtered)
        layout.addLayout(scope_row)

        # Destination folder
        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("输出目录："))
        default_out = str(Path(current_item.folder_path) / "PhotoCull_Export")
        self._dir_edit = QLineEdit(default_out)
        btn_browse = QPushButton("浏览")
        btn_browse.clicked.connect(self._browse)
        dir_row.addWidget(self._dir_edit, 1)
        dir_row.addWidget(btn_browse)
        layout.addLayout(dir_row)

        # Format & Quality
        fmt_row = QHBoxLayout()
        fmt_row.addWidget(QLabel("导出格式："))
        self._fmt_cb = QComboBox()
        self._fmt_cb.addItem("JPEG (.jpg)", "jpg")
        self._fmt_cb.addItem("PNG 无损 (.png)", "png")
        fmt_row.addWidget(self._fmt_cb, 1)

        fmt_row.addWidget(QLabel("JPG 质量："))
        self._qual_spin = QSpinBox()
        self._qual_spin.setRange(60, 100)
        self._qual_spin.setValue(94)
        self._qual_spin.setSuffix("%")
        fmt_row.addWidget(self._qual_spin)
        layout.addLayout(fmt_row)

        # Resize & Suffix
        opt_row = QHBoxLayout()
        opt_row.addWidget(QLabel("长边限制(0=原尺寸)："))
        self._edge_spin = QSpinBox()
        self._edge_spin.setRange(0, 16000)
        self._edge_spin.setSingleStep(500)
        self._edge_spin.setValue(0)
        self._edge_spin.setSuffix(" px")
        opt_row.addWidget(self._edge_spin)

        opt_row.addWidget(QLabel("文件名后缀："))
        self._suffix_edit = QLineEdit("_edit")
        self._suffix_edit.setFixedWidth(90)
        opt_row.addWidget(self._suffix_edit)
        layout.addLayout(opt_row)

        # Progress bar
        self._status_lbl = QLabel("导出时将对原图进行全分辨率 16-bit 渲染（绝不改动原文件）。")
        self._status_lbl.setObjectName("MutedLabel")
        layout.addWidget(self._status_lbl)

        self._progress = QProgressBar()
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        layout.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()
        self._btn_cancel = QPushButton("关闭")
        self._btn_cancel.clicked.connect(self.reject)
        self._btn_export = QPushButton("开始导出")
        self._btn_export.setObjectName("PrimaryButton")
        self._btn_export.clicked.connect(self._start_export)
        btns.addWidget(self._btn_cancel)
        btns.addWidget(self._btn_export)
        layout.addLayout(btns)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择导出文件夹", self._dir_edit.text())
        if d:
            self._dir_edit.setText(d)

    def _start_export(self) -> None:
        out_dir = self._dir_edit.text().strip()
        if not out_dir:
            QMessageBox.warning(self, "提示", "请先选择输出目录")
            return

        items = [self._current_item] if self._rb_current.isChecked() else list(self._filtered_items)
        jobs: List[Tuple[str, EditParams]] = []
        for it in items:
            ep = self._edits_lookup(it.primary_path) or EditParams()
            jobs.append((it.primary_path, ep.clone()))

        self._btn_export.setEnabled(False)
        self._btn_cancel.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setRange(0, len(jobs))
        self._progress.setValue(0)

        self._worker = _ExportWorker(
            jobs=jobs,
            out_dir=out_dir,
            fmt=self._fmt_cb.currentData(),
            quality=self._qual_spin.value(),
            max_edge=self._edge_spin.value(),
            suffix=self._suffix_edit.text(),
            parent=self,
        )
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_all.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, idx: int, total: int, name: str) -> None:
        self._progress.setValue(idx - 1)
        self._status_lbl.setText(f"正在全分辨率渲染 ({idx}/{total})：{name}")

    def _on_finished(self, ok_count: int, errors: list) -> None:
        self._progress.setValue(self._progress.maximum())
        self._btn_export.setEnabled(True)
        self._btn_cancel.setEnabled(True)
        if errors:
            QMessageBox.warning(
                self,
                "导出完成（部分失败）",
                f"成功导出 {ok_count} 张，失败 {len(errors)} 张：\n" + "\n".join(errors[:6]),
            )
        else:
            QMessageBox.information(
                self,
                "导出成功",
                f"已成功全分辨率导出 {ok_count} 张成片至：\n{self._dir_edit.text()}",
            )
            self.accept()
