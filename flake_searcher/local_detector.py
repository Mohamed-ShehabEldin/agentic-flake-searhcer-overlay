"""Offline colour prototypes for reviewed flake interiors. No executable model data."""

from dataclasses import dataclass
import json
import math
from pathlib import Path
import time

import cv2
import numpy as np
from .starter_features import REFERENCES, substrate_contrast


@dataclass(frozen=True)
class ViewSettings:
    """Session-only overrides for captured frames. Area is in screen pixels."""
    percent: int = 100
    background: tuple[int, int, int] | None = None
    min_area_px: int | None = None
    local: bool = False

    def __post_init__(self):
        if type(self.percent) is not int or not 5 <= self.percent <= 800:
            raise ValueError("Display zoom must be between 5% and 800%.")
        if self.min_area_px is not None and (
                type(self.min_area_px) is not int or not 0 <= self.min_area_px <= 1_000_000_000):
            raise ValueError("Invalid minimum screen area.")
        if type(self.local) is not bool or (self.local and self.background is not None):
            raise ValueError("Choose either local contrast or a fixed reference.")
        if self.background is not None and (
                not isinstance(self.background, tuple) or len(self.background) != 3 or
                any(type(v) is not int or not 0 <= v <= 255 for v in self.background)):
            raise ValueError("Invalid reference colour.")

    @property
    def scale(self):
        return self.percent / 100

    @property
    def label(self):
        area = "Model area" if self.min_area_px is None else (
            f"{self.min_area_px:,} px²" if self.min_area_px else "Area off")
        if self.percent != 100:
            area += f" · {self.percent}%"
        return area + (" · fixed RGB" if self.background else " · local" if self.local else "")

    def minimum(self, model_area):
        if self.min_area_px is not None:
            return self.min_area_px
        return model_area * self.percent**2 / 10000


def read_image(path):
    # imdecode also supports paths containing non-ASCII characters on Windows.
    raw = Path(path).read_bytes()
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Could not decode {path}")
    return image, raw


def reference_rgb(bgr):
    # Border strips are less likely to contain a deliberately centered flake.
    h, w = bgr.shape[:2]
    sample = bgr[::max(h // 200, 1), ::max(w // 200, 1)]
    rows, cols = sample.shape[:2]
    y, x = np.ogrid[:rows, :cols]
    edge = (y < rows * .15) | (y >= rows * .85) | (x < cols * .15) | (x >= cols * .85)
    return np.median(sample[edge], axis=0)[::-1].astype(int).tolist()


def version_name():
    from datetime import datetime, timezone
    from uuid import uuid4

    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]


def largest_region(mask):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if len(stats) == 1:
        return None, None
    index = 1 + stats[1:, 4].argmax()
    return (labels == index).astype(np.uint8), stats[index, :4].tolist()


class LocalDetector:
    def __init__(self, data):
        contours = ("contour", *REFERENCES)
        modes = {"flake-contour-v1": contours, "flake-cascade-v1": contours,
                 "flake-color-v1": ("rgb", "contrast"),
                 "flake-color-v2": ("local", "radial-gr", "radial-bn")}
        if not isinstance(data, dict) or data.get("format") not in modes:
            raise ValueError("Select a local .flake.json model, not a review file.")
        if data["mode"] not in modes[data["format"]]:
            raise ValueError("Unknown colour features")
        if not isinstance(data["target"], str) or not data["target"].strip():
            raise ValueError("Missing target name")
        for key in ("include", "exclude"):
            rows = data[key]
            if not isinstance(rows, list) or len(rows) > 4096 or (key == "include" and not rows):
                raise ValueError("Invalid sample count")
            for row in rows:
                if (not isinstance(row, list) or len(row) != 4
                        or any(type(v) is not int or abs(v) > 255 for v in row)
                        or not 1 <= row[3] <= 64):
                    raise ValueError("Invalid colour sample")
        for key in ("um_per_pixel", "min_width_um", "min_height_um"):
            value = data[key]
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1e6:
                raise ValueError("Invalid dimensions")
        if (data["min_width_um"] or data["min_height_um"]) and not data["um_per_pixel"]:
            raise ValueError("Set micrometres per pixel before filtering by size.")
        if data["mode"] in contours:
            for key, low, high in (("min_area_px", 1, 1e9), ("max_aspect", 1, 1000)):
                value = data.get(key)
                if type(value) not in (int, float) or not low <= value <= high:
                    raise ValueError("Invalid contour shape filter")
        self.data = data
        self.local_proposals = None
        self.verifier = None
        if data["format"] == "flake-cascade-v1":
            from .candidate_cnn import load_verifier
            self.verifier = load_verifier(data.get("weights"))

    @classmethod
    def load(cls, path):
        with Path(path).open("rb") as handle:
            raw = handle.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Local model is too large")
        detector = cls(json.loads(raw))
        # Only pair a bundled contour model with the matching local calibration.
        # A custom file with a similar name may have entirely different labels.
        if detector.data["mode"] == "contour":
            from .library import EXAMPLE_KEYS, starter_path
            key = EXAMPLE_KEYS.get(Path(path).resolve())
            if key and key.endswith("-5x") and detector.data["target"] == key:
                try:
                    with starter_path(key).open("rb") as source:
                        local = cls(json.loads(source.read(2_000_001)))
                    if local.data["mode"] == "local" and local.data["target"] == key:
                        detector.local_proposals = local
                except (OSError, ValueError, TypeError, KeyError):
                    # An unavailable optional calibration must not disable the original.
                    pass
        return detector

    def classify(self, rgb, bg):
        features = rgb.astype(np.int16, copy=False)
        if self.data["mode"] in ("contrast", "contour"):
            features = features - np.array(bg, dtype=np.int16)
        # Reuse one contiguous RGB buffer for all colour comparisons.
        features = np.ascontiguousarray(features)
        mask = np.zeros(features.shape[:2], np.uint8)
        for key, label in (("include", 1), ("exclude", 0)):
            value = np.full_like(mask, label)
            for r, g, b, t in self.data[key]:
                inside = cv2.inRange(features, (r-t, g-t, b-t), (r+t, g+t, b+t))
                cv2.copyTo(value, inside, mask)
        return mask

    def contour_mask(self, bgr, bg, view=ViewSettings()):
        # Segment before sampling so coarse grids do not change the shape tests.
        data = self.data
        if data["mode"] in REFERENCES:
            raw = self.classify(substrate_contrast(bgr, data["mode"]), None)
        elif view.local:
            if self.local_proposals is None:
                raise ValueError("Local contrast needs a matching local calibration.")
            from .starter_features import contrast_grid
            raw = self.local_proposals.classify(contrast_grid(bgr, 1, "local"), None)
        else:
            raw = self.classify(cv2.medianBlur(bgr, 3)[:, :, ::-1], bg)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        clean = cv2.morphologyEx(raw, cv2.MORPH_OPEN, kernel)
        clean = cv2.morphologyEx(clean, cv2.MORPH_CLOSE, kernel, iterations=2)
        mask = np.zeros_like(raw)
        contours, _ = cv2.findContours(clean, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        scale = data["um_per_pixel"] / view.scale
        minimum = view.minimum(data["min_area_px"])
        for contour in contours:
            if cv2.contourArea(contour) < minimum:
                continue
            _, (a, b), _ = cv2.minAreaRect(contour)
            if min(a, b) <= 0 or max(a, b) > data["max_aspect"] * min(a, b):
                continue
            _, _, w, h = cv2.boundingRect(contour)
            if w*scale >= data["min_width_um"] and h*scale >= data["min_height_um"]:
                cv2.drawContours(mask, [contour], -1, 1, cv2.FILLED)
        mask &= clean
        return mask, raw

    def contours(self, bgr, ratio, bg, view=ViewSettings()):
        mask, raw = self.contour_mask(bgr, bg, view)
        if self.verifier is not None:
            from .candidate_cnn import screen
            mask = screen(self.verifier, bgr, mask)
        grid = mask[ratio//2::ratio, ratio//2::ratio].copy()
        count = cv2.connectedComponents(grid)[0] - 1
        return grid, bg, int(raw[ratio//2::ratio, ratio//2::ratio].sum()), count

    def regions(self, bgr, ratio, view=ViewSettings()):
        if ratio < 1 or ratio > min(bgr.shape[:2]):
            raise ValueError("Grid ratio must fit the image")
        if self.data["mode"] in REFERENCES:
            return self.contours(bgr, ratio, REFERENCES[self.data["mode"]], view)
        bg = (list(view.background) if view.background and self.data["mode"] in ("contrast", "contour")
              else reference_rgb(bgr))
        if self.data["mode"] == "contour":
            return self.contours(bgr, ratio, bg, view)
        if self.data["format"] == "flake-color-v2":
            from .starter_features import contrast_grid
            grid = contrast_grid(bgr, ratio, self.data["mode"])
        else:
            grid = bgr[ratio//2::ratio, ratio//2::ratio, ::-1]
        raw = self.classify(grid, bg)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(raw, connectivity=8)
        eligible = np.zeros(count, np.uint8)
        scale = self.data["um_per_pixel"] * ratio / view.scale
        # Keep about the same minimum footprint as 40 samples at a 5 px stride.
        minimum = max(2 if view.min_area_px is None else 1,
                      math.ceil(view.minimum(1000) / ratio**2))
        eligible[1:] = ((stats[1:, 4] >= minimum)
                        & (stats[1:, 2] * scale >= self.data["min_width_um"])
                        & (stats[1:, 3] * scale >= self.data["min_height_um"]))
        return eligible[labels], bg, int(raw.sum()), int(eligible.sum())

    def test(self, image, ratio, radius, view=ViewSettings()):
        started = time.perf_counter()
        bgr = read_image(image)[0] if isinstance(image, (str, Path)) else image
        mask, bg, raw, count = self.regions(bgr, ratio, view)
        display = bgr.copy()
        markers = np.zeros(bgr.shape[:2], np.uint8)
        markers[ratio//2::ratio, ratio//2::ratio] = mask
        if radius:
            diameter = 2 * radius + 1
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (diameter, diameter))
            markers = cv2.dilate(markers, kernel)
        display[markers != 0] = (0, 255, 0)
        h, w = bgr.shape[:2]
        bbox = None
        if count:
            _, (x, y, width, height) = largest_region(mask)
            bbox = [x*ratio, y*ratio, min(width*ratio, w-x*ratio), min(height*ratio, h-y*ratio)]
            start = (x*ratio, y*ratio)
            end = (start[0]+bbox[2]-1, start[1]+bbox[3]-1)
            cv2.rectangle(display, start, end, (255, 255, 255), max(2, w//500))
        return mask, display, dict(h=h, w=w, rows=mask.shape[0], cols=mask.shape[1],
                                   bg=bg, raw=raw, filtered=int(mask.sum()), regions=count,
                                   largest_bbox=bbox, elapsed=time.perf_counter()-started)
