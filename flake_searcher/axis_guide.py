"""Operator-reviewed direction probes and corner requests for Agent."""
import re
from time import monotonic

from PyQt5.QtCore import QTimer

from .agent_actions import state_key
from .motion_draft import resolve, shift_estimate
from .trial import thumbnail
from .chip_dialog import ChipDialog
from .scan_memory import normalize
from .stage_map import (Axes, CORNERS, EDGES, CornerSearch, device_key, route_description,
                        saved_mapping, save_mapping, MAX_SEARCH_INCREMENT)


def unclear_observation(message):
    """A negative report can end a probe, never establish a direction."""
    text = normalize(message.replace("’", "'")).replace("'", "")
    return bool(re.fullmatch(
        r"(?:i |im |i am |it |the stage |the image |the view )?"
        r"(?:not sure|unsure|unclear|cant tell|couldnt tell|nothing|no|wrong direction|"
        r"(?:saw |see )?nothing(?: moved| changed| happened| at all)?|"
        r"(?:saw |see |there was )?no (?:visible |measurable )?(?:motion|move\w*|shift|change)|"
        r"(?:shift|movement|direction) (?:is |was )?unclear|(?:didnt|did not) see anything move|"
        r"(?:didnt|did not|dont|do not|cant|cannot|couldnt|could not) "
        r"(?:(?:see|notice|detect) (?:any |it |a |the )?)?(?:move\w*|motion|shift|change|anything))",
        text))


class AxisGuide:
    def __init__(self, panel):
        self.panel = panel
        self.host = panel.host
        self.scan = self.host.autoscan_tab
        self.binding = self.mapping = self.anchor = None
        self.cancel()

    def cancel(self):
        self.moves = ()
        self.draft_binding = self.pending_axis = None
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
        if self.active():
            plan = draft or self.panel.scan_chat.fresh()
            dx, dy = plan.dx, plan.dy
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

    def current_moves(self):
        if self.draft_binding and self.draft_binding == self.position() and monotonic() < self.until:
            return self.moves
        return ()

    def describe_draft(self):
        moves = self.current_moves()
        if moves:
            return dict(moves=[m.public() for m in moves], axis=self.pending_axis,
                        purpose="direction test" if len(moves) == 2 else
                        "move and detect" if moves[0].detect else "motor only",
                        awaiting_observation=bool(self.waiting))

    def prepare(self, action, edits=(), corner=None):
        prior = self.current_moves()
        opts = dict(edits)
        observation = opts.get("observation")
        if action == "calibrate_axes":
            if self.waiting and not prior:
                self.cancel()
                self.panel.say("That observation expired. Please check the axes again.")
                return
            if self.waiting and not observation:
                self.ask_side()
                return
            if observation and not self.waiting:
                self.panel.say("I need a completed test before recording the direction.")
                return
            expected = self.pending_axis if len(prior) == 2 else "X"
            if observation and observation != "retry":
                expected = "Y" if self.waiting[0] == "X" else None
            if opts.get("motor", expected) != expected:
                self.panel.say("The proposed axis disagrees with the current test. No motion proposed.")
                return
            if len(prior) == 2 and "source" not in opts:
                edits = (*edits, ("source", "draft"))
        try:
            moves = resolve(self.host, action, edits, self.active(), prior)
        except ValueError as error:
            self.panel.say(str(error))
            return
        if action == "calibrate_axes" and observation and observation != "retry":
            self.moves = moves
            self.handle(observation)
        elif action == "move_stage":
            self.cancel()
            self.moves = moves
            self.preview(moves[0], "move", dict(edits)["direction"])
        elif prior and len(prior) == 2 and self.pending_axis and action == "calibrate_axes":
            self.moves = moves
            self.waiting = None
            self.probe(self.pending_axis)
        else:
            self.begin(corner, force=action == "retest_axes", moves=moves)

    def preview(self, move, operation, direction=None):
        if not self.position() or self.scan.worker or self.panel.travel.active:
            self.panel.say("Connect the stage and wait for motion to finish first.")
            return
        if move.detect and self.host.A_Eye_Tab.pipeline._model is None:
            self.panel.say("Detection after motion requires a detector. I can still prepare a motor-only move.")
            return
        self.draft_binding = self.position()
        self.until = monotonic()+120
        self.pending_axis = move.axis
        note = f"Move {move.label()} at {move.speed:g} rev/s."
        if move.limited:
            note += " Agent speed capped at 0.4 rev/s."
        if operation == "probe":
            note += " Check clearance and how to stop the stage independently if the PC fails. Watch which side reveals new material."
            if move.axis == "X":
                note += f" Y needs a separate approval ({self.moves[1].amount} steps)."
        elif direction and direction.islower():
            note += f" View direction: {direction}." if self.active() else " Raw motor direction only. View direction unverified."
        if move.detect:
            note += " Check for flakes locally after settling."
        if move.compare:
            note += " Compare two views locally after settling."
        if operation != "probe":
            note += " Check clearance."
        note += " The stage stays there."
        self.propose(operation, note, f"Move {move.label()} · {move.speed:g} rev/s", move)
        if move.detect:
            self.panel.suggest("Cancel")
        else:
            self.panel.suggest("Stage settings", "Compare views", "Cancel")

    def probe(self, axis):
        self.preview(self.moves["XY".index(axis)], "probe")

    def begin(self, corner=None, force=False, moves=()):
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
            try:
                self.moves = moves or resolve(self.host, "calibrate_axes", ())
            except ValueError as error:
                self.panel.say(str(error))
                return
            self.probe("X")

    def offer_corner(self):
        c = self.requested
        target = c + (" corner" if c in CORNERS else " edge")
        order = "Search vertically first, then horizontally." if c in CORNERS else "Search one axis only."
        if self.panel.voice_motion.valid() and self.panel.voice_motion.rgb is not None:
            self.propose("corner", f"Find the {target}. {order} Check the route before travel.",
                         f"Preview {c}…", c)
            return
        self.propose("corner", f"Find the {target} from inside one chip. {order} "
                     "Verify motion after each increment. Review X and Y limits. "
                     "Pick bare chip and verify limits in the preview.", f"Preview {c}…", c)

    def ask_side(self):
        self.panel.announce("If you saw a shift, which side showed NEW material? "
                            "Left, right, up or down? If unclear, say “Not sure”.")
        self.panel.suggest("Left", "Right", "Up", "Down")

    def ask_shift(self):
        self.panel.announce("I couldn’t verify a shift. Did you see one in the live view?")
        self.panel.suggest("No movement", "Not sure", "I saw a shift")

    def observation_reply(self, message):
        return self.waiting and (normalize(message) in (
            "left", "right", "up", "down", "cancel", "i saw a shift") or unclear_observation(message))

    def handle(self, message):
        text = normalize(message)
        if self.waiting and unclear_observation(message):
            axis = self.waiting[0]
            self.cancel()
            self.panel.dismiss()
            self.panel.session.record("operator_shift_unclear", motor=axis, actual_motion="unverified")
            self.panel.say(f"+{axis} direction remains unverified. The controller reply alone can’t confirm "
                           "movement. No further move requested. Check the live feed and clearance before retesting.")
            return True
        if self.current_moves() and text in ("stage settings", "compare views"):
            action = "calibrate_axes" if len(self.moves) == 2 else "move_stage"
            opts = {"source": "stage"} if text == "stage settings" else {"source": "draft", "compare": "yes"}
            if action == "move_stage":
                move = self.moves[0]
                opts["direction"] = ("+" if move.amount > 0 else "-")+move.axis
            if self.waiting:
                opts["observation"] = "retry"
            self.prepare(action, tuple(opts.items()))
            return True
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
            if text == "i saw a shift":
                self.ask_side()
                return True
            if text == "cancel":
                self.cancel()
                self.panel.say("Test cancelled. Check camera refresh, stage and clearance before retesting.")
                return True
            if text not in ("retest motors", "start over"):
                match = re.fullmatch(r"(?:(?:it|new material|the view|from|came|in|on|the|to|moved|was|went|towards) )*"
                                     r"(left|right|top|bottom|up|down)(?: side)?", text)
                if not match or "moved" in text or "went" in text:
                    self.ask_side()
                    return True
                answer = {"top": "up", "bottom": "down"}.get(match[1], match[1])
                self.waiting = None
                self.panel.session.record("observed_new_material", motor=axis, side=answer)
                self.panel.line("App", f"Your observation · +{axis} reveals {answer}.")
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
                    self.moves = ()
                    self.pending_axis = None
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
                updated = (draft or self.panel.scan_chat.fresh()).edit("smart")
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

    def accept(self, key, epoch=None, *, permit=None, search=None):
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
        if op in ("probe", "move"):
            if value not in self.current_moves():
                p.say("Motion draft expired. Review the settings again.")
                return
            before = None
            if value.compare:
                try:
                    before = thumbnail(self.host.image_frame_manager.get_screenshot())
                except Exception:
                    p.say("Cannot capture the initial view. No motion started.")
                    return
                if not valid():
                    p.say("Stage changed. Review the settings again.")
                    return
            result = p.travel.start(key, lambda: state_key(self.host), value.chunks(), value.speed,
                                    probe=value.axis if op == "probe" else None, permit=permit)
            if p.travel.active:
                job = p.travel.active
                p.voice.silence()
                job.operator_epoch = epoch
                if value.detect:
                    job.check_after = p.detector_key()
                    p.inspection_epoch = epoch
                job.before = before
                job.reviewed_move = value
                job.purpose = "calibrate_axes" if op == "probe" else "move_stage"
                p.session.record("motion_started", action=job.purpose, **value.public())
        elif permit is not None:
            if op != "corner" or not search or search.corner != value or self.active() != search.axes:
                return
            self.anchor = None
            result = p.travel.start(key, lambda: state_key(self.host), (), max(search.speeds.values()),
                                    search=search, permit=permit)
        else:
            axes = self.active()
            if not axes:
                return
            try:
                frame = self.host.image_frame_manager.get_screenshot()
                dialog = ChipDialog(p, frame, corner=value, axes=axes)
                for axis in "XY":
                    box = getattr(self.host.manual_tab, axis.lower() + "_angle_bx")
                    step = box.value() if box.property("stepEdited") else MAX_SEARCH_INCREMENT
                    if not float(step).is_integer() or not 1 <= step <= MAX_SEARCH_INCREMENT:
                        dialog.deleteLater()
                        p.say(f"Set Stage {axis} to a whole increment of 1–{MAX_SEARCH_INCREMENT:,} steps before searching.")
                        return
                    dialog.pitch[axis].setValue(int(step))
                    dialog.rates[axis].setValue(getattr(self.host.manual_tab, axis.lower() + "_speed_bx").value())
            except Exception:
                p.say("Could not preview the microscope view.")
                return
            try:
                if not dialog.exec_() or not dialog.start.isEnabled() or not valid() or axes != self.active():
                    p.say("Boundary search cancelled.")
                    return
                search = CornerSearch(dialog.plan, axes, value,
                                      increments=tuple(dialog.pitch[a].value() for a in "XY"),
                                      limits=tuple(dialog.caps[a].value() for a in "XY"),
                                      speeds=tuple(dialog.rates[a].value() for a in "XY"))
            finally:
                dialog.deleteLater()
            self.anchor = None
            result = p.travel.start(key, lambda: state_key(self.host), (), max(search.speeds.values()), search=search)
        p.say(result)

    def measured(self, job, area):
        p = self.panel
        if job.chat_generation != p.chat_generation:
            return
        move = job.reviewed_move
        receipt = dict(action=job.purpose, requested=move.public(),
                       acknowledged_delta_steps=sum(n for _, n in job.executed),
                       stop_requested=job.halt.is_set(),
                       completed=job.ok, actual_motion="unverified", final_rev_s=job.speed)
        if job.communication_failure:
            receipt["communication_failure"] = job.communication_failure
        if job.ok and move.detect and p.check_timer.isActive():
            p.session.record("motor_result", **receipt)
            return
        if job.before is None or not job.ok:
            p.session.completed(job.operator_epoch, "motor_result", **receipt)
            return
        p.session.record("motion_ended", **receipt)
        position, epoch = self.position(), p.session.epoch
        before = job.before
        observation = self.waiting if job.probe else None
        def after():
            if (not position or self.position() != position or epoch != p.session.epoch or
                    not p.isVisible() or p.host.isMinimized() or area != p.travel.view_key()
                    or p.travel.active or self.scan.worker):
                return
            try:
                estimate = shift_estimate(before, thumbnail(self.host.image_frame_manager.get_screenshot()))
            except Exception:
                estimate = dict(status="comparison unavailable")
            detail = estimate["status"]
            if "right_percent" in estimate:
                x, y = estimate["right_percent"], estimate["down_percent"]
                parts = [f"{abs(v)}% {positive if v > 0 else negative}"
                         for v, positive, negative in ((x, "right", "left"), (y, "down", "up")) if v]
                detail += " · " + (", ".join(parts) or "no measurable shift")
            visible_shift = bool(estimate.get("right_percent") or estimate.get("down_percent"))
            if not job.probe or (observation and observation is self.waiting):
                p.announce("Local image comparison · " + detail + ". Check the live view.")
                if job.probe:
                    if visible_shift:
                        self.ask_side()
                    else:
                        self.ask_shift()
            p.session.completed(job.operator_epoch, "motor_result", **receipt, comparison=estimate)
        QTimer.singleShot(500, after)

    def finished(self, job, area):
        if (not job.ok or job.halt.is_set() or not self.panel.isVisible() or job.mc is not self.scan.mc()
                or job.revision != job.mc.revision or area != self.panel.travel.view_key()
                or not self.scan._controller_ready()):
            self.cancel()
            message = job.result if not job.ok else "Setup changed. Check the stage before continuing."
            if job.probe and job.communication_failure:
                message += " This partial test cannot verify an axis direction."
            self.panel.announce(message)
            return
        if job.probe:
            if not self.moves or getattr(job, "chat_generation", None) != self.panel.chat_generation:
                return
            self.draft_binding = self.position()
            self.until = monotonic()+120
            self.waiting = job.probe, self.draft_binding, self.until
            count = sum(n for _, n in job.executed)
            self.panel.announce(f"Controller acknowledged +{job.probe} {count} steps. "
                                "Physical movement unverified.")
            if job.before is None:
                self.ask_side()
            else:
                self.panel.suggest()
        else:
            self.anchor = (self.location(), job.search.corner)
            self.panel.log.picture(job.frame[:, :, ::-1].copy(), "Chip boundary")
            self.panel.announce(job.result + " " + self.direction())
            self.panel.suggest("Scan from here", "Vertical first", "Horizontal first", "Check view")
