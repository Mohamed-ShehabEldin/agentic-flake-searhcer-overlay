import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import cv2
import numpy as np
from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from flake_searcher.review_dialog import ReviewDialog, open_review
from flake_searcher.training.review import make_review, save_review, positives
from flake_searcher.training.regions import (
    GOOD, EMPTY, NEGATIVE, EXCLUDED, FORMAT, labels_for, encode, decode, select_region, paint,
)
from flake_searcher.training.review_network import training_examples
from flake_searcher.training_tab import TrainingAiTab


class NeuralRegions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        photos = self.root / "input"
        photos.mkdir()
        self.path = self.root / "test.review.json"
        frame = np.full((90, 155, 3), (70, 100, 200), np.uint8)
        frame[10:30, 10:30] = (90, 150, 110)
        frame[40:60, 50:70] = (90, 150, 110)
        frame[20:50, 110:140] = (15, 15, 165)
        for i in range(2):
            (photos / f"{i}.png").write_bytes(cv2.imencode(".png", frame+i)[1].tobytes())
        self.project = make_review(photos, "Test")
        self.project["format"] = FORMAT
        save_review(self.path, self.project)

    def open(self):
        self.d = ReviewDialog(self.path, json.loads(self.path.read_text()), neural=True)
        self.addCleanup(self.d.close)
        self.d.resize(900, 620)
        self.d.show()
        self.app.processEvents()
        self.e = self.d.editor
        self.v = self.e.canvas

    def point(self, x, y):
        self.app.processEvents()
        rect = self.v.bounds()
        return (rect.topLeft()+QPointF(x+.5, y+.5)*(rect.width()/155)).toPoint()

    def click(self, x, y, label):
        self.e.labels.button(label).click()
        QTest.mouseClick(self.v, Qt.LeftButton, pos=self.point(x, y))

    def test_hand_picked_pixels_inside_exclusion_and_reset(self):
        self.open()
        self.click(20, 20, EXCLUDED)
        self.e.tool.setCurrentText("Single pixel")
        self.click(20, 20, GOOD)
        self.click(21, 20, GOOD)
        self.click(20, 20, NEGATIVE)
        self.e.fill.click()
        self.e.fill.click()
        self.assertEqual(np.count_nonzero(self.v.mask == EXCLUDED), 398)
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved["images"][0]["pins"], [[20,20,GOOD],[21,20,GOOD]])
        neg, pos = training_examples(saved, lambda *_: None)
        self.assertEqual(len(neg), 90*155-400)
        np.testing.assert_allclose(pos[:,3:]*255, [[110,150,90]]*2)
        self.e.reset.click()
        self.assertFalse(self.v.mask.any())
        cleared = json.loads(self.path.read_text())
        self.assertFalse(cleared["images"][0]["pins"])
        self.assertEqual(saved["images"][1], cleared["images"][1])
        self.e.undo.click()
        self.assertEqual(json.loads(self.path.read_text()), saved)
        self.d.close()
        self.open()
        self.d.go(0)
        self.assertEqual(self.v.mask[20,20], GOOD)
        self.assertEqual(self.v.mask[20,22], EXCLUDED)

    def test_single_pixel_survives_large_area_subsampling(self):
        frame = np.zeros((200, 200, 3), np.uint8)
        frame[45, 40] = (11, 99, 123)
        mask = np.full(frame.shape[:2], GOOD, np.uint8)
        mask[1,1] = NEGATIVE
        row = self.project["images"][0]
        row.update(decision="yes", regions=encode(mask), region_shape=list(mask.shape), pins=[[40,45,GOOD]])
        with patch("flake_searcher.training.review_network.read_record", return_value=frame):
            _, pos = training_examples(self.project, lambda *_: None)
        self.assertEqual(len(pos), 16384)
        np.testing.assert_allclose(pos[0,3:]*255, [123,99,11])

    def test_background_first_then_cut_out_two_flakes_and_one_uncertain_area(self):
        self.open()
        self.e.fill.click()
        self.assertFalse(self.d.train_button.isEnabled())
        self.assertFalse(self.v.mask.any())
        self.e.cancel.click()
        self.assertFalse(self.v.mask.any())
        self.e.fill.click()
        self.e.fill.click()
        self.assertTrue((self.v.mask == NEGATIVE).all())
        self.click(20, 20, GOOD)
        self.click(60, 50, GOOD)
        self.click(120, 25, EXCLUDED)
        self.assertEqual(len(positives(self.d.row)), 2)
        self.assertTrue(self.d.train_button.isEnabled())
        saved = json.loads(self.path.read_text())
        mask = self.v.mask.copy()
        self.assertEqual(np.count_nonzero(mask == EXCLUDED), 900)
        self.assertEqual(np.count_nonzero(mask == GOOD), 800)
        negative, positive = training_examples(saved, lambda *_: None)
        self.assertEqual(len(positive), 800)
        self.assertEqual(len(negative), 90*155-800-900)
        np.testing.assert_allclose(negative[:, 3:]*255, np.tile([200,100,70], (len(negative), 1)))
        np.testing.assert_allclose(positive[:, 3:]*255, np.tile([110,150,90], (800, 1)))
        self.d.close()
        self.open()
        self.assertEqual(self.d.index, 1)
        self.assertFalse(self.v.mask.any())
        self.d.go(0)
        np.testing.assert_equal(self.v.mask, mask)
        self.click(20, 20, NEGATIVE)
        self.click(120, 25, NEGATIVE)
        np.testing.assert_equal(self.v.mask, mask)

    def test_fill_preview_and_brush_do_not_cross_protected_regions(self):
        self.open()
        self.click(20, 20, GOOD)
        self.click(120, 25, EXCLUDED)
        self.e.fill.click()
        self.e.fill.click()
        self.assertEqual(self.v.mask[20,20], GOOD)
        self.assertEqual(self.v.mask[25,120], EXCLUDED)
        self.assertEqual(self.v.mask[30,80], NEGATIVE)
        self.e.undo.click()
        self.assertEqual(self.v.mask[30,80], EMPTY)
        self.e.redo.click()
        self.assertEqual(self.v.mask[30,80], NEGATIVE)
        self.e.labels.button(EMPTY).click()
        self.e.radius.setValue(2)
        QTest.mousePress(self.v, Qt.LeftButton, pos=self.point(70, 30))
        QTest.mouseRelease(self.v, Qt.LeftButton, pos=self.point(90, 30))
        self.assertEqual(self.v.mask[30,80], EMPTY)
        self.assertEqual(self.v.mask[35,80], NEGATIVE)
        self.e.tool.setCurrentText("Brush")
        self.e.labels.button(NEGATIVE).click()
        QTest.mousePress(self.v, Qt.LeftButton, pos=self.point(10, 25))
        QTest.mouseRelease(self.v, Qt.LeftButton, pos=self.point(130, 25))
        self.assertEqual(self.v.mask[25,20], GOOD)
        self.assertEqual(self.v.mask[25,120], EXCLUDED)
        self.v.magnify(2)
        self.e.tool.setCurrentText("Small patch")
        self.click(80, 45, GOOD)
        self.assertEqual(np.count_nonzero(self.v.mask == GOOD), 425)
        self.d.go(1)
        self.assertFalse(self.e.undo.isEnabled())

    def test_freehand_cuts_out_background_and_preserves_islands(self):
        from PyQt5.QtCore import QEvent
        from PyQt5.QtGui import QMouseEvent
        self.open()
        self.e.fill.click()
        self.e.fill.click()
        self.e.tool.setCurrentText("Freehand outline")
        for label, a, b in [(GOOD, 13, 25), (EXCLUDED, 9, 29), (NEGATIVE, 5, 35)]:
            self.e.labels.button(label).click()
            QTest.mousePress(self.v, Qt.LeftButton, pos=self.point(a, a))
            for x,y in [(a,b), (b,b), (b,a)]:
                self.app.sendEvent(self.v, QMouseEvent(QEvent.MouseMove, QPointF(self.point(x,y)),
                                                       Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
                self.v.repaint()
            QTest.mouseRelease(self.v, Qt.LeftButton, pos=self.point(a,a))
        self.assertEqual(self.v.mask[20,20], GOOD)
        self.assertEqual(self.v.mask[11,11], EXCLUDED)
        self.assertEqual(self.v.mask[6,6], NEGATIVE)
        self.e.undo.click()
        self.assertEqual(self.v.mask[11,11], NEGATIVE)

    def test_bad_write_restores_last_saved_labels(self):
        self.open()
        self.click(20, 20, GOOD)
        old = self.path.read_bytes()
        with patch("flake_searcher.region_editor.save_review", side_effect=OSError("full")), \
                patch("flake_searcher.region_editor.QMessageBox.warning") as warn:
            self.click(60, 50, NEGATIVE)
            warn.assert_called_once()
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(self.v.mask[50,60], EMPTY)
        self.assertFalse(self.d.train_button.isEnabled())
        self.click(60, 50, NEGATIVE)
        self.assertTrue(self.d.train_button.isEnabled())

    def test_original_point_review_stays_intact(self):
        self.project["format"] = "flake-review-v1"
        self.project["images"][0].update(decision="yes", xy=[20,20], rejected=[dict(xy=[150,75])])
        save_review(self.path, self.project)
        old = self.path.read_bytes()
        tab = TrainingAiTab()
        self.addCleanup(tab.close)
        tab.training_method.setCurrentIndex(1)
        def inspect(d):
            self.assertNotEqual(d.path, self.path)
            d.go(0)
            self.assertEqual(np.count_nonzero(d.editor.canvas.mask == GOOD), 25)
            self.assertEqual(np.count_nonzero(d.editor.canvas.mask == NEGATIVE), 25)
            d.editor.grow((60,50))
            self.assertEqual(np.count_nonzero(d.editor.canvas.mask == GOOD), 425)
        with patch.object(ReviewDialog, "exec_", inspect), patch("flake_searcher.review_dialog.QMessageBox.warning") as warn:
            open_review(tab, False, self.path)
            warn.assert_not_called()
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(len(list(self.root.glob("*.review.json"))), 2)

    def test_irregular_regions_and_malformed_masks(self):
        frame = np.zeros((50,50,3), np.uint8)
        frame[10:40,10:40] = 50
        frame[15:25,15:25] = 0
        labels = np.zeros(frame.shape[:2], np.uint8)
        select_region(frame, labels, (12,12), GOOD, 5)
        select_region(frame, labels, (0,0), NEGATIVE, 5)
        self.assertEqual(labels[20,20], EMPTY)
        paint(labels,(0,15),(48,15),2,EXCLUDED)
        self.assertEqual(labels[15,10], GOOD)
        self.assertEqual(labels[15,20], EXCLUDED)
        original = encode(labels)
        np.testing.assert_equal(decode(original, labels.shape), labels)
        for bad in [original[:-5], "abc", encode(labels+5), encode(np.zeros((60,60), np.uint8))]:
            with self.assertRaises(ValueError):
                decode(bad, labels.shape)
        with self.assertRaises(ValueError):
            labels_for(dict(regions=original, region_shape=[25,100]), frame)

    def test_train_reload_regions(self):
        try:
            import tensorflow
        except ImportError:
            self.skipTest("TensorFlow required for training")
        from flake_searcher.pipeline import AutoScanPipeline
        self.open()
        self.click(20,20,GOOD)
        self.click(60,50,GOOD)
        self.click(120,25,EXCLUDED)
        self.click(150,75,NEGATIVE)
        with patch("flake_searcher.review_dialog.library_root", return_value=self.root), \
                patch("flake_searcher.review_dialog.QMessageBox.warning") as warn:
            self.d.train_button.click()
            warn.assert_not_called()
        self.assertEqual(self.d.saved_model.suffix, ".h5")
        self.assertIsNone(self.d.selected_model)
        model = AutoScanPipeline()
        model.load_model_from_path(self.d.saved_model)
        self.assertEqual(model._model.input_shape, (None, 6))
