"""High-speed 16-bit float proxy & Lightroom-style non-destructive develop + masking engine."""

from __future__ import annotations

import math
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageOps
from PyQt6.QtGui import QImage

from .edit_models import CropParams, EditParams, HSL_COLORS, LocalAdjustments, MaskLayer
from .models import SUPPORTED_RAW_EXTS

try:
    import rawpy
except ImportError:
    rawpy = None


_LUT_SIZE = 4096
_LUT_MAX = _LUT_SIZE - 1
_GRID_F = np.linspace(0.0, 1.0, _LUT_SIZE, dtype=np.float32)
_SRGB_TO_LIN_LUT = np.where(
    _GRID_F <= 0.04045, _GRID_F / 12.92, np.power((_GRID_F + 0.055) / 1.055, 2.4)
).astype(np.float32)
_LIN_TO_SRGB_LUT = np.where(
    _GRID_F <= 0.0031308, _GRID_F * 12.92, 1.055 * np.power(_GRID_F, 1.0 / 2.4) - 0.055
).astype(np.float32)


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    if abs(edge1 - edge0) < 1e-6:
        return (x >= edge1).astype(np.float32)
    t = np.clip((x - edge0) * (1.0 / (edge1 - edge0)), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _apply_lut_fast(arr: np.ndarray, lut: np.ndarray) -> np.ndarray:
    max_idx = len(lut) - 1
    idx = np.clip((arr * max_idx).astype(np.int32), 0, max_idx)
    return lut[idx]


def _rgb_luma(img: np.ndarray) -> np.ndarray:
    return (0.2126 * img[:, :, 0] + 0.7152 * img[:, :, 1] + 0.0722 * img[:, :, 2]).astype(np.float32)


def build_monotone_curve_lut(points: List[List[float]], size: int = 1024) -> np.ndarray:
    """Build a Fritsch-Carlson monotone cubic Hermite LUT in [0, 1] without overshoot."""
    pts = sorted([(float(p[0]), float(p[1])) for p in points], key=lambda t: t[0])
    # Deduplicate identical x values
    cleaned: List[Tuple[float, float]] = []
    for x, y in pts:
        x = max(0.0, min(1.0, x))
        y = max(0.0, min(1.0, y))
        if cleaned and abs(x - cleaned[-1][0]) < 1e-4:
            cleaned[-1] = (x, y)
        else:
            cleaned.append((x, y))

    if len(cleaned) < 2:
        return np.linspace(0.0, 1.0, size, dtype=np.float32)

    xs = np.array([p[0] for p in cleaned], dtype=np.float64)
    ys = np.array([p[1] for p in cleaned], dtype=np.float64)
    n = len(xs)

    if n == 2:
        grid = np.linspace(0.0, 1.0, size, dtype=np.float64)
        out = np.interp(grid, xs, ys)
        return np.clip(out, 0.0, 1.0).astype(np.float32)

    dx = np.diff(xs)
    dy = np.diff(ys)
    d = dy / np.maximum(dx, 1e-8)

    m = np.zeros(n, dtype=np.float64)
    m[0] = d[0]
    m[-1] = d[-1]
    for i in range(1, n - 1):
        if d[i - 1] * d[i] <= 0.0:
            m[i] = 0.0
        else:
            m[i] = 0.5 * (d[i - 1] + d[i])

    # Fritsch-Carlson monotonicity clamp
    for i in range(n - 1):
        if abs(d[i]) < 1e-8:
            m[i] = 0.0
            m[i + 1] = 0.0
        else:
            a = m[i] / d[i]
            b = m[i + 1] / d[i]
            s = a * a + b * b
            if s > 9.0:
                tau = 3.0 / math.sqrt(s)
                m[i] = tau * a * d[i]
                m[i + 1] = tau * b * d[i]

    grid = np.linspace(0.0, 1.0, size, dtype=np.float64)
    out = np.empty(size, dtype=np.float64)

    for idx, x in enumerate(grid):
        if x <= xs[0]:
            out[idx] = ys[0]
        elif x >= xs[-1]:
            out[idx] = ys[-1]
        else:
            seg = int(np.searchsorted(xs, x, side="right")) - 1
            seg = max(0, min(n - 2, seg))
            h = xs[seg + 1] - xs[seg]
            t = (x - xs[seg]) / max(h, 1e-8)
            t2 = t * t
            t3 = t2 * t
            h00 = 2 * t3 - 3 * t2 + 1
            h10 = t3 - 2 * t2 + t
            h01 = -2 * t3 + 3 * t2
            h11 = t3 - t2
            out[idx] = h00 * ys[seg] + h10 * h * m[seg] + h01 * ys[seg + 1] + h11 * h * m[seg + 1]

    return np.clip(out, 0.0, 1.0).astype(np.float32)


def _apply_lut_1d(arr: np.ndarray, lut: np.ndarray) -> np.ndarray:
    return _apply_lut_fast(arr, lut)


# =============================================================================
# Core Tonal & Color Operations (shared by global pipeline and local masks)
# =============================================================================
def _apply_wb(img: np.ndarray, temp: float, tint: float) -> np.ndarray:
    if abs(temp) < 1e-3 and abs(tint) < 1e-3:
        return img
    t = temp / 100.0
    g = tint / 100.0
    # Warm = boost R, slightly reduce B; Cool = boost B, slightly reduce R
    r_gain = 1.0 + 0.30 * t + 0.10 * g
    g_gain = 1.0 - 0.22 * g
    b_gain = 1.0 - 0.30 * t + 0.10 * g
    # Preserve average Rec.709 luminance gain ~ 1.0
    luma_gain = 0.2126 * r_gain + 0.7152 * g_gain + 0.0722 * b_gain
    gains = np.array([r_gain, g_gain, b_gain], dtype=np.float32) / max(luma_gain, 0.2)
    return np.clip(img * gains, 0.0, 1.0)


def _apply_exposure_and_tone(
    img: np.ndarray,
    exposure: float,
    contrast: float,
    highlights: float,
    shadows: float,
    whites: float,
    blacks: float,
) -> np.ndarray:
    out = img

    # 1. Exposure in linear light via precomputed 4096-entry LUT (50x faster than per-pixel np.power!)
    if abs(exposure) > 1e-3:
        lin = _SRGB_TO_LIN_LUT * float(2.0 ** exposure)
        if exposure > 0:
            over = lin > 0.85
            if np.any(over):
                lin = np.where(over, 0.85 + 0.15 * np.tanh((lin - 0.85) / 0.35), lin)
        exp_lut = _apply_lut_fast(np.clip(lin, 0.0, 1.0), _LIN_TO_SRGB_LUT)
        out = _apply_lut_fast(out, exp_lut)

    # 2. Highlights & Shadows (smooth halo-free luminance masks)
    if abs(highlights) > 1e-3 or abs(shadows) > 1e-3:
        y = _rgb_luma(out)
        h, w = y.shape
        # Compute smooth guidance on 1/2-res for extra speed
        y_small = cv2.resize(y, (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA)
        sigma = max(1.5, min(h, w) * 0.008)
        y_smooth = cv2.resize(
            cv2.GaussianBlur(y_small, (0, 0), sigmaX=sigma),
            (w, h),
            interpolation=cv2.INTER_LINEAR,
        )
        y_guide = 0.6 * y + 0.4 * y_smooth

        delta_y = np.zeros_like(y)
        if abs(highlights) > 1e-3:
            hi_w = _smoothstep(0.45, 0.98, y_guide)
            hi_amt = (highlights / 100.0) * 0.34
            delta_y += hi_amt * hi_w * (1.0 - 0.25 * (1.0 - y_guide))
        if abs(shadows) > 1e-3:
            sh_w = 1.0 - _smoothstep(0.02, 0.58, y_guide)
            sh_amt = (shadows / 100.0) * 0.36
            delta_y += sh_amt * sh_w * (0.35 + 0.65 * (1.0 - y_guide))

        y_safe = np.maximum(y, 1e-4)
        y_new = np.clip(y + delta_y, 0.0, 1.0)
        ratio = np.clip(y_new / y_safe, 0.15, 3.5)[:, :, np.newaxis]
        deep_mask = (1.0 - _smoothstep(0.0, 0.08, y))[:, :, np.newaxis]
        out = np.clip(out * ratio * (1.0 - deep_mask) + (out + delta_y[:, :, np.newaxis]) * deep_mask, 0.0, 1.0)

    # 3 + 4. Fuse Whites, Blacks, and Contrast S-curve into a single 4096-entry LUT!
    if abs(whites) > 1e-3 or abs(blacks) > 1e-3 or abs(contrast) > 1e-3:
        lut = _GRID_F.copy()
        if abs(whites) > 1e-3 or abs(blacks) > 1e-3:
            black_pt = -(blacks / 100.0) * 0.12
            white_pt = 1.0 - (whites / 100.0) * 0.14
            if white_pt <= black_pt + 0.05:
                white_pt = black_pt + 0.05
            lut = np.clip((lut - black_pt) / (white_pt - black_pt), 0.0, 1.0)
        if abs(contrast) > 1e-3:
            c = contrast / 100.0
            s_curve = lut - (c * 0.14) * np.sin(2.0 * math.pi * lut)
            lin_c = (lut - 0.5) * (1.0 + 0.32 * c) + 0.5
            lut = np.clip(0.55 * s_curve + 0.45 * lin_c, 0.0, 1.0)
        out = _apply_lut_fast(out, lut.astype(np.float32))

    return out


def _apply_dehaze(img: np.ndarray, dehaze: float) -> np.ndarray:
    if abs(dehaze) < 1e-3:
        return img
    amt = dehaze / 100.0
    if amt > 0:
        h, w = img.shape[:2]
        ds = max(1, min(h, w) // 128)
        small_min = np.min(img[::ds, ::ds], axis=2)
        k = max(3, int(min(small_min.shape) * 0.08) | 1)
        dark_small = cv2.erode(small_min, np.ones((k, k), np.uint8))
        dark_small = cv2.GaussianBlur(dark_small, (0, 0), sigmaX=max(1.5, min(small_min.shape) * 0.03))
        dark = cv2.resize(dark_small, (w, h), interpolation=cv2.INTER_LINEAR)
        airlight = float(np.percentile(img[::4, ::4], 99.5))
        airlight = max(0.75, min(1.0, airlight))
        omega = 0.65 * amt
        inv_t = (1.0 / np.clip(1.0 - omega * (dark / airlight), 0.25, 1.0))[:, :, np.newaxis]
        out = np.clip((img - airlight) * inv_t + airlight, 0.0, 1.0)
        y = _rgb_luma(out)[:, :, np.newaxis]
        return np.clip(y + (out - y) * (1.0 + 0.16 * amt), 0.0, 1.0)
    else:
        haze = -amt * 0.45
        return np.clip(img * (1.0 - haze) + 0.88 * haze, 0.0, 1.0)


def _apply_clarity(img: np.ndarray, clarity: float) -> np.ndarray:
    if abs(clarity) < 1e-3:
        return img
    h, w = img.shape[:2]
    y = _rgb_luma(img)
    y_half = cv2.resize(y, (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA)
    sigma = max(2.0, min(h, w) * 0.009)
    blur_y = cv2.resize(
        cv2.GaussianBlur(y_half, (0, 0), sigmaX=sigma),
        (w, h),
        interpolation=cv2.INTER_LINEAR,
    )
    detail = y - blur_y
    mid_w = 4.0 * y * (1.0 - y)
    strength = (clarity / 100.0) * 0.65
    delta = (detail * mid_w * strength)[:, :, np.newaxis]
    return np.clip(img + delta, 0.0, 1.0)


def _apply_vibrance_and_saturation(img: np.ndarray, vibrance: float, saturation: float) -> np.ndarray:
    if abs(vibrance) < 1e-3 and abs(saturation) < 1e-3:
        return img
    out = img
    if abs(vibrance) > 1e-3:
        y = _rgb_luma(out)
        mx = np.max(out, axis=2)
        mn = np.min(out, axis=2)
        inv_sat = np.clip(1.0 - (mx - mn), 0.0, 1.0)
        # Fast approximation to inv_sat^1.35 without slow np.power
        sat_w = inv_sat * np.sqrt(inv_sat)
        skin_mask = np.clip((out[:, :, 0] - out[:, :, 1]) * 3.0, 0.0, 1.0) * np.clip(
            (out[:, :, 1] - out[:, :, 2]) * 3.0, 0.0, 1.0
        )
        weight = sat_w * (1.0 - 0.45 * skin_mask)
        v_amt = (vibrance / 100.0) * 0.85
        factor = (1.0 + v_amt * weight)[:, :, np.newaxis]
        y3 = y[:, :, np.newaxis]
        out = np.clip(y3 + (out - y3) * factor, 0.0, 1.0)

    if abs(saturation) > 1e-3:
        y3 = _rgb_luma(out)[:, :, np.newaxis]
        s_factor = max(0.0, 1.0 + saturation / 100.0)
        out = np.clip(y3 + (out - y3) * s_factor, 0.0, 1.0)

    return out


def _apply_tone_curves(img: np.ndarray, curves: Dict[str, List[List[float]]]) -> np.ndarray:
    out = img
    # Composite RGB curve
    rgb_pts = curves.get("rgb")
    if rgb_pts and not (len(rgb_pts) == 2 and rgb_pts[0] == [0.0, 0.0] and rgb_pts[1] == [1.0, 1.0]):
        lut = build_monotone_curve_lut(rgb_pts)
        out = _apply_lut_1d(out, lut)

    # Individual R / G / B channels
    need_copy = False
    for ch_idx, ch_key in enumerate(("r", "g", "b")):
        pts = curves.get(ch_key)
        if pts and not (len(pts) == 2 and pts[0] == [0.0, 0.0] and pts[1] == [1.0, 1.0]):
            if not need_copy:
                out = out.copy()
                need_copy = True
            lut = build_monotone_curve_lut(pts)
            out[:, :, ch_idx] = _apply_lut_1d(out[:, :, ch_idx], lut)
    return np.clip(out, 0.0, 1.0)


def _apply_hsl(img: np.ndarray, hsl: Dict[str, Dict[str, float]]) -> np.ndarray:
    # Check if any band has edits
    active = []
    for key, _, center in HSL_COLORS:
        vals = hsl.get(key)
        if vals and (abs(vals.get("h", 0.0)) > 1e-3 or abs(vals.get("s", 0.0)) > 1e-3 or abs(vals.get("l", 0.0)) > 1e-3):
            active.append((center, vals["h"], vals["s"], vals["l"]))
    if not active:
        return img

    # OpenCV HSV float32 expects RGB in [0..1] -> H in [0..360], S in [0..1], V in [0..1]
    hsv = cv2.cvtColor(img.astype(np.float32), cv2.COLOR_RGB2HSV)
    h_ch = hsv[:, :, 0]
    s_ch = hsv[:, :, 1]
    v_ch = hsv[:, :, 2]

    dh = np.zeros_like(h_ch)
    ds = np.zeros_like(s_ch)
    dv = np.zeros_like(v_ch)

    # Smooth saturation gate so gray pixels don't shift hues wildly
    sat_gate = _smoothstep(0.03, 0.18, s_ch)
    half_width = 36.0

    for center, h_adj, s_adj, l_adj in active:
        diff = np.abs(((h_ch - center + 180.0) % 360.0) - 180.0)
        w = np.where(diff < half_width, 0.5 * (1.0 + np.cos(math.pi * diff / half_width)), 0.0).astype(
            np.float32
        )
        w *= sat_gate
        if abs(h_adj) > 1e-3:
            dh += w * (h_adj / 100.0) * 32.0
        if abs(s_adj) > 1e-3:
            ds += w * (s_adj / 100.0)
        if abs(l_adj) > 1e-3:
            dv += w * (l_adj / 100.0) * 0.35

    hsv[:, :, 0] = (h_ch + dh) % 360.0
    hsv[:, :, 1] = np.clip(s_ch * (1.0 + ds), 0.0, 1.0)
    hsv[:, :, 2] = np.clip(v_ch * (1.0 + dv), 0.0, 1.0)
    return np.clip(cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB), 0.0, 1.0)


def _apply_sharpen(img: np.ndarray, sharpen: float) -> np.ndarray:
    if sharpen <= 1e-3:
        return img
    y = _rgb_luma(img)
    blur = cv2.GaussianBlur(y, (0, 0), sigmaX=1.15)
    amount = (sharpen / 100.0) * 1.45
    delta = ((y - blur) * amount)[:, :, np.newaxis]
    return np.clip(img + delta, 0.0, 1.0)


def _apply_denoise(img: np.ndarray, denoise_luma: float, denoise_color: float) -> np.ndarray:
    if denoise_luma <= 1e-3 and denoise_color <= 1e-3:
        return img
    # Convert to YCrCb in uint8/float32 for fast OpenCV filtering
    ycrcb = cv2.cvtColor(img.astype(np.float32), cv2.COLOR_RGB2YCrCb)
    if denoise_color > 1e-3:
        sigma_c = 1.0 + (denoise_color / 100.0) * 5.0
        ycrcb[:, :, 1] = cv2.GaussianBlur(ycrcb[:, :, 1], (0, 0), sigmaX=sigma_c)
        ycrcb[:, :, 2] = cv2.GaussianBlur(ycrcb[:, :, 2], (0, 0), sigmaX=sigma_c)
    if denoise_luma > 1e-3:
        sigma_color = 0.02 + (denoise_luma / 100.0) * 0.14
        sigma_space = 2.0 + (denoise_luma / 100.0) * 6.0
        y_f = cv2.bilateralFilter(ycrcb[:, :, 0], d=5, sigmaColor=sigma_color, sigmaSpace=sigma_space)
        blend = min(1.0, (denoise_luma / 100.0) * 1.1)
        ycrcb[:, :, 0] = ycrcb[:, :, 0] * (1.0 - blend) + y_f * blend
    return np.clip(cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2RGB), 0.0, 1.0)


def _apply_vignette_and_grain(img: np.ndarray, vignette: float, grain: float) -> np.ndarray:
    out = img
    h, w = out.shape[:2]
    if abs(vignette) > 1e-3:
        nx = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
        ny = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
        r2 = np.clip((nx * nx + ny * ny) * 0.65, 0.0, 1.6)
        amt = (vignette / 100.0) * 0.55
        mask = np.clip(1.0 + amt * r2 * np.sqrt(r2), 0.15, 1.6)
        out = np.clip(out * mask[:, :, np.newaxis], 0.0, 1.0)

    if grain > 1e-3:
        rng = np.random.default_rng(42)
        noise = rng.normal(0.0, (grain / 100.0) * 0.065, size=(h, w)).astype(np.float32)
        y = _rgb_luma(out)
        mid_w = 0.35 + 0.65 * (4.0 * y * (1.0 - y))
        out = np.clip(out + (noise * mid_w)[:, :, np.newaxis], 0.0, 1.0)

    return out


# =============================================================================
# Non-AI Mask Alpha Computation (Linear, Radial, Brush, Luma Range, Color Range)
# =============================================================================
def compute_mask_alpha(mask: MaskLayer, base_rgb: np.ndarray) -> np.ndarray:
    """Compute a resolution-independent [0..1] float32 alpha map for a MaskLayer."""
    h, w = base_rgb.shape[:2]

    if mask.kind == "linear":
        nx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
        ny = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        dx = float(mask.x2 - mask.x1)
        dy = float(mask.y2 - mask.y1)
        len2 = dx * dx + dy * dy
        if len2 < 1e-6:
            alpha = np.ones((h, w), dtype=np.float32)
        else:
            t = ((nx - mask.x1) * dx + (ny - mask.y1) * dy) * (1.0 / len2)
            alpha = 1.0 - _smoothstep(0.0, 1.0, t)

    elif mask.kind == "radial":
        nx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
        ny = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        inv_rx = 1.0 / max(0.01, abs(mask.rx))
        inv_ry = 1.0 / max(0.01, abs(mask.ry))
        dx = (nx - mask.cx) * inv_rx
        dy = (ny - mask.cy) * inv_ry
        dist = np.sqrt(dx * dx + dy * dy)
        feather = max(0.02, min(1.0, mask.feather))
        inner = max(0.0, 1.0 - feather)
        alpha = 1.0 - _smoothstep(inner, 1.0, dist)

    elif mask.kind == "brush":
        alpha = np.zeros((h, w), dtype=np.float32)
        min_dim = float(min(h, w))
        for stroke in mask.strokes:
            if not stroke.points:
                continue
            rad_px = max(2, int(round(stroke.radius * min_dim)))
            layer = np.zeros((h, w), dtype=np.float32)
            pts_px = [
                (int(round(px * (w - 1))), int(round(py * (h - 1)))) for px, py in stroke.points
            ]
            if len(pts_px) == 1:
                cv2.circle(layer, pts_px[0], rad_px, 1.0, thickness=-1, lineType=cv2.LINE_AA)
            else:
                for i in range(len(pts_px) - 1):
                    cv2.line(
                        layer, pts_px[i], pts_px[i + 1], 1.0, thickness=rad_px * 2, lineType=cv2.LINE_AA
                    )
            if stroke.feather > 0.02:
                sigma = max(1.0, rad_px * stroke.feather * 0.75)
                layer = cv2.GaussianBlur(layer, (0, 0), sigmaX=sigma)
            strength = np.clip(layer * float(stroke.flow), 0.0, 1.0)
            if stroke.erase:
                alpha = np.clip(alpha * (1.0 - strength), 0.0, 1.0)
            else:
                alpha = np.clip(alpha + strength * (1.0 - alpha), 0.0, 1.0)

    elif mask.kind == "luma_range":
        y = _rgb_luma(base_rgb) * 100.0
        lo = min(mask.luma_min, mask.luma_max)
        hi = max(mask.luma_min, mask.luma_max)
        f = max(1.0, mask.luma_feather)
        w_lo = _smoothstep(lo - f, lo + f * 0.25, y)
        w_hi = 1.0 - _smoothstep(hi - f * 0.25, hi + f, y)
        alpha = np.clip(w_lo * w_hi, 0.0, 1.0)

    elif mask.kind == "color_range":
        target = np.array([mask.color_r, mask.color_g, mask.color_b], dtype=np.float32)
        diff = base_rgb - target[np.newaxis, np.newaxis, :]
        dist = np.sqrt(np.sum(diff * diff, axis=2)) * 100.0  # 0 .. ~173
        tol = max(2.0, mask.color_tolerance)
        f = max(1.0, mask.color_feather)
        alpha = 1.0 - _smoothstep(max(0.0, tol - f * 0.35), tol + f, dist)

    else:
        alpha = np.zeros((h, w), dtype=np.float32)

    if mask.inverted:
        alpha = 1.0 - alpha
    return np.clip(alpha * float(mask.opacity), 0.0, 1.0)


def _apply_local_adjustments(img: np.ndarray, adj: LocalAdjustments) -> np.ndarray:
    out = _apply_wb(img, adj.temp, adj.tint)
    out = _apply_exposure_and_tone(
        out,
        adj.exposure,
        adj.contrast,
        adj.highlights,
        adj.shadows,
        adj.whites,
        adj.blacks,
    )
    out = _apply_dehaze(out, adj.dehaze)
    out = _apply_clarity(out, adj.clarity)
    out = _apply_vibrance_and_saturation(out, 0.0, adj.saturation)
    out = _apply_sharpen(out, adj.sharpen)
    return out


def render_mask_overlay_qimage(mask: MaskLayer, base_rgb: np.ndarray) -> QImage:
    """Render Lightroom-style translucent crimson red mask coverage overlay as QImage."""
    alpha = compute_mask_alpha(mask, base_rgb)
    h, w = alpha.shape
    overlay = np.zeros((h, w, 4), dtype=np.uint8)
    overlay[:, :, 0] = 255  # R
    overlay[:, :, 1] = 45   # G
    overlay[:, :, 2] = 65   # B
    overlay[:, :, 3] = np.clip(alpha * 155.0, 0.0, 255.0).astype(np.uint8)
    overlay = np.ascontiguousarray(overlay)
    return QImage(overlay.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()


# =============================================================================
# Geometry (Rotate 90, Flip, Straighten Angle, Crop)
# =============================================================================
def apply_crop_and_geometry(img: np.ndarray, crop: CropParams, apply_crop_rect: bool = True) -> np.ndarray:
    out = img
    rot = crop.rotate90 % 360
    if rot == 90:
        out = cv2.rotate(out, cv2.ROTATE_90_CLOCKWISE)
    elif rot == 180:
        out = cv2.rotate(out, cv2.ROTATE_180)
    elif rot == 270:
        out = cv2.rotate(out, cv2.ROTATE_90_COUNTERCLOCKWISE)

    if crop.flip_h:
        out = cv2.flip(out, 1)
    if crop.flip_v:
        out = cv2.flip(out, 0)

    if abs(crop.angle) > 0.05:
        h, w = out.shape[:2]
        center = (w * 0.5, h * 0.5)
        # Auto-zoom slightly to prevent black corners when straightening
        rad = abs(math.radians(crop.angle))
        scale = math.cos(rad) + math.sin(rad) * max(w / max(h, 1), h / max(w, 1))
        mat = cv2.getRotationMatrix2D(center, -crop.angle, scale)
        out = cv2.warpAffine(
            out,
            mat,
            (w, h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REFLECT_101,
        )

    if apply_crop_rect and crop.enabled:
        h, w = out.shape[:2]
        x0 = max(0, min(w - 2, int(round(min(crop.left, crop.right) * w))))
        x1 = max(x0 + 2, min(w, int(round(max(crop.left, crop.right) * w))))
        y0 = max(0, min(h - 2, int(round(min(crop.top, crop.bottom) * h))))
        y1 = max(y0 + 2, min(h, int(round(max(crop.top, crop.bottom) * h))))
        out = out[y0:y1, x0:x1]

    return np.ascontiguousarray(out)


# =============================================================================
# Full Non-Destructive Develop Pipeline
# =============================================================================
def render_develop_pipeline(
    base_rgb_f32: np.ndarray,
    params: EditParams,
    apply_crop: bool = True,
) -> np.ndarray:
    """Apply complete non-destructive EditParams + Masks onto float32 RGB [0..1] image."""
    img = apply_crop_and_geometry(base_rgb_f32, params.crop, apply_crop_rect=apply_crop)

    if params.is_identity():
        return np.clip(img, 0.0, 1.0)

    # 1. Global White Balance & Tone
    img = _apply_wb(img, params.temp, params.tint)
    img = _apply_exposure_and_tone(
        img,
        params.exposure,
        params.contrast,
        params.highlights,
        params.shadows,
        params.whites,
        params.blacks,
    )
    img = _apply_dehaze(img, params.dehaze)
    img = _apply_clarity(img, params.clarity)

    # 2. Tone Curve
    if params.has_curve_edits():
        img = _apply_tone_curves(img, params.curves)

    # 3. HSL Color Mixer
    if params.has_hsl_edits():
        img = _apply_hsl(img, params.hsl)

    # 4. Vibrance & Saturation
    img = _apply_vibrance_and_saturation(img, params.vibrance, params.saturation)

    # 5. Local Mask Layers
    for mask in params.masks:
        if not mask.enabled or mask.adjust.is_identity():
            continue
        alpha = compute_mask_alpha(mask, img)
        if float(np.max(alpha)) < 1e-4:
            continue
        local = _apply_local_adjustments(img, mask.adjust)
        a3 = alpha[:, :, np.newaxis]
        img = np.clip(img * (1.0 - a3) + local * a3, 0.0, 1.0)

    # 6. Detail & Effects
    img = _apply_denoise(img, params.denoise_luma, params.denoise_color)
    img = _apply_sharpen(img, params.sharpen)
    img = _apply_vignette_and_grain(img, params.vignette, params.grain)

    return np.clip(img, 0.0, 1.0)


def float_rgb_to_uint8(img_f32: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(np.clip(img_f32 * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8))


def uint8_rgb_to_qimage(rgb_u8: np.ndarray) -> QImage:
    rgb_u8 = np.ascontiguousarray(rgb_u8)
    h, w, ch = rgb_u8.shape
    return QImage(rgb_u8.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()


# =============================================================================
# 16-bit Float Proxy Loader & Cache (Lightroom Proxy Strategy)
# =============================================================================
def decode_working_float_rgb(
    file_path: str, max_edge: Optional[int] = 1600, full_raw_for_export: bool = False
) -> np.ndarray:
    """
    Decode JPG / PNG / NEF into a float32 RGB array in [0..1].
    For NEF, decodes true 16-bit RAW with camera WB and highlight blending so exposure/highlight
    recovery has full RAW headroom!
    """
    ext = Path(file_path).suffix.lower()
    if ext in SUPPORTED_RAW_EXTS:
        if rawpy is None:
            raise RuntimeError("未安装 rawpy，无法解码 NEF")
        with rawpy.imread(file_path) as raw:
            rgb16 = raw.postprocess(
                use_camera_wb=True,
                half_size=(not full_raw_for_export),
                output_bps=16,
                no_auto_bright=False,
                highlight_mode=rawpy.HighlightMode.Blend,
            )
        arr = (rgb16.astype(np.float32) / 65535.0)
    else:
        with Image.open(file_path) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (17, 18, 21))
                bg.paste(rgba, mask=rgba.getchannel("A"))
                im = bg
            else:
                im = im.convert("RGB")
            arr = np.asarray(im, dtype=np.float32) / 255.0

    if max_edge is not None:
        h, w = arr.shape[:2]
        long_edge = max(h, w)
        if long_edge > max_edge:
            scale = max_edge / float(long_edge)
            nw = max(1, int(round(w * scale)))
            nh = max(1, int(round(h * scale)))
            arr = cv2.resize(arr, (nw, nh), interpolation=cv2.INTER_AREA)

    return np.ascontiguousarray(np.clip(arr, 0.0, 1.0))


class DevelopProxyCache:
    """Dual-tier LRU cache holding 1600px settled proxy and 960px interactive drag proxy."""

    def __init__(self, max_entries: int = 8) -> None:
        self._max = max_entries
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, Tuple[np.ndarray, np.ndarray]] = OrderedDict()

    def get(self, file_path: str) -> Optional[Tuple[np.ndarray, np.ndarray]]:
        with self._lock:
            pair = self._cache.get(file_path)
            if pair is not None:
                self._cache.move_to_end(file_path)
            return pair

    def get_or_build(self, file_path: str) -> Tuple[np.ndarray, np.ndarray]:
        existing = self.get(file_path)
        if existing is not None:
            return existing
        hi = decode_working_float_rgb(file_path, max_edge=1600, full_raw_for_export=False)
        h, w = hi.shape[:2]
        if max(h, w) > 720:
            scale = 720.0 / float(max(h, w))
            lo = cv2.resize(
                hi,
                (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                interpolation=cv2.INTER_AREA,
            )
        else:
            lo = hi
        with self._lock:
            self._cache[file_path] = (hi, lo)
            self._cache.move_to_end(file_path)
            while len(self._cache) > self._max:
                self._cache.popitem(last=False)
        return hi, lo

    def invalidate(self, file_path: str) -> None:
        with self._lock:
            self._cache.pop(file_path, None)


def export_edited_photo(
    src_path: str,
    dst_path: str,
    params: EditParams,
    fmt: str = "jpg",
    jpg_quality: int = 94,
    max_long_edge: int = 0,
) -> Path:
    """Render full-resolution edited photo (16-bit full RAW for NEF) and save as JPG or PNG."""
    base = decode_working_float_rgb(src_path, max_edge=None, full_raw_for_export=True)
    rendered = render_develop_pipeline(base, params, apply_crop=True)
    if max_long_edge > 0:
        h, w = rendered.shape[:2]
        if max(h, w) > max_long_edge:
            scale = max_long_edge / float(max(h, w))
            rendered = cv2.resize(
                rendered,
                (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                interpolation=cv2.INTER_AREA,
            )

    u8 = float_rgb_to_uint8(rendered)
    pil_out = Image.fromarray(u8, mode="RGB")

    # Preserve EXIF when exporting from JPG
    exif_bytes = None
    if Path(src_path).suffix.lower() in (".jpg", ".jpeg") and fmt.lower() in ("jpg", "jpeg"):
        try:
            with Image.open(src_path) as orig:
                raw_exif = orig.getexif()
                if raw_exif:
                    # Reset Orientation to 1 because pixels are already oriented
                    raw_exif[274] = 1
                    exif_bytes = raw_exif.tobytes()
        except Exception:
            exif_bytes = None

    out_p = Path(dst_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    if fmt.lower() == "png":
        pil_out.save(str(out_p), format="PNG", compress_level=6)
    else:
        save_kwargs = {"format": "JPEG", "quality": max(60, min(100, int(jpg_quality))), "subsampling": 0}
        if exif_bytes:
            save_kwargs["exif"] = exif_bytes
        pil_out.save(str(out_p), **save_kwargs)

    return out_p
