"""Material names shared by dictation, the offline guide and detector lookup."""
import re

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

# This context belongs to the model instructions, never to the user's text.
CONVERSATION = """
People may type or dictate. Keep ordinary conversation open, including jokes, quotations,
thanks and corrections. Use the conversation to understand their intent. Take a plausible
literal reading seriously. A lab term alone is not a request to operate the microscope.
When a search target sounds garbled, keep the parts you understood and ask a short open
question about the missing detail. If context suggests a sound-alike, offer it tentatively
and wait for clarification before choosing any detector or proposing a related action.
A correction can change the subject entirely. Accept materials beyond the built-in library.
Common examples include """ + ", ".join(f"{name} ({formula})" for formula, name in NAMES.items()) + "."
