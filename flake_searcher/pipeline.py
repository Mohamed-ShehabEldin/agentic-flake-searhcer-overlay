"""Orchestration for data collection, training, and detector inference.

Heavy detector and training dependencies are imported only by the operation that
needs them. Opening the application therefore does not import TensorFlow,
PyTorch, scikit-learn, or SAM2.
"""

import json
from pathlib import Path

from .library import objective_from_name
from .ui_feedback import report


class AutoScanPipeline:
    def __init__(self, save_dir: str | None = None):
        from .local_detector import ViewSettings
        self.view = ViewSettings(min_area_px=0)
        self._model = None
        self.active_path = None
        self.clear_second()
        self.save_dir = None
        self.datapoints_dir = None
        self.true_json = None
        self.false_json = None
        self.labeled_true_json = None
        self.labeled_false_json = None
        self.final_json = None
        self.model_path = None

        if save_dir is not None:
            self.configure_workspace(save_dir)

    def configure_workspace(self, save_dir: str) -> None:
        self.save_dir = Path(save_dir).expanduser().resolve()
        self.datapoints_dir = self.save_dir / "datapoints"
        self.datapoints_dir.mkdir(parents=True, exist_ok=True)
        self.true_json = self.datapoints_dir / "true_data_points.json"
        self.false_json = self.datapoints_dir / "false_data_points.json"
        self.labeled_true_json = self.datapoints_dir / "labeled_true_data_points.json"
        self.labeled_false_json = self.datapoints_dir / "labeled_false_data_points.json"
        self.final_json = self.datapoints_dir / "final_data.json"
        self.model_path = self.save_dir / "model.h5"

    def _require_workspace(self) -> None:
        if self.save_dir is None:
            raise RuntimeError("Choose a training save directory first.")

    def collect_valid(self, folder: str):
        self._require_workspace()
        from .training.valid_collection import valid_flake_data

        report("[AutoScan] Collecting VALID datapoints …")
        valid_flake_data(folder=folder, save_dir=str(self.datapoints_dir))
        report(f"[AutoScan] Saved → {self.true_json}")

    def collect_invalid(
        self,
        folder: str,
        checkpoint=None,
        max_display_width=1024,
        grid_sample_size=128,
    ):
        self._require_workspace()
        from .training.invalid_collection import invalid_area_data

        report("[AutoScan] Collecting INVALID datapoints …")
        invalid_area_data(
            folder=folder,
            save_dir=str(self.datapoints_dir),
            checkpoint=checkpoint,
            max_display_width=max_display_width,
            grid_sample_size=grid_sample_size,
        )
        report(f"[AutoScan] Saved → {self.false_json}")

    def label(self):
        self._require_workspace()
        from .training.labeling import add_label_to_data, combine_and_shuffle

        report("[AutoScan] Labelling datapoints …")
        add_label_to_data(str(self.true_json), label=1, output_path=str(self.labeled_true_json))
        add_label_to_data(str(self.false_json), label=0, output_path=str(self.labeled_false_json))
        combine_and_shuffle(
            str(self.labeled_true_json),
            str(self.labeled_false_json),
            output_file=str(self.final_json),
        )
        report(f"[AutoScan] Saved → {self.final_json}")

    def train(self, epochs=100, batch_size=32, test_size=0.2, patience=10):
        self._require_workspace()
        if not self.final_json.exists():
            raise FileNotFoundError(f"Run label() first — {self.final_json} not found.")

        from .training.model import train as train_model
        from .local_detector import version_name

        with self.final_json.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        report("[AutoScan] Training model …")
        versions = self.save_dir / "models"
        versions.mkdir(exist_ok=True)
        new_path = versions / f"model-NN-{version_name()}.h5"
        train_model(
            data,
            epochs=epochs,
            batch_size=batch_size,
            test_size=test_size,
            patience=patience,
            output_path=new_path,
        )
        self.model_path = new_path
        report(f"[AutoScan] Model saved → {self.model_path}")

    def load_model(self):
        self._require_workspace()
        if not self.model_path.exists():
            raise FileNotFoundError(f"Model file not found: {self.model_path}")
        self.load_model_from_path(self.model_path)

    def clear_second(self):
        self.second_model = None
        self.second_path = None

    @staticmethod
    def _objective(model, path):
        from .local_detector import LocalDetector

        if isinstance(model, LocalDetector):
            if model.data.get("objective"):
                return str(model.data["objective"])
            name = model.data["target"]
        else:
            name = path.stem
        return objective_from_name(name)

    def load_model_from_path(self, path: str | Path, *, second=False):
        model_path = Path(path).expanduser().resolve()
        if second and self._model is None:
            raise ValueError("Choose the first model before adding another.")
        other, other_path = ((self._model, self.active_path) if second else
                             (self.second_model, self.second_path))
        if model_path == other_path:
            raise ValueError("Choose two different models.")
        if model_path.name.lower().endswith(".flake.json"):
            from .local_detector import LocalDetector

            model = LocalDetector.load(model_path)
        elif model_path.suffix.lower() == ".h5":
            import h5py
            import numpy as np

            # A weights-only file (e.g. Flinder) cannot be used by the grid detector.
            # This is a compatibility check. Only load models from trusted sources.
            with h5py.File(model_path, "r") as archive:
                if "model_config" not in archive.attrs:
                    raise ValueError("This .h5 contains weights only. Choose a complete Flake Searcher "
                                     "network or a .flake.json colour detector.")
            from tensorflow import keras

            model = keras.models.load_model(str(model_path), compile=False)
            if (model.input_shape != (None, 6) or model.output_shape != (None, 3)
                    or len(model.inputs) != 1 or len(model.outputs) != 1):
                raise ValueError("Expected six colour inputs and three class scores. "
                                 "Image classifiers require a different detector.")
            scores = np.asarray(model(np.full((2, 6), .5, np.float32), training=False))
            if scores.shape != (2, 3) or not np.isfinite(scores).all():
                raise ValueError("The network failed the two-point prediction check.")
        else:
            raise ValueError("Choose a .flake.json or .h5 model.")
        if other is not None:
            a = self._objective(model, model_path)
            b = self._objective(other, other_path)
            if a and b and a != b:
                raise ValueError("Use the same magnification for both models. Remove B to switch objectives.")
        if second:
            self.second_model, self.second_path = model, model_path
        else:
            self._model, self.active_path = model, model_path
        report(f"[AutoScan] Model loaded ← {model_path}")

    def test(self, image_path, ratio=14, batch_size=4096, radius=5, thickness=-1, *, live=False):
        """Run the loaded detector on a path or a BGR NumPy image."""
        if self._model is None:
            raise RuntimeError("Load a model first with load_model() or load_model_from_path().")

        from .neural_view import neural_grid
        from .local_detector import LocalDetector, ViewSettings

        # Folder tests also pass decoded arrays. Only capture callers opt in.
        view = self.view if live and not isinstance(image_path, (str, Path)) else ViewSettings()
        if self.second_model is not None:
            from .dual_detector import detect_pair

            return detect_pair(image_path, (self._model, self.second_model), ratio, batch_size, radius, view)

        if isinstance(self._model, LocalDetector):
            return self._model.test(image_path, ratio, radius, view)

        # Decode via pathlib for non-ASCII Windows paths. The historical
        # detector accepts an array, so its grid and weights stay unchanged.
        if isinstance(image_path, (str, Path)):
            from .local_detector import read_image

            image_path = read_image(image_path)[0]
        report("[AutoScan] Running inference ...")
        cls_mat, img_disp, stats = neural_grid(
            image_path,
            self._model,
            ratio=ratio,
            batch_size=batch_size,
            radius=radius,
            thickness=thickness,
            min_area_px=view.min_area_px,
        )
        report("[AutoScan] Finished inference.")
        return cls_mat, img_disp, stats
