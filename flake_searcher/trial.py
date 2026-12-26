"""Measure only small, explicitly reviewed grids. Keep pixels out of the report."""
import cv2
import numpy as np


def thumbnail(bgr):
    h, w = bgr.shape[:2]
    scale = min(1, 512 / max(h, w))
    small = cv2.resize(bgr, (max(1, round(w*scale)), max(1, round(h*scale))),
                       interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def displacement(a, b, mask_a=None, mask_b=None):
    """Estimate translation from mutually distinctive features, in frame fractions."""
    if a.shape != b.shape or min(a.shape) < 80:
        return None
    orb = cv2.ORB_create(nfeatures=650, fastThreshold=9)
    first, desc_a = orb.detectAndCompute(a, mask_a)
    second, desc_b = orb.detectAndCompute(b, mask_b)
    if desc_a is None or desc_b is None or min(len(desc_a), len(desc_b)) < 12:
        return None
    matches = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(desc_a, desc_b, k=2)
    pairs = {m.trainIdx: m.queryIdx for m, n in matches if m.distance < .72*n.distance}
    if len(pairs) < 12:
        return None
    before = np.array([first[i].pt for i in pairs.values()])
    after = np.array([second[i].pt for i in pairs])
    delta = after - before
    good = np.linalg.norm(delta - np.median(delta, axis=0), axis=1) <= 2.5
    if good.sum() < 12 or good.mean() < .7:
        return None
    if (np.ptp(before[good], axis=0) / a.shape[::-1] < .16).any():
        return None
    return np.median(delta[good], axis=0) / a.shape[::-1]


def assess(frames, dx, dy):
    """AXIS keys are commanded motor axes. A camera can be rotated or mirrored."""
    report = dict(steps=[dx, dy], shift_percent={}, suggested_steps={})
    by_axis = {"X": [], "Y": []}
    for (x, y, a), (u, v, b) in zip(frames, frames[1:]):
        if (x == u) == (y == v):
            continue
        if np.array_equal(a, b):
            report["identical_views"] = True
            return report
        axis = "Y" if x == u else "X"
        vector = displacement(a, b)
        if vector is not None:
            by_axis[axis].append(vector * np.sign((u-x) or (v-y)))
    for axis, pitch in zip("XY", (dx, dy)):
        samples = by_axis[axis]
        if not samples or np.ptp(samples, axis=0).max() > .05:
            continue
        shift = float(np.max(np.abs(np.median(samples, axis=0))))
        if shift < .01:
            report["little_motion"] = True
            continue
        report["shift_percent"][axis] = round(100*shift)
        # Small changes for the next trial only. Never infer microns or a travel limit.
        if shift < .15 and pitch < 1000:
            report["suggested_steps"][axis] = min(1000, pitch + max(1, round(pitch*.2)))
        elif shift > .75 and pitch > 1:
            report["suggested_steps"][axis] = max(1, round(pitch*.8))
    if report.get("little_motion"):
        report["suggested_steps"].clear()
    return report


def advice(report, counts):
    if report.get("identical_views") or report.get("little_motion"):
        return ("The view barely changed after a commanded move. Check the live feed, settling time "
                "and stage response before more motion.")
    shifts = report["shift_percent"]
    changes = report["suggested_steps"]
    text = ("Image shift per step interval " + ", ".join(f"{k} ≈ {v}%" for k, v in shifts.items()) + ". "
            if shifts else "Too few reliable landmarks to estimate image shift. ")
    if changes:
        pitch = ", ".join(f"{k} {v}" for k, v in changes.items())
        reasons = [f"{axis} views overlap heavily" if shifts[axis] < 16 else f"{axis} views overlap little"
                   for axis in changes]
        text += ". ".join(reasons) + f". Try {pitch} motor steps. Say “try suggestion” to preview another trial."
    elif counts["detectors"] and not counts["candidate_frames"]:
        text += "No matches. Check the detector on a known flake before changing speed or scanning farther."
    elif counts["detectors"] and counts["candidate_frames"] == counts["positions"]:
        text += "Every field matched. Check a blank field for false positives."
    else:
        text += "No supported pitch change. Review the images before expanding."
    return text
