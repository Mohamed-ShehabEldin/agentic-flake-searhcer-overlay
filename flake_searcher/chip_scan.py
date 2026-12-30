"""Local, bounded edge finding. Coordinates are command steps, never microns."""
from dataclasses import dataclass, replace
from time import monotonic
import cv2
import numpy as np

from . import framing


class UncertainView(ValueError):
    """An unreliable frame must not authorize another smart-scan move."""


@dataclass(frozen=True)
class ChipPlan:
    rgb: tuple
    mode: str = "base"
    dx: int = 10
    dy: int = -10
    width: int = 200
    height: int = 100
    tolerance: int = 40
    gap: int = 1
    mirrored: bool = False
    vertical: bool = False
    overlap: int | None = None

    def validate(self):
        if self.mode not in ("edge", "base"):
            raise ValueError("Choose edge or full frame.")
        if (len(self.rgb) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in self.rgb)
                or max(self.rgb) < 45):
            raise ValueError("Click a bright patch of bare chip.")
        if (any(type(n) is not int for n in (self.dx, self.dy, self.width, self.height,
                                             self.tolerance, self.gap))
                or not 1 <= abs(self.dx) <= min(self.width, 6000)
                or not 1 <= abs(self.dy) <= 6000 or not 0 <= self.height <= 20000
                or self.height and abs(self.dy) > self.height
                or self.width > 20000 or not 10 <= self.tolerance <= 90 or not 1 <= self.gap <= 5):
            raise ValueError("Check the pitch and travel limits.")
        if self.overlap is not None and (type(self.overlap) is not int or not 5 <= self.overlap <= 50):
            raise ValueError("Choose 5–50% overlap.")
        if self.vertical and not self.height:
            raise ValueError("Vertical scans need a positive Y travel limit.")
        if not self.overlap and self.cols * self.rows > 10000:
            raise ValueError("Use a larger pitch or smaller limits (10,000 frames maximum).")
        return self

    @property
    def cols(self):
        return (self.width + (abs(self.dx)-1 if self.overlap else 0)) // abs(self.dx) + 1

    @property
    def rows(self):
        return (self.height + (abs(self.dy)-1 if self.overlap else 0)) // abs(self.dy) + 1

    def mask(self, frame):
        if (not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3
                or frame.dtype != np.uint8 or min(frame.shape[:2]) < 32):
            raise ValueError("No usable microscope frame.")
        small = cv2.resize(frame, (160, 100), interpolation=cv2.INTER_AREA)
        ref = np.asarray(self.rgb, dtype=np.int16)
        delta = small.astype(np.int16) - ref
        # A camera can clip to white, or the light level can shift sharply
        # without changing the substrate's channel differences. Neither
        # observation supports classifying a large strip as the base.
        clipped = (small.min(axis=2) >= 250)
        spread = np.ptp(delta, axis=2)
        shifted = (spread <= 12) & (np.abs(delta).max(axis=2) > self.tolerance)
        if clipped.mean() >= .10 or shifted.mean() >= .15:
            raise UncertainView("Possible glare or exposure change. Check the live view and resample bare chip.")
        # A beige background can have similar brightness but a different colour balance.
        match = ((np.abs(delta).max(axis=2) <= self.tolerance) &
                 (spread <= self.tolerance) &
                 (small.max(axis=2) >= max(self.rgb)*.55))
        return cv2.medianBlur(match.astype(np.uint8), 5)


class ChipRoute:
    """Decide the next axis move after each frame. Never skip the departure frame."""
    def __init__(self, plan):
        self.original = plan.validate()
        # Internally X is along a pass and Y between passes. Convert back to
        # logical coordinates once, before motor orientation is applied.
        self.plan = (replace(plan, dx=plan.dy, dy=plan.dx, width=plan.height,
                             height=plan.width, vertical=False) if plan.vertical else plan)
        self.direction = 1
        self.row = self.column = self.x = self.misses = 0
        self.last_chip = None
        self.entered = self.final_pass = False
        self.reason = ""
        self.deadline = monotonic() + 3600

    def finish(self, reason):
        if self.original.vertical:
            reason = reason.translate(str.maketrans("XY", "YX")).replace("next row", "next column")
        self.reason = reason
        return ()

    def observe(self, rgb):
        moves = self._observe(rgb)
        if self.original.vertical:
            return tuple(("Y" if axis == "X" else "X", count) for axis, count in moves)
        return moves

    def _observe(self, rgb):
        p = self.plan
        mask = p.mask(rgb)
        # Y increases upward in the view. Reflect both image dimensions
        # so positive Y becomes right and positive X becomes up.
        self.mask = mask = mask[::-1, ::-1].T if self.original.vertical else mask
        fraction = mask.mean()
        present = fraction >= .02
        if not self.row and not self.column and fraction < .08:
            return self.finish("No chip at start. Check the preview.")
        if monotonic() >= self.deadline:
            return self.finish("Time limit reached.")
        if present:
            self.last_chip = self.x
            self.entered = True
            self.misses = 0
        else:
            self.misses += 1
        # Ignore the starting side of a partially visible chip. The leading
        # strip must be substantially emptier than the trailing one.
        strip = round(mask.shape[1] * .15)
        front, back = mask[:, -strip:].mean(), mask[:, :strip].mean()
        if (self.direction * p.dx < 0) != p.mirrored:
            front, back = back, front
        if p.mode == "edge" and present and p.height and self.row:
            leading = mask if p.dy > 0 else mask[::-1]
            band = round(len(mask)*.15)
            if leading[:band].mean() < .18 and leading[-band:].mean() > .35 and fraction < .86:
                self.final_pass = True
        side = present and front < .18 and back > .35 and fraction < .86
        local_end = self.entered and (
            (p.mode == "edge" and (side or not present)) or
            (p.mode == "base" and self.misses >= p.gap))
        next_x = self.x + self.direction*p.dx
        inside = 0 <= next_x * (1 if p.dx > 0 else -1) <= p.width
        if not local_end and inside and self.column+1 < p.cols:
            self.column += 1
            self.x = next_x
            return (("X", self.direction*p.dx),)
        if not self.entered:
            return self.finish("No chip in the next row.")
        # On the return pass the reviewed start line is the left boundary.
        if not local_end and self.direction > 0:
            return self.finish("X travel limit reached before the boundary.")
        if self.final_pass:
            return self.finish("Opposite chip edges reached.")
        if self.row+1 >= p.rows:
            return self.finish("Boundary found." if p.rows == 1 else "Y travel limit reached.")
        # Re-enter the last chip field before stepping down, including across
        # multiple empty fields. Reverse X for the next pass.
        moves = []
        if self.last_chip != self.x:
            moves.append(("X", self.last_chip-self.x))
            self.x = self.last_chip
        moves.append(("Y", p.dy))
        self.direction *= -1
        self.row += 1
        self.column = self.misses = 0
        self.entered = False
        self.last_chip = None
        return tuple(moves)


def strip_motion(before, after, sign):
    """Measure a receding strip when most of the new view is base."""
    def widths(mask):
        rows = mask if sign > 0 else mask[:, ::-1]
        lengths = rows.sum(axis=1)
        contiguous = (rows[:, :3].mean(axis=1) > .6) & (rows[:, -3:].mean(axis=1) < .1)
        return lengths.astype(float) / rows.shape[1], contiguous

    old, observed = widths(before)
    new, remaining = widths(after)
    changes = old-new
    valid = observed & remaining & (changes > .005) & (changes <= .45)
    if valid.mean() < .7 or np.std(changes[valid]) > .025:
        raise UncertainView("Cannot verify image motion at the chip edge.")
    return float(np.median(changes[valid]))


class FramedRoute(ChipRoute):
    """Check every increment. Detect and save only a new field, a turn or a limit."""
    def __init__(self, plan):
        super().__init__(plan)
        self.target = 1 - plan.overlap / 100
        self.distance = self.y = 0
        self.keep = True
        self.previous = self.pending = None
        self.rate = {}
        self.turning = self.last_pass = False
        self.checks = 0
        self.last_overlap = None

    def _advance(self, image, axis, sign, remaining):
        p = self.plan
        amount = min(abs(p.dx if axis == 'X' else p.dy), remaining)
        # Keep the reviewed increment as the maximum. Shorten the final
        # increment if the previous measurements predict a coverage gap.
        rate = self.rate.get(axis)
        if amount > 1000:
            amount = min(amount, max(1, int(.23/rate)) if rate else 1000)
        if rate and self.distance and self.distance + amount*rate > self.target:
            amount = min(amount, max(1, int(np.ceil(max(.012, self.target-self.distance+.003)/rate))))
        delta = int(np.sign(sign)) * amount
        self.speed_factor = framing.approach_factor(self.target-self.distance)
        self.previous, self.pending = image.copy(), (axis, delta)
        if axis == "X":
            self.x += delta
        else:
            self.y += delta
        return ((axis, delta),)

    def _observe(self, rgb):
        p = self.plan
        self.checks += 1
        self.keep = True
        self.last_overlap = None
        if monotonic() >= self.deadline or self.checks > 10000:
            return self.finish("Time limit or image check limit reached.")
        mask = p.mask(rgb)
        previous_mask = getattr(self, "mask", None)
        self.mask = mask = mask[::-1, ::-1].T if self.original.vertical else mask
        fraction = mask.mean()
        self.blank = fraction < .02
        if self.checks == 1 and fraction < .08:
            return self.finish("No chip at start. Check the preview.")
        image = rgb
        moved = self.pending
        self.pending = None
        if moved and not self.blank:
            axis, delta = moved
            actual = ("Y" if axis == "X" else "X") if self.original.vertical else axis
            sign = -delta if p.mirrored and axis == "X" else delta
            try:
                travel = framing.progress(self.previous, image, actual, sign)
            except ValueError as exc:
                # On the last strip of a chip, scattered landmarks can be
                # too narrow for ORB. Require a broad, coherent moving edge.
                if (not isinstance(exc, framing.InsufficientFeatures) or fraction > .25
                        or previous_mask is None or axis != "X"):
                    raise UncertainView(str(exc)) from exc
                travel = strip_motion(previous_mask, mask, sign)
            self.distance += travel
            self.rate[axis] = travel / abs(delta)
            if self.distance >= 1:
                raise UncertainView("Field overlap lost. Reduce the motor increment.")
        # A completely blank surface lacks tracking features. Never estimate
        # a translation on it. Return only to the last observed chip position.
        if self.turning:
            self.turning = False
            if self.blank:
                raise UncertainView("Chip not recovered after the turn.")
            self.distance = 0
            self.keep = False
            return self._next_row(image)

        def edge(view):
            band = round(view.shape[1] * .15)
            return (fraction < .86 and view[:, -band:].mean() < .18
                    and view[:, :band].mean() > .35)

        if moved and moved[0] == "Y":
            if self.blank:
                return self.finish("Full non-chip view between passes.")
            slow_edge = p.mode == "edge" and edge(mask.T if p.dy < 0 else mask.T[:, ::-1])
            self.last_pass = slow_edge
            if not slow_edge and self.distance < self.target:
                if abs(self.y) >= p.height:
                    return self.finish("Y travel limit reached before the boundary.")
                self.keep = False
                return self._advance(image, "Y", p.dy, p.height-abs(self.y))
            self.last_overlap = 1-self.distance
            self.distance = 0

        self.misses = self.misses+1 if self.blank else 0
        if not self.blank:
            self.last_chip = self.x
        reverse = (self.direction*p.dx < 0) != p.mirrored
        end = (self.misses >= (p.gap if p.mode == "base" else 1) or
               p.mode == "edge" and edge(mask[:, ::-1] if reverse else mask))
        left = p.width-abs(self.x) if self.direction > 0 else abs(self.x)
        if not end and left:
            if moved and moved[0] == "X":
                self.keep = self.distance >= self.target or self.blank
                if self.keep:
                    self.last_overlap = None if self.blank else 1-self.distance
                    self.distance = 0
            return self._advance(image, "X", self.direction*p.dx, left)
        if not end and self.direction > 0:
            return self.finish("X travel limit reached before the boundary.")
        if self.last_pass or not p.height:
            return self.finish("Opposite chip edges reached." if self.last_pass else "Boundary found.")
        if abs(self.y) >= p.height:
            return self.finish("Y travel limit reached before the boundary.")
        if self.x != self.last_chip:
            delta = self.last_chip - self.x
            self.x = self.last_chip
            self.turning = True
            # Switch the worker's pass now. The intermediate recovery image
            # and following slow-axis increments are never counted as fields.
            self.row += 1
            return (("X", delta),)
        self.row += 1
        return self._next_row(image)

    def _next_row(self, image):
        if abs(self.y) >= self.plan.height:
            return self.finish("Y travel limit reached before the boundary.")
        self.distance = self.misses = 0
        self.direction *= -1
        return self._advance(image, "Y", self.plan.dy, self.plan.height-abs(self.y))
