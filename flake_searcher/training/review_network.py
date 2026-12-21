"""Train the original six-input classifier using reviewed positive and negative patches."""

from pathlib import Path
import tempfile

import cv2
import numpy as np

from ..detector import compute_background_color
from ..local_detector import version_name
from .review import check_destination, read_record, short_name


def training_examples(project, progress):
    samples = {0: [], 1: []}
    rows = [r for r in project["images"] if r["decision"] == "yes" or r["rejected"]]
    for i, row in enumerate(rows):
        progress(i, len(rows) + 1)
        frame = read_record(project, row)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        # Match the exact per-channel mode used by test_grid_batched.
        bg = compute_background_color(rgb)
        points = [(0, p["xy"]) for p in row["rejected"]]
        if row["decision"] == "yes":
            points.append((1, row["xy"]))
        for label, (x, y) in points:
            if not (0 <= x < rgb.shape[1] and 0 <= y < rgb.shape[0]):
                raise ValueError("A labelled point lies outside its photo.")
            patch = rgb[max(0, y-2):y+3, max(0, x-2):x+3].reshape(-1, 3)
            # Avoid assigning the same label across a sharp colour boundary.
            keep = np.max(np.abs(patch.astype(int) - rgb[y, x]), axis=1) <= 5
            samples[label].extend(bg + pixel for pixel in patch[keep].tolist())
    if not samples[0] or not samples[1]:
        raise ValueError("Confirm a flake and a non-target patch before training.")
    return tuple(np.asarray(samples[k], dtype=np.float32) / 255 for k in (0, 1))


def train_review(project, directory, progress):
    directory = Path(directory)
    check_destination(directory, project["source"])
    negative, positive = training_examples(project, progress)
    from .model import build_classifier, keras

    # Keep the serialized input compatible with old detectors. Centre and
    # scale features inside the model so faint contrasts are not lost.
    features = np.concatenate((negative, positive))
    scale = np.maximum(features.std(axis=0), 4/255)
    normalize = keras.layers.Normalization(mean=features.mean(axis=0).tolist(),
                                            variance=(scale**2).tolist())
    model = build_classifier([normalize])
    rng = np.random.default_rng(42)
    # Balance both classes even if a review contains many more rejections.
    steps = max(100, 5 * ((max(len(negative), len(positive)) + 31) // 32))
    labels = np.repeat([0, 1], 32)
    for i in range(steps):
        progress(i, steps + 1)
        batch = np.concatenate([group[rng.integers(len(group), size=32)]
                                for group in (negative, positive)])
        model.train_on_batch(batch, labels)
    progress(steps, steps + 1)
    name = short_name(project["target"].replace("×", "x"))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}-{version_name()}.h5"
    # Verify HDF5 round-trip before exposing a new version to Find.
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        candidate = Path(tmp) / "model.h5"
        model.save(str(candidate), include_optimizer=False)
        loaded = keras.models.load_model(str(candidate), compile=False)
        probe = np.stack([negative[0], positive[0]])
        scores = loaded(probe, training=False).numpy()
        if scores.shape != (2, 3) or not np.isfinite(scores).all() or not np.allclose(
                scores, model(probe, training=False).numpy(), atol=1e-5):
            raise ValueError("The saved detector failed verification. No new model was added.")
        candidate.rename(path)
    return path
