"""Contrast estimators for the two objective settings in the starter collection."""

import cv2
import numpy as np


def radial_reference(small, channel):
    # Fit illumination falloff in rings around the optical centre. Prefer
    # substrate-like colours (higher G-B for graphene, higher R-B for BN).
    yy, xx = np.ogrid[-1:1:64j, -1:1:96j]
    radius2 = (xx**2 + .45*yy**2).astype(np.float32)
    signal = small[:, :, channel] - small[:, :, 0]
    points = []
    for low in np.arange(.08, 1.2, .12):
        band = (radius2 >= low) & (radius2 < low + .12)
        lo, hi = np.percentile(signal[band], [70, 96])
        selected = band & (signal >= lo) & (signal <= hi)
        if selected.any():
            points.append([np.median(radius2[selected]), *np.median(small[selected], axis=0)])
    if len(points) < 2:
        return np.broadcast_to(np.median(small, axis=(0, 1)), small.shape).copy()
    points = np.asarray(points)
    slope, intercept = np.polyfit(points[:, 0], points[:, 1:], 1).astype(np.float32)
    return radius2[..., None] * slope + intercept


def contrast_grid(bgr, ratio, mode):
    if ratio < 1 or ratio > min(bgr.shape[:2]):
        raise ValueError("Grid ratio must fit the image")
    # Average JPEG noise before sampling. Keep the same locations as v1.
    grid = cv2.blur(bgr, (5, 5))[ratio//2::ratio, ratio//2::ratio]
    h, w = grid.shape[:2]
    if mode == "local":
        small = cv2.resize(grid, (95, 65), interpolation=cv2.INTER_AREA)
        background = cv2.medianBlur(small, 13)
    else:
        small = cv2.resize(grid, (96, 64), interpolation=cv2.INTER_AREA)
        background = radial_reference(small.astype(np.float32), {"radial-gr": 1, "radial-bn": 2}[mode])
    reference = cv2.resize(background, (w, h)).round().astype(np.int16)
    return (grid.astype(np.int16) - reference)[:, :, ::-1]
