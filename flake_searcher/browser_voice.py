"""One-call WebRTC signaling for signed-in Codex. The browser handles media."""
import json
from pathlib import Path
import secrets

from PyQt5.QtCore import QObject, QTimer, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtNetwork import QHostAddress, QTcpServer


class BrowserVoice(QObject):
    """Only accept a single page on loopback. No account data or tools in the page."""
    def __init__(self, runtime):
        super().__init__(runtime)
        from PyQt5.QtWebSockets import QWebSocketServer
        self.runtime = runtime
        self.http = QTcpServer(self)
        self.ws = QWebSocketServer("Agentic", QWebSocketServer.NonSecureMode, self)
        self.http.newConnection.connect(self.serve)
        self.ws.newConnection.connect(self.connect_page)
        self.token = secrets.token_urlsafe(32)
        self.page = self.offer = self.answer = None
        self.sent = False
        self.started = self.live = self.closed = False

    def open(self):
        if not self.http.listen(QHostAddress.LocalHost) or not self.ws.listen(QHostAddress.LocalHost):
            raise OSError("Local voice bridge unavailable")
        self.origin = f"http://127.0.0.1:{self.http.serverPort()}"
        self.html = (Path(__file__).parent / "ui" / "voice.html").read_bytes().replace(
            b"__BRIDGE__", f"ws://127.0.0.1:{self.ws.serverPort()}".encode())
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
        peer.disconnected.connect(lambda: self.disconnected(peer))

    def disconnected(self, peer):
        if not self.closed and peer is self.page:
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
            return
        r = self.runtime
        if data == "end":
            r.end_voice()
        elif data == "live" and self.started and self.answer and not self.live:
            self.live = True
            r.timer.stop()
            r.busy = False
            r.panel.busy(False)
            r.panel.voice_status("Live · microphone on · tap waveform to end")
        elif data.startswith("v=0\r\n") and not self.offer and r.current() == r.identity:
            self.offer = data
            r.start_webrtc(data)
        else:
            r.fail("Voice link ended. Check the browser microphone and audio connection.")

    def ready(self):
        # The SDP and started notifications can arrive in either order.
        if self.started and self.answer and self.page and not self.sent:
            self.sent = True
            self.page.sendTextMessage(json.dumps(dict(sdp=self.answer)))

    def close(self):
        self.closed = True
        self.http.close()
        self.ws.close()
        if self.page:
            self.page.close()
        self.deleteLater()
