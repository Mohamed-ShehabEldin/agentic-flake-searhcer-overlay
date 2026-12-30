"""Local measurements between consecutive views, in fractions of a field."""
import cv2
import numpy as np

from . import field_registration
from .trial import displacement


class UnconfirmedShift(ValueError):
    """No useful displacement yet. A fresh image may settle the question."""


class InsufficientFeatures(UnconfirmedShift):
    """No trustworthy vector. A visible substrate strip may still be measurable."""


def approach_factor(remaining):
    """Slow over the last fifth of a measured field, down to half speed."""
    return max(.5, min(1., remaining / .20))


def sample(rgb):
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
        raise ValueError("No usable camera image.")
    h, w = rgb.shape[:2]
    scale = min(1, 800 / max(w, h))
    small = cv2.resize(rgb, (round(w*scale), round(h*scale)), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)


def progress(before, after, axis, sign):
    """Positive logical X reveals right. Positive Y reveals top."""
    if before.shape != after.shape:
        raise ValueError("Capture size changed. Check the overlay.")
    a, b = sample(before), sample(after)
    masks = [cv2.resize(field_registration.landmark_mask(frame), a.shape[::-1],
                        interpolation=cv2.INTER_NEAREST) for frame in (before, after)]
    vector = displacement(a, b, *masks)
    if vector is None:
        # Use the same pair at higher resolution. A measured zero, reversed
        # or off-axis vector must never fall through to a second opinion.
        try:
            shift = field_registration.match(field_registration.features(before),
                                             field_registration.features(after), before.shape)
        except ValueError as exc:
            raise InsufficientFeatures(
                f"Cannot verify motion. {exc} Check focus, live feed and step size.") from exc
        vector = shift.vector() / before.shape[:2][::-1]
    dx, dy = vector
    along, across = (-dx, dy) if axis == "X" else (dy, dx)
    distance = float(along * np.sign(sign))
    if not np.isfinite(vector).all():
        raise ValueError("Invalid image displacement.")
    if distance <= -.003:
        raise ValueError(f"Image motion reversed ({abs(distance):.2%} of the field). Check motor directions.")
    if distance > .45 or abs(across) > max(.015, distance*.4):
        raise ValueError(f"Unexpected image motion ({distance:.2%} along, {across:.2%} across). Check direction and step size.")
    if distance < .003:
        raise UnconfirmedShift(f"No clear image motion ({distance:+.2%} of the field, minimum 0.30%).")
    return distance
