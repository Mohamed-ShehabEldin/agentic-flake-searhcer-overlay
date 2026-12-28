"""Material names shared by dictation, the offline guide and detector lookup."""
import re

from .scan_memory import normalize

NAMES = {
    "WSe2": "tungsten diselenide", "WS2": "tungsten disulfide",
    "MoSe2": "molybdenum diselenide", "MoS2": "molybdenum disulfide",
    "hBN": "hexagonal boron nitride", "Graphene": "graphene",
}

MATERIALS = {name: formula for formula, name in NAMES.items()}
MATERIALS.update({formula.lower(): formula for formula in NAMES})
MATERIALS.update({"boron nitride": "hBN", "h b n": "hBN"})
for formula in ("WSe2", "MoSe2", "WS2", "MoS2"):
    metal, compound = NAMES[formula].split()
    variants = (("di selenide", "diselnide") if compound == "diselenide"
                else ("disulphide", "di sulfide", "di sulphide"))
    for variant in variants:
        MATERIALS[f"{metal} {variant}"] = formula
    symbols = re.findall(r"[A-Z][a-z]?", formula)
    for letters in (formula[:-1].lower(), " ".join(formula[:-1].lower()),
                    " ".join(symbols).lower(), symbols[0].lower() + " " + " ".join(symbols[1].lower())):
        for two in ("two", "2"):
            MATERIALS[f"{letters} {two}"] = formula
    MATERIALS[formula[:-1].lower() + "₂"] = formula

# Offer changes only for short, single-target utterances. Don't rewrite free
# conversation, instructions, multi-target comparisons or negations.
_SEARCH = re.compile(
    r"(?:(?:please )?(?:find|look for|search for|show me) )?(?:a |the )?"
    r"(?P<kind>monolayer|mono layer|single layer|bilayer|bi layer|few layer|thin) "
    r"(?P<material>[a-z0-9₂]+(?: [a-z0-9₂]+){0,6}?)"
    r"(?P<objective> (?:at |under )?\d{1,3} ?x)?", re.I)
_PROTECTED = re.compile(
    r"\b(?:not|no|never|except|without|instead|or|but|then|stop|cancel|move|start|scan|"
    r"return|go|confirm|load|send|compare|versus|vs|using|for|from|with|on|at|under)\b")


def speech_target(text):
    """Return a draft with a known formula, or an explicit choice of drafts."""
    match = _SEARCH.fullmatch(normalize(text.replace("×", "x")))
    if not match:
        return None
    term = match["material"]
    kind = {"mono layer": "monolayer", "single layer": "monolayer",
            "bi layer": "bilayer", "few layer": "few-layer"}.get(match["kind"], match["kind"])
    suffix = match["objective"] or ""

    def request(formula):
        return f"Find {kind} {formula}{suffix}"

    if term in MATERIALS:
        # Leave a clear formula or common name in the operator's own words.
        if term in ("graphene", "hbn", "boron nitride", "wse2", "ws2", "mos2", "mose2"):
            return None
        return request(MATERIALS[term])
    if (_PROTECTED.search(term) or re.search(r"\d", term)
            or any(re.search(r"\b" + re.escape(name) + r"\b", term) for name in MATERIALS)):
        return None
    # There is no reliable inference from an unrelated sequence of sounds.
    # Preserve the transcription until the operator chooses a material.
    return {formula: request(formula) for formula in NAMES}
