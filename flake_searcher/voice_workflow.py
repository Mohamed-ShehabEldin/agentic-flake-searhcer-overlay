"""Local, non-motion actions from final speech, independent of stage access."""
from dataclasses import dataclass
import re
from time import monotonic

from .library import bundled_detectors, STARTERS, starter_path, public_label
from .scan_memory import candidate_reading, normalize, number_of
from .scan_alerts import alert_request
from .voice_detectors import inventory, matches, personal, stamp, goal, selection_request


@dataclass(frozen=True)
class Choice:
    source: object
    view: tuple
    expires: float
    label: str
    slot: str
    path: object
    file_id: tuple | None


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
        self.choice = self.catalog = self.request = self.goal = None

    def begin(self, words):
        """Bind a reversible Find change to this call, user turn and unchanged setup."""
        self.request = None
        if not self.voice.source() or self.p.policy.mode == "A":
            return
        phrase = normalize(words.replace("’", "'"))
        if self.goal and (self.goal[0] is not self.voice.source() or monotonic() >= self.goal[1]):
            self.goal = None
        filters, choosing = goal(phrase, self.goal[2] if self.goal else {})
        self.goal = (self.voice.source(), monotonic()+90, filters, choosing) if filters else None
        if not choosing and not selection_request(phrase):
            return
        self.request = (self.voice.source(), self.p.view_key(), monotonic()+60)

    def direct_request(self):
        r = self.request
        return bool(r and self.voice.level.currentIndex() and r[0] is self.voice.source()
                    and monotonic() < r[2] and r[1] == self.p.view_key() and self.available())

    def candidates(self):
        if not self.goal or self.goal[0] is not self.voice.source() or monotonic() >= self.goal[1]:
            return {}
        return matches(" ".join(self.goal[2].values()))

    def current_choice(self):
        c = self.choice
        if (c and self.available() and self.voice.source() is c.source and c.view == self.p.view_key()
                and monotonic() < c.expires and inventory().get(c.label) == c.path
                and stamp(c.path) == c.file_id):
            return c

    def reading(self):
        c = self.current_choice()
        return (dict(position="primary" if c.slot == "A" else "optional second",
                     detector=public_label(c.path) if c.path else "remove second") if c else None)

    def detector_status(self):
        pipe = self.p.host.A_Eye_Tab.pipeline
        primary = public_label(pipe.active_path) if pipe.active_path else "empty"
        second = ("Second detector: " + public_label(pipe.second_path)
                  if pipe.second_path else "No second detector")
        return f"Primary detector: {primary}. {second}."

    def search_question(self):
        """Ask only for missing attributes from the actual catalogue."""
        from .voice_detectors import terms
        from .material_words import MATERIALS
        filters = self.goal[2]
        material = MATERIALS.get(filters.get(0))
        labels = [label for label in self.candidates() if not label.startswith("Library · ")]
        options = [terms(label) for label in labels]
        if not options:
            return "No matching bundled detector. Say list detectors to check other choices."
        missing = []
        for names in (("thin", "monolayer", "gate"), ("5x", "100x")):
            values = [key.replace("x", "×") for key in names if any(key in row for row in options)]
            if len(values) > 1:
                missing.append(" or ".join(values))
        if len(options) > 1 and 2 not in filters and 3 not in filters:
            missing.append("which method, such as Contours CNN" if any(
                {"cnn", "contours"} <= row for row in options) else "which method")
        if missing:
            return f"For {material}, " + ", ".join(missing) + "?"
        return f"I found {labels[0]}. To select it, say load {labels[0]}."

    def speak(self, message):
        p = self.p
        b = p.native.browser_voice
        if b and b.direct and b.managed:
            # A connection or detector operation may already have provided a
            # shorter, public receipt. Never read back the local challenge.
            if b.local_turn and not b.receipt_sent and message != self.voice.notice.text():
                p.native.speak_status(message)
        elif p.native.browser_speech:
            if not p.native.busy and b and b.page and not b.closed:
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

    def propose(self, slot, label, *, library=False):
        if not self.available():
            raise ValueError("Finish current work or cancel the preview before switching detectors.")
        path = (inventory() if library else bundled_detectors()).get(label)
        if slot not in ("A", "B") or (path is None and (slot != "B" or label)):
            raise ValueError("Choose a detector from the bundled list.")
        self.choice = Choice(self.voice.source(), self.p.view_key(), monotonic()+60, label, slot, path, stamp(path))
        name = "Primary detector" if slot == "A" else "Second detector"
        return (f"{name} · {label or 'remove second detector'}. "
                "Say “use that detector” or “cancel”.")

    def select(self):
        c = self.current_choice()
        self.choice = self.request = self.goal = None
        p = self.p
        if not c:
            raise ValueError("Detector review expired or the setup changed.")
        find = p.host.A_Eye_Tab
        find.select_model(c.path, second=c.slot == "B")
        actual = find.pipeline.active_path if c.slot == "A" else find.pipeline.second_path
        if actual != c.path:
            raise ValueError("Detector unchanged. Check the objective and other detector in Find.")
        p.last_check = None
        name = "Primary detector" if c.slot == "A" else "Second detector"
        if c.path:
            p.native.speak_status(f"{name} loaded. {public_label(c.path)}.")
        else:
            p.native.speak_status("Second detector removed.")
        return f"{name} · {c.label or 'removed'}."

    def choices(self, items, slot="A"):
        if not items:
            self.catalog = None
            return "No personal detectors found. Put a .flake.json detector directly in Agentic Flake Searcher’s models folder."
        labels = tuple(sorted(items))
        self.catalog = (self.voice.source(), labels, monotonic()+180, slot,
                        tuple((items[k], stamp(items[k])) for k in labels))
        if self.p.policy.mode == "D":
            self.p.policy.detectors = self.catalog
        self.p.line("Find", "\n".join(f"{i}. {name}" for i,name in enumerate(labels, 1)))
        summary = " ".join(f"{i}. {k}." for i,k in enumerate(labels, 1)) if len(labels) <= 4 else ""
        return f"{len(labels)} detectors. {summary} Say load detector and its number, optionally in slot B."

    def hear(self, words):
        p = self.p
        phrase = normalize(words.replace("×", "x").replace("’", "'"))
        phrase = re.sub(r"^(?:(?:oh|can you|could you|would you|let's|let us|please|now|just) )+", "", phrase)
        phrase = phrase.removesuffix(" please")
        if self.choice and phrase in ("cancel", "cancel that", "no thanks"):
            self.choice = None
            self.speak("Detector change cancelled.")
            return True
        if self.choice and not (phrase.startswith(("what ", "which ", "why ", "how ", "where ", "is ", "are ", "explain "))
                                or words.rstrip().endswith("?") or "what do you mean" in phrase
                                or phrase in ("use that detector", "load that detector", "use that model", "load that model")):
            self.choice = None
        catalog = self.catalog
        try:
            result = self.handle(phrase)
            if result is False and self.voice.valid() and self.voice.idle() and not self.voice.checking:
                result = self.plan(words)
        except (ValueError, OSError, RuntimeError) as exc:
            self.speak(str(exc) if isinstance(exc, ValueError) else "Local check unavailable. Check the view.")
            return True
        if isinstance(result, str):
            b = p.native.browser_voice
            if (b and b.direct and b.managed and b.local_turn
                    and not re.search(r"\b(?:approve|confirm|clearance|prefix|code)\b", phrase)):
                p.line("You", words)
            if (self.catalog and self.catalog is not catalog and self.goal and b and b.direct
                    and b.managed and b.local_turn and p.call_speak.isChecked()):
                p.line("App", result)
                b.queue_menu(self.catalog, result)
            else:
                self.speak(result)
        return bool(result)

    def plan(self, words):
        """Use the ordinary scan editor and return validators, without opening a dialog."""
        from .agent_actions import state_key
        from .quick_scan import scan_request
        from .scan_edits import local_edit
        from .scan_memory import navigation
        p = self.p
        chat = p.scan_chat
        text = " ".join(words.casefold().strip(" .!?").split())
        text = re.sub(r"^(?:(?:please|can you|could you|let's|now) )+", "", text).removesuffix(" please")
        if not p.pending and re.match(r"^(?:smart go|go|return|take me|back) ", text):
            smart = text.startswith("smart go ")
            target = navigation(text.removeprefix("smart "), True)
            if target and target.action in ("origin", "visit"):
                p.request_key = state_key(p.host)
                p.receive(target, private=True, smart=smart and target.action=="visit")
                self.voice.refresh()
                return True
        if p.pending and p.pending[0] != "scan":
            return False
        if p.pending and text in ("cancel plan", "cancel scan", "cancel"):
            p.dismiss()
            chat.clear()
            return "Scan draft cancelled."
        command = scan_request(text)
        if command is None and not p.pending:
            return False
        if command is None and text in ("faster","slower"):
            return False
        edit = text if command is None else command
        edit = re.sub(r"^(smart|regular) (?:for )?(.+)$", r"\1 and \2", edit)
        edit = re.sub(r"\ball chips\b", "multiple chips", edit)
        edit = re.sub(r"(\d+) percent", r"\1%", edit)
        draft = chat.draft if p.pending and chat.public_state() else chat.fresh()
        draft = local_edit(draft, edit) if edit else draft
        if not draft:
            return False
        if draft.smart and self.voice.rgb is None:
            return "Say sample bare chip at center or name a bare region, then request the scan."
        if not p.pending:
            chat.clear()
        chat.prepare(updated=draft)
        self.voice.refresh()
        if self.voice.code:
            return self.voice.route.label + ". Check the route, then say approve and the displayed digits or cancel."
        if chat.operation == "load":
            p.dismiss()
            chat.clear()
            return "Say load and a detector name, then request a new scan."
        return self.voice.notice.text() or "Check the scan settings. No travel approved."

    def handle(self, phrase):
        p, scan = self.p, self.p.host.autoscan_tab
        # Recognition may insert an unknown model qualifier into an otherwise
        # complete request. Retain the explicit filters for a correction,
        # but never silently substitute the closest detector.
        if not self.goal and self.direct_request() and not self.voice.spoken.pending:
            match = re.fullmatch(r"(.+\b(?:load|select|choose)\b.+?) (?:use|with) (?:the )?"
                                 r"([a-z]+(?: [a-z]+){0,2}) (cnn|c n n|nn|n n) model", phrase)
            if match and not re.search(r"\b(?:no|not|never|cancel|stop|without|instead|or|and|second|slot|"
                                       r"custom|my|library|personal|different|other|except)\b", match[2]):
                from .voice_detectors import terms
                filters, choosing = goal(match[1] + " " + match[3], {})
                if (choosing and set(filters) == {0, 1, 2, 4} and not matches(match[2])
                        and not terms(match[2]).intersection(terms("thin gate monolayer rgb patch pixel contrast region"))):
                    options = matches(" ".join(filters.values()))
                    if len(options) == 1 and next(iter(options)) in bundled_detectors():
                        self.goal = (self.voice.source(), monotonic()+60, filters, False)
                        self.request = None
                        return "I didn't recognize that model name. " + self.propose("A", next(iter(options)))
        # Resolve a unique choice even when material, magnification and method
        # arrived in different turns. Never start a scan from a search goal.
        if self.goal and self.goal[3] and self.direct_request() and not self.choice:
            options = self.candidates()
            if len(options) == 1:
                label = next(iter(options))
                self.propose("A", label, library=True)
                return self.select()
        if (self.goal and 0 in self.goal[2] and not self.choice
                and re.search(r"\b(?:search for|look for|scan for|find)\b", phrase)
                and not re.search(r"\b(?:load|select|choose|use|apply)\b", phrase)):
            return self.search_question()
        if phrase in ("skip maps", "skip the maps", "skip scan maps", "skip map generation"):
            if not scan.worker:
                return "No scan in progress."
            scan.skip_maps()
            return "Skipping maps. Scan photos will be kept."
        if phrase in ("hands free help", "what can i say", "voice commands"):
            return ("Try mute replies, list detectors, load thin hBN at 5x, connect stage, "
                    "check directions, set up motion, sample bare chip at center, scan status, or where is flake two.")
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
            return self.choices(bundled_detectors() if "bundled" in phrase else inventory())
        if phrase in ("list my models", "list my detectors", "list library models"):
            return self.choices(personal())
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
            numbered = re.fullmatch(r"(?:(?:detector|model) (?:number )?|number )(\w+)", name)
            if numbered and number_of(numbered[1]):
                index = number_of(numbered[1])-1
                if (not self.catalog or self.catalog[0] is not self.voice.source()
                        or monotonic() >= self.catalog[2] or not 0 <= index < len(self.catalog[1])):
                    return "Say list detectors first and use a number from that list."
                label = self.catalog[1][index]
                slot = slot if match[2] else self.catalog[3]
                path, file_id = self.catalog[4][index]
                if inventory().get(label) != path or stamp(path) != file_id:
                    self.catalog = None
                    return "That file changed. Ask for a fresh detector list."
            else:
                options = matches(name)
                label = detector(name.removesuffix(" detector"))
                if len(options) > 1 and (not label or any(k.startswith("Library · ") for k in options)):
                    return self.choices(options, slot)
                if not label and len(options) == 1:
                    label = next(iter(options))
                if not label and re.search(r"\b(?:model|detector|cnn|hbn|graphene)\b", name):
                    return "No matching detector. Try another name, objective or method, or say list detectors."
            if label:
                self.catalog = None
                prompt = self.propose(slot, label, library=True)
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
