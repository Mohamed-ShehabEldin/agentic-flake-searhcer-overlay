"""Session-only detection alerts. Runs on the UI thread, independent of AI providers."""
import re
from time import monotonic

from PyQt5.QtCore import QTimer

from .scan_memory import normalize


MODES = {"alerts_voice": "Voice and chat", "alerts_chat": "Chat only", "alerts_off": "Off"}


def alert_request(message):
    text = normalize(message)
    text = re.sub(r"^(?:can you |could you |please |would you |i want you to )+", "", text)
    text = text.removesuffix(" please")
    if re.fullmatch(r"(?:(?:turn off|disable|stop|mute|cancel|no more) (?:the |my )?"
                    r"(?:(?:voice|spoken|flake|scan|detection) )*(?:notifications|updates|alerts)|"
                    r"(?:flake )?alerts off|stop (?:notifying|alerting|updating) me)", text):
        return "alerts_off"
    if re.search(r"\b(?:don't|dont|never|not|stop|avoid|disable|no)\b", text):
        return None
    if text in ("turn on alerts", "alerts on", "voice and chat", "spoken notifications"):
        return "alerts_voice"
    if text in ("chat only", "just in chat", "just put it in chat", "silent alerts"):
        return "alerts_chat"
    if not (re.match(r"^(?:alert|notify|tell|update|let|keep|ping|inform|warn) me\b", text)
            or re.match(r"^(?:enable |turn on |start )?(?:voice |spoken |chat |audible |flake |scan |detection )+alerts\b", text)
            or re.match(r"^(?:announce|say|speak|read out|call out)\b", text)):
        return None
    if not re.search(r"\b(?:flakes?|detections?|candidates?|matches|hits?|alerts|find one)\b", text):
        return None
    if re.search(r"\b(?:how many|what|where|why|when was|found so far|did you|already)\b", text):
        return None
    if not re.search(r"\b(?:each|every|when|whenever|once|as soon|if you find|alerts|during|new)\b", text):
        return None
    if "chat" in text and not re.search(r"\b(?:voice|aloud|loud|speak|spoken|audible)\b", text):
        return "alerts_chat"
    return "alerts_voice"


class ScanAlerts:
    """Coalesce bursts using the scan's cumulative counters. Never queue every frame."""

    def __init__(self, panel, button):
        self.panel = panel
        self.scan = panel.host.autoscan_tab
        self.button = button
        self.button.clicked.connect(lambda: self.configure("alerts_off"))
        self.timer = QTimer(panel)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.poll)
        self.reset()

    def reset(self):
        self.timer.stop()
        self.mode = self.pending = None
        self.button.hide()
        self.next_update = 0

    def configure(self, mode):
        self.reset()
        if mode == "alerts_off":
            self.panel.line("App", "Flake alerts off. Scan controls are unchanged.")
            return
        scan = self.scan
        running = scan.worker is not None
        if running and not scan.scan_counts.get("detectors"):
            self.panel.line("App", "No detector is active in this scan. Load one before the next scan.")
            return
        self.number = scan.scan_number + int(not running)
        self.reported = scan.scan_counts.get("candidate_regions", 0) if running else 0
        self.mode = mode
        self.show_mode()
        which = "this scan" if running else "the next scan"
        note = f"{MODES[mode]} alerts for {which}. Rapid hits are grouped."
        if not running and self.panel.host.A_Eye_Tab.pipeline._model is None:
            note += " Load a flake detector before starting."
        self.panel.line("App", note)
        if mode == "alerts_voice":
            self.pending = "Voice alerts on."
            self.speak_pending()
        self.timer.start()

    def show_mode(self):
        self.button.setText(f"Flake alerts · {MODES[self.mode]}   ×")
        self.button.setToolTip("Turn off detection alerts without stopping the scan")
        self.button.show()

    def poll(self, finished=False):
        if self.mode and self.number == self.scan.scan_number:
            counts = self.scan.scan_counts
            if not counts.get("detectors"):
                self.panel.line("App", "Flake alerts off. This scan has no detector.")
                self.reset()
                return
            total = counts.get("candidate_regions", 0)
            if total > self.reported and (finished or monotonic() >= self.next_update):
                n = total - self.reported
                self.reported = total
                self.next_update = monotonic() + 4
                unit = "candidate" if n == 1 else "candidates"
                preview = self.scan.latest_match
                label = "column" if counts.get("vertical") else "row"
                where = f"Latest in {label} {preview[0]}, field {preview[1]}." if preview else ""
                self.panel.line("Flake alert", f"{n} new {unit}. {total} total. {where}")
                if preview:
                    self.panel.log.picture(preview[2], "Latest match")
                self.panel.log.folder(self.scan.scan_folder, "Open scan folder")
                if self.mode == "alerts_voice":
                    self.pending = f"{n} new {unit}. {total} total."
            if finished:
                if self.mode == "alerts_voice":
                    unit = "region" if total == 1 else "regions"
                    self.pending = f"Scan ended. {total} candidate {unit}." if total else "Scan ended. No candidates reported."
                    if counts["errors"]:
                        self.pending += " Some frames failed."
                self.mode = None
                self.button.hide()
        self.speak_pending()
        if not self.mode and not self.pending:
            self.timer.stop()

    def speak_pending(self):
        if not self.pending:
            return
        if self.scan.scan_number > self.number:
            self.pending = None
            return
        voice = self.panel.voice
        # Give dictation, stop recognition and the current utterance priority.
        if voice.listener or voice.player or self.panel.dictating:
            return
        engine = voice.engine
        if engine and engine.state() not in (engine.Ready, engine.BackendError):
            return
        text, self.pending = self.pending, None
        if (engine and engine.state() == engine.BackendError) or not voice.speak(text):
            self.panel.line("App", "Speech is unavailable. Alerts will appear in chat.")
            if self.mode:
                self.mode = "alerts_chat"
                self.show_mode()
        else:
            self.panel.next_listen = monotonic() + 1
