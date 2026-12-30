"""Check only operator-selected ports, one at a time, by receiving the startup banner."""
from PyQt5.QtCore import Qt, QThread, QTimer
from PyQt5.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QListWidget,
                             QListWidgetItem, QPushButton, QVBoxLayout)

from .agent_port import verified_controller
from .stage_map import saved_mapping
from serial.tools import list_ports


def known_stage():
    """Require one unambiguous saved USB identity. A COM number can be reused."""
    matches = []
    try:
        for port in list_ports.comports():
            if port.vid is None or port.pid is None or not (port.serial_number or "").strip():
                continue
            key = f"usb:{port.vid}:{port.pid}:{port.serial_number}"
            if saved_mapping(key):
                matches.append((port.device, key))
    except (OSError, AttributeError, ValueError):
        return None
    return matches[0] if len(matches) == 1 else None


class Listen(QThread):
    def __init__(self, parent, port):
        super().__init__(parent)
        self.port = port
        self.controller = None

    def run(self):
        try:
            self.controller = verified_controller(self.port)
        except (ValueError, OSError, RuntimeError):
            self.controller = None


class PortCheck(QDialog):
    def __init__(self, parent, choices, baud, current):
        super().__init__(parent)
        self.current = current
        self.controller = self.worker = None
        self.cancelled = False
        self.setWindowTitle("Identify controller")
        layout = QVBoxLayout(self)
        label = QLabel(f"Select only idle, reset-safe stage ports. Check each at {baud:,} baud "
                       "for up to four seconds. Opening a port may reset the device. "
                       "Stop at the first matching firmware greeting. No commands sent.")
        label.setWordWrap(True)
        layout.addWidget(label)
        self.ports = QListWidget()
        layout.addWidget(self.ports)
        self.status = QLabel()
        layout.addWidget(self.status)
        controls = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.start = QPushButton("Check selected")
        self.start.setEnabled(False)
        controls.addButton(self.start, QDialogButtonBox.AcceptRole)
        controls.accepted.connect(self.begin)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)
        for name, port in choices.items():
            item = QListWidgetItem(name, self.ports)
            item.setData(Qt.UserRole, port)
            item.setCheckState(Qt.Unchecked)
        self.ports.itemChanged.connect(lambda: self.start.setEnabled(bool(self.selected())))
        self.resize(480, 330)

    def match_saved(self):
        identity = known_stage()
        if identity:
            for i in range(self.ports.count()):
                item = self.ports.item(i)
                if item.data(Qt.UserRole) == identity[0]:
                    item.setCheckState(Qt.Checked)
                    self.ports.setEnabled(False)
                    original = self.current
                    self.current = lambda: original() and known_stage() == identity
                    QTimer.singleShot(0, self.begin)
                    break

    def selected(self):
        rows = (self.ports.item(i) for i in range(self.ports.count()))
        return [item.data(Qt.UserRole) for item in rows if item.checkState() == Qt.Checked]

    def begin(self):
        if self.isVisible() and not self.worker and self.selected():
            self.start.setEnabled(False)
            self.ports.setEnabled(False)
            self.queue = self.selected()
            self.advance()

    def advance(self):
        if self.cancelled or not self.current():
            self.reject()
            return
        if not self.queue:
            self.accept()
            return
        port = self.queue.pop(0)
        self.status.setText("Listening on " + port + "…")
        self.worker = Listen(self, port)
        self.worker.finished.connect(self.result_ready)
        self.worker.start()

    def result_ready(self):
        controller = self.worker.controller
        self.worker = None
        if controller and controller.is_connected():
            if self.cancelled or not self.current():
                controller.disconnect()
                self.reject()
            else:
                self.controller = controller
                self.accept()
        else:
            self.advance()

    def reject(self):
        if self.worker:
            self.cancelled = True
            self.status.setText("Cancelling after the current port closes…")
        else:
            super().reject()
