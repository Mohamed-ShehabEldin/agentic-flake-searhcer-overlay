"""One-call voice signaling for signed-in Codex. The browser handles media."""
import json
from pathlib import Path
import re
import secrets
from time import monotonic


from PyQt5.QtCore import QObject, QTimer, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtNetwork import QHostAddress, QTcpServer

from .provider_controls import CHATGPT, PROVIDERS


def failure_message(bridge, kind, detail):
    # Classify only. A service response can contain a session URL or credentials.
    phase = ("during audio" if bridge.live else "after the audio answer" if bridge.answer
             else "during call setup")
    message = str(detail).lower()
    status = re.search(r"\b(?:http(?:/\d(?:\.\d)?)?|status(?: code)?)[\s:=]+([45]\d\d)\b", message)
    code = int(status[1]) if status else 0
    if "websocket" in message or "sideband" in message:
        reason = "The live event connection failed."
    elif "api key" in message or "api_key" in message:
        reason = "The service requested an API key. No key was supplied."
    elif code == 401:
        reason = "The voice service rejected authentication."
    elif code == 403 or "not authorized" in message:
        reason = "The voice service denied this request."
    elif code == 429 or "rate_limit" in message:
        reason = "The voice service reported a usage limit."
    elif code >= 500:
        reason = "The voice service or a gateway returned a server error."
    elif "model" in message and any(x in message for x in ("unsupported","not found","not available")):
        reason = "The live model is unavailable."
    elif "sdp" in message:
        reason = "The audio offer was rejected."
    elif code in (400, 404, 422):
        reason = "The voice endpoint rejected the live request."
    elif any(x in message for x in ("timeout", "connection failed", "timed out", "dns", "tls")):
        reason = "The voice connection failed or timed out."
    else:
        reason = "The session closed." if kind == "closed" else "No specific cause was reported."
    suffix = f" (HTTP {code})" if code else ""
    return f"ChatGPT live audio unavailable {phase}{suffix}. {reason} Choose Browser speech under Shortcuts → Voice and dictation."


class BrowserVoice(QObject):
    """Only accept a single page on loopback. No account data or tools in the page."""
    def __init__(self, runtime):
        super().__init__(runtime)
        from PyQt5.QtWebSockets import QWebSocketServer
        self.runtime = runtime
        self.provider = runtime.panel.provider.currentIndex()
        self.workspace = self.current_workspace()
        self.direct = self.provider == CHATGPT and runtime.panel.voice.waveform_mode(runtime.panel) == "live"
        self.http = QTcpServer(self)
        self.ws = QWebSocketServer("Agentic", QWebSocketServer.NonSecureMode, self)
        self.http.newConnection.connect(self.serve)
        self.ws.newConnection.connect(self.connect_page)
        self.token = secrets.token_urlsafe(32)
        self.page = self.offer = self.answer = None
        self.sent = False
        self.speech = self.reconnecting = False
        self.local_turn = False
        self.managed = runtime.panel.policy.mode != "A" and self.provider == CHATGPT
        self.allow_answer = False
        self.speaker = None
        self.answer_ids = set()
        self.receipt_sent = False
        self.readings = []
        self.reading_subject = None
        self.menu_prompt = None
        self.reading_until = 0.
        self.reading_timer = QTimer(self)
        self.reading_timer.setSingleShot(True)
        self.reading_timer.timeout.connect(self.flush_readings)
        self.completed = set()
        from .live_transcript import LiveTranscript
        self.transcript = LiveTranscript()
        self.paused = False
        self.correction = None
        self.utterance = 0
        self.audio_problem = None
        self.started = self.live = self.closed = False

    def current_workspace(self):
        host = self.runtime.panel.host
        scan, tabs = host.autoscan_tab, host.tab_widget
        mc = scan.mc()
        # The connection token stays local. A reconnect at the same counts
        # still represents a new coordinate reference.
        return (tabs.tabText(tabs.currentIndex()), scan._controller_ready(),
                getattr(mc, "connection_id", None), scan.scan_number, bool(scan.worker))

    def contextualize(self, words):
        current = self.current_workspace()
        if self.workspace == current and current[0] == "Agent":
            return words
        tab, ready, ref, _, scanning = current
        changed = ref is not self.workspace[2]
        self.workspace = current
        return (f"App state: tab {tab}, stage {'ready' if ready else 'offline or uncertain'}, "
                f"scan {'active' if scanning else 'idle'}. "
                + ("Stage reference changed. " if changed else "")
                + "Use fresh readings. This is not an approval.\nUser message:\n" + words)

    def open(self):
        if not self.http.listen(QHostAddress.LocalHost) or not self.ws.listen(QHostAddress.LocalHost):
            raise OSError("Local voice bridge unavailable")
        self.origin = f"http://127.0.0.1:{self.http.serverPort()}"
        self.html = (Path(__file__).parent / "ui" / "voice.html").read_bytes().replace(
            b"__BRIDGE__", f"ws://127.0.0.1:{self.ws.serverPort()}".encode())
        self.html = self.html.replace(b"__PROVIDER__", PROVIDERS[self.provider].encode())
        self.html = self.html.replace(b"__LIVE_AVAILABLE__", b"true" if self.provider == CHATGPT else b"false")
        self.expert = self.runtime.panel.host.expert.isChecked()
        self.html = self.html.replace(b"__EXPERT__", b"true" if self.expert else b"false")
        self.html = self.html.replace(b"__DIRECT__", b"true" if self.direct else b"false")
        self.html = self.html.replace(b"__MANAGED__", b"true" if self.managed else b"false")
        if not QDesktopServices.openUrl(QUrl(self.origin + "/#" + self.token)):
            raise OSError("Could not open browser")

    def serve(self):
        client = self.http.nextPendingConnection()
        client.setReadBufferSize(8192)
        client.disconnected.connect(client.deleteLater)
        timer = QTimer(client)
        timer.timeout.connect(client.abort)
        timer.start(3000)

        def reply():
            if b"\r\n\r\n" not in bytes(client.peek(8192)):
                return
            lines = bytes(client.readAll()).split(b"\r\n")
            if (self.closed or lines[0] != b"GET / HTTP/1.1" or
                    b"host: " + self.origin[7:].encode() not in [line.lower() for line in lines]):
                client.abort()
                return
            client.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                         b"Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                         b"X-Frame-Options: DENY\r\nPermissions-Policy: camera=(), microphone=(self)\r\n"
                         b"Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; "
                         b"style-src 'unsafe-inline'; media-src blob:; connect-src ws://127.0.0.1:"
                         + str(self.ws.serverPort()).encode() + b"; frame-ancestors 'none'; base-uri 'none'\r\n"
                         b"Connection: close\r\n\r\n" + self.html)
            client.disconnectFromHost()

        client.readyRead.connect(reply)
        reply()

    def connect_page(self):
        peer = self.ws.nextPendingConnection()
        peer.setParent(self)
        peer.disconnected.connect(peer.deleteLater)
        if self.closed or self.page or peer.origin() != self.origin:
            peer.abort()
            return
        peer.setMaxAllowedIncomingMessageSize(65536)
        peer.textMessageReceived.connect(lambda data: self.receive(peer, data))
        peer.disconnected.connect(self.disconnected)

    def disconnected(self):
        if not self.closed and self.sender() is self.page:
            self.page = None
            self.runtime.end_voice()

    def receive(self, peer, data):
        if self.closed:
            return
        if peer is not self.page:
            if self.page or not secrets.compare_digest(data.encode(), self.token.encode()):
                peer.abort()
                return
            self.page = peer
            self.http.close()
            self.ws.close()
            peer.sendTextMessage("ready")
            name = self.runtime.panel.voice.browser_voice_name
            if name and not self.direct:
                peer.sendTextMessage(json.dumps(dict(preferredVoice=name)))
            return
        r = self.runtime
        if data == "stage-stop" and self.live:
            r.panel.stop_scan()
        elif data == "reply-disconnected" and self.managed and self.speaker:
            r.fail("ChatGPT Live reply audio disconnected. Check the Agent panel for the latest result.")
        elif data == "end":
            r.end_voice()
        elif r.current() != r.identity or not r.panel.hands_free.isChecked():
            r.end_voice()
        elif data in ("audio-missing", "audio-blocked", "audio-failed", "audio-playing", "audio-ready"):
            panel = r.panel
            if not panel.call_speak.isChecked() and self.live:
                return
            if data in ("audio-playing", "audio-ready"):
                panel.playback.setText("Speaking…" if data == "audio-playing" else "Call audio")
                self.audio_problem = None
            elif self.audio_problem != data:
                self.audio_problem = data
                panel.playback.setText("Check audio")
                panel.line("App", {
                    "audio-missing": "No local reply voice found. Check installed speech voices. Replies remain in chat.",
                    "audio-blocked": "Click Enable sound in the browser voice tab once to hear replies. Your call stays open.",
                    "audio-failed": "Playback failed. Check the audio output device and browser tab.",
                }[data])
        elif data.startswith("voice ") and not self.direct and len(data) <= 260:
            r.panel.voice.browser_voice_name = data[6:]
        elif data == "browser" and not self.direct and not self.offer and not self.live:
            self.speech = True
            r.deadline = None
            self.live = True
            if not r.panel.call_speak.isChecked():
                self.set_output(False)
            r.timer.stop()
            r.busy = False
            r.panel.busy(False)
            r.panel.voice_motion.refresh()
            r.enable_voice_images()
            r.panel.voice_status("Browser speech · microphone on · tap waveform to end")
        elif not self.live and data.startswith("startup-"):
            reason = {"network": "Browser speech could not reach its recognition service.",
                      "not-allowed": "Browser microphone permission denied.",
                      "service-not-allowed": "Browser speech service blocked.",
                      "audio-capture": "Browser could not open the microphone."}.get(
                          data[8:], "The browser could not start listening.")
            r.fail(reason + " Type in Agent or check the voice tab.")
        elif self.speech and data.startswith("paused-"):
            self.reconnecting = self.paused = True
            self.correction = None
            r.panel.voice_motion.end()
            r.panel.preview_speech("")
            reason = {"network": "Speech network interrupted", "timeout": "Microphone restart timed out",
                      "not-allowed": "Microphone permission denied", "service-not-allowed": "Speech service blocked",
                      "language-not-supported": "Recognition language unavailable", "audio-capture": "Microphone unavailable",
                      "interruptions": "Listening repeatedly interrupted"}.get(data[7:], "Microphone paused")
            r.panel.line("App", reason + ". You can type here. Use Resume microphone in the voice tab to talk again.")
            r.panel.reset_mic()
        elif self.live and data == "listening-gap":
            self.interrupt_output()
            self.completed.update(r.segments)
            self.transcript.gap()
            self.local_turn = False
            r.stop_sharing(reason="Listening interrupted")
            r.segments.clear()
            r.live_question = None
            self.reconnecting = True
            self.correction = None
            r.panel.voice_motion.end()
            r.panel.preview_speech("")
            r.panel.voice_status("Listening interrupted · reconnecting. Motion access off.")
        elif self.live and data == "listening-resumed" and self.reconnecting:
            self.reconnecting = self.paused = False
            r.segments.clear()
            r.panel.voice_status(("Live" if self.direct else "Browser speech") + " · microphone on · tap waveform to end")
        elif self.speech and data.startswith(("draft ", "final ")):
            if self.reconnecting:
                return
            kind, words = data.split(" ", 1)
            if len(words) > 2000:
                r.fail("Speech was too long. Try a shorter phrase.")
                return
            if kind == "draft":
                r.panel.preview_speech(words)
                return
            r.panel.preview_speech("")
            self.heard(words.strip())
        elif (self.sent and self.direct and self.managed and not self.live and not self.speaker
              and data.startswith("speaker v=0\r\n")):
            from .live_speaker import LiveSpeaker
            self.speaker = LiveSpeaker(self, data[8:])
            self.speaker.start()
        elif data == "live" and self.started and self.answer and not self.live:
            self.live = True
            self.set_output(r.panel.call_speak.isChecked())
            r.timer.stop()
            r.busy = False
            r.panel.busy(False)
            r.enable_voice_images()
            r.panel.voice_status("Live · microphone on · tap waveform to end")
            r.panel.voice_motion.refresh()
        elif self.provider == CHATGPT and data.startswith("v=0\r\n") and not self.offer and not self.speech:
            self.direct = True
            self.offer = data
            r.start_webrtc(data)
        else:
            r.fail("Voice link ended. Check the browser microphone and audio connection.")

    def heard(self, words):
        r = self.runtime
        if not words or self.closed or not self.speech:
            return
        p = r.panel
        if words.casefold().strip(" .!?") in ("stop listening", "end voice", "end conversation", "end chat"):
            r.end_voice()
            return
        if p.requests_stop(words):
            p.stop_scan()
            return
        if r.current() != r.identity or not p.hands_free.isChecked() or not p.model_ready():
            r.end_voice()
            return
        if p.voice_motion.heard(words):
            return
        r.voice_image_ready = bool(r.voice_images())
        if r.busy:
            self.correction = words
            if not r.cancelling and (r.turn or r.claude):
                r.cancel_reply()
            return
        p.line("You", words)
        r.ask(words)

    def queue_reading(self, phrase, answer):
        """Only read-only status questions can span several transcript segments."""
        # Speech has a delivery deadline. The subject of the last question
        # survives playback and transcription latency, never its answer.
        self.reading_subject = phrase
        self.readings = self.readings[-3:] + [(phrase, answer)]
        self.reading_until = monotonic() + 6
        self.reading_timer.start(3500)

    def queue_menu(self, catalog, message):
        # The method or objective may follow as another transcript segment.
        self.forget_readings()
        self.menu_prompt = catalog, message
        self.reading_until = monotonic() + 6
        self.reading_timer.start(3500)

    def flush_readings(self):
        self.reading_timer.stop()
        questions, self.readings = self.readings, []
        menu, self.menu_prompt = self.menu_prompt, None
        if (self.closed or self.reconnecting or not self.local_turn
                or monotonic() > self.reading_until or self.runtime.browser_voice is not self):
            return
        # Reread the current state. Never concatenate text into a command.
        voice = self.runtime.panel.voice_motion
        if menu and menu[0] is voice.workflow.catalog:
            self.runtime.speak_status(menu[1])
            return
        answers = []
        for question, _ in questions:
            answer = voice.instrument_question(question) or voice.connection_question(question)
            if answer and answer not in answers:
                answers.append(answer)
        if answers:
            self.runtime.speak_status(" ".join(answers))

    def forget_readings(self):
        self.reading_subject = None
        self.readings.clear()

    def interrupt_output(self, *, next_input=False):
        if not (self.direct and self.managed):
            return
        self.reading_timer.stop()
        self.menu_prompt = None
        if not next_input:
            self.forget_readings()
        elif monotonic() > self.reading_until:
            self.readings.clear()
        self.allow_answer = False
        self.answer_ids.clear()
        self.receipt_sent = False
        if self.live and self.page and not self.closed:
            self.page.sendTextMessage(json.dumps({"interrupt": True}))

    def deliver(self, message, *, receipt=False):
        """Send a caption only. ChatGPT Live owns audio playback."""
        if not (self.direct and self.managed and self.live and self.page
                and not self.closed and not self.reconnecting):
            return
        self.utterance += 1
        if receipt:
            self.receipt_sent = True
        self.page.sendTextMessage(json.dumps(dict(turn=self.utterance, done=message,
                                                   receipt=receipt)))

    def set_output(self, enabled):
        if not enabled:
            self.menu_prompt = None
            self.reading_timer.stop()
            self.forget_readings()
        if self.page and not self.closed and self.live:
            self.page.sendTextMessage(json.dumps({"muted": not enabled}))

    def show_route(self, message):
        # Separate from the model turn and synthesizer. Do not speak the challenge.
        if self.page and self.live and not self.closed:
            self.page.sendTextMessage(json.dumps(dict(routeReview=message)))

    def begin_reply(self):
        self.utterance += 1
        self.page.sendTextMessage(json.dumps(dict(turn=self.utterance)))

    def reply(self, kind, text):
        if self.speech and self.page and not self.closed and self.correction is None:
            self.page.sendTextMessage(json.dumps(dict(turn=self.utterance, **{kind: text})))

    def ready(self):
        # The SDP and started notifications can arrive in either order.
        if self.started and self.answer and self.page and not self.sent:
            self.sent = True
            self.page.sendTextMessage(json.dumps(dict(sdp=self.answer)))

    def close(self):
        self.menu_prompt = None
        self.reading_timer.stop()
        self.forget_readings()
        self.closed = True
        if self.speaker:
            self.speaker.close()
            self.speaker = None
        self.http.close()
        self.ws.close()
        if self.page:
            self.page.close()
        self.deleteLater()
