"""A supervised scan draft. Parsing and preview never move the stage or change Find."""
from collections import deque
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from time import monotonic
import re
from uuid import uuid4

from .agent import STARTERS, starter_path, local_motion
from .agent_actions import ScanPlan, apply_action, state_key
from .scan_alerts import MODES
from .lab_guide import MATERIALS, KINDS
from .library import EXAMPLE_KEYS, public_label, display_name, library_root
from .pipeline import AutoScanPipeline
from .trial import advice
from .field_dialogue import field_request
from .scan_memory import navigation
from .stage_map import Axes, CORNERS, EDGES, route_description
from .scan_edits import local_edit, revise, settings, validate_plan


class UnknownEdit(ValueError):
    """A language model may be able to interpret this unrecognized phrasing."""


def scan_request(message):
    """Return the requested settings, including an empty string for a bare request."""
    text = message.lower().strip(" .!?")
    if re.search(r"\b(edge|boundary|until|stop|not|never|don't|instead|if|unless|status)\b", text):
        return None
    text = re.sub(r"\b(?:by |with |until )?(?:a )?full (?:non-chip |base )?frame\b", "", text).strip()
    text = re.sub(r"^(?:maybe |please |can you |could you |would you |i want to |let's )+", "", text)
    text = re.sub(r"\b(smart|regular|trial|tiny) (horizontal|vertical) scan\b", r"\2 \1 scan", text)
    match = re.fullmatch(r"(?:(?:start|do|run|begin|set up|prepare) )?(?:a |an |the )?"
                         r"(?:(\d{1,3}\s*(?:x|by|×)\s*\d{1,3}) )?"
                         r"(?:(horizontal|vertical) )?(?:(quick|regular|default|tiny|small|trial|test|smart(?: zigzag)?|zigzag) )?scan(?:ning)?(?: (.*))?", text)
    if match:
        rest = " ".join(filter(None, match.groups()))
        if not re.match(r"(?:results?|folder|updates?|alerts?|progress|speed|summary)\b", rest):
            return rest
    return None


def new_destination():
    name = datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + "-" + uuid4().hex[:4]
    return library_root() / "scans" / name


@dataclass(frozen=True)
class QuickScan:
    axes: Axes | None = None
    corner: str = ""
    framing: bool = True
    overlap: int = 15
    save_all: bool | None = None  # None keeps previews of misses
    mode: str = "base"
    boundary: str = "base"
    gap: int = 1
    x_limit: int = 10000
    y_limit: int = 10000
    trial_only: bool = False
    material: str = ""
    kind: str = ""
    objective: int = 0
    photos_only: bool = False
    nx: int = 2
    stage_pitch: tuple[int, int] | None = None
    initial_rates: tuple[float, float] | None = None
    pitch_x: int | None = None
    sx: float = .1
    ny: int = 2
    pitch_y: int | None = None
    sy: float = .1
    zigzag: bool = True
    vertical: bool = False
    destination: Path = field(default_factory=new_destination)

    @property
    def saving(self):
        from .scan_files import mode_for, ALL
        return ALL if self.photos_only or self.trial_only else mode_for(self.save_all)

    @property
    def smart(self):
        return self.mode == "base" and not self.trial_only

    @property
    def dx(self):
        if self.pitch_x is not None:
            return self.pitch_x
        default = self.stage_pitch[0] if self.stage_pitch else (6000 if self.smart else 10)
        return min(default, self.x_limit) if self.smart else default

    @property
    def dy(self):
        if self.pitch_y is not None:
            return self.pitch_y
        default = self.stage_pitch[1] if self.stage_pitch else (6000 if self.smart else 10)
        return min(default, self.y_limit) if self.smart else default

    @property
    def step_x(self):
        return -self.dx if self.corner.endswith("right") else self.dx

    @property
    def step_y(self):
        return -self.dy if (self.mode == "base" or self.axes) and not self.corner.startswith("bottom") else self.dy

    def values(self):
        return self.nx, self.dx, self.sx, self.ny, self.dy, self.sy

    def validate(self):
        for n, steps, speed in ((self.nx, self.dx, self.sx), (self.ny, self.dy, self.sy)):
            if not (1 <= n <= 100 and 1 <= steps <= 6000 and .008 <= speed <= .4):
                raise ValueError("Use 1–100 fields per axis, 1–6000 steps and 0.008–0.4 rev/s.")
        return self

    def grid_defaults(self):
        if self.initial_rates and self.mode == "base":
            return dict(sx=self.initial_rates[0], sy=self.initial_rates[1], initial_rates=None)
        return {}

    def edit(self, message):
        text = message.casefold().strip(" !?.").replace("×", "x").replace("‑", "-")
        if text in ("use defaults", "use default settings", "defaults"):
            return replace(self, mode="base", framing=True, overlap=15, save_all=None, boundary="base", gap=1, x_limit=10000, y_limit=10000, trial_only=False, vertical=False, nx=2, ny=2, pitch_x=None, pitch_y=None, sx=.1, sy=.1, zigzag=True)
        if text in ("slower", "slow down", "a little slower", "slow down a bit"):
            return replace(self, initial_rates=None, sx=max(.008, round(self.sx*.8, 3)), sy=max(.008, round(self.sy*.8, 3)))
        if text in ("more overlap", "increase overlap"):
            return replace(self, pitch_x=max(1, round(self.dx*.8)), pitch_y=max(1, round(self.dy*.8)))
        if text in ("current", "current model", "use current model", "use the loaded model"):
            return replace(self, material="", kind="", objective=0, photos_only=False)
        if text in ("regular", "regular scan", "fixed grid"):
            return replace(self, mode="grid", trial_only=False, **self.grid_defaults())
        if text in ("smart", "smart scan", "full frame", "smart zigzag", "zigzag"):
            return replace(self, mode="base", trial_only=False, sx=min(self.sx, self.sy), sy=min(self.sx, self.sy), zigzag=True)
        if text in ("for photos only", "photos only", "save only", "without a detector", "no detector", "just photos"):
            return replace(self, material="", kind="", objective=0, photos_only=True)
        if text in ("", "please", "review plan", "review scan", "yes",
                    "ok", "okay", "confirm", "start", "go ahead", "proceed", "start it"):
            return self
        orientation = re.search(r"\b(horizontal|vertical)(?:ly)?(?: first)?\b", text)
        if orientation:
            text = (text[:orientation.start()] + " " + text[orientation.end():]).strip()
            self = replace(self, vertical=orientation[1] == "vertical")
            if re.search(r"\b(horizontal|vertical)(?:ly)?\b", text):
                raise ValueError("Choose horizontal or vertical first.")
            if text in ("", "please", "photos only", "for photos only", "current model"):
                return self.edit(text)
        style = re.search(r"\b(regular|smart|tiny|trial|test|small|quick|default|zigzag)\b", text)
        if style:
            text = re.sub(r"\b(regular|smart|tiny|trial|test|small|quick|default|zigzag)\b", " ", text).strip()
            if style[0] == "regular":
                self = self.edit("regular")
            elif style[0] in ("trial", "tiny", "test", "small"):
                self = replace(self, trial_only=True, nx=2, ny=2)
            else:
                self = self.edit("smart")
            if text in ("", "please", "photos only", "for photos only"):
                return self.edit(text)
        text = re.sub(r"\b(mono|few|single)-layer\b", r"\1 layer", text)
        text = re.sub(r"\bmono layer\b", "monolayer", text)
        text = re.sub(r"\bh b n\b", "hbn", text)
        text = re.sub(r"\bfive (?:times|x)\b", "5x", text)
        text = re.sub(r"\b(?:one )?hundred (?:times|x)\b", "100x", text)
        text = re.sub(r"(\d+)x\s+(?=\d+\s*(?:by|x)\s*\d)", r"\1 times ", text)
        changes = {}
        text, photos = re.subn(r"\bphotos only\b", " ", text)
        for name, options in (("material", MATERIALS), ("kind", KINDS)):
            terms = set()
            for term, value in options.items():
                text, count = re.subn(r"\b" + re.escape(term) + r"\b", " ", text)
                if count:
                    terms.add(value)
            if len(terms) > 1:
                raise ValueError("Choose one target for this scan, or load two detectors in Find.")
            if terms:
                changes[name] = terms.pop()
                changes["photos_only"] = False
        if changes.get("material", self.material) != self.material and self.material and "kind" not in changes:
            changes["kind"] = ""

        def take(pattern):
            nonlocal text
            matches = list(re.finditer(pattern, text))
            if len(matches) > 1:
                raise ValueError("Give one value per setting. You can also use Edit.")
            if matches:
                m = matches[0]
                text = text[:m.start()] + " " + text[m.end():]
                return m

        grid = take(r"(?<![.\w+-])(\d{1,3})\s*(?:x|by)\s*(\d{1,3})\b")
        if grid:
            changes.update(self.grid_defaults())
            changes.update(mode="grid", trial_only=False, nx=int(grid[1]), ny=int(grid[2]))
        objective = take(r"(?<![.\w+-])(\d{1,3})\s*(?:x|times)\b")
        if objective:
            if not int(objective[1]):
                raise ValueError("Choose a positive objective, for example 5×.")
            changes.update(objective=int(objective[1]), photos_only=False)
        steps = take(r"(?<![.\w+-])(\d{1,4})\s*(?:motor )?steps?\b")
        if steps:
            changes.update(pitch_x=int(steps[1]), pitch_y=int(steps[1]))
        speed = take(r"(?<![.\w+-])(0?\.\d{1,3}|\d+)\s*(?:rev/s|rps|revolutions? per second)\b")
        if speed:
            changes.update(initial_rates=None, sx=float(speed[1]), sy=float(speed[1]))
        leftover = re.sub(r"\b(?:it|make|use|switch|change|to|at|for|the|a|an|of|and|on|with|"
                          r"please|instead|grid|objective|frames|fields|flakes?|graphene|speed|"
                          r"good|as|model|i|want|look|find|both|axes)\b", "", text)
        if photos:
            if photos > 1 or {"objective", "material", "kind"} & changes.keys():
                raise ValueError("Choose either photos only or a detector.")
            changes.update(photos_only=True, objective=0, material="", kind="")
        if leftover.strip(" ,") or not changes:
            raise UnknownEdit("I couldn't apply that change. Try “graphene gate”, “3 by 2”, "
                             "“20 steps”, “0.05 rev/s” or “100x”.")
        return replace(self, **changes).validate()

    def detector(self, active):
        """Use a pinned detector as-is, or a temporary matching bundled detector."""
        if self.photos_only:
            return AutoScanPipeline(), "Photos only · no detector"
        if not self.material and not self.kind and not self.objective and active._model is not None:
            labels = [display_name(path) for path in (active.active_path, active.second_path) if path]
            name = " + ".join(labels) or "Loaded detector"
            from .local_detector import ViewSettings
            if active.view != ViewSettings():
                name += f" · View {active.view.label}"
            return copy(active), name
        material, kind = self.material, self.kind
        if active.active_path and not material:
            key = EXAMPLE_KEYS.get(Path(active.active_path))
            if key in STARTERS:
                material = "Graphene" if key.startswith("gr-") else "hBN"
                kind = kind or key.split("-")[1].replace("good_for_gate", "gate")
        if not material:
            return None, "What are you looking for? Choose graphene, hBN or photos only, or name your target."
        if material in ("Graphene", "hBN") and not kind:
            return None, ("Monolayer graphene, few-layer or gate?" if material == "Graphene"
                          else "Thin hBN or hBN for a gate?")
        choices = []
        for key, label in STARTERS.items():
            magnification = int(key.split("-")[-1][:-1])
            if (label.startswith(f"{material} {kind} ·") and
                    (not self.objective or self.objective == magnification)
                    and starter_path(key).is_file()):
                choices.append((magnification, key))
        if not choices:
            target = " ".join(filter(None, (material, kind, f"{self.objective}×" if self.objective else "")))
            return None, f"No bundled detector for {target}. Choose a trusted model or change the target."
        _, key = min(choices)
        pipeline = AutoScanPipeline()
        pipeline.load_model_from_path(starter_path(key))
        return pipeline, STARTERS[key] + " · starter"

    def summary(self, name, ready, alerts):
        from .scan_files import LABELS
        saving = LABELS[self.saving]
        def pair(x, y):
            return f"{x:g}" if x == y else f"X {x:g}, Y {y:g}"
        try:
            folder = "~/" + self.destination.relative_to(Path.home()).as_posix()
        except ValueError:
            folder = str(self.destination)
        units = "View " if self.axes else ""
        orientation = (route_description(self.corner, self.axes, self.step_x, self.step_y, self.vertical, self.zigzag) + "\n"
                       if self.axes else ("Motor Y first" if self.vertical else "Motor X first") +
                       " · View directions unverified\n")
        if self.corner in EDGES:
            orientation += "Starting partway along an edge may miss part of the chip.\n"
        if self.smart:
            orientation += (f"Smart Framing · {self.overlap}% overlap target\n"
                            if self.framing else "Fixed steps per field\n")
            turn = ("at the chip edge" if self.boundary == "edge" else
                    f"after {self.gap} full non-chip frame{'s' if self.gap > 1 else ''} (<2% chip)")
            return (f"{name}\n{orientation}Zigzag · turn {turn}\n"
                    f"{units}X {self.step_x:+}, Y {self.step_y:+} steps · {self.sx:g} rev/s\n"
                    f"Travel limits · X {self.x_limit}, Y {self.y_limit} steps\n"
                    f"Alerts {alerts} · {saving}\n"
                    f"{folder}\n"
                    "Verify the objective. Try 2 × 2 or preview the chip.")
        return (f"{name}\n{orientation}{self.nx} × {self.ny} fields · {'zigzag' if self.zigzag else 'return each pass'}\n"
                f"X {self.step_x:+}, Y {self.step_y:+} steps · {pair(self.sx, self.sy)} rev/s\n"
                f"{units}travel from start  X {(self.nx-1)*self.step_x:+}, Y {(self.ny-1)*self.step_y:+} steps\n"
                f"Alerts {alerts} · {saving}\n"
                f"{folder}\n"
                "Verify the objective, live view and clearance. Confirm below or tell me what to change.")


class ScanConversation:
    """Keep the editable draft separate from the time-limited start button."""

    def __init__(self, panel):
        self.panel = panel
        self.window = panel.host
        self.scan = self.window.autoscan_tab
        self.previous = None
        self.clear()

    def clear(self):
        self.draft = self.preview = self.operation = self.token = None
        self.full_grid = None
        self.until = 0
        self.past, self.future = deque(maxlen=20), deque(maxlen=20)

    def current_key(self):
        mc = self.scan.mc()
        return (self.panel.view_key(), getattr(mc, "connection_id", None), self.panel.alerts.mode,
                self.draft, self.operation, self.panel.axes.active(), self.panel.axes.corner())

    def public_state(self):
        if not self.draft or monotonic() >= self.until:
            return None
        data = settings(self.draft)
        data.update(coordinates="view" if self.draft.axes else "motor",
                    start_boundary=self.draft.corner or None,
                    can_undo=bool(self.past), can_redo=bool(self.future),
                    next_step=self.operation, full_grid=self.full_grid)
        if self.past:
            before = settings(self.past[-1][0])
            data["previous_values"] = {k: v for k, v in before.items() if data.get(k) != v}
        if self.preview and self.preview.active_path:
            data["proposed_detector"] = public_label(self.preview.active_path)
        return data

    def checked_corner(self, plan):
        corner = self.panel.axes.corner()
        return corner

    def fresh(self):
        from .motion_draft import stage_settings
        values = stage_settings(self.window)
        axes = self.panel.axes.active()
        x, y = [values[axes.command(a, 1)[0] if axes else a] for a in "XY"]
        speed = min(.4, x["rev_s"], y["rev_s"])
        from .scan_files import preference
        return QuickScan(axes=axes, corner=self.panel.axes.corner(), save_all=preference(self.scan.saving_mode()),
                         framing=self.scan.framing.isChecked(), overlap=self.scan.overlap.value(),
                         boundary="base" if self.scan.boundary.currentIndex() else "edge",
                         stage_pitch=tuple(int(v["steps"]) if float(v["steps"]).is_integer() else 0
                                           for v in (x, y)),
                         initial_rates=(min(.4, x["rev_s"]), min(.4, y["rev_s"])), sx=speed, sy=speed)

    def proposed(self, edits):
        updated = revise(self.draft or self.fresh(), edits)
        self.checked_corner(updated)
        return updated

    def revise(self, edits):
        try:
            updated = self.proposed(edits)
        except ValueError as exc:
            self.panel.say(f"{exc} Plan unchanged.")
            return
        self.prepare(updated=updated)

    def undo(self, redo=False):
        source, target = (self.future, self.past) if redo else (self.past, self.future)
        if not self.draft or not source:
            self.panel.say("No further scan edits in this draft.")
            return
        target.append((self.draft, self.full_grid))
        self.draft, self.full_grid = source.pop()
        self.prepare()

    def handle(self, text):
        phrase = text.lower().strip(" .!?")
        if self.draft and monotonic() >= self.until:
            self.clear()
        if self.draft:
            if phrase in ("cancel", "cancel scan", "cancel plan", "never mind", "forget it", "no"):
                self.clear()
                self.panel.say("Plan cancelled. No scan started.")
                return True
            if phrase in ("undo", "undo that", "undo last change", "revert", "redo", "redo that"):
                self.undo(phrase.startswith("redo"))
                return True
            if phrase in ("full scan", "use full plan", "back to the full plan") and self.full_grid:
                self.prepare(updated=replace(self.draft, nx=self.full_grid[0], ny=self.full_grid[1],
                                             trial_only=False))
                return True
            if phrase in ("try a tiny scan", "try a small scan", "tiny scan", "try 2x2", "try a trial",
                          "trial scan", "try 2 × 2", "try two by two", "try a 2x2"):
                self.trial()
                return True
            if phrase in ("edit", "change folder", "edit plan", "change settings"):
                self.edit_dialog()
                return True
            if phrase in ("review", "show plan", "show the plan", "what's the plan", "back to the scan",
                          "resume scan setup", "what are the settings", "what did we choose"):
                self.prepare()
                return True
            if phrase in ("why", "why that model", "why this model", "why 5x", "why these settings") and not self.panel.model_ready():
                self.panel.say("A named target uses the lowest matching starter unless you specify the "
                               "objective. Fresh plans start with Stage increments and a shared speed up to the slower axis. Try a small scan to "
                               "measure image shift. Say “review plan” to continue.")
                self.panel.suggest("Review plan", "Try a trial")
                return True
        elif self.follow_up(phrase):
            return True
        request = scan_request(text)
        if request is None and re.fullmatch(r"(?:(?:go|start|switch to|make it) )?(?:horizontal|vertical)(?:ly)?(?: first)?(?: please)?", phrase):
            request = phrase
        if request is None and not self.draft:
            return False
        if self.draft and request in ("trial", "tiny", "test", "small"):
            self.trial()
            return True
        if request is None and (field_request(text) or navigation(text, bool(self.scan.scan_counts))
                                or (phrase not in ("slower", "slow down", "slow down a bit", "a little slower")
                                    and local_motion(text))):
            return False
        if request is None and re.search(
                r"\b(?:status|stop|focus|training|train|move|folders?|list|check|inspect|connect|diagnostics|"
                r"found|alerts|load|test view|return to|missed|tell me|debug|take a look)\b", phrase):
            # Side questions and unrelated controls don't consume the draft.
            return False
        if phrase in ("start over", "new scan", "new plan"):
            self.clear()
            self.prepare()
            return True
        if request is None and phrase.startswith(("what ", "why ", "how ", "did ", "show ", "explain ")):
            if not self.panel.model_ready():
                return False
            self.panel.history.append({"user": text})
            self.panel.ask()
            return True
        return self.edit_message(phrase if request is None else request, text)

    def edit_message(self, command, text):
        base = self.draft or self.fresh()
        try:
            if command in ("use defaults", "use default settings", "defaults", "stage settings"):
                updated = replace(self.fresh(), material=base.material, kind=base.kind, objective=base.objective,
                                  photos_only=base.photos_only, destination=base.destination)
            else:
                updated = local_edit(base, command) or base.edit(command)
        except ValueError as exc:
            if isinstance(exc, UnknownEdit) and self.panel.model_ready():
                self.panel.history.append({"user": text})
                self.panel.ask()
            else:
                self.panel.say(str(exc) + (" Say “review plan” to resume." if self.draft else ""))
            return True
        self.prepare(updated=updated)
        return True

    def prepare(self, *, updated=None, grid=None):
        self.panel.dismiss()
        if self.scan.worker or self.panel.travel.active:
            self.clear()
            self.panel.say("Wait for current motion or scanning to finish.")
            return
        self.until = monotonic() + 180
        self.operation = self.preview = self.token = None
        try:
            candidate = updated or self.draft or self.fresh()
            candidate = validate_plan(candidate)
            corner = self.checked_corner(candidate)
            if candidate.corner and not corner:
                self.panel.say("This plan began at the " + candidate.corner +
                               ". Return to the scan start or find the boundary again. Say “new plan” to start here.")
                return
            candidate = replace(candidate, axes=self.panel.axes.active(), corner=corner)
            preview, name = candidate.detector(self.window.A_Eye_Tab.pipeline)
        except (ValueError, OSError) as exc:
            self.panel.say(str(exc) if isinstance(exc, ValueError) else "Could not read that detector.")
            return
        if self.draft and candidate != self.draft:
            self.past.append((self.draft, self.full_grid))
            self.future.clear()
        if grid is not None or not candidate.trial_only:
            self.full_grid = grid
        self.draft, self.preview = candidate, preview
        if self.preview is None:
            self.operation, button = "load", "Choose a detector…"
            self.panel.say(name)
            if not self.draft.material:
                self.panel.suggest("Graphene", "hBN", "Photos only")
            elif not self.draft.kind and self.draft.material == "Graphene":
                self.panel.suggest("Monolayer", "Few-layer", "Gate")
            elif not self.draft.kind and self.draft.material == "hBN":
                self.panel.suggest("Thin", "Gate")
            else:
                self.panel.suggest(*(["Undo"] if self.past else []), "Photos only")
        else:
            self.name = name
            ready = self.scan._controller_ready()
            self.operation, button = ("start", "Confirm and start scan") if ready else ("connect", "Connect stage…")
            alerts = MODES.get(self.panel.alerts.mode, "off")
            mc = self.scan.mc()
            trial = not self.draft.smart and max(self.draft.nx, self.draft.ny) <= 2
            heading = "Smart scan" if self.draft.smart else ("Fixed trial" if trial else "Regular scan")
            if ready:
                heading += f" · Start X {mc.get_x()}, Y {mc.get_y()}"
            if not trial:
                self.panel.trial_btn.setText(f"Try {min(2,self.draft.nx)} × {min(2,self.draft.ny)}")
                self.panel.trial_btn.show()
                if ready:
                    button = "Preview chip…" if self.draft.smart else "Start full scan"
            self.panel.say(self.draft.summary(name, ready, alerts), heading)
            self.panel.refresh()
            if not self.draft.axes and ready:
                self.panel.suggest("Check axes", "Change folder")
            if not ready:
                self.panel.line("App", "Connect an XY stage with a known position to continue.")
            self.panel.edit_scan.show()
        self.token = self.current_key()
        self.panel.pending = ("scan", state_key(self.window), monotonic()+60, (), 0)
        self.panel.apply.setText(button)
        self.panel.apply.show()
        self.panel.log.ensureCursorVisible()

    def trial(self):
        if not self.draft or not self.preview:
            self.panel.say("Choose a detector or photos only first.")
            return
        d = self.draft
        if d.trial_only:
            self.prepare()
            return
        self.prepare(updated=replace(d, trial_only=True, nx=min(2, d.nx), ny=min(2, d.ny)),
                     grid=(d.nx, d.ny))

    def completed(self):
        report = self.scan.trial_report
        if not self.previous or self.previous[0] != self.scan.scan_number or not report:
            self.previous = None
            return
        _, draft, grid, _ = self.previous
        note = advice(report, self.scan.scan_counts)
        if draft.corner and not self.panel.axes.corner():
            note += " Return to the scan start and verify the boundary before the full scan."
        elif draft.mode == "base":
            note += " Say “full scan” to preview smart zigzag from here. Reposition first if needed."
        elif grid:
            note += f" Say “full scan” to review {grid[0]} × {grid[1]} from the current position."
        else:
            note += " Say “retry” or change a setting, for example “15 steps”."
        self.panel.line("Trial review", note)
        if not self.panel.pending and draft.corner and not self.panel.axes.corner():
            self.panel.suggest("To scan start", "Find an edge" if draft.corner in EDGES else "Find a corner")
        elif not self.panel.pending:
            options = ["Try suggestion"] if report["suggested_steps"] else []
            self.panel.suggest(*options, "Retry", "Full scan")

    def context(self):
        mc = self.scan.mc()
        return (getattr(mc, "connection_id", None), self.panel.detector_key(), self.panel.axes.active(),
                self.panel.travel.view_key(), mc.get_z() if mc and mc.is_position_valid() else None)

    def follow_up(self, phrase):
        if not self.previous or not self.scan.trial_report or self.scan.worker:
            return False
        number, draft, grid, context = self.previous
        if number != self.scan.scan_number:
            return False
        if phrase in ("what should i change", "review trial", "how was the trial", "suggest changes"):
            self.panel.say(advice(self.scan.trial_report, self.scan.scan_counts))
            return True
        full = phrase in ("full scan", "run full scan", "use full plan", "start the full scan")
        suggestion = phrase in ("try suggestion", "use suggestion", "apply suggestion", "try that")
        retry = phrase in ("retry", "retry scan", "try again", "repeat trial")
        if not (full or suggestion or retry or phrase in ("more overlap", "increase overlap", "slower")
                or (not re.search(r"\b(?:scan|train|load|model|move|stop)\b", phrase)
                    and re.search(r"\d+\s*(?:steps?|rev/s|rps|by|x|×)", phrase))):
            return False
        if context != self.context():
            self.panel.say("The setup changed since the trial. Ask for a fresh scan plan.")
            self.previous = None
            return True
        if suggestion:
            steps = self.scan.trial_report["suggested_steps"]
            if not steps:
                self.panel.say("No reliable automatic pitch change for this trial. Review the view first.")
                return True
            draft = replace(draft, pitch_x=steps.get("X", draft.dx), pitch_y=steps.get("Y", draft.dy))
        if draft.corner and not self.panel.axes.corner():
            self.panel.say("Return to the scan start or find the boundary again before reusing this plan.")
            return True
        if full and draft.mode == "base":
            draft = replace(draft, trial_only=False, sy=draft.sx, zigzag=True)
        elif full and grid:
            draft = replace(draft, trial_only=False, nx=grid[0], ny=grid[1])
        elif full:
            self.panel.say("What grid should I preview? For example, say “5 by 4”.")
            return True
        self.full_grid = grid if not full else None
        self.draft = replace(draft, destination=draft.destination.parent / new_destination().name)
        self.until = monotonic() + 180
        if full or suggestion or retry:
            self.prepare()
        else:
            self.edit_message(phrase, phrase)
        return True

    def edit_dialog(self):
        if not self.preview or not self.draft:
            self.panel.say("Choose a target first.")
            return
        self.panel.dismiss()
        updated = None
        dialog = ScanPlan(self.panel, self.scan, self.draft, self.name)
        try:
            if dialog.exec_():
                nx, dx, sx, ny, dy, sy = [control.value() for _, control in dialog.fields]
                updated = replace(self.draft, initial_rates=None, nx=nx, pitch_x=dx, sx=sx, ny=ny, pitch_y=dy, sy=sy,
                                  zigzag=dialog.zigzag.isChecked(), vertical=dialog.vertical.isChecked(),
                                  save_all=dialog.preference(),
                                  destination=Path(dialog.destination))
        finally:
            dialog.deleteLater()
        self.prepare(updated=updated)

    def accept(self, key, *, permit=None, smart_plan=None):
        panel = self.panel
        if not self.draft or key != state_key(self.window) or self.token != self.current_key():
            self.clear()
            panel.say("Settings, view or stage changed. Request a fresh scan plan.")
            return
        if self.operation in ("connect", "load"):
            old = self.window.A_Eye_Tab.pipeline._model
            result = apply_action(panel, self.operation, key)
            if result:
                panel.say(result)
            if self.operation == "load" and self.window.A_Eye_Tab.pipeline._model is not old:
                self.draft = self.draft.edit("current model")
            self.prepare()
            return
        if self.operation != "start" or not self.preview:
            return
        find = self.window.A_Eye_Tab
        if (not panel.isVisible() or self.window.isMinimized() or not self.scan._controller_ready()
                or self.scan.worker or panel.travel.active or panel.check_timer.isActive()
                or self.window.manual_tab.has_active_motion() or self.scan.has_active_jogging()
                or (find.worker and find.worker.isRunning())):
            panel.say("Stage or camera unavailable. Say “review plan” when ready.")
            return
        draft, detector = self.draft, self.preview
        if draft.smart and permit is None:
            result = self.scan.smart_scan(draft.boundary, draft=draft, detector=detector,
                                          still_valid=lambda: self.token is not None and
                                          self.token == self.current_key() and panel.isVisible())
            panel.say(result)
            if self.scan.worker:
                self.clear()
                self.previous = None
                panel.log.folder(self.scan.scan_folder, "Open scan folder")
            elif self.draft:
                self.prepare()
            return
        try:
            draft.validate()
            from .scan_files import prepare_folder
            created_root = prepare_folder(draft.destination)
        except (OSError, ValueError):
            panel.say("Cannot prepare this scan. Check the folder and settings, then review again.")
            self.prepare()
            return
        if self.token != self.current_key() or not self.scan._controller_ready():
            self.clear()
            panel.say("Stage or view changed. Request a fresh scan plan.")
            return
        grid = self.full_grid
        self.clear()
        self.previous = None
        context = self.context()
        if draft.smart:
            if smart_plan is None:
                panel.say("Missing chip reference. No scan started.")
                return
            self.scan.start_scan(smart=smart_plan, speed=draft.sx, detector=detector,
                                 smart_folder=str(draft.destination), axes=draft.axes, permit=permit, saving=draft.saving,
                                 created_root=created_root)
        else:
            self.scan.start_scan(draft=draft, detector=detector, permit=permit, created_root=created_root)
        if self.scan.worker and self.scan.worker.trial_frames is not None:
            self.previous = (self.scan.scan_number, draft, grid, context)
        panel.say(self.scan.scan_info.text())
        if self.scan.worker:
            panel.log.folder(self.scan.scan_folder, "Open scan folder")
        panel.refresh()
