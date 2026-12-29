"""Single-use local confirmation of a displayed XY route from final speech only."""
import re
import secrets
from threading import Event
from time import monotonic

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton

from .agent_actions import state_key
from .voice_routes import Permit, review
from .voice_setup import VoiceSetup
from .voice_line import FollowUps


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
        self.follow = FollowUps(self)
        self.button = QPushButton("Set up hands-free XY…")
        self.button.clicked.connect(self.setup)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.PlainText)
        self.notice.setStyleSheet("background:#fff2cd;color:#392b0d;padding:4px;")
        for widget in (self.button, self.notice):
            panel.layout_box.insertWidget(panel.layout_box.indexOf(panel.option_bar), widget)
            widget.hide()

    def source(self):
        p = self.p
        if not p.hands_free.isChecked() or not p.isVisible() or p.host.isMinimized():
            return None
        if p.native.realtime:
            bridge = p.native.browser_voice
            if not (p.native.browser_speech and bridge.live and not bridge.closed
                    and p.native.current() == p.native.identity):
                return None
            return bridge
        return p.voice

    def session(self):
        p = self.p
        source = self.source()
        axes = p.axes.active()
        mc = p.host.autoscan_tab.mc()
        if source and axes and mc and mc.connection_id is not None:
            return (source, p.native.current(), mc, mc.connection_id, mc.get_z(), axes, p.travel.view_key())

    def idle(self):
        p = self.p
        return (not modal() and not p.native.busy and not p.transport.job and not p.turn
                and not p.travel.active and not p.travel.smart.ticket and not p.check_timer.isActive()
                and not p.capture_context and not p.host.autoscan_tab.worker
                and not p.host.manual_tab.has_active_motion() and not p.host.autoscan_tab.has_active_jogging())

    def setup(self):
        if self.scope:
            self.end()
            return
        p = self.p
        identity = self.session()
        if not identity or not self.idle():
            p.line("App", "Connect the stage, check directions and start browser speech first. Wait for idle.")
            return
        key = state_key(p.host)
        mc = identity[2]
        start = mc.get_x(), mc.get_y()
        try:
            frame = p.host.image_frame_manager.get_screenshot()
        except Exception:
            frame = None
        dialog = VoiceSetup(p, start, frame)
        try:
            if (dialog.exec_() and dialog.enable.isEnabled() and dialog.confirm.isChecked()
                    and identity == self.session() and key == state_key(p.host) and self.idle()):
                self.arm([box.value() for box in dialog.distances], dialog.rgb)
        finally:
            dialog.deleteLater()

    def arm(self, distances, rgb):
        identity = self.session()
        if (not identity or self.scope or not self.idle() or len(distances) != 4 or not any(distances)
                or any(type(n) is not int or not 0 <= n <= 2**31-1 for n in distances)):
            return
        self.p.dismiss()
        self.p.returns.clear()
        self.follow = FollowUps(self)
        self.identity = identity
        self.rgb = rgb
        mc = identity[2]
        x, y = mc.get_x(), mc.get_y()
        left, right, down, up = distances
        self.scope = Permit(mc.connection_id, mc.get_z(), (x-left, y-down), (x+right, y+up),
                            monotonic()+600, Event())
        self.p.line("App", f"Hands-free XY on for 10 minutes. X {x-left} to {x+right}, Y {y-down} to {y+up}. "
                    "Ask naturally. Check each route and say the displayed code or say cancel.")
        self.refresh()

    def show(self, message):
        self.notice.setText(message)
        self.notice.setVisible(bool(message))
        if self.p.native.browser_speech:
            self.p.native.browser_voice.show_route(message)

    def clear(self):
        self.offer = self.route = self.code = None
        if self.notice.text():
            self.show("")

    def end(self, *, stop=True):
        if self.scope:
            self.scope.revoked.set()
            self.follow = FollowUps(self)
            self.scope = self.identity = self.rgb = None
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
            self.button.setText("Set up hands-free XY…")
            p.line("App", "Hands-free XY off.")
        self.button.hide()

    def valid(self):
        return (self.scope is not None and not self.scope.revoked.is_set()
                and monotonic() < self.scope.deadline and self.session() == self.identity)

    def refresh(self):
        p = self.p
        if not self.scope:
            enabled = bool(self.session())
            self.button.setText("Set up hands-free XY…" if enabled else "Hands-free XY · connect and check axes first")
            self.button.setEnabled(enabled)
            self.button.setVisible(bool(self.source()))
            return
        if not self.valid():
            self.end()
            return
        seconds = max(0, int(self.scope.deadline-monotonic()))
        self.button.setEnabled(True)
        self.button.setText(f"End hands-free XY · {seconds//60}:{seconds%60:02d}")
        self.button.show()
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
        code = str(1000 + secrets.randbelow(9000))
        while code in self.used:
            code = str(1000 + secrets.randbelow(9000))
        self.used.add(code)
        self.route, self.code = route, code
        # Never put the challenge in the chat, speech synthesis or model tools.
        self.show(route.label + "\nCheck path. Say “approve " + " ".join(code) + "” or “cancel”.")

    def completed(self, job):
        if self.scope:
            self.follow.completed(job)

    def heard(self, words):
        phrase = words.casefold().strip().rstrip(".!?")
        p = self.p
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
                folder.mkdir(parents=True, exist_ok=True)
                scan = p.host.autoscan_tab
                scan.start_scan(line=line, detector=line.detector, axes=axes, speed=line.speed,
                                permit=permit, smart_folder=str(folder))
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
