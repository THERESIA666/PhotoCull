"""Data models for photos, filters, sorting, and metadata."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set


SUPPORTED_JPG_EXTS = {".jpg", ".jpeg"}
SUPPORTED_PNG_EXTS = {".png"}
SUPPORTED_RAW_EXTS = {".nef"}
SUPPORTED_EXTS = SUPPORTED_JPG_EXTS | SUPPORTED_PNG_EXTS | SUPPORTED_RAW_EXTS


@dataclass
class ExifInfo:
    """Extracted camera, lens, and exposure metadata."""

    make: str = ""
    model: str = ""
    lens: str = ""
    focal_length: str = ""
    focal_length_35mm: str = ""
    aperture: str = ""
    shutter_speed: str = ""
    iso: str = ""
    exposure_bias: str = ""
    exposure_program: str = ""
    metering_mode: str = ""
    white_balance: str = ""
    flash: str = ""
    date_taken: str = ""
    width: int = 0
    height: int = 0
    orientation: int = 1
    file_size: int = 0
    extra: Dict[str, str] = field(default_factory=dict)

    @property
    def camera_display(self) -> str:
        if self.make and self.model:
            make_first = self.make.split()[0].lower()
            if self.model.lower().startswith(self.make.lower()) or self.model.lower().startswith(make_first):
                return self.model
            return f"{self.make} {self.model}"
        return self.model or self.make or "未知相机"

    @property
    def resolution_display(self) -> str:
        if self.width > 0 and self.height > 0:
            mp = (self.width * self.height) / 1_000_000.0
            return f"{self.width} × {self.height} ({mp:.1f} MP)"
        return "—"

    @property
    def file_size_display(self) -> str:
        size = self.file_size
        if size <= 0:
            return "—"
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024 or unit == "GB":
                return f"{size:.1f} {unit}" if unit != "B" else f"{size} B"
            size /= 1024.0
        return "—"


@dataclass
class PhotoItem:
    """Represents a viewable photo (standalone JPG/NEF or paired RAW+JPG)."""

    primary_path: str
    folder_path: str
    companion_path: Optional[str] = None  # Paired JPG when primary is NEF (or vice versa)
    rating: int = 0                       # 0 = unrated, 1-5 stars
    favorite: bool = False
    has_edits: bool = False
    mtime: float = 0.0
    file_size: int = 0
    date_taken: str = ""

    @property
    def all_paths(self) -> List[str]:
        if self.companion_path:
            return [self.primary_path, self.companion_path]
        return [self.primary_path]

    @property
    def filename(self) -> str:
        return Path(self.primary_path).name

    @property
    def stem(self) -> str:
        return Path(self.primary_path).stem

    @property
    def ext(self) -> str:
        return Path(self.primary_path).suffix.lower()

    @property
    def is_raw(self) -> bool:
        return self.ext in SUPPORTED_RAW_EXTS

    @property
    def is_png(self) -> bool:
        return self.ext in SUPPORTED_PNG_EXTS

    @property
    def is_jpg(self) -> bool:
        return self.ext in SUPPORTED_JPG_EXTS

    @property
    def is_paired(self) -> bool:
        return self.companion_path is not None

    @property
    def format_badge(self) -> str:
        if self.is_paired:
            return "NEF+JPG"
        if self.is_raw:
            return "NEF"
        if self.is_png:
            return "PNG"
        return "JPG"

    @property
    def preview_source_path(self) -> str:
        """Fast preview path: if paired with JPG and fast mode, can still read primary or companion."""
        return self.primary_path

    def matches_format_filter(self, fmt_filter: str) -> bool:
        if fmt_filter == "all":
            return True
        if fmt_filter == "jpg":
            return self.is_jpg or self.is_paired
        if fmt_filter == "png":
            return self.is_png
        if fmt_filter == "nef":
            return self.is_raw
        return True


@dataclass
class FilterState:
    """Active photo filter and sort settings."""

    active_folders: Set[str] = field(default_factory=set)   # Empty -> all opened folders if folder list non-empty
    rating_mode: str = "all"                                # "all", "gte", "exact", "multi"
    min_rating: int = 0                                     # Used for "gte" or "exact"
    selected_ratings: Set[int] = field(default_factory=lambda: {0, 1, 2, 3, 4, 5})
    favorite_filter: str = "all"                            # "all", "fav_only", "unfav_only"
    format_filter: str = "all"                              # "all", "jpg", "nef"
    search_text: str = ""
    sort_by: str = "name_asc"                               # name_asc, name_desc, mtime_desc, mtime_asc, rating_desc, size_desc

    def matches(self, item: PhotoItem) -> bool:
        if self.active_folders and item.folder_path not in self.active_folders:
            return False

        # Rating check
        if self.rating_mode == "gte":
            if item.rating < self.min_rating:
                return False
        elif self.rating_mode == "exact":
            if item.rating != self.min_rating:
                return False
        elif self.rating_mode == "multi":
            if item.rating not in self.selected_ratings:
                return False

        # Favorite check
        if self.favorite_filter == "fav_only" and not item.favorite:
            return False
        if self.favorite_filter == "unfav_only" and item.favorite:
            return False

        # Format check
        if not item.matches_format_filter(self.format_filter):
            return False

        # Filename search
        if self.search_text:
            q = self.search_text.strip().lower()
            if q and q not in item.filename.lower():
                return False

        return True
