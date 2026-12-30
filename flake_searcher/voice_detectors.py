"""Resolve detector requests locally. Never give a model access to private filenames."""
import re
from functools import lru_cache

from .library import bundled_detectors, display_name, library_root, models_in
from .material_words import MATERIALS

_ALIASES = {**MATERIALS, "c n n": "cnn", "n n": "nn", "convolutional neural network": "cnn",
            "neural network": "nn", "mono layer": "monolayer", "single layer": "monolayer",
            "color": "colour", "contour": "contours", "r g b": "rgb"}
_PATTERN = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(_ALIASES, key=len, reverse=True))) + r")\b")
_FILL = set("a an the model detector at for by from magnification objective of named called trained".split())


@lru_cache(maxsize=512)
def terms(text):
    name = text.casefold().replace("×", "x").replace("_", " ").replace("’", "'")
    name = re.sub(r"'s\b", "", name)
    name = " ".join(re.findall(r"[^\W_]+", name))
    name = _PATTERN.sub(lambda m: _ALIASES[m[0]].casefold(), name)
    for token, value in (("one hundred", "100"), ("fifty", "50"), ("twenty", "20"),
                         ("ten", "10"), ("five", "5")):
        name = re.sub(rf"\b{token}\s*(x|times)\b", value+"x", name)
    name = re.sub(r"\b(\d+)\s*(x|times)\b", r"\1x", name)
    return frozenset(name.split()) - _FILL


def personal():
    root = library_root().resolve() / "models"
    if root.is_symlink() or root.resolve() != root.absolute():
        return {}
    # Data-only local format. Never deserialize arbitrary Keras archives by voice.
    items = {}
    for path in models_in(root):
        if (path.name.lower().endswith(".flake.json") and path.resolve() == path
                and path.stat().st_size <= 2_000_000):
            items["Library · " + path.name[:-len(".flake.json")]] = path
    return items


def inventory():
    return {**bundled_detectors(), **personal()}


def stamp(path):
    if path is not None:
        st = path.stat()
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def matches(name):
    wanted = terms(name)
    if not wanted:
        return {}
    result = {}
    for label, path in inventory().items():
        keys = terms(label)
        if label.startswith("Library · "):
            keys |= terms(display_name(path))
        if wanted <= keys:
            result[label] = path
    return result
