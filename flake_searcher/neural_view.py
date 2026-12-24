"""Live area control with the legacy six-feature grid and nonzero-class convention."""
from time import perf_counter

import cv2
import numpy as np

from .detector import compute_background_color, test_grid_batched


def neural_grid(frame, model, *, ratio, batch_size, radius, min_area_px, thickness=-1):
    if min_area_px is None:
        return test_grid_batched(frame, model, ratio=ratio, batch_size=batch_size,
                                 radius=radius, thickness=thickness)
    start = perf_counter()
    h, w = frame.shape[:2]
    if not 1 <= ratio <= min(h, w):
        raise ValueError("Grid ratio must fit the image")
    rows, cols = h // ratio, w // ratio
    y = ((np.arange(rows) + .5) * (h / rows)).astype(int)
    x = ((np.arange(cols) + .5) * (w / cols)).astype(int)
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    bg = compute_background_color(rgb)
    features = np.empty((rows, cols, 6), np.float32)
    features[:, :, :3] = bg
    features[:, :, 3:] = rgb[np.ix_(y, x)]
    features /= 255
    scores = model.predict(features.reshape(-1, 6), batch_size=batch_size, verbose=0)
    classes = np.argmax(scores, axis=1).reshape(rows, cols)
    mask = (classes != 0).astype(np.uint8)
    if min_area_px:
        _, labels, areas, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        keep = areas[:, cv2.CC_STAT_AREA].astype(np.int64) * h * w >= min_area_px * rows * cols
        keep[0] = False
        mask = keep[labels].astype(np.uint8)
    stats = dict(h=h, w=w, rows=rows, cols=cols, bg=bg, raw=int((classes == 1).sum()),
                 filtered=int(mask.sum()), elapsed=perf_counter()-start)
    display = frame.copy()
    if thickness == -1:
        markers = np.zeros((h, w), np.uint8)
        markers[np.ix_(y, x)] = mask
        if radius:
            circle = np.zeros((2*radius+1, 2*radius+1), np.uint8)
            cv2.circle(circle, (radius, radius), radius, 1, -1)
            markers = cv2.dilate(markers, circle)
        display[markers != 0] = (0, 255, 0)
    else:
        for i, j in zip(*np.nonzero(mask)):
            cv2.circle(display, (int(x[j]), int(y[i])), radius, (0, 255, 0), thickness)
    return mask, display, stats
