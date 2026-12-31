"""Operator-opened, one-client local channel for an existing agent's MCP client."""
import json
from pathlib import Path
import re
import secrets
import sys

from PyQt5.QtCore import QCoreApplication, QObject, QTimer
from PyQt5.QtNetwork import QLocalServer, QLocalSocket

MAX_LINE = 1024 * 1024


def proxy(address, output):
    """The stdio process needs no AI credentials and never opens a serial port."""
    if not re.fullmatch(r"flake-[0-9a-f]{32}", address):
        raise SystemExit("Invalid session name")
    app = QCoreApplication([])
    channel = QLocalSocket()
    channel.connectToServer(address)
    if not channel.waitForConnected(5000):
        raise SystemExit("Start a new instrument link in Agent.")
    while True:
        line = sys.stdin.buffer.readline(MAX_LINE)
        if not line or not line.endswith(b"\n"):
            break
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            break
        if not isinstance(message, dict) or "id" not in message:
            continue
        if channel.write(line) != len(line):
            break
        while channel.bytesToWrite():
            if not channel.waitForBytesWritten(5000):
                return
        while not channel.canReadLine():
            if channel.bytesAvailable() > 20_000_000 or not channel.waitForReadyRead(100000):
                return
        output.write(bytes(channel.readLine()))
        output.flush()
    channel.disconnectFromServer()


class InstrumentLink(QObject):
    """Qt owns all previews. An external session cannot click a local control."""
    def __init__(self, panel, action):
        super().__init__(panel)
        self.panel = panel
        self.action = action
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self.accept)
        self.expiry = QTimer(self)
        self.expiry.setSingleShot(True)
        self.expiry.timeout.connect(self.close)
        self.client = self.instrument = None
        self.authorized = False
        self.busy = False
        self.owned = None
        self.action.triggered.connect(self.toggle)

    def moving(self):
        p = self.panel
        scan = p.host.autoscan_tab
        return bool(p.travel.active or scan.worker or scan.has_active_jogging()
                    or p.host.manual_tab.has_active_motion())

    def toggle(self):
        from PyQt5.QtWidgets import QMessageBox
        if self.server.isListening() or self.client:
            self.close()
            return
        if self.moving():
            self.panel.line("App", "Wait until the stage and scan are idle to link an agent.")
            return
        answer = QMessageBox.question(self.panel, "Link an external agent?",
            "Allow one local agent to read instrument settings and scan summaries for this session? "
            "It may send readings to its provider. Only use a trusted agent. Each image and preview "
            "requires local review. Clear or Stop disconnects the link.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if answer != QMessageBox.Yes:
            return
        try:
            address = self.listen()
        except OSError:
            self.panel.line("App", "Could not start a local instrument link.")
            return
        settings = dict(command=sys.executable, args=[
            str(Path(__file__).with_name("instrument_mcp.py").resolve()), "--connect", address])
        box = QMessageBox(self.panel)
        box.setWindowTitle("Connect your agent")
        box.setText("Click Show Details to copy the temporary MCP settings into your trusted agent. "
                    "Connect within five minutes. Keep this session address private.")
        box.setDetailedText(json.dumps(dict(mcpServers=dict(flake=settings)), indent=2))
        box.setStandardButtons(QMessageBox.Ok)
        box.exec_()

    def listen(self):
        self.close()
        name = "flake-" + secrets.token_hex(16)
        if not self.server.listen(name):
            raise OSError("Unavailable local link")
        self.expiry.start(300000)
        self.action.setText("Disconnect external agent")
        self.panel.line("App", "Waiting for one local agent. Clear cancels the link.")
        return name

    def accept(self):
        from .instrument_tools import InstrumentTools
        client = self.server.nextPendingConnection()
        if not client:
            return
        if self.client is not None or not self.server.isListening():
            client.abort()
            client.deleteLater()
            return
        self.server.close()
        self.client = client
        self.instrument = InstrumentTools(self.panel, image=self.image)
        self.expiry.start(3600000)
        client.setReadBufferSize(MAX_LINE)
        client.disconnected.connect(lambda: self.close() if self.client is client else None)
        client.readyRead.connect(self.read)
        self.panel.line("App", "External agent linked for up to one hour. Clear disconnects.")
        self.read()

    def close(self):
        active = self.server.isListening() or self.client is not None
        self.server.close()
        self.expiry.stop()
        client, self.client = self.client, None
        self.authorized = False
        self.instrument = None
        if client is not None:
            client.abort()
            client.deleteLater()
        if self.owned is not None and self.panel.pending is self.owned:
            self.panel.cancel_followup()
            self.panel.dismiss()
        self.owned = None
        self.action.setText("Link external agent…")
        if active:
            self.action.setVisible(self.panel.expert)
            self.panel.line("App", "External agent disconnected.")

    def image(self, *, embedded=False, desktop=False, frame=None, sharing=None):
        import cv2
        from PyQt5.QtWidgets import QMessageBox
        from PyQt5.QtCore import Qt
        from PyQt5.QtGui import QImage, QPixmap
        runtime = self.panel.native if embedded else None
        automatic = bool(runtime and runtime.voice_images())
        if automatic:
            from PyQt5.QtWidgets import QApplication
            if (not runtime.voice_image_ready or not runtime.can_call() or not runtime.tools
                    or runtime.tools.read_only or self.moving() or QApplication.activeModalWidget()
                    or QApplication.activePopupWidget()):
                return
            runtime.voice_image_ready = False
        if desktop:
            from PyQt5.QtCore import QBuffer, QIODevice
            import numpy as np
            pix = self.panel.screen().grabWindow(0)
            if pix.isNull():
                return
            # Keep local approval digits and direct prefixes out of the pixels.
            from PyQt5.QtGui import QPainter
            from PyQt5.QtCore import QPoint, QRect
            motion = self.panel.voice_motion
            painter = QPainter(pix)
            try:
                for widget in (motion.notice, motion.button, self.panel.caption):
                    if widget.isVisible():
                        top = widget.mapToGlobal(QPoint()) - self.panel.screen().geometry().topLeft()
                        painter.fillRect(QRect(top, widget.size()), Qt.black)
            finally:
                painter.end()
            buffer = QBuffer()
            buffer.open(QIODevice.WriteOnly)
            if not pix.scaled(2200, 1600, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(buffer, "PNG"):
                return
            rgb = cv2.imdecode(np.frombuffer(bytes(buffer.data()), dtype=np.uint8), cv2.IMREAD_COLOR)[:, :, ::-1]
        elif frame is not None and embedded:
            rgb = frame
        else:
            rgb = self.panel.host.image_frame_manager.get_screenshot()
        if rgb is None or rgb.nbytes > 36_000_000:
            return
        rgb = rgb.copy(order="C")
        h, w = rgb.shape[:2]
        box = QMessageBox(self.panel)
        box.setWindowTitle("Review image before sharing")
        target = self.panel.provider.currentText() if embedded else "the external agent and its provider"
        scope = "entire display, including other windows" if desktop else "single image"
        box.setText(f"Share this {scope} with {target}? It may stay in the conversation.")
        remember = None
        if sharing is not None and embedded and not desktop:
            from PyQt5.QtWidgets import QCheckBox
            box.setText(f"Share this microscope view with {target}? It may stay in the conversation.")
            remember = QCheckBox("Also allow requested views from this area\nwhile this chat stays open in Agent")
            box.setCheckBox(remember)
            box.setInformativeText("Anything covering this area will be visible. Stop sharing in Shortcuts.")
        pix = QPixmap.fromImage(QImage(rgb.data, w, h, rgb.strides[0], QImage.Format_RGB888))
        box.setIconPixmap(pix.scaled(740 if desktop else 400, 470 if desktop else 320,
                                     Qt.KeepAspectRatio, Qt.SmoothTransformation))
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        if remember:
            share = box.button(QMessageBox.Yes)
            share.setText("Share once")
            remember.toggled.connect(lambda enabled: share.setText(
                "Allow for this chat" if enabled else "Share once"))
        box.setDefaultButton(QMessageBox.Cancel)
        if automatic or (remember and sharing.sharing_enabled()) or box.exec_() == QMessageBox.Yes:
            if automatic and (not runtime.voice_images() or not runtime.can_call() or self.moving()):
                return
            if sharing is not None and not sharing.valid_view():
                return
            ok, encoded = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
            if ok and encoded.nbytes < 12_000_000:
                if remember and remember.isChecked():
                    sharing.runtime.allow_sharing()
                if embedded:
                    self.panel.log.picture(rgb[:, :, ::-1].copy(), "Shared display" if desktop else "Shared microscope view")
                return encoded.tobytes()

    def read(self):
        from .instrument_mcp import dispatch
        client = self.client
        if self.busy or client is None:
            return
        self.busy = True
        try:
            if not client.canReadLine():
                if client.bytesAvailable() >= MAX_LINE:
                    self.close()
                return
            msg = json.loads(bytes(client.readLine()))
            result = dispatch(msg, self)
            if self.client is client and result:
                client.write(json.dumps(result, allow_nan=False).encode() + b"\n")
        except Exception:
            # Never let malformed local input or capture errors unwind through the Qt event loop.
            self.close()
        finally:
            self.busy = False
            if self.client is not None and self.client.canReadLine():
                QTimer.singleShot(0, self.read)

    simulation = None

    def call(self, name, args):
        from PyQt5.QtWidgets import QMessageBox
        from .instrument_tools import text
        client = self.client
        if client is None:
            return text("Session ended.", True)
        # Never put a modal consent dialog over the local Stop control during motion.
        if (not self.authorized or name in ("view", "move_stage", "calibrate_axes", "edit_scan")) and self.moving():
            return text("Wait until the stage and scan are idle for local review.", True)
        if not self.authorized:
            answer = QMessageBox.question(self.panel, "Allow this agent session?",
                "Did you just connect your agent? Allow it to read settings and scan summaries "
                "for up to one hour? Your agent may send them to its provider. "
                "Cancel if you did not initiate this connection.",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if self.client is not client:
                return text("Session ended.", True)
            if answer != QMessageBox.Yes:
                self.close()
                return text("Connection declined.", True)
            self.authorized = True
        if name in ("move_stage", "calibrate_axes", "edit_scan"):
            from .agent_actions import state_key
            p = self.panel
            key = (state_key(p.host), p.scan_chat.current_key(), p.pending, p.axes.describe_draft())
            answer = QMessageBox.question(p, "Review an external proposal?",
                "Show an external agent’s proposed settings in Agent? This can replace the pending "
                "preview. Review the exact settings there before approving any movement.",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if (answer != QMessageBox.Yes or self.client is not client or
                    key != (state_key(p.host), p.scan_chat.current_key(), p.pending, p.axes.describe_draft())):
                return text("No preview accepted.", True)
            p.host.tab_widget.setCurrentWidget(p)
            result = self.instrument.call(name, args)
            if not result["isError"]:
                self.owned = p.pending
            return result
        return self.instrument.call(name, args)

    def tools(self):
        return self.instrument.tools()
