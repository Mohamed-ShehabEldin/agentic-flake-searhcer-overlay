"""Run two fixed detectors on one frame and mark their union."""

from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from .neural_view import neural_grid
from .local_detector import LocalDetector, ViewSettings, read_image, reference_rgb


def detect_pair(image, models, ratio, batch_size, radius, view=ViewSettings()):
    started = perf_counter()
    frame = read_image(image)[0] if isinstance(image, (str, Path)) else image
    h, w = frame.shape[:2]
    if not 1 <= ratio <= min(h, w):
        raise ValueError("Grid ratio must fit the image")

    def mask_for(model):
        if isinstance(model, LocalDetector):
            return model.regions(frame, ratio, view)[0]
        mask, _, _stats = neural_grid(frame, model, ratio=ratio, batch_size=batch_size,
                                      radius=0, min_area_px=view.min_area_px)
        # Legacy sampling spreads floor(size / stride) cells across the frame.
        # Map each fixed-stride sample to the corresponding legacy cell.
        rows = np.arange(ratio // 2, h, ratio) * mask.shape[0] // h
        cols = np.arange(ratio // 2, w, ratio) * mask.shape[1] // w
        return mask[np.ix_(rows, cols)]

    a, b = map(mask_for, models)
    union = a | b
    codes = a + 2 * b
    markers = np.zeros((h, w), np.uint8)
    markers[ratio//2::ratio, ratio//2::ratio] = codes
    if radius:
        diameter = 2 * radius + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (diameter, diameter))
        markers = cv2.dilate(markers, kernel)
        # Preserve the actual sample at the centre of overlapping circles.
        centres = markers[ratio//2::ratio, ratio//2::ratio]
        np.copyto(centres, codes, where=codes != 0)
    display = frame.copy()
    for code, colour in enumerate(((0, 255, 0), (255, 0, 255), (0, 255, 255)), 1):
        display[markers == code] = colour

    counts = (int(a.sum()), int(b.sum()))
    matches = "".join(key for key, count in zip("AB", counts) if count)
    stats = dict(h=h, w=w, rows=union.shape[0], cols=union.shape[1],
                 filtered=int(union.sum()), per_model=counts, matches=matches,
                 overlap=int((a & b).sum()), elapsed=perf_counter()-started)
    if isinstance(image, (str, Path)):
        stats["bg"] = reference_rgb(frame)
    return union, display, stats
