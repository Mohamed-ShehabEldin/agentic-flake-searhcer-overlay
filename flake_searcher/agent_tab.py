"""A conversation is a client of the existing controls. No provider runs in ScanWorker."""
from collections import deque
from html import escape
import sys
from time import monotonic

import cv2
from PyQt5.QtCore import Qt, QTimer, QUrl
from PyQt5.QtGui import QDesktopServices, QImage, QPixmap, QTextCursor
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit,
                             QMenu, QMessageBox, QPushButton, QTextBrowser, QVBoxLayout, QWidget)

from .agent import Guide, Reply, describe, prompt
from .agent_actions import LABELS, apply_action, snapshot, state_key
from .agent_transport import Transport, codex_program
from .agent_voice import Voice

OFFLINE, CHATGPT, OLLAMA = range(3)


class AgentTab(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.guide = Guide()
        self.transport = Transport(self)
        self.voice = Voice(self)
        self.history = deque(maxlen=12)
        self.pending = self.request_key = None
        self.image_request = False
        self.jog_error = False
        self.last_scan = None
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(8, 8, 8, 8)
        self.layout_box.setSpacing(6)
        self.provider = QComboBox()
        self.provider.addItems(["Offline guide", "ChatGPT · Codex", "Ollama"])
        self.provider.setAccessibleName("Assistant provider")
        self.account = QPushButton()
        self.account.clicked.connect(self.account_action)
        self.clear = QPushButton("Clear")
        self.clear.clicked.connect(self.clear_chat)
        self.row(self.provider, self.account, self.clear)
        self.model = QComboBox()
        self.model.setAccessibleName("Ollama model")
        self.model.setMinimumWidth(40)
        self.layout_box.addWidget(self.model)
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
        self.log.setStyleSheet("QTextBrowser {background:white; border:1px solid #c8d5dc; padding:5px; color:#203442}")
        self.layout_box.addWidget(self.log, 1)
        self.apply = QPushButton()
        self.apply.clicked.connect(self.accept)
        self.apply.setObjectName("agentApply")
        self.layout_box.addWidget(self.apply)
        self.entry = QLineEdit()
        self.entry.setMaxLength(2000)
        self.entry.setPlaceholderText("Ask about your search…")
        self.entry.setAccessibleName("Message")
        self.entry.returnPressed.connect(self.send)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("agentSend")
        self.send_btn.clicked.connect(self.send)
        self.row(self.entry, self.send_btn)
        self.quick = QPushButton("Actions")
        menu = QMenu(self.quick)
        for name in ("status", "connect", "load", "second", "inspect", "vision", "scan", "slower",
                     "left", "right", "up", "down", "colour", "neural", "review"):
            menu.addAction(LABELS.get(name, "Scan status"), lambda checked=False, k=name: self.shortcut(k))
        self.quick.setMenu(menu)
        self.talk = QPushButton("Talk")
        self.talk.setVisible(sys.platform == "win32")
        self.talk.setToolTip("Speak once. Recognized speech is sent to the selected assistant.")
        self.talk.clicked.connect(self.listen)
        self.speak = QCheckBox("Speak replies")
        self.speak.toggled.connect(self.toggle_speech)
        self.row(self.quick, self.talk, self.speak)
        hint = self.hint = QLabel("Dictate with Win + H" if sys.platform == "win32" else "Use system dictation to type by voice")
        hint.setProperty("secondary", True)
        hint.setWordWrap(True)
        self.layout_box.addWidget(hint)
        self.transport.result.connect(self.receive)
        self.transport.error.connect(self.failure)
        self.transport.models.connect(self.list_models)
        self.transport.connected.connect(self.signed)
        self.voice.transcript.connect(self.heard)
        self.provider.currentIndexChanged.connect(self.switch)
        self.model.activated.connect(self.clear_chat)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.switch()

    def row(self, *items):
        row = QHBoxLayout()
        for i, widget in enumerate(items):
            row.addWidget(widget, int(not i))
        self.layout_box.addLayout(row)

    def resizeEvent(self, event):
        self.hint.setVisible(self.height() > 360)
        super().resizeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.timer.start(400)

    def hideEvent(self, event):
        self.timer.stop()
        self.voice.stop()
        self.talk.setText("Talk")
        super().hideEvent(event)

    def refresh(self):
        scan = self.host.autoscan_tab
        self.stop.setEnabled(scan.worker is not None)
        stats = scan.scan_counts
        if stats:
            text = f"{stats['state'].capitalize()} · {stats['positions']}/{stats['total']}\n"
            text += (f"{stats['candidate_frames']} flagged" if stats['detectors'] else "No detector")
            text += f" · {stats['errors']} errors"
            if self.last_scan == (scan.scan_number, "running") and not scan.worker:
                self.say(describe(snapshot(self.host)))
            self.last_scan = (scan.scan_number, stats["state"])
        else:
            text = "Stage ready" if scan._controller_ready() else "Stage offline"
        self.live.setText(text)
        if self.pending and (monotonic() > self.pending[2] or self.pending[1] != state_key(self.host)):
            self.dismiss()

    def switch(self):
        self.transport.close()
        self.model.clear()
        provider = self.provider.currentIndex()
        self.account.setVisible(provider != OFFLINE)
        self.model.setVisible(provider == OLLAMA)
        self.account.setText("Reload" if provider == OLLAMA else
                             ("Sign in" if codex_program() else "Get CLI"))
        self.clear_chat()
        if provider == OLLAMA:
            self.account_action()

    def clear_chat(self):
        self.cancel()
        self.guide.reset()
        self.history.clear()
        self.log.clear()
        self.entry.clear()
        text = ["Offline commands · No AI service. Try “I want hBN”, then answer the questions.",
                "ChatGPT uses Codex. Sign in in your browser. Messages and scan summaries go to OpenAI. "
                "Sign out here and in the browser before leaving a shared PC.",
                "Ollama receives messages and scan summaries on this PC. Choose a local model."][self.provider.currentIndex()]
        self.line("Guide", text + " Images require separate approval. Use Actions for shortcuts.")

    def line(self, who, text):
        color = "#95531b" if who == "You" else "#096584"
        self.log.append(f'<p><b style="color:{color}">{who}</b><br>{escape(text).replace(chr(10), "<br>")}</p>')
        self.log.moveCursor(QTextCursor.End)
        QTimer.singleShot(0, self.log.ensureCursorVisible)

    def say(self, text, who="App"):
        self.line(who, text)
        if self.speak.isChecked() and self.isVisible() and not self.voice.listener:
            if not self.voice.speak(text):
                self.speak.setChecked(False)
                self.line("App", "No speech engine available on this PC.")

    def toggle_speech(self, enabled):
        if enabled:
            self.say("Spoken replies on.")
        elif self.voice.engine:
            self.voice.engine.stop()

    def listen(self):
        if self.voice.listener:
            self.voice.stop()
            self.talk.setText("Talk")
            return
        if self.provider.currentIndex() == CHATGPT and not self.transport.signed_in:
            self.line("App", "Sign in before talking.")
            return
        self.speak.setChecked(True)
        self.talk.setText("Cancel mic")
        self.voice.listen()

    def heard(self, text):
        self.talk.setText("Talk")
        if not text:
            self.line("App", "I missed that. Check microphone and Windows speech language, or use Win + H.")
            return
        if self.transport.job:
            return
        self.entry.setText(text)
        self.send()

    def busy(self, value):
        self.send_btn.setText("Cancel" if value else "Send")
        for widget in (self.account, self.quick, self.talk, self.model):
            widget.setEnabled(not value)
        self.entry.setPlaceholderText("Waiting for reply…" if value else "Ask about your search…")

    def cancel(self):
        self.transport.cancel()
        self.voice.stop()
        self.talk.setText("Talk")
        self.busy(False)
        self.dismiss()
        self.image_request = False

    def account_action(self):
        if self.provider.currentIndex() == OLLAMA:
            self.busy(True)
            self.transport.ollama()
        elif not codex_program():
            QDesktopServices.openUrl(QUrl("https://developers.openai.com/codex/cli/"))
        else:
            self.clear_chat()
            self.busy(True)
            self.transport.codex("logout" if self.transport.signed_in else "login")

    def signed(self, value):
        self.busy(False)
        self.account.setText("Sign out" if value else "Sign in")
        self.line("App", "Signed in for this session." if value else "App session cleared. Sign out in the browser too.")

    def list_models(self, names):
        self.busy(False)
        self.model.clear()
        self.model.addItems(names)
        if not names:
            self.line("App", "Install a local Ollama chat model and click Reload.")

    def failure(self, message):
        self.busy(False)
        self.image_request = False
        self.dismiss()
        self.line("App", message)

    def dismiss(self):
        self.pending = None
        self.apply.hide()

    def stop_scan(self):
        # Dispatch stop locally before dealing with any in-flight request.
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
            self.talk.setText("Talk")
        if text.lower().strip(".!?") in ("stop", "stop scan", "stop scanning", "stop the scan"):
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
        self.history.append({"user": text})
        if text.lower().strip(".!?") in ("status", "scan status", "how many", "slow down", "slower"):
            self.receive(self.guide.respond(text, data))
        elif self.provider.currentIndex() == OFFLINE:
            self.receive(self.guide.respond(text, data))
        else:
            self.ask()

    def ask(self, image=None):
        self.image_request = image is not None
        query = prompt(self.history, snapshot(self.host))
        self.busy(True)
        if self.provider.currentIndex() == CHATGPT and self.transport.signed_in:
            self.transport.codex("exec", query, image)
        elif self.provider.currentIndex() == OLLAMA and self.model.currentText():
            self.transport.ollama(self.model.currentText(), query, image)
        else:
            self.failure("Sign in or choose a local model first.")

    def receive(self, reply):
        self.busy(False)
        self.dismiss()
        action = "none" if self.image_request else reply.action
        self.image_request = False
        text = describe(snapshot(self.host)) if action == "status" else reply.text
        self.history.append({"assistant": text})
        self.say(text, "Guide" if self.provider.currentIndex() == OFFLINE else "Assistant")
        if action not in LABELS:
            return
        if self.request_key != state_key(self.host):
            self.line("App", "The scan or stage changed. Ask again.")
            return
        self.pending = (action, self.request_key, monotonic() + 60)
        self.apply.setText(LABELS[action])
        self.apply.show()

    def accept(self):
        proposal = self.pending
        self.dismiss()
        if not proposal or proposal[2] < monotonic():
            return
        try:
            result = apply_action(self, *proposal[:2])
        except Exception:
            result = "Action failed. Check the app state before trying again."
        if result:
            self.say(result)
        self.refresh()

    def jog_failed(self, message):
        self.jog_error = True
        self.say("Jog failed. Check Stage and confirm position before moving.")

    def jog_done(self):
        if not self.jog_error:
            self.say("Controller acknowledged the jog.")
        self.jog_error = False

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
            return "Select ChatGPT or a vision-capable Ollama model, or choose Check view locally."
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

    def inspected(self, mask, image, stats):
        self.say(f"{stats['filtered']} matching sample points. Review the overlay in Find.")
        pix = self.host.A_Eye_Tab._last_pixmap
        if pix and self.isVisible():
            box = QMessageBox(self)
            box.setWindowTitle("Local detector result")
            box.setIconPixmap(pix.scaled(540, 420, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            box.exec_()

    def inspection_failed(self, message):
        self.say("Detector check failed. See Find for details.")

    def shutdown(self):
        self.voice.stop()
        self.transport.close()
