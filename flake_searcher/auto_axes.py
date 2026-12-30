"""One supervised camera calibration, scoped to the current connection."""
from dataclasses import dataclass

import numpy as np

from . import field_registration as registration
from .motion_draft import stage_settings
from .stage_map import Axes
from .stage_plans import CHUNK, MAX_JOG


@dataclass(frozen=True)
class AxisCheck:
    steps: tuple
    speeds: tuple

    @property
    def speed(self):
        return max(self.speeds)

    @classmethod
    def for_stage(cls, host):
        values = stage_settings(host)
        counts = tuple(values[a]["steps"] for a in "XY")
        speeds = tuple(values[a]["rev_s"] for a in "XY")
        if (any(not float(n).is_integer() or not 1 <= n <= MAX_JOG for n in counts)
                or any(not .008 <= s <= .4 for s in speeds)):
            raise ValueError("Set Stage X and Y to 1–6,000 whole steps and 0.008–0.4 rev/s.")
        return cls(tuple(map(int, counts)), speeds)

    def description(self):
        return ", then ".join(f"{a} +{n} at {s:g} rev/s" for a, n, s in zip("XY", self.steps, self.speeds))

    def run(self, worker):
        sides = []
        for axis, count in zip("XY", self.steps):
            worker.progress.emit("Measuring +" + axis + " with the camera…")
            # Measure between overlapping fields, even with a large Stage pitch.
            # Balance the segments to avoid a tiny, unmeasurable last move.
            parts = (count + 999) // 1000
            side = None
            for i in range(parts):
                remaining = count // parts + int(i < count % parts)
                observed = self.measure(worker, axis, remaining)
                if side is not None and observed != side:
                    raise ValueError("Image direction changed. Directions unconfirmed.")
                side = observed
            sides.append(side)
        worker.guard()
        worker.measured_axes = Axes(*sides)
        return "Camera check complete. " + worker.measured_axes.describe() + "."

    @staticmethod
    def measure(worker, axis, remaining):
        before = worker.read_frame()
        ref = registration.features(before)
        while remaining:
            size = min(CHUNK, remaining)
            worker.move(axis, size)
            remaining -= size
        vectors = []
        for wait in (.32, .18):
            worker.halt.wait(wait)
            after = worker.read_frame()
            if after.shape != before.shape:
                raise ValueError("Camera size changed.")
            shift = registration.match(ref, registration.features(after), before.shape)
            vectors.append(shift.vector() / before.shape[:2][::-1])
        first, second = vectors
        if not np.isfinite(vectors).all() or np.max(np.abs(first-second)) > .003:
            raise ValueError("Camera measurements disagree. Directions unconfirmed.")
        dx, dy = second
        cross, along = sorted(abs(second))
        if not .005 <= along <= .30 or cross > .20*along:
            raise ValueError("No clear single-axis image shift. Directions unconfirmed.")
        if abs(dx) > abs(dy):
            return "right" if dx < 0 else "left"
        return "up" if dy > 0 else "down"
