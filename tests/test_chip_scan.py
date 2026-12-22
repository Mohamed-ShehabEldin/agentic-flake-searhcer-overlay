import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import cv2
import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from flake_searcher.autoscan_tab import ScanWorker
from flake_searcher.chip_dialog import ChipDialog
from flake_searcher.chip_scan import ChipPlan, ChipRoute
from flake_searcher.local_detector import LocalDetector
from flake_searcher.training.review import fit, compare, make_review
from test_scan_sequences import FakeStage, EmptyPipeline

CHIP = (199, 110, 160)
BASE = (189, 177, 155)


def field(kind):
    frame = np.full((100, 160, 3), CHIP, np.uint8)
    if kind in ("left", "base"):
        frame[:, :80] = BASE
    if kind in ("right", "base"):
        frame[:, 80:] = BASE
    if kind == "dark":
        frame[:] = 9
    return frame


class ChipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_departure_edge_is_not_the_opposite_edge(self):
        route = ChipRoute(ChipPlan(CHIP, "edge", dx=15, dy=-5))
        self.assertEqual(route.observe(field("left")), (("X", 15),))
        self.assertEqual(route.observe(field("full")), (("X", 15),))
        self.assertEqual(route.observe(field("right")), (("Y", -5),))
        self.assertEqual(route.observe(field("right")), (("X", -15),))
        self.assertEqual(route.observe(field("full")), (("X", -15),))
        self.assertEqual(route.observe(field("left")), (("Y", -5),))

    def test_full_frame_bridges_one_empty_gap(self):
        route = ChipRoute(ChipPlan(CHIP, "base", gap=2))
        for kind in ("left", "right", "base", "left", "full", "right", "dark"):
            self.assertEqual(route.observe(field(kind)), (("X", 10),))
        self.assertEqual(route.observe(field("base")), (("X", -20), ("Y", -10)))

    def test_empty_row_limit_mirror_and_one_pass(self):
        one = ChipRoute(ChipPlan(CHIP, "edge", height=0, mirrored=True))
        self.assertTrue(one.observe(field("right")))
        self.assertFalse(one.observe(field("left")))
        self.assertIn("Boundary", one.reason)
        row = ChipRoute(ChipPlan(CHIP, "edge", width=20))
        self.assertTrue(row.observe(field("left")))
        self.assertTrue(row.observe(field("right")))
        self.assertTrue(row.observe(field("base")))
        self.assertFalse(row.observe(field("dark")))
        self.assertIn("No chip", row.reason)
        limit = ChipRoute(ChipPlan(CHIP, dx=-20, width=30))
        self.assertEqual(limit.observe(field("full")), (("X", -20),))
        self.assertFalse(limit.observe(field("full")))
        self.assertIn("limit", limit.reason)

    def test_unusable_capture_never_moves(self):
        with self.assertRaises(ValueError):
            ChipPlan(CHIP, dx=0).validate()
        with self.assertRaises(ValueError):
            ChipPlan(CHIP, "edge", width=20000, height=20000).validate()
        blank = ChipRoute(ChipPlan(CHIP))
        self.assertFalse(blank.observe(field("base")))
        with self.assertRaises(ValueError):
            blank.observe(None)

    def test_scan_worker_zigzags_and_stops_when_next_row_empty(self):
        stage = FakeStage()
        observed = []
        class Camera:
            def get_screenshot(self):
                xy = stage.x, stage.y
                observed.append(xy)
                kind = {0: "left", 10: "full", 20: "right"}[stage.x]
                return field(kind if stage.y > -20 else "dark")
        job = ScanWorker(stage, Camera(), EmptyPipeline(), "x", 3, 10, .1, 5, -10, .1,
                         False, "", 5, 100, 1, True, object())
        job.route = ChipRoute(ChipPlan(CHIP, "edge", width=20, height=40))
        with patch("flake_searcher.autoscan_tab.time.sleep"):
            job.run()
        self.assertEqual(observed, [(x, y) for y in (0,-10,-20)
                                    for x in ((20,10,0) if y == -10 else (0,10,20))])
        self.assertIn("No chip", job.reason)

    def test_frozen_camera_stops_smart_scan_before_another_move(self):
        stage = FakeStage()
        class Camera:
            def get_screenshot(self):
                return field("full")
        job = ScanWorker(stage, Camera(), EmptyPipeline(), "x", 21, 10, .1, 5, -10, .1,
                         False, "", 5, 100, 1, True, object())
        job.route = ChipRoute(ChipPlan(CHIP))
        with patch("flake_searcher.autoscan_tab.time.sleep"):
            job.run()
        self.assertEqual((stage.x, stage.y), (20, 0))
        self.assertTrue(job._stop)
        self.assertIn("identical", job.reason)

    def test_ambiguous_bright_regions_stop_instead_of_turning(self):
        for mode in ("edge", "base"):
            for light in ((255, 255, 255), tuple(c+45 for c in CHIP)):
                with self.subTest(mode=mode, light=light):
                    stage = FakeStage()
                    frame = field("full")
                    frame[:, 90 if mode == "edge" else 0:] = light
                    class Camera:
                        def get_screenshot(self):
                            return frame if stage.x else field("full")
                    job = ScanWorker(stage, Camera(), EmptyPipeline(), "x", 21, 10, .1, 5, -10, .1,
                                     False, "", 5, 100, 1, True, object())
                    job.route = ChipRoute(ChipPlan(CHIP, mode))
                    with patch("flake_searcher.autoscan_tab.time.sleep"):
                        job.run()
                    self.assertEqual((stage.x, stage.y), (10, 0))
                    self.assertTrue(job._stop)
                    self.assertIn("exposure", job.reason)

    def test_boundaries_survive_small_glare_and_moderate_exposure_change(self):
        for terminal in ("dark", "base"):
            route = ChipRoute(ChipPlan(CHIP, "base"))
            image = field("full")+20
            image[10:18, 70:90] = 255
            self.assertEqual(route.observe(image), (("X", 10),))
            self.assertEqual(route.observe(field(terminal)), (("X", -10), ("Y", -10)))

    def test_preview_requires_sample_and_reapproval(self):
        d = ChipDialog(None, field("full"), "output")
        d.show()
        self.app.processEvents()
        self.assertFalse(d.start.isEnabled())
        QTest.mouseClick(d.image, Qt.LeftButton)
        self.app.processEvents()
        self.assertLess(d.image.geometry().bottom(), d.mode.y())
        d.review.click()
        d.confirm.setChecked(True)
        self.assertTrue(d.start.isEnabled())
        self.assertEqual(d.mode.currentIndex(), 1)
        d.mode.setCurrentIndex(0)
        self.assertFalse(d.start.isEnabled())
        d.reject()

    def test_colour_contour_saved_format_and_geometry(self):
        with tempfile.TemporaryDirectory() as folder:
            for n in (0, 1):
                image = field("full")[:, :, ::-1].copy()
                image[20:65, 40:85] = (214, 140, 125)
                image[75:85, 10:150] = (214, 140, 125)
                Path(folder, f"{n}.png").write_bytes(cv2.imencode(".png", image+n)[1].tobytes())
            project = make_review(folder, "Example 5x")
            for i, item in enumerate(project["images"]):
                item.update(decision="yes", xy=[60, 40], rgb=[125+i, 140+i, 214+i])
            detector = fit(project, "contour")
            mask, _, _, count = detector.regions(image, 5)
            self.assertEqual(count, 1)
            self.assertTrue(mask[8, 12])
            self.assertFalse(mask[16, 12])
            self.assertTrue(all(r["contour"]["largest_hit"] for r in compare(project)))
            with self.assertRaises(ValueError):
                LocalDetector(dict(detector.data, max_aspect=float("nan")))
