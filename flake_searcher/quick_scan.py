"""A supervised scan draft. Parsing and preview never move the stage or change Find."""
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from time import monotonic
import re
from uuid import uuid4

from .agent import STARTERS, starter_path
from .agent_actions import ScanPlan, apply_action, state_key
from .scan_alerts import MODES
from .lab_guide import MATERIALS, KINDS
from .library import display_name, library_root
from .pipeline import AutoScanPipeline
from .trial import advice


def scan_request(message):
    """Return the requested settings, including an empty string for a bare request."""
    text = message.lower().strip(" .!?")
    if re.search(r"\b(edge|boundary|until|stop|not|never|don't|instead|if|unless|status)\b", text):
        return None
    text = re.sub(r"\b(?:by |with |until )?(?:a )?full (?:non-chip |base )?frame\b", "", text).strip()
    text = re.sub(r"^(?:maybe |please |can you |could you |would you |i want to |let's )+", "", text)
    match = re.fullmatch(r"(?:(?:start|do|run|begin|set up|prepare) )?(?:a |an |the )?"
                         r"(?:(\d{1,3}\s*(?:x|by|×)\s*\d{1,3}) )?"
                         r"(?:(quick|regular|default|tiny|small|trial|test|smart(?: zigzag)?|zigzag) )?scan(?:ning)?(?: (.*))?", text)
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
    mode: str = "base"
    trial_only: bool = False
    material: str = ""
    kind: str = ""
    objective: int = 0
    photos_only: bool = False
    nx: int = 2
    dx: int = 10
    sx: float = .1
    ny: int = 2
    dy: int = 10
    sy: float = .1
    zigzag: bool = True
    destination: Path = field(default_factory=new_destination)

    @property
    def smart(self):
        return self.mode == "base" and not self.trial_only

    @property
    def step_y(self):
        return -self.dy if self.mode == "base" else self.dy

    def values(self):
        return self.nx, self.dx, self.sx, self.ny, self.dy, self.sy

    def validate(self):
        for n, steps, speed in ((self.nx, self.dx, self.sx), (self.ny, self.dy, self.sy)):
            if not (1 <= n <= 100 and 1 <= steps <= 1000 and .008 <= speed <= .4):
                raise ValueError("Use 1–100 fields per axis, 1–1000 steps and 0.008–0.4 rev/s.")
        return self

    def edit(self, message):
        text = message.casefold().strip(" !?.").replace("×", "x").replace("‑", "-")
        if text in ("use defaults", "use default settings", "defaults"):
            return replace(self, mode="base", trial_only=False, nx=2, ny=2, dx=10, dy=10, sx=.1, sy=.1, zigzag=True)
        if text in ("slower", "slow down", "a little slower", "slow down a bit"):
            return replace(self, sx=max(.008, round(self.sx*.8, 3)), sy=max(.008, round(self.sy*.8, 3)))
        if text in ("more overlap", "increase overlap"):
            return replace(self, dx=max(1, round(self.dx*.8)), dy=max(1, round(self.dy*.8)))
        if text in ("current", "current model", "use current model", "use the loaded model"):
            return replace(self, material="", kind="", objective=0, photos_only=False)
        if text in ("regular", "regular scan", "fixed grid"):
            return replace(self, mode="grid", trial_only=False)
        if text in ("smart", "smart scan", "full frame", "smart zigzag", "zigzag"):
            return replace(self, mode="base", trial_only=False, sy=self.sx, zigzag=True)
        if text in ("for photos only", "photos only", "save only", "without a detector", "no detector", "just photos"):
            return replace(self, material="", kind="", objective=0, photos_only=True)
        if text in ("", "please", "review plan", "review scan", "yes",
                    "ok", "okay", "confirm", "start", "go ahead", "proceed", "start it"):
            return self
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
            changes.update(mode="grid", trial_only=False, nx=int(grid[1]), ny=int(grid[2]))
        objective = take(r"(?<![.\w+-])(\d{1,3})\s*(?:x|times)\b")
        if objective:
            if not int(objective[1]):
                raise ValueError("Choose a positive objective, for example 5×.")
            changes.update(objective=int(objective[1]), photos_only=False)
        steps = take(r"(?<![.\w+-])(\d{1,4})\s*(?:motor )?steps?\b")
        if steps:
            changes.update(dx=int(steps[1]), dy=int(steps[1]))
        speed = take(r"(?<![.\w+-])(0?\.\d{1,3}|\d+)\s*(?:rev/s|rps|revolutions? per second)\b")
        if speed:
            changes.update(sx=float(speed[1]), sy=float(speed[1]))
        leftover = re.sub(r"\b(?:it|make|use|switch|change|to|at|for|the|a|an|of|and|on|with|"
                          r"please|instead|grid|objective|frames|fields|flakes?|graphene|speed|"
                          r"good|as|model|i|want|look|find|both|axes)\b", "", text)
        if leftover.strip(" ,") or not changes:
            raise ValueError("I couldn't apply that change. Try “graphene gate”, “3 by 2”, "
                             "“20 steps”, “0.05 rev/s” or “100x”.")
        return replace(self, **changes).validate()

    def detector(self, active):
        """Use a pinned detector as-is, or a temporary matching bundled detector."""
        if self.photos_only:
            return AutoScanPipeline(), "Photos only · no detector"
        if not self.material and not self.kind and not self.objective and active._model is not None:
            labels = [display_name(path) for path in (active.active_path, active.second_path) if path]
            return copy(active), " + ".join(labels) or "Loaded detector"
        material, kind = self.material, self.kind
        if active.active_path and not material:
            key = Path(active.active_path).name.removesuffix(".flake.json")
            if key in STARTERS:
                material = "Graphene" if key.startswith("gr-") else "hBN"
                kind = kind or key.split("-")[1].replace("good_for_gate", "gate")
        if not material:
            return None, "What are you looking for? Try “graphene gate”, “monolayer graphene”, “thin hBN” or “photos only”."
        if material in ("Graphene", "hBN") and not kind:
            return None, ("Graphene for a gate, monolayer or few-layer?" if material == "Graphene"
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
        def pair(x, y):
            return f"{x:g}" if x == y else f"X {x:g}, Y {y:g}"
        try:
            folder = "~/" + self.destination.relative_to(Path.home()).as_posix()
        except ValueError:
            folder = str(self.destination)
        if self.smart:
            return (f"{name}\nZigzag · turn after 1 full non-chip frame (<2% chip)\n"
                    f"X +{self.dx}, Y {self.step_y:+} steps · {self.sx:g} rev/s\n"
                    "Review limits in the chip preview (X 200, Y 100 steps).\n"
                    f"Stage {'ready' if ready else 'required'} · Alerts {alerts}\n"
                    f"Save all frames in {folder}\n"
                    "Check the objective and live view. Pick bare chip in the preview, then confirm travel.")
        return (f"{name}\n{self.nx} × {self.ny} fields · X first · {'zigzag' if self.zigzag else 'return each row'}\n"
                f"{pair(self.dx, self.dy)} steps · {pair(self.sx, self.sy)} rev/s\n"
                f"Travel from start  X +{(self.nx-1)*self.dx}, Y {(self.ny-1)*self.step_y:+} steps\n"
                f"Stage {'ready' if ready else 'required'} · Alerts {alerts}\n"
                f"Save all frames in {folder}\n"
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

    def current_key(self):
        mc = self.scan.mc()
        return (self.panel.view_key(), getattr(mc, "connection_id", None), self.panel.alerts.mode,
                self.draft, self.operation)

    def handle(self, text):
        phrase = text.lower().strip(" .!?")
        if self.draft and monotonic() >= self.until:
            self.clear()
        if self.draft and phrase in ("full scan", "use full plan") and self.full_grid:
            self.draft = replace(self.draft, nx=self.full_grid[0], ny=self.full_grid[1], trial_only=False)
            self.full_grid = None
            self.prepare()
            return True
        if self.draft and phrase in ("try a tiny scan", "try a small scan", "tiny scan", "try 2x2", "try a trial", "trial scan"):
            self.trial()
            return True
        if not self.draft and self.follow_up(phrase):
            return True
        request = scan_request(text)
        if request is not None:
            if self.draft and request in ("trial", "tiny", "test", "small"):
                self.trial()
                return True
            if self.draft and request in ("smart", "smart please", "smart zigzag", "regular", "regular please"):
                self.prepare(request.removesuffix(" please"))
                return True
            if self.draft and phrase in ("start scan", "start the scan", "start a scan", "start scanning"):
                self.prepare()
                return True
            self.clear()
            self.prepare(request)
            return True
        if not self.draft:
            return False
        if phrase in ("cancel", "cancel scan", "cancel plan", "never mind", "forget it", "no"):
            self.clear()
            self.panel.say("Plan cancelled. No scan started.")
            return True
        if (re.search(r"\b(?:edge|boundary|status|stop|focus|training|train|move|folders?|list|check|inspect)\b", phrase)
                or phrase.startswith(("what ", "why ", "how ", "did ", "show "))):
            self.clear()
            return False
        if phrase in ("edit", "change folder", "edit plan", "change settings"):
            self.edit_dialog()
        else:
            self.prepare(phrase)
        return True

    def prepare(self, request=""):
        self.panel.dismiss()
        if self.scan.worker or self.panel.travel.active:
            self.clear()
            self.panel.say("Wait for current motion or scanning to finish.")
            return
        self.until = monotonic() + 180
        self.operation = self.preview = self.token = None
        if not self.draft:
            self.draft = QuickScan()
        try:
            updated = self.draft.edit(request)
            if self.draft.trial_only and not updated.trial_only:
                self.full_grid = None
            self.draft = updated
            self.preview, name = self.draft.detector(self.window.A_Eye_Tab.pipeline)
        except ValueError as exc:
            self.panel.say(str(exc))
            return
        except OSError:
            self.panel.say("Could not read that detector. Choose a different model.")
            return
        if self.draft.smart and (self.draft.dx > 200 or self.draft.dy > 100
                                 or (200//self.draft.dx+1)*(100//self.draft.dy+1) > 10000):
            self.panel.say("That pitch does not fit the smart travel limits. Try “10 steps” or use Regular.")
            return
        if self.preview is None:
            self.operation, button = "load", "Choose a detector…"
            self.panel.say(name)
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
        self.full_grid = d.nx, d.ny
        self.draft = replace(d, trial_only=True, nx=min(2, d.nx), ny=min(2, d.ny))
        self.prepare()

    def completed(self):
        report = self.scan.trial_report
        if not self.previous or self.previous[0] != self.scan.scan_number or not report:
            self.previous = None
            return
        _, draft, grid, _ = self.previous
        note = advice(report, self.scan.scan_counts)
        if draft.mode == "base":
            note += " Say “full scan” to preview smart zigzag from here. Reposition first if needed."
        elif grid:
            note += f" Say “full scan” to review {grid[0]} × {grid[1]} from the current position."
        else:
            note += " Say “retry” or change a setting, for example “15 steps”."
        self.panel.line("Trial review", note)

    def context(self):
        mc = self.scan.mc()
        return (getattr(mc, "connection_id", None), self.panel.detector_key(),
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
            draft = replace(draft, dx=steps.get("X", draft.dx), dy=steps.get("Y", draft.dy))
        if full and draft.mode == "base":
            draft = replace(draft, trial_only=False, sy=draft.sx, zigzag=True)
        elif full and grid:
            draft = replace(draft, trial_only=False, nx=grid[0], ny=grid[1])
        elif full:
            self.panel.say("What grid should I preview? For example, say “5 by 4”.")
            return True
        self.full_grid = grid if not full else None
        self.draft = replace(draft, destination=draft.destination.parent / new_destination().name)
        self.prepare("" if full or suggestion or retry else phrase)
        return True

    def edit_dialog(self):
        if not self.preview or not self.draft:
            self.panel.say("Choose a target first.")
            return
        self.panel.dismiss()
        dialog = ScanPlan(self.panel, self.scan, self.draft, self.name)
        try:
            if dialog.exec_():
                nx, dx, sx, ny, dy, sy = [control.value() for _, control in dialog.fields]
                self.draft = replace(self.draft, nx=nx, dx=dx, sx=sx, ny=ny, dy=dy, sy=sy,
                                     zigzag=dialog.zigzag.isChecked(), destination=Path(dialog.destination))
        finally:
            dialog.deleteLater()
        self.prepare()

    def accept(self, key):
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
        if draft.smart:
            result = self.scan.smart_scan("base", draft=draft, detector=detector,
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
            draft.destination.mkdir(parents=True, exist_ok=True)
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
        self.scan.start_scan(draft=draft, detector=detector)
        if self.scan.worker and self.scan.worker.trial_frames is not None:
            self.previous = (self.scan.scan_number, draft, grid, context)
        panel.say(self.scan.scan_info.text())
        if self.scan.worker:
            panel.log.folder(self.scan.scan_folder, "Open scan folder")
        panel.refresh()
