"""A conversation is a client of the existing controls. No provider runs in ScanWorker."""
from collections import deque
from html import escape
import sys
from time import monotonic

import cv2
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QImage, QPixmap, QTextCursor
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit,
                             QMenu, QMessageBox, QPushButton, QTextBrowser, QVBoxLayout, QWidget)

from .a_eye_tab import InferenceWorker
from .agent import STARTERS, Guide, Reply, describe, local_motion, prompt
from .agent_actions import LABELS, apply_action, snapshot, state_key
from .agent_transport import Transport
from .agent_voice import Voice
from .travel_controls import Supervisor
from .lab_guide import LabGuide
from .scan_memory import VoiceReturns, normalize, navigation, smart_request, return_target

from .voice_controls import voice_button
from .provider_controls import API, CHATGPT, OFFLINE, OLLAMA, PROVIDERS, ProviderControls


STOP_WORDS = {"stop", "stop scan", "stop scanning", "stop the scan", "stop moving", "stop now",
              "please stop", "stop please", "halt", "stop the motor", "stop motion", "stop the stage"}


class AgentTab(ProviderControls, QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.guide = Guide()
        self.lab = LabGuide()
        self.training_answer = None
        self.returns = VoiceReturns()
        self.last_visit = None
        self.training_summary = None
        self.transport = Transport(self)
        self.voice = Voice(self)
        self.history = deque(maxlen=12)
        self.pending = self.request_key = None
        self.image_request = False
        self.travel = Supervisor(self)
        self.last_scan = None
        self.last_check = None
        self.next_listen = 0
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(8, 8, 8, 8)
        self.layout_box.setSpacing(6)
        self.provider = QComboBox()
        self.provider.addItems(PROVIDERS)
        self.provider.setMinimumWidth(40)
        self.provider.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.provider.setAccessibleName("Assistant provider")
        self.account = QPushButton()
        self.account.clicked.connect(self.account_action)
        self.clear = QPushButton("Clear")
        self.clear.clicked.connect(self.clear_chat)
        self.row(self.provider, self.account, self.clear)
        self.offline_btn = QPushButton("Offline models…")
        self.offline_btn.setToolTip("Set up a local chat model with Ollama")
        self.offline_btn.clicked.connect(self.downloads)
        self.layout_box.addWidget(self.offline_btn)
        self.model = QComboBox()
        self.model.setAccessibleName("Assistant model")
        self.model.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.model.setMinimumWidth(40)
        self.effort = QComboBox()
        self.effort.setToolTip("Reasoning effort where supported. Auto uses the provider default.")
        self.effort.setAccessibleName("Reasoning effort")
        self.effort.setFixedWidth(107)
        self.row(self.model, self.effort)
        self.live = QLabel()
        self.live.setWordWrap(True)
        self.live.setStyleSheet("color: #145871; font-weight: 600")
        self.stop = QPushButton("Stop scan")
        self.stop.setProperty("stopAction", True)
        self.stop.clicked.connect(self.stop_scan)
        self.row(self.live, self.stop)
        self.log = QTextBrowser()
        self.log.setMinimumHeight(24)
        self.log.setOpenLinks(False)
        self.log.document().setMaximumBlockCount(350)
        self.log.setStyleSheet("QTextBrowser {background:white; border:1px solid #e0e6ee; border-radius:12px; padding:9px; color:#203442}")
        self.layout_box.addWidget(self.log, 1)
        self.apply = QPushButton()
        self.apply.clicked.connect(self.accept)
        self.apply.setObjectName("agentApply")
        self.layout_box.addWidget(self.apply)
        self.entry = QLineEdit()
        self.entry.setMaxLength(2000)
        self.entry.setPlaceholderText("Ask or dictate…")
        self.entry.setAccessibleName("Message")
        self.entry.returnPressed.connect(self.send)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("agentSend")
        self.send_btn.clicked.connect(self.send)
        self.dictating = False
        self.talk = voice_button(False)
        self.hands_free = voice_button(True)
        self.row(self.entry, self.talk, self.hands_free, self.send_btn)
        self.quick = QPushButton("Actions")
        menu = QMenu(self.quick)
        menu.addAction("Voice returns for this scan…", self.arm_returns)
        menu.addAction("Offline model downloads…", self.downloads)
        if sys.platform == "darwin":
            local = menu.addAction("Require on-device speech")
            local.setCheckable(True)
            local.toggled.connect(self.local_speech)
        menu.addSeparator()
        for title, names in (
            ("Scan", ("scan", "smart_edge", "smart_base", "status", "origin", "slower")),
            ("Stage", ("connect", "left", "right", "up", "down", "repeat", "reverse", "continue")),
            ("Find and focus", ("load", "second", "inspect", "diagnose", "vision", "focus", "autofocus")),
            ("Train", ("colour", "neural", "review")),
        ):
            group = menu.addMenu(title)
            for name in names:
                group.addAction(LABELS.get(name, "Scan status"), lambda checked=False, k=name: self.shortcut(k))
        self.quick.setMenu(menu)
        self.talk.clicked.connect(self.listen)
        self.speak = QCheckBox("Speak replies", self)
        self.speak.toggled.connect(self.toggle_speech)
        self.hands_free.toggled.connect(self.conversation)
        self.row(self.quick, self.speak)
        self.hint = QLabel()
        self.hint.setProperty("secondary", True)
        self.hint.setWordWrap(True)
        self.layout_box.addWidget(self.hint)
        self.voice.status.connect(self.voice_status)
        self.transport.catalog.connect(self.catalog_ready)
        self.model.currentIndexChanged.connect(self.select_efforts)
        self.transport.result.connect(self.receive)
        self.transport.error.connect(self.failure)
        self.transport.models.connect(self.list_models)
        self.transport.connected.connect(self.signed)
        self.voice.failed.connect(self.speech_failed)
        self.voice.transcript.connect(self.heard)
        self.provider.currentIndexChanged.connect(self.switch)
        self.model.activated.connect(self.clear_chat)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.switch()

    def arm_returns(self):
        from .agent_actions import confirm
        scan = self.host.autoscan_tab
        if self.returns.allowed(scan):
            self.returns.clear()
            self.say("Voice returns off.")
            return
        try:
            return_target(scan, 0)
        except ValueError as error:
            self.say(str(error))
            return
        if self.travel.active or self.host.manual_tab.has_active_motion() or scan.has_active_jogging():
            self.say("Wait until the stage is idle.")
            return
        key = state_key(self.host)
        current = (scan.mc().get_x(), scan.mc().get_y(), scan.mc().get_z())
        coords = [current, scan.scan_start, *(r[:3] for r in scan.candidates)]
        xs, ys, zs = zip(*coords)
        msg = (f"Only the latest scan, for 10 minutes. X {min(xs)} to {max(xs)}, "
               f"Y {min(ys)} to {max(ys)}. Each return moves X then Y at 0.1 rev/s. "
               "Verify clearance throughout this rectangle and keep the disconnect accessible. "
               "Anyone audible can say ‘confirm return’. Enable supervised voice returns?")
        if confirm(self, "Enable voice returns?", msg) and key == state_key(self.host):
            self.returns.arm(scan)
            self.say("Voice returns enabled. Ask for a candidate or the scan start, then say confirm return.")

    def local_speech(self, enabled):
        self.hands_free.setChecked(False)
        self.voice.stop()
        self.reset_mic()
        self.voice.local_only = enabled
        self.line("App", "On-device recognition required for this session." if enabled else
                  "Speech may use Apple servers when local recognition is unavailable.")

    def downloads(self):
        from .offline_models import Downloads
        self.cancel()
        dialog = Downloads(self)
        dialog.exec_()
        if self.provider.currentIndex() == OLLAMA:
            self.account_action()

    def row(self, *items):
        row = QHBoxLayout()
        for i, widget in enumerate(items):
            row.addWidget(widget, int(not i))
        self.layout_box.addLayout(row)

    def voice_status(self, message):
        self.hint.setText(message)
        self.hint.setVisible(bool(message) and self.height() > 360)

    def resizeEvent(self, event):
        self.hint.setVisible(bool(self.hint.text()) and self.height() > 360)
        super().resizeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.timer.start(400)

    def hideEvent(self, event):
        self.returns.clear()
        self.travel.stop()
        self.timer.stop()
        self.hands_free.setChecked(False)
        self.voice.stop()
        self.reset_mic()
        super().hideEvent(event)

    def refresh(self):
        self.listen_again()
        scan = self.host.autoscan_tab
        active = self.travel.active is not None
        self.stop.setEnabled(active or scan.worker is not None)
        self.stop.setText("Stop motion" if active else "Stop scan")
        if active:
            return
        stats = scan.scan_counts
        if stats:
            text = f"{stats['state'].capitalize()} · {stats['positions']}/{stats['total']}\n"
            text += (f"{stats['candidate_frames']} flagged" if stats['detectors'] else "No detector")
            text += f" · {stats['errors']} errors"
            if (self.last_scan in ((scan.scan_number, "running"), (scan.scan_number, "stopping"))
                    and not scan.worker):
                self.announce(describe(snapshot(self.host)))
            self.last_scan = (scan.scan_number, stats["state"])
        else:
            text = "Stage ready" if scan._controller_ready() else "Stage offline"
        self.live.setText(text)
        if self.pending and (monotonic() > self.pending[2] or self.pending[1] != state_key(self.host)):
            self.dismiss()

    def clear_chat(self):
        self.cancel()
        self.last_check = None
        self.travel.memory = self.travel.focus = None
        self.returns.clear()
        self.lab.reset()
        self.training_summary = None
        self.last_visit = None
        self.guide.reset()
        self.history.clear()
        self.log.clear()
        self.entry.clear()
        provider = self.provider.currentIndex()
        text = ["Try “List models” or “Smart scan”. For local AI chat, choose Offline models above.",
                "ChatGPT uses Codex. Sign in in your browser. Messages and scan summaries go to OpenAI. "
                "Sign out here and in the browser before leaving a shared PC.",
                "Ollama receives messages and scan summaries on this PC. Choose a local model."][provider] if provider not in API else (
                    "Connect with a session API key. This provider receives messages and a short scan summary. "
                    "API usage is billed separately.")
        self.line("Guide", text + " Images require separate approval. Use Actions for shortcuts.")
        self.reset_mic()

    def reset_mic(self):
        self.dictating = False
        self.talk.setChecked(False)
        self.voice_status("Voice chat on" if self.hands_free.isChecked() else "")

    def line(self, who, text):
        color = "#95531b" if who == "You" else "#096584"
        self.log.append(f'<p><b style="color:{color}">{who}</b><br>{escape(text).replace(chr(10), "<br>")}</p>')
        self.log.moveCursor(QTextCursor.End)
        self.log.ensureCursorVisible()

    def announce(self, message):
        # A completed operation should be audible even if listening already resumed.
        if self.hands_free.isChecked() and self.voice.listener and not self.dictating:
            self.voice.stop()
            self.reset_mic()
        self.say(message)

    def say(self, text, who="App"):
        self.line(who, text)
        self.next_listen = monotonic() + 1
        if not self.travel.active and self.speak.isChecked() and self.isVisible() and not self.voice.listener:
            if not self.voice.speak(text):
                self.speak.setChecked(False)
                self.line("App", "No speech engine available on this PC.")

    def toggle_speech(self, enabled):
        if enabled:
            self.say("Spoken replies on.")
        else:
            self.hands_free.setChecked(False)
            if self.voice.engine:
                self.voice.engine.stop()

    def conversation(self, active):
        if not active:
            self.voice.stop()
            self.reset_mic()
            self.talk.setEnabled(self.transport.job is None)
            return
        if not self.can_talk():
            self.hands_free.setChecked(False)
            return
        if self.voice.listener:
            self.voice.stop()
        self.reset_mic()
        self.talk.setEnabled(False)
        self.speak.setChecked(True)
        if self.speak.isChecked():
            self.say("Hands-free on. Wait for Listening. Say stop listening to finish.")

    def can_talk(self):
        if self.provider.currentIndex() == CHATGPT and not self.transport.signed_in:
            self.line("App", "Sign in before talking.")
            return False
        if self.provider.currentIndex() in API and not (self.api_key and self.model.currentText()):
            self.line("App", "Connect and select an API model first.")
            return False
        if self.provider.currentIndex() == OLLAMA and not self.model.currentText():
            self.line("App", "Choose a model first.")
            return False
        return True

    def listen_again(self):
        if not self.hands_free.isChecked() or not self.isVisible() or self.voice.listener:
            return
        if self.transport.job and not (self.host.autoscan_tab.worker or self.travel.active):
            return
        if self.entry.text() or self.host.isMinimized():
            return
        if self.voice.engine and self.voice.engine.state() != self.voice.engine.Ready:
            self.next_listen = monotonic() + 0.6
            if self.voice.engine.state() == self.voice.engine.BackendError:
                self.speech_failed()
            return
        if monotonic() >= self.next_listen:
            self.voice.listen()

    def speech_failed(self):
        self.hands_free.setChecked(False)
        self.reset_mic()
        self.line("App", self.voice.last_error or "Check your microphone, speech language and system voice settings.")

    def listen(self):
        if self.voice.listener:
            self.voice.stop()
            self.reset_mic()
            return
        self.dictating = True
        self.voice.listen()

    def heard(self, text):
        draft = self.dictating
        self.reset_mic()
        if draft:
            if text:
                self.entry.insert(text)
                self.entry.setFocus()
            else:
                self.line("App", "No speech heard. Try the mic again.")
            return
        if not text:
            if not self.hands_free.isChecked():
                self.line("App", "I missed that. Check microphone and speech language, or use system dictation.")
            return
        phrase = text.casefold().strip(" .!?")
        if normalize(text) in STOP_WORDS or normalize(text) in self.lab.stops:
            self.stop_scan()
            self.dismiss()
            if self.transport.job:
                self.transport.cancel()
                self.image_request = False
                self.busy(False)
            return
        if phrase in ("stop listening", "end conversation", "end chat", "mute"):
            self.hands_free.setChecked(False)
            self.say("Listening off.")
            return
        if normalize(text) == "confirm return" and self.hands_free.isChecked():
            if (self.pending and self.pending[0] in ("origin", "visit")
                    and self.returns.allowed(self.host.autoscan_tab)):
                self.accept(spoken=True)
            else:
                self.say("No armed return. Use Actions to enable voice returns for this scan.")
            return
        if phrase in ("load that model", "use that model") and self.pending:
            if self.pending[0] in STARTERS:
                self.accept()
                return
        if phrase in ("cancel", "cancel that"):
            self.dismiss()
            self.say("Cancelled.")
            return
        if self.transport.job:
            self.voice_status("Waiting for reply · Listening for stop only")
            return
        if self.entry.text():
            self.line("App", "Voice input skipped to keep your draft.")
            return
        self.entry.setText(text)
        self.send()

    def busy(self, value):
        self.send_btn.setText("Cancel" if value else "Send")
        for widget in (self.account, self.quick, self.talk, self.model, self.effort):
            widget.setEnabled(not value)
        self.talk.setEnabled(not value and not self.hands_free.isChecked())
        if value:
            self.voice_status("Waiting…")
        elif not self.voice.listener:
            self.reset_mic()
        self.entry.setPlaceholderText("Waiting…" if value else "Ask or dictate…")

    def cancel(self):
        self.hands_free.setChecked(False)
        self.transport.cancel()
        self.voice.stop()
        self.reset_mic()
        self.busy(False)
        self.dismiss()
        self.image_request = False

    def failure(self, message):
        self.busy(False)
        if self.training_answer:
            done, self.training_answer = self.training_answer, None
            done(message)
        self.image_request = False
        self.dismiss()
        self.line("App", message)

    def dismiss(self):
        self.pending = None
        self.apply.hide()

    def stop_scan(self):
        # Dispatch stop locally before dealing with any in-flight request.
        if self.travel.active:
            self.travel.stop()
            self.dismiss()
            self.line("App", "Stop requested. An in-flight motor command can still finish.")
            return
        if not self.host.autoscan_tab.worker:
            self.line("App", "There is no active scan.")
            return
        self.host.autoscan_tab.stop_scan()
        self.dismiss()
        self.line("App", "Stop requested. An in-flight motor command can still finish.")
        self.refresh()

    def shortcut(self, action):
        self.request_key = state_key(self.host)
        self.receive(Reply(LABELS.get(action, "Status"), action))

    def send(self):
        text = self.entry.text().strip()
        if self.voice.listener:
            self.voice.stop()
            self.reset_mic()
        if normalize(text) in STOP_WORDS or normalize(text) in self.lab.stops:
            self.entry.clear()
            self.stop_scan()
            self.cancel()
            return
        if self.transport.job:
            self.cancel()
            self.line("App", "Cancelled.")
            return
        if not text:
            return
        self.dismiss()
        self.entry.clear()
        self.line("You", text)
        self.request_key = state_key(self.host)
        data = snapshot(self.host)
        shortcut = self.lab.alias(text)
        if shortcut:
            self.say(shortcut.text)
            return
        phrase = normalize(text)
        if phrase in ("diagnostics", "what went wrong", "debug status", "check the system"):
            self.say(self.diagnostics(data))
            return
        self.history.append({"user": text})
        if phrase in ("next", "next one", "next candidate", "next flake", "previous", "previous one", "previous flake", "previous candidate"):
            if not self.last_visit or self.last_visit[0] != self.request_key:
                self.say("Which candidate number should I start with?")
                return
            n = self.last_visit[1] + (1 if phrase.startswith("next") else -1)
            if n < 1:
                self.say("That was the first candidate.")
            else:
                self.receive(Reply("Review the next field.", "visit", number=n))
            return
        local = ("status", "scan status", "how many", "slow down", "slower")
        motion = local_motion(text)
        command = navigation(text, bool(data["scan"]) and not self.lab.material) or smart_request(text)
        if command:
            self.receive(command)
            return
        if not motion:
            match = self.lab.models(text)
            if match:
                self.receive(match, private=True)
                return
        if self.travel.active and motion and motion.action == "slower":
            self.say(self.travel.active.slow_down())
        elif motion and motion.action == "focus" and self.hands_free.isChecked():
            self.say(apply_action(self, "focus", self.request_key))
        elif motion:
            self.receive(motion)
        elif self.provider.currentIndex() == OFFLINE or text.lower().strip(".!?") in local:
            self.receive(self.guide.respond(text, data))
        else:
            self.ask()

    def diagnostics(self, data):
        scan = data["scan"]
        details = [describe(data), "Detectors: " + (", ".join(data["models"]) or "none") + "."]
        if "motor_steps" in data:
            details.append("Stage steps " + ", ".join(map(str, data["motor_steps"])) + ".")
        else:
            details.append("Verify USB, port and firmware before moving.")
        if scan and scan["errors"]:
            details.append("Check capture permissions and the detector with a saved photo.")
        if self.last_check and self.last_check[0] == state_key(self.host):
            result = self.last_check[1]
            details.append(f"Last test: {result['points']} matching points at {result['spacing_px']} px. "
                           "Say missed flake to compare finer sampling.")
        if self.training_summary:
            from .training_guide import advice
            details.append(advice(self.training_summary))
        return " ".join(details)

    def ask(self, image=None):
        self.image_request = image is not None
        data = snapshot(self.host)
        if self.last_check and self.last_check[0] == state_key(self.host):
            data["local_detector_test"] = self.last_check[1]
        query = prompt(self.history, data)
        self.busy(True)
        if self.provider.currentIndex() == CHATGPT and self.transport.signed_in:
            self.transport.codex("exec", query, image, (self.model.currentData() or {}).get("id", ""),
                                 self.effort.currentData() or "")
        elif self.provider.currentIndex() in API and self.api_key and self.model.currentText():
            self.transport.cloud(API[self.provider.currentIndex()], self.api_key, self.model.currentText(),
                                 self.effort.currentData() or "", query, image)
        elif self.provider.currentIndex() == OLLAMA and self.model.currentText():
            self.transport.ollama(self.model.currentText(), query, image)
        else:
            self.failure("Sign in or choose a local model first.")

    def receive(self, reply, private=False):
        self.busy(False)
        if self.training_answer:
            done, self.training_answer = self.training_answer, None
            self.history.append({"assistant": reply.text})
            done(reply.text)
            return
        self.dismiss()
        action = "none" if self.image_request else reply.action
        self.image_request = False
        text = describe(snapshot(self.host)) if action == "status" else reply.text
        if action in ("repeat", "continue", "reverse"):
            last, moves = self.travel.last(self.request_key)
            if action == "repeat" and last == "slower":
                action, text = "slower", "Reduce scan speeds by another 20%?"
            elif not moves:
                action, text = "none", "No recent movement here. Which direction should I move?"
        if self.travel.active and action in LABELS and action != "stop":
            action, text = "none", "Wait for the current movement or say stop."
        if action in ("origin", "visit"):
            try:
                (x, y), (dx, dy) = return_target(self.host.autoscan_tab, reply.number)
                label = f"candidate {reply.number}" if reply.number else "the scan start"
                if dx or dy:
                    text = f"Return to {label} at X {x}, Y {y}?"
                else:
                    text, action = f"Already at {label}.", "none"
                    self.last_visit = (self.request_key, reply.number) if reply.number else None
            except ValueError as error:
                text, action = str(error), "none"
        if not private:
            self.history.append({"assistant": text})
        if self.hands_free.isChecked() and action in LABELS:
            if action in ("visit", "origin") and self.returns.allowed(self.host.autoscan_tab):
                text += " Say confirm return to move."
            elif action in STARTERS:
                text += " " + LABELS[action] + "? Say load that model to accept."
            else:
                text += " Check the proposed action on screen."
        if self.hands_free.isChecked() and self.voice.listener and not self.dictating:
            self.voice.stop()
            self.reset_mic()
        self.say(text, "Guide" if self.provider.currentIndex() == OFFLINE else "Assistant")
        if action not in LABELS:
            return
        if self.request_key != state_key(self.host):
            self.line("App", "The scan or stage changed. Ask again.")
            return
        if self.host.autoscan_tab.worker and action not in ("slower", "stop"):
            self.line("App", "Finish the scan first. The current detector stays fixed.")
            return
        self.pending = (action, self.request_key, monotonic() + 60, reply.points, reply.number)
        self.apply.setText(LABELS[action])
        self.apply.show()

    def accept(self, checked=False, *, spoken=False):
        proposal = self.pending
        self.dismiss()
        if not proposal or proposal[2] < monotonic():
            if spoken:
                self.say("Return expired. Ask again.")
            return
        resume = self.hands_free.isChecked()
        if proposal[0] not in STARTERS:
            self.hands_free.setChecked(False)
            self.voice.stop()
            self.reset_mic()
        try:
            result = apply_action(self, *proposal[:2], proposal[3], proposal[4], spoken)
        except Exception:
            result = "Action failed. Check the app state before trying again."
        if resume and self.isVisible() and (self.travel.active or proposal[0] in ("focus", "slower", "scan", "visit", "origin", "smart_edge", "smart_base", "seek_edge", "seek_base")):
            self.hands_free.blockSignals(True)
            self.hands_free.setChecked(True)
            self.hands_free.blockSignals(False)
            self.talk.setEnabled(False)
            self.reset_mic()
        if result:
            self.say(result)
        if self.travel.active:
            if spoken and self.speak.isChecked():
                self.voice.speak("Moving.")
            self.next_listen = 0
        self.refresh()

    def capture(self, share):
        find = self.host.A_Eye_Tab
        if not share:
            if find.pipeline._model is None:
                return "Choose a model first."
            previous = find.worker
            find.check_current_window()
            if find.worker is previous:
                return "Capture failed. Check screen permissions."
            find.worker.done.connect(self.inspected)
            find.worker.error.connect(self.inspection_failed)
            return "Checking locally…"
        if self.provider.currentIndex() == OFFLINE:
            return "Select a vision-capable model, or choose Check view locally."
        if not self.can_talk():
            return "Connect a provider first."
        if not (self.model.currentData() or {}).get("vision", True):
            return "This chat model accepts text. Use the local detector or choose a vision model."
        rgb = self.host.image_frame_manager.get_screenshot()
        h, w = rgb.shape[:2]
        pix = QPixmap.fromImage(QImage(rgb.data, w, h, rgb.strides[0], QImage.Format_RGB888))
        box = QMessageBox(self)
        box.setWindowTitle("Review image before sharing")
        box.setText("Send this one capture and recent chat to " + self.provider.currentText() + "?")
        box.setIconPixmap(pix.scaled(400, 320, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec_() != QMessageBox.Yes:
            return "Image not shared."
        ok, image = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        if not ok:
            return "Could not encode the image."
        self.history.append({"user": "Inspect this one microscope capture. Describe candidates and uncertainty."})
        self.ask(image.tobytes())

    def recheck(self):
        find = self.host.A_Eye_Tab
        if not self.last_check or self.last_check[0] != state_key(self.host):
            return "Check the current window locally with your model first."
        _, summary, source = self.last_check
        spacing = max(1, summary["spacing_px"] // 2)
        if spacing == summary["spacing_px"]:
            return "Already sampling every pixel. Check contrast and the objective."
        if source.size // (3 * spacing ** 2) > 1500000:
            return "Reduce the capture area to try a finer grid."
        _, batch, radius = find._get_params()
        find.worker = InferenceWorker(find.pipeline, source, spacing, batch, radius)
        find._set_busy(True)
        find.worker.done.connect(find._show_result)
        find.worker.done.connect(self.compared)
        find.worker.error.connect(find._on_inference_error)
        find.worker.error.connect(self.inspection_failed)
        find.worker.start()
        return "Rechecking the same pixels locally…"

    def compared(self, mask, image, stats):
        if not self.last_check:
            return
        summary = self.last_check[1]
        spacing = max(1, summary["spacing_px"] // 2)
        summary["finer_spacing_px"] = spacing
        summary["finer_points"] = int(stats["filtered"])
        message = (f"Same frame. At {summary['spacing_px']} px spacing, {summary['points']} matching points. "
                   f"At {spacing} px, {summary['finer_points']} points. ")
        if not summary["points"] and summary["finer_points"]:
            message += "Finer sampling found candidates. Check the marked region in Find."
        elif not summary["finer_points"]:
            message += "Check objective, illumination and substrate colour, then review this example for training."
        else:
            message += "Point counts depend on grid spacing. Compare locations, not totals."
        self.say(message + " Scan settings unchanged.")

    def inspected(self, mask, image, stats):
        worker = self.sender()
        if worker and hasattr(worker, "ratio"):
            self.last_check = (state_key(self.host),
                               {"spacing_px": worker.ratio, "points": int(stats["filtered"])},
                               worker.image)
        self.say(f"{stats['filtered']} matching sample points. Review the overlay in Find.")
        pix = self.host.A_Eye_Tab._last_pixmap
        if pix and self.isVisible():
            box = QMessageBox(self)
            box.setWindowTitle("Local detector result")
            box.setIconPixmap(pix.scaled(540, 420, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            box.exec_()

    def inspection_failed(self, message):
        self.last_check = None
        self.say("Detector check failed. See Find for details.")

    def shutdown(self):
        self.returns.clear()
        self.travel.stop()
        self.timer.stop()
        self.hands_free.setChecked(False)
        self.voice.stop()
        self.api_key = ""
        self.transport.close()
        self.last_check = None
        self.history.clear()
