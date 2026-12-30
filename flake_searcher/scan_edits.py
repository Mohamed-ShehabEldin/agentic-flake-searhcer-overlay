"""Common editable scan settings for language models, speech and local commands."""
from dataclasses import replace
import re
from .agent import SCAN_FIELDS
from .lab_guide import KINDS, MATERIALS
from .scan_memory import NUMBERS

SMART = {"boundary", "empty_frames", "x_limit", "y_limit", "framing", "overlap"}
GRID = {"rows", "columns", "x_speed", "y_speed", "zigzag"}
ATTR = {"x_steps": "pitch_x", "y_steps": "pitch_y", "columns": "nx", "rows": "ny",
        "x_speed": "sx", "y_speed": "sy", "empty_frames": "gap"}


def settings(plan):
    """Allowlisted context, without the folder, image or personal file names."""
    data = dict(mode="smart" if plan.mode == "base" else "grid", trial=plan.trial_only,
                material=plan.material, kind=plan.kind, objective=plan.objective or "auto",
                detector="photos" if plan.photos_only else
                ("starter" if plan.material or plan.kind or plan.objective else "current"),
                x_steps=plan.dx, y_steps=plan.dy, x_direction=-1 if plan.step_x < 0 else 1,
                y_direction=-1 if plan.step_y < 0 else 1,
                zigzag=plan.zigzag, save_all=plan.saving == 'all', saving=plan.saving,
                first_axis="vertical" if plan.vertical else "horizontal")
    if plan.mode == "base":
        data.update(speed=plan.sx, framing=plan.framing, overlap=plan.overlap, boundary=plan.boundary, empty_frames=plan.gap,
                    x_limit=plan.x_limit, y_limit=plan.y_limit)
    if not plan.smart:
        data.update(columns=plan.nx, rows=plan.ny)
    if plan.mode == "grid":
        data.update(x_speed=plan.sx, y_speed=plan.sy)
    return data


def validate_plan(plan):
    plan.validate()
    if not 5 <= plan.overlap <= 50:
        raise ValueError("Choose 5–50% overlap.")
    if not (1 <= plan.gap <= 5 and plan.boundary in ("base", "edge")
            and 1 <= plan.x_limit <= 20000 and 1 <= plan.y_limit <= 20000):
        raise ValueError("Use 1–5 empty frames and travel limits of 1–20000 steps.")
    if plan.mode == "base":
        if plan.sx != plan.sy or not plan.zigzag:
            raise ValueError("Smart scan uses zigzag rows and one speed for both axes.")
        if (plan.dx > plan.x_limit or plan.dy > plan.y_limit
                or not plan.framing and (plan.x_limit//plan.dx+1)*(plan.y_limit//plan.dy+1) > 10000):
            raise ValueError("Check pitch and travel limits. Smart scan allows up to 10,000 fields.")
    if plan.trial_only and max(plan.nx, plan.ny) > 2:
        raise ValueError("A trial is at most two fields per axis. Review the full plan to enlarge it.")
    return plan


def revise(plan, edits):
    """Return one complete, validated revision or leave the original untouched."""
    fields = dict(edits)
    if not fields or len(fields) != len(edits) or not fields.keys() <= set(SCAN_FIELDS):
        raise ValueError("Give each setting once.")
    changes = {}
    smart, grid = fields.keys() & SMART, fields.keys() & GRID
    if plan.mode == "base" and grid and not (fields.keys() & {"rows", "columns"} or fields.get("mode") == "grid"):
        raise ValueError("Smart zigzag uses a shared speed. Say “regular” for separate axis speeds.")
    mode = fields.get("mode", "grid" if grid else "smart" if smart else None)
    if mode is not None:
        if mode not in ("smart", "grid") or (grid and mode != "grid") or (smart and mode != "smart"):
            raise ValueError("Choose either smart boundaries or fixed grid settings.")
        if mode == "smart":
            changes.update(mode="base", sx=min(plan.sx, plan.sy), sy=min(plan.sx, plan.sy), zigzag=True)
        else:
            changes.update(plan.grid_defaults(), mode="grid")
        if ("mode" in fields or mode != settings(plan)["mode"]
                or fields.keys() & {"columns", "rows"}):
            changes["trial_only"] = False
    if "speed" in fields and fields.keys() & {"x_speed", "y_speed"}:
        raise ValueError("Give either a shared speed or individual speeds.")
    if "detector" in fields:
        if fields.keys() & {"material", "kind", "objective"} or fields["detector"] not in ("photos", "current"):
            raise ValueError("Choose a target, the current detector or photos only.")
        changes.update(material="", kind="", objective=0, photos_only=fields["detector"] == "photos")
    if "empty_frames" in fields:
        if fields.get("boundary", "base") != "base":
            raise ValueError("An empty-frame count needs the full-frame boundary.")
        changes["boundary"] = "base"
    for name, value in fields.items():
        if name == "first_axis":
            if value not in ("horizontal", "vertical"):
                raise ValueError("Choose horizontal or vertical first.")
            changes["vertical"] = value == "vertical"
            continue
        if name in ("mode", "detector"):
            continue
        if name in ("material", "kind", "objective"):
            changes["photos_only"] = False
        if name in ("material", "kind", "boundary", "zigzag", "framing", "save_all"):
            allowed = {"kind": KINDS.values(), "material": MATERIALS.values(),
                       "framing": ("yes", "no"), "save_all": ("yes", "no", "mixed"), "zigzag": ("yes", "no"), "boundary": ("base", "edge")}[name]
            if value not in allowed:
                raise ValueError("Please clarify the " + name + ".")
            if name == "material" and value != plan.material and plan.material and "kind" not in fields:
                changes["kind"] = ""
            if name == "save_all":
                changes[name] = {"yes": True, "no": False, "mixed": None}[value]
            else:
                changes[name] = value == "yes" if name in ("zigzag", "framing") else value
        elif name == "objective":
            if value != "auto" and not re.fullmatch(r"[1-9][0-9]{0,2}", value):
                raise ValueError("Give an objective like 5x or 100x.")
            changes[name] = 0 if value == "auto" else int(value)
        elif name.endswith("speed"):
            changes["initial_rates"] = None
            if not re.fullmatch(r"0?\.[0-9]{1,3}", value):
                raise ValueError("Use a speed from 0.008 to 0.4 rev/s with up to three decimals.")
            if name == "speed":
                changes.update(sx=float(value), sy=float(value))
            else:
                changes[ATTR[name]] = float(value)
        else:
            if not re.fullmatch(r"[1-9][0-9]{0,4}", value):
                raise ValueError("Use positive whole numbers for steps, travel and frame counts.")
            changes[ATTR.get(name, name)] = int(value)
    return validate_plan(replace(plan, **changes))


def local_edit(plan, message):
    """Compose unambiguous offline assignments. Never silently discard a clause."""
    text = message.lower().strip(" .!?").replace("×", "x")
    text = re.sub(r"\b(" + "|".join(NUMBERS) + r")\b",
                  lambda m: str(NUMBERS.index(m[0])+1), text)
    text = re.sub(r"^(?:please |could you |can you |actually,? |let's )+", "", text)
    text = text.removesuffix(" please")
    parts = re.split(r"\s*(?:,|\band\b|\bthen\b)\s*", text)
    commands = []
    for part in filter(None, parts):
        part = re.sub(r"^(?:(?:set|make|change|use|switch|the|it|to|keep) )+", "", part)
        axis = re.fullmatch(r"([xy])(?: (?:axis|pitch|steps|limit|travel|speed))? *(?:to |at |of |[=:] *)?"
                            r"(\d+|0?\.\d+) *(steps?|rev/s|rps)?", part)
        trailing = re.fullmatch(r"(\d+|0?\.\d+) *(steps?|rev/s|rps)? (?:on |in |for )?([xy])", part)
        gap = re.fullmatch(r"(?:wait for |turn after )?(\d+) (?:consecutive )?(?:full )?"
                           r"(?:empty|base|non[- ]chip|blank) frames?", part)
        grid = re.fullmatch(r"(\d+)\s*(?:by|x)\s*(\d+)(?: (?:fields|frames|grid))?", part)
        speed = re.fullmatch(r"(?:speed (?:to |at )?)?(0?\.\d+) *(?:rev/s|rps)?", part)
        steps = re.fullmatch(r"(\d+) (?:motor )?steps?", part)
        orientation = re.fullmatch(r"(?:(?:go|start|scan|run) )?(horizontal|vertical)(?:ly)?(?: first)?", part)
        overlap = re.fullmatch(r"(?:overlap (?:to )?)?(\d{1,2})%(?: overlap)?", part)
        if overlap:
            commands.extend((("overlap", overlap[1]), ("framing", "yes")))
        elif part in ("smart framing", "smart framing on", "smart framing off", "fixed steps", "fixed framing"):
            commands.append(("framing", "yes" if part in ("smart framing", "smart framing on") else "no"))
        elif part in ("mixed saving", "save previews", "save hits and previews", "save hits plus previews"):
            commands.append(("save_all", "mixed"))
        elif part in ("save all frames", "save flagged frames", "save hits only"):
            commands.append(("save_all", "yes" if part == "save all frames" else "no"))
        elif orientation:
            commands.append(("first_axis", orientation[1]))
        elif axis or trailing:
            if axis:
                key, value, unit = axis.groups()
            else:
                value, unit, key = trailing.groups()
            setting = "limit" if "limit" in part or "travel" in part else (
                "speed" if "speed" in part or unit in ("rev/s", "rps") else "steps")
            commands.append((key + "_" + setting, value))
        elif gap:
            commands.append(("empty_frames", gap[1]))
        elif grid:
            commands.extend((("columns", grid[1]), ("rows", grid[2])))
        elif speed:
            commands.append(("speed", speed[1]))
        elif steps:
            commands.extend((("x_steps", steps[1]), ("y_steps", steps[1])))
        elif part in ("edge", "1 chip", "single chip", "chip edge", "turn at the edge", "turn at chip edge"):
            commands.append(("boundary", "edge"))
        elif part in ("multiple chips", "multi-chip", "full frame", "full base frame", "full non-chip frame"):
            commands.append(("boundary", "base"))
        elif part in ("half speed", "half the speed", "halve the speed", "twice as slow", "slower", "faster"):
            factor = .5 if "half" in part or "halve" in part or "twice" in part else (.8 if part == "slower" else 1.2)
            if plan.sx == plan.sy:
                commands.append(("speed", str(round(plan.sx*factor, 3))))
            else:
                commands.extend((k, str(round(v*factor, 3))) for k, v in (("x_speed", plan.sx), ("y_speed", plan.sy)))
        elif part in ("more overlap", "less overlap"):
            if plan.smart and plan.framing:
                commands.append(("overlap", str(plan.overlap + (5 if part == "more overlap" else -5))))
                continue
            factor = .8 if part == "more overlap" else 1.2
            commands.extend((k, str(max(1, round(v*factor)))) for k, v in (("x_steps", plan.dx), ("y_steps", plan.dy)))
        elif part in ("smart", "smart scan", "smart zigzag", "regular", "regular scan", "fixed grid"):
            commands.append(("mode", "smart" if part.startswith("smart") else "grid"))
        elif part in ("photos only", "current model"):
            commands.append(("detector", "photos" if part == "photos only" else "current"))
        elif re.fullmatch(r"\d{1,3}\s*x", part):
            commands.append(("objective", part[:-1].strip()))
        else:
            # Target fragments use the same vocabulary as the detector library.
            part = part.removeprefix("for ").replace("few-layer", "few layer")
            for words, name in ((MATERIALS, "material"), (KINDS, "kind")):
                for word, value in words.items():
                    part, count = re.subn(r"\b" + re.escape(word) + r"\b", " ", part)
                    if count:
                        commands.append((name, value))
            if part.strip():
                return None
    return revise(plan, commands) if commands else None
