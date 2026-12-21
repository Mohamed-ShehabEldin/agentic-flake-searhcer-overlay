"""Operator-reviewed direction probes and corner requests for Agent."""
import re
from time import monotonic

from .agent_actions import state_key
from .chip_dialog import ChipDialog
from .scan_memory import normalize
from .stage_map import (Axes, CORNERS, EDGES, CornerSearch, device_key, route_description,
                        saved_mapping, save_mapping)


class AxisGuide:
    def __init__(self, panel):
        self.panel = panel
        self.host = panel.host
        self.scan = self.host.autoscan_tab
        self.binding = self.mapping = self.anchor = None
        self.cancel()

    def cancel(self):
        self.first = self.waiting = self.requested = self.proposal = None

    def position(self):
        mc = self.scan.mc()
        if self.scan._controller_ready():
            return (mc.connection_id, mc.revision, self.panel.travel.view_key())
        return None

    def active(self):
        mc = self.scan.mc()
        if self.binding and self.scan._controller_ready() and mc.connection_id is self.binding:
            return self.mapping
        return None

    def location(self):
        mc = self.scan.mc()
        if self.scan._controller_ready():
            return (mc.connection_id, mc.get_x(), mc.get_y(), mc.get_z(), self.panel.travel.view_key())

    def corner(self):
        if self.anchor and self.active() and self.anchor[0] == self.location():
            return self.anchor[1]
        return ""

    def direction(self):
        draft = self.panel.scan_chat.draft
        corner = self.corner()
        if self.scan.worker:
            job = self.scan.worker
            if getattr(job, "direction_note", ""):
                return job.direction_note
            fast, slow = ("Y", "X") if job.fast_axis == "y" else ("X", "Y")
            return (f"First pass on motor {fast} {job.fast_angle:+} steps. "
                    f"Between passes {slow} {job.slow_angle:+} steps.")
        vertical = bool(draft and draft.vertical)
        if draft and draft.mode == "grid" and not self.active():
            return ("Regular grid uses raw +Y first, then +X between columns." if vertical else
                    "Regular grid uses raw +X first, then +Y between rows.")
        dx = draft.dx if draft else 10
        dy = draft.dy if draft else 10
        if self.active():
            return route_description(corner, self.active(), -dx if corner.endswith("right") else dx,
                                     dy if corner.startswith("bottom") else -dy, vertical, draft.zigzag if draft else True)
        if vertical:
            return "Vertical smart scan starts on motor −Y, steps along +X and reverses Y. Check motor directions to learn the view orientation."
        return "Default smart scan starts on motor +X, steps along −Y and reverses X. Check motor directions to learn the view orientation."

    def propose(self, operation, detail, button, value=None):
        self.proposal = operation, value, self.position()
        self.panel.say(detail)
        self.panel.pending = ("axis_setup", state_key(self.host), monotonic()+60, (), 0)
        self.panel.apply.setText(button)
        self.panel.apply.show()

    def probe(self, axis):
        self.propose("probe", f"Test motor +{axis} alone, 5 steps at 0.05 rev/s. Check clearance. "
                     "Watch which side reveals NEW material, opposite the motion of a fixed feature. "
                     "The stage stays at its new position.", f"Move +{axis} by 5 steps", axis)

    def begin(self, corner=None, force=False):
        self.cancel()
        self.requested = corner
        if not self.scan._controller_ready():
            self.panel.say("Connect the XY stage first, then ask again.")
            self.panel.suggest("Connect stage", "Check view")
            return
        if self.scan.worker or self.panel.travel.active or self.panel.check_timer.isActive():
            self.panel.say("Wait for current motion to finish.")
            return
        if force:
            self.mapping = self.binding = self.anchor = None
        if self.active() and not force:
            if corner:
                self.offer_corner()
            else:
                self.panel.say(self.mapping.describe() + ". Say “retest motors” to start over.")
            return
        device = device_key(self.scan.mc())
        saved = saved_mapping(device) if not force else None
        if saved:
            source = "USB identifier" if device.startswith("usb:") else "port only"
            self.propose("reuse", f"Saved directions ({source}) · {saved.describe()}. "
                         "Same stage, wiring and camera orientation? Say “use saved directions” or “retest motors”.",
                         "Use saved directions", saved)
        else:
            self.probe("X")

    def offer_corner(self):
        c = self.requested
        target = c + (" corner" if c in CORNERS else " edge")
        order = "Search vertically first, then horizontally." if c in CORNERS else "Search one axis only."
        self.propose("corner", f"Find the {target} from inside one chip. {order} "
                     "Check each view. Up to 100 steps per axis. "
                     "Pick bare chip and verify limits in the preview.", f"Preview {c}…", c)

    def handle(self, message):
        text = normalize(message)
        if re.search(r"\b(?:retest|recalibrate|update|replace|redo|reset|new|changed|change|swapped)\b", text) and re.search(
                r"\b(?:motors?|hardware|orientation|directions?|mapping|calibration|wiring|axes)\b", text) and not re.search(
                r"\b(?:not|never|don't|avoid|if|unless|stop)\b", text):
            self.begin(force=True)
            return True
        if self.waiting:
            axis, position, until = self.waiting
            if position != self.position() or monotonic() > until:
                self.cancel()
                self.panel.say("Direction test expired or the setup changed. Say “retest motors”.")
                return True
            if text in ("cancel", "not sure", "nothing", "no movement", "no", "wrong direction"):
                self.cancel()
                self.panel.say("Test cancelled. Check camera refresh, stage and clearance before retesting.")
                return True
            if text not in ("retest motors", "start over"):
                match = re.fullmatch(r"(?:(?:it|new material|the view|from|came|in|on|the|to|moved|was|went|towards) )*"
                                     r"(left|right|top|bottom|up|down)(?: side)?", text)
                if not match or "moved" in text or "went" in text:
                    self.panel.say("Which side showed new material? Say left, right, up, down or cancel.")
                    self.panel.suggest("Left", "Right", "Up", "Down")
                    return True
                answer = {"top": "up", "bottom": "down"}.get(match[1], match[1])
                self.waiting = None
                if axis == "X":
                    self.first = answer
                    self.probe("Y")
                else:
                    try:
                        axes = Axes(self.first, answer)
                    except ValueError as error:
                        self.cancel()
                        self.panel.say(str(error))
                        return True
                    saved = saved_mapping(device_key(self.scan.mc()))
                    note = f"Replace saved directions ({saved.describe()})? " if saved else "Save for this controller? "
                    self.propose("save", axes.describe() + ". " + note +
                                 "Say “save directions” or “retest motors”.", "Save directions", axes)
                return True
            text = "retest motors"
        if text in ("motor directions", "check motor directions", "check the motor directions",
                    "calibrate motors", "calibrate directions", "check axes", "check motor axes",
                    "test motor directions", "retest motors", "recalibrate motors", "use saved directions"):
            self.begin(force=text in ("retest motors", "recalibrate motors"))
            return True
        if re.search(r"\b(?:which|what|where|how)\b", text) and re.search(r"\b(?:zigzag|start direction|scan direction|which way|first row)\b", text):
            self.panel.say(self.direction())
            if self.panel.scan_chat.draft:
                self.panel.suggest("Review plan")
            return True
        if re.search(r"\b(?:not|never|don t|don't|if|unless|avoid|stop)\b", text):
            return False
        request = re.sub(r"^(?:please |can you |could you |would you |now )+", "", text).removesuffix(" please")
        edge = re.fullmatch(r"(?:(?:find|seek|go to|move to|take me to) )?"
                            r"(?:the |a |an )?(?:chip )?(top|bottom|left|right|upper|lower|horizontal|vertical)?"
                            r" ?(?:chip )?(?:edge|side|boundary)(?: of (?:the )?chip)?", request)
        short = re.fullmatch(r"(?:go to |take me to |move to )?(?:the )?(top|bottom|left|right)"
                             r"(?: of (?:the )?chip)?", request)
        if (edge and (edge[1] or request not in ("edge", "chip edge"))) or (
                short and request not in ("left", "right", "move to the left", "move to the right",
                                          "go to the left", "go to the right")):
            side = (edge or short)[1]
            if side in (None, "horizontal", "vertical"):
                options = {"horizontal": EDGES[:2], "vertical": EDGES[2:]}.get(side, EDGES)
                self.panel.say("Which chip edge? Start with bare chip visible.")
                self.panel.suggest(*(word.title()+" edge" for word in options))
            else:
                self.begin({"upper": "top", "lower": "bottom"}.get(side, side))
            return True
        corner = re.search(r"\b(top|upper|bottom|lower) (left|right)\b", text)
        if "corner" in text and not corner and re.search(r"\b(?:go|find|move|seek)\b", text):
            self.panel.say("Which chip corner? Start with bare chip visible.")
            self.panel.suggest("Top left", "Top right", "Bottom left", "Bottom right")
            return True
        if corner and (text == corner[0] or re.search(r"\b(?:go|find|move|seek|take|corner)\b", text)):
            top = corner[1] in ("top", "upper")
            self.begin(("top " if top else "bottom ") + corner[2])
            return True
        start = re.fullmatch(r"(?:start )?(?:a )?(?:(vertical|horizontal) )?(?:scan )?from "
                             r"(?:there|here|(?:that |this )?(?:corner|edge))", request)
        if start:
            if not self.corner() and not request.endswith(" here"):
                self.panel.say("Find an edge or corner first, or say “new scan” to start here.")
            else:
                draft = self.panel.scan_chat.draft
                from .quick_scan import QuickScan
                updated = (draft or QuickScan()).edit("smart")
                self.panel.scan_chat.prepare(updated=updated.edit(start[1]) if start[1] else updated)
            return True
        return False

    def apply_mapping(self, op, value):
        self.binding, self.mapping = self.scan.mc().connection_id, value
        self.proposal = self.anchor = None
        if op == "save":
            try:
                save_mapping(device_key(self.scan.mc()), value)
                self.panel.line("App", "Saved locally in stage-directions.json.")
                from .library import library_root
                self.panel.log.folder(library_root(), "Directions folder")
            except (ValueError, OSError):
                self.panel.line("App", "Could not save the mapping. It remains active for this connection.")
        self.panel.say(value.describe() + ". Agent directions ready. Stage controls still use raw motor axes.")
        if self.requested:
            self.offer_corner()
        else:
            self.panel.suggest("Find a corner", "Find an edge", "Start scan")

    def accept(self, key):
        if not self.proposal:
            return
        op, value, position = self.proposal
        self.proposal = None
        p = self.panel
        def valid():
            return (p.isVisible() and not self.host.isMinimized() and position and position == self.position()
                    and key == state_key(self.host) and not self.scan.worker and not p.travel.active)
        if not valid() or p.check_timer.isActive() or p.capture_context:
            p.say("Setup changed or an image check is active. Review motor directions again.")
            return
        if op in ("save", "reuse"):
            self.apply_mapping(op, value)
            return
        if op == "probe":
            result = p.travel.start(key, lambda: state_key(self.host), ((value, 5),), .05, probe=value)
        else:
            axes = self.active()
            if not axes:
                return
            try:
                frame = self.host.image_frame_manager.get_screenshot()
                dialog = ChipDialog(p, frame, corner=value, axes=axes)
            except Exception:
                p.say("Could not preview the microscope view.")
                return
            try:
                if not dialog.exec_() or not dialog.start.isEnabled() or not valid() or axes != self.active():
                    p.say("Boundary search cancelled.")
                    return
                search = CornerSearch(dialog.plan, axes, value)
            finally:
                dialog.deleteLater()
            self.anchor = None
            result = p.travel.start(key, lambda: state_key(self.host), (), .05, search=search)
        p.say(result)

    def finished(self, job, area):
        if (not job.ok or job.halt.is_set() or not self.panel.isVisible() or job.mc is not self.scan.mc()
                or job.revision != job.mc.revision or area != self.panel.travel.view_key()
                or not self.scan._controller_ready()):
            self.cancel()
            self.panel.announce(job.result if not job.ok else "Setup changed. Check the stage before continuing.")
            return
        if job.probe:
            self.waiting = job.probe, self.position(), monotonic()+120
            self.panel.announce(f"+{job.probe} complete. Which side showed NEW material? Left, right, up or down?")
            self.panel.suggest("Left", "Right", "Up", "Down")
        else:
            self.anchor = (self.location(), job.search.corner)
            self.panel.log.picture(job.frame[:, :, ::-1].copy(), "Chip boundary")
            self.panel.announce(job.result + " " + self.direction())
            self.panel.suggest("Scan from here", "Vertical first", "Horizontal first", "Check view")
