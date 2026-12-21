import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
from PyQt5.QtWidgets import QApplication

from flake_searcher.a_eye_tab import A_Eye_Tab, FolderInferenceWorker
from flake_searcher.autoscan_tab import ScanWorker
from flake_searcher.library import model_files
from flake_searcher.local_detector import LocalDetector
from flake_searcher.paths import PROJECT_ROOT
from flake_searcher.pipeline import AutoScanPipeline


STARTERS = PROJECT_ROOT / "models/starters"
MONO = STARTERS / "gr-monolayer-5x.flake.json"
GATE = STARTERS / "gr-good_for_gate-5x.flake.json"
OTHER = STARTERS / "gr-good_for_gate-100x.flake.json"


class StarterTests(unittest.TestCase):
    def test_all_starters_load_and_reject_flat_substrate(self):
        models = [p for p in model_files() if p.parent == STARTERS]
        self.assertEqual(len(models), 8)
        samples = 0
        for path in models:
            with self.subTest(path=path.name):
                model = LocalDetector.load(path)
                self.assertEqual(model.data["target"] + ".flake.json", path.name)
                self.assertEqual(model.data["examples"], len(model.data["include"]))
                samples += model.data["examples"]
                frame = np.full((213, 301, 3), (91, 108, 220), np.uint8)
                self.assertFalse(model.regions(frame, 5)[0].any())
        self.assertEqual(samples, 109)

    def test_invalid_replacement_keeps_both_versions(self):
        pipeline = AutoScanPipeline()
        with self.assertRaises(ValueError):
            pipeline.load_model_from_path(GATE, second=True)
        pipeline.load_model_from_path(MONO)
        pipeline.load_model_from_path(GATE, second=True)
        pair = pipeline._model, pipeline.second_model
        for path, second in [(OTHER, False), (OTHER, True), (MONO, True), (GATE, False)]:
            with self.assertRaises(ValueError):
                pipeline.load_model_from_path(path, second=second)
            self.assertEqual(pair, (pipeline._model, pipeline.second_model))
        pipeline.clear_second()
        pipeline.load_model_from_path(OTHER)

    def test_optional_selector_keeps_the_first_model(self):
        app = QApplication.instance() or QApplication([])
        tab = A_Eye_Tab(None)
        self.addCleanup(tab.close)
        self.assertTrue(tab.second_models.isHidden())
        tab.models.activated.emit(tab.models.findData(str(MONO)))
        self.assertFalse(tab.second_models.isHidden())
        self.assertEqual(tab.second_models.findData(str(OTHER)), -1)
        tab.second_models.activated.emit(tab.second_models.findData(str(GATE)))
        tab.refresh_models()
        self.assertEqual(tab.second_models.currentData(), str(GATE))
        with patch("flake_searcher.a_eye_tab.QFileDialog.getOpenFileName", return_value=("", "")):
            tab.chose_model_btn.click()
            tab.second_models.activated.emit(tab.second_models.count()-1)
        self.assertEqual(tab.pipeline.second_path, GATE)
        tab.second_models.activated.emit(0)
        app.processEvents()
        self.assertIsNone(tab.pipeline.second_path)
        self.assertEqual(tab.pipeline.active_path, MONO)


class PairTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.pipeline = AutoScanPipeline()
        for slot, colours in (("A", [50, 100]), ("B", [100, 150])):
            data = dict(format="flake-color-v1", mode="rgb", target=slot,
                        include=[[v, v, v, 1] for v in colours], exclude=[],
                        um_per_pixel=0, min_width_um=0, min_height_um=0)
            path = self.folder / (slot + ".flake.json")
            path.write_text(json.dumps(data))
            self.pipeline.load_model_from_path(path, second=slot == "B")
        self.image = np.zeros((73, 193, 3), np.uint8)
        for x, value in ((0, 50), (60, 100), (120, 150)):
            self.image[:50, x:x+50] = value

    def test_model_paths_on_legacy_windows_console(self):
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        path = self.folder / "測定 5×.flake.json"
        path.write_bytes(MONO.read_bytes())
        with patch("sys.stdout", out):
            self.pipeline.clear_second()
            self.pipeline.load_model_from_path(path)
        self.assertEqual(self.pipeline.active_path, path.resolve())

    def test_legacy_file_detection_accepts_non_ascii_paths(self):
        model = Mock()
        model.predict.side_effect = lambda x, **kw: np.tile([0, 1, 0], (len(x), 1))
        self.pipeline.clear_second()
        self.pipeline._model = model
        path = self.folder / "測定 5×.png"
        path.write_bytes(cv2.imencode(".png", self.image)[1].tobytes())
        mask, _, _ = self.pipeline.test(str(path), ratio=5)
        self.assertTrue(mask.all())

    def test_union_counts_each_sample_once_and_preserves_input(self):
        original = self.image.copy()
        mask, display, stats = self.pipeline.test(self.image, ratio=5, radius=2)
        np.testing.assert_array_equal(original, self.image)
        self.assertEqual(stats["per_model"], (200, 200))
        self.assertEqual(stats["overlap"], 100)
        self.assertEqual(stats["filtered"], 300)
        self.assertEqual(mask.sum(), 300)
        self.assertEqual(stats["matches"], "AB")
        self.assertEqual(display[2, [2, 62, 122]].tolist(),
                         [[0, 255, 0], [0, 255, 255], [255, 0, 255]])

    def test_mixed_detector_grid_alignment(self):
        legacy = Mock()
        legacy.predict.side_effect = lambda x, **kw: np.tile([0, 1, 0], (len(x), 1))
        self.pipeline.second_model = legacy
        mask, _, stats = self.pipeline.test(self.image, ratio=5)
        self.assertEqual(mask.shape, (15, 39))
        self.assertTrue(mask.all())
        self.assertEqual(stats["overlap"], 200)

    def test_folder_filters_originals_and_records_each_match(self):
        for value in (0, 50, 100, 150):
            path = self.folder / f"測定 {value}.png"
            path.write_bytes(cv2.imencode(".png", np.full_like(self.image, value))[1].tobytes())
        worker = FolderInferenceWorker(self.pipeline, str(self.folder), 5, 100, 2)
        worker.run()
        files = sorted((self.folder / "a_eye_results").glob("*.png"))
        self.assertEqual({p.name.split("_")[1] for p in files}, {"A", "B", "AB"})
        for result in files:
            self.assertEqual(result.read_bytes(), (self.folder / result.name.split("_")[-1]).read_bytes())

    @patch("flake_searcher.autoscan_tab.time.sleep")
    def test_scan_snapshot_saves_second_only_match(self, _sleep):
        stage = Mock()
        stage.get_x.return_value = stage.get_y.return_value = stage.get_z.return_value = 0
        camera = Mock()
        camera.get_screenshot.return_value = np.full_like(self.image, 150)
        destination = self.folder / "試料 5×"
        destination.mkdir()
        worker = ScanWorker(stage, camera, self.pipeline, "x", 1, 1, 1, 1, 1, 1,
                            False, str(destination), 5, 100, 2, False, None)
        self.pipeline.clear_second()
        worker.run()
        self.assertEqual(len(list(destination.glob("s*_B_x0_y0_z0.png"))), 1)
