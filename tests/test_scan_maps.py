"""Real worker, synthetic fields and simulated serial only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np
from PyQt5.QtCore import QEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMessageBox

from flake_searcher.chip_scan import ChipPlan
from flake_searcher.main_window import MainWindow
from flake_searcher.quick_scan import QuickScan
from flake_searcher.scan_edits import revise
from flake_searcher.scan_files import ScanFiles
from flake_searcher.scan_maps import Atlas
from flake_searcher.stage_map import Axes
from test_motion_controller import DynamicSerial, controller_with


def read_image(path):
    return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)


def scene():
    # Two independent, tilted chips and two distinct landmarks on one field.
    rgb = np.full((360, 640, 3), (30, 43, 49), np.uint8)
    for x in (0, 320):
        vertices = np.array([[25+x, 60], [255+x, 18], [289+x, 285], [77+x, 333]])
        cv2.fillConvexPoly(rgb, vertices, (140, 51, 66))
    cv2.circle(rgb, (120, 100), 17, (215, 160, 65), -1)
    cv2.circle(rgb, (201, 52), 7, (36, 164, 185), -1)
    return rgb


def result(bgr, **kwargs):
    found = bgr[100, 120, 2] == 215
    mask = np.zeros((bgr.shape[0]//10, bgr.shape[1]//10), np.uint8)
    if found:
        mask[10, 12] = mask[5, 20] = 1
    return mask, bgr, dict(filtered=int(mask.sum()), regions=int(mask.sum()))


class FolderTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class OutputTests(FolderTest):
    def test_smart_geometry_and_overlapping_fields(self):
        for mode in ("mixed", "hits", "all"):
            with self.subTest(mode=mode):
                files = ScanFiles(self.root)
                route = SimpleNamespace(original=ChipPlan((140, 51, 66)), last_overlap=None)
                job = SimpleNamespace(files=files, axes=Axes("down", "left"), route=route,
                                      fast_angle=10, slow_angle=20, fast_axis="x", mode=mode)
                atlas = Atlas(job)
                # Stage -Y reveals right, +X reveals down. Reverse on the second row.
                rgb = scene()
                for i, (x, y) in enumerate([(0, 0), (240, 0), (240, 160), (0, 160)]):
                    route.last_overlap = [None, .4, .2, .4][i]
                    tile = rgb[y:y+200, x:x+400]
                    bgr = cv2.cvtColor(tile, cv2.COLOR_RGB2BGR)
                    mask, _, stats = result(bgr)
                    hit = bool(stats["filtered"])
                    path = None
                    if hit or mode != "hits":
                        path, _ = files.photo(bgr, "tile", not hit and mode == "mixed")
                    atlas.add(tile, bgr, (y//8, -x//24, 0), path, mask, stats["regions"], route.last_overlap)
                atlas.render(Event(), partial=True)
                folder = files.meta
                index = json.loads((folder/"fields.json").read_text())
                self.assertEqual(index["placement"], ["measured overlap"]*2)
                self.assertTrue(index["partial"])
                self.assertEqual([f["origin"] for f in index["fields"]],
                                 [[18,18], [258,18], [258,178], [18,178]])
                self.assertEqual([p["candidate"] for p in index["fields"][0]["candidates"]], [1,2])
                outline = read_image(folder/"outline.png")
                self.assertEqual(outline.shape[:2], (396,676))
                contours = cv2.findContours((outline[:,:,0]<128).astype('uint8'),
                                           cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
                self.assertEqual(len(contours), 2)
                marks = read_image(folder/"candidates.png")
                self.assertTrue((marks[114:132,134:152,0] < 100).any())
                self.assertEqual((folder/"colour.jpg").exists(), mode != "hits")
                if mode != "hits":
                    colour = read_image(folder/"colour.jpg")
                    self.assertGreater(colour[118, 138, 2], 190)
                    self.assertGreater(colour[118, 138, 1], 135)
                    self.assertGreater(colour[120,338].min(), 235)

    def test_discard_only_unchanged_run_files(self):
        old = self.root/"tile.png"
        old.write_bytes(b"before")
        files = ScanFiles(self.root)
        image = scene()
        changed, _ = files.photo(image, "tile")
        changed.write_bytes(b"operator replacement")
        new, _ = files.photo(image, "tile", True)
        other = files.previews/"operator.jpg"
        other.write_bytes(b"other")
        self.assertEqual(files.discard(), 1)
        self.assertEqual(changed.read_bytes(), b"operator replacement")
        self.assertEqual(old.read_bytes(), b"before")
        self.assertFalse(new.exists())
        self.assertEqual(other.read_bytes(), b"other")

    def test_saving_choice_does_not_convert_smart_to_regular(self):
        plan = QuickScan()
        self.assertEqual(plan.saving, "mixed")
        for value, mode in [("no","hits"), ("yes","all"), ("mixed","mixed")]:
            plan = revise(plan, [("save_all", value)])
            self.assertTrue(plan.smart)
            self.assertEqual(plan.saving, mode)
        self.assertEqual(plan.edit("photos only").saving, "all")


class ScanIntegrationTests(FolderTest):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.window = MainWindow()
        self.scan = self.window.autoscan_tab
        self.window.tab_widget.setCurrentWidget(self.scan)
        self.scan.regular_btn.click()
        self.scan.saving_folder_lineEdit.setText(str(self.root))
        self.mc = controller_with(DynamicSerial())
        self.window.manual_tab.motion_controller = self.mc
        self.scan.x_multible.setValue(2)
        self.scan.y_multible.setValue(2)
        self.scan.x_angle_bx.setValue(10)
        self.scan.y_angle_bx.setValue(10)
        self.scan.zigizag_chkbx.setChecked(True)
        self.frame = scene()
        pipe = self.window.A_Eye_Tab.pipeline
        pipe._model = object()
        pipe.test = result
        self.window.image_frame_manager.get_screenshot = self.grab
        settle = patch("flake_searcher.autoscan_tab.SETTLE_S", .02)
        settle.start()
        self.addCleanup(settle.stop)
        self.app.processEvents()

    def grab(self):
        x, y = self.mc.get_x()*32, self.mc.get_y()*18
        return self.frame[y:y+180, x:x+320].copy()

    def wait(self, condition):
        for _ in range(500):
            if condition():
                return
            QTest.qWait(10)
        self.fail("Worker timed out")

    def tearDown(self):
        if self.scan.worker:
            self.scan.stop_scan()
            self.wait(lambda: self.scan.worker is None)
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def test_real_mixed_files_and_reference(self):
        s = self.scan
        s.start_scan()
        self.wait(lambda: s.worker is None)
        self.assertEqual(s.scan_counts["state"], "finished")
        self.assertEqual(s.scan_counts["candidate_regions"], 2)
        self.assertEqual(len(list(self.root.glob("*.png"))), 1)
        self.assertEqual(len(s.scan_fields), 1)
        np.testing.assert_array_equal(s.scan_fields[0].load(), self.frame[:180,:320])
        previews = list((self.root/"previews").glob("*.jpg"))
        self.assertEqual(len(previews), 3)
        self.assertEqual(read_image(previews[0]).shape, (45,80,3))
        self.assertTrue((self.root/"meta"/"colour.jpg").exists(), s.scan_info.text())

    def test_stop_keeps_partial_and_journal(self):
        s = self.scan
        s.start_scan()
        self.wait(lambda: s.scan_counts["positions"] >= 1)
        s.stop_btn.click()
        self.wait(lambda: s.worker is None)
        self.assertEqual(s.scan_counts["state"], "stopped")
        self.assertEqual(len(s.journal.session), 1)
        self.assertTrue(json.loads((self.root/"meta"/"fields.json").read_text())["partial"])
        self.assertTrue(list(self.root.glob("*.png")))

    def test_skip_maps_keeps_all_photos_and_motion_plan(self):
        s = self.scan
        s.save_all_rad.setChecked(True)
        s.start_scan()
        s.skip_btn.click()
        self.wait(lambda: s.worker is None)
        self.assertEqual(len(list(self.root.glob("*.png"))), 4)
        self.assertFalse((self.root/"meta").exists())
        self.assertEqual(s.scan_counts["state"], "finished")

    def test_failed_map_keeps_originals(self):
        s = self.scan
        old = ScanFiles.write
        def fail(files, path, data):
            if path.name == "candidates.png":
                raise OSError("map write failure")
            return old(files, path, data)
        with patch.object(ScanFiles, "write", fail):
            s.start_scan()
            self.wait(lambda: s.worker is None)
        self.assertIn("map write failure", s.scan_info.text())
        self.assertEqual(len(list(self.root.glob("*.png"))), 1)
        self.assertEqual(len(list((self.root/"previews").glob("*.jpg"))), 3)
        self.assertFalse((self.root/"meta").exists())

    def test_skip_from_agent_during_render(self):
        s = self.scan
        reached, resume = Event(), Event()
        old = ScanFiles.write
        def pause(files, path, data):
            old(files, path, data)
            if path.name == "outline.png":
                reached.set()
                resume.wait(4)
        with patch.object(ScanFiles, "write", pause):
            s.start_scan()
            try:
                self.wait(reached.is_set)
                self.window.tab_widget.setCurrentWidget(self.window.agent)
                self.window.agent.refresh()
                self.window.agent.skip_maps.click()
                self.assertTrue(s.worker.skip.is_set())
            finally:
                resume.set()
            self.wait(lambda: s.worker is None)
        self.assertTrue(s.scan_fields)
        self.assertFalse((self.root/"meta").exists())
        self.assertIn("Maps skipped", s.scan_info.text())

    def test_abort_during_confirmation_preserves_previous_files(self):
        s = self.scan
        old = self.root/"old.png"
        old.write_bytes(b"old")
        s.start_scan()
        self.wait(lambda: s.scan_counts["positions"] >= 1)
        def confirm(*args):
            self.assertTrue(s.worker._stop)
            self.wait(lambda: s._deferred)
            return QMessageBox.Discard
        with patch.object(QMessageBox, "question", side_effect=confirm):
            s.abort_scan()
        self.wait(lambda: s.worker is None)
        self.assertEqual(list(self.root.iterdir()), [old])
        self.assertFalse(s.scan_counts)
        self.assertFalse(s.candidates)
        self.assertFalse(s.journal.session)
        self.assertTrue(s.start_btn.isEnabled())

    def test_abort_cancel_is_stop(self):
        s = self.scan
        s.start_scan()
        self.wait(lambda: s.scan_counts["positions"] >= 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            s.abort_scan()
        self.wait(lambda: s.worker is None)
        self.assertTrue(s.scan_fields)
        self.assertEqual(s.scan_counts["state"], "stopped")
