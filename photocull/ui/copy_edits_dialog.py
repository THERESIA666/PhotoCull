"""Dialogs for Lightroom-style selective Copy Settings and multi-photo Batch Paste / Apply."""

from __future__ import annotations

from typing import Dict, List, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from ..edit_models import EDIT_CATEGORY_DEFS, EditParams, default_copy_categories
from ..models import PhotoItem


class CopySettingsDialog(QDialog):
    """Choose which adjustment categories to copy from a photo (Lightroom Copy Settings style)."""

    def __init__(
        self,
        source_name: str,
        initial_categories: Optional[Dict[str, bool]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择性复制调整参数 — PhotoCull")
        self.resize(440, 390)

        cats = dict(initial_categories) if initial_categories else default_copy_categories(True)
        self._checks: Dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hdr = QLabel(f"从照片「{source_name}」复制以下调整项：")
        hdr.setStyleSheet("font-weight: 600; font-size: 13px; color: #f0f4fa;")
        layout.addWidget(hdr)

        quick_row = QHBoxLayout()
        btn_all = QPushButton("全选")
        btn_no_crop = QPushButton("全选（不含裁剪）")
        btn_none = QPushButton("全不选")
        btn_all.clicked.connect(lambda: self._set_all(True))
        btn_no_crop.clicked.connect(self._set_no_crop)
        btn_none.clicked.connect(lambda: self._set_all(False))
        quick_row.addWidget(btn_all)
        quick_row.addWidget(btn_no_crop)
        quick_row.addWidget(btn_none)
        quick_row.addStretch()
        layout.addLayout(quick_row)

        card = QFrame()
        card.setObjectName("SectionCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(8)
        for key, title, desc in EDIT_CATEGORY_DEFS:
            cb = QCheckBox(f"{title}  （{desc}）")
            cb.setChecked(cats.get(key, True))
            self._checks[key] = cb
            cl.addWidget(cb)
        layout.addWidget(card)

        layout.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("复制所选参数")
        ok.setObjectName("PrimaryButton")
        ok.clicked.connect(self.accept)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        layout.addLayout(btns)

    def _set_all(self, checked: bool) -> None:
        for cb in self._checks.values():
            cb.setChecked(checked)

    def _set_no_crop(self) -> None:
        for k, cb in self._checks.items():
            cb.setChecked(k != "crop")

    def selected_categories(self) -> Dict[str, bool]:
        return {k: cb.isChecked() for k, cb in self._checks.items()}


class ApplyEditsDialog(QDialog):
    """Apply copied adjustments to any chosen subset of other photos, with selective category checkboxes."""

    def __init__(
        self,
        source_name: str,
        source_path: str,
        copied_params: EditParams,
        copied_categories: Dict[str, bool],
        candidate_items: List[PhotoItem],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("将调整参数应用到其他照片 — PhotoCull")
        self.resize(740, 520)

        self._source_path = source_path
        self._items = list(candidate_items)
        self._cat_checks: Dict[str, QCheckBox] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        title = QLabel(f"参数来源：{source_name}  →  勾选要应用的目标照片与参数项")
        title.setStyleSheet("font-weight: 600; font-size: 13px; color: #f0f4fa;")
        root.addWidget(title)

        body = QHBoxLayout()
        body.setSpacing(12)

        # Left column: Target Photos checklist
        left_card = QFrame()
        left_card.setObjectName("SectionCard")
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(10, 10, 10, 10)
        ll.setSpacing(7)

        lh = QHBoxLayout()
        lt = QLabel(f"目标照片（当前筛选列表共 {len(self._items)} 张）")
        lt.setObjectName("SectionTitle")
        lh.addWidget(lt)
        lh.addStretch()
        ll.addLayout(lh)

        sel_row = QHBoxLayout()
        sel_row.setSpacing(4)
        b_all = QPushButton("全选")
        b_other = QPushButton("除源图外全选")
        b_fav = QPushButton("仅收藏")
        b_none = QPushButton("清空")
        for b in (b_all, b_other, b_fav, b_none):
            b.setStyleSheet("padding: 3px 6px; min-width: 0px; font-size: 11px;")
        b_all.clicked.connect(lambda: self._select_photos("all"))
        b_other.clicked.connect(lambda: self._select_photos("others"))
        b_fav.clicked.connect(lambda: self._select_photos("fav"))
        b_none.clicked.connect(lambda: self._select_photos("none"))
        sel_row.addWidget(b_all)
        sel_row.addWidget(b_other)
        sel_row.addWidget(b_fav)
        sel_row.addWidget(b_none)
        ll.addLayout(sel_row)

        self._photo_list = QListWidget()
        for it in self._items:
            stars = f"  {'★' * it.rating}" if it.rating else ""
            fav = "  ♥" if it.favorite else ""
            src_tag = "  [参数来源]" if it.primary_path == source_path else ""
            li = QListWidgetItem(f"{it.filename}  [{it.format_badge}]{stars}{fav}{src_tag}")
            li.setData(Qt.ItemDataRole.UserRole, it)
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            # Default: check all other photos except the source photo itself
            is_other = it.primary_path != source_path
            li.setCheckState(Qt.CheckState.Checked if is_other else Qt.CheckState.Unchecked)
            self._photo_list.addItem(li)
        self._photo_list.itemChanged.connect(self._update_count_label)
        ll.addWidget(self._photo_list, 1)

        self._count_lbl = QLabel("")
        self._count_lbl.setObjectName("MutedLabel")
        ll.addWidget(self._count_lbl)

        body.addWidget(left_card, 3)

        # Right column: Categories checklist
        right_card = QFrame()
        right_card.setObjectName("SectionCard")
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(10, 10, 10, 10)
        rl.setSpacing(8)

        rt = QLabel("要粘贴的调整项")
        rt.setObjectName("SectionTitle")
        rl.addWidget(rt)

        cat_btns = QHBoxLayout()
        c_all = QPushButton("全选")
        c_nc = QPushButton("不含裁剪")
        c_all.setStyleSheet("padding: 3px 6px; min-width: 0px; font-size: 11px;")
        c_nc.setStyleSheet("padding: 3px 6px; min-width: 0px; font-size: 11px;")
        c_all.clicked.connect(lambda: [cb.setChecked(True) for cb in self._cat_checks.values()])
        c_nc.clicked.connect(
            lambda: [cb.setChecked(k != "crop") for k, cb in self._cat_checks.items()]
        )
        cat_btns.addWidget(c_all)
        cat_btns.addWidget(c_nc)
        cat_btns.addStretch()
        rl.addLayout(cat_btns)

        for key, label, desc in EDIT_CATEGORY_DEFS:
            cb = QCheckBox(f"{label}")
            cb.setToolTip(desc)
            cb.setChecked(copied_categories.get(key, True))
            self._cat_checks[key] = cb
            rl.addWidget(cb)

        rl.addStretch()
        tip = QLabel("支持 Ctrl+Z 一键撤销整批粘贴。")
        tip.setObjectName("MutedLabel")
        tip.setWordWrap(True)
        rl.addWidget(tip)

        body.addWidget(right_card, 2)
        root.addLayout(body, 1)

        # Footer
        footer = QHBoxLayout()
        footer.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        self._apply_btn = QPushButton("应用参数到所选照片")
        self._apply_btn.setObjectName("PrimaryButton")
        self._apply_btn.clicked.connect(self.accept)
        footer.addWidget(cancel)
        footer.addWidget(self._apply_btn)
        root.addLayout(footer)

        self._update_count_label()

    def _select_photos(self, mode: str) -> None:
        self._photo_list.blockSignals(True)
        try:
            for i in range(self._photo_list.count()):
                li = self._photo_list.item(i)
                it: PhotoItem = li.data(Qt.ItemDataRole.UserRole)
                if mode == "all":
                    chk = True
                elif mode == "others":
                    chk = it.primary_path != self._source_path
                elif mode == "fav":
                    chk = it.favorite
                else:
                    chk = False
                li.setCheckState(Qt.CheckState.Checked if chk else Qt.CheckState.Unchecked)
        finally:
            self._photo_list.blockSignals(False)
        self._update_count_label()

    def _update_count_label(self) -> None:
        n = len(self.selected_items())
        self._count_lbl.setText(f"已选择 {n} 张照片")
        self._apply_btn.setEnabled(n > 0)

    def selected_items(self) -> List[PhotoItem]:
        out: List[PhotoItem] = []
        for i in range(self._photo_list.count()):
            li = self._photo_list.item(i)
            if li.checkState() == Qt.CheckState.Checked:
                out.append(li.data(Qt.ItemDataRole.UserRole))
        return out

    def selected_categories(self) -> Dict[str, bool]:
        return {k: cb.isChecked() for k, cb in self._cat_checks.items()}
