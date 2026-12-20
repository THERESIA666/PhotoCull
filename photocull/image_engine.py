"""High-speed NEF/JPG image decoding, EXIF extraction, histogram computation, and LRU caching."""

from __future__ import annotations

import io
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import exifread
import numpy as np
from PIL import ExifTags, Image, ImageOps
from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal
from PyQt6.QtGui import QImage

from .models import ExifInfo, SUPPORTED_RAW_EXTS

try:
    import rawpy
except ImportError:
    rawpy = None


@dataclass
class HistogramData:
    """256-bin RGB + Luminance histogram and exposure clipping stats."""

    r: np.ndarray
    g: np.ndarray
    b: np.ndarray
    luma: np.ndarray
    highlight_clip_pct: float = 0.0
    shadow_clip_pct: float = 0.0
    mean_luma: float = 0.0


@dataclass
class LoadedPhoto:
    """Decoded full/preview photo ready for display."""

    path: str
    qimage: QImage
    exif: ExifInfo
    histogram: HistogramData
    clipping_overlay: Optional[QImage] = None
    decode_mode: str = "fast"  # "fast" or "raw_full"
    error: str = ""


EXPOSURE_PROGRAM_MAP = {
    "0": "未定义",
    "1": "手动 (M)",
    "2": "程序自动 (P)",
    "3": "光圈优先 (A/Av)",
    "4": "快门优先 (S/Tv)",
    "5": "创意程序",
    "6": "运动模式",
    "7": "人像模式",
    "8": "风景模式",
    "Manual": "手动 (M)",
    "Program Normal": "程序自动 (P)",
    "Aperture Priority": "光圈优先 (A)",
    "Shutter Priority": "快门优先 (S)",
}

METERING_MAP = {
    "0": "未知",
    "1": "平均测光",
    "2": "中央重点测光",
    "3": "点测光",
    "4": "多点测光",
    "5": "评价/矩阵测光",
    "6": "局部测光",
    "Pattern": "评价/矩阵测光",
    "Multi-segment": "矩阵测光",
    "CenterWeightedAverage": "中央重点测光",
    "Spot": "点测光",
    "Average": "平均测光",
}


def _ratio_to_float(val) -> Optional[float]:
    """Convert exifread Ratio, PIL IFDRational, tuple, or string into float."""
    if val is None:
        return None
    if hasattr(val, "num") and hasattr(val, "den"):
        if val.den == 0:
            return None
        return float(val.num) / float(val.den)
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, (list, tuple)) and len(val) == 1:
        return _ratio_to_float(val[0])
    s = str(val).strip()
    if "/" in s:
        try:
            parts = s.split("/")
            den = float(parts[1])
            return float(parts[0]) / den if den != 0 else None
        except Exception:
            return None
    try:
        return float(s)
    except Exception:
        return None


def _format_shutter(seconds: Optional[float]) -> str:
    if seconds is None or seconds <= 0:
        return "—"
    if seconds >= 1.0:
        if abs(seconds - round(seconds)) < 0.05:
            return f"{int(round(seconds))} s"
        return f"{seconds:.1f} s"
    if seconds >= 0.3:
        return f"{seconds:.1f} s"
    inv = round(1.0 / seconds)
    if inv <= 1:
        return "1 s"
    return f"1/{inv} s"


def _format_aperture(fnum: Optional[float]) -> str:
    if fnum is None or fnum <= 0:
        return "—"
    if abs(fnum - round(fnum)) < 0.05 and fnum >= 10:
        return f"f/{int(round(fnum))}"
    return f"f/{fnum:.1f}".replace(".0", "")


def _format_ev(ev: Optional[float]) -> str:
    if ev is None:
        return "—"
    if abs(ev) < 0.01:
        return "0.0 EV"
    sign = "+" if ev > 0 else ""
    return f"{sign}{ev:.1f} EV"


def _parse_orientation(tag_val) -> int:
    if tag_val is None:
        return 1
    if isinstance(tag_val, int):
        return tag_val if 1 <= tag_val <= 8 else 1
    if hasattr(tag_val, "values") and tag_val.values:
        v = tag_val.values[0]
        if isinstance(v, int) and 1 <= v <= 8:
            return v
    s = str(tag_val).lower()
    if "90 cw" in s or s == "6":
        return 6
    if "90 ccw" in s or "270" in s or s == "8":
        return 8
    if "180" in s or s == "3":
        return 3
    return 1


def extract_exif(file_path: str) -> ExifInfo:
    """Extract camera, lens, and exposure EXIF from JPG/JPEG/NEF files."""
    info = ExifInfo()
    try:
        info.file_size = os.path.getsize(file_path)
    except OSError:
        info.file_size = 0

    tags = {}
    if Path(file_path).suffix.lower() != ".png":
        try:
            with open(file_path, "rb") as f:
                tags = exifread.process_file(f, details=False, strict=False)
        except Exception:
            tags = {}

    def get_tag(*names: str):
        for n in names:
            if n in tags:
                return tags[n]
        return None

    make_tag = get_tag("Image Make")
    model_tag = get_tag("Image Model")
    lens_tag = get_tag("EXIF LensModel", "MakerNote Lens", "MakerNote LensType")
    fl_tag = get_tag("EXIF FocalLength")
    fl35_tag = get_tag("EXIF FocalLengthIn35mmFilm")
    fnum_tag = get_tag("EXIF FNumber")
    exp_tag = get_tag("EXIF ExposureTime")
    iso_tag = get_tag("EXIF ISOSpeedRatings", "EXIF PhotographicSensitivity", "MakerNote ISOSetting")
    ev_tag = get_tag("EXIF ExposureBiasValue")
    prog_tag = get_tag("EXIF ExposureProgram")
    meter_tag = get_tag("EXIF MeteringMode")
    wb_tag = get_tag("EXIF WhiteBalance")
    flash_tag = get_tag("EXIF Flash")
    dt_tag = get_tag("EXIF DateTimeOriginal", "Image DateTime", "EXIF DateTimeDigitized")
    orient_tag = get_tag("Image Orientation")
    w_tag = get_tag("EXIF ExifImageWidth", "Image ImageWidth")
    h_tag = get_tag("EXIF ExifImageLength", "Image ImageLength")

    if make_tag:
        info.make = str(make_tag).strip()
    if model_tag:
        info.model = str(model_tag).strip()
    if lens_tag:
        info.lens = str(lens_tag).strip()

    fl_val = _ratio_to_float(fl_tag.values[0] if fl_tag and getattr(fl_tag, "values", None) else fl_tag)
    if fl_val and fl_val > 0:
        info.focal_length = f"{fl_val:.0f} mm" if abs(fl_val - round(fl_val)) < 0.1 else f"{fl_val:.1f} mm"

    fl35_val = _ratio_to_float(fl35_tag.values[0] if fl35_tag and getattr(fl35_tag, "values", None) else fl35_tag)
    if fl35_val and fl35_val > 0:
        info.focal_length_35mm = f"{int(round(fl35_val))} mm"

    fnum_val = _ratio_to_float(fnum_tag.values[0] if fnum_tag and getattr(fnum_tag, "values", None) else fnum_tag)
    if fnum_val:
        info.aperture = _format_aperture(fnum_val)

    exp_val = _ratio_to_float(exp_tag.values[0] if exp_tag and getattr(exp_tag, "values", None) else exp_tag)
    if exp_val:
        info.shutter_speed = _format_shutter(exp_val)

    if iso_tag:
        iso_s = str(iso_tag).strip()
        # Handle Nikon arrays like "[0, 400]"
        if iso_s.startswith("[") and iso_s.endswith("]"):
            parts = [p.strip() for p in iso_s[1:-1].split(",") if p.strip().isdigit() and int(p.strip()) > 0]
            iso_s = parts[-1] if parts else ""
        if iso_s:
            info.iso = f"ISO {iso_s}"

    ev_val = _ratio_to_float(ev_tag.values[0] if ev_tag and getattr(ev_tag, "values", None) else ev_tag)
    if ev_val is not None:
        info.exposure_bias = _format_ev(ev_val)

    if prog_tag:
        ps = str(prog_tag).strip()
        info.exposure_program = EXPOSURE_PROGRAM_MAP.get(ps, ps)

    if meter_tag:
        ms = str(meter_tag).strip()
        info.metering_mode = METERING_MAP.get(ms, ms)

    if wb_tag:
        ws = str(wb_tag).strip()
        info.white_balance = "自动" if "auto" in ws.lower() else ("手动" if "manual" in ws.lower() else ws)

    if flash_tag:
        fs = str(flash_tag).strip()
        info.flash = "未闪光" if "did not fire" in fs.lower() or fs == "0" else ("已闪光" if "fired" in fs.lower() else fs)

    if dt_tag:
        info.date_taken = str(dt_tag).strip()

    info.orientation = _parse_orientation(orient_tag)

    try:
        if w_tag and h_tag:
            info.width = int(str(w_tag).split()[0])
            info.height = int(str(h_tag).split()[0])
    except Exception:
        pass

    # Fallback / supplement with Pillow EXIF for standard JPEGs missing fields
    if not info.aperture or not info.shutter_speed or not info.iso or not info.model:
        try:
            with Image.open(file_path) as im:
                if info.width == 0 or info.height == 0:
                    info.width, info.height = im.size
                pil_exif = im.getexif()
                if pil_exif:
                    if not info.make and 271 in pil_exif:
                        info.make = str(pil_exif[271]).strip()
                    if not info.model and 272 in pil_exif:
                        info.model = str(pil_exif[272]).strip()
                    if info.orientation == 1 and 274 in pil_exif:
                        info.orientation = _parse_orientation(pil_exif[274])
                    if not info.date_taken and 306 in pil_exif:
                        info.date_taken = str(pil_exif[306]).strip()
                    ifd = pil_exif.get_ifd(0x8769)
                    if ifd:
                        if not info.shutter_speed and 33434 in ifd:
                            info.shutter_speed = _format_shutter(_ratio_to_float(ifd[33434]))
                        if not info.aperture and 33437 in ifd:
                            info.aperture = _format_aperture(_ratio_to_float(ifd[33437]))
                        if not info.iso and 34855 in ifd:
                            info.iso = f"ISO {ifd[34855]}"
                        if not info.exposure_bias and 37380 in ifd:
                            info.exposure_bias = _format_ev(_ratio_to_float(ifd[37380]))
                        if not info.focal_length and 37386 in ifd:
                            fl = _ratio_to_float(ifd[37386])
                            if fl:
                                info.focal_length = f"{fl:.0f} mm"
                        if not info.lens and 42036 in ifd:
                            info.lens = str(ifd[42036]).strip()
                        if not info.date_taken and 36867 in ifd:
                            info.date_taken = str(ifd[36867]).strip()
        except Exception:
            pass

    return info


def _apply_orientation(img: Image.Image, orientation: int) -> Image.Image:
    if orientation == 2:
        return img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if orientation == 3:
        return img.transpose(Image.Transpose.ROTATE_180)
    if orientation == 4:
        return img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    if orientation == 5:
        return img.transpose(Image.Transpose.TRANSPOSE)
    if orientation == 6:
        return img.transpose(Image.Transpose.ROTATE_270)
    if orientation == 7:
        return img.transpose(Image.Transpose.TRANSVERSE)
    if orientation == 8:
        return img.transpose(Image.Transpose.ROTATE_90)
    return img


def _pil_to_qimage(img: Image.Image) -> QImage:
    """Convert PIL RGB Image to an owned QImage (safe across threads)."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    arr = np.ascontiguousarray(img)
    h, w, ch = arr.shape
    bytes_per_line = ch * w
    qimg = QImage(arr.data, w, h, bytes_per_line, QImage.Format.Format_RGB888)
    return qimg.copy()  # Deep copy so QImage owns its buffer


def compute_histogram_and_clipping(
    rgb_array: np.ndarray, build_clipping: bool = True
) -> Tuple[HistogramData, Optional[QImage]]:
    """Compute 256-bin RGB+Luminance histogram and optional highlight/shadow clipping overlay."""
    h, w = rgb_array.shape[:2]
    # Subsample large images for fast histogram (<2ms)
    step = max(1, min(h, w) // 720)
    sample = rgb_array[::step, ::step]

    r_ch = sample[:, :, 0]
    g_ch = sample[:, :, 1]
    b_ch = sample[:, :, 2]

    r_hist = np.bincount(r_ch.ravel(), minlength=256).astype(np.float32)
    g_hist = np.bincount(g_ch.ravel(), minlength=256).astype(np.float32)
    b_hist = np.bincount(b_ch.ravel(), minlength=256).astype(np.float32)

    luma_f = 0.2126 * r_ch + 0.7152 * g_ch + 0.0722 * b_ch
    luma_u8 = np.clip(luma_f, 0, 255).astype(np.uint8)
    luma_hist = np.bincount(luma_u8.ravel(), minlength=256).astype(np.float32)

    total = float(sample.shape[0] * sample.shape[1]) or 1.0
    hi_mask_s = (r_ch >= 253) | (g_ch >= 253) | (b_ch >= 253)
    lo_mask_s = (r_ch <= 2) & (g_ch <= 2) & (b_ch <= 2)

    hist_data = HistogramData(
        r=r_hist,
        g=g_hist,
        b=b_hist,
        luma=luma_hist,
        highlight_clip_pct=float(np.count_nonzero(hi_mask_s)) / total * 100.0,
        shadow_clip_pct=float(np.count_nonzero(lo_mask_s)) / total * 100.0,
        mean_luma=float(np.mean(luma_f)),
    )

    clip_qimg: Optional[QImage] = None
    if build_clipping:
        # Build overlay at sample resolution (fast, scaled smoothly to canvas!)
        sh, sw = sample.shape[:2]
        overlay = np.zeros((sh, sw, 4), dtype=np.uint8)
        overlay[hi_mask_s] = (255, 48, 48, 190)   # Highlight blowout = red
        overlay[lo_mask_s] = (45, 145, 255, 190)  # Shadow crush = blue
        overlay = np.ascontiguousarray(overlay)
        clip_qimg = QImage(
            overlay.data, sw, sh, sw * 4, QImage.Format.Format_RGBA8888
        ).copy()

    return hist_data, clip_qimg


def decode_pil_image(
    file_path: str,
    full_raw: bool = False,
    nef_orientation: int = 1,
    max_edge: Optional[int] = None,
) -> Tuple[Image.Image, str]:
    """Decode JPG/JPEG/NEF into a properly oriented PIL RGB Image."""
    ext = Path(file_path).suffix.lower()

    if ext in SUPPORTED_RAW_EXTS:
        if rawpy is None:
            raise RuntimeError("未安装 rawpy 库，无法解码 NEF 文件")
        with rawpy.imread(file_path) as raw:
            if not full_raw:
                try:
                    thumb = raw.extract_thumb()
                    if thumb.format == rawpy.ThumbFormat.JPEG:
                        img = Image.open(io.BytesIO(thumb.data))
                        # Check if embedded JPEG has its own orientation tag
                        thumb_orient = 1
                        try:
                            texif = img.getexif()
                            if texif and 274 in texif:
                                thumb_orient = _parse_orientation(texif[274])
                        except Exception:
                            pass
                        if thumb_orient != 1:
                            img = ImageOps.exif_transpose(img)
                        elif nef_orientation != 1:
                            # Apply NEF main IFD orientation when embedded JPEG is unrotated
                            img = _apply_orientation(img, nef_orientation)
                        img = img.convert("RGB")
                        if max_edge and max(img.size) > max_edge:
                            img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                        return img, "fast"
                    elif thumb.format == rawpy.ThumbFormat.BITMAP:
                        img = Image.fromarray(thumb.data).convert("RGB")
                        if nef_orientation != 1:
                            img = _apply_orientation(img, nef_orientation)
                        if max_edge and max(img.size) > max_edge:
                            img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                        return img, "fast"
                except Exception:
                    # Fallback to LibRaw half-size demosaic
                    pass

            # Full RAW decode (or fallback when NEF has no embedded JPEG)
            rgb = raw.postprocess(
                use_camera_wb=True,
                half_size=(not full_raw),
                no_auto_bright=False,
                output_bps=8,
            )
            img = Image.fromarray(rgb).convert("RGB")
            if max_edge and max(img.size) > max_edge:
                img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            return img, ("raw_full" if full_raw else "raw_half")

    # Standard JPG / JPEG / PNG
    with Image.open(file_path) as im:
        img = ImageOps.exif_transpose(im)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (17, 18, 21))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            img = bg
        else:
            img = img.convert("RGB")
        if max_edge and max(img.size) > max_edge:
            img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        return img, "fast"


def load_photo_sync(file_path: str, full_raw: bool = False) -> LoadedPhoto:
    """Synchronously decode photo, extract EXIF, and compute histogram."""
    exif = extract_exif(file_path)
    try:
        pil_img, mode = decode_pil_image(file_path, full_raw=full_raw, nef_orientation=exif.orientation)
        # Update dimensions from actual decoded image if EXIF lacked them
        if exif.width == 0 or exif.height == 0:
            exif.width, exif.height = pil_img.size
        rgb_arr = np.ascontiguousarray(pil_img)
        hist, clip_qimg = compute_histogram_and_clipping(rgb_arr, build_clipping=True)
        h, w, ch = rgb_arr.shape
        qimg = QImage(rgb_arr.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
        return LoadedPhoto(
            path=file_path,
            qimage=qimg,
            exif=exif,
            histogram=hist,
            clipping_overlay=clip_qimg,
            decode_mode=mode,
        )
    except Exception as exc:
        empty_h = np.zeros(256, dtype=np.float32)
        return LoadedPhoto(
            path=file_path,
            qimage=QImage(),
            exif=exif,
            histogram=HistogramData(empty_h, empty_h, empty_h, empty_h),
            clipping_overlay=None,
            decode_mode="error",
            error=str(exc),
        )


def load_thumbnail_sync(file_path: str, max_edge: int = 240) -> QImage:
    """Fast thumbnail decode for filmstrip and grid view."""
    try:
        ext = Path(file_path).suffix.lower()
        orient = 1
        if ext in SUPPORTED_RAW_EXTS:
            # Fast orientation check
            try:
                with open(file_path, "rb") as f:
                    tags = exifread.process_file(f, details=False, stop_tag="Image Orientation")
                    if "Image Orientation" in tags:
                        orient = _parse_orientation(tags["Image Orientation"])
            except Exception:
                pass
        pil_img, _ = decode_pil_image(file_path, full_raw=False, nef_orientation=orient, max_edge=max_edge)
        return _pil_to_qimage(pil_img)
    except Exception:
        return QImage()


class _PhotoTaskSignals(QObject):
    finished = pyqtSignal(str, bool, object)  # path, full_raw, LoadedPhoto


class _PhotoTask(QRunnable):
    def __init__(self, path: str, full_raw: bool, engine: "ImageEngine") -> None:
        super().__init__()
        self.path = path
        self.full_raw = full_raw
        self.engine = engine
        self.signals = _PhotoTaskSignals()

    def run(self) -> None:
        key = (self.path, self.full_raw)
        cached = self.engine.get_cached_photo(self.path, self.full_raw)
        if cached is not None:
            self.signals.finished.emit(self.path, self.full_raw, cached)
            return
        loaded = load_photo_sync(self.path, full_raw=self.full_raw)
        self.engine.put_cached_photo(key, loaded)
        self.signals.finished.emit(self.path, self.full_raw, loaded)


class _ThumbTaskSignals(QObject):
    finished = pyqtSignal(str, QImage)


class _ThumbTask(QRunnable):
    def __init__(self, path: str, max_edge: int, engine: "ImageEngine") -> None:
        super().__init__()
        self.path = path
        self.max_edge = max_edge
        self.engine = engine
        self.signals = _ThumbTaskSignals()

    def run(self) -> None:
        cached = self.engine.get_cached_thumb(self.path)
        if cached is not None:
            self.signals.finished.emit(self.path, cached)
            return
        qimg = load_thumbnail_sync(self.path, max_edge=self.max_edge)
        if not qimg.isNull():
            self.engine.put_cached_thumb(self.path, qimg)
        self.signals.finished.emit(self.path, qimg)


class ImageEngine(QObject):
    """Thread-pooled photo & thumbnail loader with LRU cache and background prefetching."""

    photo_loaded = pyqtSignal(str, bool, object)   # path, full_raw, LoadedPhoto
    thumb_loaded = pyqtSignal(str, QImage)         # path, QImage

    def __init__(self, max_photo_cache: int = 18, max_thumb_cache: int = 400, parent=None) -> None:
        super().__init__(parent)
        self._photo_cache: OrderedDict[Tuple[str, bool], LoadedPhoto] = OrderedDict()
        self._thumb_cache: OrderedDict[str, QImage] = OrderedDict()
        self._max_photo_cache = max_photo_cache
        self._max_thumb_cache = max_thumb_cache
        self._lock = threading.Lock()
        self._inflight_photos: set[Tuple[str, bool]] = set()
        self._inflight_thumbs: set[str] = set()

        self._photo_pool = QThreadPool(self)
        self._photo_pool.setMaxThreadCount(min(4, max(2, os.cpu_count() or 2)))

        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(min(4, max(2, os.cpu_count() or 2)))

    def get_cached_photo(self, path: str, full_raw: bool) -> Optional[LoadedPhoto]:
        key = (path, full_raw)
        with self._lock:
            val = self._photo_cache.get(key)
            if val is not None:
                self._photo_cache.move_to_end(key)
            return val

    def put_cached_photo(self, key: Tuple[str, bool], photo: LoadedPhoto) -> None:
        with self._lock:
            self._photo_cache[key] = photo
            self._photo_cache.move_to_end(key)
            while len(self._photo_cache) > self._max_photo_cache:
                self._photo_cache.popitem(last=False)

    def get_cached_thumb(self, path: str) -> Optional[QImage]:
        with self._lock:
            val = self._thumb_cache.get(path)
            if val is not None:
                self._thumb_cache.move_to_end(path)
            return val

    def put_cached_thumb(self, path: str, qimg: QImage) -> None:
        with self._lock:
            self._thumb_cache[path] = qimg
            self._thumb_cache.move_to_end(path)
            while len(self._thumb_cache) > self._max_thumb_cache:
                self._thumb_cache.popitem(last=False)

    def invalidate_path(self, path: str) -> None:
        with self._lock:
            self._photo_cache.pop((path, False), None)
            self._photo_cache.pop((path, True), None)
            self._thumb_cache.pop(path, None)

    def request_photo(self, path: str, full_raw: bool = False, priority: int = 10) -> Optional[LoadedPhoto]:
        """Return immediately if cached; otherwise schedule async decode."""
        cached = self.get_cached_photo(path, full_raw)
        if cached is not None:
            return cached
        key = (path, full_raw)
        with self._lock:
            if key in self._inflight_photos:
                return None
            self._inflight_photos.add(key)

        task = _PhotoTask(path, full_raw, self)
        task.signals.finished.connect(self._on_photo_done)
        self._photo_pool.start(task, priority)
        return None

    def _on_photo_done(self, path: str, full_raw: bool, loaded: LoadedPhoto) -> None:
        with self._lock:
            self._inflight_photos.discard((path, full_raw))
        self.photo_loaded.emit(path, full_raw, loaded)

    def prefetch_neighbors(self, paths: List[str], full_raw: bool = False) -> None:
        for idx, p in enumerate(paths):
            self.request_photo(p, full_raw=full_raw, priority=max(0, 5 - idx))

    def request_thumbnail(self, path: str, max_edge: int = 240) -> Optional[QImage]:
        cached = self.get_cached_thumb(path)
        if cached is not None:
            return cached
        with self._lock:
            if path in self._inflight_thumbs:
                return None
            self._inflight_thumbs.add(path)

        task = _ThumbTask(path, max_edge, self)
        task.signals.finished.connect(self._on_thumb_done)
        self._thumb_pool.start(task, 0)
        return None

    def _on_thumb_done(self, path: str, qimg: QImage) -> None:
        with self._lock:
            self._inflight_thumbs.discard(path)
        self.thumb_loaded.emit(path, qimg)
