"""Expose measurements and existing *preview* controls to an external agent."""
import base64
import json

from .agent_actions import state_key
from .lab_thread import measure, specifications, READINGS
from .supervised import SupervisedTurn


def text(value, error=False):
    return dict(isError=error, content=[dict(type="text", text=json.dumps(value, allow_nan=False))])


class InstrumentTools:
    """Run on the GUI thread. There is deliberately no confirm or serial-write tool."""
    def __init__(self, panel, simulation=None, image=None):
        self.panel = panel
        # Only the built-in simulator can attest to the controller being virtual.
        self.simulation = simulation
        self.image = image

    def turn(self):
        return SupervisedTurn(self.panel, dict(motion_draft=self.panel.axes.describe_draft()), False)

    def tools(self):
        items = specifications()
        items.extend(t for t in self.turn().specs() if t["name"] in (
            "calibrate_axes", "move_stage", "edit_scan"))
        items.append(dict(name="drafts", description="Read pending previews separately from live settings.",
                          inputSchema=dict(type="object", properties={}, additionalProperties=False)))
        if self.image:
            items.append(dict(name="view", description="Request one frame. Real images need individual approval.",
                              inputSchema=dict(type="object", properties={}, additionalProperties=False)))
        for item in items:
            item.pop("type", None)
            if item["name"] == "calibrate_axes":
                fields = item["inputSchema"]["properties"]
                fields.pop("observation", None)
                fields.pop("motor", None)
                item["description"] = ("Propose or revise two positive motor tests. The operator "
                                       "records directions locally. No detector is needed. Use x_steps, "
                                       "y_steps, x_speed or y_speed for individual values. Shared steps "
                                       "and speed apply to both. Use source=draft for corrections.")
            if item["name"] in ("move_stage", "calibrate_axes", "edit_scan"):
                item["description"] += " Preview only. Requires local operator approval. No motion or start."
        return items

    def drafts(self):
        p = self.panel
        return dict(motion=p.axes.describe_draft(), scan=p.scan_chat.public_state(),
                    pending=p.pending[0] if p.pending else None)

    embedded = False

    def call(self, name, args):
        p = self.panel
        if not isinstance(name, str) or not isinstance(args, dict):
            raise ValueError()
        if name in READINGS and not args:
            return text(dict(simulation=self.simulation, reading=measure(p.host, name)))
        if name == "drafts" and not args:
            return text(dict(simulation=self.simulation, drafts=self.drafts()))
        if name == "view" and self.image and not args:
            image = self.image()
            if not image:
                return text("No image shared.", True)
            result = text(dict(simulation=self.simulation, evidence="One image only. No motion measured."))
            result["content"].append(dict(type="image", mimeType="image/png",
                                          data=base64.b64encode(image).decode("ascii")))
            return result
        if name not in ("calibrate_axes", "move_stage", "edit_scan") or {"observation", "motor"} & args.keys():
            return text("Unsupported. Only the local operator may record directions or approve.", True)
        if (p.host.autoscan_tab.worker or p.travel.active or p.host.manual_tab.has_active_motion()
                or p.turn or p.transport.job or p.training_answer or p.axes.waiting or p.voice.listener
                or p.image_request or p.codex_lab.request or p.other_lab.request or p.host.autoscan_tab.has_active_jogging()
                or (not self.embedded and (p.hands_free.isChecked() or p.native.active))
                or p.check_timer.isActive() or p.capture_context):
            return text("The instrument or assistant is busy. No new preview.", True)
        turn = self.turn()
        result = turn.call(name, args)
        if not turn.proposal or turn.invalid:
            return text(result, True)
        reply = turn.finish("External agent preview. Check settings and clearance locally.")
        if reply.action != name:
            return text("Preview rejected.", True)
        if self.embedded and name != "edit_scan" and not p.host.autoscan_tab._controller_ready():
            # Keep the validated request on this call stack while the operator
            # chooses a port. No deferred commands or approvals cross a turn.
            connection = self.connect_stage()
            if connection["isError"]:
                return connection
        p.request_key = state_key(p.host)
        p.question_key = p.scan_chat.current_key()
        if self.embedded:
            # Reuse the reviewed controls without completing or cancelling the native turn.
            if name == "edit_scan":
                p.scan_chat.revise(reply.edits)
            else:
                p.axes.prepare(name, reply.edits)
        else:
            p.receive(reply, manual=True)
        expected = "scan" if name == "edit_scan" else "axis_setup"
        if not p.pending or p.pending[0] != expected:
            return text("No preview ready. Review the app locally.", True)
        return text(dict(simulation=self.simulation, status="preview only, nothing executed",
                         drafts=self.drafts()))
