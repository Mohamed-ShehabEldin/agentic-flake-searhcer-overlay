import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox

from flake_searcher.a_eye_tab import A_Eye_Tab
from flake_searcher.autoscan_tab import ScanWorker
from flake_searcher.local_detector import LocalDetector
from flake_searcher.main_window import MainWindow
from flake_searcher.library import catalog
from flake_searcher.pipeline import AutoScanPipeline
from flake_searcher.review_dialog import ReviewDialog, choose_photos
from flake_searcher.training.review import (
    NoTrainingPhotos, compare, fit, make_review, read_record, save_model, save_review, suggest_pending,
)


class LocalReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.photos = self.root / "photos"
        self.photos.mkdir()
        self.path = self.root / "test.review.json"
        self.frame = np.full((250, 400, 3), (65, 105, 220), np.uint8)
        self.frame[100:150, 165:235] = [110, 190, 140]
        for n in range(2):
            (self.photos / f"{n}.png").write_bytes(cv2.imencode(".png", self.frame + n)[1].tobytes())
        self.review = make_review(self.photos, "BN 5×")
        self.rows = self.review["images"]

    def confirm(self):
        for row in self.rows:
            row["decision"] = "yes"

    def test_photo_folder_diagnosis_is_specific_and_does_not_mix_objectives(self):
        (self.root / "sample.png.txt").write_text("placeholder")
        with self.assertRaises(NoTrainingPhotos) as error:
            make_review(self.root, "BN")
        self.assertIn(str(self.root.resolve()), str(error.exception))
        self.assertIn("1 subfolder", str(error.exception))
        self.assertIn(".txt", str(error.exception))
        with self.assertRaises(FileNotFoundError):
            make_review(self.root / "missing", "BN")
        (self.root / "broken.png").write_bytes(b"not a photo")
        with self.assertRaisesRegex(ValueError, "Could not decode"):
            make_review(self.root, "BN")

    def test_recover_by_picking_one_photo_without_rescanning(self):
        selected = self.photos / "BN_2-14.5.dielec.PNG"
        (self.photos / "0.png").rename(selected)
        (self.root / "another objective").mkdir()
        (self.root / "another objective" / "3-21.100.png").write_bytes(selected.read_bytes())

        def pick(box):
            next(b for b in box.buttons() if b.text().startswith("Choose photos")).click()

        with (patch.object(QFileDialog, "getExistingDirectory", return_value=str(self.root)),
              patch.object(QMessageBox, "exec_", pick),
              patch.object(QFileDialog, "getOpenFileNames", return_value=([str(selected)], ""))):
            files, explicit = choose_photos(None, False)
        self.assertEqual((files, explicit), ([selected], True))
        project = make_review(self.photos, "BN", files=files, selected_only=explicit)
        self.assertEqual([r["name"] for r in project["images"]], [selected.name])
        self.assertEqual(make_review(self.photos, "BN", project), project)
        self.assertEqual(len(make_review(self.photos, "BN")["images"]), 2)

    def test_retry_or_cancel_empty_folder(self):
        def retry(box):
            next(b for b in box.buttons() if b.text().startswith("Choose folder")).click()

        for choice in ("", str(self.photos)):
            with (patch.object(QFileDialog, "getExistingDirectory", side_effect=[str(self.root), choice]),
                  patch.object(QMessageBox, "exec_", retry)):
                files, explicit = choose_photos(None, False)
            self.assertFalse(explicit)
            self.assertEqual(len(files), 2 if choice else 0)

    def test_select_files_bypasses_folder_scan_for_both_training_methods(self):
        folder = self.root / "Agentic Flake Searcher" / "app" / "v0.5.0" / "flakes"
        folder.mkdir(parents=True)
        images = [folder / "Gr_1-7.100.png", folder / "BN_2-14.5.dielec.PNG"]
        for n, photo in enumerate(images):
            photo.write_bytes((self.photos / f"{n}.png").read_bytes())
        (folder / "unselected.png").write_bytes(b"broken")
        seen = []

        def inspect(dialog):
            seen.append((dialog.neural, [row["name"] for row in dialog.rows]))

        with (patch("flake_searcher.library.Path.home", return_value=self.root),
              patch("flake_searcher.review_dialog.review_photos", side_effect=AssertionError),
              patch("flake_searcher.training.review.review_photos", side_effect=AssertionError),
              patch.object(QFileDialog, "getOpenFileNames", side_effect=[
                  ([], ""), ([str(images[0])], ""), (list(map(str, images)), "")]),
              patch("flake_searcher.review_dialog.QInputDialog.getText", return_value=("test", True)) as name,
              patch.object(QMessageBox, "warning") as warning,
              patch.object(ReviewDialog, "exec_", inspect)):
            window = MainWindow()
            self.addCleanup(window.close)
            train = window.ai_tab
            train.new_review_btn.click()
            name.assert_not_called()
            train.new_review_btn.click()
            train.training_method.setCurrentIndex(1)
            train.new_review_btn.click()
            warning.assert_not_called()
            self.assertEqual(seen, [(False, [images[0].name]), (True, [p.name for p in images])])
            self.assertIn("2 photos in flakes", name.call_args.args[2])

    def test_file_selection_cannot_escape_folder_or_expand_after_relocation(self):
        photo = self.photos / "0.png"
        other = self.root / "other.png"
        other.write_bytes(photo.read_bytes())
        with self.assertRaisesRegex(ValueError, "one folder"):
            make_review(self.photos, "BN", files=[photo, other], selected_only=True)
        subset = make_review(self.photos, "BN", files=[photo], selected_only=True)
        moved = self.root / "new folder"
        self.photos.rename(moved)
        updated = make_review(moved, "BN", subset)
        self.assertEqual(updated["images"], subset["images"])
        (moved / photo.name).write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "Could not read .*0.png"):
            make_review(moved, "BN", subset)

    def test_beginner_workflow_uses_one_folder_and_only_activates_on_request(self):
        with (patch("flake_searcher.library.Path.home", return_value=self.root),
              patch("flake_searcher.review_dialog.QFileDialog.getExistingDirectory",
                    return_value=str(self.photos)) as folder,
              patch("flake_searcher.review_dialog.QInputDialog.getText",
                    return_value=("Few-layer graphene 5×", True))):
            library = self.root / "Agentic Flake Searcher"
            window = MainWindow()
            self.addCleanup(window.close)
            find, train = window.A_Eye_Tab, window.ai_tab
            window.tab_widget.setCurrentWidget(train)
            self.assertFalse(train.workspace_group.isVisibleTo(train))
            self.assertFalse(find.detector_settings_group.isVisibleTo(find))
            self.assertFalse(find.inspection_group.isEnabled())
            saved = []

            def run_review(dialog):
                dialog.decide("yes")
                dialog.train()
                saved.append(dialog.saved_model)
                self.assertIsNone(find.pipeline._model)
                dialog.use_button.click()

            with patch.object(ReviewDialog, "exec_", run_review):
                train.review(True)
            folder.assert_called_once()
            self.assertEqual(len(list(library.glob("*.review.json"))), 1)
            self.assertEqual(saved[0].parent, library / "models")
            self.assertEqual(find.pipeline.active_path, saved[0].resolve())
            self.assertIs(window.tab_widget.currentWidget(), find)
            self.assertTrue(find.inspection_group.isEnabled())
            self.assertIn("Few-layer graphene", find.models.currentText())
            self.assertIn(".flake.json", find.fixed_model_note.text())
            self.assertEqual(find.models.currentData(), str(saved[0].resolve()))
            self.assertIn("Personal library", find.fixed_model_note.text())
            window.expert.setChecked(True)
            train.training_method.setCurrentIndex(2)
            self.assertTrue(train.workspace_group.isVisibleTo(train))
            self.assertTrue(find.detector_settings_group.isVisibleTo(find))
            self.assertEqual(find.pipeline.active_path, saved[0].resolve())
            self.assertEqual(len(list(self.photos.iterdir())), 2)

    def test_versions_have_distinct_labels_and_exact_paths(self):
        self.confirm()
        paths = [save_model(self.root, self.review, fit(self.review)) for _ in range(2)]
        entries = list(catalog(paths))
        self.assertNotEqual(entries[0][0], entries[1][0])
        self.assertEqual([p for _, p in entries], paths)

    def test_review_is_read_only_on_sources_and_deduplicates(self):
        first = self.photos / "0.png"
        (self.photos / "copy.png").write_bytes(first.read_bytes())
        self.confirm()
        refreshed = make_review(self.photos, "BN 5×", self.review)
        self.assertEqual(refreshed["images"], self.rows)
        with self.assertRaises(ValueError):
            save_review(self.photos / "x.review.json", self.review)
        with self.assertRaises(ValueError):
            save_model(self.photos / "models", self.review, fit(self.review))
        first.write_bytes((self.photos / "1.png").read_bytes())
        with self.assertRaisesRegex(ValueError, "changed"):
            read_record(self.review, self.rows[0])
        with self.assertRaisesRegex(ValueError, "changed"):
            make_review(self.photos, "BN 5×", self.review)

    def test_only_explicit_decisions_train(self):
        self.rows[0]["decision"] = "unsure"
        with self.assertRaisesRegex(ValueError, "Confirm"):
            fit(self.review)
        self.rows[1]["decision"] = "yes"
        self.assertEqual(fit(self.review).data["examples"], 1)
        with self.assertRaisesRegex(ValueError, "two different"):
            compare(self.review)
        self.rows[0]["rejected"] = [{"rgb": self.rows[1]["rgb"]}]
        self.assertEqual(fit(self.review, "rgb").regions(self.frame, 5)[3], 0)

    def test_review_and_train_are_separate(self):
        save_review(self.path, self.review)
        dlg = ReviewDialog(self.path, self.review, expert=True)
        self.addCleanup(dlg.close)
        dlg.select([205, 121])
        dlg.decide("yes")
        self.assertEqual(dlg.index, 1)
        self.assertEqual(json.loads(self.path.read_text())["images"][0]["xy"], [205, 121])
        dlg.select([15, 25])
        dlg.decide("no")
        dlg.select([195, 130])
        dlg.decide("yes")
        self.assertEqual(len(self.rows[1]["rejected"]), 1)
        dlg.select([10, 15])
        dlg.decide("no")
        self.assertEqual(self.rows[1]["decision"], "yes")
        self.assertEqual(self.rows[1]["xy"], [195, 130])
        self.assertFalse((self.root / "models").exists())
        for _ in range(2):
            QTimer.singleShot(0, lambda: self.app.activeModalWidget().accept())
            dlg.train()
        versions = list((self.root / "models").glob("*.flake.json"))
        self.assertEqual(len(versions), 2)
        self.assertEqual(LocalDetector.load(versions[0]).data["examples"], 2)
        dlg.clear_labels()
        self.assertEqual(self.rows[1]["decision"], "pending")

    def test_both_methods_and_holdout(self):
        self.confirm()
        self.assertEqual(self.rows[0]["rgb"], [140, 190, 110])
        for row in compare(self.review):
            for method in ("rgb", "contrast"):
                self.assertTrue(row[method]["largest_hit"])
                self.assertEqual(row[method]["regions"], 1)
        _, _, stats = fit(self.review).test(self.frame+15, 5, 2)
        self.assertEqual(stats["largest_bbox"], [165, 100, 70, 50])

    def test_model_suggestions_use_full_field_and_keep_decisions(self):
        self.rows[0]["decision"] = "yes"
        model = fit(self.review)
        off_center = np.roll(self.frame, -140, axis=1)
        (self.photos / "2.png").write_bytes(cv2.imencode(".png", off_center)[1].tobytes())
        updated = make_review(self.photos, "BN 5×", self.review)
        updated["images"][1]["decision"] = "unsure"
        new, found = suggest_pending(updated, model, lambda *args: None)
        self.assertEqual(found, 1)
        self.assertEqual(new["images"][:2], updated["images"][:2])
        last = new["images"][-1]
        self.assertEqual(last["decision"], "pending")
        self.assertLess(last["xy"][0], 100)
        self.assertEqual(last["rgb"], [140, 190, 110])

    def test_size_filter_needs_calibration_and_checks_both_axes(self):
        self.confirm()
        with self.assertRaisesRegex(ValueError, "pixel"):
            fit(self.review, min_width_um=2)
        for width, height, expected in ((7, 5, 1), (7.1, 5, 0), (7, 5.1, 0)):
            model = fit(self.review, "rgb", .1, width, height)
            self.assertEqual(model.regions(self.frame, 5)[3], expected)

    def test_a_eye_failed_selection_keeps_loaded_version(self):
        self.confirm()
        model = save_model(self.root, self.review, fit(self.review))
        save_review(self.path, self.review)
        tab = A_Eye_Tab(None)
        self.addCleanup(tab.close)
        with patch("flake_searcher.a_eye_tab.QFileDialog.getOpenFileName",
                   side_effect=[(str(model), ""), (str(self.path), "")]):
            tab.load_model()
            selected = tab.pipeline._model
            self.assertIsInstance(selected, LocalDetector)
            tab.load_model()
            self.assertIs(tab.pipeline._model, selected)
            self.assertEqual(tab.chose_model_lineEdit.text(), str(model))
            self.assertIn("unchanged", tab.info.text())

    def test_in_progress_scan_never_follows_model_changes(self):
        self.confirm()
        first = save_model(self.root, self.review, fit(self.review))
        pipeline = AutoScanPipeline()
        pipeline.load_model_from_path(first)
        worker = ScanWorker(None, None, pipeline, "x", 1, 1, 1, 1, 1, 1, True, "", 5, 100, 2, False, None)
        second = save_model(self.root, self.review, fit(self.review, "rgb", 1, 500, 500))
        self.assertEqual(pipeline.active_path, first.resolve())
        pipeline.load_model_from_path(second)
        self.assertEqual(worker.pipeline.active_path, first.resolve())
        self.assertEqual(worker.pipeline.test(self.frame, ratio=5)[2]["regions"], 1)
        self.assertEqual(pipeline.test(self.photos / "0.png", ratio=5)[2]["regions"], 0)

    def test_manual_training_preserves_legacy_and_previous_versions(self):
        import sys
        from types import SimpleNamespace

        pipeline = AutoScanPipeline(self.root)
        legacy = pipeline.model_path
        legacy.write_bytes(b"original")
        pipeline.final_json.write_text("[]")
        def train(data, output_path, **kwargs):
            output_path.write_bytes(b"trained")
        with patch.dict(sys.modules, {"flake_searcher.training.model": SimpleNamespace(train=train)}):
            pipeline.train()
            first = pipeline.model_path
            pipeline.train()
        self.assertNotEqual(first, pipeline.model_path)
        self.assertEqual(legacy.read_bytes(), b"original")
        self.assertTrue(first.exists())
        self.assertIsNone(pipeline._model)

    def test_invalid_models_are_rejected(self):
        self.confirm()
        data = fit(self.review).data
        for bad in (dict(mode="bad"), dict(include=[]), dict(include=[[0, 0, 0, 999]]),
                    dict(min_height_um=float("nan"))):
            with self.assertRaises(ValueError):
                LocalDetector(dict(data, **bad))
