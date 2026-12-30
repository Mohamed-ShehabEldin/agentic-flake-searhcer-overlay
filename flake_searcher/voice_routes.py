"""Local route review. No model or transcript is trusted with a travel budget."""
from dataclasses import dataclass, replace
from threading import Event
from time import monotonic

from .chip_scan import ChipPlan
from .motion_controller import MotionBusyError
from .scan_edits import validate_plan
from .scan_memory import return_target
from .stage_map import CornerSearch, seek_axes, MAX_SEARCH_INCREMENT


@dataclass(frozen=True)
class Permit:
    connection: object
    z: int
    low: tuple
    high: tuple
    deadline: float
    revoked: Event
    adaptive: bool = False

    def contains(self, point):
        return all(lo <= value <= hi for lo, value, hi in zip(self.low, point, self.high))

    def restrict(self, start, delta):
        end = tuple(a+b for a, b in zip(start, delta))
        if not self.contains(start) or not self.contains(end):
            raise ValueError("Outside the cleared area. Request a shorter route.")
        return Permit(self.connection, self.z, tuple(map(min, start, end)), tuple(map(max, start, end)),
                      self.deadline, self.revoked, self.adaptive)

    def check(self, mc, axis, steps):
        # Called inside the serial transaction, including after the speed ACK.
        x, y = mc.get_x(), mc.get_y()
        if (self.revoked.is_set() or monotonic() >= self.deadline or mc.connection_id is not self.connection
                or mc.get_z() != self.z or axis not in ("X", "Y") or not self.contains((x, y))
                or not self.contains((x + (steps if axis == "X" else 0), y + (steps if axis == "Y" else 0)))):
            raise MotionBusyError("Voice approval ended or travel exceeds the reviewed area.")


@dataclass(frozen=True)
class Route:
    label: str
    permit: Permit
    chip: ChipPlan | None = None
    search: CornerSearch | None = None
    binding: object = None

    def verify_capture(self, panel):
        if self.chip:
            try:
                frame = panel.host.image_frame_manager.get_screenshot()
            except Exception as exc:
                raise ValueError("Microscope capture unavailable.") from exc
            if self.chip.mask(frame).mean() < .08:
                raise ValueError("Too little matching chip. Check the live view and resample.")


def chip_reference(rgb):
    if rgb is None:
        raise ValueError("Select bare chip in hands-free setup for this request.")
    return rgb


def review(panel, offer, scope, rgb):
    action, _, _, args, number = offer
    scan = panel.host.autoscan_tab
    mc, axes = scan.mc(), panel.axes.active()
    start = mc.get_x(), mc.get_y()
    chip = search = binding = None
    if action == "voice_line":
        raw, amount = args.motor(axes)
        delta = (amount, 0) if raw == "X" else (0, amount)
        return Route(args.describe(axes), scope.restrict(start, delta), args.chip, binding=args)
    if action == "axis_setup" and panel.axes.proposal:
        op, value, position = binding = panel.axes.proposal
        if panel.axes.position() != position:
            raise ValueError("Motor settings changed.")
        if op == "move" and value.axis in ("X", "Y") and value in panel.axes.current_moves():
            delta = (value.amount, 0) if value.axis == "X" else (0, value.amount)
            label = f"Move at {value.speed:g} rev/s"
            if value.compare:
                label += " · compare views"
            if value.detect:
                label += " · check detector"
        elif op == "corner":
            chip = ChipPlan(chip_reference(rgb)).validate()
            raw = dict(axes.command(a, sign) for a, sign in seek_axes(value))
            delta = tuple((scope.high[i] if raw[a] > 0 else scope.low[i]) - start[i]
                          if a in raw else 0 for i, a in enumerate("XY"))
            if any(a in raw and not delta[i] for i, a in enumerate("XY")):
                raise ValueError("No clearance in the search direction.")
            stage = panel.host.manual_tab
            boxes = [getattr(stage, a+"_angle_bx") for a in "xy"]
            increments = tuple(b.value() if b.property("stepEdited") else MAX_SEARCH_INCREMENT for b in boxes)
            if not all(float(n).is_integer() for n in increments):
                raise ValueError("Use whole Stage increments.")
            speeds = tuple(getattr(stage, a+"_speed_bx").value() for a in "xy")
            search = CornerSearch(chip, axes, value, increments=tuple(map(int, increments)),
                                  limits=tuple(max(1, abs(n)) for n in delta), speeds=speeds)
            label = f"Find {value} · max · " + " then ".join(
                f"{a} ≤{search.increments[a]} at {search.speeds[a]:g} rev/s" for a in raw)
        else:
            return None
    elif action in ("scan", "seek_edge", "seek_base"):
        chat = panel.scan_chat
        single = action != "scan"
        if single:
            draft = chat.fresh()
            motor, sign = axes.command("X", 1 if draft.step_x > 0 else -1)
            i = "XY".index(motor)
            remaining = sign*((scope.high if sign > 0 else scope.low)[i] - start[i])
            if remaining < 1:
                raise ValueError("No clearance for this line.")
            draft = replace(draft, boundary=action.split("_")[1], x_limit=min(draft.x_limit, remaining))
        else:
            if (chat.operation != "start" or not chat.preview or chat.token != chat.current_key()
                    or not chat.draft or chat.draft.axes != axes):
                return None
            draft = chat.draft
            binding = chat.preview
        d = validate_plan(draft)
        if d.smart:
            chip = ChipPlan(chip_reference(rgb), d.boundary, d.step_x, d.step_y, d.x_limit,
                            0 if single else d.y_limit, gap=d.gap, vertical=d.vertical,
                            overlap=d.overlap if d.framing else None).validate()
            dx = chip.width if chip.dx > 0 else -chip.width
            dy = chip.height if chip.dy > 0 else -chip.height
            end = "first edge" if d.boundary == "edge" else f"{d.gap} full base frame(s)"
            first = "vertical" if d.vertical else "horizontal"
            framing = f"{d.overlap}% overlap" if d.framing else "fixed pitch"
            label = ("One line" if single else "Smart scan") + (
                f" · {first} · {end} · {framing} · save all · {d.sx:g} rev/s · max")
        else:
            dx, dy = (d.nx-1)*d.step_x, (d.ny-1)*d.step_y
            saving = "save all" if d.save_all or d.trial_only or d.photos_only else "save hits"
            label = f"Grid {d.nx} × {d.ny} · {saving} · view X/Y {d.sx:g}/{d.sy:g} rev/s"
        if not single:
            label = f"{chat.name} · {label}"
        raw = dict([axes.command("X", dx), axes.command("Y", dy)])
        delta = raw["X"], raw["Y"]
    elif action in ("origin", "visit", "smart_visit"):
        _, delta = return_target(scan, number)
        if action == "smart_visit":
            from .smart_go import reference
            binding = reference(scan, number)
            if not binding or binding.region != panel.host.image_frame_manager.region():
                raise ValueError("Smart Go needs the original saved field and capture area.")
        label = ("Smart Go" if action == "smart_visit" else "Return") + (
            f" to candidate {number}" if number else " to scan start") + " · X first · 0.1 rev/s"
    elif action == "smart_adjust":
        check, _, delta, _ = args
        label = f"Candidate {check.number} correction {check.adjustments+1} · X first · 0.1 rev/s"
    elif action == "raw_xy":
        x, y, speed = args
        delta = x-start[0], y-start[1]
        label = f"To counts ({x}, {y}) · X first · {speed:g} rev/s"
    else:
        return None
    if action in ("raw_xy", "visit", "origin", "smart_visit") and sum(map(abs, delta)) > 20000:
        raise ValueError("Over 20,000 steps. Request a shorter leg.")
    label += f" · motor steps X {delta[0]:+}, Y {delta[1]:+}"
    return Route(label, scope.restrict(start, delta), chip, search, binding)
