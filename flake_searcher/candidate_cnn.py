"""Two-stage detection. Propose contours, then classify local RGB crops."""
from dataclasses import dataclass
import json
from pathlib import Path
from threading import Lock

import cv2
import numpy as np

from .local_detector import LocalDetector, reference_rgb, version_name
from .training.review import check_destination, fit, positives, read_record, short_name

SIDE = 64
FILTERS = (8, 16, 24)
HIDDEN = 16


def network():
    # Only this fixed architecture runs. The portable file contains numbers.
    from tensorflow import keras
    layers = keras.layers
    net = keras.Sequential([keras.Input((SIDE, SIDE, 3))])
    for channels in FILTERS:
        net.add(layers.Conv2D(channels, 3, padding="same", activation="relu"))
        net.add(layers.MaxPooling2D())
    net.add(layers.Flatten())
    net.add(layers.Dense(HIDDEN, activation="relu"))
    net.add(layers.Dense(1, activation="sigmoid"))
    return net


def weight_shapes():
    """The fixed flake-cascade-v1 schema, without importing TensorFlow on the UI thread."""
    side, inputs = SIDE, 3
    for outputs in FILTERS:
        yield (3, 3, inputs, outputs)
        yield (outputs,)
        inputs, side = outputs, side // 2
    yield (side * side * inputs, HIDDEN)
    yield (HIDDEN,)
    yield (HIDDEN, 1)
    yield (1,)


class Verifier:
    """Pinned Find and Scan snapshots can initialize the same weights concurrently."""
    def __init__(self, arrays):
        self._arrays = arrays
        self._lock = Lock()
        self._net = None

    def prepare(self):
        with self._lock:
            if self._net is None:
                net = network()
                net.set_weights(self._arrays)
                self._net = net
                self._arrays = None
            return self._net

    def __call__(self, *args, **kwargs):
        return self.prepare()(*args, **kwargs)


def load_verifier(weights):
    shapes = tuple(weight_shapes())
    if not isinstance(weights, list) or len(weights) != len(shapes):
        raise ValueError("Missing or incompatible candidate CNN weights.")
    arrays = []
    for part, shape in zip(weights, shapes):
        if not isinstance(part, list) or len(part) != np.prod(shape):
            raise ValueError("Wrong candidate CNN weight count.")
        values = np.asarray(part)
        if (values.ndim != 1 or values.dtype.kind not in "fiu" or
                not np.isfinite(values).all() or np.max(np.abs(values)) > 1e4):
            raise ValueError("Invalid candidate CNN weights.")
        arrays.append(values.astype(np.float32).reshape(shape))
    return Verifier(arrays)


def components(mask):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    return labels, [tuple(map(int, box[:4])) for box in stats[1:]]


def context(frame, box):
    x, y, w, h = box
    px = py = max(12, int(.25 * max(w, h)))
    x0, y0 = max(0, x-px), max(0, y-py)
    return frame[y0:y+h+py, x0:x+w+px], (x-x0, y-y0, w, h)


def crop(frame, box):
    # Preserve aspect ratio and use identical context during training and scans.
    patch, _ = context(frame, box)
    h, w = patch.shape[:2]
    scale = SIDE/max(h, w)
    small = cv2.resize(patch, (max(1, round(w*scale)), max(1, round(h*scale))),
                       interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    dy, dx = SIDE-small.shape[0], SIDE-small.shape[1]
    return cv2.copyMakeBorder(small, dy//2, dy-dy//2, dx//2, dx-dx//2, cv2.BORDER_REPLICATE)[:, :, ::-1]


def features(images):
    # Enhance faint local contrast while retaining absolute colour information.
    rgb = np.asarray(images, dtype=np.float32) / 255.
    return rgb + 3 * (rgb - rgb.mean(axis=(1, 2), keepdims=True))


def scores(net, images):
    result = net(features(images), training=False).numpy().reshape(-1)
    if len(result) != len(images) or not np.all(np.isfinite(result)):
        raise ValueError("Invalid CNN scores. No results were accepted.")
    return result


def screen(net, frame, mask):
    if isinstance(net, Verifier):
        net = net.prepare()  # A blank Find check must also exercise initialization.
    labels, boxes = components(mask)
    keep = np.zeros(len(boxes)+1, np.uint8)
    for start in range(0, len(boxes), 64):
        batch = [crop(frame, box) for box in boxes[start:start+64]]
        keep[start+1:start+1+len(batch)] = scores(net, batch) >= .5
    return keep[labels]


@dataclass(frozen=True)
class Candidate:
    photo: int
    box: tuple
    marked: bool = False

    @property
    def key(self):
        return ",".join(map(str, self.box))


def propose(project, progress, mode="auto"):
    # Colour rejections would remove hard negatives before the CNN sees them.
    seeds = [dict(row, rejected=[]) for row in project["images"]]
    detector = fit(dict(project, images=seeds), mode, progress=progress)
    candidates = []
    for index, row in enumerate(seeds):
        progress(index, len(seeds)+1)
        frame = read_record(project, row)
        mask, _ = detector.contour_mask(frame, reference_rgb(frame) if mode == "contour" else None)
        labels, boxes = components(mask)
        marked = {int(labels[y, x]) for x, y in (p["xy"] for p in positives(row))}
        candidates.extend(Candidate(index, box, k in marked) for k, box in enumerate(boxes, 1))
        del labels, mask, frame
    if not candidates:
        raise ValueError("No contours passed the colour and size filters. Try other interior points or a different objective.")
    # Bring the user's intended targets forward without assigning a class.
    candidates.sort(key=lambda item: not item.marked)
    return detector, candidates


def decision(project, item):
    return project["images"][item.photo].get("candidate_labels", {}).get(item.key)


def examples(project, candidates, progress):
    groups = ([], [])
    previous = None
    for i, item in enumerate(candidates):
        progress(i, len(candidates)+1)
        label = decision(project, item)
        if label not in ("keep", "reject"):
            continue
        if previous != item.photo:
            frame = read_record(project, project["images"][item.photo])
            previous = item.photo
        groups[int(label == "keep")].append(crop(frame, item.box))
    if not all(groups):
        raise ValueError("Keep at least one candidate and reject at least one. Skip uncertain examples.")
    return [np.asarray(g) for g in groups]


def train(project, detector, candidates, directory, progress):
    directory = Path(directory)
    check_destination(directory, project["source"])
    groups = examples(project, candidates, progress)
    net = network()
    net.compile(optimizer="adam", loss="binary_crossentropy")
    rng = np.random.default_rng(42)
    steps = min(800, max(80, max(map(len, groups))*3))
    for i in range(steps):
        progress(i, steps+1)
        batch = []
        for group in groups:
            for sample in group[rng.integers(len(group), size=8)]:
                patch = np.rot90(sample, int(rng.integers(4)))
                batch.append(patch if rng.integers(2) else patch[:, ::-1])
        net.train_on_batch(features(batch), np.repeat([0., 1.], 8).astype(np.float32)[:, None])
    progress(steps, steps+1)
    data = dict(detector.data, format="flake-cascade-v1",
                weights=[a.ravel().tolist() for a in net.get_weights()],
                kept=len(groups[1]), rejected=len(groups[0]))
    directory.mkdir(parents=True, exist_ok=True)
    name = short_name(project["target"].replace("×", "x"))
    ref = "" if data["mode"] == "contour" else "-" + data["mode"].removesuffix("-contour")
    path = directory / f"{name}-Contours-CNN{ref}-{version_name()}.flake.json"
    raw = json.dumps(data, allow_nan=False, separators=(",", ":")).encode()
    if len(raw) > 2_000_000:
        raise ValueError("Candidate model exceeds the portable model size limit.")
    loaded = LocalDetector(json.loads(raw))
    probe = [g[0] for g in groups]
    if not np.allclose(scores(net, probe), scores(loaded.verifier, probe), atol=1e-5):
        raise ValueError("The candidate model did not pass the reload check.")
    with path.open("xb") as f:
        f.write(raw)
    return path
