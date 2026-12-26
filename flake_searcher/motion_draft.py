"""Build exactly one instrument proposal. Never interpret chat or issue commands here."""
from dataclasses import dataclass
from math import isfinite

from .stage_plans import CHUNK, MAX_EXTENT

MOTION_FIELDS = ("steps", "source", "direction", "compare", "observation", "motor", "detect")
MOTION_ACTIONS = ("calibrate_axes", "retest_axes", "move_stage")
DEFAULT_PROBE_LIMIT = 5  # Initial distance proposal only. Clearance is still unknown.
DIRECTIONS = {"left": ("X", -1), "right": ("X", 1), "up": ("Y", 1), "down": ("Y", -1),
              "+X": ("X", 1), "-X": ("X", -1), "+Y": ("Y", 1), "-Y": ("Y", -1)}


def stage_values(window):
    tab = window.manual_tab
    return tuple((getattr(tab, axis+"_angle_bx").value(), getattr(tab, axis+"_speed_bx").value())
                 for axis in "xy")


def stage_settings(window):
    return {axis: dict(steps=n, rev_s=speed) for axis, (n, speed) in zip("XY", stage_values(window))}


@dataclass(frozen=True)
class Move:
    axis: str
    amount: int
    speed: float
    limited: bool
    compare: bool
    detect: bool

    def chunks(self):
        n = abs(self.amount)
        sign = 1 if self.amount > 0 else -1
        return tuple((self.axis, sign*min(CHUNK, n-i)) for i in range(0, n, CHUNK))

    def public(self):
        return dict(motor=self.axis, signed_steps=self.amount, rev_s=self.speed,
                    speed_limited=self.limited, compare_locally=self.compare, detect_after=self.detect)

    def label(self):
        return f"{'+' if self.amount > 0 else '-'}{self.axis} by {abs(self.amount)} steps"


def validate_options(action, opts):
    allowed = {"steps", "speed", "source", "compare"}
    allowed.update({"direction", "detect"} if action == "move_stage" else {"x_steps", "y_steps", "x_speed", "y_speed", "observation", "motor"})
    if (opts.get("observation", "retry") not in ("left", "right", "up", "down", "retry")
            or opts.get("motor", "X") not in ("X", "Y") or set(opts) - allowed or opts.get("source", "stage") not in ("stage", "draft")
            or opts.get("detect", "no") not in ("yes", "no")
            or opts.get("compare", "no") not in ("yes", "no")
            or (action == "move_stage" and opts.get("direction") not in DIRECTIONS)):
        raise ValueError("Specify a direction and valid settings for a single motor operation.")
    for prop in ("steps", "speed"):
        if prop in opts and any(a+"_"+prop in opts for a in "xy"):
            raise ValueError("Use either shared settings or individual settings per motor.")
    for key, value in opts.items():
        if key.endswith("steps") and (not value.isascii() or not value.isdigit()
                                      or not 1 <= int(value) <= MAX_EXTENT):
            raise ValueError(f"Choose a whole distance from 1 to {MAX_EXTENT} steps.")
        if key.endswith("speed") and not .008 <= float(value) <= .1:
            raise ValueError("Select a speed from 0.008 to 0.1 rev/s for supervised motion.")


def resolve(window, action, edits, mapping=None, previous=()):
    opts = dict(edits)
    validate_options(action, opts)
    old = {m.axis: m for m in previous} if opts.get("source") == "draft" else {}
    if opts.get("source") == "draft" and not old:
        raise ValueError("That draft expired. Review the current Stage settings.")
    axes = [("X", 1), ("Y", 1)]
    if action == "move_stage":
        name = opts["direction"]
        axis, sign = DIRECTIONS[name]
        if mapping and name.islower():
            axis, sign = mapping.command(axis, sign)
        axes = [(axis, sign)]
    values = stage_settings(window)
    moves = []
    for axis, sign in axes:
        base = old.get(axis)
        prefix = axis.lower()+"_"
        n = float(opts.get(prefix+"steps", opts.get("steps",
                  abs(base.amount) if base else values[axis]["steps"])))
        speed = float(opts.get(prefix+"speed", opts.get("speed",
                      base.speed if base else values[axis]["rev_s"])))
        if not n.is_integer() or not 1 <= n <= MAX_EXTENT:
            raise ValueError(f"Stage {axis} has {n:g} steps. Choose 1 to {MAX_EXTENT} whole positive steps.")
        if (action in ("calibrate_axes", "retest_axes") and not base
                and opts.get("source") != "stage" and "steps" not in opts and prefix+"steps" not in opts):
            n = min(n, DEFAULT_PROBE_LIMIT)
        if not isfinite(speed) or speed < .008:
            raise ValueError(f"Check Stage {axis} speed. Choose at least 0.008 rev/s.")
        compare = opts.get("compare", "yes" if base and base.compare else "no") == "yes"
        limited = speed > .1 or bool(base and base.limited and "speed" not in opts and prefix+"speed" not in opts)
        detect = opts.get("detect", "no") == "yes"
        if detect and compare:
            raise ValueError("Choose either a local image comparison or a detector check after motion.")
        moves.append(Move(axis, sign*int(n), min(speed, .1), limited, compare, detect))
    return tuple(moves)


def shift_estimate(before, after):
    """Return only aggregate measurements. Never infer the saved orientation."""
    import numpy as np
    from .trial import displacement
    if np.array_equal(before, after):
        return dict(status="identical frames, verify live feed")
    vector = displacement(before, after)
    if vector is None:
        return dict(status="insufficient matching features")
    x, y = (round(float(v)*100, 2) for v in vector)
    return dict(status="estimated feature motion", right_percent=x, down_percent=y)
