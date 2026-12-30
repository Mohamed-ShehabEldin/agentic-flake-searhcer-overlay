"""Local, non-motion actions from final speech, independent of stage access."""
from dataclasses import dataclass
import re
from time import monotonic

from .library import bundled_detectors, STARTERS, starter_path, public_label
from .scan_memory import candidate_reading, normalize, number_of
from .scan_alerts import alert_request


@dataclass(frozen=True)
class Choice:
    source: object
    view: tuple
    expires: float
    label: str
    slot: str
    path: object


def spoken(name):
    text = normalize(name.replace("×", "x"))
    text = re.sub(r"\b(?:at |for |the |a )", "", text)
    text = re.sub(r"\b(?:five|5) (?:x|times)\b", "5x", text)
    return re.sub(r"\b(?:one hundred|100) (?:x|times)\b", "100x", text)


def detector(name):
    catalog = bundled_detectors()
    labels = [(spoken(label), path) for label, path in catalog.items()]
    labels.extend((spoken(label), starter_path(key)) for key, label in STARTERS.items())
    query = spoken(name).replace("boron nitride", "hbn").replace("h b n", "hbn")
    query = re.sub(r"^(thin|monolayer|gate) (graphene|hbn)\b", r"\2 \1", query)
    matches = {path for label, path in labels if label == query}
    if len(matches) != 1:
        return None
    path = matches.pop()
    return next((k for k, v in catalog.items() if v == path), None)


class Workflow:
    def __init__(self, voice):
        self.voice = voice
        self.p = voice.p
        self.reset()

    def reset(self):
        self.choice = self.catalog = None

    def speak(self, message):
        p = self.p
        if p.native.browser_speech:
            if not p.native.busy:
                b = p.native.browser_voice
                b.begin_reply()
                b.reply("done", message)
        else:
            p.announce(message)
            return
        p.line("App", message)

    def available(self):
        p = self.p
        find = p.host.A_Eye_Tab
        return (self.voice.source() and not p.pending and not p.capture_context
                and not p.check_timer.isActive() and not p.instrument_link.moving()
                and not (find.worker and find.worker.isRunning()))

    def propose(self, slot, label):
        if not self.available():
            raise ValueError("Finish current work or cancel the preview before switching detectors.")
        path = bundled_detectors().get(label)
        if slot not in ("A", "B") or (path is None and (slot != "B" or label)):
            raise ValueError("Choose a detector from the bundled list.")
        self.choice = Choice(self.voice.source(), self.p.view_key(), monotonic()+60, label, slot, path)
        return (f"Find {slot} · {label or 'remove detector B'}. "
                "Say “use that detector” or “cancel”.")

    def select(self):
        c, self.choice = self.choice, None
        p = self.p
        if (not c or not self.available() or self.voice.source() is not c.source
                or c.view != p.view_key() or monotonic() >= c.expires
                or bundled_detectors().get(c.label) != c.path):
            raise ValueError("Detector review expired or the setup changed.")
        find = p.host.A_Eye_Tab
        find.select_model(c.path, second=c.slot == "B")
        actual = find.pipeline.active_path if c.slot == "A" else find.pipeline.second_path
        if actual != c.path:
            raise ValueError("Detector unchanged. Check the objective and other detector in Find.")
        p.last_check = None
        return f"Find {c.slot} · {c.label or 'removed'}."

    def hear(self, words):
        p = self.p
        phrase = normalize(words)
        phrase = re.sub(r"^(?:(?:can you|could you|would you|please|now|just) )+", "", phrase)
        phrase = phrase.removesuffix(" please")
        if self.choice and phrase in ("cancel", "cancel that", "no thanks"):
            self.choice = None
            self.speak("Detector change cancelled.")
            return True
        if phrase not in ("use that detector", "load that detector", "use that model", "load that model"):
            self.choice = None
        try:
            result = self.handle(phrase)
        except (ValueError, OSError, RuntimeError) as exc:
            self.speak(str(exc) if isinstance(exc, ValueError) else "Local check unavailable. Check the view.")
            return True
        if isinstance(result, str):
            self.speak(result)
        return bool(result)

    def handle(self, phrase):
        p, scan = self.p, self.p.host.autoscan_tab
        if phrase in ("skip maps", "skip the maps", "skip scan maps", "skip map generation"):
            if not scan.worker:
                return "No scan in progress."
            scan.skip_maps()
            return "Skipping maps. Scan photos will be kept."
        if phrase in ("hands free help", "what can i say", "voice commands"):
            return ("Try list detectors, load thin hBN at 5x, check this view, check focus, "
                    "show scan plan, scan status, or where is flake two. Motion has separate setup.")
        if phrase in ("scroll up", "scroll down", "top of chat", "bottom of chat"):
            bar = p.log.verticalScrollBar()
            bar.setValue({"scroll up": bar.value()-bar.pageStep(), "scroll down": bar.value()+bar.pageStep(),
                          "top of chat": bar.minimum(), "bottom of chat": bar.maximum()}[phrase])
            return True
        if phrase in ("scan status", "scan progress", "how is the scan going", "how many flakes so far",
                      "how many flakes did you find", "read scan results", "show scan results"):
            counts = scan.scan_counts
            if not counts:
                return "No scan in this session."
            if phrase == "show scan results":
                p.report_scan("status")
            result = f"{counts.get('state') or 'Scan'}. {counts.get('positions', 0)} fields checked."
            if not counts.get("detectors"):
                return result + " Photos only."
            return result + f" {counts.get('candidate_regions',0)} candidate regions in {counts.get('candidate_frames',0)} fields."
        match = re.fullmatch(r"(?:where is|where was|read the position of) (?:the )?(?:flake|candidate) (?:number )?(\w+)", phrase)
        if match:
            n = number_of(match[1])
            if n:
                x, y = candidate_reading(scan, n)["field_xy_steps"]
                return f"Candidate {n} field at X {x}, Y {y} controller steps."
        if phrase in ("read last check", "read the last check", "what did you find here"):
            if not p.last_check or p.last_check[0] != p.view_key():
                return "No current result. Say check this view."
            summary = p.last_check[1]
            return f"Last check found {summary['regions']} candidate regions and {summary['points']} matching points."
        if phrase in ("which detector is active", "active detectors", "what detectors are loaded"):
            pipe = p.host.A_Eye_Tab.pipeline
            return ". ".join(f"Find {slot} · {public_label(path) if path else 'empty'}"
                             for slot, path in (("A", pipe.active_path), ("B", pipe.second_path)))
        if phrase in ("list detectors", "show detectors", "list bundled detectors", "show detector list"):
            labels = tuple(sorted(bundled_detectors()))
            self.catalog = self.voice.source(), labels, monotonic()+180
            p.line("Find", "\n".join(f"{i}. {name}" for i,name in enumerate(labels, 1)))
            return f"{len(labels)} bundled detectors. Say load detector and its number, optionally in slot B."
        if phrase in ("load that detector", "use that detector", "use that model", "load that model"):
            if self.choice:
                return self.select()
            if not p.pending or p.pending[0] not in STARTERS:
                return "No current detector review."
            if p.pending[2] <= monotonic():
                p.dismiss()
                return "That detector preview expired."
            p.accept()
            return True
        match = re.fullmatch(r"(?:load|select|use|switch to) (?:the )?(.+?)(?: in (?:slot )?([ab]))?", phrase)
        if match:
            name, slot = match[1], (match[2] or "a").upper()
            numbered = re.fullmatch(r"detector (?:number )?(\w+)", name)
            if numbered and number_of(numbered[1]):
                index = number_of(numbered[1])-1
                if (not self.catalog or self.catalog[0] is not self.voice.source()
                        or monotonic() >= self.catalog[2] or not 0 <= index < len(self.catalog[1])):
                    return "Say list detectors first and use a number from that list."
                label = self.catalog[1][index]
            else:
                label = detector(name.removesuffix(" detector"))
            if label:
                prompt = self.propose(slot, label)
                return self.select() if self.voice.level.currentIndex() else prompt
        if phrase in ("remove detector b", "clear detector b"):
            prompt = self.propose("B", "")
            return self.select() if self.voice.level.currentIndex() else prompt
        if phrase in ("check view", "check the view", "check this view", "check the current view",
                      "find flakes here", "run find", "check focus", "check the focus"):
            if not self.available():
                return "Finish current work or cancel the preview before checking."
            if "focus" in phrase:
                return p.travel.check_focus()
            result = p.capture(False)
            if p.capture_context:
                p.line("App", result)
                return True
            return result
        if phrase in ("show scan folders", "show folders", "show scan folder"):
            p.show_folders()
            return True
        if alert_request(phrase):
            return p.handle_alert(phrase)
        if p.scan_chat.draft and p.pending and p.pending[0] == "scan":
            edit = {"show scan plan":"show plan", "undo last scan edit":"undo", "redo last scan edit":"redo",
                    "preview trial":"try a trial", "preview two by two":"try a trial",
                    "show full plan":"use full plan"}.get(phrase, phrase)
            if edit in ("save previews", "save hits and previews", "save all frames", "save hits only",
                        "undo","redo","show plan","try a trial","use full plan","try two by two"):
                return p.scan_chat.handle(edit)
        return False
