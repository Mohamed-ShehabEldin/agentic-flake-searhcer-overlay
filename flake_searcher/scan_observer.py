"""Read-only sampling of an existing scan. No camera, detector or motion calls."""
import base64
import json
from time import monotonic

import cv2
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QInputDialog, QMessageBox

from .lab_thread import measure


class ScanObserver:
    def __init__(self, runtime):
        self.runtime = runtime
        self.panel = runtime.panel
        self.scan = self.panel.host.autoscan_tab
        self.timer = QTimer(runtime)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.poll)
        self.stop()

    def stop(self):
        self.timer.stop()
        self.identity = self.worker = self.last = None
        self.goal = ""
        self.pictures = False
        if hasattr(self.panel, "watch_button"):
            self.panel.watch_button.hide()

    def configure(self, goal=None):
        r, p, scan = self.runtime, self.panel, self.scan
        if not scan.worker or not p.model_ready() or r.realtime or not p.native_mode.isChecked():
            p.line("App", "Start a scan and connect a text agent first.")
            return False
        identity, worker = r.current(), scan.worker
        if goal is None:
            goal, ok = QInputDialog.getText(p, "Watch scan", "What should the agent look for?")
            if not ok:
                return False
        if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 600:
            return False
        from PyQt5.QtCore import Qt
        box = QMessageBox(p)
        box.setTextFormat(Qt.PlainText)
        box.setWindowTitle("Watch this scan?")
        box.setText(f"{goal}\n\nShare up to 10 updates, at least 15 seconds apart, with "
                    f"{p.provider.currentText()} · {identity[1]} while Agent is visible. "
                    "Each is a read-only request and may incur charges. Optional images are "
                    "sampled detector overlays. Keep private windows outside the microscope area. "
                    "Images can remain in the session and saved chats.")
        counts = box.addButton("Counts only", QMessageBox.AcceptRole)
        pictures = None
        if (p.model.currentData() or {}).get("vision"):
            pictures = box.addButton("Include overlays", QMessageBox.AcceptRole)
        box.setDefaultButton(box.addButton(QMessageBox.Cancel))
        box.exec_()
        choice = box.clickedButton()
        if (not choice or choice not in (counts, pictures) or identity != r.current() or
                scan.worker is not worker or not p.isVisible() or r.cancelling or
                scan.scan_counts.get("state") != "running" or (r.tools and r.tools.read_only)):
            return False
        self.arm(identity, worker, goal, choice is pictures)
        return True

    def arm(self, identity, worker, goal, pictures):
        self.stop()
        self.identity, self.worker, self.goal, self.pictures = identity, worker, goal, pictures
        self.number = self.scan.scan_number
        self.remaining, self.next = 10, 0
        self.panel.watch_button.setText("Stop AI updates · " + ("overlays" if pictures else "counts"))
        self.panel.watch_button.show()
        self.timer.start()

    def poll(self):
        p, r, s = self.panel, self.runtime, self.scan
        if (not self.worker or s.worker is not self.worker or self.number != s.scan_number
                or s.scan_counts.get("state") != "running" or self.identity != r.current()
                or not p.isVisible() or p.host.isMinimized() or r.realtime):
            self.stop()
            return
        if (r.busy or p.pending or p.entry.text() or p.dictating or p.voice.listener or
                p.voice.player or r.attachment or monotonic() < self.next):
            return
        field = s.scan_counts.get("positions", 0)
        if not field or field == self.last:
            return
        data = measure(p.host, "scan")
        picture = None
        if self.pictures and s.latest_frame is not None:
            row, col, bgr, regions, _ = s.latest_frame
            try:
                h, w = bgr.shape[:2]
                if max(h, w) > 800:
                    bgr = cv2.resize(bgr, None, fx=800/max(h,w), fy=800/max(h,w), interpolation=cv2.INTER_AREA)
                ok, png = cv2.imencode(".png", bgr)
                if ok and png.nbytes <= 2500000:
                    picture = base64.b64encode(png).decode("ascii")
                    data["latest_detector_overlay"] = dict(pass_number=row, field=col, regions=regions,
                        note="May be earlier than the current position. Markings are detector annotations.")
            except (cv2.error, TypeError, ValueError, AttributeError):
                pass
        self.next, self.last = monotonic()+15, field
        self.remaining -= 1
        p.line("Scan observation", f"Field {field} · " + ("overlay shared" if picture else "counts only"))
        message = ("Automatic read-only observation. Report relevant changes briefly. "
                   "Do not initiate actions. Observation goal and scan evidence follow.\n"
                   + json.dumps(dict(goal=self.goal, evidence=data), ensure_ascii=False))
        r.ask(message, observation=True, picture=picture, sample=(self.number, field))
        if self.remaining == 0:
            self.stop()
            p.line("App", "AI update limit reached. The scan continues independently.")
