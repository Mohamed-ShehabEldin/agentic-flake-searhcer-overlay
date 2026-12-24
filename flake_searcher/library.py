"""Discover saved reviews and fixed model versions without loading a detector."""

import json
from pathlib import Path
import re

from .paths import PROJECT_ROOT, MODELS_ROOT
from .starter_features import REFERENCES

EXAMPLES = MODELS_ROOT
METHODS = {
    "rgb": "Colour-RGB", "contrast": "Colour-contrast", "contour": "Colour-contours",
    "cnn": "Contours-CNN", "pixel": "NN-pixel", "patch": "NN-patch", "region": "NN-region",
}
STARTERS = {
    f"{material}-{target}-{objective}x": f"{label} {kind} · {objective}×"
    for material, label, targets in [
        ("bn", "hBN", [("thin", "thin"), ("good_for_gate", "gate")]),
        ("gr", "Graphene", [("monolayer", "monolayer"), ("good_for_gate", "gate")]),
    ]
    for target, kind in targets
    for objective in (5, 100)
}


def example_path(key, method):
    name = STARTERS[key].replace(" · ", "-").replace(" ", "-").replace("×", "x")
    suffix = ".h5" if method.startswith("NN-") else ".flake.json"
    return EXAMPLES / f"{name}-{method}{suffix}"


def starter_path(key):
    if key not in STARTERS:
        raise ValueError("Unknown starter")
    return example_path(key, "Colour-local" if key.endswith("-5x") else "Colour-radial")


STARTER_KEYS = {starter_path(key): key for key in STARTERS}
EXAMPLE_KEYS = {example_path(key, method): key for key in STARTERS for method in METHODS.values()}
EXAMPLE_KEYS.update(STARTER_KEYS)
PUBLIC_MODELS = set(EXAMPLE_KEYS) | {EXAMPLES / name for name in (
    "TIT_10x-NN.h5", "WSe2_EVE Microscope_10x_ALPHA-NN.h5",
    "WSe2_EVE Microscope_20x_ALPHA-NN.h5", "WSe2_EVE Microscope_50x_ALPHA-NN.h5",
    "WSe2_EVE Microscope_50x - BETA_M1(90+)-NN.h5",
    "WSe2_EVE Microscope_50x - BETA_M2(95+)-NN.h5",
)}


def public_label(path):
    """Only the fixed example catalogue may supply names to a provider."""
    return display_name(path) if Path(path) in PUBLIC_MODELS else "custom detector"


def bundled_detectors():
    return {display_name(p): p for p in PUBLIC_MODELS
            if p.is_file() and p.resolve() == p}


def models_in(folder):
    """List only direct neighbours. Never open a network just to populate a menu."""
    try:
        return sorted((p for p in folder.iterdir() if p.is_file()
                       and p.name.lower().endswith((".flake.json", ".h5"))),
                      key=lambda p: re.sub(r"\d+", lambda m: m[0].zfill(8), p.name.casefold()))
    except OSError:
        return []


def picker_entries(folder):
    """Keep user filenames recognizable, including renamed copies of a detector."""
    files = models_in(folder)
    if folder == EXAMPLES:
        return list(catalog(files))
    # For app-generated versions show the original target and distinguish repeats.
    generated = [p for p in files if re.search(r"-\d{8}-\d{6}-[a-f0-9]{8}\.", p.name)]
    names = {p: name for name, p in catalog(generated)}
    return [(names.get(p, p.name), p) for p in files]


def library_root():
    return Path.home() / "Agentic Flake Searcher"


def review_files():
    folders = [library_root(), PROJECT_ROOT / "evaluation-results/Lab/reviews"]
    return [p for root in folders for p in sorted(root.glob("*.review.json")) if p.is_file()]


def model_folders():
    lab = PROJECT_ROOT / "evaluation-results/Lab"
    return {
        EXAMPLES: "Examples",
        (library_root() / "models").resolve(): "Personal library",
        lab / "models": "Lab models",
        lab / "reviews/models": "Lab reviews",
        PROJECT_ROOT / "models/pilot": "Pilot models",
        PROJECT_ROOT / "models": "Project models",
    }


def model_files():
    return [p for root in model_folders() for p in models_in(root)]


def model_format(path):
    return ".h5" if path.suffix.lower() == ".h5" else ".flake.json"


def loaded_description(model):
    """Describe the validated object even if its file was renamed or replaced."""
    from .local_detector import LocalDetector

    if not isinstance(model, LocalDetector):
        return "Neural network (NN) · .h5"
    if model.data["mode"] in REFERENCES:
        kind = "Contours + CNN" if model.verifier is not None else "Contours"
        return f"{kind} · {REFERENCES[model.data['mode']]} · .flake.json"
    if model.verifier is not None:
        return "Contours + CNN · .flake.json"
    method = {"rgb": "RGB", "contrast": "contrast", "contour": "contours",
              "local": "local contrast", "radial-gr": "radial", "radial-bn": "radial"}
    return f"Colour · {method[model.data['mode']]} · .flake.json"


def objective_from_name(name):
    match = re.search(r"(?<![0-9])([0-9]+)\s*[x×](?![a-z0-9])", name, re.I)
    return match[1] if match else None


def target_name(name):
    return STARTERS.get(name, name)


def display_name(path):
    path = Path(path)
    if path in EXAMPLE_KEYS:
        target = STARTERS[EXAMPLE_KEYS[path]]
        method = path.name.removesuffix(model_format(path)).split("-", 3)[-1]
        return target + " · " + method.replace("-", " ")
    if path.suffix.lower() == ".h5":
        return path.stem.replace("_", " ").replace("-NN", " · NN")
    try:
        with path.open("rb") as f:
            data = json.loads(f.read(2_000_000))
        name = target_name(str(data["target"]))
        if data.get("mode") in REFERENCES:
            kind = "Contours + CNN" if data.get("format") == "flake-cascade-v1" else "Contours"
            return f"{name} · {kind} · {REFERENCES[data['mode']]}"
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
