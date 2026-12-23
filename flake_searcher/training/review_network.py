"""Train the six-input classifier with reviewed regions or legacy patches."""

from pathlib import Path
import tempfile

import cv2
import numpy as np

from ..detector import compute_background_color
from ..local_detector import version_name
from .review import PATCH_RADIUS, patches_overlap, positives, check_destination, read_record, short_name
from .regions import FORMAT, GOOD, NEGATIVE, labels_for


def region_examples(rows, project, progress):
    # Bound memory even when a whole frame is marked as substrate. Every
    # selected pixel is eligible, with separate budgets per photo and class.
    rng = np.random.default_rng(42)
    limit = max(1, min(16384, 262144 // max(1, len(rows))))
    groups = ([], [])
    for i, row in enumerate(rows):
        progress(i, len(rows) + 1)
        frame = read_record(project, row)
        mask = labels_for(row, frame)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        bg = compute_background_color(rgb)
        for label, group in zip((NEGATIVE, GOOD), groups):
            indices = np.flatnonzero(mask == label)
            if not indices.size:
                continue
            if indices.size > limit:
                pinned = np.unique([y*mask.shape[1]+x for x,y,k in row.get("pins", []) if k == label]).astype(np.intp)
                if len(pinned) > limit:
                    raise ValueError(f"{row['name']} has more than {limit} hand-picked pixels in one class. "
                                     "Split the review or reduce the point count.")
                if pinned.size:
                    indices = np.setdiff1d(indices, pinned, assume_unique=True)
                rest = rng.choice(indices, size=limit-len(pinned), replace=False)
                indices = np.concatenate((pinned, rest))
            features = np.empty((len(indices), 6), np.float32)
            features[:, :3] = bg
            features[:, 3:] = rgb.reshape(-1, 3)[indices]
            group.append(features / 255)
    if not all(groups):
        raise ValueError("Mark at least one good flake and one non-target before training.")
    return tuple(np.concatenate(group) for group in groups)


def training_examples(project, progress):
    samples = {0: [], 1: []}
    rows = [r for r in project["images"] if r["decision"] == "yes" or r["rejected"]]
    if project["format"] == FORMAT:
        return region_examples(rows, project, progress)
    for i, row in enumerate(rows):
        progress(i, len(rows) + 1)
        frame = read_record(project, row)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        # Match the exact per-channel mode used by test_grid_batched.
        bg = compute_background_color(rgb)
        targets = [p["xy"] for p in positives(row)]
        points = [(0, p["xy"]) for p in row["rejected"]]
        points.extend((1, xy) for xy in targets)
        for label, (x, y) in points:
            if not (0 <= x < rgb.shape[1] and 0 <= y < rgb.shape[0]):
                raise ValueError("A labelled point lies outside its photo.")
            radius = PATCH_RADIUS
            x0, y0 = max(0, x-radius), max(0, y-radius)
            area = rgb[y0:y+radius+1, x0:x+radius+1]
            patch = area.reshape(-1, 3)
            # Avoid assigning the same label across a sharp colour boundary.
            keep = np.max(np.abs(patch.astype(int) - rgb[y, x]), axis=1) <= 5
            # Older reviews can have overlapping marks. Protect every target
            # patch without rewriting any saved points.
            if not label:
                for tx, ty in targets:
                    if patches_overlap((x, y), (tx, ty)):
                        keep.reshape(area.shape[:2])[max(0, ty-radius-y0):ty+radius+1-y0,
                                                     max(0, tx-radius-x0):tx+radius+1-x0] = False
            samples[label].extend(bg + pixel for pixel in patch[keep].tolist())
    if not samples[0] or not samples[1]:
        raise ValueError("Confirm a flake and a separate non-target patch away from all flake markers.")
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
    if project["format"] == FORMAT:
        steps = min(steps, 1200)
    labels = np.repeat([0, 1], 32)
    for i in range(steps):
        progress(i, steps + 1)
        batch = np.concatenate([group[rng.integers(len(group), size=32)]
                                for group in (negative, positive)])
        model.train_on_batch(batch, labels)
    progress(steps, steps + 1)
    name = short_name(project["target"].replace("×", "x"))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}-NN-{version_name()}.h5"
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
