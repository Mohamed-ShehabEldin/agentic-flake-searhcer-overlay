"""Generate deterministic motor steps and score a focus sweep without any AI calls."""
from dataclasses import dataclass
from itertools import groupby
from math import cos, sin, tau, ceil
from threading import Event
from time import monotonic

import cv2
import numpy as np
from PyQt5.QtCore import QThread, pyqtSignal

from .motion_controller import MotionController, MotionError, StageCommunicationError

# Preview limits in motor steps, not a claim about the physical clearance.
MAX_EXTENT = 1000
MAX_JOG = 6000
MAX_TRAVEL = 5000
CHUNK = 10
N_SHAPE = ((0, 0), (0, 100), (100, 0), (100, 100))
SQUARE = ((0, 0), (100, 0), (100, 100), (0, 100), (0, 0))
CIRCLE = tuple((round(50 - 50*cos(tau*i/32)), round(50*sin(tau*i/32))) for i in range(33))


def validate_points(points):
    if not isinstance(points, (tuple, list)) or not 2 <= len(points) <= 128:
        raise ValueError("Use 2 to 128 waypoints.")
    for p in points:
        if (not isinstance(p, (list, tuple)) or len(p) != 2
                or any(type(n) is not int or abs(n) > MAX_EXTENT for n in p)):
            raise ValueError("Invalid X/Y waypoint.")
    if tuple(points[0]) != (0, 0) or not any(x or y for x, y in points):
        raise ValueError("Start at (0,0) and include a displacement.")
    return tuple(tuple(p) for p in points)


def line_steps(points, scale=100):
    """Follow relative waypoints. Approximate diagonals in small interleaved X/Y moves."""
    points = validate_points(points)
    if type(scale) is not int or not 1 <= scale <= 100:
        raise ValueError("Invalid scale")
    x = y = total = 0
    moves = []
    for a, b in points[1:]:
        left, bottom = x, y
        dx, dy = round(a * scale / 100) - left, round(b * scale / 100) - bottom
        total += abs(dx) + abs(dy)
        if total > MAX_TRAVEL:
            raise ValueError("Path too long. Reduce its scale.")
        divisions = ceil(max(abs(dx), abs(dy)) / (2 if dx and dy else CHUNK))
        for i in range(1, divisions + 1):
            nx, ny = left + round(dx*i/divisions), bottom + round(dy*i/divisions)
            if nx != x:
                moves.append(("X", nx - x))
            if ny != y:
                moves.append(("Y", ny - y))
            x, y = nx, ny
    if not moves:
        raise ValueError("No movement at this scale.")
    return tuple(moves)


def trace(moves, limit=MAX_EXTENT):
    x = y = 0
    points = [(0, 0)]
    for axis, count in moves:
        if axis not in ("X", "Y") or type(count) is not int or not 0 < abs(count) <= CHUNK:
            raise ValueError("Invalid motor step")
        x += count if axis == "X" else 0
        y += count if axis == "Y" else 0
        if max(abs(x), abs(y)) > limit:
            raise ValueError("Travel outside the preview envelope.")
        points.append((x, y))
    return points


def reverse_steps(moves):
    return tuple((axis, -delta) for axis, delta in reversed(moves))


def focus_score(rgb):
    """Relative sharpness of the central field, comparable only at fixed optics/exposure."""
    if not isinstance(rgb, np.ndarray) or rgb.ndim != 3 or rgb.shape[2] != 3 or min(rgb.shape[:2]) < 32:
        raise ValueError("Capture a larger microscope area.")
    h, w = rgb.shape[:2]
    grey = cv2.cvtColor(rgb[h//6:h-h//6, w//6:w-w//6], cv2.COLOR_RGB2GRAY)
    if float(grey.std()) < 2 or np.mean((grey <= 2) | (grey >= 253)) > 0.45:
        raise ValueError("Choose a textured, evenly exposed area for focus.")
    smooth = cv2.GaussianBlur(grey, (5, 5), 0.9)
    return float(cv2.Laplacian(smooth, cv2.CV_32F).var())


@dataclass(frozen=True)
class Sweep:
    spacing: int
    radius: int

    def offsets(self):
        if (type(self.spacing) is not int or type(self.radius) is not int
                or not 1 <= self.spacing <= 10 or not 2 <= self.radius <= 6):
            raise ValueError("Check the Z spacing and range.")
        return tuple(i*self.spacing for i in range(-self.radius, self.radius+1))


class Travel(QThread):
    """One reviewed motion. The worker alone may send moves until it releases ownership."""
    capture = pyqtSignal()
    progress = pyqtSignal(str)
    measured = pyqtSignal(str)

    def __init__(self, mc, moves, speed, *, continuous=False, sweep=None, returning=False, search=None, probe=None):
        super().__init__()
        self.mc = mc
        self.moves = tuple(moves)
        self.continuous = continuous
        self.returning = returning
        self.line = self.axis_check = self.measured_axes = None
        self.search, self.probe = search, probe
        self.sweep = sweep
        self.speed = speed
        self.halt = Event()
        self.ready = Event()
        self.frame = None
        self.executed = []
        self.result = ""
        self.ok = False
        self.deadline = self.heartbeat = 0
        self.reason = ""
        self.communication_failure = None

    def arm(self):
        if not self.mc.is_connected() or not self.mc.is_position_valid():
            return False
        MotionController._speed_to_delay(self.speed)
        if self.axis_check is not None:
            from .auto_axes import AxisCheck
            if (not isinstance(self.axis_check, AxisCheck) or self.moves or self.line or self.search
                    or self.sweep or self.continuous or self.probe or not self.voice_permit
                    or not all(self.mc.supports_axis(a) for a in "XY")
                    or len(self.axis_check.speeds) != 2 or any(not .008 <= s <= .4 for s in self.axis_check.speeds)
                    or self.speed != self.axis_check.speed or len(self.axis_check.steps) != 2
                    or any(type(n) is not int or not 1 <= n <= MAX_JOG for n in self.axis_check.steps)):
                return False
        elif self.line is not None:
            from .voice_line import Line
            line, axes = self.line
            if (not isinstance(line, Line) or line.scan or line.mode != "frame" or not axes
                    or self.moves or self.search or self.sweep or self.continuous
                    or not getattr(self, "voice_permit", None)):
                return False
        elif self.search is not None:
            from .stage_map import CornerSearch
            if (not isinstance(self.search, CornerSearch) or self.moves or self.sweep or self.continuous
                    or not all(self.mc.supports_axis(a) for a in "XY")):
                return False
        elif self.sweep is not None:
            self.sweep.offsets()
            if not self.mc.supports_axis("Z") or self.moves or self.continuous:
                return False
        else:
            straight = len({(axis, n > 0) for axis, n in self.moves}) == 1
            trace(self.moves, 20000 if self.returning else MAX_JOG if straight else MAX_EXTENT)
            if (not self.moves or sum(abs(n) for _, n in self.moves) > (20000 if self.returning else MAX_JOG if straight else MAX_TRAVEL)
                    or any(not self.mc.supports_axis(axis) for axis, _ in self.moves)):
                return False
        if not 0 < self.speed <= (.1 if self.sweep or any(a == "Z" for a, _ in self.moves) else .4):
            return False
        if not self.mc.acquire_exclusive(self):
            return False
        self.revision = self.mc.revision
        self.deadline = monotonic() + (5 if self.continuous else 180 if self.search or self.axis_check else 60)
        self.heartbeat = monotonic() + 1.5
        return True

    def pulse(self):
        now = monotonic()
        if now < self.heartbeat:
            self.heartbeat = now + 1.5

    def slow_down(self):
        if self.sweep or self.motion_cancelled():
            return "Speed unchanged."
        # One GUI writer. The worker reads a single float per new command.
        self.speed = max(.008, round(self.speed * .8, 4))
        return f"Remaining moves limited to {self.speed:g} rev/s."

    def stop(self):
        self.halt.set()
        self.ready.set()

    def motion_cancelled(self):
        if self.halt.is_set():
            self.reason = "Stop requested"
        elif monotonic() >= min(self.deadline, self.heartbeat):
            self.reason = "Motion timeout"
        return bool(self.reason)

    def guard(self):
        if self.motion_cancelled():
            raise InterruptedError()
        if (not self.mc.is_connected() or not self.mc.is_position_valid()
                or self.mc.revision != self.revision):
            raise MotionError("Position unknown")

    def axis_speed(self, axis):
        speed = min(self.speed, self.search.speeds[axis]) if self.search else self.speed
        if self.axis_check:
            speed = min(speed, self.axis_check.speeds["XY".index(axis)])
        if self.line and self.voice_permit.adaptive:
            speed = min(speed, max(.008, speed * self.approach_factor))
        return speed

    def voice_packets(self):
        return (getattr(self, "voice_permit", None) is not None
                and not (self.search or self.sweep or self.probe or self.continuous))

    def move_span(self, axis, remaining):
        # Keep each packet within Stage Hold's 100 steps and ~40 ms of pulses
        # where possible. Never cross a camera sample, axis change or reversal.
        while remaining:
            speed = self.axis_speed(axis)
            delay = MotionController._speed_to_delay(speed)
            limit = max(CHUNK, min(100, 40000 // (2 * delay))) if self.voice_packets() else CHUNK
            delta = max(-limit, min(limit, remaining))
            self.move(axis, delta, speed=speed)
            remaining -= delta

    def move(self, axis, delta, *, speed=None):
        self.guard()
        limit = 50 if self.search else 100 if self.voice_packets() and axis in ("X", "Y") else CHUNK
        if not self.mc.supports_axis(axis) or not 1 <= abs(delta) <= limit:
            raise MotionError("Invalid step")
        command = {"X": self.mc.move_x, "Y": self.mc.move_y, "Z": self.mc.move_z}[axis]
        command(delta, speed=self.axis_speed(axis) if speed is None else speed, owner=self)
        self.revision += 1
        self.executed.append((axis, delta))

    def z_to(self, z):
        while z != self.mc.get_z():
            self.move("Z", max(-CHUNK, min(CHUNK, z-self.mc.get_z())))

    def read_frame(self):
        self.frame = None
        self.ready.clear()
        self.guard()
        self.capture.emit()
        if not self.ready.wait(2):
            raise ValueError("Camera timeout.")
        self.guard()
        if self.frame is None:
            raise ValueError("Capture failed or the window moved.")
        return self.frame

    def measure(self):
        return focus_score(self.read_frame())

    def focus(self):
        start = self.mc.get_z()
        offsets = self.sweep.offsets()
        self.measure()  # Never move Z when the initial capture is unusable.
        scores = []
        for i, offset in enumerate(offsets):
            self.z_to(start+offset)
            self.halt.wait(.4)
            self.guard()
            score = self.measure()
            self.progress.emit(f"Focus {i+1}/{len(offsets)} · {score:.2f}")
            scores.append(score)
        best = int(np.argmax(scores))
        if best in (0, len(scores)-1) or max(scores) <= 1.05 * min(scores):
            self.z_to(start)
            return "No clear interior peak. Returned to the starting Z."
        self.z_to(start + offsets[best])
        return f"Best measured Z {start + offsets[best]} steps. Sharpness {scores[best]:.2f}. Verify the view."

    def run(self):
        try:
            if self.axis_check:
                self.result = self.axis_check.run(self)
            elif self.line:
                from .voice_line import LineRoute
                self.result = LineRoute(self.line[0]).run(self, self.line[1])
            elif self.search:
                self.result = self.search.run(self)
            elif self.sweep:
                self.result = self.focus()
            else:
                if self.voice_packets():
                    for (axis, _), group in groupby(self.moves, lambda move: (move[0], move[1] > 0)):
                        self.move_span(axis, sum(n for _, n in group))
                else:
                    for axis, delta in self.moves:
                        self.move(axis, delta)
                totals = {a: sum(n for axis, n in self.executed if axis == a) for a in "XY"}
                delta = ", ".join(f"{axis} {n:+d}" for axis, n in totals.items())
                self.result = f"Controller acknowledged {len(self.executed)} move(s). Net {delta} steps. Verify motion in the view."
            self.ok = True
        except StageCommunicationError as error:
            self.communication_failure = dict(phase=error.phase, reason=error.reason)
            count = sum(abs(n) for _, n in self.executed)
            outcome = ("The next move was not sent." if error.phase == "speed"
                       else "The last move may have occurred.")
            detail = " The reply lacked its final newline." if error.missing_lf else ""
            self.result = (f"Stage error during {error.phase} · {error.reason}.{detail} {outcome} "
                           f"{count} steps acknowledged in this operation. "
                           "The app closed the port. Position unknown. Check the stage before reconnecting.")
        except (MotionError, InterruptedError):
            self.result = (self.reason or "Stage error") + ". Motion ended. Check position before continuing."
        except ValueError as error:
            self.result = f"{error} Motion ended at the last acknowledged position."
            if self.search:
                totals = {a: sum(n for axis, n in self.executed if axis == a) for a in "XY"}
                self.result += (f" Controller acknowledged X {totals['X']:+d}, Y {totals['Y']:+d} "
                                f"steps during this search. {self.search.corner.capitalize()} unconfirmed.")
        except Exception:
            self.result = "Motion ended unexpectedly. Check the stage and position."
        finally:
            self.mc.release_exclusive(self)
