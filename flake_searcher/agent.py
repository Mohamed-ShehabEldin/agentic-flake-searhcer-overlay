"""Conversation policy. Replies contain proposals only, never executable commands."""
from dataclasses import dataclass
import json
import re

from .paths import PROJECT_ROOT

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
ACTIONS = (*JOGS, "diagnose", "connect", "scan", "inspect", "vision", "load", "second", "none", "status", "slower", "stop", "colour", "neural", "review", *STARTERS)
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["reply", "action"],
    "properties": {"reply": {"type": "string"}, "action": {"type": "string", "enum": list(ACTIONS)}}
}
SYSTEM = """You advise a microscope operator. You have only the supplied, point-in-time
telemetry and conversation. No files, code inspection or tools. Only describe an image if explicitly attached.
Use diagnose to recheck a missed flake at finer grid spacing on the same local capture.
Local starter detectors sample colour or contrast at grid centres, then filter connected
regions by size. Code paths include local_detector.py, dual_detector.py and pipeline.py.
Use inspect for local detector checks of the microscope view, vision for requesting an image
for visual advice. For an attached image, answer only, action none. Use left/right/up/down
for a small jog of 10 motor steps only. Use scan for opening scan setup, connect for a stage
connection, load or second for a local model picker. Never run commands.
Answer briefly in the user's language. Return exactly one JSON object with reply (text)
and action (one allowed ID). Use none for ordinary chat or clarification. Do not claim
that anything ran. Local confirmation is required. For a search, ask about ambiguous
dictation, material, intended use and objective until one exact starter fits. Boron nitride
means hBN. Few-layer graphene is not monolayer. Never infer gate suitability or layer
count from colour. Offer colour or neural for new training, review to resume. Use status
for counts. Only candidate frames are counted, never verified flakes or false positives.
A stage connection cannot establish that a motor works. Do not suggest unsupervised motion,
bypassing safeguards or arbitrary code execution. slower proposes 20% lower speed on
both axes for future moves of the current scan. stop requests an orderly stop.
Do not propose actions for hypothetical, negative or ambiguous requests."""


@dataclass(frozen=True)
class Reply:
    text: str
    action: str = "none"


def starter_path(key):
    if key not in STARTERS:
        raise ValueError("Unknown starter")
    return PROJECT_ROOT / "models" / "starters" / (key + ".flake.json")


def parse_reply(raw):
    if not isinstance(raw, str) or len(raw) > 16000:
        raise ValueError("Invalid response size")
    item = json.loads(raw)
    if (not isinstance(item, dict) or set(item) != {"action", "reply"}
            or not isinstance(item["reply"], str) or not item["reply"].strip()
            or item["action"] not in ACTIONS):
        raise ValueError("Unknown response")
    return Reply(item["reply"].strip()[:3000], item["action"])


def describe(data):
    scan = data["scan"]
    stage = "Stage " + data["stage"] + ". "
    if not scan:
        names = ", ".join(data.get("models", [])) or "No detector selected"
        return stage + names + ". No scan yet in this session."
    summary = (f"Scan {scan['state']}. {scan['positions']} of {scan['total']} positions. "
               f"{scan['errors']} frame errors. ")
    if not scan["detectors"]:
        return stage + summary + "No detector was active."
    return (stage + summary + f"{scan['candidate_frames']} candidate frames. "
            "Flake count and quality are unverified.")


def prompt(history, snapshot):
    return json.dumps({"rules": SYSTEM, "starters": STARTERS, "allowed": ACTIONS,
                       "current": snapshot, "conversation": list(history)[-12:]},
                      ensure_ascii=False)


class Guide:
    """Offline commands plus a short, explicit target-selection dialogue."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.material = self.kind = self.objective = None

    def respond(self, message, snapshot):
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
        if re.fullmatch(r"(please |can you )?((move|jog|go)( the)?( stage| motor)? )?(a little (bit )?)?(left|right|up|down)( a (little|bit|little bit))?", text):
            return Reply("Check the direction and clearance first.", re.search(r"\b(left|right|up|down)\b", text)[1])
        if re.fullmatch(r"(please )?(stop|stop (the )?scan|stop scanning)( please)?", text):
            return Reply("Stop after the current operation?", "stop")
        if re.fullmatch(r"(please |can you |could you )?(slow down|slower|slow the (motor|stage|scan) down)( a (little|bit|little bit))?( please)?", text):
            return Reply("Reduce both scan speeds by 20%?", "slower")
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
