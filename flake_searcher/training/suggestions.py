"""Temporary, per-review guidance. Only explicit labels contribute."""

import cv2
import numpy as np

from .review import fit, positives
from ..starter_features import substrate_contrast


def examples(project):
    """Ignore indistinguishable positives without blocking further review."""
    rows = []
    for row in project["images"]:
        usable = [p for p in positives(row)
                  if max(abs(x-y) for x, y in zip(p["rgb"], row["bg"])) >= 4]
        if usable:
            rows.append(dict(row, rgb=usable[0]["rgb"], xy=usable[0]["xy"], additional=usable[1:]))
    return rows


def suggest_flake(project, row, image, *, auto_cache=None):
    """Return an interior point, or None if there is insufficient evidence."""
    if row["decision"] != "pending" or min(image.shape[:2]) < 5:
        return None
    confirmed = (examples(project) if auto_cache is None else
                 [r for r in project["images"] if positives(r)])
    if len({r["sha256"] for r in confirmed}) < 2:
        return None
    # Match signed contrast, so a modest change in lighting can move both
    # flake and substrate together. Explicitly rejected patches veto matches.
    rows = [dict(r, decision="no") for r in project["images"] if r["rejected"]]
    rows.extend(dict(r, rejected=[]) for r in confirmed)
    if auto_cache is None:
        detector = fit(dict(project, images=rows), mode="contrast")
    else:
        try:
            detector = fit(project, "auto", cache=auto_cache)
        except (OSError, ValueError):
            # Never block correcting an unusable review. Training verifies
            # the originals again and reports the specific problem.
            return None
    mask, bg, _, _ = detector.regions(image, 5)
    if not mask.any():
        return None
    # Rank colours inside coherent regions. A large distractor near the
    # original point should not win over a much closer colour elsewhere.
    y, x = np.nonzero(mask)
    if auto_cache is not None:
        pixels = substrate_contrast(image, detector.data["mode"])[5*y+2, 5*x+2]
    else:
        pixels = image[5*y+2, 5*x+2, ::-1].astype(np.int16) - np.array(bg, np.int16)
    match = np.ones(len(y), dtype=np.float32)
    for r, g, b, tolerance in detector.data["include"]:
        error = np.abs(pixels - np.array([r, g, b], np.int16)).max(axis=1)
        np.minimum(match, error / tolerance, out=match)
    depth = cv2.distanceTransform(np.pad(mask, 1), cv2.DIST_L2, 5)[y+1, x+1]
    cx, cy = row["xy"]
    distance = ((5*x + 2 - cx) / image.shape[1])**2 + ((5*y + 2 - cy) / image.shape[0])**2
    # Keep a good original suggestion stable. Another flake can match the
    # colours more precisely without being the one the photographer centred.
    # Treat colours within half the accepted tolerance as equally good.
    # Limit the position penalty so a distant, strong match can still win.
    mismatch = np.maximum(0, 2 * match - 1)
    score = np.minimum(depth, 6) / (1 + 6 * mismatch**2 + np.minimum(100 * distance, .75))
    best = score.argmax()
    return [int(5*x[best] + 2), int(5*y[best] + 2)]


def suggest_background(image, row):
    """Propose a point in a uniform, substrate-coloured area for human review."""
    step = max(1, max(image.shape[:2]) // 800)
    grid = image[::step, ::step]
    b, g, r = row["bg"][::-1]
    mask = cv2.inRange(grid, (b-5, g-5, r-5), (b+5, g+5, r+5))
    for p in [row, *row.get("additional", [])]:
        x, y = p["xy"]
        cv2.circle(mask, (x//step, y//step), max(4, min(mask.shape)//10), 0, -1)
    depth = cv2.distanceTransform(np.pad(mask, 1), cv2.DIST_L2, 5)
    _, radius, _, (x, y) = cv2.minMaxLoc(depth)
    if radius < 3:
        return None
    return [(x-1)*step, (y-1)*step]
