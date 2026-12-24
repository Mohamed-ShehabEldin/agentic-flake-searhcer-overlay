"""Live detector geometry, background and session isolation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PyQt5.QtWidgets import QApplication, QDialog

from flake_searcher.a_eye_tab import A_Eye_Tab, InferenceWorker, ViewDialog
from flake_searcher.autoscan_tab import ScanWorker
from flake_searcher.library import EXAMPLES
from flake_searcher.local_detector import LocalDetector, ViewSettings
from flake_searcher.pipeline import AutoScanPipeline


class ViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.frame = np.full((400, 600, 3), (90, 120, 200), np.uint8)
        self.frame[160:240, 260:340] = (110, 120, 200)
        self.small = cv2.resize(self.frame, (150, 100), interpolation=cv2.INTER_AREA)
        self.pipeline = AutoScanPipeline()
        self.pipeline._model = LocalDetector(dict(
            format="flake-contour-v1", mode="contour", target="example",
            include=[[0, 0, 20, 2]], exclude=[], min_area_px=1000, max_aspect=10,
            um_per_pixel=.1, min_width_um=7, min_height_um=7))

    def test_area_dimensions_and_files(self):
        p = self.pipeline
        self.assertTrue(p.test(self.frame, ratio=1)[0][200, 300])
        self.assertFalse(p.test(self.small, ratio=1, live=True)[0].any())
        p.view = ViewSettings(25)
        mask, display, _ = p.test(self.small, ratio=1, live=True)
        self.assertEqual(display.shape, self.small.shape)
        self.assertEqual(mask[50, 75], 1)
        self.assertFalse(p.test(self.small, ratio=1)[0].any())
        with TemporaryDirectory() as folder:
            path = Path(folder) / "field.png"
            path.write_bytes(cv2.imencode(".png", self.small)[1].tobytes())
            self.assertFalse(p.test(path, ratio=1, live=True)[0].any())
        self.assertFalse(p.test(self.small[:40], ratio=1, live=True)[0].any())
        self.assertEqual(p._model.data["min_area_px"], 1000)

    def test_background_change_on_tight_crop(self):
        p = self.pipeline
        bg = p.test(self.frame, ratio=1)[2]["bg"]
        crop = self.frame[140:260, 240:360].copy()
        crop[:20] += 10
        crop[-20:] += 10
        crop[:, :20] += 10
        crop[:, -20:] += 10
        self.assertFalse(p.test(crop, ratio=1, live=True)[0].any())
        p.view = ViewSettings(100, tuple(bg))
        self.assertTrue(p.test(crop, ratio=1, live=True)[0][60, 60])
        self.assertFalse(p.test(crop, ratio=1)[0].any())
        blank = np.full_like(crop, (90, 120, 200))
        self.assertFalse(p.test(blank, ratio=1, live=True)[0].any())

    def test_pair_and_pinned_workers(self):
        p = self.pipeline
        p.second_model = LocalDetector(dict(format="flake-color-v1", mode="contrast",
            target="B", include=[[0, 0, 20, 2]], exclude=[],
            um_per_pixel=0, min_width_um=0, min_height_um=0))
        p.view = ViewSettings(25)
        check = InferenceWorker(p, self.small, 5, 100, 1)
        scan = ScanWorker(None, None, p, "x", 1, 1, 1, 1, 1, 1, True, "", 5, 100, 2, False, None)
        p.view = ViewSettings()
        results = []
        check.done.connect(lambda mask, display, stats: results.append(stats))
        check.run()
        self.assertGreater(results[0]["overlap"], 0)
        self.assertEqual(scan.pipeline.view.percent, 25)
        self.assertFalse(p.test(self.small, ratio=5, live=True)[0].any())

    def test_setup_cancel_reset_and_model_change(self):
        tab = A_Eye_Tab(None)
        self.addCleanup(tab.close)
        path = EXAMPLES / "Graphene-monolayer-5x-Colour-contours.flake.json"
        tab.select_model(path)
        self.assertFalse(tab.view_btn.isHidden())
        tab.photo_bg = (200, 120, 90)
        def choose(dialog):
            dialog.area_mode.setCurrentIndex(0)
            dialog.scale_option.setChecked(True)
            dialog.zoom.setValue(25)
            dialog.reference.setCurrentIndex(1)
            return QDialog.Accepted
        with patch.object(ViewDialog, "exec_", choose):
            tab.view_btn.click()
        active = ViewSettings(25, tab.photo_bg)
        self.assertEqual(tab.pipeline.view, active)
        with patch.object(ViewDialog, "exec_", return_value=QDialog.Rejected):
            tab.view_btn.click()
        self.assertEqual(tab.pipeline.view, active)
        dialog = ViewDialog(tab, active, tab.photo_bg, True)
        dialog.reset_view()
        default = ViewSettings(min_area_px=0, local=True)
        self.assertEqual(dialog.settings(), default)
        tab.select_model(path)
        self.assertEqual(tab.pipeline.view, default)
        self.assertIsNone(tab.photo_bg)

    def test_live_defaults_follow_the_detector_pair(self):
        tab = A_Eye_Tab(None)
        self.addCleanup(tab.close)
        default = ViewSettings(min_area_px=0, local=True)
        for suffix in ("Contours-CNN", "Colour-contours"):
            tab.select_model(EXAMPLES / f"Graphene-monolayer-5x-{suffix}.flake.json")
            self.assertEqual(tab.pipeline.view, default)
            dialog = ViewDialog(tab, tab.pipeline.view, None, True)
            self.assertEqual(dialog.settings(), default)
            self.assertEqual(dialog.area_mode.currentText(), "No minimum area")
            tab.select_model(EXAMPLES / "Graphene-gate-5x-Colour-contours.flake.json", second=True)
            self.assertEqual(tab.pipeline.view, default)
            tab.select_model(EXAMPLES / "Graphene-gate-5x-Colour-RGB.flake.json", second=True)
            self.assertEqual(tab.pipeline.view, ViewSettings())
            tab.select_model(None, second=True)
            self.assertEqual(tab.pipeline.view, default)
        for suffix in ("5x-Colour-local", "5x-Colour-RGB", "100x-Contours-CNN"):
            tab.select_model(EXAMPLES / f"Graphene-monolayer-{suffix}.flake.json")
            self.assertEqual(tab.pipeline.view, ViewSettings())

    def test_widespread_neural_matches_are_flagged_without_changing_results(self):
        tab = A_Eye_Tab(None)
        self.addCleanup(tab.close)
        mask = np.ones((8, 10), np.uint8)
        stats = dict(h=100, w=150, rows=8, cols=10, raw=80, filtered=80, bg=[1,2,3], elapsed=.1)
        with patch.object(tab, "_set_status") as status:
            tab._show_result(mask, self.small, stats)
            self.assertEqual(status.call_args.args[1], "warning")
            self.assertIn("100.0%", status.call_args.args[0])
            self.assertTrue(mask.all())
            tab._show_result(mask, self.small, dict(stats, filtered=10))
            self.assertEqual(status.call_args.args[1], "connected")

    def test_reject_invalid_view(self):
        for percent in (0, -5, 9999, float("nan")):
            with self.assertRaises(ValueError):
                ViewSettings(percent)
        with self.assertRaises(ValueError):
            ViewSettings(25, (900, 1, 2))
        for value in (-1, 2.5, True, 1_000_000_001):
            with self.assertRaises(ValueError):
                ViewSettings(min_area_px=value)
        with self.assertRaises(ValueError):
            ViewSettings(background=(200, 120, 90), local=True)

    def test_direct_area_and_no_minimum_preserve_other_checks(self):
        p = self.pipeline
        # The calibrated width check is still active, even with the area disabled.
        for area in (200, 0):
            p.view = ViewSettings(min_area_px=area)
            self.assertFalse(p.test(self.small, ratio=1, live=True)[0].any())
        for mode in ("contour", "contrast"):
            p._model = LocalDetector(dict(p._model.data, mode=mode, min_width_um=0, min_height_um=0,
                format="flake-contour-v1" if mode == "contour" else "flake-color-v1"))
            for area, expected in ((None, False), (500, False), (200, True), (0, True)):
                p.view = ViewSettings(min_area_px=area)
                self.assertEqual(p.test(self.small, ratio=1, live=True)[0].any(), expected)
                self.assertFalse(p.test(self.small, ratio=1)[0].any())
                self.assertFalse(p.test(self.small[:20], ratio=1, live=True)[0].any())

    def test_local_view_without_photo_and_second_slot_compatibility(self):
        tab = A_Eye_Tab(None)
        self.addCleanup(tab.close)
        tab.select_model(EXAMPLES / "Graphene-monolayer-5x-Colour-contours.flake.json")
        self.assertIsNone(tab.photo_bg)
        self.assertTrue(tab.supports_local())
        def configure(dialog):
            dialog.scale_option.setChecked(True)
            dialog.zoom.setValue(30)
            dialog.area_mode.setCurrentIndex(1)
            self.assertTrue(dialog.zoom.isHidden())
            dialog.area.setValue(175)
            dialog.reference.setCurrentIndex(dialog.reference.findData("local"))
            return QDialog.Accepted
        with patch.object(ViewDialog, "exec_", configure):
            tab.view_btn.click()
        self.assertEqual(tab.pipeline.view, ViewSettings(min_area_px=175, local=True))
        tab.select_model(EXAMPLES / "Graphene-gate-5x-Colour-contours.flake.json", second=True)
        self.assertTrue(tab.pipeline.view.local)
        self.assertFalse(tab.pipeline.test(self.frame[:50], ratio=1, live=True)[0].any())
        tab.select_model(EXAMPLES / "Graphene-gate-5x-Colour-contrast.flake.json", second=True)
        self.assertFalse(tab.supports_local())
        self.assertEqual(tab.pipeline.view, ViewSettings(min_area_px=175))
        dialog = ViewDialog(tab, tab.pipeline.view, None, True)
        self.assertEqual(dialog.reference.findData("local"), -1)
        dialog.area_mode.setCurrentIndex(2)
        self.assertEqual(dialog.settings().min_area_px, 0)
        dialog.reset_view()
        self.assertEqual(dialog.settings(), ViewSettings())

    def test_bundled_cnn_on_public_example_when_installed(self):
        import hashlib
        import json
        import os
        from flake_searcher.example_photos import MANIFEST, photo_root
        from flake_searcher.local_detector import read_image

        name = "gr/monolayer/5x/16260422171118.jpg"
        path = photo_root() / name
        if not path.is_file() and os.environ.get("GITHUB_EVENT_NAME") != "release":
            self.skipTest("Optional example pack unavailable")
        expected = next(item["sha256"] for pack in json.loads(MANIFEST.read_text())["packs"]
                        for item in pack["files"] if item["path"] == name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            self.skipTest("Leave a locally replaced photo alone")
        detector = LocalDetector.load(EXAMPLES / "Graphene-monolayer-5x-Contours-CNN.flake.json")
        full = read_image(path)[0]
        _, _, stats = detector.test(full, 1, 1)
        reference = tuple(stats["bg"])
        x, y, w, h = stats["largest_bbox"]
        cx, cy = x+w//2, y+h//2
        # Check the same location. Resampling can change other regions and counts.
        small = cv2.resize(full, (1360, 912), interpolation=cv2.INTER_AREA)[12:899, 16:1344]
        tight = full[cy-440:cy+440, cx-665:cx+665]
        for image, percent, px, py in ((small, 25, cx//4-16, cy//4-12), (tight, 100, 665, 440)):
            with self.subTest(percent=percent):
                region = np.s_[py-8:py+8, px-8:px+8]
                self.assertFalse(detector.regions(image, 1)[0][region].any())
                mask = detector.regions(image, 1, ViewSettings(percent, reference))[0]
                self.assertTrue(mask[region].any())
        # Use only the current field. The same flake must reach the CNN without
        # entering a zoom percentage, even when the surrounding field changes.
        view = ViewSettings(min_area_px=200, local=True)
        for scale in (.3, .35, .4, .5):
            resized = cv2.resize(full, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            x0, y0 = round(cx*scale)-695, round(cy*scale)-390
            field = resized[y0:y0+842, x0:x0+1466]
            mask = detector.regions(field, 1, view)[0]
            self.assertTrue(mask[380:400, 685:705].any(), scale)
        blank = np.full_like(field, (100, 128, 208))
        self.assertFalse(detector.regions(blank, 1, view)[0].any())
