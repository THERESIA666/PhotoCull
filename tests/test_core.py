"""Automated verification suite for PhotoCull core logic and PyQt6 UI."""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image
from PIL.TiffImagePlugin import IFDRational
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from photocull.config import AppConfig, TargetFolderSlot
from photocull.database import MetadataDB, write_xmp_sidecar, xmp_path_for
from photocull.develop_engine import (
    DevelopProxyCache,
    compute_mask_alpha,
    export_edited_photo,
    render_develop_pipeline,
    render_mask_overlay_qimage,
)
from photocull.edit_models import (
    BrushStroke,
    EditParams,
    LocalAdjustments,
    MaskLayer,
    builtin_presets,
    default_copy_categories,
)
from photocull.file_ops import execute_transfer, undo_transfer_records
from photocull.image_engine import extract_exif, load_photo_sync
from photocull.models import FilterState, PhotoItem
from photocull.theme import DARKROOM_QSS
from photocull.ui.copy_edits_dialog import ApplyEditsDialog, CopySettingsDialog
from photocull.ui.main_window import MainWindow
from photocull.ui.settings_dialog import SettingsDialog


def create_sample_jpg(
    path: Path,
    size: tuple[int, int] = (800, 533),
    gradient_tint: tuple[int, int, int] = (230, 140, 80),
    iso: int = 400,
    fnum: tuple[int, int] = (28, 10),
    shutter: tuple[int, int] = (1, 1000),
    focal: tuple[int, int] = (85, 1),
    orientation: int = 1,
) -> None:
    """Generate a visually rich synthetic JPEG with real EXIF metadata."""
    w, h = size
    x = np.linspace(0, 1, w, dtype=np.float32)
    y = np.linspace(0, 1, h, dtype=np.float32)
    xx, yy = np.meshgrid(x, y)

    r = np.clip((xx * gradient_tint[0] + (1 - yy) * 45), 0, 255).astype(np.uint8)
    g = np.clip((yy * gradient_tint[1] + xx * 50), 0, 255).astype(np.uint8)
    b = np.clip(((1 - xx) * gradient_tint[2] + yy * 70), 0, 255).astype(np.uint8)
    # Add a small bright highlight & deep shadow corner to exercise clipping stats
    r[:35, :35] = 255
    g[:35, :35] = 255
    b[:35, :35] = 255
    r[-35:, -35:] = 0
    g[-35:, -35:] = 0
    b[-35:, -35:] = 0

    img = Image.fromarray(np.stack([r, g, b], axis=-1), mode="RGB")

    exif = img.getexif()
    exif[271] = "NIKON CORPORATION"   # Make
    exif[272] = "NIKON Z 8"           # Model
    exif[274] = orientation           # Orientation
    exif[306] = "2026:12:20 16:30:12" # DateTime
    # Exif SubIFD tags
    sub = exif.get_ifd(0x8769)
    sub[33434] = IFDRational(shutter[0], shutter[1])  # ExposureTime
    sub[33437] = IFDRational(fnum[0], fnum[1])        # FNumber
    sub[34855] = iso                                  # ISOSpeedRatings
    sub[36867] = "2026:12:20 16:30:12"
    sub[37380] = IFDRational(3, 10)                   # ExposureBiasValue (+0.3 EV)
    sub[37386] = IFDRational(focal[0], focal[1])      # FocalLength
    sub[42036] = "NIKKOR Z 85mm f/1.2 S"

    img.save(str(path), format="JPEG", quality=92, exif=exif.tobytes())


class TestPhotoCullCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(DARKROOM_QSS)

    def test_config_persistence_and_modes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg = AppConfig()
            cfg.set_shortcut("nav_next", "Ctrl+Shift+N", "")
            cfg.set_shortcut("rate_1", "", "")  # Disable shortcut
            cfg.slot_usage_mode = "dual_key"
            cfg.save(cfg_path)

            loaded = AppConfig.load(cfg_path)
            self.assertEqual(loaded.get_shortcut("nav_next"), ("Ctrl+Shift+N", ""))
            self.assertEqual(loaded.get_shortcut("rate_1"), ("", ""))
            self.assertEqual(loaded.slot_usage_mode, "dual_key")

    def test_exif_histogram_and_orientation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "DSC_0001.JPG"
            create_sample_jpg(p, size=(600, 400), orientation=6)

            exif = extract_exif(str(p))
            self.assertIn("NIKON Z 8", exif.camera_display)
            self.assertEqual(exif.aperture, "f/2.8")
            self.assertEqual(exif.shutter_speed, "1/1000 s")
            self.assertEqual(exif.iso, "ISO 400")
            self.assertEqual(exif.focal_length, "85 mm")
            self.assertEqual(exif.exposure_bias, "+0.3 EV")
            self.assertEqual(exif.orientation, 6)

            loaded = load_photo_sync(str(p))
            self.assertEqual(loaded.error, "")
            # Orientation 6 rotates 600x400 -> 400x600
            self.assertEqual(loaded.qimage.width(), 400)
            self.assertEqual(loaded.qimage.height(), 600)
            self.assertGreater(loaded.histogram.highlight_clip_pct, 0.0)
            self.assertGreater(loaded.histogram.shadow_clip_pct, 0.0)
            self.assertIsNotNone(loaded.clipping_overlay)

    def test_db_xmp_transfer_and_undo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_dir = root / "src"
            dst_dir = root / "dst"
            src_dir.mkdir()
            p1 = src_dir / "IMG_1001.JPG"
            create_sample_jpg(p1)

            db = MetadataDB(root / "test.db")
            db.set_meta(str(p1), 5, True)
            self.assertEqual(db.get(str(p1)), (5, True))

            xmp = write_xmp_sidecar(str(p1), 5, True)
            self.assertTrue(xmp.exists())
            xmp_txt = xmp.read_text(encoding="utf-8")
            self.assertIn('xmp:Rating="5"', xmp_txt)
            self.assertIn('xmp:Label="Red"', xmp_txt)

            # Copy with rename conflict policy
            recs, warns = execute_transfer([str(p1)], str(dst_dir), "copy", "rename", db)
            self.assertEqual(len(recs), 1)
            self.assertTrue((dst_dir / "IMG_1001.JPG").exists())
            self.assertTrue((dst_dir / "IMG_1001.xmp").exists())
            self.assertEqual(db.get(str(dst_dir / "IMG_1001.JPG")), (5, True))

            # Second copy triggers auto-rename
            recs2, _ = execute_transfer([str(p1)], str(dst_dir), "copy", "rename", db)
            self.assertTrue((dst_dir / "IMG_1001 (1).JPG").exists())

            # Undo copy removes copied file
            ok, _ = undo_transfer_records(recs2, db)
            self.assertTrue(ok)
            self.assertFalse((dst_dir / "IMG_1001 (1).JPG").exists())

            # Move + Undo restores original
            move_recs, _ = execute_transfer([str(p1)], str(dst_dir), "move", "overwrite", db)
            self.assertFalse(p1.exists())
            ok, _ = undo_transfer_records(move_recs, db)
            self.assertTrue(ok)
            self.assertTrue(p1.exists())
            self.assertEqual(db.get(str(p1)), (5, True))

    def test_mainwindow_workflow_shortcuts_and_render(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f1 = root / "Day1_Street"
            f2 = root / "Day2_Portrait"
            out_pick = root / "Picked"
            out_trash = root / "Trash"
            f1.mkdir()
            f2.mkdir()

            create_sample_jpg(f1 / "DSC_0101.JPG", gradient_tint=(240, 120, 70), iso=200)
            create_sample_jpg(f1 / "DSC_0102.JPG", gradient_tint=(70, 180, 240), iso=800)
            create_sample_jpg(f2 / "DSC_0201.JPEG", gradient_tint=(190, 80, 220), iso=1600)

            cfg = AppConfig()
            cfg.opened_folders = []
            cfg.target_slots = [
                TargetFolderSlot(
                    id="s1",
                    name="精选修图",
                    path=str(out_pick),
                    enabled=True,
                    action="copy",
                    shortcut="Ctrl+1",
                    copy_shortcut="Ctrl+1",
                    move_shortcut="Alt+1",
                ),
                TargetFolderSlot(
                    id="s2",
                    name="待删废片",
                    path=str(out_trash),
                    enabled=True,
                    action="move",
                    shortcut="Ctrl+2",
                    copy_shortcut="Ctrl+2",
                    move_shortcut="Alt+2",
                ),
            ]

            db = MetadataDB(root / "ui_test.db")
            win = MainWindow(config=cfg, db=db)
            win.add_folders([str(f1), str(f2)])
            self.app.processEvents()

            self.assertEqual(len(win._all_items), 3)
            self.assertEqual(win._current_index, 0)

            # Rate 5 stars & favorite on first photo
            win.rate_current(5)
            win.toggle_favorite_current()
            self.assertEqual(win.current_item().rating, 5)
            self.assertTrue(win.current_item().favorite)

            # Next photo & rate 3 stars
            win.next_photo()
            self.assertEqual(win._current_index, 1)
            win.rate_current(3)

            # Test copy via slot 1 (global_mode = copy)
            win._transfer_current_to_slot("s1", "copy")
            self.assertTrue((out_pick / "DSC_0102.JPG").exists())

            # Toggle global mode to move and move photo 2 to Trash
            win._toggle_global_transfer_mode()
            self.assertEqual(win.config.global_transfer_action, "move")
            win._transfer_current_to_slot("s2", "move")
            self.assertTrue((out_trash / "DSC_0102.JPG").exists())
            self.assertEqual(len(win._all_items), 2)

            # Undo move restores photo 2
            win.undo_last_action()
            self.assertEqual(len(win._all_items), 3)

            # Filter: only 5-star + favorite across opened folders
            fs = FilterState(
                active_folders={str(f1), str(f2)},
                rating_mode="exact",
                min_rating=5,
                favorite_filter="fav_only",
            )
            win._apply_filter_and_sort(fs)
            self.assertEqual(len(win._filtered_items), 1)
            self.assertEqual(win._filtered_items[0].filename, "DSC_0101.JPG")

            # Verify SettingsDialog opens cleanly on all 3 tabs
            dlg = SettingsDialog(win.config, initial_tab=1, parent=win)
            self.assertEqual(dlg._tabs.count(), 3)
            dlg.close()

            # Verify PNG support (including RGBA transparency) and format filtering
            png_path = f2 / "DESIGN_0301.PNG"
            rgba = np.zeros((300, 400, 4), dtype=np.uint8)
            rgba[:, :, 0] = 60
            rgba[:, :, 1] = 200
            rgba[:, :, 2] = 170
            rgba[:, :, 3] = 200
            Image.fromarray(rgba, mode="RGBA").save(str(png_path), format="PNG")

            win._rescan_folders()
            self.assertEqual(len(win._all_items), 4)

            loaded_png = load_photo_sync(str(png_path))
            self.assertEqual(loaded_png.error, "")
            self.assertEqual(loaded_png.qimage.width(), 400)
            self.assertEqual(loaded_png.qimage.height(), 300)

            fs_png = FilterState(active_folders={str(f1), str(f2)}, format_filter="png")
            win._apply_filter_and_sort(fs_png)
            self.assertEqual(len(win._filtered_items), 1)
            self.assertEqual(win._filtered_items[0].format_badge, "PNG")

            fs_jpg = FilterState(active_folders={str(f1), str(f2)}, format_filter="jpg")
            win._apply_filter_and_sort(fs_jpg)
            self.assertEqual(len(win._filtered_items), 3)

            # Reset filter & load full photo synchronously for visual verification render
            win.filter_panel.reset_filters()
            loaded0 = load_photo_sync(win._filtered_items[0].primary_path)
            win._display_loaded_photo(win._filtered_items[0], loaded0)
            win.show()
            self.app.processEvents()

            shot_path = (
                Path(r"C:\Users\19905268090\.gemini\antigravity\brain\f526b222-98df-4c62-aff2-005e25b4e51f\scratch")
                / "photocull_preview.png"
            )
            shot_path.parent.mkdir(parents=True, exist_ok=True)
            win.grab().save(str(shot_path))
            self.assertTrue(shot_path.exists())
            win.close()
            win.engine._photo_pool.waitForDone(3000)
            win.engine._thumb_pool.waitForDone(3000)
            win._proxy_pool.waitForDone(3000)

    def test_copy_paste_selective_and_batch_apply(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1 = root / "IMG_01.JPG"
            p2 = root / "IMG_02.JPG"
            p3 = root / "IMG_03.JPG"
            create_sample_jpg(p1, size=(600, 400))
            create_sample_jpg(p2, size=(600, 400))
            create_sample_jpg(p3, size=(600, 400))

            # Verify selective merge preserves unselected categories (e.g. crop)
            src_ep = EditParams(exposure=1.2, temp=18.0, contrast=25.0)
            src_ep.masks = [MaskLayer(name="sky", kind="linear", adjust=LocalAdjustments(exposure=-0.5))]
            src_ep.crop.enabled = True
            src_ep.crop.left = 0.2

            dst_ep = EditParams(exposure=-0.5)
            dst_ep.crop.enabled = True
            dst_ep.crop.left = 0.05

            cats_no_crop = default_copy_categories(include_crop=False)
            merged = dst_ep.apply_selected_from(src_ep, cats_no_crop)
            self.assertAlmostEqual(merged.exposure, 1.2, places=3)
            self.assertAlmostEqual(merged.temp, 18.0, places=3)
            self.assertEqual(len(merged.masks), 1)
            self.assertAlmostEqual(merged.crop.left, 0.05, places=3)  # Target crop preserved!

            # Full MainWindow copy -> paste -> batch apply -> undo workflow
            db = MetadataDB(root / "cp.db")
            db.set_edit(str(p1), src_ep)
            cfg = AppConfig()
            cfg.opened_folders = []
            win = MainWindow(config=cfg, db=db)
            win.add_folders([str(root)])
            self.app.processEvents()

            # Copy all edits from IMG_01
            self.assertFalse(win._btn_tb_paste.isEnabled())
            win.copy_current_edits(selective=False)
            self.assertTrue(win._btn_tb_paste.isEnabled())
            self.assertEqual(win._copied_source_name, "IMG_01.JPG")

            # Navigate to IMG_02 and paste
            win.next_photo()
            win.paste_edits_to_current()
            ep2 = db.get_edit(str(p2))
            self.assertIsNotNone(ep2)
            self.assertAlmostEqual(ep2.exposure, 1.2, places=3)
            self.assertEqual(len(ep2.masks), 1)
            self.assertTrue(win.current_item().has_edits)

            # Verify dialogs initialize cleanly
            cdlg = CopySettingsDialog("IMG_01.JPG", parent=win)
            self.assertTrue(cdlg.selected_categories()["tone"])
            cdlg.close()

            adlg = ApplyEditsDialog(
                "IMG_01.JPG",
                str(p1),
                win._copied_edits,
                cats_no_crop,
                win._filtered_items,
                parent=win,
            )
            # Default checks all photos except source (IMG_02 and IMG_03)
            self.assertEqual(len(adlg.selected_items()), 2)
            adlg.close()

            # Batch apply to IMG_03 and verify undo
            win.apply_edits_to_items(
                [win._filtered_items[2]],
                win._copied_edits,
                cats_no_crop,
                description="批量应用测试",
            )
            ep3 = db.get_edit(str(p3))
            self.assertIsNotNone(ep3)
            self.assertAlmostEqual(ep3.exposure, 1.2, places=3)
            self.assertFalse(ep3.crop.enabled)

            win.undo_last_action()
            self.assertIsNone(db.get_edit(str(p3)))

            win.close()
            win.engine._photo_pool.waitForDone(3000)
            win.engine._thumb_pool.waitForDone(3000)
            win._proxy_pool.waitForDone(3000)

    def test_develop_pipeline_masks_presets_and_export(self) -> None:
        import time

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_path = root / "DSC_9001.JPG"
            create_sample_jpg(img_path, size=(1800, 1200), gradient_tint=(220, 130, 90))

            cache = DevelopProxyCache()
            hi, lo = cache.get_or_build(str(img_path))
            self.assertEqual(max(hi.shape[:2]), 1600)
            self.assertEqual(max(lo.shape[:2]), 720)

            # Build rich EditParams with Basic + Curve + HSL + all 5 non-AI mask types
            ep = EditParams(
                temp=14.0,
                tint=-5.0,
                exposure=0.8,
                contrast=18.0,
                highlights=-30.0,
                shadows=25.0,
                clarity=15.0,
                dehaze=12.0,
                vibrance=20.0,
                sharpen=25.0,
                denoise_color=20.0,
                vignette=-15.0,
            )
            ep.curves["rgb"] = [[0.0, 0.03], [0.3, 0.28], [0.7, 0.76], [1.0, 0.98]]
            ep.hsl["blue"]["s"] = 25.0
            ep.masks = [
                MaskLayer(
                    name="天空渐变",
                    kind="linear",
                    x1=0.5,
                    y1=0.15,
                    x2=0.5,
                    y2=0.55,
                    adjust=LocalAdjustments(exposure=-0.7, temp=-12.0),
                ),
                MaskLayer(
                    name="主体聚光",
                    kind="radial",
                    cx=0.5,
                    cy=0.5,
                    rx=0.3,
                    ry=0.3,
                    adjust=LocalAdjustments(exposure=0.4, clarity=15.0),
                ),
                MaskLayer(
                    name="局部画笔",
                    kind="brush",
                    strokes=[BrushStroke(points=[(0.3, 0.3), (0.6, 0.6)], radius=0.08, feather=0.5, flow=0.8)],
                    adjust=LocalAdjustments(saturation=25.0),
                ),
                MaskLayer(
                    name="高光范围",
                    kind="luma_range",
                    luma_min=65.0,
                    luma_max=100.0,
                    adjust=LocalAdjustments(highlights=-25.0),
                ),
                MaskLayer(
                    name="色彩范围",
                    kind="color_range",
                    color_r=0.8,
                    color_g=0.4,
                    color_b=0.2,
                    color_tolerance=30.0,
                    adjust=LocalAdjustments(saturation=20.0),
                ),
            ]

            # Roundtrip JSON serialization
            ep2 = EditParams.from_json(ep.to_json())
            self.assertEqual(len(ep2.masks), 5)
            self.assertAlmostEqual(ep2.exposure, 0.8, places=3)
            self.assertEqual(ep2.masks[2].kind, "brush")

            # Verify each mask produces valid [0..1] alpha and overlay QImage
            for m in ep2.masks:
                a = compute_mask_alpha(m, lo)
                self.assertEqual(a.shape, lo.shape[:2])
                self.assertGreaterEqual(float(a.min()), 0.0)
                self.assertLessEqual(float(a.max()), 1.0)
                ov = render_mask_overlay_qimage(m, lo)
                self.assertFalse(ov.isNull())

            # Measure interactive 960px proxy render speed
            t0 = time.perf_counter()
            out_lo = render_develop_pipeline(lo, ep2, apply_crop=True)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            self.assertEqual(out_lo.shape, lo.shape)
            self.assertLess(dt_ms, 800.0)

            # Verify exposure +1.5 noticeably brightens
            ep_bright = EditParams(exposure=1.5)
            bright_out = render_develop_pipeline(lo, ep_bright)
            self.assertGreater(float(bright_out.mean()), float(lo.mean()) + 0.08)

            # DB persistence, presets & XMP CRS tags
            db = MetadataDB(root / "dev.db")
            db.set_edit(str(img_path), ep2)
            loaded_ep = db.get_edit(str(img_path))
            self.assertIsNotNone(loaded_ep)
            self.assertEqual(len(loaded_ep.masks), 5)

            db.save_preset("我的日落", ep2)
            self.assertIn("我的日落", db.list_presets())
            self.assertGreaterEqual(len(builtin_presets()), 5)

            xmp = write_xmp_sidecar(str(img_path), 4, True, edits=ep2)
            xmp_txt = xmp.read_text(encoding="utf-8")
            self.assertIn('crs:Exposure2012="+0.80"', xmp_txt)
            self.assertIn('crs:HasSettings="True"', xmp_txt)

            # Full-res Export (JPG + PNG with crop)
            ep2.crop.enabled = True
            ep2.crop.left, ep2.crop.top, ep2.crop.right, ep2.crop.bottom = 0.1, 0.1, 0.9, 0.9
            out_jpg = export_edited_photo(str(img_path), str(root / "out.jpg"), ep2, fmt="jpg", jpg_quality=92)
            out_png = export_edited_photo(str(img_path), str(root / "out.png"), ep2, fmt="png", max_long_edge=800)
            self.assertTrue(out_jpg.exists())
            self.assertTrue(out_png.exists())
            with Image.open(out_jpg) as imj:
                self.assertEqual(imj.size, (1440, 960))
            with Image.open(out_png) as imp:
                self.assertEqual(max(imp.size), 800)

            # Visual verification of Develop + Masking UI in MainWindow
            cfg = AppConfig()
            cfg.opened_folders = []
            win = MainWindow(config=cfg, db=db)
            win.add_folders([str(root)])
            win.exif_panel.set_panel_mode("develop")
            win.exif_panel.develop_panel._tabs.setCurrentIndex(2)  # Masks tab
            win._on_active_mask_changed(win._current_edits.masks[0])
            win._set_mask_overlay(True)
            win.proxy_cache.get_or_build(str(img_path))
            win._render_develop_now(use_lo_proxy=False)
            win.show()
            self.app.processEvents()

            shot_dev = (
                Path(r"C:\Users\19905268090\.gemini\antigravity\brain\f526b222-98df-4c62-aff2-005e25b4e51f\scratch")
                / "photocull_develop_masks.png"
            )
            shot_dev.parent.mkdir(parents=True, exist_ok=True)
            win.grab().save(str(shot_dev))
            self.assertTrue(shot_dev.exists())
            win.close()
            win.engine._photo_pool.waitForDone(3000)
            win.engine._thumb_pool.waitForDone(3000)
            win._proxy_pool.waitForDone(3000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
