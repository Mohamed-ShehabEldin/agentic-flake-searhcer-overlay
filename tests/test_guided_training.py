import copy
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

from flake_searcher.pipeline import AutoScanPipeline
from flake_searcher.review_dialog import ReviewDialog
from flake_searcher.training.review import make_review, read_record, sample
from flake_searcher.training.review_network import training_examples
from flake_searcher.training.suggestions import suggest_flake
from flake_searcher.training_tab import TrainingAiTab


class GuidedReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "example.review.json"
        self.photos = self.root / "input"
        self.photos.mkdir()
        for i in range(3):
            frame = np.full((250, 420, 3), (65, 105, 205), np.uint8)
            frame[95:155, 170:250] = (95, 163, 157)  # similar but different colour
            frame[55:115, 15:75] = (110, 190, 140)
            frame += i * 12
            (self.photos / f"{i}.png").write_bytes(cv2.imencode(".png", frame)[1].tobytes())
        self.project = make_review(self.photos, "Sample 5×")
        self.rows = self.project["images"]

    def test_detector_report_is_aggregate_and_leaves_review_intact(self):
        from tools.compare_methods import compare
        for i, row in enumerate(self.rows):
            row.update(decision="yes", xy=[45, 80], rgb=[140+i*12, 190+i*12, 110+i*12])
        self.rows.append(copy.deepcopy(self.rows[0]))
        before = copy.deepcopy(self.project)
        report = compare(self.project, 1, False, False, None)
        self.assertEqual(self.project, before)
        self.assertEqual(report["photos"], 3)
        self.assertEqual(set(report["methods"]), {"rgb", "contrast", "contour"})
        self.assertTrue(all(m["points"] == 3 for m in report["methods"].values()))
        self.assertNotIn(self.root.name, json.dumps(report))
        self.assertNotIn(self.rows[0]["name"], json.dumps(report))
        self.rows[0]["sha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "Photo has changed"):
            compare(self.project, 1, False, False, None)

    def dialog(self, neural=False):
        dlg = ReviewDialog(self.path, self.project, neural=neural)
        self.addCleanup(dlg.close)
        return dlg

    def test_multiple_targets_persist_and_stay_together_in_validation(self):
        from flake_searcher.training.review import positives, fit, compare
        tab = TrainingAiTab()
        self.addCleanup(tab.close)
        tab.colour_method.setCurrentIndex(2)
        dlg = ReviewDialog(self.path, self.project, tab)
        self.assertEqual(dlg.method.currentText(), "Calibrated contours")
        for i in range(2):
            dlg.select([45, 80])
            dlg.add_more.click()
            self.assertEqual(dlg.index, i)
            self.assertFalse(dlg.yes.isEnabled())
            dlg.select([45, 80])
            self.assertFalse(dlg.yes.isEnabled())
            dlg.select([180, 110])
            dlg.yes.click()
        saved = json.loads(self.path.read_text())
        self.assertEqual([p["xy"] for p in positives(saved["images"][0])], [[45, 80], [180, 110]])
        self.assertEqual(len(fit(saved, "contour").data["include"]), 4)
        result = compare(saved)
        self.assertEqual(len(result), 2)
        self.assertTrue(all(r[m]["region_ms"] >= 0 for r in result for m in ("rgb", "contrast", "contour")))
        dlg.compare_methods()
        self.assertIn("ms", dlg.info.text())
        self.assertIn("4/4 points", dlg.info.text())
        self.assertTrue(all(row["contrast"]["hits"] == 2 for row in result))
        dlg.go(0)
        dlg.clear_labels()
        self.assertFalse(positives(dlg.row))
        self.assertFalse(dlg.row["additional"])

    def test_neural_uses_both_targets_and_separate_background(self):
        dlg = self.dialog(neural=True)
        dlg.select([45, 80])
        dlg.add_more.click()
        dlg.select([180, 110])
        dlg.yes.click()
        self.assertTrue(dlg.background)
        dlg.select([180, 110])
        self.assertFalse(dlg.yes.isEnabled())
        dlg.select([300, 180])
        dlg.yes.click()
        saved = json.loads(self.path.read_text())
        negative, positive = training_examples(saved, lambda *args: None)
        self.assertEqual((len(negative), len(positive)), (25, 50))
        self.assertEqual(len(np.unique(positive, axis=0)), 2)

    def test_neural_multiple_marks_and_local_corrections(self):
        from flake_searcher.training.review import positives
        dlg = self.dialog(neural=True)
        dlg.select([45, 80])
        dlg.add_more.click()
        dlg.select([180, 110])
        dlg.yes.click()
        self.assertFalse(dlg.row["rejected"])  # suggestion isn't a label
        dlg.select([183, 114])
        self.assertFalse(dlg.yes.isEnabled())
        self.assertFalse(dlg.decide("no"))
        dlg.select([300, 180])
        dlg.add_more.click()
        self.assertFalse(dlg.train_button.isEnabled())
        self.assertIsNone(dlg.xy)
        self.assertEqual(dlg.index, 0)
        dlg.select([350, 160])
        dlg.yes.click()
        self.assertEqual(dlg.index, 1)
        self.assertFalse(dlg.row["rejected"])
        saved = json.loads(self.path.read_text())
        self.assertEqual([len(c) for c in training_examples(saved, lambda *_: None)], [50, 50])
        dlg.go(0)
        dlg.select([301, 181])
        self.assertFalse(dlg.yes.isEnabled())
        dlg.select([300, 180])
        dlg.remove_button.click()
        self.assertEqual([p["xy"] for p in dlg.row["rejected"]], [[350, 160]])
        dlg.select([45, 80])
        dlg.remove_button.click()
        self.assertEqual([p["xy"] for p in positives(dlg.row)], [[180, 110]])
        dlg.select([45, 80])
        dlg.reject_button.click()
        dlg.select([45, 80])
        dlg.yes.click()
        self.assertEqual(dlg.index, 0)
        row = json.loads(self.path.read_text())["images"][0]
        self.assertEqual([p["xy"] for p in positives(row)], [[180, 110], [45, 80]])
        self.assertEqual([p["xy"] for p in row["rejected"]], [[350, 160]])

    def test_neural_legacy_overlapping_patches_preserve_targets(self):
        self.rows[0].update(decision="yes", xy=[45, 80], rejected=[dict(xy=[46, 80])])
        before = copy.deepcopy(self.project)
        self.assertEqual([len(c) for c in training_examples(self.project, lambda *_: None)], [5, 25])
        self.assertEqual(before, self.project)

    def test_beginner_can_use_both_methods_and_expert_keeps_manual(self):
        tab = TrainingAiTab()
        self.addCleanup(tab.close)
        self.assertEqual(tab.training_method.count(), 2)
        tab.training_method.setCurrentIndex(1)
        self.assertTrue(tab.neural)
        self.assertTrue(tab.review_group.isVisibleTo(tab))
        self.assertFalse(tab.workspace_group.isVisibleTo(tab))
        tab.set_expert(True)
        tab.training_method.setCurrentIndex(2)
        self.assertTrue(tab.samples_group.isVisibleTo(tab))
        tab.set_expert(False)
        self.assertEqual(tab.training_method.currentIndex(), 1)
        self.assertTrue(tab.neural)

    def test_off_centre_target_and_distractor_with_changing_light(self):
        original = copy.deepcopy(self.rows[2])
        dlg = self.dialog()
        for i in (0, 1):
            self.assertFalse(dlg.suggested)
            dlg.select([45, 80])
            dlg.yes.click()
        self.assertTrue(dlg.suggested)
        self.assertLess(dlg.xy[0], 75)
        self.assertTrue(dlg.train_button.isEnabled())
        self.assertEqual(self.rows[2], original)
        self.assertEqual(json.loads(self.path.read_text())["images"][2], original)
        dlg.adapt.setChecked(False)
        self.assertEqual(dlg.xy, original["xy"])
        dlg.adapt.setChecked(True)
        self.assertLess(dlg.xy[0], 75)
        dlg.select([180, 110])
        dlg.adapt.setChecked(False)
        self.assertEqual(dlg.xy, [180, 110])
        self.assertFalse(dlg.train_button.isEnabled())
        self.assertFalse((self.root / "models").exists())
        dlg = self.dialog()
        self.assertTrue(dlg.suggested)
        dlg.go(0)
        self.assertEqual(dlg.xy, [45, 80])
        dlg.clear_labels()
        dlg.go(2)
        self.assertFalse(dlg.suggested)

    def test_skips_do_not_teach_and_rejected_colours_veto(self):
        row = self.rows[2]
        image = read_record(self.project, row)
        for r in self.rows[:2]:
            r.update(decision="yes", xy=[45, 80], rgb=sample(read_record(self.project, r), [45, 80]))
        self.rows[1]["decision"] = "unsure"
        self.assertIsNone(suggest_flake(self.project, row, image))
        self.rows[1]["decision"] = "yes"
        self.rows[1]["rejected"] = [{"xy": [45, 80], "rgb": self.rows[1]["rgb"]}]
        point = suggest_flake(self.project, row, image)
        self.assertTrue(point is None or point[0] > 75)
        self.assertIsNone(suggest_flake(self.project, row, np.full_like(image, 120)))

    def test_resume_after_first_click_and_skip_background(self):
        dlg = self.dialog(True)
        dlg.select([45, 80])
        dlg.yes.click()
        self.assertTrue(dlg.background)
        self.assertFalse(dlg.train_button.isEnabled())
        self.assertEqual(self.rows[0]["rejected"], [])
        with self.assertRaisesRegex(ValueError, "non-target"):
            training_examples(self.project, lambda *_: None)
        self.project = json.loads(self.path.read_text())
        dlg = self.dialog(True)
        self.assertTrue(dlg.background)
        dlg.skip.click()
        self.assertEqual(dlg.index, 1)
        self.assertEqual(self.project["images"][0]["decision"], "yes")
        self.assertFalse(self.project["images"][0]["rejected"])
        dlg.select([45, 80])
        dlg.yes.click()
        dlg.select([45, 80])
        self.assertFalse(dlg.yes.isEnabled())
        dlg.select([330, 130])
        dlg.yes.click()
        self.assertEqual(dlg.index, 2)
        self.assertTrue(dlg.suggested)
        self.assertTrue(dlg.train_button.isEnabled())
        negative, positive = training_examples(self.project, lambda *_: None)
        self.assertEqual(negative.shape, (25, 6))
        self.assertEqual(positive.shape, (50, 6))
        np.testing.assert_allclose(negative[0]*255, [217, 117, 77]*2)
        (self.photos / "1.png").write_bytes((self.photos / "0.png").read_bytes())
        with self.assertRaisesRegex(ValueError, "changed"):
            training_examples(self.project, lambda *_: None)

    def test_train_h5_in_review_and_load_explicitly(self):
        try:
            import tensorflow  # noqa: F401
        except ImportError:
            self.skipTest("TensorFlow required for training")
        dlg = self.dialog(True)
        for i in (0, 1):
            dlg.select([45, 80])
            dlg.yes.click()
            dlg.yes.click()
        with patch("flake_searcher.review_dialog.library_root", return_value=self.root), \
                patch("flake_searcher.review_dialog.QMessageBox.warning") as warn:
            dlg.train_button.click()
            warn.assert_not_called()
        self.assertIsNone(dlg.selected_model)
        self.assertEqual(dlg.saved_model.suffix, ".h5")
        self.assertEqual(dlg.saved_model.parent, self.root / "models")
        dlg.use_button.click()
        pipeline = AutoScanPipeline()
        pipeline.load_model_from_path(dlg.selected_model)
        self.assertEqual(pipeline._model.input_shape, (None, 6))
        self.assertEqual(pipeline._model.output_shape, (None, 3))
        mask, _, stats = pipeline.test(read_record(self.project, self.rows[0]), ratio=5)
        self.assertTrue(mask[16, 9])
        self.assertFalse(mask[40, 65])
        self.assertGreater(stats["filtered"], 0)
