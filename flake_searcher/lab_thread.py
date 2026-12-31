"""A session-scoped Codex App Server thread. Its only tools return measurements."""
import base64
import json
from pathlib import Path

from PyQt5.QtCore import QObject, QProcess, QTimer, pyqtSignal

from .material_words import CONVERSATION
from .agent import STARTERS
from .agent_actions import snapshot


READINGS = {
    "stage": "Read readiness, acknowledged steps, manual settings, axis calibration and boundary status.",
    "starter_catalog": "Look up available starter detectors by purpose and objective. These are not active settings.",
    "detectors": "Check selected detectors, overlay pixel dimensions and detection settings. Objective is unverified.",
    "scan": "Read scan progress, candidate counts, active plan, smart boundary and camera safeguards.",
    "passes": "Inspect the latest scan by individual pass, including field, candidate and error counts.",
    "trial": "Read the most recent trial's image registration measurements and motor step intervals if available.",
    "runs": "Compare the last 12 concluded scans in this app session, with durations and detector labels.",
}

INSTRUCTIONS = """You are a scientific colleague embedded in Flake Searcher. Converse naturally.
Use the available read-only tools to investigate questions about measurements. Recheck mutable
facts on follow-ups. Separate observations from inference. Report missing evidence and ask
when it matters. Use the user's own terminology and units. Candidate regions can repeat across
overlapping images. Step counters are acknowledgements, not physical position measurements.
You cannot see images, operate the microscope, change settings or access files here.
Answer directly in plain text. Never claim to have performed an unavailable operation.""" + CONVERSATION


def specifications():
    return [dict(type="function", name=name, description=description,
                 inputSchema=dict(type="object", properties={}, additionalProperties=False))
            for name, description in READINGS.items()]


def measure(window, name):
    """Only numeric results and public labels, never image bytes, paths or free-form errors."""
    tab = window.autoscan_tab
    if name == "starter_catalog":
        return dict(starters=STARTERS.copy())
    if name == "runs":
        known = {label + suffix for label in STARTERS.values()
                 for suffix in ("", " · RGB", " · Contrast", " · Contours")}
        return [dict(run=i+1, mode=r.mode, state=r.state, fields=r.fields, seconds=round(r.seconds, 2),
                     regions=r.regions, detectors=[d if d in known else "custom" for d in r.detectors])
                for i, r in enumerate(tab.journal.session) if i >= len(tab.journal.session)-12]
    if name == "passes":
        return dict(scan=tab.scan_number, columns=bool(tab.scan_counts.get("vertical")),
                    last_100=[dict(index=i, **{k: c[k] for k in ("positions", "candidate_regions",
                              "candidate_frames", "errors")}) for i, c in list(tab.row_counts.items())[-100:]])
    if name == "trial":
        report = tab.trial_report
        if not report:
            return dict(scan=tab.scan_number, trial=None)
        keys = ("steps", "shift_percent", "suggested_steps", "identical_views", "little_motion")
        return dict(scan=tab.scan_number, trial={k: report[k] for k in keys if k in report},
                    units="Steps are motor X,Y. For each motor, shift_percent is the largest absolute "
                          "image component as a percent of its frame dimension. Direction and camera "
                          "axis mapping are unknown. No physical scale is measured.")
    data = snapshot(window)
    if name == "scan":
        from .operator_session import smart_scan_checks
        keys = ("state", "positions", "total", "candidate_frames", "candidate_regions", "errors",
                "skipped_base", "smart", "vertical", "detectors")
        counts = {k: data["scan"][k] for k in keys if k in data["scan"]}
        return dict(scan=tab.scan_number, counts=counts, plan=data.get("active_plan"),
                    smart_scan_checks=smart_scan_checks(),
                    elapsed_seconds=data.get("elapsed_seconds"))
    keys = {"stage": ("stage", "stage_jog_settings", "acknowledged_position_steps", "z_supported",
                      "motion_active"),
            "detectors": ("models", "detector_settings", "overlay_size_px")}[name]
    reading = {k: data[k] for k in keys if k in data}
    if name == "detectors":
        from .library import loaded_description, public_label
        def describe(pipeline):
            return dict(slots={slot: dict(label=public_label(path), type=loaded_description(model))
                               for slot, path, model in (("A", pipeline.active_path, pipeline._model),
                                                         ("B", pipeline.second_path, pipeline.second_model))
                               if path and model is not None}, live_view=pipeline.view.label)
        reading["find"] = describe(window.A_Eye_Tab.pipeline)
        reading["running_scan"] = describe(tab.worker.pipeline) if tab.worker else None
    if name == "stage":
        axes = window.agent.axes
        # A new connection can have exactly the same counts. Compare tokens,
        # never serial numbers, device names, coordinates or elapsed time.
        mc = tab.mc()
        current = getattr(mc, "connection_id", None) if data["stage"] == "ready" else None
        last = window.agent.travel.last_travel_reference
        scan_ref = getattr(tab, "scan_connection", None)
        reading["coordinate_reference"] = dict(
            same_connection_as_last_agent_travel=(current is last[0] if current is not None and last else None),
            unchanged_since_last_agent_travel=(current is last[0] and mc.revision == last[1]
                                                if current is not None and last else None),
            same_connection_as_last_scan=(current is scan_ref if current is not None and scan_ref is not None else None),
            meaning="App connection and acknowledged commands only. Null means unknown. Physical position unverified.")
        if current is not None and window.agent.native.realtime:
            reading["verified_port"] = window.agent.voice_motion.active_port()
        mapping = axes.active()
        reading["verified_new_material_sides"] = (dict(positive_x=mapping.x, positive_y=mapping.y)
                                                   if mapping else None)
        reading["observed_boundary"] = axes.corner() or None
        if axes.requested and (axes.current_moves() or (window.agent.pending and axes.proposal
                and window.agent.pending[0] == "axis_setup" and axes.proposal[2] == axes.position())):
            reading["requested_boundary"] = axes.requested
        reading["awaiting_new_material_side"] = (axes.waiting[0] if axes.waiting and axes.current_moves()
                                                   else None)
        reading["motion_active"] = bool(data["motion_active"] or window.manual_tab.has_active_motion()
                                        or tab.has_active_jogging())
        reading["scan_active"] = tab.worker is not None
    return reading


class LabThread(QObject):
    answer = pyqtSignal(str)
    error = pyqtSignal(str)
    measured = pyqtSignal(str)

    def __init__(self, window, parent):
        super().__init__(parent)
        self.window = window
        self.operator = None
        self.process = None
        self.thread = self.turn = self.request = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.fail("Codex timed out."))

    def reset(self):
        self.timer.stop()
        self.operator = None
        job, self.process = self.process, None
        self.request = self.turn = self.thread = None
        if job:
            job.kill()
            job.waitForFinished(500)
            job.deleteLater()

    def fail(self, message):
        self.reset()
        self.error.emit(message + " The next message starts a new investigation.")

    def _write(self, msg):
        self.process.write(json.dumps(msg, ensure_ascii=False).encode() + b"\n")

    def ask(self, program, home, environment, model, effort, text, operator=None, image=None):
        if self.request is not None:
            return
        if self.process and (self.model != model or bool(operator) != bool(self.operator)):
            self.reset()
        self.model = model
        self.operator = operator
        self.request = dict(input=[dict(type="text", text=text)], effort=effort or None)
        if image:
            uri = "data:image/png;base64," + base64.b64encode(image).decode("ascii")
            self.request["input"].append(dict(type="image", url=uri))
        self.read_count = 0
        self.final = ""
        self.timer.start(180000)
        if self.thread:
            self.start_turn()
            return
        job = self.process = QProcess(self)
        job.setProcessEnvironment(environment)
        job.setWorkingDirectory(str(Path(home) / "empty"))
        job.readyReadStandardOutput.connect(lambda: self.read(job))
        job.readyReadStandardError.connect(job.readAllStandardError)

        def lost(*_):
            if job is self.process:
                self.fail("Lost the Codex connection.")

        job.finished.connect(lost)
        job.errorOccurred.connect(lost)
        job.start(program, ["app-server", "-c", 'cli_auth_credentials_store="file"'])
        self._write(dict(id=1, method="initialize", params=dict(
            clientInfo=dict(name="flake_searcher", version="1.0"),
            capabilities=dict(experimentalApi=True))))

    def start_turn(self):
        self._write(dict(id=3, method="turn/start", params=dict(threadId=self.thread, **self.request)))

    def read(self, job):
        while self.process is job and job.canReadLine():
            try:
                self.receive(json.loads(bytes(job.readLine())))
            except (KeyError, AttributeError, TypeError, ValueError, RecursionError):
                self.fail("Invalid response from Codex.")

    def receive(self, msg):
        method = msg.get("method")
        params = msg.get("params", {})
        if method and "id" in msg:
            if (method != "item/tool/call" or not self.turn or params.get("turnId") != self.turn
                    or params.get("threadId") != self.thread or params.get("namespace") is not None
                    or not isinstance(params.get("tool"), str) or not isinstance(params.get("arguments"), dict)
                    or (params["tool"] in READINGS and params["arguments"] != {})
                    or (params["tool"] not in READINGS and not self.operator)):
                self._write(dict(id=msg["id"], error=dict(code=-32601, message="Unavailable")))
                return
            self.read_count += 1
            if self.read_count > 24:
                self.fail("Reached the reading limit for one turn.")
                return
            name = params["tool"]
            success = True
            try:
                data = (measure(self.window, name) if name in READINGS
                        else self.operator.call(name, params["arguments"]))
                reading = json.dumps(data, allow_nan=False)
            except (KeyError, AttributeError, ValueError, TypeError, RuntimeError, OSError):
                success = False
                reading = '{"unavailable": true}'
            self.measured.emit(name)
            self._write(dict(id=msg["id"], result=dict(success=success,
                contentItems=[dict(type="inputText", text=reading)])))
        elif not method:
            if "error" in msg:
                self.fail("Codex declined the investigation request.")
            elif msg.get("id") == 1:
                self._write(dict(method="initialized", params={}))
                from .supervised import RULES
                tools = specifications() + (self.operator.specs() if self.operator else [])
                self._write(dict(id=2, method="thread/start", params=dict(
                    model=self.model, ephemeral=True, isolatedDynamicTools=True,
                    allowProviderModelFallback=False, dynamicTools=tools,
                    baseInstructions="You are a helpful AI assistant working with a scientist.",
                    developerInstructions=RULES if self.operator else INSTRUCTIONS, environments=[])))
            elif msg.get("id") == 2:
                result = msg["result"]
                if result.get("isolatedDynamicTools") is not True or result.get("model") != self.model:
                    self.fail("Codex could not verify the selected model and tool isolation.")
                    return
                self.thread = result["thread"]["id"]
                self.start_turn()
            elif msg.get("id") == 3:
                self.turn = msg["result"]["turn"]["id"]
        elif self.request and self.thread and params.get("threadId") == self.thread:
            if method == "item/completed" and self.turn and params.get("turnId") == self.turn:
                item = params["item"]
                if item["type"] == "agentMessage" and item.get("phase") in (None, "final_answer"):
                    self.final = item["text"].strip()
            elif method == "turn/completed" and self.turn and params["turn"]["id"] == self.turn:
                if params["turn"]["status"] != "completed" or not self.final:
                    self.fail("Codex could not complete this investigation.")
                    return
                self.timer.stop()
                self.request = self.turn = None
                self.answer.emit(self.final)
