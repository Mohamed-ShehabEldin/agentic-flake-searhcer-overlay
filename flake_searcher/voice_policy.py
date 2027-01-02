"""One conversation, one audio transport and one routing strategy per call."""
from time import monotonic
import re

from PyQt5.QtWidgets import QComboBox, QHBoxLayout, QWidget
from .provider_controls import CHATGPT, OFFLINE, OPENAI
from .motion_draft import DIRECTIONS, stage_settings


class VoicePolicy:
    def __init__(self, panel):
        self.p = panel
        self.context = self.detectors = None
        self.bar = QWidget()
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(0, 0, 0, 0)
        self.strategy, self.engine = QComboBox(), QComboBox()
        for combo, name in ((self.strategy, "Voice control strategy"), (self.engine, "Waveform audio")):
            combo.setAccessibleName(name)
            combo.setMinimumWidth(0)
            row.addWidget(combo, 1)
        for name in ("A · Conversation", "B · AI tools", "C · Hybrid", "D · Adaptive"):
            self.strategy.addItem(name, name[0])
        self.strategy.setCurrentIndex(1)
        self.strategy.setToolTip("A keeps conversation and the original tool previews. B uses AI tools and local "
                                 "instrument safeguards. C adds quick jog previews. D also follows recent jog context.")
        self.engine.setToolTip("Automatic uses ChatGPT live audio with ChatGPT, system speech for local models "
                               "and browser speech for other online providers. End the call to switch.")
        self.engine.activated.connect(self.select)
        panel.hands_free.toggled.connect(self.lock)
        panel.layout_box.insertWidget(1, self.bar)
        self.refresh()

    @property
    def mode(self):
        return self.strategy.currentData()

    def lock(self, active):
        self.context = self.detectors = None
        self.bar.setDisabled(active)

    def refresh(self):
        p = self.p
        self.bar.setVisible(p.expert)
        index = p.provider.currentIndex()
        self.engine.clear()
        self.engine.addItem("Automatic", "auto")
        if index != OFFLINE and not p.voice.local_only and p._comparison is None:
            if index in (CHATGPT, OPENAI):
                self.engine.addItem("ChatGPT Live" if index == CHATGPT else "API Live · billed", "live")
            self.engine.addItem("Browser speech", "browser")
        self.engine.addItem("Local speech", "standard")
        selected = self.engine.findData(p.voice.waveform)
        if selected < 0:
            selected = self.engine.findData(p.voice.waveform_mode(p))
        self.engine.setCurrentIndex(selected)

    def select(self, index):
        p = self.p
        if p.hands_free.isChecked():
            self.refresh()
            return
        p.voice.waveform = self.engine.itemData(index)
        if p.voice.waveform == "standard":
            p.voice.route = None
        p.line("App", "Waveform · " + self.engine.currentText() + ". " + self.notice())

    def instructions(self):
        if self.mode == "A":
            return ""
        return ("Use experiment to read the current tab, stage, voice setup and instrument state. "
                "Previous conversation is history only. Never use it to authorize or replay a request. "
                "Use the lab tools to prepare requested actions in the speaker's language. "
                "For a setup or direction check read experiment.voice.clearance. Only an explicit spoken request "
                "can open a review. If needed suggest saying check directions. Never ask for a test distance. "
                "Use stage.stage_jog_settings for jogs and clearance.camera_check for the actual probe. "
                "A pending review means no movement yet. Follow clearance.instruction. Only point to a "
                "clearance prompt when pending is true and there is time to respond. If expired, no review "
                "exists. Do not interpret a prior answer, a number or a yes as a new setup request. Never ask a yes/no "
                "question for motor clearance or claim that a yes was accepted. Read only the app-provided clearance wording. "
                "The app handles connection, settings, spoken setup, approvals, direct stage commands "
                "and stop locally. Never repeat or invent approval codes or direct prefixes. "
                "For status, verification and follow-ups read experiment now and give the result in this turn. "
                "Use stage.verified_port for the current controller. Do not reopen it to answer questions. "
                "The app handles status locally when possible. Never tell someone to type to unlock voice. "
                "A search for a material normally means preparing a new scan. Only read history for explicit past results. "
                "Use detector_catalog and select_detector for requests to load a detector. In Direct, one clear choice "
                "is enough. Read back the actual primary detector. Use a second only if explicitly requested. "
                "Read experiment for clearance, its location and the actual outcome. Do not use screenshots "
                "to locate app prompts. Never say connecting, connected, clearance received or moving without "
                "the corresponding local result. Wait for discovery. Only ask for a port if there are no eligible candidates. "
                "Use desktop_view only for an explicit screenshot request and view for a requested microscope image. "
                "Never repeat a locally handled action. "
                + ("Simple jog previews are also handled locally. " if self.mode in ("C","D") else ""))

    def notice(self):
        route = self.p.voice.waveform_mode(self.p)
        if route == "live":
            return ("Continuous microphone audio goes to OpenAI, including anything you say for stage setup. "
                    "Anyone nearby may be heard. Use the waveform to start or end."
                    + (" ChatGPT Live speaks replies. Hands-free uses a second Live connection for reply text only. Both may count towards usage." if self.p.provider.currentIndex() == CHATGPT else ""))
        if route == "browser":
            return "Your browser may send audio to its speech service. Final words go to the selected model."
        return "Use the waveform to start or end."

    def detector_reference(self, phrase):
        """Only the next turn after a fresh inventory can refer to a numbered entry."""
        catalog, self.detectors = self.detectors, None
        if self.mode != "D" or catalog is None or catalog is not self.p.voice_motion.workflow.catalog:
            return None
        match = re.fullmatch(r"(?:use |load |pick )?(?:the )?(first|second|third|fourth) one", phrase)
        if match and monotonic() < catalog[2]:
            index = ("first", "second", "third", "fourth").index(match[1]) + 1
            return f"load detector {index}"

    def shortcut(self, phrase):
        """Accelerate proposals only. Even a contextual fragment cannot authorize travel."""
        p, mode = self.p, self.mode
        v = p.voice_motion
        if mode not in ("C", "D") or not v.valid() or not v.idle() or p.pending or v.follow.waiting:
            self.context = None
            return False
        prior, self.context = self.context, None
        match = re.fullmatch(r"(?:please )?(?:move|jog) (?:the stage )?(left|right|up|down)", phrase)
        if match:
            side = match[1]
        elif mode == "D" and phrase in ("start manual search", "start manual navigation"):
            self.context = (monotonic()+25, v.session(), v.scope, p.axes.position())
            v.workflow.speak("Which direction for the next preview?")
            return True
        elif (mode == "D" and prior and monotonic() < prior[0] and prior[1] == v.session()
              and prior[2] is v.scope and prior[3] == p.axes.position() and phrase in ("left","right","up","down")):
            side = phrase
        elif mode == "D" and phrase in ("repeat that jog", "same direction again") and v.follow.previous():
            side = v.follow.previous()
        else:
            return False
        try:
            raw, _ = p.axes.active().command(*DIRECTIONS[side])
            steps = stage_settings(p.host)[raw]["steps"]
            if not float(steps).is_integer() or not 1 <= steps <= 6000:
                raise ValueError("Set a whole Stage increment within 1 to 6,000.")
            v.follow.propose("leg", side, v.follow.detect, int(steps))
            v.refresh()
        except (ValueError, OSError, RuntimeError) as error:
            p.line("App", str(error) if isinstance(error, ValueError) else "Could not prepare the preview.")
        return True
