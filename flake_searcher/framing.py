"""Local measurements between consecutive views, in fractions of a field."""
import cv2
import numpy as np

from .trial import displacement


class InsufficientFeatures(ValueError):
    """No trustworthy vector. A visible substrate strip may still be measurable."""


def sample(rgb):
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
        raise ValueError("No usable camera image.")
    h, w = rgb.shape[:2]
    scale = min(1, 800 / max(w, h))
    small = cv2.resize(rgb, (round(w*scale), round(h*scale)), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)


def progress(before, after, axis, sign):
    """Positive logical X reveals right. Positive Y reveals top."""
    vector = displacement(before, after)
    if vector is None:
        raise InsufficientFeatures("Too few reliable landmarks. Check focus, live feed and step size.")
    dx, dy = vector
    along, across = (-dx, dy) if axis == "X" else (dy, dx)
    distance = float(along * np.sign(sign))
    if not np.isfinite(vector).all() or distance < .003:
        raise ValueError("Missing or reversed image motion. Check the feed and motor directions.")
    if distance > .45 or abs(across) > max(.015, distance*.4):
        raise ValueError("Unexpected image motion. Check direction and reduce the step size.")
    return distance
