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


# Keep only catalogue attributes between turns. A detector goal is never a scan
# or travel request. Changing one attribute replaces that attribute alone.
_GROUPS = (
    frozenset(MATERIALS[k].casefold() for k in MATERIALS),
    frozenset(("thin", "gate", "monolayer")),
    frozenset(("cnn", "nn", "colour")),
    frozenset(("rgb", "contrast", "contours", "pixel", "region", "patch")),
)
_ACTION = re.compile(r"\b(?:load|switch to|select|choose|pick|use|set up|go with|apply|search for|scan for|look for|find)\b")
_EXCLUDE = re.compile(r"\b(?:cancel|forget|stop|never|don't|dont|not|if|explain|why|history|saved|yesterday|past|earlier|already|previous|what is|what do|tell me about|did you|did we|was|were)\b")
_FILLERS = frozenset(("i we want need meant can could would you to let's let s us please now today "
                     "actually instead just use load select choose pick go with switch set up apply search scan "
                     "look find and in on it that this try change make only alone yes okay ok").split())


def selection_request(phrase):
    """Local evidence for a delegated change, never from generated replies."""
    return (not _EXCLUDE.search(phrase)
            and not phrase.startswith(("what ", "which ", "how ", "where ", "is ", "are "))
            and bool(_ACTION.search(phrase) or re.search(
                r"\b(?:put|prefer|pick|choose|swap|replace|pair|add|remove|clear|instead|loading|loaded)\b", phrase)))


def goal(phrase, previous):
    """Return active search filters, and whether this turn is a clear selection."""
    if _EXCLUDE.search(phrase):
        return {}, False
    words = terms(phrase)
    groups = (*_GROUPS, frozenset(w for w in words if re.fullmatch(r"[0-9]+x", w)))
    found = {i: words & group for i, group in enumerate(groups) if words & group}
    if not found or any(len(v) != 1 for v in found.values()):
        return {}, False
    if not previous and not _ACTION.search(phrase):
        return {}, False
    if words - frozenset().union(*found.values()) - _FILLERS:
        return {}, False
    criteria = {i: next(iter(v)) for i, v in found.items()}
    if 0 in criteria and previous.get(0) != criteria[0]:
        previous = {}
    combined = {**previous, **criteria}
    if 2 in criteria and 3 not in criteria:
        combined.pop(3, None)
    if 3 in criteria and 2 not in criteria:
        combined.pop(2, None)
    # A new search can still be an open-ended question about feasibility.
    choosing = (bool(previous) or bool(re.search(r"\b(?:load|select|choose|use|pick|go with|switch to|apply)\b", phrase)))
    return combined, choosing
