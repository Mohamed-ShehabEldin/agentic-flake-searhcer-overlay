"""Single-use local confirmation of a displayed XY route from final speech only."""
import re
import secrets
from threading import Event
from time import monotonic

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QComboBox, QHBoxLayout, QLabel, QPushButton, QWidget

from .agent_actions import apply_action, state_key
from .auto_axes import AxisCheck
from .motion_draft import DIRECTIONS, stage_values, stage_settings
from .voice_routes import Permit, review
from .voice_setup import VoiceSetup
from .spoken_setup import SpokenSetup
from .voice_workflow import Workflow
from .voice_line import FollowUps, shortcut, plan


DIGITS = "zero one two three four five six seven eight nine".split()


def approval(phrase):
    # Reject extra words, negation, partial codes and assistant-style narration.
    words = phrase.casefold().strip().rstrip(".!?").split()
    if not words or words[0] != "approve":
        return None
    digits = "".join(str(DIGITS.index(w)) if w in DIGITS else w for w in words[1:])
    return digits if re.fullmatch("[0-9]{4}", digits) else None


def modal():
    return QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None


class VoiceMotion:
    def __init__(self, panel):
        self.p = panel
        self.scope = self.identity = self.rgb = None
        self.offer = self.route = self.code = None
        self.used = set()
        self.direct = self.checking = False
        self.prefix = None
        self.follow = FollowUps(self)
        self.workflow = Workflow(self)
        self.spoken = SpokenSetup(self)
        self.port_question = self.connection_result = None
        self.button = QPushButton("Set up motion…")
        self.button.clicked.connect(self.setup)
        self.bar = QWidget()
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(0, 0, 0, 0)
        self.level = QComboBox()
        self.level.addItems(["Hands-free · Review", "Hands-free · Direct"])
        self.level.setCurrentIndex(1)
        self.level.setAccessibleName("Hands-free level")
        self.level.currentIndexChanged.connect(lambda: self.workflow.reset())
        self.level.setToolTip("Direct handles routine local tasks by voice. Review asks before detector changes and each route. Motion needs separate setup.")
        self.caption = QLabel("Microphone off")
        row.addWidget(self.level)
        row.addWidget(self.caption, 1)
        row.addWidget(self.button, 1)
        self.button.setMinimumWidth(0)
        self.button.hide()
        panel.layout_box.insertWidget(0, self.bar)
        self.notice_text = ""
        self.compact_hidden = []
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.PlainText)
        self.notice.setStyleSheet("background:#fff2cd;color:#392b0d;padding:4px;")
        panel.layout_box.insertWidget(panel.layout_box.indexOf(panel.option_bar), self.notice)
        self.notice.hide()

    def source(self, *, connection=False):
        p = self.p
        if p.policy.mode == "A" or not p.call_active() or not p.host.hands_free.isChecked():
            return None
        if not p.isVisible() and not (connection and p.host.manual_tab.isVisible()):
            return None
        if p.native.realtime:
            bridge = p.native.browser_voice
            if not (bridge and (bridge.speech or bridge.direct) and bridge.page and bridge.live and not bridge.closed and not bridge.reconnecting
                    and p.native.current() == p.native.identity):
                return None
            return bridge
        return p.voice

    def session(self):
        p = self.p
        source = self.source()
        axes = p.axes.active()
        mc = p.host.autoscan_tab.mc()
        if source and p.host.autoscan_tab._controller_ready() and mc.connection_id is not None:
            return (source, p.native.current(), mc, mc.connection_id, mc.get_z(), axes, p.travel.view_key(), stage_values(p.host))

    def idle(self, *, review=False):
        p = self.p
        # Help and application-owned sharing dialogs may keep a review alive,
        # but authorizing travel still requires an unobstructed, idle panel.
        return (not getattr(p.host.manual_tab, "_checking_port", False)
                and (review or not modal()) and (review or not p.native.busy) and not p.transport.job
                and (review or not p.turn)
                and not p.travel.active and not p.travel.smart.ticket and not p.check_timer.isActive()
                and not p.capture_context and not p.host.autoscan_tab.worker
                and not p.host.manual_tab.has_active_motion() and not p.host.autoscan_tab.has_active_jogging())

    def connection_status(self):
        from .agent_port import connection_summary
        stage = self.p.host.manual_tab
        if getattr(stage, "_checking_port", False):
            return "Checking the controller. No motion requested."
        if stage._controller_ready():
            return "Stage connected."
        if stage._controller_connected() or getattr(stage.motion_controller, "last_failure", ""):
            return "Stage unavailable. Position unknown. Check Stage before reconnecting."
        if self.connection_result and not self.connection_result.startswith(("Stage connected", "Checking")):
            return self.connection_result
        return connection_summary(getattr(stage.motion_controller, "connection_problem", ""))

    def active_port(self):
        """Only the current verified Windows port, never the picker, USB metadata or a saved path."""
        stage = self.p.host.manual_tab
        if not stage._controller_ready() or getattr(stage, "_checking_port", False):
            return None
        name = getattr(stage.motion_controller, "com_port", None)
        if isinstance(name, str) and re.fullmatch(r"COM[1-9][0-9]{0,3}", name, re.I):
            return name.upper()

    def connection_reading(self):
        port = self.active_port()
        if not port:
            return self.connection_status()
        axes = "Directions verified." if self.p.axes.active() else "Directions still unverified."
        return f"The stage controller matched the firmware greeting on {port}. {axes}"

    def instrument_question(self, phrase):
        """Compose read-only answers across clauses without opening a port or making a selection."""
        from .scan_memory import normalize
        words = normalize(phrase.replace("’", "'"))
        if (not re.search(r"\b(?:what|which|where|show|check|tell|confirm|verify|are|is|has|have|did|status)\b", words)
                or re.search(r"\b(?:load|select|switch|use|jog|connect|disconnect|start|open|remove|change|clear|recommend|should|could|would|why|how|explain|if|saved|previous)\b", words)):
            return None
        port = re.search(r"\b(?:port|com ?\d+|com (?:one|two|three|four|five|six|seven|eight|nine))\b", words)
        detector = (re.search(r"\b(?:detectors?|(?:find|cnn|detection) model|model (?:is )?(?:actually )?loaded)\b", words)
                    and re.search(r"\b(?:loaded|active|selected|using|enabled|current|set)\b", words)
                    and not re.search(r"\b(?:chatgpt|language|openai|voice|llm|gpt|claude)\b", words))
        motion = re.search(r"\b(?:moved|did (?:anything|the stage|it) move)\b", words)
        if port and not detector and not motion:
            return self.connection_question(phrase) or self.connection_reading()
        answers = []
        if port:
            answers.append(self.connection_reading())
        if detector:
            answers.append(self.workflow.detector_status())
        if motion and (port or detector or re.search(r"\b(?:stage|motors?|anything|controller)\b", words)):
            stage = self.p.host.manual_tab
            if self.p.instrument_link.moving():
                answers.append("A scan or motion task is active. Check Stage.")
            elif not stage._controller_ready():
                answers.append("Travel history is unavailable. Position unknown.")
            else:
                count = getattr(stage.motion_controller, "acknowledged_moves", None)
                if count is None:
                    answers.append("No verified movement history.")
                elif count:
                    answers.append("The controller acknowledged movement since connection.")
                else:
                    answers.append("No moves acknowledged since connection.")
        return " ".join(answers) or None

    def connection_question(self, phrase):
        # Status questions only. Never open a port, retry, move or arm a stage here.
        from .port_check import request_body
        text = request_body(phrase).rstrip("?")
        if re.fullmatch(r"(?:which|what) (?:com )?port(?: (?:is|are|did|do|has|was|were) .+)?"
                        r"|(?:check|verify|confirm|read|tell me) (?:the )?(?:stage |motor |controller )?(?:com )?port"
                        r"|(?:is|are) (?:the )?(?:stage|motors?|controller|we|it) (?:still )?connected", text):
            return self.connection_reading()
        match = re.fullmatch(
            r"(?:(?:are you (?:really )?sure|check|verify|confirm)(?: that)? )?"
            r"(?:(?:is|are) )?(?:(?:the )?(?:motor controller|stage|controller|motors?|it|we) )?"
            r"(?:(?:is|are) )?(?:connected )?(?:on )?com[ -]?([1-9][0-9]{0,3}|one|two|three|four|five|six|seven|eight|nine)", text)
        if not match or text.startswith("com"):
            return None
        port = self.active_port()
        if not port:
            return self.connection_reading()
        n = match[1]
        requested = "COM" + (str(DIGITS.index(n)) if n in DIGITS else n)
        return ("Yes. " if requested == port else "No. ") + self.connection_reading()

    def request_connection(self, words, *, spoken):
        """Only explicit local requests can open a saved or named port without a picker."""
        p = self.p
        if self.level.currentIndex() != 1 or not p.host.hands_free.isChecked():
            return False
        from .port_check import local_request, forget_port, request_body
        request = local_request(words)
        question, self.port_question = self.port_question, None
        if not request and spoken and question and re.fullmatch(
                r"com\s*(?:[1-9][0-9]{0,3}|one|two|three|four|five|six|seven|eight|nine)[.!]?",
                words.strip(), re.I):
            source, expiry, key = question
            if (source is self.source(connection=True) and monotonic() < expiry
                    and key == state_key(p.host) and not p.host.manual_tab._controller_connected()):
                request = local_request("connect " + words.strip())
        # A fresh Direct jog can prepare a known stage, but is never queued
        # or replayed after a reset. Do not reconnect a faulted session.
        jog = not request and re.fullmatch(
            r"(?:move|jog|go) (?:(?:the )?(?:stage|motors?) )?(up|down|left|right)", request_body(words))
        prepare = jog and p.host.autoscan_tab.mc() is None and not request_body(words).startswith("go ")
        if (spoken and jog and p.host.autoscan_tab.mc() is not None and self.source()
                and not self.scope and not self.spoken.pending and not p.pending and self.idle()
                and not p.axes.active()):
            p.line("You", words)
            answer = self.connection_reading() + " No move queued."
            if p.host.manual_tab._controller_ready():
                answer += " Say “check directions” to review the camera test."
            self.workflow.speak(answer)
            return True
        if not request and not prepare:
            return False
        action, port = request or ("connect", None)
        source = self.source(connection=True) if spoken else None
        tab = p.host.tab_widget.currentWidget()
        before = p.travel.cancel_count

        def current():
            return (self.level.currentIndex() == 1 and p.host.hands_free.isChecked()
                    and p.host.tab_widget.currentWidget() is tab and p.host.isVisible()
                    and not p.host.isMinimized() and p.travel.cancel_count == before
                    and (not spoken or (source is not None and self.source(connection=True) is source)))

        p.line("You", words)
        if not current() or not self.idle() or self.checking or self.scope or (not spoken and not p.isVisible()):
            status = "No connection attempted. Use Agent or Stage while the instrument is idle."
        elif action == "forget":
            try:
                forget_port()
                status = "Dedicated port preference cleared. Saved directions unchanged."
            except OSError:
                status = "Could not clear the dedicated port preference."
        elif p.host.autoscan_tab._controller_ready():
            status = "Stage already connected." + (" No port preference changed." if action == "remember" else "")
        else:
            p.cancel_followup()
            p.dismiss()
            self.connection_result = "Checking for a matching firmware greeting. No motion requested."
            p.line("App", self.connection_result)
            try:
                status = apply_action(p, "connect", state_key(p.host), select_ports=True,
                                      still_current=current, requested_port=port, automatic_only=True,
                                      remember=action == "remember")
                if prepare and p.host.autoscan_tab._controller_ready():
                    status += f" Say set up motion to check directions and travel before moving {jog[1]}. No move queued."
            except (OSError, RuntimeError, ValueError):
                status = "Connection failed. Check the stage and USB cable."
            p.refresh()
        if current():
            # Keep adapter names, serial identifiers and raw errors on this computer.
            if p.host.autoscan_tab._controller_ready():
                self.connection_result = "Stage connected. Connection does not establish axis directions."
            else:
                from .agent_port import connection_summary
                self.connection_result = connection_summary(status)
            if spoken and source and action == "connect":
                message = self.connection_reading() if self.active_port() else self.connection_result
                if prepare and p.host.autoscan_tab._controller_ready():
                    message += " No move queued. Say set up motion to check travel."
                p.native.speak_status(message)
            if spoken and not port and not p.host.manual_tab._controller_connected() and (
                    "Available ports include" in status or "firmware greeting" in status
                    or "could not verify" in status or "busy or access denied" in status):
                self.port_question = (source, monotonic()+45, state_key(p.host))
        if (not p.native.busy and ((spoken and source and self.source(connection=True) is source)
                                   or (not spoken and p.native.browser_speech and p.call_active()))):
            self.workflow.speak(status)
        else:
            p.line("App", status)
        return True

    def setup(self):
        if self.spoken.pending:
            self.spoken.clear()
            self.spoken.status = "Setup cancelled."
            self.refresh()
            return
        if self.scope:
            self.end()
            return
        p = self.p
        source = self.source()
        if source and self.idle() and not p.host.manual_tab._controller_connected():
            if self.level.currentIndex() == 1:
                self.request_connection("Connect stage", spoken=False)
            else:
                p.line("App", apply_action(p, "connect", state_key(p.host), select_ports=True,
                                          still_current=lambda: self.source() is source))
            return
        identity = self.session()
        if not identity or not self.idle():
            p.line("App", "XY setup needs an idle verified controller and active voice.")
            return
        key = state_key(p.host)
        mc = identity[2]
        start = mc.get_x(), mc.get_y()
        try:
            frame = p.host.image_frame_manager.get_screenshot()
        except Exception:
            frame = None
        try:
            dialog = VoiceSetup(p, start, frame)
        except ValueError as exc:
            p.line("App", str(exc))
            return
        try:
            if (dialog.exec_() and dialog.enable.isEnabled() and dialog.confirm.isChecked()
                    and identity == self.session() and key == state_key(p.host) and self.idle()):
                self.level.setCurrentIndex(dialog.level.currentIndex())
                self.arm([box.value() for box in dialog.distances], dialog.rgb,
                         minutes=dialog.minutes.value(), direct=dialog.level.currentIndex() == 1,
                         check=dialog.check)
        finally:
            dialog.deleteLater()

    def arm(self, distances, rgb, *, minutes=10, direct=False, check=None):
        identity = self.session()
        if (not identity or self.scope or not self.idle() or len(distances) != 4 or not any(distances)
                or any(type(n) is not int or not 0 <= n <= 2**31-1 for n in distances)):
            return
        if type(minutes) is not int or not 1 <= minutes <= 60:
            return
        if not identity[5]:
            if (not check or check != AxisCheck.for_stage(self.p.host)
                    or any(n < step for n, step in zip(distances[1::2], check.steps))):
                return
        elif check:
            return
        self.p.dismiss()
        self.p.returns.clear()
        self.level.setCurrentIndex(int(direct))
        self.level.setEnabled(False)
        self.caption.hide()
        self.direct = direct
        self.prefix = str(10 + secrets.randbelow(90)) if direct else None
        self.checking = bool(check)
        self.follow = FollowUps(self)
        self.identity = identity
        self.rgb = rgb
        mc = identity[2]
        x, y = mc.get_x(), mc.get_y()
        left, right, down, up = distances
        self.scope = Permit(mc.connection_id, mc.get_z(), (x-left, y-down), (x+right, y+up),
                            monotonic()+60*minutes, Event(), adaptive=direct)
        self.p.line("App", f"Hands-free XY for {minutes} min. X {x-left} to {x+right}, Y {y-down} to {y+up}. "
                    + ("Use the prefix on the XY button for direct commands. Other routes need a code."
                       if direct else "Ask naturally. Check the route and say its code or cancel."))
        if check:
            p = self.p
            current = lambda: state_key(p.host)
            permit = self.scope.restrict((x, y), check.steps)
            p.line("App", check.description() + ". " + p.travel.start(
                current(), current, (), check.speed, permit=permit, axis_check=check))
            if not p.travel.active:
                self.end()
                return
        self.refresh()

    def show(self, message):
        self.notice_text = message
        self.fit_notice()
        self.notice.setVisible(bool(message))
        if self.p.native.browser_voice and self.p.native.realtime:
            self.p.native.browser_voice.show_route(message)

    def fit_notice(self):
        p, text = self.p, self.notice_text
        compact = bool(text and p.height() < 530)
        if compact and not self.compact_hidden:
            for widget in (p.provider, p.account, p.clear, p.model, p.effort, p.offline_btn, self.bar):
                if not widget.isHidden():
                    widget.hide()
                    self.compact_hidden.append(widget)
        elif not compact and self.compact_hidden:
            for widget in self.compact_hidden:
                widget.show()
            self.compact_hidden.clear()
        if compact and self.spoken.pending:
            # The full summary remains in the scrollable chat and the browser.
            review = self.spoken.pending
            seconds = max(0, int(review.expires-monotonic()))
            x, _, y, _ = review.distances
            check = review.check.description() + "\n" if review.check else ""
            text = f"X ±{x:,} · Y ±{y:,} steps · {seconds}s\n" + check + text.split("\n")[-1]
        if self.notice.text() != text:
            self.notice.setText(text)

    def clear(self):
        self.offer = self.route = self.code = None
        if self.notice.text() and not self.spoken.pending:
            self.show("")

    def end(self, *, stop=True):
        self.port_question = None
        self.spoken.status = "Motion setup ended."
        self.p.policy.context = self.p.policy.detectors = None
        self.spoken.clear()
        self.workflow.reset()
        if self.scope:
            self.scope.revoked.set()
            self.follow = FollowUps(self)
            self.scope = self.identity = self.rgb = self.prefix = None
            self.direct = self.checking = False
            p = self.p
            if p.travel.smart.voice_permit:
                p.travel.smart.cancel()
            if stop and getattr(p.travel.active, "voice_permit", None):
                p.travel.stop()
            if stop and getattr(p.host.autoscan_tab.worker, "voice_permit", None):
                p.host.autoscan_tab.stop_scan()
            if p.pending and (p.pending is self.offer or p.pending[0] == "voice_line"):
                p.dismiss()
            self.clear()
            self.show("")
            self.button.setText("Set up motion…")
            p.line("App", "Hands-free XY off.")
        self.button.hide()
        self.caption.show()
        self.level.setEnabled(True)

    def update_caption(self):
        p = self.p
        self.caption.setText("Voice active" if p.hands_free.isChecked() else
                             "Start with waveform" if p.host.hands_free.isChecked() else "Hands-free off")

    def valid(self):
        return (self.scope is not None and not self.scope.revoked.is_set()
                and monotonic() < self.scope.deadline and self.session() == self.identity)

    def refresh(self):
        p = self.p
        if self.spoken.pending and not self.spoken.current():
            expired = monotonic() >= self.spoken.pending.expires
            if expired:
                self.spoken.expire()
                notice = "Clearance expired. No movement started by this review. Say “check directions” for a new review."
                p.native.speak_status(notice)
                self.workflow.speak(notice)
            else:
                self.spoken.clear()
                self.spoken.status = "Setup changed. Clearance cancelled."
                p.line("App", self.spoken.status + " No movement started by this review.")
        if self.spoken.pending:
            seconds = max(0, int(self.spoken.pending.expires-monotonic()))
            self.fit_notice()
            self.button.setToolTip("Cancel this setup. The call stays open.")
            self.button.setText(f"Cancel setup · {seconds}s")
            self.button.setEnabled(True)
            self.button.show()
            self.caption.hide()
            return
        if not self.scope:
            enabled = bool(self.session())
            self.button.setText("Set up motion…" if enabled else "Connect stage")
            self.button.setToolTip("Direct checks eligible USB adapters on Connect or a first jog request. "
                                   "Opening a port may reset it. No motor commands during connection.")
            self.button.setEnabled(self.idle())
            listening = bool(self.source())
            self.update_caption()
            self.caption.setVisible(not listening)
            self.button.setVisible(listening)
            return
        if not self.valid():
            self.end()
            return
        self.button.setEnabled(True)
        status = (" · Checking" if self.checking else
                  f" · Stage {self.prefix}" if self.direct else "")
        self.button.setText("End XY" + status)
        self.button.setToolTip("Ends motor access only. Conversation stays on.")
        self.button.show()
        if self.checking:
            return
        if self.offer is not p.pending:
            self.clear()
        if not p.pending or not self.idle() or self.offer is not None:
            return
        if p.pending[2] <= monotonic() or state_key(p.host) != p.pending[1]:
            return
        self.offer = p.pending
        try:
            route = review(p, self.offer, self.scope, self.rgb)
            if route is None:
                return
            route.verify_capture(p)
        except (ValueError, OSError, RuntimeError) as exc:
            self.show("No voice approval. " + str(exc))
            return
        if len(self.used) >= 9000:
            self.end()
            return
        code = self.new_code()
        self.route, self.code = route, code
        # Keep approval digits out of speech synthesis, chat and model tools.
        self.show(route.label + "\nCheck path. Say “approve " + " ".join(code) + "” or “cancel”.")

    def new_code(self):
        if len(self.used) >= 9000:
            self.end()
            raise ValueError("Start a fresh session.")
        code = str(1000 + secrets.randbelow(9000))
        while code in self.used:
            code = str(1000 + secrets.randbelow(9000))
        self.used.add(code)
        return code

    def completed(self, job):
        if not self.scope:
            return
        if job.axis_check:
            if (not self.checking or not self.valid() or not job.ok or not job.measured_axes
                    or job.halt.is_set() or job.revision != job.mc.revision
                    or job.voice_permit.revoked is not self.scope.revoked):
                job.result += " No camera mapping applied."
                self.end()
                return
            axes = self.p.axes
            axes.cancel()
            axes.binding, axes.mapping, axes.anchor = job.start_connection, job.measured_axes, None
            self.identity = self.session()
            self.spoken.status = "Camera check complete. " + axes.mapping.describe()
            self.checking = False
            self.refresh()
        elif job.voice_permit and (not job.ok or job.halt.is_set()):
            self.end()
        else:
            self.follow.completed(job)

    def direct_command(self, prefix, words):
        """Local final speech only. No proposals, compound phrases or queueing."""
        p = self.p
        if (not self.direct or prefix != self.prefix or not self.valid() or self.checking
                or not self.idle() or p.pending or self.follow.waiting):
            raise ValueError("Check the direct prefix and wait for idle. Cancel any previous request.")
        key = state_key(p.host)
        command, side = shortcut(words) or ("", "")
        if command not in ("direction", "frame", "leg", "line"):
            raise ValueError("Use a direction, keep going, move by frame or scan to the end of the line.")
        steps = 0
        side = side or self.follow.previous()
        if not side:
            raise ValueError("Include a direction in your command.")
        if command == "direction":
            raw, _ = p.axes.active().command(*DIRECTIONS[side])
            n = stage_settings(p.host)[raw]["steps"]
            if not float(n).is_integer() or not 1 <= n <= 6000:
                raise ValueError("Set a whole Stage increment within 1 to 6,000.")
            steps, command = int(n), "leg"
        elif command == "line":
            command = getattr(p.scan_chat.draft, "boundary", "base")
            if command not in ("edge", "base"):
                raise ValueError("Choose a line boundary first.")
        line = plan(p, self.scope, side, command, self.follow.detect,
                    min(1., self.follow.factor), self.rgb, steps)
        offer = ("voice_line", key, monotonic()+5, line, 0)
        route = review(p, offer, self.scope, self.rgb)
        route.verify_capture(p)
        if (not self.valid() or not self.idle() or p.pending or monotonic() >= offer[2]
                or key != state_key(p.host)):
            raise ValueError("Stage or view changed.")
        p.line("App", route.label)
        self.dispatch(offer, route)

    def heard(self, words):
        phrase = words.casefold().strip().rstrip(".!?")
        p = self.p
        p.native.voice_image_ready = False
        self.workflow.begin(words)
        if phrase in ("stop sharing", "stop sharing images", "stop sharing my screen", "stop sharing screenshots"):
            p.native.stop_sharing()
            return True
        if phrase in ("enable screenshot sharing", "allow screenshots", "resume screen sharing"):
            p.native.enable_voice_images()
            return True
        reference = p.policy.detector_reference(phrase)
        if reference:
            words = reference
        nav = re.fullmatch(r"(?:show|open|go to|switch to|return to) (?:the )?(stage|find|train|training|scan|agent)(?: tab| panel)", phrase)
        if nav and p.policy.mode != "A" and p.call_active() and p.host.hands_free.isChecked():
            if self.idle() and not p.pending:
                tab = {"stage":p.host.manual_tab, "find":p.host.A_Eye_Tab, "train":p.host.ai_tab,
                       "training":p.host.ai_tab, "scan":p.host.autoscan_tab, "agent":p}
                p.host.tab_widget.setCurrentWidget(tab[nav[1]])
                self.workflow.speak(nav[1].capitalize()+" tab.")
            else:
                p.line("App", "Finish or cancel the current task before switching tabs.")
            return True
        if phrase in ("mute replies", "mute your voice", "text replies only", "turn off spoken replies",
                      "unmute replies", "speak replies", "turn on spoken replies", "read replies aloud"):
            enabled = phrase in ("unmute replies", "speak replies", "turn on spoken replies", "read replies aloud")
            (p.call_speak if p.native.realtime else p.speak).setChecked(enabled)
            p.line("App", "Spoken replies on." if enabled else "Text replies only. Still listening.")
            return True
        if p.policy.mode == "A":
            return False
        if p.policy.context and phrase not in ("left", "right", "up", "down"):
            p.policy.context = None
        try:
            reviewing = bool(self.spoken.pending)
            result = self.spoken.handle(words)
        except (ValueError, OSError, RuntimeError) as exc:
            self.spoken.clear()
            result = str(exc) if isinstance(exc, ValueError) else "Setup failed. Check Stage."
        if result is not None:
            if reviewing or self.spoken.pending or self.spoken.expired_context:
                # Keep challenge responses out of the log and use native call
                # audio for the verified app result, never a second user turn.
                if "clearance" not in phrase and not any(c.isdigit() for c in phrase):
                    p.line("You", words)
                p.native.speak_status(result)
            self.workflow.speak(result)
            return True
        bridge = p.native.browser_voice
        live = bridge and bridge.managed and bridge.direct and bridge.local_turn
        question = phrase
        if live and bridge.reading_subject:
            from .scan_memory import normalize
            follow = normalize(phrase)
            previous = bridge.reading_subject
            if (re.fullmatch(r"(?:and )?(?:is there|do we have|what about) (?:a |the )?second (?:one|detector)"
                             r"(?: check the (?:application|app))?", follow)
                    and re.search(r"\b(?:detectors?|model)\b", previous)):
                question = "which detector is loaded"
            elif follow in ("check the application", "check the app", "please verify", "are you sure"):
                question = previous
        answer = self.instrument_question(question) or self.connection_question(question)
        if live and answer:
            p.line("You", words)
            if not bridge.readings or answer != bridge.readings[-1][1]:
                p.line("App", answer)
            if p.call_speak.isChecked():
                bridge.queue_reading(question, answer)
            return True
        if answer or phrase.replace("’", "'").rstrip("?!.,") in (
                "why it's not connected", "why isn't it connected", "why is it not connected",
                "why didn't it connect", "why isn't the stage connected", "why did the connection fail",
                "why is the stage offline", "check the stage connection", "connection status"):
            p.line("You", words)
            answer = answer or self.connection_reading()
            p.native.speak_status(answer)
            self.workflow.speak(answer)
            return True
        if self.request_connection(words, spoken=True):
            return True
        if self.scope and not self.checking and self.source() and p.policy.shortcut(phrase):
            return True
        if (not self.checking and self.source() and not modal() and not p.native.busy
                and not p.transport.job and not p.turn and self.workflow.hear(words)):
            return True
        if self.scope and phrase in ("cancel", "cancel that", "cancel motion", "cancel scan"):
            self.follow.waiting = None
            if p.travel.active or p.host.autoscan_tab.worker or p.travel.smart.ticket:
                p.stop_scan()
            else:
                p.dismiss()
                if p.native.busy:
                    p.native.cancel_reply()
                p.line("App", "Cancelled.")
            return True
        direct = re.fullmatch(r"stage\s+([0-9](?:\s*[0-9])*)[,.]?\s+(.+)", phrase)
        if direct:
            try:
                self.direct_command("".join(direct[1].split()), direct[2])
            except (ValueError, OSError, RuntimeError) as exc:
                p.line("App", "Direct request declined. " + str(exc))
            return True
        if self.checking:
            return True
        if not re.match(r"^approve\b", phrase) or (not self.code and approval(words) is None):
            if self.valid() and self.follow.hear(words):
                return True
            if self.code:
                p.dismiss()
            return False
        if not self.scope:
            return True
        offer, route, code = self.offer, self.route, self.code
        current = p.pending is offer
        self.clear()
        if current:
            p.dismiss()
        if (not code or not current or approval(words) != code or not self.valid() or not self.idle()
                or monotonic() >= offer[2] or state_key(p.host) != offer[1]):
            p.line("App", "Approval did not match a current route. No motion. Request a new review.")
            return True
        try:
            fresh = review(p, offer, self.scope, self.rgb)
            if (not fresh or fresh.label != route.label or fresh.permit != route.permit
                    or fresh.chip != route.chip or fresh.binding is not route.binding):
                raise ValueError("The route changed.")
            fresh.verify_capture(p)
            if (not self.valid() or not self.idle() or monotonic() >= offer[2]
                    or state_key(p.host) != offer[1]):
                raise ValueError("Review expired or settings changed.")
            self.dispatch(offer, fresh)
        except (ValueError, OSError, RuntimeError) as exc:
            p.line("App", "Voice review ended. " + str(exc))
        return True

    def dispatch(self, offer, route):
        p = self.p
        action, key, _, args, number = offer
        permit = route.permit
        current = lambda: state_key(p.host)
        if action == "voice_line":
            line = args
            axes = p.axes.active()
            if line.scan:
                from .quick_scan import new_destination
                folder = new_destination()
                from .scan_files import prepare_folder
                created_root = prepare_folder(folder)
                scan = p.host.autoscan_tab
                scan.start_scan(line=line, detector=line.detector, axes=axes, speed=line.speed,
                                permit=permit, smart_folder=str(folder), created_root=created_root)
                p.say(scan.scan_info.text())
                if scan.worker:
                    p.log.folder(scan.scan_folder, "Open scan folder")
            elif line.mode == "frame":
                p.say(p.travel.start(key, current, (), line.speed, permit=permit, line=(line, axes)))
            else:
                raw, steps = line.motor(axes)
                mc = p.host.autoscan_tab.mc()
                target = (mc.get_x() + (steps if raw == "X" else 0),
                          mc.get_y() + (steps if raw == "Y" else 0), line.speed)
                p.say(p.travel.to_counts(key, target, current, permit))
        elif action == "axis_setup":
            p.axes.accept(key, p.session.approved(offer), permit=permit, search=route.search)
        elif action == "scan":
            p.scan_chat.accept(key, permit=permit, smart_plan=route.chip)
        elif action in ("seek_edge", "seek_base"):
            scan = p.host.autoscan_tab
            draft = p.scan_chat.fresh()
            draft.destination.mkdir(parents=True, exist_ok=True)
            scan.start_scan(smart=route.chip, speed=draft.sx, axes=draft.axes,
                            smart_folder=str(draft.destination), permit=permit)
            p.say(scan.scan_info.text())
        elif action == "smart_adjust":
            check, shift, steps, matrix = args
            p.travel.smart.begin(check, (shift, steps, .1, matrix), permit=permit)
        elif action == "raw_xy":
            p.say(p.travel.to_counts(key, args, current, permit))
        elif action in ("visit", "smart_visit", "origin"):
            p.say(p.travel.revisit(key, number, current, True, action == "smart_visit", permit=permit))
