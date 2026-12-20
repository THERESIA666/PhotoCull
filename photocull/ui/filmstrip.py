"""Lazy-loaded Filmstrip and Grid Thumbnail view with custom darkroom delegate."""

from __future__ import annotations

from typing import Dict, List, Optional

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QContextMenuEvent, QFont, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QListView, QMenu, QStyledItemDelegate, QStyle, QStyleOptionViewItem

from ..image_engine import ImageEngine
from ..models import PhotoItem


class PhotoListModel(QAbstractListModel):
    """Lightweight model wrapping the currently filtered list of PhotoItems."""

    def __init__(self, engine: ImageEngine, parent=None) -> None:
        super().__init__(parent)
        self._engine = engine
        self._items: List[PhotoItem] = []
        self._path_to_row: Dict[str, int] = {}
        self._pixmaps: Dict[str, QPixmap] = {}
        self._engine.thumb_loaded.connect(self._on_thumb_loaded)

    def set_items(self, items: List[PhotoItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self._path_to_row = {it.primary_path: idx for idx, it in enumerate(self._items)}
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def item_at(self, row: int) -> Optional[PhotoItem]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def row_of_path(self, path: str) -> int:
        return self._path_to_row.get(path, -1)

    def notify_item_changed(self, path: str) -> None:
        row = self._path_to_row.get(path, -1)
        if row >= 0:
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item = self._items[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return item
        if role == Qt.ItemDataRole.DisplayRole:
            return item.filename
        if role == Qt.ItemDataRole.ToolTipRole:
            stars = "★" * item.rating if item.rating else "未评分"
            fav = " · ♥ 已收藏" if item.favorite else ""
            return f"{item.filename} [{item.format_badge}]\n{stars}{fav}\n{item.folder_path}"
        return None

    def get_thumbnail_pixmap(self, item: PhotoItem) -> Optional[QPixmap]:
        path = item.primary_path
        pm = self._pixmaps.get(path)
        if pm is not None:
            return pm
        cached = self._engine.get_cached_thumb(path)
        if cached is not None and not cached.isNull():
            pm = QPixmap.fromImage(cached)
            self._pixmaps[path] = pm
            return pm
        self._engine.request_thumbnail(path, max_edge=240)
        return None

    def _on_thumb_loaded(self, path: str, qimg: QImage) -> None:
        if not qimg.isNull():
            self._pixmaps[path] = QPixmap.fromImage(qimg)
            # Keep local QPixmap dict bounded
            if len(self._pixmaps) > 500:
                oldest = next(iter(self._pixmaps))
                self._pixmaps.pop(oldest, None)
        row = self._path_to_row.get(path, -1)
        if row >= 0:
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx)


class PhotoThumbDelegate(QStyledItemDelegate):
    """Paints darkroom thumbnail cards with format badge, stars, and favorite heart."""

    def __init__(self, card_size: QSize, parent=None) -> None:
        super().__init__(parent)
        self._card_size = card_size

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return self._card_size

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        item: Optional[PhotoItem] = index.data(Qt.ItemDataRole.UserRole)
        if item is None:
            return
        model: PhotoListModel = index.model()  # type: ignore

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        # Card background & border
        bg = QColor("#252933") if selected else (QColor("#20232b") if hovered else QColor("#191b20"))
        border = QColor("#4f8cff") if selected else (QColor("#3d4352") if hovered else QColor("#2a2e38"))
        painter.setPen(QPen(border, 2.0 if selected else 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 7, 7)

        # Thumbnail image area
        img_rect = QRect(rect.left() + 5, rect.top() + 5, rect.width() - 10, rect.height() - 32)
        painter.fillRect(img_rect, QColor("#111216"))

        pm = model.get_thumbnail_pixmap(item)
        if pm is not None and not pm.isNull():
            scaled = pm.scaled(
                img_rect.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            px = img_rect.left() + (img_rect.width() - scaled.width()) // 2
            py = img_rect.top() + (img_rect.height() - scaled.height()) // 2
            painter.drawPixmap(px, py, scaled)
        else:
            painter.setPen(QColor("#525969"))
            painter.setFont(QFont("Microsoft YaHei UI", 8))
            painter.drawText(img_rect, Qt.AlignmentFlag.AlignCenter, "加载中...")

        # Format badge top-left
        badge_text = item.format_badge
        if item.is_paired:
            badge_color = QColor(145, 92, 240, 215)
        elif item.is_raw:
            badge_color = QColor(225, 130, 35, 215)
        elif item.is_png:
            badge_color = QColor(36, 168, 132, 210)
        else:
            badge_color = QColor(50, 125, 215, 200)
        bf = QFont("Consolas", 8, QFont.Weight.Bold)
        painter.setFont(bf)
        bw = painter.fontMetrics().horizontalAdvance(badge_text) + 10
        badge_rect = QRect(img_rect.left() + 4, img_rect.top() + 4, bw, 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(badge_color)
        painter.drawRoundedRect(badge_rect, 4, 4)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        # Favorite heart top-right
        if item.favorite:
            heart_rect = QRect(img_rect.right() - 22, img_rect.top() + 3, 20, 20)
            painter.setBrush(QColor(20, 22, 26, 185))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(heart_rect)
            painter.setPen(QColor("#ff5c7a"))
            painter.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.Bold))
            painter.drawText(heart_rect, Qt.AlignmentFlag.AlignCenter, "♥")

        # Edited (±) badge bottom-right of thumbnail
        if item.has_edits:
            edit_rect = QRect(img_rect.right() - 22, img_rect.bottom() - 20, 20, 18)
            painter.setBrush(QColor(40, 88, 175, 220))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(edit_rect, 4, 4)
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
            painter.drawText(edit_rect, Qt.AlignmentFlag.AlignCenter, "±")

        # Bottom strip: filename + stars
        footer_rect = QRect(rect.left() + 6, rect.bottom() - 24, rect.width() - 12, 20)
        painter.setFont(QFont("Microsoft YaHei UI", 8))
        if item.rating > 0:
            stars = "★" * item.rating
            painter.setPen(QColor("#ffc94d"))
            sw = painter.fontMetrics().horizontalAdvance(stars)
            painter.drawText(
                QRect(footer_rect.right() - sw, footer_rect.top(), sw + 2, footer_rect.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                stars,
            )
            name_rect = QRect(footer_rect.left(), footer_rect.top(), footer_rect.width() - sw - 4, footer_rect.height())
        else:
            name_rect = footer_rect

        painter.setPen(QColor("#d5dae3") if selected else QColor("#9ca5b5"))
        elided = painter.fontMetrics().elidedText(item.filename, Qt.TextElideMode.ElideMiddle, name_rect.width())
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        painter.restore()


def _show_thumb_context_menu(view: QListView, event: QContextMenuEvent) -> None:
    idx = view.indexAt(event.pos())
    if not idx.isValid():
        return
    row = idx.row()
    menu = QMenu(view)
    menu.setStyleSheet(
        """
        QMenu {
            background-color: #22252c;
            border: 1px solid #3c4252;
            padding: 4px;
            color: #e4e6eb;
        }
        QMenu::item {
            padding: 6px 18px;
            border-radius: 4px;
        }
        QMenu::item:selected {
            background-color: #3b7cff;
            color: #ffffff;
        }
        """
    )
    act_copy = menu.addAction("复制此照片全部调整参数")
    act_copy_sel = menu.addAction("选择性复制调整参数...")
    menu.addSeparator()
    act_paste = menu.addAction("粘贴参数到此照片")
    act_batch = menu.addAction("将参数应用到其他多张照片...")
    menu.addSeparator()
    act_reset = menu.addAction("重置此照片全部调色")

    chosen = menu.exec(event.globalPos())
    if chosen is act_copy:
        view.copy_edits_for_row.emit(row)
    elif chosen is act_copy_sel:
        view.copy_edits_selective_for_row.emit(row)
    elif chosen is act_paste:
        view.paste_edits_for_row.emit(row)
    elif chosen is act_batch:
        view.batch_apply_edits_requested.emit()
    elif chosen is act_reset:
        view.reset_edits_for_row.emit(row)


class PhotoFilmstripView(QListView):
    """Horizontal bottom filmstrip for fast browsing."""

    photo_selected = pyqtSignal(int)
    copy_edits_for_row = pyqtSignal(int)
    copy_edits_selective_for_row = pyqtSignal(int)
    paste_edits_for_row = pyqtSignal(int)
    batch_apply_edits_requested = pyqtSignal()
    reset_edits_for_row = pyqtSignal(int)

    def __init__(self, model: PhotoListModel, parent=None) -> None:
        super().__init__(parent)
        self.setModel(model)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(False)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QListView.SelectionMode.SingleSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setFixedHeight(124)
        self.setStyleSheet("QListView { background: #14161a; border-top: 1px solid #262932; border-radius: 0; }")

        self._delegate = PhotoThumbDelegate(QSize(136, 110), self)
        self.setItemDelegate(self._delegate)
        self.clicked.connect(lambda idx: self.photo_selected.emit(idx.row()))

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        _show_thumb_context_menu(self, event)

    def select_row(self, row: int) -> None:
        if row < 0 or row >= self.model().rowCount():
            self.clearSelection()
            return
        idx = self.model().index(row, 0)
        self.setCurrentIndex(idx)
        self.scrollTo(idx, QListView.ScrollHint.EnsureVisible)


class PhotoGridView(QListView):
    """Multi-column thumbnail grid view for overview culling."""

    photo_selected = pyqtSignal(int)
    photo_activated = pyqtSignal(int)  # Double-click -> jump to Loupe view
    copy_edits_for_row = pyqtSignal(int)
    copy_edits_selective_for_row = pyqtSignal(int)
    paste_edits_for_row = pyqtSignal(int)
    batch_apply_edits_requested = pyqtSignal()
    reset_edits_for_row = pyqtSignal(int)

    def __init__(self, model: PhotoListModel, parent=None) -> None:
        super().__init__(parent)
        self.setModel(model)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setSpacing(6)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setSelectionMode(QListView.SelectionMode.SingleSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setStyleSheet("QListView { background: #111215; border: none; padding: 8px; }")

        self._delegate = PhotoThumbDelegate(QSize(210, 178), self)
        self.setItemDelegate(self._delegate)
        self.clicked.connect(lambda idx: self.photo_selected.emit(idx.row()))
        self.doubleClicked.connect(lambda idx: self.photo_activated.emit(idx.row()))

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        _show_thumb_context_menu(self, event)

    def select_row(self, row: int) -> None:
        if row < 0 or row >= self.model().rowCount():
            self.clearSelection()
            return
        idx = self.model().index(row, 0)
        self.setCurrentIndex(idx)
        self.scrollTo(idx, QListView.ScrollHint.EnsureVisible)
