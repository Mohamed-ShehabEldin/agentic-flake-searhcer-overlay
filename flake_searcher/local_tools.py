"""Native function calls for local chat models. Never execute a call from the model."""
import json
import re
from .agent import ACTIONS, Reply, SCAN_FIELDS, parse_reply

INSTRUCTIONS = """You are the user's microscope lab partner. Respond naturally and concisely.
For questions use the supplied observations. Admit what is unknown. Use one tool only when needed.
A tool proposes an action for the operator's review. Plain text cannot create or confirm proposals.
If the operator requests a motion or changes its parameters, call the appropriate tool.
Answer any questions accompanying the proposal in the tool's explanation.
When idle, ask what happened if the operator reports an unspecified problem. Never assume a recovery action.
Do not say you proposed, ran or changed anything without evidence. When asked about a completed
result, give a read-only answer. When someone reports trouble during motion, request a stop.
Never guess an axis mapping. Axis observations refer to the side revealing NEW material.
Instrument coordinates count acknowledged steps, not measured distance. No detector is needed
for a jog. Detection requires an explicit request. Compare is a local image shift measurement.
One approved picture is the only direct vision. The physical objective is unverified.
Detections are candidate regions, not confirmed flakes, layer counts or unique samples.
Use conversation to resolve corrections. Preserve unmodified draft parameters.
Use active readings over previous claims. Confirmations happen in the app only.
Clarify ambiguity instead of taking action. Give no private analysis."""


def tool(name, description, fields, required=()):
    return dict(type="function", function=dict(name=name, description=description,
                parameters=dict(type="object", properties=fields, required=list(required),
                                additionalProperties=False)))


def choice(*values):
    return dict(type="string", enum=list(values))


COUNT = dict(type="integer", minimum=1, maximum=1000)
SPEED = dict(type="number", minimum=.008, maximum=.1)
COMMON = dict(steps=COUNT, speed=SPEED,
              explanation=dict(type="string", description="Brief answer to the operator, including whether any motion occurred."),
              compare=choice("yes", "no"), source=choice("stage", "draft"))
SPECIAL = ("move_stage", "calibrate_axes", "edit_scan", "lookup_scan", "visit", "path")
TOOLS = [
    tool("move_stage", "Propose or revise a single jog. Speed in revolutions per second.",
         dict(**COMMON, direction=choice("+X", "-X", "+Y", "-Y", "left", "right", "up", "down"),
              detect=choice("yes", "no")), ("direction",)),
    tool("calibrate_axes", "Propose or revise both axis tests. Shared steps and speed set BOTH motors. "
         "Edit an individual value with x_steps, y_steps, x_speed or y_speed. "
         "Optional motor checks which test is next. It does not select the axis to edit. "
         "Supply observation only after a test. Omit motor after second observation.",
         dict(**COMMON, motor=choice("X", "Y"), observation=choice("left","right","up","down","retry"),
              x_steps=COUNT, y_steps=COUNT, x_speed=SPEED, y_speed=SPEED)),
    tool("edit_scan", "Propose a scan or update changed fields. Defaults to smart zigzag ending on base. Objective is magnification.",
         {k: dict(type="string") for k in SCAN_FIELDS}),
    tool("lookup_scan", "Look up a past scan by optional filters. Number 0 means latest.",
         dict(material=dict(type="string"), kind=dict(type="string"), objective=dict(type="string"),
              number=dict(type="integer"))),
    tool("visit", "Propose visiting the Nth candidate from the current scan.", dict(number=dict(type="integer")), ("number",)),
    tool("path", "Propose a path of relative XY step pairs starting at [0,0].",
         dict(points=dict(type="array",items=dict(type="array",items=dict(type="integer")))), ("points",)),
    tool("instrument", "Read extra instrument data, request stop, or propose one listed operation.",
         dict(action=choice(*(a for a in ACTIONS if a not in (*SPECIAL, "none")))), ("action",))
]


def available_tools(state):
    """Expose only relevant parameters. Dispatch still validates every call independently."""
    from copy import deepcopy
    tools = deepcopy(TOOLS)
    active = state.get("motion_active") or state.get("active_plan")
    for entry in tools:
        fn = entry["function"]
        args = fn["parameters"]["properties"]
        if "source" in args:
            if state.get("motion_draft"):
                fn["description"] += " Use source=draft to retain the previous settings."
            else:
                del args["source"]
        if not state.get("awaiting_new_material_side"):
            args.pop("observation", None)
        if fn["name"] == "instrument" and not active:
            args["action"]["enum"].remove("stop")
    return tools


def check_assistant_text(message):
    content = message.get("content", "")
    if not isinstance(content, str) or re.search(r"</?think(?:ing)?>", content, re.I):
        raise ValueError("Unseparated reasoning in model response.")


def decode_message(message):
    check_assistant_text(message)
    calls = message.get("tool_calls") or []
    content = message.get("content", "")
    if not isinstance(content, str) or len(content) > 16000 or len(calls) > 1:
        raise ValueError("One operation at a time")
    if not calls:
        if not content.strip():
            raise ValueError("Empty reply")
        return Reply(content.strip()[:3000])
    fn = calls[0]["function"]
    args = fn["arguments"]
    if not isinstance(args, dict):
        raise ValueError("Invalid arguments")
    name = fn["name"]
    spec = next((t["function"]["parameters"] for t in TOOLS if t["function"]["name"] == name), None)
    if not spec or set(args) - set(spec["properties"]) or set(spec["required"]) - set(args):
        raise ValueError("Invalid tool call")
    for key, value in args.items():
        if key == "points":
            continue
        if type(value) not in (str, int, float):
            raise ValueError("Invalid field")
        if "enum" in spec["properties"][key] and value not in spec["properties"][key]["enum"]:
            raise ValueError("Invalid choice")
    explanation = args.get("explanation", content)
    if not isinstance(explanation, str):
        raise ValueError("Invalid explanation")
    edits = [dict(field=k, value=str(v)) for k, v in args.items()
             if k not in ("action", "points", "number", "explanation")]
    return parse_reply(json.dumps(dict(action=args.get("action", name), edits=edits,
        reply=content.strip() or "Review the proposed operation.", points=args.get("points", []),
        number=args.get("number", 0), explanation=explanation.strip())))
