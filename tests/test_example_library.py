import hashlib
import io
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from PyQt5.QtWidgets import QApplication

from flake_searcher import example_photos as photos
from flake_searcher.library import EXAMPLES, METHODS, catalog, model_files, example_path, starter_path
from flake_searcher.pipeline import AutoScanPipeline


def digest(data):
    return dict(size=len(data), sha256=hashlib.sha256(data).hexdigest())


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Lab PC" / "flakes"
        self.manifest = Path(tmp.name) / "manifest.json"
        self.packs = []
        self.sources = {}
        for mag in ("5x", "100x"):
            name = "flakes-bn-thin-" + mag + ".zip"
            path = f"bn/thin/{mag}/123.jpg"
            data = mag.encode()
            buf = io.BytesIO()
            with ZipFile(buf, "w") as archive:
                archive.writestr(path, data)
            self.sources[name] = buf.getvalue()
            self.packs.append(dict(name=name, files=[dict(path=path, **digest(data))], **digest(buf.getvalue())))
        self.calls = []

    def fetch(self, url, **kwargs):
        name = url.split("/")[-1]
        self.calls.append(name)
        return io.BytesIO(self.sources[name])

    def run_install(self, **kwargs):
        self.manifest.write_text(json.dumps(dict(tag="v0.5.5", packs=self.packs)))
        return photos.install(root=self.root, manifest=self.manifest, opener=self.fetch, **kwargs)

    def test_resume_offline_and_preserve_custom_files(self):
        first, second = self.packs
        self.run_install(only=first["name"])
        self.assertEqual(self.calls, [first["name"]])
        self.run_install()
        self.run_install()
        self.assertEqual(self.calls, [first["name"], second["name"]])
        path = self.root / first["files"][0]["path"]
        path.write_bytes(b"my data")
        with self.assertRaisesRegex(ValueError, "Kept your"):
            self.run_install()
        self.assertEqual(path.read_bytes(), b"my data")

    def test_bad_download_or_changed_contents(self):
        pack = self.packs[0]
        data = self.sources[pack["name"]]
        self.sources[pack["name"]] = data[:-1]
        with self.assertRaisesRegex(ValueError, "Checksum"):
            self.run_install()
        self.sources[pack["name"]] = data
        pack["files"][0]["sha256"] = "0"*64
        with self.assertRaisesRegex(ValueError, "Checksum"):
            self.run_install()
        self.assertFalse(list(self.root.rglob("*.jpg")))

    def test_unsafe_path(self):
        self.packs[0]["files"][0]["path"] = "../123.jpg"
        with self.assertRaises(ValueError):
            self.run_install()
        self.assertFalse(self.calls)

    def test_interruption_does_not_leave_partial_photo(self):
        def cancel(done, total):
            if done:
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.run_install(progress=cancel)
        self.assertFalse(list(self.root.rglob("*.jpg")))
        self.run_install()
        self.assertEqual(len(list(self.root.rglob("*.jpg"))), 2)


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Standalone Windows runs have no other test holding Qt alive through cleanup.
        cls.app = QApplication.instance() or QApplication([])

    def test_complete_matrix_and_inference(self):
        data = json.loads(photos.MANIFEST.read_text())
        self.assertEqual(len(data["packs"]), 8)
        paths = {file["path"] for pack in data["packs"] for file in pack["files"]}
        self.assertEqual(len(paths), 112)
        groups = {"-".join(Path(path).parent.parts) for path in paths}
        self.assertEqual(len(groups), 8)
        expected = {example_path(group, method) for group in groups for method in METHODS.values()}
        self.assertEqual(len(expected), 56)
        expected.update(starter_path(key) for key in groups)
        manifest = json.loads((EXAMPLES.parents[1] / "assets/manifest.json").read_text())
        expected.update(EXAMPLES / name for name in manifest["detector_models"])
        models = [p for p in model_files() if p.parent == EXAMPLES]
        self.assertEqual(len(models), 70)
        self.assertEqual(set(models), expected)
        self.assertEqual(len(dict(catalog(models))), 70)
        for path in models:
            self.assertTrue(any(marker in path.name for marker in ("-Colour-", "-NN", "-CNN")))
        frame = np.full((160, 195, 3), (100, 120, 203), np.uint8)
        frame[45:105, 71:152] = (111, 106, 164)
        for model in models:
            with self.subTest(model=model.name):
                pipe = AutoScanPipeline()
                pipe.load_model_from_path(model)
                mask, disp, stats = pipe.test(frame, ratio=5)
                self.assertEqual(disp.shape, frame.shape)
                self.assertTrue(np.isfinite(mask).all())

    def test_folder_follows_successful_load_and_reports_actual_type(self):
        from flake_searcher.a_eye_tab import A_Eye_Tab
        tab = A_Eye_Tab(None)
        self.addCleanup(tab.close)
        self.assertEqual(tab.models.count(), 71)
        self.assertIsNone(tab.pipeline.active_path)
        self.assertFalse(hasattr(tab, "collection"))
        cnn = example_path("gr-monolayer-5x", "Contours-CNN")
        tab.models.activated.emit(tab.models.findData(str(cnn)))
        self.assertIn("CNN", tab.fixed_model_note.text())
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            network = root / "gra.h5"
            colour = root / "grb.flake.json"
            shutil.copy(example_path("gr-monolayer-5x", "NN-region"), network)
            shutil.copy(example_path("gr-monolayer-5x", "Colour-RGB"), colour)
            (root / "ignore.review.json").write_text("{}")
            with patch("flake_searcher.a_eye_tab.QFileDialog.getOpenFileName",
                       return_value=(str(network), "")) as picker:
                tab.chose_model_btn.click()
                self.assertEqual(picker.call_args.args[2], str(EXAMPLES))
            self.assertEqual(tab.models.count(), 3)
            self.assertEqual(tab.models.currentText(), "gra.h5")
            self.assertIn("Neural network", tab.fixed_model_note.text())
            self.assertNotIn("CNN", tab.fixed_model_note.text())
            tab.models.activated.emit(tab.models.findData(str(colour)))
            self.assertIn("RGB", tab.fixed_model_note.text())
            tab.select_model(root.parent / "does-not-exist.flake.json")
            self.assertEqual(tab.models.currentData(), str(colour))
            self.assertIn("RGB", tab.fixed_model_note.text())
            with patch("flake_searcher.a_eye_tab.QFileDialog.getOpenFileName", return_value=("", "")) as picker:
                tab.chose_model_btn.click()
                self.assertEqual(picker.call_args.args[2], str(root))
                self.assertEqual(tab.models.currentData(), str(colour))
            with patch("flake_searcher.a_eye_tab.QFileDialog.getOpenFileName",
                       return_value=(str(cnn), "")) as picker:
                tab.examples_btn.click()
                self.assertEqual(picker.call_args.args[2], str(EXAMPLES))
            self.assertEqual(tab.models.count(), 71)
            tab.select_model(network, second=True)
            self.assertEqual(tab.second_models.currentText(), "gra.h5")
            self.assertIn("Neural network", tab.second_note.text())
            self.assertIn("CNN", tab.fixed_model_note.text())
            self.assertEqual(tab.models.currentData(), str(cnn))
            self.assertGreaterEqual(tab.second_models.findData(str(colour)), 1)
            tab.second_models.activated.emit(0)
            self.assertIsNone(tab.pipeline.second_path)
            self.assertTrue(tab.second_note.isHidden())
            with patch("flake_searcher.example_photos.photo_root", return_value=root), \
                    patch("flake_searcher.a_eye_tab.QFileDialog.getOpenFileName", return_value=("", "")) as picker:
                expected = root / "gr/monolayer/5x"
                expected.mkdir(parents=True)
                tab.check_image()
                self.assertEqual(picker.call_args.args[2], str(expected))

    def test_cancel_examples(self):
        from flake_searcher.training_tab import TrainingAiTab
        tab = TrainingAiTab()
        self.addCleanup(tab.close)
        with patch("flake_searcher.review_dialog.QInputDialog.getItem", return_value=("", False)) as picker:
            tab.examples_btn.click()
            self.assertEqual(len(picker.call_args.args[3]), 8)

    def test_example_selection_uses_only_manifest_files(self):
        from flake_searcher.review_dialog import choose_examples
        with TemporaryDirectory() as tmp, patch.object(photos, "install", return_value=Path(tmp)) as download, \
                patch("flake_searcher.review_dialog.QInputDialog.getItem", return_value=("Graphene gate · 5×", True)):
            paths, label = choose_examples(None)
            self.assertEqual(label, "Graphene gate · 5×")
            self.assertEqual(download.call_args.kwargs["only"], "flakes-gr-good_for_gate-5x.zip")
            self.assertEqual(len(paths), 22)
            self.assertEqual({p.parent for p in paths}, {Path(tmp) / "gr/good_for_gate/5x"})
