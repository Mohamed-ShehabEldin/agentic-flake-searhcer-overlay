"""Interpret common follow-ups locally, including while a scan is running."""
import re

from .agent import Reply
from .scan_memory import normalize


def field_request(message, awaiting_direction=False):
    text = normalize(message)
    if re.search(r"\b(?:not|never|don't|dont|unless|if|instead|stop|without|avoid|shouldn't)\b", text):
        return None
    text = re.sub(r"^(?:oh |i meant |i mean |maybe |can you |could you |would you |please |now |and )+", "", text)
    text = text.removesuffix(" please")
    if re.fullmatch(r"(?:show |open |show me |where (?:is|are) |give me (?:a )?(?:local )?links? (?:to|for) )?(?:the |my )?"
                    r"(?:(?:scan|output|results?|project|training|model|models|review|local) )?folders?", text):
        return Reply("", "folders")
    if re.fullmatch(r"(?:where (?:did you |did it |are (?:the )?)?(?:save|saved|saving) .+|"
                    r"where (?:are|did) (?:my |the )?(?:results|images|photos|frames|models)(?: go| saved)?)", text):
        return Reply("", "folders")
    if re.search(r"\b(?:this|that|last|previous|current|the) (?:row|column|pass)\b", text):
        if re.search(r"\b(?:flakes?|regions?|candidates?|detections?|hits?|matches|how many)\b", text):
            return Reply("", "previous_row" if "previous " in text else "row_status")
        if re.fullmatch(r"(?:check|look|find|seek|go|move|scan|search)(?: for| to| until)? "
                        r"(?:the )?(?:end|edge) of (?:the|this|current) row", text):
            return Reply("Review one pass along X to the chip edge. Set direction and travel first.", "seek_edge")
    if (not re.search(r"\b(?:train|model|load|move|go|show)\b", text)
            and re.search(r"\b(?:new|more|extra|additional|since|another)\b", text) and re.search(
            r"\b(?:flakes?|detections?|regions?|candidates?|hits?|matches|found|find|anything)\b", text)):
        return Reply("", "new_hits")
    if re.fullmatch(r"(?:do |start |run |set up )?(?:a |the )?(?:regular )?scan", text):
        return Reply("I can set up a regular grid. For a boundary search, say “smart scan”.", "scan")
    if re.fullmatch(r"(?:how many (?:flakes|candidates|matches) (?:are )?(?:in|on) (?:it|this|this image|this view)|"
                    r"what did (?:you|it) (?:find|detect)(?: here)?)", text):
        return Reply("", "view_status")
    if re.fullmatch(r"(?:does (?:it|this|that|the (?:window|image|view)) have|"
                    r"(?:did|do|can|have) you (?:see|find|found|detect|detected)|"
                    r"are there|is there)? ?(?:any |a )?(?:flakes?|matches|candidates?)"
                    r"(?: here| there| in (?:it|this|the (?:view|window|image))| so far)?", text):
        return Reply("", "view_status")
    if re.fullmatch(r"(?:check|inspect|test|look at|take a look at) (?:the |this )?"
                    r"(?:current |microscope |live )?(?:window|view|image|frame)(?: for flakes)?", text):
        return Reply("Check the current microscope view with your local detector?", "inspect")
    direction = r"(?:to )?(?:the )?(left|right|up|down)"
    match = re.fullmatch(r"(?:(?:move|jog|go)(?: the stage)? )(?:" + direction +
                         r" )?(?:and |then |and then )(?:check|inspect|look|test)"
                         r"(?: (?:again|for flakes|the view|the window|it))?", text)
    if not match:
        match = re.fullmatch(direction + r" (?:and |then )(?:check|inspect|look|test)(?: again)?", text)
    if match or awaiting_direction:
        move = match or re.fullmatch(r"(?:(?:move|go|jog) )?" + direction, text)
        if move:
            if not move[1]:
                return Reply("Which direction should I move before checking? Left, right, up or down?", "ask_direction")
            return Reply(f"Move {move[1]} using Stage settings, then check the settled view locally?", "check_" + move[1])
    return None


def row_summary(scan, previous=False):
    """Describe the most recently sampled pass, even after a stop."""
    row = next(reversed(scan.row_counts), 0) - int(previous)
    label = "column" if scan.scan_counts.get("vertical") else "row"
    counts = scan.row_counts.get(row)
    if not counts:
        return f"No previous {label} recorded." if previous else f"No {label} frames recorded yet.", None
    fields = counts["positions"]
    prefix = f"{label.title()} {row} · {fields} " + ("field" if fields == 1 else "fields") + " sampled. "
    if not scan.scan_counts["detectors"]:
        return prefix + "No detector was active, so there is no flake count.", row
    n = counts["candidate_regions"]
    flagged = counts["candidate_frames"]
    text = (prefix + f"{n} candidate " + ("region" if n == 1 else "regions") +
            f" in {flagged} flagged " + ("field" if flagged == 1 else "fields") +
            ". Overlapping views can repeat a flake.")
    if counts["errors"]:
        text += f" {counts['errors']} frame errors. Results are incomplete."
    if not previous and scan.scan_counts.get("reason"):
        text += " " + scan.scan_counts["reason"]
    return text, row


def extra_summary(scan, baseline):
    counts = scan.scan_counts
    if not counts or not counts["detectors"]:
        return "There are no detector results for this scan."
    total = counts["candidate_regions"]
    prior = baseline and baseline[0] == scan.scan_number
    extra = total - (baseline[1] if prior else 0)
    since = "your last count" if prior else "the scan began"
    unit = "region" if extra == 1 else "regions"
    text = (f"{extra} new candidate {unit} since {since}. "
            f"{total} total in {counts['positions']} sampled fields. Views can overlap.")
    if counts["errors"]:
        text += f" {counts['errors']} frame errors."
    return text
