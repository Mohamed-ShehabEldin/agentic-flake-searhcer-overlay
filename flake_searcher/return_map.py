"""Recover a local pixel/step transform from already saved, overlapping scan fields."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np

from .field_registration import features, match
from .stage_map import VECTOR


@dataclass(frozen=True)
class Field:
    path: str
    digest: bytes
    region: tuple
    xyz: tuple
    size: int

    @classmethod
    def saved(cls, path, data, region, xyz):
        return cls(str(path), sha256(data).digest(), region, xyz, len(data))

    def load(self):
        path = Path(self.path)
        if not path.is_file() or path.stat().st_size != self.size:
            raise ValueError("Original scan photo missing or changed.")
        with path.open("rb") as f:
            data = f.read(self.size + 1)
        if sha256(data).digest() != self.digest:
            raise ValueError("Original scan photo changed.")
        return cv2.cvtColor(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR),
                            cv2.COLOR_BGR2RGB)


def nearby_pairs(fields, target):
    # Compare neighbours on each physical axis, including across a zigzag row.
    pairs = []
    for axis in range(2):
        rows = {}
        for field in fields:
            if field.region == target.region and field.xyz[2] == target.xyz[2]:
                rows.setdefault(field.xyz[1-axis], {})[field.xyz[axis]] = field
        choices = []
        for row in rows.values():
            keys = sorted(row)
            for lo, hi in zip(keys, keys[1:]):
                distance = sum(abs(a-b) for k in (lo, hi) for a, b in zip(row[k].xyz, target.xyz))
                choices.append((distance, row[lo], row[hi]))
        pairs.append([(a, b) for _, a, b in sorted(choices, key=lambda p: p[0])[:5]])
    return pairs


def calibration(pairs, axes, shape):
    if not axes:
        raise ValueError("Check both motor directions first.")
    cache = {}

    def landmarks(field):
        if field not in cache:
            rgb = field.load()
            if rgb.shape != shape:
                raise ValueError("Mixed image sizes.")
            cache[field] = features(rgb)
        return cache[field]

    columns = []
    for i, side in enumerate((axes.x, axes.y)):
        samples = []
        for a, b in pairs[i]:
            try:
                shift = match(landmarks(a), landmarks(b), shape).vector()
            except (OSError, ValueError, cv2.error):
                continue
            if np.linalg.norm(shift) < 8:
                continue
            # +X/+Y reveal new material on 'side'. Features move oppositely,
            # and image y points downwards. Retain measured cross-axis coupling.
            expected = np.array(VECTOR[side]) * [-1, 1]
            if shift @ expected < .9 * np.linalg.norm(shift):
                raise ValueError("Image motion conflicts with the checked motor directions.")
            samples.append(shift / (b.xyz[i] - a.xyz[i]))
            if len(samples) == 3:
                break
        if len(samples) < 2:
            raise ValueError("Need two overlapping saved field pairs per motor axis.")
        col = np.median(samples, axis=0)
        if np.max(np.linalg.norm(samples - col, axis=1)) > .10 * np.linalg.norm(col):
            raise ValueError("Inconsistent motion between scan fields.")
        columns.append(col)
    matrix = np.column_stack(columns)
    if not np.isfinite(matrix).all() or np.linalg.cond(matrix) > 4:
        raise ValueError("Unreliable XY calibration.")
    return matrix


def correction(matrix, shift, shape, remaining):
    """One bounded, deliberately partial step towards the reference. No retry."""
    offset = shift.vector()
    if np.linalg.norm(offset) <= 1:
        return None
    if np.linalg.norm(offset) > .08 * min(shape[:2]):
        raise ValueError("Offset too large for a fine adjustment.")
    steps = np.rint(np.linalg.solve(matrix, -.8 * offset))
    if (not np.isfinite(steps).all() or np.sum(np.abs(steps)) > min(200, remaining)
            or np.linalg.norm(offset + matrix @ steps) >= .5 * np.linalg.norm(offset)):
        raise ValueError("Adjustment exceeds the step limit or is too uncertain.")
    return tuple(map(int, steps))
