"""Discover saved reviews and fixed model versions without loading a detector."""

import json
from pathlib import Path
import re

from .paths import PROJECT_ROOT, MODELS_ROOT

EXAMPLES = PROJECT_ROOT / "models/examples"
METHODS = {
    "rgb": "RGB", "contrast": "Contrast", "contour": "Contours",
    "cnn": "Contours + CNN", "pixel": "NN pixel", "patch": "NN patch", "region": "NN region",
}


def example_method(path):
    if path.parent == EXAMPLES:
        return path.name.split(".")[0].rsplit("-", 1)[-1]


def library_root():
    return Path.home() / "Agentic Flake Searcher"


def review_files():
    folders = [library_root(), PROJECT_ROOT / "evaluation-results/Lab/reviews"]
    return [p for root in folders for p in sorted(root.glob("*.review.json")) if p.is_file()]


def model_folders():
    lab = PROJECT_ROOT / "evaluation-results/Lab"
    return {
        PROJECT_ROOT / "models/starters": "Starter",
        (library_root() / "models").resolve(): "Personal library",
        lab / "models": "Lab models",
        lab / "reviews/models": "Lab reviews",
        PROJECT_ROOT / "models/pilot": "Pilot models",
        MODELS_ROOT: "Project models",
        EXAMPLES: "Experimental example",
    }


def model_files():
    return [p for root in model_folders() for p in sorted(root.glob("*"))
            if p.is_file() and p.name.lower().endswith((".flake.json", ".h5"))]


def model_format(path):
    return ".h5" if path.suffix.lower() == ".h5" else ".flake.json"


def objective_from_name(name):
    match = re.search(r"(?<![0-9])([0-9]+)\s*[x×](?![a-z0-9])", name, re.I)
    return match[1] if match else None


def target_name(name):
    known = re.fullmatch(r"(bn|gr)-(good_for_gate|monolayer|thin)-(\d+)x", name)
    if not known:
        return name
    material, target, objective = known.groups()
    material = {"bn": "hBN", "gr": "Graphene"}[material]
    target = {"good_for_gate": "gate", "monolayer": "monolayer", "thin": "thin"}[target]
    return f"{material} {target} · {objective}×"


def display_name(path):
    path = Path(path)
    method = example_method(path)
    if method in METHODS:
        return target_name(path.name.rsplit("-", 1)[0]) + " · " + METHODS[method]
    if path.suffix.lower() == ".h5":
        return path.stem.replace("_", " ")
    try:
        with path.open("rb") as f:
            data = json.loads(f.read(2_000_000))
        name = target_name(str(data["target"]))
        if data.get("format") == "flake-regions-v2":
            return name + " · Neural regions"
        if data.get("format") == "flake-contour-v1":
            name += " · Contours"
        if data.get("format") == "flake-cascade-v1":
            name += " · Contours + CNN"
        if data.get("format") == "flake-color-v1":
            name += " · " + {"rgb": "RGB", "contrast": "Contrast"}[data["mode"]]
        return name
    except (OSError, ValueError, KeyError, TypeError):
        return path.name


def catalog(paths):
    names = [(display_name(path), path) for path in dict.fromkeys(paths)]
    seen = set()
    duplicates = set()
    for name, _ in names:
        if name in seen:
            duplicates.add(name)
        seen.add(name)
    for name, path in names:
        if name in duplicates:
            version = re.search(r"-(\d{8})-(\d{6})-([a-f0-9]{8})\.", path.name)
            if version:
                date, time, code = version.groups()
                name = f"{name} · {date} {time} · {code}"
            else:
                name = f"{name} · {path.name}"
        yield name, path
