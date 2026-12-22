"""App-owned capabilities. Native clients own the dialogue, tool choice and retries."""
import json
from time import monotonic

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QMessageBox

from .agent_actions import state_key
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
        self.read_only = False
        self.display = None

    def tools(self):
        items = super().tools()
        for item in items:
            if item["name"] in ("calibrate_axes", "move_stage"):
                props = item["inputSchema"]["properties"]
                for key in ("speed", "x_speed", "y_speed", "source", "explanation"):
                    props.pop(key, None)
                item["description"] = (
                    "Preview two positive motor tests. Use steps for both OR x_steps and/or y_steps."
                    if item["name"] == "calibrate_axes" else
                    "Preview a single jog. Use signed motor or mapped direction. Detection is optional."
                ) + " Revises matching draft or starts from Stage settings. Preserves speeds. No execution."
        if not self.runtime.vision:
            items = [item for item in items if item["name"] != "view"]
        if self.runtime.vision:
            items.append(spec("desktop_view", "Request one reviewed screenshot of the display containing the app. "
                              "Use only for an explicit desktop question. Use view for the microscope."))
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
                 rev_per_second=dict(type="number", minimum=.008, maximum=.1)),
            spec("request_run", "Ask operator to run your most recent displayed jog, axis probe or scan. "
                 "Only for an explicit request to execute. Requires a separate local confirmation. "
                 "Recheck stage or scan afterwards. Never retry a declined request."),
            spec("stop_motion", "Request immediate local Stop of active travel or scan."),
            spec("experiment", "Check current training, recent local inspection, orientation and controller events."),
            spec("notebook", "Offer an editable text report, or ask operator to choose a text, code or CSV file. "
                 "Only text explicitly shared by the user comes back. Pass empty draft for import.",
                 draft=dict(type="string", maxLength=8000)),
            spec("controls", "Offer a local app control for operator review. An offer is not execution.",
                 action=dict(type="string", enum=["connect","load","second","inspect","diagnose","focus",
                     "autofocus","colour","neural","review","slower","origin","visit","alerts_voice",
                     "alerts_chat","alerts_off","path","preview_trial","retest_axes"]),
                 # A string keeps the tool compatible with providers without union types.
                 detail=dict(type="string", description="Empty except visit (1-based index) or path (JSON XY pairs).")),
        ])
        return items

    def frame(self):
        if self.runtime.vision:
            return self.panel.instrument_link.image(embedded=True)

    def call(self, name, args):
        if self.inside or not self.runtime.can_call():
            return text("No active turn.", True)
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

    def apply(self, name, args):
        p = self.panel
        choice = next((i for i in self.tools() if i["name"] == name), None)
        if not choice or not isinstance(args, dict):
            return text("Unknown tool or invalid arguments.", True)
        schema = choice["inputSchema"]
        if set(args) - schema["properties"].keys() or set(schema.get("required", [])) - args.keys():
            return text("Use the fields in the tool schema.", True)
        p.tool_trace(name)
        if name in READINGS or name == "drafts":
            return super().call(name, args)
        if name == "experiment":
            return text(dict(training=p.training_summary, orientation=p.axes.direction(),
                             last_frame=p.session.read("read_view")["last_frame"],
                             events=[e for _, e in p.session.events]))
        if name == "stop_motion":
            self.read_only = True
            self.owner = self.motion_receipt = None
            p.stop_scan(from_runtime=True)
            return text("Stop requested. An in-flight command can still finish.")
        if self.read_only:
            return text("Only readings are available until the operator sends another message.", True)
        if (not p.isVisible() or p.host.isMinimized() or
                (p.instrument_link.moving() and not (name == "controls" and
                 args.get("action") in ("slower","alerts_voice","alerts_chat","alerts_off")))):
            return text("Keep Agent visible. Wait for motion to finish before local review.", True)
        if name == "copy_text":
            from .desktop_review import copy_text
            if copy_text(self, args["text"]):
                return text("Operator copied the reviewed text. Nothing was pasted.")
            return text("No clipboard change.", True)
        if name == "point_on_display":
            ref, self.display = self.display, None
            if ref and ref.point(self, args["x"], args["y"]):
                return text("Pointer moved. Nothing clicked.")
            return text("No verified pointer move. A fresh reviewed screenshot is required.", True)
        if name == "desktop_view":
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
        if name == "controls":
            from .local_tools import decode_message
            action, detail = args["action"], args["detail"]
            if action not in schema["properties"]["action"]["enum"] or not isinstance(detail, str):
                raise ValueError()
            if action == "preview_trial":
                if not p.scan_chat.public_state():
                    return text("Create a scan draft first.", True)
                p.scan_chat.trial()
                self.owner = p.pending
                return text(self.drafts())
            if action == "path":
                params = dict(points=json.loads(detail))
            elif action == "visit":
                params = dict(number=int(detail))
            else:
                if detail:
                    raise ValueError()
                params = dict(action=action)
            tool = action if action in ("path", "visit") else "instrument"
            reply = decode_message(dict(content="", tool_calls=[dict(function=dict(name=tool, arguments=params))]))
            p.request_key = state_key(p.host)
            p.question_key = p.scan_chat.current_key()
            p.receive(reply, manual=True)
            p.busy(self.runtime.busy)
            self.owner = None
            return text(dict(pending=p.pending[0] if p.pending else None, executed=False))
        if name == "request_run":
            return self.review()
        if name == "view":
            return super().call(name, args)
        self.owner = None
        self.motion_receipt = None
        before = p.axes.describe_draft()
        if name in ("calibrate_axes", "move_stage") and before:
            if (name == "move_stage") != (len(before["moves"]) == 1):
                args = dict(args, source="stage")
        if name == "motion_rate":
            axis, rate = args["axis"], args["rev_per_second"]
            if (not before or axis not in [m["motor"] for m in before["moves"]]
                    or type(rate) not in (int, float) or not .008 <= rate <= .1):
                return text("Provide a motor in the current preview and 0.008 to 0.1 rev/s.", True)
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
            return text("No current executable preview. Voice actions require the on-screen button.", True)
        if token[0] == "axis_setup" and p.axes.proposal and p.axes.proposal[0] in ("move", "probe"):
            move = p.axes.proposal[1]
            details = f"Motor {move.label()} at {move.speed:g} rev/s. The stage stays there."
            if move.compare or move.detect:
                details += " Includes a local image check."
        elif token[0] == "scan" and p.scan_chat.operation == "start" and p.scan_chat.public_state():
            details = p.scan_chat.draft.summary(p.scan_chat.name, True, p.alerts.mode or "off")
        else:
            return text("Complete setup locally first.", True)
        box = QMessageBox(QMessageBox.Warning, "Run this instrument action?", "", parent=p)
        box.setTextFormat(Qt.PlainText)
        box.setText(details + "\nCheck clearance and keep the hardware stop within reach.")
        run = box.addButton("Run now", QMessageBox.AcceptRole)
        cancel = box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(cancel)
        box.exec_()
        if (box.clickedButton() is not run or self.runtime.tools is not self or not self.runtime.can_call()
                or p.pending is not token or token[1] != state_key(p.host) or token[2] <= monotonic()
                or p.instrument_link.moving()):
            self.read_only = True
            if token is p.pending:
                p.dismiss()
            return text("Declined or stale. No action authorized. Do not retry.", True)
        p.accept()
        return text(dict(local_review="approved", stage=measure(p.host, "stage"),
                         scan=measure(p.host, "scan")["counts"], completed=False))
