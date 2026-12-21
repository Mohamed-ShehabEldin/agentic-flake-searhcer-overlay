"""Conversation policy. Replies contain proposals only, never executable commands."""
from dataclasses import dataclass
import json
import re

from .paths import PROJECT_ROOT
from .stage_plans import CIRCLE, N_SHAPE, SQUARE, validate_points

STARTERS = {
    f"{material}-{target}-{objective}x": f"{label} {kind} · {objective}×"
    for material, label, targets in [
        ("bn", "hBN", [("thin", "thin"), ("good_for_gate", "gate")]),
        ("gr", "Graphene", [("monolayer", "monolayer"), ("good_for_gate", "gate")]),
    ]
    for target, kind in targets
    for objective in (5, 100)
}
JOGS = {"left": ("X", -10), "right": ("X", 10), "up": ("Y", 10), "down": ("Y", -10)}
CHECK_JOGS = {"check_" + direction: direction for direction in JOGS}
TRIAL_REQUESTS = {"trial_retry": "retry", "trial_suggestion": "try suggestion", "trial_full": "full scan"}
SCAN_FIELDS = ("material", "kind", "objective", "detector", "mode", "columns", "rows",
               "x_steps", "y_steps", "speed", "x_speed", "y_speed", "boundary",
               "empty_frames", "x_limit", "y_limit", "zigzag", "first_axis")
ACTIONS = ("edge_top", "edge_bottom", "edge_left", "edge_right", "local_clock", "lookup_scan", "calibrate_axes", "retest_axes", "scan_direction", "corner_top_left", "corner_top_right",
           "corner_bottom_left", "corner_bottom_right", "edit_scan", "undo_scan", "redo_scan", "preview_trial", *TRIAL_REQUESTS, *JOGS, *CHECK_JOGS, "alerts_voice", "alerts_chat", "alerts_off",
           "ask_direction", "row_status", "previous_row", "view_status", "new_hits", "folders",
           "visit", "origin", "smart_base", "smart_edge", "seek_edge", "seek_base",
           "path", "repeat", "reverse", "continue", "focus", "autofocus", "diagnose", "connect", "scan",
           "inspect", "vision", "load", "second", "none", "status", "slower", "stop", "colour", "neural", "review", *STARTERS)
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["reply", "action", "points", "number", "edits"],
    "properties": {"edits": {"type": "array", "items": {
                       "type": "object", "additionalProperties": False, "required": ["field", "value"],
                       "properties": {"field": {"type": "string", "enum": list(SCAN_FIELDS)},
                                      "value": {"type": "string"}}}},
                   "number": {"type": "integer"}, "points": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}},
                   "reply": {"type": "string"}, "action": {"type": "string", "enum": list(ACTIONS)}}
}
SYSTEM = """You help a microscope operator search for exfoliated flakes. Think across the scan,
detector, motor mapping, training and optics. Use the supplied state to answer follow-ups.
Distinguish detector candidates from confirmed flakes and requested magnification from
the physical objective, which you cannot sense. Do not imply continuous vision or desktop control.
Use proposed actions only for an operator request. Otherwise discuss, explain or clarify.\nYou have only the supplied, point-in-time
telemetry and conversation. No files, code inspection or tools. Only describe an image if explicitly attached.
Use last_trial for measured image shifts as percentages of the view per commanded step
interval. Never infer physical calibration. A suggested pitch is for a new reviewed trial only.
Use trial_retry to preview the last small scan again, trial_suggestion to preview a
measured pitch change when asked to apply it, trial_full to restore its larger plan.
For advice alone explain the measurements with action none.
If views look unchanged, ask the operator to verify the feed and motion. Do not treat the
current Find detector as evidence of which detector ran a prior scan.
Use diagnose to recheck a missed flake at finer grid spacing on the same local capture.
Local starter detectors sample colour or contrast at grid centres, then filter connected
regions by size. Code paths include local_detector.py, dual_detector.py and pipeline.py.
Use inspect for local detector checks of the microscope view, vision for requesting an image
for visual advice. For an attached image, answer only, action none. Use left/right/up/down
for a small jog of 10 motor steps only. For a jog followed by a local detector check,
use check_left, check_right, check_up or check_down. If unspecified use ask_direction.
Use row_status for detections on this scan row, previous_row for the preceding row,
new_hits for additional detections, view_status for the last image and folders for
links to local folders. When the user asks for ongoing flake notifications use
alerts_voice for spoken and in-chat alerts, alerts_chat for silent updates,
alerts_off to disable alerts. These are proposals for this scan or the next one.
Use seek_edge to propose a single pass to the row end. Use scan for opening scan setup, connect for a stage
connection, load or second for a local model picker. Never run commands.
Answer briefly in the user's language. Return exactly one JSON object with reply (text)
and action (one allowed ID), plus points (empty array unless action=path) and number
(0 except for visit and lookup_scan). For the Nth detected region use visit with integer number N
starting at 1, for the beginning of the scan use origin. Do not guess coordinates.
The device can answer general questions. Use local_clock for current date and time.
Use lookup_scan for the time, duration, results or folder of a past search. Pass only
explicit material, kind and objective filters in edits; use number 0 for latest, 2 for
second most recent, etc. The local app supplies the actual response. Never invent
paths, dates or prior results. Do not use visit for past sessions.
Always include edits, an empty array except with edit_scan or lookup_scan. Use edit_scan for a new
or revised scan with settings. Use the current scan_draft and conversation to resolve
references, corrections, relative changes and follow-up answers in any language.
Return only changed fields once each, as objects like {"field":"x_steps","value":"12"}.
Use absolute values after calculating changes. Do not infer a missing target.
material: Graphene, hBN, MoSe2, MoS2, WSe2, WS2. kind: gate, thin, monolayer, few-layer,
bilayer. objective: positive integer magnification without x, or auto. detector: current
or photos (exclusive with target fields). mode: smart or grid. columns, rows: 1..100
for grid only. x_steps, y_steps: positive magnitudes 1..1000. speed: 0.008..0.4 rev/s,
up to three decimals, both axes. x_speed, y_speed and zigzag (yes/no) are grid only.
first_axis: horizontal (X first) or vertical (Y first) for either scan mode. A pass
is a row or column respectively. A verified corner determines the inward signs.
Smart: boundary is base (full non-chip) or edge. empty_frames 1..5 implies base.
x_limit, y_limit are positive travel caps in steps, at most 20000. Never raise
limits unless specifically requested. Ask for clarification if values are unclear.
For undo or redo of draft edits use undo_scan or redo_scan. For a small test of an
open plan use preview_trial. Only preview changes. For questions about the plan use none.
Use calibrate_axes to check motor directions. For replacement hardware or recalibration
use retest_axes. Use scan_direction for the initial zigzag direction. For a requested
chip corner use corner_top_left, corner_top_right, corner_bottom_left or corner_bottom_right.
For a specific chip edge use edge_top, edge_bottom, edge_left or edge_right. If only
the orientation of the edge is known ask which side. For a scan direction use first_axis.
Never estimate a path to a corner or infer motor orientation from a user's image.
For generic scan requests use scan (smart zigzag until a full non-chip frame).
Use smart_edge only for an explicit edge turn. For whole frames of base use smart_base.
To seek in X only use seek_edge or seek_base. Ask if the direction is unclear.
For an arbitrary shape, letter, polygon or explicit X/Y trajectory, propose a path as
2 to 128 ordered [x,y] integer points, starting at [0,0]. Each point is relative to
the original stage position in motor steps, right +X, up +Y. Use a 100-step span by
default. Never exceed +/-1000 in either coordinate or 5000 total Manhattan steps.
Only the user can start a path. Repeat the last movement with repeat, retrace it with
reverse, or propose a short bounded continuation with continue. For focus use focus
to score the current view, autofocus for a supported Z sweep. Use none for ordinary chat or clarification. Do not claim
that anything ran. Local confirmation is required. For a search, ask about ambiguous
dictation, material, intended use and objective until one exact starter fits. Boron nitride
means hBN. Few-layer graphene is not monolayer. Never infer gate suitability or layer
count from colour. Offer colour or neural for new training, review to resume. Use status
for counts. Counts are candidate regions and frames, not unique flakes. Adjacent fields may overlap.
A stage connection cannot establish that a motor works. Do not suggest unsupervised motion,
bypassing safeguards or arbitrary code execution. slower proposes 20% lower speed on
both axes for future moves of the current scan. stop requests an orderly stop.
Do not propose actions for hypothetical, negative or ambiguous requests."""


@dataclass(frozen=True)
class Reply:
    text: str
    action: str = "none"
    points: tuple = ()
    number: int = 0
    edits: tuple = ()


def starter_path(key):
    if key not in STARTERS:
        raise ValueError("Unknown starter")
    return PROJECT_ROOT / "models" / "starters" / (key + ".flake.json")


def parse_reply(raw):
    if not isinstance(raw, str) or len(raw) > 16000:
        raise ValueError("Invalid response size")
    item = json.loads(raw)
    if (not isinstance(item, dict) or set(item) - {"action", "reply", "points", "number", "edits"}
            or not {"action", "reply"} <= set(item)
            or not isinstance(item["reply"], str) or not item["reply"].strip()
            or item["action"] not in ACTIONS):
        raise ValueError("Unknown response")
    points = item.get("points", [])
    if item["action"] == "path":
        points = validate_points(points)
    elif points != []:
        raise ValueError("Unexpected path data")
    number = item.get("number", 0)
    if (type(number) is not int or number < 0 or number > 9999999
            or (item["action"] == "visit" and not number)
            or (item["action"] not in ("visit", "lookup_scan") and number)):
        raise ValueError("Invalid scan reference")
    edits = item.get("edits", [])
    if (not isinstance(edits, list) or len(edits) > len(SCAN_FIELDS)
            or (item["action"] != "lookup_scan" and bool(edits) != (item["action"] == "edit_scan"))):
        raise ValueError("Invalid edits")
    parsed = {}
    for entry in edits:
        if (not isinstance(entry, dict) or set(entry) != {"field", "value"}
                or entry["field"] not in SCAN_FIELDS or entry["field"] in parsed
                or not isinstance(entry["value"], str) or not 1 <= len(entry["value"]) <= 32):
            raise ValueError("Invalid scan field")
        parsed[entry["field"]] = entry["value"]
    if item["action"] == "lookup_scan" and set(parsed) - {"material", "kind", "objective"}:
        raise ValueError("Unknown history filter")
    return Reply(item["reply"].strip()[:3000], item["action"], tuple(points), number, tuple(parsed.items()))


def describe(data):
    scan = data["scan"]
    stage = "Stage " + data["stage"] + ". "
    if not scan:
        names = ", ".join(data.get("models", [])) or "No detector selected"
        return stage + names + ". No scan yet in this session."
    target = "up to " if scan.get("smart") else ""
    summary = (f"Scan {scan['state']}. {scan['positions']} of {target}{scan['total']} positions. "
               f"{scan['errors']} frame errors. ")
    if scan.get("skipped_base"):
        summary += f"Skipped detector checks on {scan['skipped_base']} base frames. "
    if not scan["detectors"]:
        return stage + summary + "No detector was active. " + scan.get("reason", "")
    regions = scan.get("candidate_regions", scan["candidate_frames"])
    return (f"{regions} candidate regions in {scan['candidate_frames']} candidate frames. "
            + summary + "Overlapping fields can repeat a flake. " + scan.get("reason", ""))


def prompt(history, snapshot):
    return json.dumps({"rules": SYSTEM, "starters": STARTERS, "allowed": ACTIONS,
                       "current": snapshot, "conversation": list(history)[-12:]},
                      ensure_ascii=False)


def local_motion(message):
    """Resolve short commands consistently, including when a provider is unavailable."""
    text = message.casefold().strip(" .!?")
    text = re.sub(r"^(?:can you |could you |please )+", "", text)
    text = text.removesuffix(" please")
    if re.fullmatch(r"path(?: +[+-]?\d{1,4},[+-]?\d{1,4}){2,128}", text):
        try:
            points = validate_points([list(map(int, pair.split(","))) for pair in text.split()[1:]])
            return Reply("Preview the path relative to the current position.", "path", points)
        except ValueError as error:
            return Reply(str(error))
    if text in ("more", "again", "repeat", "do it again", "a little more", "one more"):
        return Reply("Repeat the last acknowledged motion?", "repeat")
    if text in ("go back", "undo", "move back", "back", "reverse", "go back a bit"):
        return Reply("Retrace the last movement?", "reverse")
    if text in ("continue", "keep going", "keep moving", "keep moving in that direction"):
        return Reply("Continue in the last direction with a travel and time limit?", "continue")
    if text in ("check focus", "check the focus", "focus", "is it in focus", "check image focus"):
        return Reply("Measure sharpness in the middle of the current view?", "focus")
    if text in ("autofocus", "auto focus", "refocus", "refocus it", "focus the microscope"):
        return Reply("Review a small Z sweep to find a sharp plane?", "autofocus")
    shape = re.fullmatch(r"(?:draw|trace|make|move in) (?:an? )?(?:letter )?(n|circle|square)(?: shape)?", text)
    if shape:
        return Reply("Preview the path relative to the current position.", "path",
                     {"n": N_SHAPE, "circle": CIRCLE, "square": SQUARE}[shape[1]])
    if re.fullmatch(r"(slow down|slower|slow the (motor|stage|scan) down)( a (little|bit|little bit))?", text):
        return Reply("Reduce both scan speeds by 20%?", "slower")
    jog = re.fullmatch(r"(?:(?:move|jog|go)( the)?( stage| motor)? )?(a little (bit )?)?(left|right|up|down)( a (little|bit|little bit))?", text)
    if jog:
        return Reply("Check direction and clearance first.", jog[5])
    return None


class Guide:
    """Offline commands plus a short, explicit target-selection dialogue."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.material = self.kind = self.objective = None

    def respond(self, message, snapshot):
        motion = local_motion(message)
        if motion:
            return motion
        text = message.lower().strip(" .?!").replace("×", "x")
        text = re.sub(r"\b(one hundred|hundred)\s*(times|x)?\b", "100x ", text)
        text = re.sub(r"\bfive\s*(times|x)?\b", "5x ", text)
        text = re.sub(r"\bh[ -]?b[ -]?n\b", "hbn", text)
        if re.search(r"\b(arduino|esp32|esp8266|esp)\b", text):
            return Reply("Check the selected board for the stage firmware greeting?", "connect")
        if re.search(r"missed|miss a flake|didn.t detect|not detected|false negative|debug", text):
            return Reply("Try a finer grid on the same view without changing your settings?", "diagnose")
        if re.search(r"\b(find|check|test|detect) (the |a )?(ports?|motors?|controller)\b", text) or re.fullmatch(r"(please )?(connect|connect (the )?(stage|motors?))", text):
            return Reply("Choose the stage port.", "connect")
        if re.fullmatch(r"(please |can you )?(start |run |set up )?(a |the )?scan(ning)?", text):
            return Reply("Review the grid, travel and destination before starting.", "scan")
        if re.fullmatch(r"(please )?(stop|stop (the )?scan|stop scanning)( please)?", text):
            return Reply("Stop after the current operation?", "stop")
        if re.search(r"\b(no|not|never|don't|cancel|ignore|forget)\b", text):
            self.reset()
            return Reply("No change. What would you like to look for?")
        if re.search(r"\b(status|how many|found|progress|motor|stage|errors?|diagnostics?)\b", text):
            return Reply(describe(snapshot))
        if "vision" in text or "take a look" in text:
            return Reply("Review one image before sharing.", "vision")
        if re.search(r"\b(window|inspect|microscope view|check view)\b", text):
            return Reply("Run the selected detector on the capture area locally?", "inspect")
        if re.search(r"\b(second|another) model", text):
            return Reply("Choose the second detector.", "second")
        if re.fullmatch(r"(load|choose|select|open)( a| my| the)? model", text):
            return Reply("Choose a saved model.", "load")
        if re.search(r"\b(train|training|retrain|review|resume)\b", text):
            self.reset()
            if "resume" in text or "review" in text:
                return Reply("Choose a saved review to continue.", "review")
            if "neural" in text or "h5" in text:
                return Reply("Choose training photos and confirm flakes and background.", "neural")
            return Reply("Choose training photos to start a new colour model.", "colour")
        if "graphene" in text and re.search(r"hbn|boron nitride", text):
            self.reset()
            return Reply("Which material first, graphene or hBN?")
        material = ("gr" if "graphene" in text else
                    "bn" if re.search(r"\bh[ -]?bn\b|boron nitride", text) else None)
        if material and material != self.material:
            self.reset()
            self.material = material
        if not self.material:
            return Reply("Try “hBN”, “graphene”, “scan status”, “slow down” or “train”. "
                         "For other questions select ChatGPT or Ollama.")
        if re.search(r"\bfew[ -]?layer", text) or "multilayer" in text:
            self.reset()
            return Reply("No dedicated few-layer starter. Train one with verified examples?", "colour")
        if "gate" in text and re.search(r"thin|mono", text):
            return Reply("Which first, gate or the thinner target?")
        if "gate" in text:
            self.kind = "good_for_gate"
        elif "thin" in text and self.material == "bn":
            self.kind = "thin"
        elif "mono" in text and self.material == "gr":
            self.kind = "monolayer"
        matches = re.findall(r"\b(\d+)\s*x?\b", text)
        if matches:
            self.objective = matches[0] if len(matches) == 1 else None
        if not self.kind:
            return Reply("Thin hBN or gate?" if self.material == "bn" else "Monolayer graphene or gate?")
        if self.objective not in ("5", "100"):
            return Reply("Which objective? Starters are available at 5× and 100×.")
        target = f"{self.material}-{self.kind}-{self.objective}x"
        self.reset()
        return Reply("Test a known flake and blank substrate before scanning.", target)
