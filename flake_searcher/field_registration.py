"""Local translation of microscope fields. Coordinates are image right/down in pixels."""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Shift:
    dx: float
    dy: float
    inliers: int

    def vector(self):
        return np.array([self.dx, self.dy])

    def describe(self):
        return (f"{abs(self.dx):.2f} px {'right' if self.dx >= 0 else 'left'}, "
                f"{abs(self.dy):.2f} px {'down' if self.dy >= 0 else 'up'} "
                f"({self.inliers} matching features)")


def landmark_mask(rgb):
    """Exclude vivid red annotation lines and their borders from local tracking."""
    ink = cv2.inRange(rgb, (191, 0, 0), (255, 37, 37))
    return 255 - cv2.dilate(ink, np.ones((15, 15), np.uint8))


def features(rgb):
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8 or min(rgb.shape[:2]) < 64:
        raise ValueError("Invalid or too small a field.")
    mask = landmark_mask(rgb)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    scale = min(1., 1800 / max(gray.shape))
    if scale < 1:
        size = tuple(round(d * scale) for d in gray.shape[::-1])
        gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST)
    points, desc = cv2.SIFT_create(nfeatures=3500, contrastThreshold=.008).detectAndCompute(gray, mask)
    if len(points) < 12:
        raise ValueError("Too few distinct features.")
    return np.float32([p.pt for p in points]) / scale, desc


def match(first, second, shape):
    a, da = first
    b, db = second
    matcher = cv2.BFMatcher()

    def unique(x, y):
        return {m.queryIdx: m.trainIdx for m, n in matcher.knnMatch(x, y, k=2)
                if m.distance < .75 * n.distance}

    back = unique(db, da)
    pairs = [(i, j) for i, j in unique(da, db).items() if back.get(j) == i]
    if len(pairs) < 12:
        raise ValueError("No reliable overlap.")
    src, dst = zip(*pairs)
    xy = a[list(src)]
    delta = b[list(dst)] - xy
    median = np.median(delta, axis=0)
    good = np.linalg.norm(delta - median, axis=1) <= 1.5
    pts = xy[good]
    # Multiple orientations of one SIFT keypoint do not count as separate landmarks.
    if (good.mean() < .70 or len(np.unique(pts.astype(int), axis=0)) < 12
            or cv2.contourArea(cv2.convexHull(pts)) < .05 * shape[0] * shape[1]):
        raise ValueError("Matches are ambiguous or too concentrated.")
    shift = np.median(delta[good], axis=0)
    # Refuse a scale/rotation change hidden by a locally plausible translation.
    linear = np.linalg.lstsq(pts - pts.mean(axis=0), delta[good] - shift, rcond=None)[0]
    if np.linalg.norm(linear * np.array(shape[:2][::-1])[:, None]) > 2:
        raise ValueError("The image geometry changed.")
    return Shift(float(shift[0]), float(shift[1]), len(pts))


def measure(original, live, repeat):
    if original.shape != live.shape or live.shape != repeat.shape:
        raise ValueError("The capture size changed.")
    if np.array_equal(live, repeat) or np.array_equal(original, live) or np.array_equal(original, repeat):
        raise ValueError("Identical frames. Check live refresh.")
    target = features(original)
    first, second = (match(target, features(frame), original.shape) for frame in (live, repeat))
    if np.linalg.norm(first.vector() - second.vector()) > .5:
        raise ValueError("The view is still shifting.")
    return second
