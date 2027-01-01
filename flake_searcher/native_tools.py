"""App-owned capabilities. Native clients own the dialogue, tool choice and retries."""
import json
from time import monotonic

from .agent_actions import state_key
from .stage_map import CORNERS, EDGES
from .instrument_tools import InstrumentTools, text
from .lab_thread import measure, READINGS


def spec(name, description, **fields):
    return dict(name=name, description=description,
                inputSchema=dict(type="object", properties=fields, required=list(fields),
                                 additionalProperties=False))


class NativeTools(InstrumentTools):
    embedded = True

    def __init__(self, runtime):
        self.runtime = runtime
        super().__init__(runtime.panel, image=self.frame)
        self.owner = None
        self.motion_receipt = None
        self.inside = False
        self.history_allowed = False
        self.running_since = self.inspection = None
        self.review_token = self.review_result = None
        self.deciding = False
        self.connection_requested = False
        self.read_only = False
        self.display = None
        self.clear_view()

    def clear_view(self):
        self.rgb = self.frame_key = None
        self.shared = self.declined = False

    def field_key(self):
        p = self.panel
        scan = p.host.autoscan_tab
        mc = scan.mc()
        return (self.runtime.turn, p.travel.view_key(), scan.scan_number, mc,
                getattr(mc, "revision", None), p.travel.version)

    def valid_view(self):
        p = self.panel
        return (self.runtime.can_call() and self.runtime.tools is self and not self.read_only
                and p.isVisible() and not p.host.isMinimized() and not p.instrument_link.moving()
                and self.frame_key == self.field_key())

    def sharing_enabled(self):
        return (self.valid_view() and not self.runtime.realtime
                and self.runtime.share_area == self.panel.travel.view_key())

    def capture_field(self):
        from PyQt5.QtWidgets import QApplication
        key = self.field_key()
        if self.rgb is None or key != self.frame_key:
            if QApplication.activeModalWidget() or QApplication.activePopupWidget():
                raise ValueError("Close the dialog before capture.")
            self.clear_view()
            rgb = self.panel.host.image_frame_manager.get_screenshot()
            if rgb is None or rgb.nbytes > 36_000_000:
                raise ValueError("Frame unavailable.")
            self.rgb, self.frame_key = rgb.copy(order="C"), key
        return self.rgb

    def tools(self):
        items = super().tools()
        for item in items:
            if item["name"] in ("calibrate_axes", "move_stage"):
                props = item["inputSchema"]["properties"]
                for key in ("speed", "x_speed", "y_speed", "source", "explanation"):
                    props.pop(key, None)
                item["description"] = (
                    "Preview two positive motor tests. Fresh tests use each axis’s current Stage step count. "
                    "Use steps for both OR x_steps and/or y_steps only at the operator's request. "
                    "Never invent numbers. Omit overrides unless the operator asked for them."
                    if item["name"] == "calibrate_axes" else
                    "Preview a single jog up to 6000 steps. Use preview_leg for larger distances. Use signed motor or a verified view direction. Detection is optional."
                ) + " Fresh proposals inherit Stage distance and speed. Only override on request. Revises a matching draft. Opens port chooser if offline. Preserves speeds. No execution."
        if not self.runtime.vision:
            items = [item for item in items if item["name"] != "view"]
        if self.runtime.vision:
            for item in items:
                if item["name"] == "view":
                    item["description"] = ("See the microscope frame for this turn. Same frame as check_detector. "
                                           "Shared once with operator permission. A new message gets a fresh frame.")
            items.append(spec("desktop_view", "Request one screenshot of the display containing the app. "
                              "Use only for an explicit desktop question. Use view for the microscope. "
                              "Use experiment for the app status, clearance prompt and its location."))
            items.append(spec("navigate_display", "Offer one reviewed desktop click or scroll outside "
                              "Flake Searcher. Requires disconnected stage, explicit user request, and "
                              "a fresh desktop_view. Never use on hardware controls. X,Y range 0 to 1000.",
                              action=dict(type="string", enum=["click","scroll_up","scroll_down"]),
                              x=dict(type="integer", minimum=0, maximum=1000),
                              y=dict(type="integer", minimum=0, maximum=1000)))
            items.append(spec("point_on_display", "Offer to move the desktop cursor without clicking, "
                              "only on request after desktop_view. Coordinates from 0 (left/top) to 1000 "
                              "(right/bottom). Each screenshot permits a single reviewed point.",
                              x=dict(type="integer", minimum=0, maximum=1000),
                              y=dict(type="integer", minimum=0, maximum=1000)))
        items.extend([
            spec("copy_text", "Offer text for the operator to copy to the OS clipboard. Never pastes, "
                 "types or reads the clipboard. Use only on request.", text=dict(type="string",maxLength=1500)),
            spec("motion_rate", "Only for explicit speed changes. Revise one motor's speed in an existing "
                 "jog or calibration preview. Preserves distances. No execution.",
                 axis=dict(type="string", enum=["X", "Y"]),
                 rev_per_second=dict(type="number", minimum=.008, maximum=.4)),
            spec("preview_boundary", "Prepare local camera-guided navigation to a specified chip edge or corner. "
                 "Offers connection and axis checks if needed, then a chip preview with signed "
                 "limits. Operator reviews each step locally. No motion from this call. Ask which target if unclear.",
                 target=dict(type="string", enum=list(CORNERS + EDGES))),
            spec("request_run", "Wait for one operator decision on the latest jog, axis probe or scan in chat. "
                 "Text only. Skip for voice. Only for explicit execution requests. Never retry a refusal."),
            spec("stop_motion", "Request immediate local Stop of active travel or scan."),
            spec("candidate_field", "Look up a hit in the latest scan without moving. Use 0 for start or "
                 "a 1-based candidate region number. Several regions can share one positive field. "
                 "Use this before discussing numbered returns. Never infer positions from counts.",
                 number=dict(type="integer", minimum=0)),
            spec("check_detector", "Run Find on this turn's microscope frame using the selected detectors. "
                 "Returns measured candidate counts and detector labels, without sending pixels."),
            spec("detector_catalog", "List available bundled Find detector labels for select_detector."),
            spec("select_detector", "Load only the requested detector. Use the exact detector_catalog label. "
                 "Use A (primary) by default, B only when explicitly pairing. Empty label removes B. "
                 "Direct voice applies a clear current choice. Check applied and actual detectors.",
                 slot=dict(type="string", enum=["A", "B"]), label=dict(type="string")),
            spec("calculate", "Offer a reviewed JavaScript calculation. Provide a function body returning "
                 "a small JSON value. No modules or host access. Four-second time limit.",
                 source=dict(type="string", maxLength=8000)),
            spec("scan_history", "Past scans only. For current microscope observations use check_detector or view. "
                 "Read saved scans across restarts after local consent, newest first. "
                 "Offset 0 is newest. Return 12 summaries, or set show_folder to show a local "
                 "folder link for one record. Historical data cannot authorize navigation.",
                 offset=dict(type="integer", minimum=0, maximum=10000), show_folder=dict(type="boolean")),
            spec("watch_scan", "Offer recurring read-only observations for the running scan. "
                 "Only on explicit request. Operator chooses counts or images and can stop anytime.",
                 goal=dict(type="string", maxLength=600)),
            spec("experiment", "Read current connection, verified port, directions, motion, detector selection, "
                 "scan progress, recent local results and voice reviews. Read again after changes."),
            spec("notebook", "Offer an editable text report, or ask operator to choose a text, code or CSV file. "
                 "Only text explicitly shared by the user comes back. Pass empty draft for import.",
                 draft=dict(type="string", maxLength=8000)),
            spec("preview_voice_setup", "Only during signed-in ChatGPT live voice, offer a supervised "
                 "XY setup review using current Stage settings. Set measure to true for camera-based "
                 "direction checks. Never confirms, opens a port, or moves the instrument.",
                 measure=dict(type="boolean")),
            spec("preview_line", "Offer a hands-free XY line. Frame measures one field with overlap. "
                 "Leg uses remaining clearance. Edge stops at the first edge, base at full off-chip. "
                 "Use detect=true to run Find and save hit frames on the way. Same needs prior motion.",
                 direction=dict(type="string", enum=["left","right","up","down","same"]),
                 mode=dict(type="string", enum=["frame","leg","edge","base"]), detect=dict(type="boolean")),
            spec("preview_position", "Offer absolute raw XY counts on this connection. 0,0 is not homing. "
                 "X first, 20,000 steps combined at most.", x=dict(type="integer"), y=dict(type="integer")),
            spec("preview_leg", "Offer longer directional travel. Positive steps up to 20,000. "
                 "Only for 'keep going' with voice clearance, use 0 for one bounded leg.",
                 direction=dict(type="string", enum=["left","right","up","down","+X","-X","+Y","-Y"]),
                 steps=dict(type="integer")),
            spec("controls", "Offer a local app control for operator review. For connection problems read experiment and "
                 "last_connection_check. Direct voice discovery runs locally. Only use recheck_missed_flake "
                 "for a flake missed by the detector. Other controls are offers. Do not poll pending controls. "
                 "For one pass use seek_edge (first edge) or seek_base (full off-chip field). "
                 "Use smart_visit to offer Smart Go for a numbered candidate. It compares the saved "
                 "field locally and requires separate on-screen review for any correction. "
                 "undo_scan and redo_scan revise the scan draft only.",
                 action=dict(type="string", enum=["connect","load","second","inspect","recheck_missed_flake","focus",
                     "autofocus","colour","neural","review","slower","origin","visit","smart_visit","alerts_voice",
                     "alerts_chat","alerts_off","path","preview_trial","retest_axes","seek_base","seek_edge","undo_scan","redo_scan"]),
                 # A string keeps the tool compatible with providers without union types.
                 detail=dict(type="string", description="Empty except visit or smart_visit (1-based candidate region number) "
                             "or path (JSON XY pairs).")),
        ])
        return items

    def frame(self):
        if self.runtime.vision:
            return self.panel.instrument_link.image(embedded=True, frame=self.rgb,
                                                   sharing=None if self.runtime.realtime else self)

    def call(self, name, args):
        if self.inside or not self.runtime.can_call():
            return text("No active turn.", True)
        if (self.review_token is not None or self.deciding) and name != "stop_motion":
            return text("A local decision is in progress. Wait for its result.", True)
        self.inside = True
        try:
            result = self.apply(name, args)
            if not self.runtime.can_call() or self.runtime.tools is not self:
                return text("Session ended.", True)
            return result
        except (TypeError, ValueError, KeyError, RuntimeError, OSError, AttributeError, OverflowError):
            return text("Request failed. Check the arguments and read current state.", True)
        finally:
            self.inside = False

    def connect_stage(self):
        p = self.panel
        from .agent_actions import apply_action
        if p.host.autoscan_tab._controller_ready():
            return text(dict(already_connected=True, stage=measure(p.host, "stage")))
        if self.runtime.realtime:
            return text(dict(connected=False, last_local_check=p.voice_motion.connection_status(),
                             instruction="Read experiment for current state. Local Direct handles connection. "
                                         "Do not ask for a port or claim an attempt without a local result."), True)
        if self.connection_requested:
            return text("Connection already requested this turn. Do not retry.", True)
        self.connection_requested = True
        self.owner = self.motion_receipt = None
        p.dismiss()
        p.line("App", "Choose the stage port to connect. No movement will be sent.")
        def current():
            return (self.runtime.tools is self and self.runtime.can_call() and
                    not self.read_only and p.isVisible() and not p.host.isMinimized()
                    and not p.instrument_link.moving())
        status = apply_action(p, "connect", state_key(p.host), still_current=current)
        if not self.runtime.can_call() or self.runtime.tools is not self:
            return text("Session ended.", True)
        connected = current() and p.host.autoscan_tab._controller_ready()
        self.read_only = self.read_only or not connected
        p.line("App", status)
        p.refresh()
        return text(dict(connection=status, connected=connected, stage=measure(p.host, "stage"),
                         motion_tested=False), not connected)

    def travel_offer(self, name, args):
        from .motion_draft import DIRECTIONS, stage_settings
        p = self.panel
        axes, mc = p.axes.active(), p.host.autoscan_tab.mc()
        if not axes or not mc or p.axes.waiting or p.capture_context or p.check_timer.isActive() or p.travel.smart.ticket:
            return text("Connect and check axes first. Finish pending observations.", True)
        x, y = mc.get_x(), mc.get_y()
        if name == "preview_position":
            if any(type(n) is not int for n in args.values()):
                return text("Use integer controller counts.", True)
            dx, dy = args["x"]-x, args["y"]-y
        else:
            side, steps = args["direction"], args["steps"]
            if side not in DIRECTIONS or type(steps) is not int or not 0 <= steps <= 20000:
                return text("Check direction and whole distance.", True)
            axis, sign = DIRECTIONS[side]
            if side in ("left", "right", "up", "down"):
                axis, sign = axes.command(axis, sign)
            if not steps:
                if not p.voice_motion.valid():
                    return text("Specify a distance or set up hands-free XY for one cleared leg.", True)
                scope = p.voice_motion.scope
                i = "XY".index(axis)
                steps = min(20000, sign*((scope.high if sign > 0 else scope.low)[i] - (x, y)[i]))
                if steps <= 0:
                    return text("No travel remaining in that direction.", True)
            dx, dy = (sign*steps, 0) if axis == "X" else (0, sign*steps)
        if not 0 < abs(dx)+abs(dy) <= 20000:
            return text("Already at those counts." if not dx and not dy else "Over 20,000 steps.", True)
        speeds = stage_settings(p.host)
        speed = min(.4, *(speeds[a]["rev_s"] for a, n in zip("XY", (dx, dy)) if n))
        if not .008 <= speed <= .4:
            return text("Check Stage speed.", True)
        p.dismiss()
        p.axes.cancel()
        self.owner = self.motion_receipt = None
        target = (x+dx, y+dy, speed)
        p.pending = ("raw_xy", state_key(p.host), monotonic()+60, target, 0)
        p.apply.setText("Review XY route…")
        p.apply.setEnabled(not self.runtime.busy)
        p.apply.show()
        p.line("App", f"Controller target X {target[0]}, Y {target[1]}. X {dx:+} then Y {dy:+} steps "
               f"at {speed:g} rev/s. Stops at the target. Stop or Esc to interrupt.")
        return text(dict(target_x=target[0], target_y=target[1], dx=dx, dy=dy, rev_s=speed, executed=False))

    def apply(self, name, args):
        p = self.panel
        choice = next((i for i in self.tools() if i["name"] == name), None)
        if not choice or not isinstance(args, dict):
            return text("Unknown tool or invalid arguments.", True)
        schema = choice["inputSchema"]
        if set(args) - schema["properties"].keys() or set(schema.get("required", [])) - args.keys():
            return text("Use the fields in the tool schema.", True)
        p.tool_trace(name)
        if name == "controls" and args.get("action") == "inspect" and args.get("detail") == "":
            name, args = "check_detector", {}
        if name in READINGS or name == "drafts":
            return super().call(name, args)
        if name == "detector_catalog":
            from .library import bundled_detectors
            return text(sorted(bundled_detectors()))
        if name == "candidate_field":
            from .scan_memory import candidate_reading
            try:
                return text(candidate_reading(p.host.autoscan_tab, args["number"]))
            except ValueError as error:
                return text(str(error), True)
        if name == "experiment":
            motion = p.voice_motion
            clearance = motion.spoken.reading()
            return text(dict(previous_conversation=(self.runtime.recent[-2:] if self.runtime.realtime and
                                                     not self.runtime.browser_speech else []),
                             active_tab=p.host.tab_widget.tabText(p.host.tab_widget.currentIndex()),
                             stage=measure(p.host, "stage"),
                             detectors=measure(p.host, "detectors")["find"],
                             scan=measure(p.host, "scan")["counts"],
                             detector_review=motion.workflow.reading(),
                             search_filters=(list(motion.workflow.goal[2].values())
                                             if motion.workflow.candidates() else []),
                             training=p.training_summary, orientation=p.axes.direction(),
                             voice=dict(hands_free=p.hands_free.isChecked(), xy_review=p.voice_motion.valid(),
                                        strategy=p.policy.mode, awaiting_clearance=clearance["pending"],
                                        clearance=clearance, measuring_axes=motion.checking,
                                        last_connection_check=motion.connection_status(),
                                        automatic_screenshots=bool(self.runtime.voice_images()),
                                        awaiting_route=bool(p.voice_motion.code),
                                        level="direct" if p.voice_motion.level.currentIndex() else "review",
                                        save_line_hits=p.voice_motion.follow.detect,
                                        speak_replies=(p.call_speak if p.native.realtime else p.speak).isChecked(),
                                        interrupt_during_playback=p.interrupt_voice,
                                        realtime=self.runtime.realtime,
                                        personal_stop_phrase_count=len(p.lab.stops)),
                             last_frame=p.session.read("read_view")["last_frame"],
                             events=[e for _, e in p.session.events]))
        if self.runtime.observing:
            return text("Automated observations allow measurements only.", True)
        if name == "controls" and args.get("action") == "connect" and self.runtime.realtime and not args.get("detail"):
            # A voice tool may report the local outcome, never open or retry hardware.
            return self.connect_stage()
        if name == "stop_motion":
            self.read_only = True
            self.owner = self.motion_receipt = None
            p.stop_scan(from_runtime=True)
            return text("Stop requested. An in-flight command can still finish.")
        bridge = self.runtime.browser_voice
        if self.runtime.realtime and bridge and bridge.direct and bridge.local_turn:
            if name == "select_detector":
                # A local selection may have completed while the model was
                # composing the same request. Report state without reapplying.
                from .library import bundled_detectors
                pipe = p.host.A_Eye_Tab.pipeline
                slot, label = args.get("slot"), args.get("label")
                current = {"A": pipe.active_path, "B": pipe.second_path}.get(slot) if isinstance(slot, str) else None
                if current and isinstance(label, str) and bundled_detectors().get(label) == current:
                    return text(dict(applied=False, already_selected=True, handled_locally=True,
                                     detectors=measure(p.host, "detectors")["find"]))
            if name == "preview_voice_setup":
                # Report the real disposition. A duplicate preview cannot
                # replace, extend or resurrect the operator's review.
                current = p.voice_motion.spoken.reading()
                return text(dict(preview=current["pending"], executed=False, created=False,
                                 clearance=current, handled_locally=True,
                                 status="Already handled locally. Do not retry or ask for confirmation."))
            return text("The app handled this turn locally. Read experiment for current status. Do not retry.", True)
        if self.read_only:
            return text("No change made. Read experiment for current state. A fresh spoken request in Agent "
                        "can resume controls. No typed message is required." if self.runtime.realtime else
                        "Only readings are available until the operator sends another message.", True)
        if name == "preview_voice_setup":
            motion = p.voice_motion
            if (not self.runtime.realtime or not bridge or not bridge.direct or not motion.source()
                    or motion.spoken.pending or type(args.get("measure")) is not bool):
                return text("No new live setup review available. Read experiment. No movement.", True)
            status = motion.spoken.prepare(None, 10, retest=args["measure"])
            p.line("App", status)
            return text(dict(preview=bool(motion.spoken.pending), executed=False, status=status))
        if name == "watch_scan" and not self.runtime.realtime and p.isVisible():
            ok = self.runtime.observer.configure(args["goal"])
            return text("Observation enabled." if ok else "No observation authorized.", not ok)
        if (not p.isVisible() or p.host.isMinimized() or
                (p.instrument_link.moving() and not (name == "controls" and
                 args.get("action") in ("slower","alerts_voice","alerts_chat","alerts_off")))):
            return text("Keep Agent visible. Wait for motion to finish before local review.", True)
        if name == "select_detector":
            from .desktop_review import available, confirm
            from .library import bundled_detectors
            slot, label = args["slot"], args["label"]
            if slot not in ("A", "B") or not isinstance(label, str) or (not label and slot != "B"):
                return text("Use A or B and an exact detector label.", True)
            path = bundled_detectors().get(label)
            if label and not path:
                return text("Unknown detector. See detector_catalog.", True)
            find = p.host.A_Eye_Tab
            def current():
                return find.pipeline.second_path if slot == "B" else find.pipeline.active_path
            if self.runtime.realtime and p.voice_motion.source() and current() != path:
                workflow = p.voice_motion.workflow
                direct = workflow.direct_request()
                if direct and label and workflow.goal:
                    options = workflow.candidates()
                    if label not in options or len(options) != 1:
                        return text("No change. Check detector_catalog and clarify only the missing "
                                    "material, objective or method. Do not guess.", True)
                prompt = workflow.propose(slot, label)
                if direct:
                    p.line("App", workflow.select())
                    return text(dict(applied=True, detectors=measure(p.host, "detectors")["find"]))
                p.line("App", prompt)
                return text(dict(applied=False, voice_review=prompt))
            def ready():
                return (available(self) and not p.pending and not p.capture_context and not p.check_timer.isActive()
                        and not (find.worker and find.worker.isRunning()))
            if not ready():
                return text("Finish pending work before switching detectors.", True)
            if current() != path:
                before = p.view_key()
                question = f"Use {label} in Find slot {slot}?" if label else "Remove detector B from Find?"
                if not confirm(p, "Change Find detector?", question, "Apply"):
                    self.read_only = True
                    return text("Declined. Do not retry.", True)
                if not ready() or before != p.view_key() or (label and bundled_detectors().get(label) != path):
                    return text("Setup changed. Nothing loaded.", True)
                find.select_model(path, second=slot == "B")
                if current() != path:
                    return text("Selection failed. Check the model and objective compatibility in Find.", True)
                p.line("App", f"Find {slot} · " + (label or "Removed"))
            return text(measure(p.host, "detectors"))
        if name == "check_detector":
            from .desktop_review import available
            if p.host.A_Eye_Tab.pipeline._model is None:
                return text("No detector loaded.", True)
            view = p.view_key()
            find = p.host.A_Eye_Tab
            def can_inspect():
                return available(self) or (self.runtime.realtime and self.runtime.can_call()
                                           and self.runtime.tools is self and p.voice_motion.workflow.available())
            if (p.capture_context or p.check_timer.isActive() or p.pending or not can_inspect()
                    or (find.worker and find.worker.isRunning())):
                return text("Wait for pending local work to finish.", True)
            frame = self.capture_field()
            if not can_inspect() or p.view_key() != view or not self.valid_view():
                return text("Setup changed.", True)
            p.capture(False, rgb=frame)
            if not p.capture_context:
                return text("No capture started.", True)
            self.inspection = (view, monotonic())
            return text("Local detector running.")
        if name == "calculate":
            from .lab_compute import review
            return review(self, args["source"])
        if name == "scan_history":
            from .lab_history import lookup
            return lookup(self, args["offset"], args["show_folder"])
        if name == "copy_text":
            from .desktop_review import copy_text
            if copy_text(self, args["text"]):
                return text("Operator copied the reviewed text. Nothing was pasted.")
            return text("No clipboard change.", True)
        if name == "navigate_display":
            ref, self.display = self.display, None
            if ref and ref.navigate(self, args["x"], args["y"], args["action"]):
                return text("Desktop event sent. The application outcome is unverified.")
            return text("No verified desktop event. Check locally. Do not repeat.", True)
        if name == "point_on_display":
            ref, self.display = self.display, None
            if ref and ref.point(self, args["x"], args["y"]):
                return text("Pointer moved. Nothing clicked.")
            return text("No verified pointer move. A fresh reviewed screenshot is required.", True)
        if name == "desktop_view":
            if self.runtime.voice_images() and not self.runtime.voice_image_ready:
                return text("No new voice request. Use experiment for local state.", True)
            from .desktop_review import DisplayReference
            self.display = None
            screen = p.screen()
            geometry = screen.geometry()
            image = p.instrument_link.image(embedded=True, desktop=True)
            if not image:
                return text("No desktop image shared.", True)
            if screen is p.screen() and screen.geometry() == geometry:
                self.display = DisplayReference(screen, image)
            import base64
            return dict(isError=False, content=[dict(type="image", mimeType="image/png",
                        data=base64.b64encode(image).decode("ascii"))])
        if name == "notebook":
            from .lab_notebook import notebook
            draft = args["draft"]
            if not isinstance(draft, str) or len(draft) > 8000:
                raise ValueError()
            if notebook(p, draft):
                return text(dict(operator_shared_text=p.notes))
            return text("Editor closed. No contents shared or save confirmed.", True)
        if name == "preview_line":
            direction = args["direction"]
            if (direction not in schema["properties"]["direction"]["enum"] or type(args["detect"]) is not bool
                    or args["mode"] not in schema["properties"]["mode"]["enum"]):
                return text("Check the line request.", True)
            self.owner = self.motion_receipt = None
            try:
                result = p.voice_motion.follow.propose(args["mode"], "" if direction == "same" else direction,
                                                       args["detect"])
            except ValueError as error:
                return text(str(error), True)
            return text(dict(preview=result, executed=False))
        if name in ("preview_position", "preview_leg"):
            follow = p.voice_motion.follow
            if (name == "preview_leg" and p.voice_motion.valid() and follow.detect
                    and args["direction"] in ("left", "right", "up", "down")):
                try:
                    offer = follow.propose("leg", args["direction"], True, args["steps"])
                except ValueError as exc:
                    return text(str(exc), True)
                return text(dict(preview=offer, executed=False))
            return self.travel_offer(name, args)
        if name == "preview_boundary":
            target = args["target"]
            if target not in CORNERS + EDGES:
                return text("Choose a specific boundary first.", True)
            if p.axes.waiting or p.capture_context or p.check_timer.isActive():
                return text("Finish the current observation first.", True)
            if not p.host.autoscan_tab._controller_ready():
                connection = self.connect_stage()
                if connection["isError"]:
                    return connection
            p.dismiss()
            p.axes.begin(target)
            self.owner = p.pending
            if not self.owner or not p.axes.proposal:
                return text("No preview available. Check Stage and the microscope view.", True)
            self.motion_receipt = None
            if not self.runtime.realtime:
                p.apply.setEnabled(False)
            return text(dict(target=target, next_local_review=p.axes.proposal[0],
                             motion=p.axes.describe_draft(), executed=False, approval_scope="one step only",
                             instruction="Explain the preview. Ask about supervision, clearance on each axis and "
                                         "physical stop access before suggesting approval. Do not poll."))
        if name == "controls":
            from .local_tools import decode_message
            action, detail = args["action"], args["detail"]
            if action not in schema["properties"]["action"]["enum"] or not isinstance(detail, str):
                raise ValueError()
            if action == "connect":
                if detail:
                    raise ValueError()
                return self.connect_stage()
            if action == "recheck_missed_flake":
                action = "diagnose"
            if action == "preview_trial":
                if not p.scan_chat.public_state():
                    return text("Create a scan draft first.", True)
                p.scan_chat.trial()
                self.owner = p.pending
                return text(self.drafts())
            if action == "path":
                params = dict(points=json.loads(detail))
            elif action in ("visit", "smart_visit"):
                params = dict(number=int(detail))
            else:
                if detail:
                    raise ValueError()
                params = dict(action=action)
            tool = "visit" if action == "smart_visit" else action if action in ("path", "visit") else "instrument"
            reply = decode_message(dict(content="", tool_calls=[dict(function=dict(name=tool, arguments=params))]))
            p.request_key = state_key(p.host)
            p.question_key = p.scan_chat.current_key()
            p.receive(reply, manual=True, smart=action == "smart_visit")
            p.busy(self.runtime.busy)
            self.owner = None
            return text(dict(pending=p.pending[0] if p.pending else None, executed=False))
        if name == "request_run":
            return self.review()
        if name == "view":
            self.capture_field()
            if self.declined:
                return text("Image declined. Do not retry.", True)
            if self.shared:
                return text("This turn's frame was already shared. Refer to that image.")
            result = super().call(name, args)
            self.declined = result["isError"]
            self.shared = not self.declined
            return result
        if name == "move_stage" and args.get("direction") in ("left", "right", "up", "down") and not p.axes.active():
            return text("View directions are unverified. Check axes first. Do not guess a motor direction.", True)
        self.owner = None
        self.motion_receipt = None
        before = p.axes.describe_draft()
        if name == "move_stage" and before and len(before["moves"]) != 1:
            args = dict(args, source="stage")
        if name == "motion_rate":
            axis, rate = args["axis"], args["rev_per_second"]
            if (not before or axis not in [m["motor"] for m in before["moves"]]
                    or type(rate) not in (int, float) or not .008 <= rate <= .4):
                return text("Provide a motor in the current preview and 0.008 to 0.4 rev/s.", True)
            if len(before["moves"]) == 1:
                m = before["moves"][0]
                name = "move_stage"
                args = dict(direction=("+" if m["signed_steps"] > 0 else "-") + axis,
                            source="draft", speed=rate, detect="yes" if m["detect_after"] else "no")
            else:
                name = "calibrate_axes"
                args = {"source": "draft", axis.lower() + "_speed": rate}
        p.dismiss()
        result = super().call(name, args)
        if not result["isError"]:
            self.owner = p.pending
            if self.owner and not self.runtime.realtime:
                # Only make the button actionable when the runtime waits or finishes.
                p.apply.setEnabled(False)
            after = p.axes.describe_draft()
            if name != "edit_scan" and after:
                from .motion_draft import stage_settings
                base = stage_settings(p.host)
                if before and args.get("source") != "stage" and len(before["moves"]) == len(after["moves"]):
                    for m in before["moves"]:
                        base[m["motor"]] = dict(steps=m["signed_steps"], rev_s=m["rev_s"])
                self.motion_receipt = after
                changes = {}
                for m in after["moves"]:
                    a = m["motor"]
                    changes[a] = {k: dict(previous=base[a][k], proposed=v)
                                  for k,v in (("steps",m["signed_steps"]),("rev_s",m["rev_s"]))
                                  if base[a][k] != v}
                result["content"].append(dict(type="text", text=json.dumps(
                    dict(changes=changes, applied=False, instruction="Check all changed values against intent."))))
        return result

    def readback(self):
        p = self.panel
        if self.owner is not None and self.motion_receipt and (
                self.owner is not p.pending or self.owner[2] <= monotonic()):
            if self.owner is p.pending:
                p.dismiss()
            p.line("App", "This movement preview is no longer actionable. Check Stage before requesting a new one.")
            return
        if self.owner is not None and self.owner is p.pending and self.motion_receipt:
            if self.motion_receipt != p.axes.describe_draft() or self.owner[1] != state_key(p.host):
                p.dismiss()
                p.line("App", "The setup changed. The movement preview expired.")
                return
            rows = [f'{m["motor"]} {m["signed_steps"]:+} steps at {m["rev_s"]:g} rev/s'
                    for m in self.motion_receipt["moves"]]
            p.line("Unapproved preview", "\n".join(rows))

    def review(self):
        p = self.panel
        token, self.owner = self.owner, None
        if (not token or token is not p.pending or token[1] != state_key(p.host)
                or token[2] <= monotonic() or self.runtime.realtime):
            return text("Cannot run from this tool. Check the local voice review or on-screen button.", True)
        if token[0] == "axis_setup" and p.axes.proposal and p.axes.proposal[0] in ("move", "probe"):
            move = p.axes.proposal[1]
            details = f"Motor {move.label()} at {move.speed:g} rev/s. The stage stays there."
            if move.compare or move.detect:
                details += " Includes a local image check."
        elif token[0] == "scan" and p.scan_chat.operation == "start" and p.scan_chat.public_state():
            details = p.scan_chat.draft.summary(p.scan_chat.name, True, p.alerts.mode or "off")
        else:
            return text("Complete setup locally first.", True)
        self.review_token = token
        self.review_result = text("Awaiting local review.")
        p.suggest()
        p.trial_btn.hide()
        p.edit_scan.hide()
        p.line("Review", details + "\nCheck clearance and keep the hardware stop within reach.")
        p.apply.setEnabled(True)
        p.decline.show()
        p.voice_status("Review the action above or decline.")
        return self.review_result

    def decide(self, approve):
        if self.deciding or self.review_token is None:
            return
        self.deciding = True
        try:
            self._decide(approve, self.review_result)
        finally:
            self.deciding = False

    def _decide(self, approve, result):
        p = self.panel
        token, self.review_token = self.review_token, None
        if (not approve or self.runtime.tools is not self or not self.runtime.can_call()
                or self.read_only or not p.isVisible() or p.host.isMinimized()
                or p.pending is not token or token[1] != state_key(p.host) or token[2] <= monotonic()
                or p.instrument_link.moving()):
            self.read_only = True
            if token is p.pending:
                p.dismiss()
            result.update(text("Declined or stale. No action authorized. Do not retry.", True))
            return
        started = monotonic()
        p.accept()
        if self.runtime.tools is not self or self.review_result is not result or not self.runtime.can_call():
            return
        if token[0] == "axis_setup" and p.travel.active:
            self.running_since = started
        elif token[0] != "scan" or not p.host.autoscan_tab.worker:
            self.read_only = True
            p.dismiss()
            result.update(text("Nothing started. Check the setup. Do not retry.", True))
            return
        result.update(text(dict(local_review="approved", stage=measure(p.host, "stage"),
                                scan=measure(p.host, "scan")["counts"], completed=False)))
