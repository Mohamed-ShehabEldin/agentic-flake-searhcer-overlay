"""Model effort and review policy. No text classification or provider switching."""
import json
from .agent import SCHEMA


def effort_for(mode, available, active):
    if mode == "off" and "on" in available:
        return "off"
    if mode == "default":
        return ""
    if mode not in ("auto", "review"):
        return mode if mode in available else ""
    # Never select low or disabled thinking on the operator's behalf.
    ranked = ("high", "xhigh", "max", "medium", "on")
    if mode == "review":
        ranked = ("max", "xhigh", "high", "medium", "on")
    elif active:
        ranked = ("medium", "high", "xhigh", "max", "on")
    return next((v for v in ranked if v in available), "")


def local_capabilities(data):
    values = (data.get("thinking") or {}).get("values", [])
    levels = [v for v in values if v in ("medium", "high", "xhigh", "max", "low")]
    if True in values or (not values and "thinking" in data.get("capabilities", [])):
        levels.append("on")
    return dict(effort=levels, vision="vision" in data.get("capabilities", []),
                tools="tools" in data.get("capabilities", []))


def local_request(model, text, effort, native=False):
    # Keep instrument data and the operator's actual question separate from policy.
    data = json.loads(text)
    history = data.pop("conversation")
    rules = data.pop("rules")
    if native:
        from .local_tools import available_tools, INSTRUCTIONS
        rules = INSTRUCTIONS
        data.pop("allowed", None)
    messages = [{"role": "system", "content": rules}]
    for entry in history:
        for role in ("user", "assistant"):
            if isinstance(entry.get(role), str):
                messages.append({"role": role, "content": entry[role]})
    question = messages.pop()["content"] if messages[-1]["role"] == "user" else ""
    state = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    messages.append({"role": "user", "content": "Instrument snapshot and task:\n" + state +
                     "\nLatest operator message:\n" + question +
                     "\nUse action none for discussion. Return only the requested JSON. "
                     "Never include private analysis. Use number 0, points [] and edits [] when unused."})
    # Generate the action first so the model can choose fields in light of it.
    keys = ("action", "edits", "number", "points", "reply", "explanation")
    schema = dict(SCHEMA, required=list(keys), properties={k: SCHEMA["properties"][k] for k in keys})
    payload = dict(model=model, stream=False, format=schema,
                   options=dict(num_ctx=16384, num_predict=4096, temperature=0.2), messages=messages)
    if native:
        payload.pop("format")
        payload["tools"] = available_tools(data["current"])
        messages[-1]["content"] = "Current instrument data and task:\n" + state + "\n" + question
    if effort:
        payload["think"] = {"on": True, "off": False}.get(effort, effort)
    return payload
