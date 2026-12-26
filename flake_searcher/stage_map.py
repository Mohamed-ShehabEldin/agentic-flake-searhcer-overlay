"""Local stage calibration and camera-guided corner finding in view coordinates."""
from dataclasses import asdict, dataclass
import json
import os
from tempfile import NamedTemporaryFile

import cv2
import numpy as np
from serial.tools import list_ports
from .library import library_root
from . import framing

DIRECTIONS = ("left", "right", "up", "down")
EDGES = ("top", "bottom", "left", "right")
CORNERS = ("top left", "top right", "bottom left", "bottom right")
VECTOR = {"right": (1, 0), "left": (-1, 0), "up": (0, 1), "down": (0, -1)}


@dataclass(frozen=True)
class Axes:
    """The sides from which new material enters on raw positive X and Y."""
    x: str
    y: str

    def __post_init__(self):
        if (self.x not in DIRECTIONS or self.y not in DIRECTIONS
                or bool(VECTOR[self.x][0]) == bool(VECTOR[self.y][0])):
            raise ValueError("The two axes must be perpendicular. Check both motors again.")

    def command(self, axis, count):
        index = ("X", "Y").index(axis)
        for raw, side in (("X", self.x), ("Y", self.y)):
            sign = VECTOR[side][index]
            if sign:
                return raw, sign * count

    def logical(self, x, y):
        return tuple(x*a + y*b for a, b in zip(VECTOR[self.x], VECTOR[self.y]))

    def describe(self):
        return f"+X reveals {self.x}, +Y reveals {self.y}"

    def travel(self, dx, dy, vertical=False):
        def label(axis, count):
            raw, n = self.command(axis, count)
            return f"{raw} {n:+}"
        legs = label("X", dx), label("Y", dy)
        return " then ".join(reversed(legs) if vertical else legs)


def seek_axes(target):
    if target not in CORNERS + EDGES:
        raise ValueError("Choose one edge or corner.")
    sides = {"top": ("Y", 1), "bottom": ("Y", -1), "left": ("X", -1), "right": ("X", 1)}
    return tuple(sides[word] for word in target.split())


def route_description(corner, axes, dx, dy, vertical=False, zigzag=True):
    across = "right" if dx > 0 else "left"
    next_row = "up" if dy > 0 else "down"
    if vertical:
        across, next_row = next_row, across
    start = corner.capitalize() if corner else "From here"
    if corner in EDGES:
        start += " edge"
    turn = "reverse" if zigzag else "return to the start line"
    return f"{start} · {across} first, step {next_row}, then {turn}. Motors {axes.travel(dx, dy, vertical)}."


def device_key(mc):
    try:
        for port in list_ports.comports():
            if port.device == mc.com_port and port.serial_number:
                return f"usb:{port.vid}:{port.pid}:{port.serial_number}"
    except (AttributeError, OSError):
        pass
    return "port:" + str(mc.com_port)


def profiles():
    path = library_root() / "stage-directions.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("devices"), dict):
        raise ValueError("Unrecognised direction file.")
    return data["devices"]


def saved_mapping(device):
    try:
        data = profiles().get(device)
        return Axes(**data) if isinstance(data, dict) else None
    except (TypeError, ValueError, OSError):
        return None


def save_mapping(device, axes):
    devices = profiles()
    devices[device] = asdict(axes)
    root = library_root()
    root.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=root, delete=False, encoding="utf-8") as f:
        json.dump({"version": 1, "devices": devices}, f, indent=2)
    os.replace(f.name, root / "stage-directions.json")


def edge_distance(mask, side):
    """Median boundary depth from that side, or None without sustained substrate."""
    if side in ("left", "right"):
        mask = mask.T
    if side in ("down", "right"):
        mask = mask[::-1]
    # Use columns containing a substantial run of chip. Reject dark speckles.
    solid = cv2.morphologyEx(np.ascontiguousarray(mask), cv2.MORPH_OPEN, np.ones((6, 3), np.uint8))
    valid = solid.mean(axis=0) >= .22
    if valid.mean() < .25:
        return None
    depths = np.argmax(solid[:, valid], axis=0) / len(solid)
    if np.percentile(depths, 75)-np.percentile(depths, 25) > .2:
        return None
    return float(np.median(depths))


MAX_SEARCH_STEPS = 100_000
DEFAULT_SEARCH_STEPS = 100_000


class CornerSearch:
    """Inspect a fresh frame before each bounded single-axis movement."""
    def __init__(self, plan, axes, corner, *, increments=(1000, 1000), limits=(DEFAULT_SEARCH_STEPS,) * 2,
                 speeds=(.4, .4)):
        if not isinstance(axes, Axes):
            raise ValueError("Choose a corner and verify both axes.")
        self.plan = plan.validate()
        self.axes, self.corner = axes, corner
        self.targets = seek_axes(corner)
        if (len(increments) != 2 or len(limits) != 2 or
                any(type(n) is not int or not 1 <= n <= high
                    for pair, high in ((increments, 1000), (limits, MAX_SEARCH_STEPS)) for n in pair)):
            raise ValueError("Invalid corner pitch or travel limit.")
        if len(speeds) != 2 or any(not .008 <= speed <= .4 for speed in speeds):
            raise ValueError("Check the Stage speeds before searching.")
        self.speeds = dict(zip("XY", speeds))
        self.increments = dict(zip("XY", increments))
        self.limits = dict(zip("XY", limits))
        self.used = dict(X=0, Y=0)
        self.pending = None
        self.rate = {}
        self.previous = None
        self.visits = {"X": 0, "Y": 0}

    def observe(self, rgb):
        mask = self.plan.mask(rgb)
        if mask.mean() < .08:
            raise ValueError("Chip lost. Reposition and sample bare chip again.")
        if self.previous is not None and np.array_equal(rgb, self.previous):
            raise ValueError("Identical views. Verify the camera and motor response.")
        if self.pending:
            axis, sign, amount = self.pending
            distance = framing.progress(self.previous, rgb, axis, sign)
            self.rate[axis] = distance/amount
            if distance > .30:
                raise ValueError("Large field shift. Reduce the search increment.")
        self.previous = rgb.copy()
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
        if count < 2:
            raise ValueError("No connected chip surface.")
        largest = 1 + int(stats[1:, -1].argmax())
        if stats[largest, -1] < .85 * mask.sum():
            raise ValueError("Several surfaces visible. Isolate one chip.")
        surface = (labels == largest).astype(np.uint8)
        for axis, sign in self.targets:
            side = (("left", "right") if axis == "X" else ("down", "up"))[sign > 0]
            depth = edge_distance(surface, side)
            if depth is None or depth > .65:
                raise ValueError("Unclear chip outline. Review the current view.")
            if depth >= .08:
                continue
            motor, _ = self.axes.command(axis, sign)
            remaining = self.limits[motor] - self.used[motor]
            if remaining <= 0 or self.visits[axis] >= 200:
                raise ValueError(f"{side.capitalize()} edge not found. Search limit reached "
                                 f"after {self.used[motor]} {motor} steps. Review clearance and limits.")
            count = min(remaining, self.increments[motor])
            if axis in self.rate:
                # Approach with roughly 15% strides, taper when the edge first appears.
                stride = .15 if not depth else max(.035, .12-depth)
                count = min(count, max(1, round(stride/self.rate[axis])))
            self.used[motor] += count
            self.visits[axis] += 1
            self.pending = axis, sign, count
            return self.axes.command(axis, sign*count)
        return None

    def run(self, worker):
        limit = 200 * len(self.targets)
        for index in range(limit+1):
            worker.halt.wait(.25)
            worker.guard()
            move = self.observe(worker.read_frame())
            if move is None:
                detail = (f"Both edges visible at the {self.corner}" if len(self.targets) == 2 else
                          f"{self.corner.capitalize()} edge visible")
                return detail + ". Check the image before scanning."
            motor, amount = move
            worker.progress.emit(f"Finding {self.corner} · {motor} {amount:+} · "
                                 f"{self.used[motor]} / {self.limits[motor]} steps")
            worker.search_increment = object()
            try:
                while amount:
                    chunk = max(-50, min(50, amount))
                    worker.move(motor, chunk)
                    amount -= chunk
            finally:
                worker.search_increment = None
        raise ValueError("Corner search limit reached.")
