"""Check only operator-selected ports, one at a time, by receiving the startup banner."""
from PyQt5.QtCore import Qt, QThread
from PyQt5.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QListWidget,
                             QListWidgetItem, QPushButton, QVBoxLayout)

from .agent_port import verified_controller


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

    def selected(self):
        rows = (self.ports.item(i) for i in range(self.ports.count()))
        return [item.data(Qt.UserRole) for item in rows if item.checkState() == Qt.Checked]

    def begin(self):
        if not self.worker and self.selected():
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
