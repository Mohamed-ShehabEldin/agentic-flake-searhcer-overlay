"""Local, bounded edge finding. Coordinates are command steps, never microns."""
from dataclasses import dataclass
from time import monotonic
import cv2
import numpy as np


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
    enhanced: bool = False

    def validate(self):
        if self.mode not in ("edge", "base"):
            raise ValueError("Choose edge or full frame.")
        if (len(self.rgb) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in self.rgb)
                or max(self.rgb) < 45):
            raise ValueError("Click a bright patch of bare chip.")
        if (any(type(n) is not int for n in (self.dx, self.dy, self.width, self.height,
                                             self.tolerance, self.gap))
                or not 1 <= abs(self.dx) <= min(self.width, 1000)
                or not 1 <= abs(self.dy) <= 1000 or not 0 <= self.height <= 20000
                or self.height and abs(self.dy) > self.height
                or self.width > 20000 or not 10 <= self.tolerance <= 90 or not 1 <= self.gap <= 5):
            raise ValueError("Check the pitch and travel limits.")
        if self.cols * self.rows > 10000:
            raise ValueError("Use a larger pitch or smaller limits (10,000 frames maximum).")
        return self

    @property
    def cols(self):
        return self.width // abs(self.dx) + 1

    @property
    def rows(self):
        return self.height // abs(self.dy) + 1

    def mask(self, frame):
        if (not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3
                or frame.dtype != np.uint8 or min(frame.shape[:2]) < 32):
            raise ValueError("No usable microscope frame.")
        small = cv2.resize(frame, (160, 100), interpolation=cv2.INTER_AREA)
        ref = np.asarray(self.rgb, dtype=np.int16)
        delta = small.astype(np.int16) - ref
        # A beige background can have similar brightness but a different colour balance.
        match = ((np.abs(delta).max(axis=2) <= self.tolerance) &
                 (np.ptp(delta, axis=2) <= self.tolerance) &
                 (small.max(axis=2) >= max(self.rgb)*.55))
        return cv2.medianBlur(match.astype(np.uint8), 5)


class ChipRoute:
    """Decide the next axis move after each frame. Never skip the departure frame."""
    def __init__(self, plan):
        self.plan = plan.validate()
        self.direction = 1
        self.row = self.column = self.x = self.misses = 0
        self.last_chip = None
        self.entered = False
        self.reason = ""
        self.deadline = monotonic() + 3600

    def finish(self, reason):
        self.reason = reason
        return ()

    def observe(self, rgb):
        p = self.plan
        self.mask = mask = p.mask(rgb)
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
        front, back = mask[:, -24:].mean(), mask[:, :24].mean()
        if (self.direction * p.dx < 0) != p.mirrored:
            front, back = back, front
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


class EnhancedRoute(ChipRoute):
    """Small first-pass edge corrections, replayed by column on subsequent passes."""
    def __init__(self, plan):
        super().__init__(plan)
        self.baseline = None
        self.offsets = {0: 0}
        self.offset = 0
        self.margin = min(5, abs(plan.dy)//2)
        self.blank = False

    def observe(self, rgb):
        from .stage_map import edge_distance

        p = self.plan
        column_x, previous_row = self.x, self.row
        moves = super().observe(rgb)
        self.blank = self.mask.mean() < .02
        if not moves:
            return moves
        if previous_row == 0 and not self.blank:
            depth = edge_distance(self.mask, "up" if p.dy < 0 else "down")
            if column_x == 0:
                if depth is None or not .08 <= depth <= .65:
                    return self.finish("No clear starting edge for enhanced scan.")
                self.baseline = depth
            if self.row == 0 and depth is not None and .02 <= depth <= .7:
                # A deeper base strip means the view needs to step inward.
                error = depth - self.baseline
                nudge = int(error > .035) - int(error < -.035)
                self.offsets[self.x] = min(self.margin, max(-self.margin, self.offset + nudge))
        target = self.offsets.get(self.x, self.offset)
        # Keep the absolute travel inside the reviewed range, even on the last row.
        target = min(target, p.height - self.row * abs(p.dy))
        delta = (target-self.offset) * (1 if p.dy > 0 else -1)
        self.offset = target
        if delta:
            # Combine the row change and its correction so intermediate positions
            # also stay within the approved interval.
            if moves[-1][0] == "Y":
                delta += moves[-1][1]
                moves = moves[:-1]
            if delta:
                moves = (*moves, ("Y", delta))
        return moves
