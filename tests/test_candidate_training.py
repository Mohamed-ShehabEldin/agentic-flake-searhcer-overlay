import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import cv2
import numpy as np
from PyQt5.QtWidgets import QApplication

from flake_searcher import candidate_cnn as cnn
from flake_searcher.candidate_dialog import CandidateReview
from flake_searcher.local_detector import LocalDetector
from flake_searcher.review_dialog import ReviewDialog
from flake_searcher.training.review import make_review, sample_area, sample
from flake_searcher.training_tab import TrainingAiTab


class CandidateTraining(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        photos = self.root / "photos"
        photos.mkdir()
        self.frame = np.full((180,300,3), (70,115,205), np.uint8)
        self.frame[25:80,20:75] = (130,165,140)
        self.frame[100:145,160:265] = (130,165,140)
        (photos / "field.png").write_bytes(cv2.imencode(".png", self.frame)[1].tobytes())
        self.project = make_review(photos, "Test")
        tab = TrainingAiTab()
        self.addCleanup(tab.close)
        tab.training_method.setCurrentIndex(2)
        self.d = ReviewDialog(self.root/"test.review.json", self.project, tab)
        self.addCleanup(self.d.close)
        self.assertTrue(self.d.cascade)
        self.d.select([45,50])
        self.d.yes.click()

    def test_median_patch_and_border(self):
        image = np.broadcast_to(np.array([1,2,3], np.uint8), (3648,5440,3))
        self.assertEqual(sample_area(image, [200,200]).shape, (13,13,3))
        self.assertEqual(sample_area(image, [0,0]).shape, (7,7,3))
        patch_rgb = sample_area(image, [200,200]).copy()
        patch_rgb[6,6] = 255
        self.assertEqual(sample(patch_rgb, [6,6]), [3,2,1])

    def test_screen_only_keeps_selected_component(self):
        detector, items = cnn.propose(self.project, lambda *_: None)
        self.assertEqual(len(items), 2)
        with self.assertRaises(ValueError):
            cnn.examples(self.project, items, lambda *_: None)
        detector.verifier = object()
        with patch.object(cnn, "scores", return_value=np.array([.9,.2])):
            mask, _, _, count = detector.regions(self.frame, 1)
        self.assertEqual(count, 1)
        self.assertEqual(mask[50,45], 1)
        self.assertEqual(mask[125,200], 0)

    def test_confirmed_contours_come_first_without_automatic_labels(self):
        self.project["images"][0]["xy"] = [200,125]
        _, items = cnn.propose(self.project, lambda *_: None)
        self.assertEqual([item.marked for item in items], [True, False])
        self.assertGreater(items[0].box[0], 100)
        self.assertIsNone(cnn.decision(self.project, items[0]))

    def test_candidate_dialog_through_pipeline(self):
        from flake_searcher.pipeline import AutoScanPipeline
        def inspect(dialog):
            self.assertFalse(dialog.train_btn.isEnabled())
            dialog.keep.click()
            dialog.skip.click()
            self.assertFalse(dialog.train_btn.isEnabled())
            dialog.reject_btn.click()
            self.assertTrue(dialog.train_btn.isEnabled())
            dialog.train_btn.click()
        with patch.object(CandidateReview, "exec_", inspect), \
                patch("flake_searcher.candidate_dialog.library_root", return_value=self.root), \
                patch("flake_searcher.candidate_dialog.QMessageBox.warning") as warn:
            self.d.train_button.click()
            warn.assert_not_called()
        self.assertIsNone(self.d.selected_model)
        self.assertTrue(self.d.saved_model.name.endswith(".flake.json"))
        saved = json.loads(self.d.path.read_text())
        _, items = cnn.propose(saved, lambda *_: None)
        self.assertEqual([cnn.decision(saved, obj) for obj in items], ["keep","reject"])
        pipeline = AutoScanPipeline()
        pipeline.load_model_from_path(self.d.saved_model)
        loaded = pipeline._model
        self.assertIsInstance(loaded, LocalDetector)
        self.assertEqual(loaded.data["format"], "flake-cascade-v1")
        self.assertEqual(loaded.data["mode"], "median-contour")
        self.assertEqual(loaded.regions(self.frame, 1)[0].shape, self.frame.shape[:2])
        pipeline.test(self.frame.copy())
        with self.assertRaises(ValueError):
            LocalDetector(dict(loaded.data, weights=[]))
        self.d.clear_labels()
        self.assertNotIn("candidate_labels", self.d.row)
