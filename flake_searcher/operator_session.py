"""A bounded model/tool loop. Provider calls never run on a hardware worker."""
from collections import Counter, deque
from time import monotonic

from .agent import READ_TOOLS, Reply
from .agent_actions import snapshot, state_key
from .library import model_files, model_format, objective_from_name, review_files


class OperatorSession:
    def __init__(self, panel):
        self.panel = panel
        self.epoch = 0
        self.events = deque(maxlen=10)
        self.reset()

    def reset(self):
        self.invalidate()
        self.events.clear()

    def invalidate(self):
        self.epoch += 1
        self.reads = {}
        self.interpret = False
        self.inflight = None
        self.proposed = None
        self.previous = None

    def record(self, kind, **data):
        self.events.append((monotonic(), dict(event=kind, **data)))

    def start(self, text, previous):
        self.invalidate()
        self.previous = previous
        self.panel.history.append({"user": text})
        self.panel.ask()

    def context(self, data):
        p = self.panel
        data.update(events=[dict(age_s=int(monotonic()-when), **item) for when, item in self.events],
                    tool_results=self.reads, previous_proposal=self.previous,
                    task="Interpret the completed tool result. Reply only, no actions." if self.interpret
                    else "Resolve the operator's latest request using the available instruments.",
                    motion_draft=p.axes.describe_draft(),
                    motion_limits=dict(max_steps=1000, max_rev_s=.1, operator_confirmation=True))
        data["smart_scan_checks"] = {
            "sensor": "screen capture, no independent camera freshness sensor",
            "boundary": "color match to operator reference, base below 2% chip",
            "automatic_halt": ["three exactly identical images after motion before a further move",
                               "possible large clipped glare or strong uniform channel shift",
                               "capture failure", "reviewed travel limits"],
            "limitations": "noise can mask a freeze, glare or lighting drift can still imitate a boundary",
        }
        if p.axes.proposal and p.axes.proposal[0] in ("save", "reuse"):
            data["mapping_for_review"] = p.axes.proposal[1].describe()
        if p.axes.waiting:
            data["first_motor_observation"] = p.axes.first
        self.inflight = (self.epoch, state_key(p.host), p.travel.active, p.host.autoscan_tab.worker)

    def read(self, action):
        p = self.panel
        data = snapshot(p.host)
        scan = p.host.autoscan_tab
        if action == "read_stage":
            mc = scan.mc()
            return dict(ready=scan._controller_ready(),
                        axes=[a for a in "XYZ" if mc.supports_axis(a)] if scan._controller_ready() else [],
                        manual_motion=p.host.manual_tab.has_active_motion(),
                        busy=bool(scan.worker or p.travel.active or scan.has_active_jogging()),
                        current_draft=p.axes.describe_draft(), direction=p.axes.direction(),
                        positions=data.get("acknowledged_position_steps"), jog=data["stage_jog_settings"])
        if action == "read_scan":
            return dict(plan=data.get("active_plan"), proposal=p.scan_chat.public_state(),
                        last_pass=data.get("last_sampled_pass"), direction=p.axes.direction(),
                        elapsed_seconds=data.get("elapsed_seconds"), trial=data.get("last_trial"))
        if action == "read_detectors":
            return dict(active=data["models"], settings=data["detector_settings"],
                        counts=dict(Counter(f"{model_format(path)} at {objective_from_name(path.name) or 'unknown'}x"
                                            for path in model_files())))
        if action == "read_training":
            return dict(review_count=len(review_files()), current=p.training_summary)
        return dict(last_frame=p.last_check[1] if p.last_check and p.last_check[0] == p.view_key() else None,
                    recent_passes=list(scan.row_counts.values())[-4:], counts=data["scan"])

    def receive(self, reply):
        p = self.panel
        if p.training_answer:
            p.receive(reply, provider=True)
            return
        ticket, self.inflight = self.inflight, None
        if ticket is None or ticket[0] != self.epoch:
            p.busy(False)
            return
        if p.image_request or self.interpret:
            self.interpret = False
            p.receive(Reply(reply.text), provider=True)
            return
        changed = ticket[1] != state_key(p.host)
        if changed and reply.action in READ_TOOLS and ticket[2] is p.travel.active and ticket[3] is p.host.autoscan_tab.worker:
            # Movement can advance counters during a read. Never refresh an approval from here.
            changed = False
        if changed and reply.action not in ("none", "stop"):
            p.failure("The instrument changed while I was thinking. Please review the current state.")
            return
        if reply.action in READ_TOOLS:
            if reply.action in self.reads or len(self.reads) >= 3:
                p.failure("I couldn't resolve this with the available measurements. No action started.")
                return
            try:
                self.reads[reply.action] = self.read(reply.action)
            except (ValueError, OSError):
                self.reads[reply.action] = {"unavailable": True}
            p.voice_status("Checking instrument data…")
            p.ask()
            return
        if reply.action == "stop":
            p.busy(False)
            if ticket[2] is not p.travel.active or ticket[3] is not p.host.autoscan_tab.worker:
                p.say("The stage changed since this request. Use Stop to interrupt current motion.")
                return
            if p.travel.active or p.host.autoscan_tab.worker:
                p.stop_scan()
                self.record("stop_requested", source="assistant")
                return
            p.say("No active motion. Check the last acknowledged position.")
            return
        p.receive(reply, provider=True)
        if p.pending and p.pending[0] in ("axis_setup", "scan") and reply.explanation:
            # Render the validated plan separately from the conversational explanation.
            p.history.append({"assistant": reply.explanation})
            p.say(reply.explanation, "Assistant")
        if p.pending:
            self.proposed = (self.epoch, p.pending, reply.action)
            self.record("proposal_created", action=reply.action)

    def approved(self, proposal):
        ticket, self.proposed = self.proposed, None
        if ticket and ticket[0] == self.epoch and proposal is ticket[1]:
            self.record("operator_approved", action=ticket[2])
            return self.epoch

    def completed(self, epoch, kind, **result):
        p = self.panel
        self.record(kind, **result)
        if epoch is not None and epoch != self.epoch:
            return
        if (epoch is None or not p.model_ready() or p.transport.job or p.pending
                or not p.isVisible() or p.host.isMinimized() or p.entry.text() or p.training_answer):
            return
        self.reads = {}
        self.interpret = True
        self.previous = None
        p.request_key = state_key(p.host)
        p.ask()
