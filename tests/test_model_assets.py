import hashlib
import json
import unittest

from flake_searcher.paths import ASSETS_ROOT, MODELS_ROOT


EXPECTED_MODELS = {
    "TIT_10x-NN.h5",
    "WSe2_EVE Microscope_10x_ALPHA-NN.h5",
    "WSe2_EVE Microscope_20x_ALPHA-NN.h5",
    "WSe2_EVE Microscope_50x - BETA_M1(90+)-NN.h5",
    "WSe2_EVE Microscope_50x - BETA_M2(95+)-NN.h5",
    "WSe2_EVE Microscope_50x_ALPHA-NN.h5",
}


class ModelAssetTests(unittest.TestCase):
    def test_expected_models_are_present(self):
        self.assertEqual({path.name for path in MODELS_ROOT.glob("*-NN.h5")}, EXPECTED_MODELS)

    def test_model_bytes_match_asset_manifest(self):
        manifest = json.loads((ASSETS_ROOT / "manifest.json").read_text(encoding="utf-8"))
        expected_hashes = manifest["detector_models"]
        self.assertEqual(set(expected_hashes), EXPECTED_MODELS)
        for filename, expected_hash in expected_hashes.items():
            with self.subTest(model=filename):
                actual_hash = hashlib.sha256((MODELS_ROOT / filename).read_bytes()).hexdigest()
                self.assertEqual(actual_hash, expected_hash)

    def test_all_models_load_without_compilation(self):
        try:
            from tensorflow import keras
        except ImportError:
            self.skipTest("TensorFlow is not installed in this test environment")

        for path in sorted(MODELS_ROOT.glob("*-NN.h5")):
            with self.subTest(model=path.name):
                from flake_searcher.pipeline import AutoScanPipeline
                pipe = AutoScanPipeline()
                pipe.load_model_from_path(path)
                self.assertIsNotNone(pipe._model)

    def test_incompatible_weights_and_image_network_keep_selected_models(self):
        try:
            import h5py
            from tensorflow import keras
        except ImportError:
            self.skipTest("TensorFlow required")
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from flake_searcher.pipeline import AutoScanPipeline

        pipe = AutoScanPipeline()
        pipe.load_model_from_path(MODELS_ROOT / "TIT_10x-NN.h5")
        before = pipe._model, pipe.active_path
        with TemporaryDirectory() as folder:
            path = Path(folder) / "weights.h5"
            with h5py.File(path, "w") as f:
                f.create_dataset("weights", data=[1., 2.])
            with self.assertRaisesRegex(ValueError, "weights only"):
                pipe.load_model_from_path(path)
            image = keras.Sequential([keras.Input((16, 16, 3)), keras.layers.Flatten(), keras.layers.Dense(2)])
            image.save(str(path))
            with self.assertRaisesRegex(ValueError, "six colour"):
                pipe.load_model_from_path(path, second=True)
        self.assertEqual(before, (pipe._model, pipe.active_path))
        self.assertIsNone(pipe.second_model)


if __name__ == "__main__":
    unittest.main()
