"""One supervised camera calibration, scoped to the current connection."""
from dataclasses import dataclass

import numpy as np

from . import field_registration as registration
from .motion_draft import stage_settings
from .stage_map import Axes


@dataclass(frozen=True)
class AxisCheck:
    steps: tuple
    speed: float

    @classmethod
    def for_stage(cls, host):
        values = stage_settings(host)
        counts = tuple(values[a]["steps"] for a in "XY")
        speed = min(.4, *(values[a]["rev_s"] for a in "XY"))
        if any(not float(n).is_integer() or n < 1 for n in counts) or not .008 <= speed <= .4:
            raise ValueError("Check Stage steps and speeds before measuring directions.")
        return cls(tuple(min(1000, int(n)) for n in counts), speed)

    def description(self):
        return f"X +{self.steps[0]}, then Y +{self.steps[1]} at {self.speed:g} rev/s"

    def run(self, worker):
        sides = []
        for axis, count in zip("XY", self.steps):
            worker.progress.emit("Measuring +" + axis + " with the camera…")
            before = worker.read_frame()
            ref = registration.features(before)
            remaining = count
            while remaining:
                size = min(10, remaining)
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
                sides.append("right" if dx < 0 else "left")
            else:
                sides.append("up" if dy > 0 else "down")
        worker.guard()
        worker.measured_axes = Axes(*sides)
        return "Camera check complete. " + worker.measured_axes.describe() + "."
