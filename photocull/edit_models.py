"""Non-destructive edit parameters, tone curves, HSL, crop, and multi-type mask data models."""

from __future__ import annotations

import copy
import json
import uuid
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple


HSL_COLORS: List[Tuple[str, str, float]] = [
    # (key, Chinese label, center hue in degrees 0..360)
    ("red", "红", 0.0),
    ("orange", "橙", 28.0),
    ("yellow", "黄", 56.0),
    ("green", "绿", 115.0),
    ("aqua", "浅绿/青", 175.0),
    ("blue", "蓝", 225.0),
    ("purple", "紫", 275.0),
    ("magenta", "洋红", 320.0),
]


@dataclass
class BrushStroke:
    """Resolution-independent brush stroke in normalized [0..1] image coordinates."""

    points: List[Tuple[float, float]] = field(default_factory=list)
    radius: float = 0.05       # Fraction of min(width, height)
    feather: float = 0.5       # 0..1 softness
    flow: float = 0.75         # 0..1 opacity per stroke
    erase: bool = False


@dataclass
class LocalAdjustments:
    """Local tonal and color adjustments applied inside a mask."""

    exposure: float = 0.0      # -4.0 .. +4.0 EV
    contrast: float = 0.0      # -100 .. +100
    highlights: float = 0.0    # -100 .. +100
    shadows: float = 0.0       # -100 .. +100
    whites: float = 0.0        # -100 .. +100
    blacks: float = 0.0        # -100 .. +100
    temp: float = 0.0          # -100 .. +100
    tint: float = 0.0          # -100 .. +100
    saturation: float = 0.0    # -100 .. +100
    clarity: float = 0.0       # -100 .. +100
    dehaze: float = 0.0        # -100 .. +100
    sharpen: float = 0.0       # 0 .. 100

    def is_identity(self) -> bool:
        return all(
            abs(getattr(self, k)) < 1e-4
            for k in (
                "exposure",
                "contrast",
                "highlights",
                "shadows",
                "whites",
                "blacks",
                "temp",
                "tint",
                "saturation",
                "clarity",
                "dehaze",
                "sharpen",
            )
        )


@dataclass
class MaskLayer:
    """A single non-AI mask layer (Linear, Radial, Brush, Luminance Range, or Color Range)."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    name: str = "蒙版 1"
    kind: str = "linear"  # "linear", "radial", "brush", "luma_range", "color_range"
    enabled: bool = True
    inverted: bool = False
    opacity: float = 1.0  # 0.0 .. 1.0

    # Linear gradient geometry (normalized 0..1): full effect at (x1, y1), fades to 0 at (x2, y2)
    x1: float = 0.5
    y1: float = 0.15
    x2: float = 0.5
    y2: float = 0.55

    # Radial gradient geometry (normalized 0..1)
    cx: float = 0.5
    cy: float = 0.5
    rx: float = 0.28
    ry: float = 0.28
    feather: float = 0.5  # 0.0 .. 1.0

    # Brush strokes
    strokes: List[BrushStroke] = field(default_factory=list)

    # Luminance range mask (0..100)
    luma_min: float = 60.0
    luma_max: float = 100.0
    luma_feather: float = 15.0

    # Color range mask (picked normalized RGB 0..1 + tolerance)
    color_r: float = 0.2
    color_g: float = 0.5
    color_b: float = 0.85
    color_tolerance: float = 28.0   # 5 .. 100
    color_feather: float = 18.0     # 0 .. 50

    # Per-mask local adjustments
    adjust: LocalAdjustments = field(default_factory=LocalAdjustments)

    @classmethod
    def from_dict(cls, data: dict) -> "MaskLayer":
        d = dict(data)
        strokes_raw = d.pop("strokes", [])
        adjust_raw = d.pop("adjust", {})
        layer = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        layer.strokes = [
            BrushStroke(
                points=[(float(pt[0]), float(pt[1])) for pt in s.get("points", [])],
                radius=float(s.get("radius", 0.05)),
                feather=float(s.get("feather", 0.5)),
                flow=float(s.get("flow", 0.75)),
                erase=bool(s.get("erase", False)),
            )
            for s in strokes_raw
            if isinstance(s, dict)
        ]
        if isinstance(adjust_raw, dict):
            layer.adjust = LocalAdjustments(
                **{k: float(v) for k, v in adjust_raw.items() if k in LocalAdjustments.__dataclass_fields__}
            )
        return layer


def default_hsl_dict() -> Dict[str, Dict[str, float]]:
    return {key: {"h": 0.0, "s": 0.0, "l": 0.0} for key, _, _ in HSL_COLORS}


def default_curves_dict() -> Dict[str, List[List[float]]]:
    return {
        "rgb": [[0.0, 0.0], [1.0, 1.0]],
        "r": [[0.0, 0.0], [1.0, 1.0]],
        "g": [[0.0, 0.0], [1.0, 1.0]],
        "b": [[0.0, 0.0], [1.0, 1.0]],
    }


@dataclass
class CropParams:
    """Non-destructive crop, straighten, and flip parameters (normalized 0..1)."""

    enabled: bool = False
    left: float = 0.0
    top: float = 0.0
    right: float = 1.0
    bottom: float = 1.0
    angle: float = 0.0          # Straighten degrees -45..+45
    rotate90: int = 0           # 0, 90, 180, 270
    flip_h: bool = False
    flip_v: bool = False
    aspect_mode: str = "free"   # "free", "original", "3:2", "4:3", "16:9", "1:1", "4:5"

    def is_identity(self) -> bool:
        return (
            not self.enabled
            and abs(self.left) < 1e-4
            and abs(self.top) < 1e-4
            and abs(self.right - 1.0) < 1e-4
            and abs(self.bottom - 1.0) < 1e-4
            and abs(self.angle) < 1e-3
            and (self.rotate90 % 360) == 0
            and not self.flip_h
            and not self.flip_v
        )


@dataclass
class EditParams:
    """Complete non-destructive Lightroom-style adjustment recipe for a photo."""

    # Basic WB & Tone
    temp: float = 0.0           # -100 .. +100
    tint: float = 0.0           # -100 .. +100
    exposure: float = 0.0       # -5.0 .. +5.0 EV
    contrast: float = 0.0       # -100 .. +100
    highlights: float = 0.0     # -100 .. +100
    shadows: float = 0.0        # -100 .. +100
    whites: float = 0.0         # -100 .. +100
    blacks: float = 0.0         # -100 .. +100

    # Presence
    clarity: float = 0.0        # -100 .. +100
    dehaze: float = 0.0         # -100 .. +100
    vibrance: float = 0.0       # -100 .. +100
    saturation: float = 0.0     # -100 .. +100

    # Detail & Effects
    sharpen: float = 0.0        # 0 .. 100
    denoise_luma: float = 0.0   # 0 .. 100
    denoise_color: float = 0.0  # 0 .. 100
    vignette: float = 0.0       # -100 .. +100
    grain: float = 0.0          # 0 .. 100

    # Tone Curve (channel -> list of [x, y] control points in 0..1)
    curves: Dict[str, List[List[float]]] = field(default_factory=default_curves_dict)

    # HSL color mixer (color_key -> {"h": -100..100, "s": -100..100, "l": -100..100})
    hsl: Dict[str, Dict[str, float]] = field(default_factory=default_hsl_dict)

    # Crop & Geometry
    crop: CropParams = field(default_factory=CropParams)

    # Local Mask Layers
    masks: List[MaskLayer] = field(default_factory=list)

    def has_curve_edits(self) -> bool:
        for ch, pts in self.curves.items():
            if len(pts) != 2:
                return True
            if abs(pts[0][0]) > 1e-4 or abs(pts[0][1]) > 1e-4:
                return True
            if abs(pts[1][0] - 1.0) > 1e-4 or abs(pts[1][1] - 1.0) > 1e-4:
                return True
        return False

    def has_hsl_edits(self) -> bool:
        for vals in self.hsl.values():
            if abs(vals.get("h", 0.0)) > 1e-4 or abs(vals.get("s", 0.0)) > 1e-4 or abs(vals.get("l", 0.0)) > 1e-4:
                return True
        return False

    def has_active_masks(self) -> bool:
        return any(m.enabled and not m.adjust.is_identity() for m in self.masks)

    def is_identity(self) -> bool:
        scalar_keys = (
            "temp",
            "tint",
            "exposure",
            "contrast",
            "highlights",
            "shadows",
            "whites",
            "blacks",
            "clarity",
            "dehaze",
            "vibrance",
            "saturation",
            "sharpen",
            "denoise_luma",
            "denoise_color",
            "vignette",
            "grain",
        )
        if any(abs(getattr(self, k)) > 1e-4 for k in scalar_keys):
            return False
        if self.has_curve_edits() or self.has_hsl_edits():
            return False
        if not self.crop.is_identity():
            return False
        if self.has_active_masks():
            return False
        return True

    def clone(self) -> "EditParams":
        return copy.deepcopy(self)

    def apply_selected_from(self, source: "EditParams", categories: Dict[str, bool]) -> "EditParams":
        """
        Return a new EditParams starting from `self`, overwriting only the enabled categories
        from `source`. Supports selective Copy/Paste just like Lightroom Classic.
        """
        out = self.clone()
        if categories.get("wb", True):
            out.temp = source.temp
            out.tint = source.tint
        if categories.get("tone", True):
            out.exposure = source.exposure
            out.contrast = source.contrast
            out.highlights = source.highlights
            out.shadows = source.shadows
            out.whites = source.whites
            out.blacks = source.blacks
        if categories.get("presence", True):
            out.clarity = source.clarity
            out.dehaze = source.dehaze
            out.vibrance = source.vibrance
            out.saturation = source.saturation
        if categories.get("detail", True):
            out.sharpen = source.sharpen
            out.denoise_luma = source.denoise_luma
            out.denoise_color = source.denoise_color
            out.vignette = source.vignette
            out.grain = source.grain
        if categories.get("curves", True):
            out.curves = copy.deepcopy(source.curves)
        if categories.get("hsl", True):
            out.hsl = copy.deepcopy(source.hsl)
        if categories.get("masks", True):
            out.masks = copy.deepcopy(source.masks)
        if categories.get("crop", True):
            out.crop = copy.deepcopy(source.crop)
        return out

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> "EditParams":
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                return cls()
            return cls.from_dict(data)
        except Exception:
            return cls()

    @classmethod
    def from_dict(cls, data: dict) -> "EditParams":
        ep = cls()
        for k in (
            "temp",
            "tint",
            "exposure",
            "contrast",
            "highlights",
            "shadows",
            "whites",
            "blacks",
            "clarity",
            "dehaze",
            "vibrance",
            "saturation",
            "sharpen",
            "denoise_luma",
            "denoise_color",
            "vignette",
            "grain",
        ):
            if k in data:
                setattr(ep, k, float(data[k]))

        if isinstance(data.get("curves"), dict):
            merged = default_curves_dict()
            for ch in ("rgb", "r", "g", "b"):
                pts = data["curves"].get(ch)
                if isinstance(pts, list) and len(pts) >= 2:
                    merged[ch] = [[float(p[0]), float(p[1])] for p in pts]
            ep.curves = merged

        if isinstance(data.get("hsl"), dict):
            merged_hsl = default_hsl_dict()
            for key, _, _ in HSL_COLORS:
                v = data["hsl"].get(key)
                if isinstance(v, dict):
                    merged_hsl[key] = {
                        "h": float(v.get("h", 0.0)),
                        "s": float(v.get("s", 0.0)),
                        "l": float(v.get("l", 0.0)),
                    }
            ep.hsl = merged_hsl

        if isinstance(data.get("crop"), dict):
            cd = data["crop"]
            ep.crop = CropParams(
                enabled=bool(cd.get("enabled", False)),
                left=float(cd.get("left", 0.0)),
                top=float(cd.get("top", 0.0)),
                right=float(cd.get("right", 1.0)),
                bottom=float(cd.get("bottom", 1.0)),
                angle=float(cd.get("angle", 0.0)),
                rotate90=int(cd.get("rotate90", 0)),
                flip_h=bool(cd.get("flip_h", False)),
                flip_v=bool(cd.get("flip_v", False)),
                aspect_mode=str(cd.get("aspect_mode", "free")),
            )

        if isinstance(data.get("masks"), list):
            ep.masks = [MaskLayer.from_dict(m) for m in data["masks"] if isinstance(m, dict)]

        return ep


EDIT_CATEGORY_DEFS: List[Tuple[str, str, str]] = [
    ("wb", "白平衡", "色温、色调"),
    ("tone", "光影与曝光", "曝光、对比度、高光、阴影、白色/黑色色阶"),
    ("presence", "质感与色彩", "清晰度、去雾、自然饱和度、饱和度"),
    ("detail", "细节与效果", "锐化、明度降噪、色彩降噪、暗角、颗粒"),
    ("curves", "色调曲线", "RGB / 红 / 绿 / 蓝 曲线"),
    ("hsl", "HSL 分色调整", "8 色系色相、饱和度、明度"),
    ("masks", "局部蒙版", "全部渐变/画笔/范围蒙版图层及局部调色"),
    ("crop", "裁剪与拉直", "裁剪框、角度拉直、90°旋转与翻转"),
]


def default_copy_categories(include_crop: bool = True) -> Dict[str, bool]:
    return {key: (include_crop if key == "crop" else True) for key, _, _ in EDIT_CATEGORY_DEFS}


def builtin_presets() -> Dict[str, EditParams]:
    """Starter photographic presets."""
    presets: Dict[str, EditParams] = {}

    # 1. 日系清透
    p1 = EditParams(
        temp=-8.0,
        tint=4.0,
        exposure=0.35,
        contrast=-12.0,
        highlights=-25.0,
        shadows=32.0,
        whites=10.0,
        blacks=12.0,
        vibrance=15.0,
        saturation=-8.0,
    )
    p1.hsl["blue"]["h"] = -12.0
    p1.hsl["blue"]["s"] = -15.0
    p1.hsl["blue"]["l"] = 12.0
    p1.hsl["green"]["s"] = -20.0
    p1.curves["rgb"] = [[0.0, 0.04], [0.25, 0.26], [0.75, 0.78], [1.0, 0.98]]
    presets["日系清透"] = p1

    # 2. 胶片暖调
    p2 = EditParams(
        temp=16.0,
        tint=5.0,
        exposure=0.1,
        contrast=14.0,
        highlights=-20.0,
        shadows=18.0,
        blacks=14.0,
        clarity=8.0,
        vibrance=10.0,
        saturation=-10.0,
        vignette=-18.0,
        grain=22.0,
    )
    p2.curves["rgb"] = [[0.0, 0.05], [0.22, 0.20], [0.78, 0.80], [1.0, 0.95]]
    p2.hsl["orange"]["s"] = 12.0
    p2.hsl["green"]["h"] = -18.0
    p2.hsl["green"]["s"] = -25.0
    presets["胶片暖调"] = p2

    # 3. 风景通透
    p3 = EditParams(
        temp=4.0,
        exposure=0.0,
        contrast=18.0,
        highlights=-35.0,
        shadows=28.0,
        whites=16.0,
        blacks=-10.0,
        clarity=22.0,
        dehaze=18.0,
        vibrance=24.0,
        sharpen=25.0,
    )
    presets["风景通透"] = p3

    # 4. 暗调情绪
    p4 = EditParams(
        temp=-6.0,
        exposure=-0.35,
        contrast=24.0,
        highlights=-30.0,
        shadows=-12.0,
        blacks=-18.0,
        clarity=18.0,
        saturation=-22.0,
        vignette=-35.0,
    )
    presets["暗调情绪"] = p4

    # 5. 高反差黑白
    p5 = EditParams(
        exposure=0.1,
        contrast=36.0,
        highlights=-15.0,
        shadows=15.0,
        whites=20.0,
        blacks=-22.0,
        clarity=28.0,
        saturation=-100.0,
        grain=18.0,
        vignette=-22.0,
    )
    presets["高反差黑白"] = p5

    return presets
