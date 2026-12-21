"""Read one trusted review, hold out whole photos, and print aggregate results only."""
import argparse
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flake_searcher.local_detector import largest_region
from flake_searcher.pipeline import AutoScanPipeline
from flake_searcher.training.review import fit, positives, read_record, sample, save_model
from flake_searcher.training.suggestions import suggest_background

# Only the upstream hBN weights at 59edf8e. Do not deserialize third-party model JSON.
HBN_SHA256 = "0a5769d8d2de5f1a651394ea49b8f7656ec4ae698693527812f2b163ba79c74a"


def hbn_classifier(weights):
    from tensorflow import keras
    import h5py

    raw = weights.read_bytes()
    if hashlib.sha256(raw).hexdigest() != HBN_SHA256:
        raise ValueError("Expected the reference Flinder hBN weights. See docs/DETECTORS.md.")
    layers = keras.layers
    net = keras.Sequential([keras.Input((100, 100, 3)), layers.Rescaling(1/255)])
    for channels, size in ((64, 7), (32, 3), (64, 3)):
        net.add(layers.Conv2D(channels, size, padding="same", activation="relu"))
        net.add(layers.MaxPooling2D())
    net.add(layers.Flatten())
    net.add(layers.Dense(128, activation="relu"))
    net.add(layers.Dense(2))
    with h5py.File(io.BytesIO(raw), "r") as f:
        net.set_weights([f[f"{name}/{name}/{part}:0"][()]
                         for name in ("conv2d", "conv2d_1", "conv2d_2", "dense", "dense_1")
                         for part in ("kernel", "bias")])
    return net


def screen(mask, image, network):
    """Experimental transfer test on our proposals, not a replication of upstream hunting."""
    import tensorflow as tf

    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    accepted = np.zeros(n, np.uint8)
    for i, (x, y, w, h, _) in enumerate(stats[1:], 1):
        crop = image[max(0, 5*y-100):5*(y+h)+100, max(0, 5*x-100):5*(x+w)+100]
        patch = cv2.resize(crop, (100, 100), interpolation=cv2.INTER_NEAREST_EXACT)
        logits = network(patch[None, :, :, ::-1], training=False)
        accepted[i] = float(tf.nn.softmax(logits)[0, 1]) > .5
    return accepted[labels]


def measure(mask, row, shape, neural):
    largest, _ = largest_region(mask)
    hits = dominant = 0
    for p in positives(row):
        x, y = p["xy"]
        if not (0 <= x < shape[1] and 0 <= y < shape[0]):
            raise ValueError("Target outside photo")
        index = tuple(min(size-1, int(v*size/d) if neural else v//5)
                      for v, size, d in zip((y, x), mask.shape, shape))
        hits += int(mask[index] != 0)
        dominant += int(largest is not None and largest[index] != 0)
    return dict(points=len(positives(row)), hits=hits, largest=dominant,
                regions=cv2.connectedComponents(mask)[0]-1, fraction=float(mask.mean()))


def compare(project, repeats, neural, proxy, weights):
    rows = project["images"]
    if len({r["sha256"] for r in rows if positives(r)}) < 2:
        raise ValueError("Confirm at least two distinct photos.")
    if proxy and not neural:
        raise ValueError("Background proxies apply only to --neural.")
    network = hbn_classifier(weights) if weights else None
    modes = ["rgb", "contrast", "contour"]
    if neural:
        from flake_searcher.training.review_network import train_review
        from tensorflow import keras
        modes.append("neural")
    if network:
        modes.append("contour+reference")
    results = {m: [] for m in modes}
    sizes = set()
    proxy_count = 0
    seen = set()
    for row in rows:
        if not positives(row) or row["sha256"] in seen:
            continue
        seen.add(row["sha256"])
        image = read_record(project, row)
        sizes.add(image.shape[:2])
        train = dict(project, images=[r for r in rows if r["sha256"] != row["sha256"]])
        for mode in modes:
            with TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
                pipe = AutoScanPipeline()
                if mode == "neural":
                    keras.backend.clear_session()
                    keras.utils.set_random_seed(42)
                    examples = []
                    for r in train["images"]:
                        if proxy and positives(r) and not r["rejected"]:
                            frame = read_record(train, r)
                            xy = suggest_background(frame, r)
                            if xy:
                                r = dict(r, rejected=[dict(xy=xy, rgb=sample(frame, xy))])
                                proxy_count += 1
                        examples.append(r)
                    start = perf_counter()
                    path = train_review(dict(train, images=examples), tmp, lambda *_: None)
                else:
                    start = perf_counter()
                    path = save_model(tmp, train, fit(train, mode.split("+")[0]))
                pipe.load_model_from_path(path)
                fit_seconds = perf_counter()-start
                times = []
                for i in range(repeats+1):
                    start = perf_counter()
                    mask = pipe.test(image, ratio=5, batch_size=23000, radius=2)[0]
                    if mode == "contour+reference":
                        mask = screen(mask, image, network)
                    if i:
                        times.append(perf_counter()-start)
                results[mode].append(dict(times=times, train=fit_seconds,
                                          **measure(mask, row, image.shape, mode=="neural")))
        print("Held out", len(seen), "photos", file=sys.stderr, flush=True)
    summary = dict(photos=len(seen), sizes=sorted(sizes), repeats=repeats,
                   proxy_training_points_across_folds=proxy_count, methods={})
    for mode, values in results.items():
        times = [t for v in values for t in v["times"]]
        summary["methods"][mode] = dict(
            **{k: sum(v[k] for v in values) for k in ("points", "hits", "largest", "regions")},
            mean_grid_percent=round(float(np.mean([v["fraction"] for v in values]))*100, 4),
            median_train_reload_ms=round(float(np.median([v["train"] for v in values]))*1000, 2),
            median_ms=round(float(np.median(times))*1000, 1),
            p90_ms=round(float(np.percentile(times, 90))*1000, 1))
    return summary


def time_models(project, paths, repeats):
    """Inference time only. The photos may have been used to train these models."""
    if len(paths) > 2:
        raise ValueError("Choose one or two trusted detectors.")
    pipe = AutoScanPipeline()
    samples = {"native": [], "overlay": []}
    with contextlib.redirect_stdout(io.StringIO()):
        for i, path in enumerate(paths):
            pipe.load_model_from_path(path, second=bool(i))
        for row in project["images"]:
            if not positives(row):
                continue
            image = read_record(project, row)
            # Downsample for throughput only. Resolution/scale changes invalidate calibration.
            reduced = cv2.resize(image, (591, 581), interpolation=cv2.INTER_AREA)
            for label, frame in (("native", image), ("overlay", reduced)):
                for i in range(repeats+1):
                    start = perf_counter()
                    pipe.test(frame, ratio=5, batch_size=23000, radius=2)
                    if i:
                        samples[label].append((perf_counter()-start)*1000)
    if not samples["native"]:
        raise ValueError("Confirm a photo first.")
    return {k: dict(calls=len(v), median_ms=round(float(np.median(v)), 2),
                    p90_ms=round(float(np.percentile(v, 90)), 2)) for k, v in samples.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--time-model", action="append", type=Path, help="Time one or two trusted files only")
    parser.add_argument("--neural", action="store_true")
    parser.add_argument("--proxy-background", action="store_true",
                        help="Exploratory only. Suggest missing neural negatives in memory.")
    parser.add_argument("--flinder-hbn", type=Path, help="Optional exact reference hBN weights")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("Choose at least one measured repeat.")
    project = json.loads(args.review.read_text(encoding="utf-8"))
    if args.time_model:
        if args.neural or args.proxy_background or args.flinder_hbn:
            parser.error("Run the timing-only comparison separately.")
        result = time_models(project, args.time_model, args.repeats)
    else:
        result = compare(project, args.repeats, args.neural, args.proxy_background, args.flinder_hbn)
    print(json.dumps(result, indent=2))
