"""Session shortcuts, local model inventory and labelled training hand-off."""
import re
from time import monotonic

from .agent import Reply, STARTERS
from .library import model_files, display_name
from .scan_memory import normalize

MATERIALS = {"graphene": "Graphene", "hbn": "hBN", "boron nitride": "hBN",
             "mose2": "MoSe2", "mos2": "MoS2", "wse2": "WSe2", "ws2": "WS2"}
KINDS = {"monolayer": "monolayer", "mono": "monolayer", "single layer": "monolayer",
         "few layer": "few-layer", "bilayer": "bilayer", "gate": "gate", "thin": "thin"}


def find_term(text, options):
    return next((v for k,v in options.items() if re.search(r"\b"+re.escape(k)+r"\b", text)), None)


class LabGuide:
    def __init__(self):
        self.stops = set()
        self.reset()

    def reset(self):
        self.material = self.kind = self.objective = None
        self.missing = self.target = ""
        self.until = 0

    def alias(self, text):
        text = normalize(text)
        if text in ("list stop phrases", "my stop phrases"):
            return Reply("Extra stop phrases this session: " + (", ".join(sorted(self.stops)) or "none"))
        if text in ("clear stop phrases", "forget stop phrases"):
            self.stops.clear()
            return Reply("Extra phrases cleared. The built-in stop commands remain active.")
        match = re.fullmatch(r"(?:when|if) i say (.{2,60}?) (?:you |please |you should )?stop(?: the (?:motor|scan|stage))?", text)
        if match:
            phrase = match[1]
            if len(self.stops) >= 16 or phrase in ("stop listening", "confirm return", "cancel", "mute"):
                return Reply("Choose another phrase or clear stop phrases first.")
            self.stops.add(phrase)
            return Reply(f"“{phrase}” requests a stop for this app session. Say it on its own while listening.")
        return None

    def models(self, message):
        text = normalize(message.replace("×", "x").replace("_", " "))
        text = re.sub(r"\b(one hundred|hundred)\s*(times|x)?\b", "100x", text)
        text = re.sub(r"\bfive\s*(times|x)?\b", "5x", text)
        text = re.sub(r"\bh b n\b", "hbn", text)
        if monotonic() > self.until:
            self.reset()
        if text in ("cancel", "forget that", "never mind", "start over"):
            self.reset()
            return Reply("Search request cleared.")
        if text in ("what models can i load", "list models", "list detectors", "show models",
                    "which models are available", "what models do i have"):
            files = model_files()
            labels = list(dict.fromkeys(display_name(p) for p in files))
            # Local filenames and labels stay out of provider conversation history.
            return Reply(f"{len(files)} local detectors. " + " · ".join(labels[:20]), "load")
        if self.missing and text in ("yes", "i do", "yes i do", "i have one", "browse", "load it"):
            self.missing = ""
            return Reply("Choose your trusted .flake.json or .h5 file using Browse.", "load")
        if self.missing and (re.match(r"^(?:no|nope|i don't|i do not|i dont|i have no)\b", text)
                             or text in ("train it", "train one", "train a new model")):
            self.missing = ""
            return Reply(f"For {self.target}, put clear photos of the same target, objective and lighting "
                         "in one folder. Include difficult backgrounds. I'll suggest a point per photo. "
                         "Confirm or correct it. Compare methods after at least two confirmations, "
                         "then save a new version.", "colour")
        if re.search(r"\b(?:not|never|don't|dont|train|debug|missed|explain|why|test|inspect|second|compare)\b", text):
            return None
        if re.match(r"^(?:what is|why|how|describe|discuss|tell me about|is there a flake)\b", text):
            return None
        material = find_term(text, MATERIALS)
        kind = find_term(text, KINDS)
        if material and len({v for k,v in MATERIALS.items() if re.search(r"\b"+k+r"\b", text)}) > 1:
            self.reset()
            return Reply("Which material should we start with?")
        if material and material != self.material:
            self.reset()
            self.material = material
        objective = re.fullmatch(r"(\d{1,3})\s*x?", text) or re.search(r"\b(\d{1,3})\s*x\b", text)
        if not self.material or not (material or kind or objective):
            return None
        if not material and not (text in KINDS or objective):
            return None
        if "gate" in text and re.search(r"\b(?:mono|monolayer|thin|bilayer)\b", text):
            return Reply("Which should I look for first, gate or the thinner target?")
        self.until = monotonic()+180
        self.kind = kind or self.kind
        if objective:
            self.objective = objective[1] + "x"
        if not self.kind and self.material in ("Graphene", "hBN"):
            return Reply("Monolayer, few-layer or gate?" if self.material == "Graphene" else "Thin hBN or gate?")
        terms = [self.material, self.kind, self.objective]
        files = []
        for path in model_files():
            label = normalize(display_name(path).replace("×","x").replace("_"," "))
            if all(not term or re.search(r"\b"+normalize(term)+r"\b", label) for term in terms):
                files.append(path)
        self.target = " ".join(t for t in terms if t)
        if not files:
            self.missing = self.target
            return Reply(f"No matching detector for {self.target} in this library. Do you have a "
                         ".flake.json or .h5 file elsewhere? Say yes to browse or no to train one.")
        if not self.objective:
            sizes = sorted({m[1] for path in files for m in re.finditer(r"(\d+)\s*[x×]", display_name(path))}, key=int)
            if sizes:
                return Reply("Which objective? I found " + " or ".join(n+"×" for n in sizes) + ".")
        self.missing = ""
        for path in files:
            starter = path.name.removesuffix(".flake.json")
            if starter in STARTERS and path.parent.name == "starters":
                self.reset()
                return Reply(f"{STARTERS[starter]} is available. Test it on a known flake and a blank field.", starter)
        self.reset()
        return Reply("I found a possible local match. Verify its objective and training before loading it.", "load")
