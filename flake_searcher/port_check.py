"""Check stage candidates one at a time by receiving the startup banner."""
import json
import os
import re
from tempfile import NamedTemporaryFile

from PyQt5.QtCore import Qt, QThread, QTimer, QEventLoop
from PyQt5.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QListWidget,
                             QListWidgetItem, QPushButton, QVBoxLayout)

from .agent_port import hint, verified_controller
from .stage_map import saved_mapping
from .library import library_root
from serial.tools import list_ports


def request_body(words):
    """Strip spoken lead-ins only at the start. Keep negation and mixed intents intact."""
    phrase = " ".join(words.casefold().split()).lstrip(", ").rstrip(".!").strip()
    phrase = re.sub(r"^(?:(?:okay|ok|alright|well|so|um+|uh+|enough|now|first|i mean|"
                    r"please|go ahead and|just|let['’]s|actually|i (?:want|need) (?:you )?to|"
                    r"i(?:['’]d| would) like (?:you )?to|(?:can|could|would|will) (?:we|you))"
                    r"[\s,.!]+)+", "", phrase)
    if re.search(r"\b(?:can|could|would|will) (?:we|you)\b", words, re.I):
        phrase = phrase.rstrip("?").strip()
    return phrase.removesuffix(" please").rstrip(",")


def local_request(words):
    """Parse complete operator requests only. Never process model output."""
    phrase = request_body(words)
    if phrase in ("connect", "connect it", "connect them", "connect it please"):
        return "connect", None
    phrase = re.sub(r"^(?:find and connect|connect me|connect us) ", "connect ", phrase)
    phrase = re.sub(r"\bcom[ -]+(?=[0-9])", "com", phrase)
    if phrase == "forget stage port":
        return "forget", None
    device = r"(?:my |the |our )?(?:(?:microscope|xy|x y) )?(?:stage|motors?|arduino|controller|motor controller)"
    match = re.fullmatch(
        rf"(?:please )?connect (and remember )?(?:to )?(?:{device}|(?:{device} (?:on |to )?)?"
        r"com\s*([1-9][0-9]{0,3}|one|two|three|four|five|six|seven|eight|nine))", phrase)
    if not match or (match[1] and not match[2]):
        return None
    number = match[2]
    digits = "zero one two three four five six seven eight nine".split()
    if number in digits:
        number = str(digits.index(number))
    return ("remember" if match[1] else "connect"), ("COM" + number if number else None)


def signature(p):
    # A dedicated port is an explicit selection. These extra checks can
    # reject changes, but cannot distinguish identical serial-less adapters.
    if p.vid is None or p.pid is None:
        return None
    return [p.device, p.vid, p.pid, p.serial_number or "", getattr(p, "location", None),
            getattr(p, "hwid", None)]


def remember_port(identity):
    root = library_root()
    root.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=root, delete=False, encoding="utf-8") as f:
        json.dump(identity, f)
    os.replace(f.name, root / "dedicated-stage-port.json")


def forget_port():
    (library_root() / "dedicated-stage-port.json").unlink(missing_ok=True)


def known_stage():
    """Use an explicitly reserved port or one unambiguous saved USB identity."""
    matches = []
    try:
        ports = list(list_ports.comports())
        reserved = library_root() / "dedicated-stage-port.json"
        if reserved.exists():
            identity = json.loads(reserved.read_text(encoding="utf-8"))
            rows = [p for p in ports if identity and signature(p) == identity]
            if len(rows) != 1:
                return None
            return rows[0].device, identity
        # Legacy Nano mappings can exist only under port:COMn. Use such a
        # mapping to select a single USB candidate for a receive-only check.
        # Never infer firmware or direction from the adapter. Skip built-in UARTs.
        usb = [p for p in ports if p.vid is not None and p.pid is not None]
        for port in usb:
            if (port.serial_number or "").strip():
                key = f"usb:{port.vid}:{port.pid}:{port.serial_number}"
                if saved_mapping(key):
                    matches.append((port.device, key))
            elif (len(usb) == 1 and hint(port) != "Other" and saved_mapping("port:" + port.device)):
                matches.append((port.device, signature(port)))
    except (OSError, AttributeError, ValueError):
        return None
    return matches[0] if len(matches) == 1 else None


def stage_candidates():
    """A reservation is exclusive. Otherwise prefer known stages over Nano adapters."""
    preferred = known_stage()
    if (library_root() / "dedicated-stage-port.json").exists():
        return [preferred] if preferred else []
    rows = list(list_ports.comports())
    if len({p.device for p in rows}) != len(rows):
        return []
    result = [preferred] if preferred else []
    remaining = []
    for p in rows:
        identity = signature(p)
        if not identity or (preferred and p.device == preferred[0]):
            continue
        serial = (p.serial_number or "").strip()
        key = f"usb:{p.vid}:{p.pid}:{serial}" if serial else "port:" + p.device
        if saved_mapping(key) and (serial or hint(p) != "Other"):
            result.append((p.device, identity))
        elif hint(p) == "Arduino" or (p.vid, p.pid) in ((0x1a86, 0x7523), (0x1a86, 0x5523)):
            remaining.append((p.device, identity))
    return result + sorted(remaining)


class Listen(QThread):
    def __init__(self, parent, port):
        super().__init__(parent)
        self.port = port
        self.verify = verified_controller
        self.rate_override = None
        self.controller = None

    def run(self):
        try:
            rate = self.rate_override
            self.controller = self.verify(self.port, baud=rate) if rate else self.verify(self.port)
        except (ValueError, OSError, RuntimeError):
            self.controller = None


def check_one(parent, port, verify, override):
    """Keep Qt processing speech and Stop while checking one operator-selected device."""
    class Check(QDialog):
        cancelled = False

        def reject(self):
            self.cancelled = True
            label.setText("Cancelling after the port check…")
            cancel.setDisabled(True)

    dialog = Check(parent)
    dialog.setWindowTitle("Checking stage")
    layout = QVBoxLayout(dialog)
    label = QLabel(f"Waiting for {port} firmware greeting…")
    cancel = QPushButton("Cancel")
    layout.addWidget(label)
    layout.addWidget(cancel)
    cancel.clicked.connect(dialog.reject)
    worker = Listen(dialog, port)
    worker.verify, worker.rate_override = verify, override
    worker.finished.connect(dialog.accept, Qt.QueuedConnection)
    worker.start()
    dialog.exec_()
    worker.wait()
    result = worker.controller
    if dialog.cancelled and result:
        result.disconnect()
        result = None
    dialog.deleteLater()
    return result


class PortCheck(QDialog):
    def __init__(self, parent, choices, baud, current):
        super().__init__(parent)
        self.current = current
        self.controller = self.worker = None
        self.failures = []
        self.cancelled = False
        self.selected_signature = None
        self.setWindowTitle("Identify controller")
        layout = QVBoxLayout(self)
        label = QLabel(f"Select only idle, reset-safe stage ports. Check each at {baud:,} baud "
                       "for up to four seconds. Opening a port may reset the device. "
                       "Stop at the first matching firmware greeting. No commands sent.")
        label.setWordWrap(True)
        self.instructions = label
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

    def match_saved(self, requested=None):
        # Recheck local selection before and after opening. Save a dedicated
        # port only on explicit request after a successful firmware greeting.
        def selected():
            if not requested:
                return stage_candidates()
            rows = [p for p in list_ports.comports() if p.device == requested]
            if len(rows) == 1:
                return [(requested, signature(rows[0]))]

        try:
            identity = selected()
        except (OSError, ValueError):
            return False
        if not identity:
            return False
        items = {self.ports.item(i).data(Qt.UserRole): self.ports.item(i)
                 for i in range(self.ports.count())}
        if any(name not in items for name, _ in identity):
            return False
        self.setWindowTitle("Connecting stage")
        self.instructions.setText("Checking USB stage ports for the firmware greeting. "
                                  "No motor commands will be sent.")
        self.ports.hide()
        self.start.hide()
        self.resize(380, 140)
        self.auto_queue = [name for name, _ in identity]
        for name in self.auto_queue:
            items[name].setCheckState(Qt.Checked)
        self.ports.setEnabled(False)
        if requested:
            self.selected_signature = identity[0][1]
        original = self.current

        def current():
            try:
                return original() and selected() == identity
            except (OSError, ValueError):
                return False
        self.current = current
        QTimer.singleShot(0, self.begin)
        return True

    def run_inline(self, panel, stage):
        """Reuse sequential checks without showing the manual port picker."""
        loop = QEventLoop()
        self.finished.connect(loop.exit)
        stage._checking_port = stage._inline_check = True
        try:
            stage._refresh_connection_controls()
            panel.refresh()
            self.queue = self.auto_queue.copy()
            QTimer.singleShot(0, self.advance)
            return loop.exec_()
        finally:
            # On app shutdown the loop can quit before a serial read finishes.
            if self.worker is not None:
                self.cancelled = True
                self.worker.wait()
                if self.worker.controller:
                    self.worker.controller.disconnect()
            stage._checking_port = stage._inline_check = False
            stage._refresh_connection_controls()
            panel.refresh()

    def selected(self):
        rows = (self.ports.item(i) for i in range(self.ports.count()))
        return [item.data(Qt.UserRole) for item in rows if item.checkState() == Qt.Checked]

    def begin(self):
        if self.isVisible() and not self.worker and self.selected():
            self.start.setEnabled(False)
            self.ports.setEnabled(False)
            self.queue = self.auto_queue.copy() if hasattr(self, "auto_queue") else self.selected()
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
        self.worker.rate_override = getattr(self, "rate_override", None)
        self.worker.finished.connect(self.result_ready)
        self.worker.start()

    def result_ready(self):
        controller = self.worker.controller
        port = self.worker.port
        self.worker = None
        if controller and controller.is_connected():
            if self.cancelled or not self.current():
                controller.disconnect()
                self.reject()
            else:
                self.controller = controller
                self.accept()
        else:
            self.failures.append(getattr(controller, "connection_problem", "")
                                 or f"{port} · could not verify the controller.")
            self.advance()

    def reject(self):
        if self.worker:
            self.cancelled = True
            self.status.setText("Cancelling after the current port closes…")
        else:
            super().reject()
