"""A straight leg in view coordinates. All endpoints are reviewed motor counts."""
from dataclasses import dataclass
import math
import re

from . import framing
from .chip_scan import ChipPlan, UncertainView
from .scan_files import ALL, MIXED, LABELS
from .motion_draft import DIRECTIONS, stage_settings


@dataclass(frozen=True)
class Line:
    direction: str
    mode: str
    steps: int
    increment: int
    speed: float
    overlap: int
    chip: ChipPlan | None
    detector: object
    label: str
    saving: str = MIXED

    @property
    def logical(self):
        return DIRECTIONS[self.direction]

    @property
    def scan(self):
        return self.detector is not None or self.mode in ('edge', 'base')

    def motor(self, axes):
        axis, sign = self.logical
        return axes.command(axis, sign*self.steps)

    def describe(self, axes):
        raw, amount = self.motor(axes)
        target = dict(frame="One frame", leg="Continue", edge="Line to first edge",
                      base="Line to full off-chip field")[self.mode]
        saving = (f" · {self.label} · {LABELS[self.saving]}" if self.detector is not None else
                  " · photos only · save all" if self.scan else "")
        overlap = f" · {self.overlap}% overlap" if self.mode != "leg" or self.scan else ""
        return (f"{target} {self.direction}{overlap}{saving} · {raw} {amount:+} steps max "
                f"at {self.speed:g} rev/s")


def plan(panel, scope, side, mode, detect, rate, rgb, steps=0):
    if side not in ("left", "right", "up", "down") or mode not in ("leg", "frame", "edge", "base"):
        raise ValueError("Which direction should I use, left, right, up or down?")
    if type(steps) is not int or not 0 <= steps <= 20000:
        raise ValueError("Choose a distance up to 20,000 steps.")
    axis, sign = DIRECTIONS[side]
    motor, signed = panel.axes.active().command(axis, sign)
    i = "XY".index(motor)
    mc = panel.host.autoscan_tab.mc()
    distance = signed*((scope.high if signed > 0 else scope.low)[i] - (mc.get_x(), mc.get_y())[i])
    if distance <= 0 or steps > distance:
        raise ValueError("That direction needs more verified clearance.")
    settings = stage_settings(panel.host)[motor]
    pitch = settings["steps"]
    if not float(pitch).is_integer() or pitch < 1:
        raise ValueError("Use whole positive steps in Stage.")
    speed = max(.008, min(.4, round(settings["rev_s"]*rate, 5)))
    if not .008 <= settings["rev_s"] or not .008 <= speed <= .4:
        raise ValueError("Check the current Stage speed.")
    draft = panel.scan_chat.fresh()
    chip = None
    if mode in ("edge", "base"):
        if rgb is None:
            raise ValueError("Sample bare chip in hands-free setup before finding a line end.")
        chip = ChipPlan(rgb, mode).validate()
    detector, label = None, ""
    if detect or (chip and panel.host.A_Eye_Tab.pipeline._model is not None):
        detector, label = draft.detector(panel.host.A_Eye_Tab.pipeline)
        if detector is None or detector._model is None:
            raise ValueError("Select a detector in Find before saving hits along the way.")
    overlap = getattr(panel.scan_chat.draft, "overlap", draft.overlap)
    return Line(side, mode, steps or min(distance, 20000), min(6000, int(pitch)), speed,
                overlap, chip, detector, label, draft.saving if detector else ALL)


class LineRoute:
    """Shared optical progress for a single move and a detector-enabled pass."""
    row = 0
    blank = False
    last_overlap = None
    speed_factor = 1.

    def __init__(self, line):
        self.line = line
        self.remaining = line.steps
        self.distance = 0.
        self.rate = None
        self.previous = None
        self.last_steps = 0
        self.keep = True
        self.reason = ""
        self.checks = 0

    def observe(self, frame):
        try:
            return self.advance(frame)
        except ValueError as error:
            raise UncertainView(str(error)) from error

    def finish(self, reason):
        self.reason = reason
        self.keep = True
        return ()

    def advance(self, frame):
        line = self.line
        self.checks += 1
        if self.checks >= 10000:
            raise ValueError("Too many image checks.")
        axis, sign = line.logical
        self.last_overlap = None
        if line.chip:
            mask = line.chip.mask(frame)
            if axis == "Y":
                mask = mask[::-1].T
            if sign < 0:
                mask = mask[:, ::-1]
            fraction = mask.mean()
            if self.previous is None and fraction < .08:
                raise ValueError("No chip at start.")
            self.blank = fraction < .02
            strip = round(mask.shape[1]*.15)
            if self.blank or (line.mode == "edge" and fraction < .86 and
                              mask[:, -strip:].mean() < .18 and mask[:, :strip].mean() > .35):
                return self.finish("Line boundary reached.")
        amount = min(line.increment, self.remaining)
        target = 1 - line.overlap/100
        self.keep = self.previous is None
        if self.previous is not None:
            progress = framing.progress(self.previous, frame, axis, sign)
            self.rate = progress/self.last_steps
            self.distance += progress
            if self.distance >= 1:
                raise ValueError("Field overlap lost. Use a smaller Stage increment.")
            if self.distance >= target:
                self.last_overlap = 1 - self.distance
                if line.mode == "frame":
                    return self.finish(f"One frame reached. Estimated overlap {self.last_overlap:.1%}.")
                self.distance = 0.
                self.keep = True
            amount = min(amount, max(1, math.ceil((target-self.distance)*self.last_steps/progress)))
        if line.increment > 1000:
            amount = min(amount, max(1, int(.23/self.rate)) if self.rate else 1000)
        if not amount:
            return self.finish("Travel limit reached." if line.mode == "leg" else
                               "Travel limit reached before the requested field or edge.")
        self.speed_factor = framing.approach_factor(target-self.distance)
        self.previous = frame.copy()
        self.last_steps = amount
        self.remaining -= amount
        return ((axis, sign*amount),)

    def run(self, worker, axes):
        while True:
            worker.halt.wait(.23)
            worker.guard()
            moves = self.observe(worker.read_frame())
            if not moves:
                if "before the requested" in self.reason:
                    raise ValueError(self.reason)
                return self.reason
            motor, steps = axes.command(*moves[0])
            worker.approach_factor = self.speed_factor
            worker.progress.emit(f"Moving {self.line.direction} · {self.line.steps-self.remaining} / {self.line.steps}")
            while steps:
                chunk = max(-10, min(10, steps))
                worker.move(motor, chunk)
                steps -= chunk


def shortcut(words):
    """Only whole, unambiguous follow-ups. Leave questions and compound requests to the model."""
    phrase = " ".join(words.casefold().strip().rstrip(".!?").split())
    phrase = re.sub(r"^(?:(?:can you|could you|would you|please|now|just) )+", "", phrase).removesuffix(" please")
    if phrase in ("faster", "speed up", "go faster", "a bit faster", "slower", "slow down", "go slower", "a bit slower"):
        return ("slower" if "slow" in phrase else "faster", "")
    if re.fullmatch(r"(?:activate|enable|turn on) flake (?:finding|detection) and save (?:the )?(?:found |foudn )?flakes (?:along|on) the way", phrase):
        return "detect", ""
    if phrase in ("turn off flake finding", "stop finding flakes", "disable flake detection"):
        return "no_detect", ""
    direction = r"(left|right|up|down)"
    match = re.fullmatch(r"(?:keep (?:going|moving)|continue)(?: "+direction+r")?", phrase)
    if match:
        return "leg", match[1] or ""
    match = re.fullmatch(r"(?:move|go|advance)(?: "+direction+r")? (?:by )?(?:one |a |1 )?frame(?: "+direction+r")?", phrase)
    if match and not (match[1] and match[2]):
        return "frame", match[1] or match[2] or ""
    match = re.fullmatch(r"(?:scan|go)(?: "+direction+r")? (?:to|until) (?:the )?end of (?:the |this )?line", phrase)
    if match or phrase == "finish the line":
        return "line", (match[1] or "") if match else ""
    if phrase in ("first edge", "the first edge", "one chip"):
        return "edge", ""
    if phrase in ("full off-chip frame", "full base frame", "multiple chips", "all chips"):
        return "base", ""
    match = re.fullmatch(r"(?:(?:go|move) )?"+direction, phrase)
    if match:
        return "direction", match[1]
    return None


class FollowUps:
    """Short follow-ups belong to this voice session, never to another stage."""
    def __init__(self, voice):
        self.voice = voice
        self.p = voice.p
        self.last = self.waiting = None
        self.detect = False
        self.factor = 1.

    def completed(self, job):
        mc = self.p.host.autoscan_tab.mc()
        self.last = None
        if (not job.ok or job.halt.is_set() or not job.executed or job.search or job.smart or job.sweep
                or job.probe or job.mc is not mc or not self.voice.valid() or not job.voice_permit):
            return
        directions = {(a, n > 0) for a, n in job.executed}
        if len(directions) != 1:
            return
        raw, positive = directions.pop()
        for side in ("left", "right", "up", "down"):
            if self.p.axes.active().command(*DIRECTIONS[side]) == (raw, 1 if positive else -1):
                self.last = (mc.revision, side)

    def previous(self):
        if self.last and self.last[0] == self.p.host.autoscan_tab.mc().revision:
            return self.last[1]
        return ""

    def speed(self, faster):
        from dataclasses import replace
        p = self.p
        job, scan = p.travel.active, p.host.autoscan_tab.worker
        if job or scan:
            if not getattr(job or scan, "voice_permit", None):
                return "This operation has its own speed controls."
            if scan:
                changed = scan.restore_speed() if faster else scan.reduce_speed(scan.speeds())
                if not changed:
                    return "At the reviewed speed limit or stopping."
                a, b = scan.speeds()
                return f"Next scan moves at {a:g} and {b:g} rev/s."
            if job.motion_cancelled():
                return "Motion is ending."
            if not faster:
                return job.slow_down()
            job.speed = min(job.reviewed_speed, round(job.speed*1.25, 5))
            return f"Remaining moves capped at {job.speed:g} rev/s."
        if p.pending and p.pending[0] == "voice_line":
            line = p.pending[3]
            speed = min(.4, max(.008, round(line.speed*(1.25 if faster else .8), 5)))
            self.offer(replace(line, speed=speed))
            return f"Revised preview at {speed:g} rev/s. Check the new code."
        if p.pending:
            return None  # Let the model revise its existing structured draft.
        self.factor = min(10., max(.02, self.factor*(1.25 if faster else .8)))
        return "Next line or frame preview uses adjusted speed. Check its rev/s before approving."

    def offer(self, line):
        from time import monotonic
        from .agent_actions import state_key
        self.waiting = None
        self.p.dismiss()
        self.p.pending = ("voice_line", state_key(self.p.host), monotonic()+60, line, 0)
        self.p.line("App", line.describe(self.p.axes.active()))
        self.voice.refresh()

    def propose(self, mode, side="", detect=False, steps=0):
        from time import monotonic
        p = self.p
        if not self.voice.valid():
            raise ValueError("Set up hands-free XY before requesting a line.")
        if p.host.autoscan_tab.worker or p.travel.active or p.travel.smart.ticket:
            raise ValueError("The current operation stays within its approved path. No extension queued.")
        side = side or self.previous()
        if not side:
            p.dismiss()
            self.waiting = (mode, detect, steps, monotonic()+60, p.axes.position())
            return "Which direction for this request? Say left, right, up or down."
        line = plan(p, self.voice.scope, side, mode, detect or self.detect,
                    self.factor, self.voice.rgb, steps)
        self.offer(line)
        return line.describe(p.axes.active())

    def handle(self, command, side):
        from time import monotonic
        p = self.p
        if command in ("faster", "slower"):
            return self.speed(command == "faster")
        if command == "direction":
            if not self.waiting:
                return None
            mode, detect, steps, until, position = self.waiting
            self.waiting = None
            if monotonic() >= until or p.axes.position() != position:
                return "Direction request expired. Ask again."
            return self.propose(mode, side, detect, steps)
        self.waiting = None
        if command in ("edge", "base"):
            if p.pending and p.pending[0] == "voice_line" and p.pending[3].chip:
                prior = p.pending[3]
                return self.propose(command, prior.direction, self.detect, prior.steps)
            return None
        if command in ("detect", "no_detect"):
            self.detect = command == "detect"
            scan = p.host.autoscan_tab.worker
            if scan or p.travel.active:
                if scan and scan.pipeline._model is not None and self.detect:
                    return "This scan already checks and saves candidate fields."
                return "Changed for the next reviewed line. The current operation stays unchanged."
            if self.detect and p.host.A_Eye_Tab.pipeline._model is None:
                p.dismiss()
                return "Select a detector in Find. I won't start a photos-only pass for this request."
            if p.pending and p.pending[0] == "voice_line":
                prior = p.pending[3]
                return self.propose(prior.mode, prior.direction, self.detect, prior.steps)
            p.dismiss()
            if self.detect:
                return self.propose("leg", self.previous(), True)
            return "Automatic hit saving for frame moves off."
        if command == "line":
            command = getattr(p.scan_chat.draft, "boundary", "base")
            if not side and not self.previous():
                side = "left" if p.axes.corner().endswith("right") else "right"
        return self.propose(command, side)

    def hear(self, words):
        from PyQt5.QtWidgets import QApplication
        item = shortcut(words)
        if not item:
            self.waiting = None
            return False
        if (QApplication.activeModalWidget() or QApplication.activePopupWidget()
                or self.p.native.busy and item[0] not in ("slower", "faster")):
            return False
        from .agent_actions import state_key
        from time import monotonic
        pending = self.p.pending
        if pending and (pending[2] <= monotonic() or pending[1] != state_key(self.p.host)):
            self.p.dismiss()
            self.p.line("App", "Old preview expired or settings changed. Request a new route.")
            return True
        try:
            result = self.handle(*item)
        except ValueError as exc:
            self.p.dismiss()
            result = str(exc)
        if result is None:
            return False
        if not self.p.pending or self.p.pending[0] != "voice_line":
            self.p.line("App", result)
            if self.p.native.browser_speech:
                self.p.native.browser_voice.show_route(result)
        return True
