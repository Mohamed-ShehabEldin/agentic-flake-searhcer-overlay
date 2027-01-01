"""A conversation is a client of the existing controls. No provider runs in ScanWorker."""
from collections import deque
from html import escape
from pathlib import Path
import sys
import re
from time import monotonic

import cv2
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QImage, QPixmap, QTextCursor
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit,
                             QMenu, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .a_eye_tab import InferenceWorker
from .chat_results import ResultChat, candidate_count, field_summary
from .field_dialogue import field_request, row_summary, extra_summary
from .library import library_root
from .paths import PROJECT_ROOT
from .agent import CHECK_JOGS, STARTERS, Guide, Reply, describe, local_motion, prompt
from .agent_actions import LABELS, apply_action, snapshot, state_key
from .agent_transport import Transport
from .agent_voice import Voice
from .travel_controls import Supervisor
from .lab_guide import LabGuide
from .quick_scan import ScanConversation
from .scan_history import HistoryChat, duration
from .axis_guide import AxisGuide
from .operator_session import OperatorSession
from .scan_alerts import MODES, ScanAlerts, alert_request
from .scan_memory import VoiceReturns, number_of, normalize, navigation, smart_request, return_target

from .voice_controls import voice_button
from .provider_controls import API, CHATGPT, OFFLINE, OLLAMA, PROVIDERS, ProviderControls


STOP_WORDS = {"stop", "stop scan", "stop scanning", "stop the scan", "stop moving", "stop now",
              "please stop", "stop please", "halt", "stop the motor", "stop motion", "stop the stage",
              "can you stop", "can you stop the scan", "emergency stop", "stop right now"}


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
        self.expert = False
        self.pending = self.request_key = None
        self.image_request = False
        self.travel = Supervisor(self)
        self.awaiting_direction = None
        self.count_baseline = None
        self.check_timer = QTimer(self)
        self.check_timer.setSingleShot(True)
        self.check_timer.setTimerType(Qt.PreciseTimer)
        self.check_timer.timeout.connect(self.check_after_move)
        self.check_context = self.capture_context = None
        self.chat_generation = 0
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
        self.effort.setToolTip("Auto prefers high effort when idle and medium during motion where available. Default uses the model settings.")
        self.effort.setAccessibleName("Reasoning effort")
        self.effort.setFixedWidth(107)
        self.row(self.model, self.effort)
        self.live = QLabel()
        self.live.setWordWrap(True)
        self.live.setStyleSheet("color: #145871; font-weight: 600")
        self.stop = QPushButton("Stop motion")
        self.stop.setToolTip("Stop motion and cancel pending moves. Keep scan results and stay in voice. Esc also stops motion.")
        self.stop.setProperty("stopAction", True)
        self.stop.clicked.connect(self.stop_scan)
        self.row(self.live, self.stop)
        self.abort_run = QPushButton("Abort…")
        self.abort_run.setToolTip("Stop now and review discarding the current scan.")
        self.abort_run.clicked.connect(host.autoscan_tab.abort_scan)
        self.skip_maps = QPushButton("Skip maps")
        self.skip_maps.clicked.connect(host.autoscan_tab.skip_maps)
        self.row(self.skip_maps, self.abort_run)
        self.abort_run.hide()
        self.skip_maps.hide()
        self.alert_button = QPushButton()
        self.layout_box.addWidget(self.alert_button)
        self.alerts = ScanAlerts(self, self.alert_button)
        self.watch_button = QPushButton()
        self.watch_button.hide()
        self.layout_box.addWidget(self.watch_button)
        self.log = ResultChat()
        # The action row changes the remaining viewport after the message
        # is inserted. Scroll once after the layout has settled.
        self.follow_log = QTimer(self.log)
        self.follow_log.setSingleShot(True)
        self.follow_log.timeout.connect(self.log.ensureCursorVisible)
        self.log.setMinimumHeight(24)
        self.log.document().setMaximumBlockCount(350)
        self.log.setStyleSheet("QTextBrowser {background:white; border:1px solid #e0e6ee; border-radius:12px; padding:9px; color:#203442}")
        self.layout_box.addWidget(self.log, 1)
        self.options = ()
        self.question_key = None
        self.option_bar = QWidget()
        options = QHBoxLayout(self.option_bar)
        options.setContentsMargins(0, 0, 0, 0)
        options.setSpacing(4)
        self.option_buttons = []
        for index in range(4):
            button = QPushButton()
            button.clicked.connect(lambda checked=False, i=index: self.choose_option(i))
            self.option_buttons.append(button)
            options.addWidget(button, 1)
        self.layout_box.addWidget(self.option_bar)
        self.apply = QPushButton()
        self.apply.clicked.connect(lambda: self.review_action(True))
        self.decline = QPushButton("Decline")
        self.decline.hide()
        self.decline.clicked.connect(lambda: self.review_action(False))
        self.apply.setObjectName("agentApply")
        self.session = OperatorSession(self)
        self.inspection_epoch = None
        self.axes = AxisGuide(self)
        self.scan_chat = ScanConversation(self)
        self.records = HistoryChat(self)
        self.edit_scan = QPushButton("Edit…")
        self.edit_scan.setToolTip("Edit grid, steps, speeds and save folder")
        self.edit_scan.clicked.connect(self.scan_chat.edit_dialog)
        self.trial_btn = QPushButton("Try 2 × 2")
        self.trial_btn.setToolTip("Preview a small trial before the full scan")
        self.trial_btn.clicked.connect(self.scan_chat.trial)
        self.row(self.apply, self.decline, self.trial_btn, self.edit_scan)
        # Revisions stay separate from Send and action parsing. A manual
        # dictation can be copied to the editor with an explicit click.
        self.caption = QLineEdit()
        self.caption.setAccessibleName("Live speech preview")
        self.caption.setReadOnly(True)
        self.caption.setFocusPolicy(Qt.NoFocus)
        self.caption.setMinimumWidth(0)
        self.caption.setStyleSheet("QLineEdit {background:#ecf7f8; color:#125966; border:1px solid #8acdd1; padding:5px}")
        self.caption.hide()
        self.use_draft = QPushButton("Use draft")
        self.use_draft.setToolTip("Finish dictation and copy the current words for editing without sending")
        self.use_draft.hide()
        self.use_draft.clicked.connect(self.keep_dictation)
        self.row(self.caption, self.use_draft)
        self.voice.preview.connect(self.preview_speech)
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
        self.quick = QPushButton("Shortcuts")
        menu = QMenu(self.quick)
        from .lab_thread import LabThread
        from .lab_providers import ProviderThread
        self.codex_lab = LabThread(host, self)
        self.other_lab = ProviderThread(host, self)
        for lab in (self.codex_lab, self.other_lab):
            lab.measured.connect(self.tool_trace)
            lab.answer.connect(self.investigation_answer)
            lab.error.connect(lambda message: self.investigation_answer(message, "App"))
        from .native_runtime import NativeSession
        self.native = NativeSession(self)
        from .voice_motion import VoiceMotion
        self.voice_motion = VoiceMotion(self)
        from .voice_policy import VoicePolicy
        self.policy = VoicePolicy(self)
        self.end_sharing = menu.addAction("Stop sharing images", self.native.stop_sharing)
        self.watch_button.clicked.connect(self.native.observer.stop)
        self.watch_scan = menu.addAction("Watch this scan…", lambda: self.native.observer.configure())
        self.interrupt_voice = False
        self.turn = None
        self.interrupted = None
        self.notes = ""
        self.notebook = menu.addAction("Session notes and reports…", self.show_notes)
        from .native_archive import manage
        self.saved_chats = menu.addAction("Saved chats · new, resume or delete…", lambda: manage(self.native))
        self.save_dialogue = menu.addAction("Save conversation…", self.save_conversation)
        from .instrument_link import InstrumentLink
        self.instrument_link = InstrumentLink(self, menu.addAction("Link external agent…"))
        menu.addSeparator()
        alert_menu = menu.addMenu("Flake alerts")
        for mode, label in MODES.items():
            alert_menu.addAction(label, lambda checked=False, m=mode: self.alerts.configure(m))
        menu.addAction("Voice and dictation…", lambda: self.voice.menu(self))
        menu.addAction("Voice returns for this scan…", self.arm_returns)
        menu.addAction("Show local folders", self.show_folders)
        menu.addAction("Offline model downloads…", self.downloads)
        if sys.platform == "darwin":
            local = menu.addAction("Require on-device speech")
            local.setCheckable(True)
            local.toggled.connect(self.local_speech)
        menu.addAction("Scan history", lambda: self.records.lookup(listing=True))
        menu.addSeparator()
        setup = menu.addMenu("Motor directions and chip boundaries")
        for label in ("Check motor directions", "Retest motors", "Find an edge", "Find a corner", "Which way will the zigzag start?"):
            setup.addAction(label, lambda checked=False, text=label: self.axis_shortcut(text))
        for title, names in (
            ("Scan", ("smart_base", "smart_edge", "scan", "status", "origin", "slower")),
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
        self.call_speak = QCheckBox("Speak replies", self)
        self.call_speak.setChecked(True)
        self.call_speak.setToolTip("Mute answers without stopping listening or captions.")
        self.call_speak.toggled.connect(self.toggle_call_audio)
        self.call_speak.hide()
        self.playback = QLabel("Call audio")
        self.playback.setToolTip("The call plays its own replies. Test the speaker on the browser page.")
        self.playback.hide()
        self.row(self.quick, self.speak, self.call_speak, self.playback)
        self.hint = QLabel()
        self.hint.setProperty("secondary", True)
        self.hint.setWordWrap(True)
        self.layout_box.addWidget(self.hint)
        self.voice.status.connect(self.voice_status)
        self.transport.catalog.connect(self.catalog_ready)
        self.model.currentIndexChanged.connect(self.select_efforts)
        self.transport.result.connect(self.session.receive)
        self.transport.error.connect(self.failure)
        self.transport.models.connect(self.list_models)
        self.transport.connected.connect(self.signed)
        self.transport.login_browser.connect(self.open_login_browser)
        self.transport.login_progress.connect(lambda message: self.line("App", message))
        self.voice.failed.connect(self.speech_failed)
        self.voice.transcript.connect(self.heard)
        self.provider.currentIndexChanged.connect(self.switch)
        self.model.activated.connect(self.model_selected)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        host.autoscan_tab.scan_completed.connect(self.scan_complete)
        self.switch()

    def arm_returns(self):
        if self.voice_motion.scope:
            self.line("App", "Hands-free XY already covers reviewed returns. Use the displayed code.")
            return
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
        self.policy.refresh()
        if enabled:
            self.voice.route = None
        self.line("App", "On-device recognition required for this session." if enabled else
                  "Speech may use Apple servers when local recognition is unavailable.")

    def downloads(self):
        from .offline_models import Downloads
        dialog = Downloads(self)
        dialog.exec_()
        if self.provider.currentIndex() == OLLAMA and self.model.count():
            self.line("App", "Your chat is still open. Reload ends this conversation and refreshes the model list.")
        elif self.provider.currentIndex() == OLLAMA:
            self.account_action()

    def row(self, *items):
        row = QHBoxLayout()
        for i, widget in enumerate(items):
            row.addWidget(widget, int(not i))
        self.layout_box.addLayout(row)

    def preview_speech(self, text):
        self.caption.setText(" ".join(text.split())[-2000:])
        self.caption.setVisible(bool(self.caption.text()))
        self.use_draft.setVisible(bool(self.caption.text()) and self.dictating)

    def keep_dictation(self):
        if self.use_draft.isHidden() or self.hands_free.isChecked() or self.native.realtime:
            return
        words = self.caption.text()
        self.voice.stop()
        self.reset_mic()
        self.entry.insert(words)
        self.entry.setFocus()
        self.voice_status("Tentative words · review before sending")

    def voice_status(self, message):
        self.hint.setText(message)
        self.hint.setVisible(bool(message) and self.height() > 360)

    def resizeEvent(self, event):
        if hasattr(self, "voice_motion"):
            self.voice_motion.fit_notice()
        self.hint.setVisible(bool(self.hint.text()) and self.height() > 360)
        self.option_bar.setVisible(bool(self.options) and self.height() > 390)
        super().resizeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.timer.start(400)

    def hideEvent(self, event):
        self.voice_motion.end()
        self.native.stop_sharing(reason="Agent panel hidden")
        self.native.observer.stop()
        self.cancel_followup()
        self.dismiss()
        self.request_key = self.question_key = None
        self.returns.clear()
        self.travel.stop()
        # Switching workspaces revokes hardware and sharing permissions,
        # but the user started the call for the whole window.
        if self.native.tools:
            self.native.tools.read_only = True
            self.native.tools.owner = self.native.tools.motion_receipt = None
        if not self.call_active():
            self.timer.stop()
            self.hands_free.setChecked(False)
            self.voice.stop()
            self.reset_mic()
        super().hideEvent(event)

    def call_active(self):
        return self.hands_free.isChecked() and self.host.isVisible() and not self.host.isMinimized()

    def refresh(self):
        if not self.isVisible():
            if self.call_active():
                self.listen_again()
            else:
                self.timer.stop()
            return
        self.voice_motion.refresh()
        self.listen_again()
        self.native.update_status()
        scan = self.host.autoscan_tab
        active = self.travel.active is not None
        comparing = self.travel.smart.ticket is not None
        self.abort_run.setVisible(scan.worker is not None)
        self.skip_maps.setVisible(scan.worker is not None)
        self.skip_maps.setEnabled(scan.skip_btn.isEnabled())
        if getattr(self.host.manual_tab, "_checking_port", False):
            self.live.setText("Checking stage firmware…")
            self.stop.setText("Cancel check")
            self.stop.setToolTip("Cancel controller discovery after the current port check. Voice stays on.")
            self.stop.setEnabled(True)
            return
        scanning = scan.worker is not None and not scan.worker.rendering
        self.stop.setEnabled(active or comparing or scanning or self.host.manual_tab.has_active_motion()
                             or scan.has_active_jogging())
        self.stop.setText("Stop Smart Go" if comparing and not active else
                          "Stop scan" if scanning and not active else "Stop motion")
        self.stop.setToolTip("Stop scanning and save partial results. Voice stays on." if scanning else
                             "Stop motion and cancel pending moves. Voice stays on. Esc also stops motion.")
        if active:
            return
        stats = scan.scan_counts
        if getattr(scan.mc(), "last_failure", "") and not scan._controller_ready():
            text = "Stage fault · position unknown"
        elif scan.worker and getattr(scan.worker, "rendering", False):
            text = "Building scan maps…"
        elif stats:
            limit = "limit " if stats.get("smart") else ""
            text = f"{stats['state'].capitalize()} · {stats['positions']} / {limit}{stats['total']}\n"
            text += (f"{stats['candidate_frames']} flagged" if stats['detectors'] else "No detector")
            text += f" · {stats['errors']} errors"
        else:
            text = ("Stage offline" if not scan._controller_ready() else
                    "Stage ready · directions checked" if self.axes.active() else
                    "Stage ready · axes unverified")
        self.live.setText(text)
        if self.options and monotonic() >= self.options_until:
            self.suggest()
        if self.pending and (monotonic() > self.pending[2] or self.pending[1] != state_key(self.host)):
            kind = self.pending[0]
            expired = monotonic() > self.pending[2]
            self.dismiss()
            if kind == "connect":
                self.connection_review_ended(expired)
            elif kind in ("smart_adjust", "smart_visit"):
                self.line("App", "Smart Go review expired or the setup changed. Request a new check.")
            elif kind in ("axis_setup", "scan"):
                reason = "Review expired." if expired else "The setup changed. Review cancelled."
                target = self.axes.requested if kind == "axis_setup" else None
                goal = f" for {target}" if target else ""
                self.line("App", f"{reason} Nothing started from that review. Ask for a fresh preview{goal}.")

    def model_selected(self):
        # QComboBox also emits activated when the current item is picked again.
        if self.model.currentText() != self.chat_model:
            self.clear_chat()

    def save_conversation(self):
        from .lab_notebook import notebook
        draft = self.log.completed_text() if self.native.recent else ""
        if not draft:
            self.line("App", "No completed text exchanges to save yet.")
            return
        notebook(self, draft, save_only=True)

    def show_notes(self):
        from .lab_notebook import notebook
        if notebook(self) and self.in_app:
            self.native.attachment = self.notes or None

    def clear_chat(self):
        self.voice_motion.end()
        self.instrument_link.close()
        self.cancel()
        self.alerts.reset()
        self.notes = ""
        self.scan_chat.previous = None
        self.records.reset()
        self.chat_model = self.model.currentText()
        self.chat_generation += 1
        self.capture_context = None
        self.count_baseline = None
        self.last_check = None
        self.travel.smart.cancel()
        self.travel.memory = self.travel.focus = None
        self.returns.clear()
        self.lab.reset()
        self.training_summary = None
        self.last_visit = None
        self.guide.reset()
        self.session.reset()
        self.history.clear()
        self.log.clear()
        self.entry.clear()
        self.refresh_menu()
        provider = self.provider.currentIndex()
        active = self._comparison == "readings"
        operator = self._comparison == "supervised"
        if self.in_app:
            from .native_runtime import engine
            self.suggest()
            self.entry.setPlaceholderText("Ask anything…")
            for button in (self.talk, self.hands_free, self.speak):
                button.show()
            self.line("App", engine(provider) + " is ready. Ask directly or use Shortcuts. "
                      "Your agent can read settings and run Find on this PC for counts. "
                      "Direct voice can share requested screenshots of this display, including other windows, "
                      "with your model. Say “stop sharing” to turn it off. Files and motion need review.")
            if self.voice.waveform_mode(self) == "live":
                self.line("App", self.policy.notice() + " Expert lets you choose Browser speech instead.")
                self.line("App", "Direct checks stage USB adapters on a connection or jog request. Opening them may reset them.")
            elif self.voice.waveform_mode(self) == "browser" and not self.voice.local_only:
                self.line("App", "The dark waveform starts browser speech across tabs. Your browser may send "
                          "audio to its speech service. Final words go to the selected model. "
                          "Expert shows voice options before listening. The white mic fills a draft.")
                self.line("App", "Direct checks stage USB adapters on connect or a first jog. Opening a port may reset it. "
                          "Switch to Review to select the port yourself.")
            self.reset_mic()
            return
        self.show_guide(provider, operator, active)

    def set_expert(self, enabled):
        self.expert = enabled
        # Changing visibility must not discard the thread or change its permissions.
        self.refresh_menu()

    def refresh_menu(self):
        self.policy.refresh()
        provider = self.provider.currentIndex()
        active = self._comparison == "readings"
        operator = self._comparison == "supervised"
        native = self.in_app
        for action in self.quick.menu().actions():
            action.setVisible(not active)
        self.quick.setToolTip("Optional controls. Ask the same agent before, during or after a scan."
                              if native else "Controls and settings")
        self.end_sharing.setVisible(native and (self.native.share_area is not None or bool(self.native.voice_display)))
        link = self.instrument_link
        link.action.setVisible(provider == OFFLINE and
                               (self.expert or link.server.isListening() or link.client is not None))
        self.notebook.setVisible(operator or native)
        self.notebook.setText("Open notes or files…" if native else "Session notes and reports…")
        self.watch_scan.setVisible(native)
        self.saved_chats.setVisible(native)
        self.save_dialogue.setVisible(native)

    def show_guide(self, provider, operator, active):
        if operator:
            for button in (self.talk, self.hands_free, self.speak):
                button.show()
            self.line("Guide", "Ask me to investigate, plan or revise. Review the actual settings before "
                      "approving movement. Images and notes need separate permission. "
                      "The selected model receives your messages, instrument settings and scan summaries. "
                      "Clear ends this conversation.")
            self.suggest("Check axes", "List models", "Start scan")
            return
        for button in (self.talk, self.hands_free, self.speak):
            button.setVisible(not active)
        if active:
            self.suggest()
            self.entry.setPlaceholderText("Ask about the measurements…")
            self.line("Guide", "Read only. The selected model can request Stage settings, detector settings, "
                      "trial results and this session’s scan summaries. No photos or file paths are attached. "
                      "Clear starts a new conversation. Use the menu below to return to controls.")
            return
        text = ["What are you looking for? Try “Graphene for a gate at 5×”.\n\n"
                "Start with a known photo in Find, or place the overlay on your microscope and check the view. "
                "Before moving, ask me to check motor directions.",
                "Click Sign in to connect your ChatGPT account in your browser. First-time setup runs automatically. "
                "The waveform opens live voice in your browser. The white mic drafts text. "
                "Messages and scan summaries go to OpenAI. Sign out here and in the browser before leaving a shared PC.",
                "Ollama receives messages and scan summaries on this PC. Choose a local model."][provider] if provider not in API else (
                    "Connect with a session API key. This provider receives messages and a short scan summary. "
                    "API usage is billed separately.")
        if provider != OFFLINE:
            text += (" Your model can inspect instrument settings, local counts and action results. "
                     "Images require separate approval. Motor proposals need a click. "
                     "Voice and dictation are under Shortcuts.")
        self.line("Guide", text)
        if not self.host.autoscan_tab.worker:
            self.suggest("List models", "Check view", "Start scan")
        self.reset_mic()

    def reset_mic(self):
        self.dictating = False
        self.talk.setChecked(False)
        self.voice_status("Microphone paused · type here" if self.native.browser_speech and self.native.browser_voice.paused else
                          "Resuming listening · motion off" if self.native.browser_speech and self.native.browser_voice.reconnecting else
                          "Browser speech · microphone on · tap waveform to end" if self.native.browser_speech else
                          "Live · microphone on · tap waveform to end" if self.native.realtime and (
                          self.native.audio.mic or (self.native.browser_voice and self.native.browser_voice.live))
                          else "Voice chat on" if self.hands_free.isChecked() else "")

    def line(self, who, text):
        color = "#95531b" if who == "You" else "#096584"
        if who == "Assistant" and self.in_app:
            from .chat_results import formatted_reply
            body = formatted_reply(text)
        else:
            body = escape(text).replace(chr(10), "<br>")
        self.log.append(f'<p><b style="color:{color}">{escape(who)}</b><br>{body}</p>')
        self.log.moveCursor(QTextCursor.End)
        self.log.ensureCursorVisible()
        self.follow_log.start(30)

    def announce(self, message):
        if self.native.browser_speech and self.call_active():
            self.voice_motion.workflow.speak(message)
            return
        # A completed operation should be audible even if listening already resumed.
        if self.hands_free.isChecked() and self.voice.listener and not self.dictating:
            self.voice.stop()
            self.reset_mic()
        self.say(message)

    def say(self, text, who="App"):
        self.line(who, text)
        self.next_listen = monotonic() + 1
        if not self.travel.active and self.speak.isChecked() and (self.isVisible() or self.call_active()) and not self.voice.listener:
            if not self.voice.speak(text):
                self.speak.setChecked(False)
                self.line("App", "No speech engine available on this PC.")

    def toggle_speech(self, enabled):
        if enabled:
            self.say("Spoken replies on.")
        else:
            self.voice.silence()

    def toggle_call_audio(self, enabled):
        if not self.native.realtime:
            return
        bridge = self.native.browser_voice
        if bridge:
            bridge.set_output(enabled)
        elif not enabled:
            self.native.audio.interrupt()
        self.playback.setText("Call audio" if enabled else "Muted")

    def conversation(self, active):
        from .provider_controls import OPENAI
        if not active:
            self.voice_motion.end()
            self.native.followup = None
            self.native.end_voice()
            self.voice.stop()
            self.reset_mic()
            self.talk.setEnabled(self.transport.job is None)
            return
        if not self.can_talk():
            self.hands_free.setChecked(False)
            return
        provider = self.provider.currentIndex()
        mode = self.voice.waveform_mode(self)
        if mode != "standard" and (
                not self.in_app or self.native.archive or self.voice.local_only):
            self.hands_free.setChecked(False)
            self.line("App", "Browser and live audio need a temporary model chat and online speech enabled. "
                      "For local speech, choose Shortcuts → Voice and dictation → Use dictation and spoken replies.")
            return
        if mode != "standard":
            # The waveform is the explicit Start for the selected route.
            if mode == "live" and provider == OPENAI:
                consent = QMessageBox.question(self, "Start live voice?",
                    "Send microphone audio continuously to OpenAI for this conversation? "
                    "Realtime API usage is billed separately. Use headphones. You can interrupt while it speaks. "
                    "Tap the waveform to end. Use the local Stop control for motion.",
                    QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
                if consent != QMessageBox.Yes:
                    self.hands_free.setChecked(False)
                    return
            self.voice.stop()
            self.speak.blockSignals(True)
            self.speak.setChecked(False)
            self.speak.blockSignals(False)
            if not self.native.start_voice():
                self.hands_free.setChecked(False)
            return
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
        if self.native.realtime:
            return
        if self.alerts.pending:
            self.alerts.speak_pending()
            return
        if not self.call_active() or self.voice.listener:
            return
        if self.native.cancelling:
            return
        if (self.transport.job or self.turn or self.native.busy) and not (
                self.host.autoscan_tab.worker or self.travel.active or
                (self.native.busy and self.interrupt_voice)):
            return
        if self.entry.text() or self.host.isMinimized():
            return
        if self.interrupt_voice and (self.voice.player or
                (self.voice.engine and self.voice.engine.state() == self.voice.engine.Speaking)):
            if not self.dictating and monotonic() >= self.next_listen:
                self.voice.listen(overlap=True)
            return
        if self.voice.player:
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
        self.voice.listen(draft=True)

    def requests_stop(self, text):
        # A registered phrase must lead the message. Do not run an instruction
        # that follows it or depend on a provider to interpret the interruption.
        words = normalize(text)
        return words in STOP_WORDS or any(words == phrase or words.startswith(phrase + " ")
                                          for phrase in self.lab.stops)

    def heard(self, text):
        draft = self.dictating
        self.reset_mic()
        if draft:
            if text:
                self.entry.insert(text)
                self.entry.setFocus()
            elif self.caption.text():
                self.voice_status("Unconfirmed · use draft to edit or tap the mic to retry")
            else:
                self.line("App", self.voice.input_hint or "No speech heard. Try the mic again.")
            return
        if not text:
            if self.voice.input_hint and self.hands_free.isChecked():
                self.voice_status(self.voice.input_hint)
                self.next_listen = monotonic() + 1.8
            elif not self.hands_free.isChecked():
                self.line("App", "I missed that. Check microphone and speech language, or use system dictation.")
            return
        if self.interrupt_voice and self.hands_free.isChecked():
            self.voice.silence()
        phrase = text.casefold().strip(" .!?")
        if self.requests_stop(text):
            self.stop_scan()
            self.dismiss()
            if self.transport.job:
                self.transport.cancel()
                self.image_request = False
                self.busy(False)
            return
        if phrase in ("stop listening", "end voice", "end conversation", "end chat", "mute"):
            if phrase == "mute":
                self.alerts.reset()
                self.speak.setChecked(False)
            self.hands_free.setChecked(False)
            self.say("Listening off.")
            return
        if self.hands_free.isChecked() and self.voice_motion.heard(text):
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
            if self.native.busy:
                self.native.cancel_reply()
                return
            if self.turn:
                self.cancel()
            self.cancel_followup()
            self.dismiss()
            self.say("Cancelled.")
            return
        if (self.native.busy and self.interrupt_voice and self.hands_free.isChecked()
                and not self.native.realtime and not self.native.cancelling and not self.entry.text()):
            # Keep the user's correction visible until the old runtime turn has drained.
            self.entry.setText(text)
            self.native.followup = (self.native.current(), text)
            self.native.cancel_reply()
            return
        if self.native.busy or self.transport.job or self.turn:
            if self.provider.currentIndex() == OFFLINE and (self.handle_alert(text) or self.busy_scan_question(text)):
                return
            self.voice_status("Waiting for reply · Listening for Stop")
            self.line("App", "Still waiting for the selected model. Please repeat after it replies.")
            return
        if self.entry.text():
            self.line("App", "Voice input skipped to keep your draft.")
            return
        self.entry.setText(text)
        self.send()

    def busy(self, value):
        replying = value and self.native.busy and (not self.native.realtime or self.native.browser_speech)
        self.send_btn.setText("Cancel reply" if replying else "Cancel" if value else "Send")
        self.send_btn.setToolTip("Cancel the reply. Use Stop motion or Esc for the stage." if replying else
                                 "Cancel the current request." if value else "Send your message.")
        for widget in (self.account, self.quick, self.talk, self.model, self.effort):
            widget.setEnabled(not value)
        self.talk.setEnabled(not value and not self.hands_free.isChecked())
        self.speak.setEnabled(not self.native.realtime)
        self.speak.setVisible(not self.native.realtime)
        self.call_speak.setVisible(self.native.realtime)
        self.playback.setVisible(self.native.realtime)
        if self.native.realtime and not self.call_speak.isChecked():
            self.playback.setText("Muted")
        if not self.native.realtime:
            self.playback.setText("Call audio")
        if value:
            self.voice_status("Waiting…")
        elif not self.voice.listener:
            self.reset_mic()
        if not value and self.provider.currentIndex() == CHATGPT:
            self.account.setText("Sign out" if self.transport.signed_in else "Sign in")
        hint = "Ask about the measurements…" if self._comparison == "readings" else "Ask or dictate…"
        if self.in_app:
            hint = "Ask anything…"
        self.entry.setPlaceholderText("Waiting…" if value else hint)

    def cancel_followup(self, *, keep_drafts=False):
        self.session.invalidate()
        self.inspection_epoch = None
        if keep_drafts:
            self.axes.proposal = None
            self.scan_chat.token = None
        else:
            self.scan_chat.clear()
            self.axes.cancel()
        if self.pending and self.pending[0] in ("axis_setup", "scan"):
            self.dismiss()
        self.awaiting_direction = None
        self.check_timer.stop()
        self.check_context = None
        if self.travel.active:
            self.travel.active.check_after = None

    def cancel(self):
        self.native.reset()
        self.interrupted = None
        self.turn = None
        self.codex_lab.reset()
        self.other_lab.reset()
        self.cancel_followup()
        self.hands_free.setChecked(False)
        self.transport.cancel()
        self.voice.stop()
        self.reset_mic()
        self.busy(False)
        self.dismiss()
        self.image_request = False

    def failure(self, message):
        self.session.invalidate()
        self.busy(False)
        if self.training_answer:
            done, self.training_answer = self.training_answer, None
            done(message)
        self.image_request = False
        self.dismiss()
        self.line("App", message)

    def model_ready(self):
        provider = self.provider.currentIndex()
        return bool((provider == CHATGPT and self.transport.signed_in and self.model.currentText())
                    or (provider == OLLAMA and self.model.currentText())
                    or (provider in API and self.api_key and self.model.currentText()))

    def suggest(self, *options):
        """These shortcuts send ordinary chat text and can never click Apply."""
        self.options = () if self._comparison == "readings" else tuple(options[:4])
        self.options_until = monotonic() + 180
        for index, button in enumerate(self.option_buttons):
            button.setVisible(index < len(self.options))
            if index < len(self.options):
                button.setText(self.options[index])
                button.setToolTip(f"Say “{self.options[index]}” or “option {index+1}”")
        self.option_bar.setVisible(bool(self.options) and self.height() > 390)

    def choose_option(self, index):
        if index >= len(self.options) or self.transport.job or monotonic() >= self.options_until:
            self.suggest()
            return
        if self.entry.text().strip():
            self.line("App", "Finish your message first or clear it to choose an option.")
            return
        self.entry.setText(self.options[index])
        self.send()

    def resolve_choice(self, message):
        phrase = normalize(message)
        if self.options and monotonic() < self.options_until:
            for option in self.options:
                if normalize(option) == phrase + " edge":
                    return option
            choice = re.fullmatch(r"(?:(?:use|choose|pick) )?(?:the )?(?:option |number )?(\w+)(?: one| option)?", phrase)
            index = number_of(choice[1]) if choice else None
            if self.host.autoscan_tab.scan_counts and "option" not in phrase and not self.scan_chat.draft:
                return message
            if index and 1 <= index <= len(self.options):
                return self.options[index-1]
        return message

    def approve_in_chat(self, text):
        if not self.pending:
            return False
        action = self.pending[0]
        phrase = normalize(text)
        yes = phrase in ("yes", "yes please", "ok", "okay", "go ahead", "do it", "sounds good")
        if phrase in ("cancel", "cancel that", "no thanks", "never mind"):
            self.dismiss()
            self.scan_chat.clear()
            self.lab.reset()
            self.axes.cancel()
            self.say("Cancelled.")
            return True
        safe = (action in STARTERS or action in MODES or action in ("inspect", "focus", "diagnose"))
        if safe and (yes or (action in STARTERS and phrase in ("load it", "load that model", "use that model"))):
            self.accept()
            return True
        if yes and (action != "scan" or self.scan_chat.draft is None):
            self.say("Use the on-screen button to review this action. Nothing has started.")
            return True
        return False

    def dismiss(self):
        self.voice_motion.clear()
        self.suggest()
        self.decline.hide()
        self.apply.setEnabled(True)
        self.edit_scan.hide()
        self.trial_btn.hide()
        self.pending = None
        self.apply.hide()

    def stop_scan(self, checked=False, *, from_runtime=False):
        stage, scan = self.host.manual_tab, self.host.autoscan_tab
        if self.native.browser_voice:
            self.native.browser_voice.interrupt_output()
        jogging = stage.has_active_motion() or scan.has_active_jogging()
        stage.stop_jogs()
        scan.stop_jogs()
        if getattr(self.host.manual_tab, "_inline_check", False):
            self.travel.stop()
            self.line("App", "Cancelling discovery. Any port being checked will close.")
            return
        # Stop local dispatch first, even when provider cleanup takes time.
        self.travel.stop()
        if scan.worker:
            scan.stop_scan()
        self.voice_motion.end(stop=False)
        self.native.observer.stop()
        self.native.followup = self.native.typed_followup = None
        pending_check = self.check_timer.isActive() or bool(self.travel.smart.ticket)
        pending_review = bool(self.pending)
        self.cancel_followup()
        self.dismiss()
        self.request_key = self.question_key = None
        self.returns.clear()
        self.instrument_link.close()
        if self.native.active:
            self.native.tools.read_only = True
            self.native.tools.owner = self.native.tools.motion_receipt = None
            self.native.tools.review_token = self.native.tools.review_result = None
            # Stop revokes movement and pending work without hanging up a live call.
            bridge = self.native.browser_voice
            if bridge:
                bridge.correction = None
                self.native.voice_image_ready = False
            if self.native.busy and not from_runtime and not self.native.realtime:
                self.native.cancel_reply()
        if self.codex_lab.request or self.other_lab.request:
            self.cancel()
        if self.transport.job and not self.training_answer:
            self.transport.cancel()
            self.busy(False)
        if self.travel.active or jogging or (scan.worker and not scan.worker.rendering):
            note = "Stop requested. A motor command already sent can finish."
            if scan.worker:
                note += " Keeping partial results."
        elif scan.worker:
            note = "Motion finished. Use Skip maps to stop building the maps."
        else:
            note = ("Pending review cancelled." if pending_review else
                    "Pending check cancelled." if pending_check else "No active motion or scan.")
        note += " Voice still on." if self.call_active() else ""
        self.line("App", note)
        self.native.speak_status(note)
        self.refresh()

    def handle_alert(self, text):
        mode = alert_request(text)
        if not mode:
            return False
        if not self.alerts.mode and normalize(text) in ("chat only", "just in chat", "just put it in chat", "voice and chat"):
            return False
        self.line("You", text)
        self.alerts.configure(mode)
        if self.scan_chat.draft and self.pending and self.pending[0] == "scan":
            self.scan_chat.prepare()
        return True

    def busy_scan_question(self, text):
        if self.records.handle(text):
            return True
        if not self.host.autoscan_tab.worker:
            return False
        request = field_request(text) or navigation(text, True)
        if request and request.action in ("row_status", "previous_row", "new_hits", "status", "view_status"):
            self.line("You", text)
            self.report_scan(request.action)
            return True
        return False

    def axis_shortcut(self, text):
        self.dismiss()
        self.line("You", text)
        self.axes.handle(text)

    def shortcut(self, action):
        if action not in ("scan", "smart_edge", "smart_base"):
            self.scan_chat.clear()
        elif self.scan_chat.draft and not self.scan_chat.public_state():
            self.scan_chat.clear()
        self.request_key = state_key(self.host)
        self.receive(Reply(LABELS.get(action, "Status"), action), manual=True)

    def tool_trace(self, name):
        from .lab_thread import READINGS
        label = name.replace("_", " ").capitalize()
        if self.native.active and not self.expert:
            self.voice_status(f"Checking {label.lower()}…")
            return
        if name == "instrument" and self.turn and self.turn.proposal:
            label = self.turn.proposal.action.replace("_", " ").capitalize()
        self.line("Reading" if name in READINGS else "Tool", label)

    def investigation_answer(self, text, label=None):
        turn, self.turn = self.turn, None
        if turn:
            if label:
                if not self.interrupted:
                    self.interrupted = turn.question if not turn.readonly else "A read-only exchange failed."
                self.failure(text + " Your next reply will be read-only to check the plan. "
                             "Clear starts fresh.")
            else:
                self.interrupted = None
                self.session.receive(turn.finish(text))
            return
        self.busy(False)
        self.line(label or self.model.currentText(), text)

    def investigate_text(self, text, operator=None, image=None):
        from . import agent_transport
        from .reasoning import effort_for
        model = self.model.currentData() or {}
        name = model.get("id")
        provider = self.provider.currentIndex()
        if not name or provider == OFFLINE:
            self.line("App", "Select a connected model to investigate.")
            return
        if provider == OLLAMA and not model.get("tools"):
            self.line("App", "Select an installed Ollama model with tool support or reload the model list.")
            return
        mode = self.effort.currentData()
        if not operator and mode == "review":
            self.line("App", "Choose Auto or a single reasoning effort for this conversation.")
            return
        effort = effort_for(mode, model.get("effort", []), self.host.autoscan_tab.worker is not None)
        if provider == CHATGPT:
            program = agent_transport.codex_program()
            if not program or not self.transport.session:
                self.line("App", "Reconnect ChatGPT to start an investigation.")
                return
            home = Path(self.transport.session.name)
        if not operator:
            self.entry.clear()
            self.line("You", text)
        self.turn = operator
        self.busy(True)
        if provider == CHATGPT:
            self.codex_lab.ask(program, home, agent_transport.private_environment(home), name, effort, text, operator, image)
        else:
            self.other_lab.ask("ollama" if provider == OLLAMA else API[provider], name, self.api_key, effort, text, operator, image)

    def send(self):
        text = self.entry.text().strip()
        if self.voice.listener or not self.use_draft.isHidden():
            self.voice.stop()
            self.reset_mic()
        if self.native.busy and self.sender() is self.send_btn:
            # Cancel reply must never submit or interpret the unsent draft.
            self.native.cancel_reply()
            return
        if self.requests_stop(text):
            self.entry.clear()
            self.stop_scan()
            if not self.in_app:
                self.cancel()
            return
        if text:
            shortcut = self.lab.alias(text)
            if shortcut:
                self.entry.clear()
                self.line("You", text)
                # Do not speak a registered phrase into a listening microphone.
                self.line("App", shortcut.text)
                return
        if self.native.busy:
            if (text and self.sender() is self.entry and not self.native.cancelling
                  and not self.native.realtime and not self.native.observing
                  and not self.travel.active and not self.training_answer):
                self.native.typed_followup = (self.native.current(), self.entry.text())
                self.native.cancel_reply()
            else:
                self.voice_status("Waiting for the current action. Your draft is saved.")
            return
        if self.codex_lab.request or self.other_lab.request:
            if self.sender() is self.entry:
                self.line("App", "Still working. Your next question is saved in the input box.")
                return
            self.cancel()
            self.line("App", "Investigation cancelled. Your next question starts a new conversation.")
            return
        if not self.transport.job and self.provider.currentIndex() != OFFLINE and not self.model_ready():
            self.line("App", "The selected assistant is unavailable. Connect it or select an installed model. Your message is still here.")
            return
        if self.provider.currentIndex() == OFFLINE and self.handle_alert(text):
            self.entry.clear()
            return
        if self.transport.job:
            if self.provider.currentIndex() == OFFLINE and self.busy_scan_question(text):
                self.entry.clear()
                return
            self.cancel()
            self.line("App", "Cancelled.")
            return
        if not text:
            return
        if (self.sender() in (self.entry, self.send_btn) and self._comparison is None
                and self.voice_motion.request_connection(text, spoken=False)):
            self.entry.clear()
            return
        if self._comparison == "readings":
            self.investigate_text(text)
            return
        self.entry.clear()
        self.line("You", text)
        if self.travel.smart.ticket:
            self.travel.smart.cancel()
            self.line("App", "Smart Go comparison cancelled by the new request.")
        # Exact local shortcut works with all providers. It only opens a review.
        phrase = normalize(text)
        if phrase.startswith("smart go "):
            target = navigation(phrase.removeprefix("smart "), True)
            if target and target.action == "visit":
                self.request_key = state_key(self.host)
                self.receive(target, smart=True)
                return
        if self.in_app:
            if self.axes.observation_reply(text):
                self.axes.handle(text)
                return
            self.native.ask(text)
            return
        text = self.resolve_choice(text)
        if (self.pending and self.pending[0] == "load" and self.pending[2] > monotonic()
                and self.pending[1] == state_key(self.host)):
            picked = self.lab.choose_number(text)
            if picked:
                self.request_key = state_key(self.host)
                if self.scan_chat.draft and picked.action in STARTERS:
                    self.scan_chat.prepare(updated=self.scan_chat.draft.edit(
                        STARTERS[picked.action].replace(" · ", " ")))
                else:
                    self.receive(picked, private=True)
                return
        if (self.pending and self.pending[0] == "axis_setup" and self.axes.proposal
                and normalize(text) in {"save": ("yes", "save directions", "save it"),
                                        "reuse": ("yes", "use saved directions", "use saved mapping")}
                .get(self.axes.proposal[0], ())):
            self.accept()
            return
        if self.approve_in_chat(text):
            return
        previous = self.pending[0] if self.pending and self.pending[2] > monotonic() else None
        self.dismiss()
        self.request_key = state_key(self.host)
        data = snapshot(self.host)
        self.axes.proposal = None
        if self._comparison == "supervised":
            self.session.start(text, previous)
            return
        # A direct question bypasses local keyword shortcuts. Stop still has priority.
        direct = re.match(r"^(?:please )?ask (?:the )?ai\b[,: ]*(.*)", text, re.I)
        if direct:
            question = direct[1].strip()
            if not self.model_ready():
                self.say("Connect a provider or choose a local chat model in Agent first.")
            elif not question:
                self.say("What would you like to ask? Try “Ask AI why this scan might miss thin flakes.”")
            elif re.match(r"^(?:about|to inspect|to look at) (?:this|the|my) (?:current |microscope )?"
                          r"(?:image|view|frame|window)\b", question, re.I):
                self.history.append({"user": question})
                self.receive(Reply("Preview a single microscope image for your question?", "vision"))
            else:
                self.session.start(question, previous)
            return
        # The connected model owns free-form dialogue. Only exact UI choices,
        # observations, safety controls and explicit local commands bypass it.
        if self.model_ready():
            phrase = normalize(text)
            if self.axes.observation_reply(text):
                self.history.append({"user": text})
                self.axes.handle(text)
                return
            if self.axes.current_moves() and phrase in ("stage settings", "compare views"):
                self.history.append({"user": text})
                self.axes.handle(text)
                return
            if phrase in ("list models", "show models"):
                self.receive(self.lab.models("list models"), private=True)
                return
            self.awaiting_direction = None
            self.session.start(text, previous)
            return
        if self.axes.handle(text) or self.records.handle(text):
            return
        phrase = normalize(text)
        if phrase in ("check view", "check the view", "check this view", "test this view"):
            self.receive(Reply("Run the local detector on the microscope view?", "inspect"))
            return
        if phrase in ("connect stage", "connect the stage"):
            self.receive(Reply("Click “Find and check stage port…” above the message box within 60 seconds. "
                               "Then choose the stage port to verify the firmware.", "connect"))
            return
        if phrase in ("what can you see", "what do you know about my setup", "what can you control"):
            self.say(self.diagnostics(data) + " " +
                     (self.axes.active().describe() + ". " if self.axes.active() else "") +
                     "I can review actions in this app. Check view uses the local detector. "
                     "A vision model sees only an image you approve. I can't operate other apps.")
            self.suggest("Check view", "List models", "Check axes")
            return
        if phrase in ("diagnostics", "what went wrong", "debug status", "check the system"):
            self.say(self.diagnostics(data))
            return
        if self.awaiting_direction and self.awaiting_direction[0] == self.request_key and monotonic() < self.awaiting_direction[1]:
            answer = field_request(text, True)
            if answer and answer.action in CHECK_JOGS:
                self.awaiting_direction = None
                self.receive(answer)
                return
        if phrase in ("check again", "test again", "recheck") and self.last_check:
            self.receive(Reply("Check the current view again locally?", "inspect"))
            return
        if self.scan_chat.handle(text):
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
        direction, self.awaiting_direction = self.awaiting_direction, None
        waiting = direction and direction[0] == self.request_key and monotonic() < direction[1]
        request = field_request(text, waiting)
        if request:
            self.receive(request)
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
        if self.last_check and self.last_check[0] == self.view_key():
            result = self.last_check[1]
            details.append(f"Last test: {result['points']} matching points at {result['spacing_px']} px. "
                           "Say missed flake to compare finer sampling.")
        if self.training_summary:
            from .training_guide import advice
            details.append(advice(self.training_summary))
        return " ".join(details)

    def ask(self, image=None):
        if self.turn:
            self.line("App", "Wait for the current investigation or use Cancel.")
            return
        self.image_request = image is not None
        data = snapshot(self.host)
        if self.last_check and self.last_check[0] == self.view_key():
            data["local_detector_test"] = self.last_check[1]
        self.question_key = self.scan_chat.current_key()
        draft = self.scan_chat.public_state()
        if draft:
            data["scan_draft"] = draft
        data["alerts"] = self.alerts.mode or "off"
        data["image_attached"] = self.image_request
        data["physical_objective"] = "unverified"
        if self.lab.material and monotonic() < self.lab.until:
            data["detector_request"] = dict(material=self.lab.material, kind=self.lab.kind,
                                            requested_objective=self.lab.objective)
        if self.axes.waiting:
            data["awaiting_new_material_side"] = self.axes.waiting[0]
        if self.axes.active():
            data["view_directions"] = self.axes.active().describe()
            anchor = self.axes.corner()
            if anchor:
                data["verified_corner" if " " in anchor else "verified_edge"] = anchor
        self.session.context(data)
        if self._comparison == "supervised":
            from .supervised import SupervisedTurn
            if self.last_visit and self.last_visit[0] == state_key(self.host):
                data["current_candidate"] = self.last_visit[1]
            if self.session.interpret or self.session.refresh or self.session.review:
                text = data["task"]
            else:
                text = next((item["user"] for item in reversed(self.history) if "user" in item), "")
            op = SupervisedTurn(self, data, bool(image or self.interrupted or self.session.interpret or self.session.refresh
                                                 or self.training_answer))
            self.investigate_text(op.context(data, text, self.notes), op, image)
            return
        from .reasoning import effort_for
        mode = self.effort.currentData() or "auto"
        effort = effort_for(mode, (self.model.currentData() or {}).get("effort", []),
                            bool(self.host.autoscan_tab.worker or self.travel.active))
        query = prompt(self.history, data)
        self.busy(True)
        self.voice_status(("Reviewing" if self.session.review else "Thinking") + " · " + (effort or "default") + "…")
        if self.provider.currentIndex() == CHATGPT and self.transport.signed_in:
            self.transport.codex("exec", query, image, (self.model.currentData() or {}).get("id", ""),
                                 effort)
        elif self.provider.currentIndex() in API and self.api_key and self.model.currentText():
            self.transport.cloud(API[self.provider.currentIndex()], self.api_key, self.model.currentText(),
                                 effort, query, image)
        elif self.provider.currentIndex() == OLLAMA and self.model.currentText():
            self.transport.ollama(self.model.currentText(), query, image, effort,
                                  bool((self.model.currentData() or {}).get("tools")))
        else:
            self.failure("Sign in or choose a local model first.")

    def receive(self, reply, private=False, manual=False, provider=False, smart=False):
        self.busy(False)
        if self.training_answer:
            done, self.training_answer = self.training_answer, None
            self.history.append({"assistant": reply.text})
            done(reply.text)
            return
        self.dismiss()
        action = "none" if self.image_request else reply.action
        self.image_request = False
        scan = self.host.autoscan_tab
        text = reply.text
        from .agent import TRIAL_REQUESTS
        if action == "notebook" and self._comparison == "supervised" and provider:
            self.say(text, "Assistant")
            self.pending = ("notebook", state_key(self.host), monotonic()+180, reply.explanation, 0)
            self.apply.setText("Review in lab notebook…")
            self.apply.show()
            return
        if action == "local_clock":
            self.records.clock()
            return
        if action == "lookup_scan":
            filters = tuple(v + "x" if k == "objective" else v for k, v in reply.edits)
            self.records.lookup(filters, index=max(0, reply.number-1))
            if provider:
                i = self.records.index
                if i < len(self.records.matches):
                    record = self.records.matches[i]
                    self.session.record("past_scan_selected", index=i+1, filters=filters,
                                        duration_s=round(record.seconds), fields=record.fields,
                                        candidate_regions=record.regions)
                else:
                    self.session.record("no_matching_scan", filters=filters)
            return
        if action in ("move_stage", "calibrate_axes", "retest_axes", "scan_direction") or action.startswith(("corner_", "edge_")):
            if self.request_key != state_key(self.host):
                self.say("Setup changed. Ask again.")
            elif action in ("move_stage", "calibrate_axes", "retest_axes"):
                self.axes.prepare(action, reply.edits)
            elif action == "scan_direction":
                self.say(self.axes.direction())
            else:
                corner = action.partition("_")[2].replace("_", " ") if action.startswith(("corner_", "edge_")) else None
                self.axes.begin(corner, force=action == "retest_axes")
            return
        if action in ("edit_scan", "preview_trial", "undo_scan", "redo_scan"):
            if (self.request_key != state_key(self.host) or self.question_key != self.scan_chat.current_key()
                    or (self.scan_chat.draft and not self.scan_chat.public_state())):
                self.say("The plan or setup changed. Ask for a fresh review.")
                return
            self.question_key = None
            if action == "edit_scan":
                self.scan_chat.revise(reply.edits)
            elif action == "preview_trial":
                self.scan_chat.trial()
            else:
                self.scan_chat.undo(action == "redo_scan")
            return
        if action in TRIAL_REQUESTS:
            if (self.request_key != state_key(self.host)
                    or not self.scan_chat.follow_up(TRIAL_REQUESTS[action])):
                self.say("I need a current trial. Ask for a new scan and choose Try 2 × 2.")
            return
        if action in ("scan", "smart_edge", "smart_base"):
            if self.request_key != state_key(self.host):
                self.say("Stage changed. Ask for a fresh scan plan.")
                return
            if self.scan_chat.draft and not self.scan_chat.public_state():
                self.scan_chat.clear()
            if action.startswith("smart_"):
                self.scan_chat.revise((("mode", "smart"), ("boundary", action.split("_")[1])))
            elif manual:
                self.scan_chat.revise((("mode", "grid"),))
            else:
                self.scan_chat.prepare()
            return
        if action == "folders":
            self.show_folders()
            return
        if action == "ask_direction":
            self.awaiting_direction = (self.request_key, monotonic()+60)
            text = "Which way should I move before checking? Left, right, up or down?"
        if action == "view_status" and not scan.worker:
            if self.capture_context or self.check_timer.isActive() or self.travel.active:
                text = "Still waiting for the new view."
            elif self.last_check and self.last_check[0] == self.view_key():
                summary = self.last_check[1]
                text = "Last check. " + field_summary(summary.get("finer_regions", summary["regions"]),
                                                      summary.get("finer_points", summary["points"]))
            elif scan.scan_counts and (not self.last_check or self.last_check[1]["scan"] != scan.scan_number):
                action = "status"
            elif self.last_check:
                text = "The view, stage or detector changed. Check the current view again?"
                action = "inspect"
            else:
                text, action = "Check this view with the local detector?", "inspect"
        if scan.worker and action in ("inspect", "view_status"):
            self.report_scan("view_status")
            return
        if action in ("new_hits", "row_status", "previous_row", "status"):
            self.report_scan(action)
            return
        if self.axes.current_moves() and action in (*CHECK_JOGS, "ask_direction"):
            self.say("Do you want a motor-only move or a flake check? A motor test needs no detector.")
            return
        needs_detector = action in CHECK_JOGS or action == "inspect"
        if needs_detector and not scan.worker and self.host.A_Eye_Tab.pipeline._model is None:
            text, action = "Choose a flake detector first. You can also ask me to list models.", "load"
        if action in CHECK_JOGS:
            text = f"Move {CHECK_JOGS[action]} by 10 motor steps and check the settled view locally?"
        if action == "inspect" and self.check_timer.isActive():
            text, action = "Waiting for the stage to settle before checking.", "none"
        if action in ("repeat", "continue", "reverse"):
            last, moves = self.travel.last(self.request_key)
            if action == "repeat" and last == "slower":
                action, text = "slower", "Reduce scan speeds by another 20%?"
            elif not moves:
                action, text = "none", "No recent movement here. Which direction should I move?"
        if self.travel.active and action in LABELS and action != "stop" and action not in MODES:
            action, text = "none", "Wait for the current movement or say stop."
        if action in ("origin", "visit"):
            try:
                (x, y), (dx, dy) = return_target(self.host.autoscan_tab, reply.number)
                label = f"candidate {reply.number}" if reply.number else "the scan start"
                from .smart_go import reference
                available = reply.number and reference(scan, reply.number)
                if smart and not available:
                    text, action = "Smart Go needs the original photo from this scan.", "none"
                elif dx or dy:
                    text = f"Return to {label} at X {x}, Y {y}?"
                    if available:
                        text += " Smart Go can compare the saved field locally after returning."
                else:
                    text, action = f"Controller counts match {label}. Optical position unverified.", "none"
                    if available:
                        action, smart = "visit", True
                        text += " Compare two live frames locally without moving?"
                    self.last_visit = (self.request_key, reply.number) if reply.number else None
            except ValueError as error:
                text, action = str(error), "none"
        if not private:
            self.history.append({"assistant": text})
        if self.hands_free.isChecked() and action in LABELS:
            if not smart and action in ("visit", "origin") and self.returns.allowed(self.host.autoscan_tab):
                text += " Say confirm return to move."
            elif action in STARTERS:
                text += " " + LABELS[action] + "? Say load that model to accept."
            elif action in ("inspect", "diagnose", "focus") or action in MODES:
                text += " Say yes to confirm."
            else:
                text += " Check the proposed action on screen."
        if self.hands_free.isChecked() and self.voice.listener and not self.dictating:
            self.voice.stop()
            self.reset_mic()
        source = "Guide" if self.provider.currentIndex() == OFFLINE else "App"
        if provider and text == reply.text:
            source = "Assistant · reply only" if action == "none" else "Assistant"
        self.say(text, source)
        if action not in LABELS:
            if action == "ask_direction":
                self.suggest("Left", "Right", "Up", "Down")
            elif self.scan_chat.draft:
                self.suggest("Review plan", *(["Undo"] if self.scan_chat.past else []))
            elif self.lab.material and self.lab.kind and "objective" in text.lower():
                self.suggest(*re.findall(r"\d+×", text))
            elif self.lab.material and not self.lab.kind:
                if self.lab.material == "Graphene":
                    self.suggest("Monolayer", "Few-layer", "Gate")
                elif self.lab.material == "hBN":
                    self.suggest("Thin", "Gate")
            return
        if self.request_key != state_key(self.host):
            self.line("App", "The scan or stage changed. Ask again.")
            return
        if self.host.autoscan_tab.worker and action not in ("slower", "stop") and action not in MODES:
            self.line("App", "Finish the scan first. The current detector stays fixed.")
            return
        self.pending = (action, self.request_key, monotonic() + 60, reply.points, reply.number)
        button_label = LABELS[action]
        if smart and action == "visit":
            self.pending = ("smart_visit", *self.pending[1:])
            button_label = "Review Smart Go…" if dx or dy else "Smart Go · compare only"
        direction = action.removeprefix("check_")
        if direction in ("left", "right", "up", "down"):
            from .motion_draft import resolve
            try:
                move, = resolve(self.host, "move_stage", (("direction", direction),), self.axes.active())
            except ValueError as exc:
                self.pending = None
                self.line("App", str(exc))
                return
            button_label = f"Jog {direction} · {move.axis} {move.amount:+d} steps · {move.speed:g} rev/s"
            if action != direction:
                button_label += " + check"
        self.apply.setText(button_label)
        self.apply.show()

    def connection_review_ended(self, expired):
        reason = "Connection review expired." if expired else "Setup changed. Connection review cancelled."
        if self.host.manual_tab._controller_connected() or self.host.autoscan_tab.worker:
            self.line("App", reason)
            return
        self.line("App", reason + " To start a new review, choose or type “Connect stage”.")
        self.suggest("Connect stage")

    def review_action(self, approve):
        tools = self.native.tools
        if tools and tools.review_token is not None:
            tools.decide(approve)
        elif approve:
            self.accept()

    def accept(self, checked=False, *, spoken=False):
        proposal = self.pending
        self.dismiss()
        if not proposal or proposal[2] < monotonic():
            if proposal and proposal[0] == "connect":
                self.connection_review_ended(True)
            elif spoken:
                self.say("Return expired. Ask again.")
            return
        if proposal[0] == "raw_xy":
            if not spoken and self.isVisible() and not self.host.isMinimized():
                self.say(self.travel.to_counts(proposal[1], proposal[3], lambda: state_key(self.host)))
            return
        if proposal[0] == "smart_adjust":
            if not spoken:
                self.travel.smart.review(proposal)
            return
        if proposal[0] == "smart_visit":
            if not spoken and proposal[1] == state_key(self.host) and self.isVisible() and not self.host.isMinimized():
                self.say(self.travel.revisit(proposal[1], proposal[4], lambda: state_key(self.host),
                                             False, smart_requested=True))
            return
        epoch = self.session.approved(proposal)
        if proposal[0] == "notebook":
            if not spoken and proposal[1] == state_key(self.host) and self._comparison == "supervised":
                from .lab_notebook import notebook
                notebook(self, proposal[3])
            return
        if proposal[0] == "axis_setup":
            if not spoken:
                self.axes.accept(proposal[1], epoch)
            return
        if proposal[0] == "inspect":
            self.inspection_epoch = epoch
        if proposal[0] == "scan" and self.scan_chat.draft:
            if not spoken:
                self.scan_chat.accept(proposal[1])
            return
        if proposal[0] in MODES:
            if proposal[1] == state_key(self.host):
                self.alerts.configure(proposal[0])
            return
        resume = self.hands_free.isChecked()
        if proposal[0] not in STARTERS and proposal[0] != "connect" and not self.native.realtime:
            self.hands_free.setChecked(False)
            self.voice.stop()
            self.reset_mic()
        try:
            result = apply_action(self, *proposal[:2], proposal[3], proposal[4], spoken)
        except Exception:
            result = "Action failed. Check the app state before trying again."
        resume_actions = ("focus", "slower", "scan", "visit", "origin", "smart_edge", "smart_base",
                          "seek_edge", "seek_base", "inspect", "diagnose", "load", "second")
        if resume and not self.native.realtime and self.isVisible() and (self.travel.active or proposal[0] in resume_actions):
            self.hands_free.blockSignals(True)
            self.hands_free.setChecked(True)
            self.hands_free.blockSignals(False)
            self.host.sync_call_header()
            self.talk.setEnabled(False)
            self.reset_mic()
        if result:
            self.say(result)
        if epoch is not None and proposal[0] in ("connect", "load", "second", "focus", "slower", *STARTERS):
            data = snapshot(self.host)
            self.session.completed(epoch, "control_result", action=proposal[0],
                                   stage=data["stage"], detectors=data["models"],
                                   speeds=data.get("fast_and_slow_rev_s"),
                                   result=result if proposal[0] in ("connect", "focus", "slower") else None)
        if proposal[0] in STARTERS or proposal[0] in ("load", "second", "local_pick"):
            pipeline = self.host.A_Eye_Tab.pipeline
            path = pipeline.second_path if proposal[0] == "second" else pipeline.active_path
            if path:
                self.log.folder(Path(path).parent, "Active detector folder")
                if self.scan_chat.draft and proposal[0] == "local_pick" and path == self.lab.selected:
                    self.scan_chat.prepare(updated=self.scan_chat.draft.edit("current model"))
                elif not self.scan_chat.draft:
                    self.suggest("Check view", "Start scan", "List models")
        elif proposal[0] in ("colour", "neural", "review"):
            self.log.folder(library_root(), "Training reviews")
            self.log.folder(library_root() / "models", "Trained detectors")
        if proposal[0] == "connect" and self.host.autoscan_tab._controller_ready():
            self.suggest("Check axes", "Check view", "Start scan")
        if self.travel.active:
            if spoken and self.speak.isChecked():
                self.voice.speak("Moving.")
            self.next_listen = 0
        self.refresh()

    def capture(self, share, *, rgb=None):
        find = self.host.A_Eye_Tab
        if not share:
            if find.pipeline._model is None:
                return "Choose a model first."
            previous = find.worker
            self.last_check = None
            self.capture_context = self.view_key()
            find.check_current_window(done=self.inspected, failed=self.inspection_failed, rgb=rgb)
            if find.worker is previous:
                self.capture_context = None
                return "Capture failed. Check screen permissions."
            return "Checking locally…"
        if self.provider.currentIndex() == OFFLINE:
            return "Select a vision-capable model, or choose Check view locally."
        if not self.can_talk():
            return "Connect a provider first."
        if self.in_app and (self.native.realtime or self.native.busy):
            return "Ask the agent about the view directly, or wait until the current reply finishes."
        if not (self.model.currentData() or {}).get("vision", False):
            return "This chat model accepts text. Use the local detector or choose a vision model."
        rgb = self.host.image_frame_manager.get_screenshot()
        h, w = rgb.shape[:2]
        pix = QPixmap.fromImage(QImage(rgb.data, w, h, rgb.strides[0], QImage.Format_RGB888))
        identity = self.native.current()
        box = QMessageBox(self)
        box.setWindowTitle("Review image before sharing")
        box.setText("Send this one capture and recent chat to " + self.provider.currentText() + "?")
        box.setIconPixmap(pix.scaled(400, 320, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec_() != QMessageBox.Yes:
            return "Image not shared."
        if identity != self.native.current() or not self.model_ready() or self.native.busy or self.native.realtime:
            return "Chat changed. Image not shared."
        ok, image = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        if not ok:
            return "Could not encode the image."
        self.log.picture(rgb[:, :, ::-1].copy(), "Shared microscope view")
        if self.in_app:
            from base64 import b64encode
            self.native.ask("Describe this approved microscope frame and uncertainties. Advice only.",
                            observation=True, picture=b64encode(image.tobytes()).decode("ascii"))
            return
        if self._comparison != "supervised":
            self.history.append({"user": "Use this single approved microscope capture to answer my latest "
                                         "image question. If unspecified, describe candidates and uncertainty."})
        self.ask(image.tobytes())

    def recheck(self):
        find = self.host.A_Eye_Tab
        if not self.last_check or self.last_check[0] != self.view_key():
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
        self.capture_context = self.view_key()
        find.worker.done.connect(self.compared)
        find.worker.error.connect(find._on_inference_error)
        find.worker.error.connect(self.inspection_failed)
        find.worker.start()
        return "Rechecking the same pixels locally…"

    def compared(self, mask, image, stats):
        if not self.valid_result() or not self.last_check:
            return
        summary = self.last_check[1]
        spacing = max(1, summary["spacing_px"] // 2)
        summary["finer_spacing_px"] = spacing
        summary["finer_points"] = int(stats["filtered"])
        summary["finer_regions"] = candidate_count(mask, stats)
        message = (f"Same frame. At {summary['spacing_px']} px spacing, {summary['points']} matching points. "
                   f"At {spacing} px, {summary['finer_points']} points. ")
        if not summary["points"] and summary["finer_points"]:
            message += "Finer sampling found candidates in the preview."
        elif not summary["finer_points"]:
            message += "Check objective, illumination and substrate colour, then review this example for training."
        else:
            message += "Point counts depend on grid spacing. Compare locations, not totals."
        self.announce(message + " Scan settings unchanged.")
        self.log.picture(image, "Finer grid")

    def detector_key(self):
        find = self.host.A_Eye_Tab
        return (id(find.pipeline._model), id(find.pipeline.second_model), find._get_params(),
                find.pipeline.view, self.chat_generation)

    def view_key(self):
        return (state_key(self.host), self.travel.view_key(), self.detector_key())

    def schedule_check(self, job, area):
        scan = self.host.autoscan_tab
        if (not self.isVisible() or job.mc is not scan.mc() or not scan._controller_ready()
                or job.mc.revision != job.revision or area != self.travel.view_key()
                or job.check_after != self.detector_key()):
            self.announce("Move acknowledged. View, stage or detector changed. Check skipped.")
            return
        self.check_context = self.view_key()
        self.check_timer.start(500)
        self.line("App", "Move acknowledged. Waiting for the camera to settle…")

    def check_after_move(self):
        context, self.check_context = self.check_context, None
        scan = self.host.autoscan_tab
        if (not self.isVisible() or self.host.isMinimized() or not scan._controller_ready()
                or context != self.view_key() or self.travel.active):
            self.announce("View or stage changed. Check skipped.")
            return
        result = apply_action(self, "inspect", context[0])
        if result:
            self.line("App", result)

    def valid_result(self):
        expected, self.capture_context = self.capture_context, None
        if expected is None:
            return False
        if expected != self.view_key():
            self.last_check = None
            self.say("The view or detector changed during the check. Please check again.")
            return False
        return True

    def inspected(self, mask, image, stats):
        if not self.valid_result():
            return
        worker = self.sender()
        n = candidate_count(mask, stats)
        summary = dict(spacing_px=worker.ratio, points=int(stats["filtered"]), regions=n,
                       scan=self.host.autoscan_tab.scan_number)
        summary["frame_wh_px"] = [int(stats["w"]), int(stats["h"])]
        if stats.get("largest_bbox"):
            summary["largest_xywh_px"] = list(map(int, stats["largest_bbox"]))
        if "per_model" in stats:
            summary["matching_points_ab"] = list(map(int, stats["per_model"]))
            summary["overlap_points"] = int(stats["overlap"])
        self.last_check = (self.view_key(), summary, worker.image)
        message = field_summary(n, summary["points"])
        if "per_model" in stats:
            message += " Green is A, magenta is B, yellow is both."
        if self.native.busy:
            self.line("App", message)
        elif self.native.browser_speech and self.voice_motion.source():
            self.voice_motion.workflow.speak(message)
        else:
            self.announce(message)
        self.log.picture(image, "Find result")
        epoch, self.inspection_epoch = self.inspection_epoch, None
        self.session.completed(epoch, "detector_result", **summary)
        if not self.pending and not self.transport.job:
            self.suggest("Check again", "Missed flake", "Review plan" if self.scan_chat.draft else "Start scan")

    def inspection_failed(self, message):
        if self.valid_result():
            self.last_check = None
            self.say("Detector check failed. Check the model and capture size.")

    def scan_complete(self):
        scan = self.host.autoscan_tab
        if not scan.scan_counts:
            self.alerts.reset()
            self.records.reset()
            self.scan_chat.previous = None
            self.returns.clear()
            self.line("App", scan.scan_info.text())
            self.refresh()
            return
        if scan.scan_counts.get("maps"):
            self.line("App", scan.scan_counts["maps"])
        alerts = self.alerts.mode is not None
        if alerts:
            self.alerts.poll(finished=True)
        if self.isVisible():
            self.refresh()
        if self.isVisible() or alerts:
            self.report_scan("status", finished=True, quiet=alerts)
        self.records.reset()
        if self._comparison != "readings":
            self.scan_chat.completed()

    def report_scan(self, action, finished=False, quiet=False):
        scan = self.host.autoscan_tab
        counts = scan.scan_counts
        label = "column" if counts.get("vertical") else "row"
        preview = scan.latest_match or scan.latest_frame
        if action == "view_status":
            preview = scan.latest_frame
            if preview:
                r, field, _, regions, points = preview
                text = f"Last checked field in {label} {r}, field {field}. " + field_summary(regions, points)
            else:
                text = ("Waiting for the first detector result." if counts["detectors"]
                        else "No detector is active for this scan.")
        elif action in ("row_status", "previous_row"):
            text, row = row_summary(scan, action == "previous_row")
            if preview and preview[0] != row:
                preview = scan.latest_frame if scan.latest_frame and scan.latest_frame[0] == row else None
        elif action == "new_hits":
            text = extra_summary(scan, self.count_baseline)
            if self.count_baseline == (scan.scan_number, counts.get("candidate_regions", 0)):
                preview = scan.latest_frame
        else:
            text = describe(snapshot(self.host))
        if action == "status":
            last = scan.journal.read(counts)
            if last:
                text += " Elapsed " + duration(last.seconds) + "."
            elif scan.journal.session:
                text += " Duration " + duration(scan.journal.session[-1].seconds) + "."
            if finished and scan.journal.warning:
                text += " " + scan.journal.warning
        if counts and not finished and action in ("status", "new_hits"):
            self.count_baseline = (scan.scan_number, counts.get("candidate_regions", 0))
        if not finished:
            self.history.append({"assistant": text})
        if quiet:
            self.line("App", text)
            return
        self.announce(text)
        if preview and counts.get("detectors"):
            r, field, image, regions, _ = preview
            caption = "Latest match" if regions else "Last field"
            self.log.picture(image, f"{caption} · {label} {r}, field {field}")
        self.log.folder(scan.scan_folder, "Open scan folder")

    def show_folders(self):
        self.say("Here are the available local folders.")
        self.log.folder(self.host.autoscan_tab.scan_folder, "Scan results")
        find = self.host.A_Eye_Tab.pipeline
        folders = {PROJECT_ROOT: "Project", PROJECT_ROOT / "models/examples": "Bundled detectors",
                   library_root(): "Training reviews", library_root() / "models": "Trained detectors"}
        for path in (find.active_path, find.second_path):
            if path:
                folders.setdefault(Path(path).parent, "Loaded detector folder")
        for path, name in folders.items():
            self.log.folder(path, name)

    def shutdown(self):
        self.voice_motion.end()
        self.native.reset()
        self.instrument_link.close()
        self.codex_lab.reset()
        self.other_lab.reset()
        self.alerts.reset()
        self.cancel_followup()
        self.capture_context = None
        self.returns.clear()
        self.travel.stop()
        self.timer.stop()
        self.hands_free.setChecked(False)
        self.voice.stop()
        if self.voice.setup:
            self.voice.setup.kill()
            self.voice.setup.waitForFinished(1000)
        self.api_key = ""
        self.transport.close()
        self.last_check = None
        self.history.clear()
