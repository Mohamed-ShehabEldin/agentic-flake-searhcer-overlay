"""Operator-reviewed desktop actions. Model text cannot synthesize clicks or keys."""
from time import monotonic

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QCursor, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import QApplication, QMessageBox


def confirm(panel, title, body, label, pixmap=None):
    box = QMessageBox(QMessageBox.Question, title, "", parent=panel)
    box.setTextFormat(Qt.PlainText)
    box.setText(body)
    if pixmap is not None:
        box.setIconPixmap(pixmap)
    action = box.addButton(label, QMessageBox.AcceptRole)
    cancel = box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(cancel)
    box.exec_()
    return box.clickedButton() is action


def available(tools):
    p = tools.panel
    return (tools.runtime.can_call() and tools.runtime.tools is tools and not tools.read_only
            and not tools.runtime.realtime and p.isVisible() and not p.host.isMinimized()
            and not p.instrument_link.moving())


def copy_text(tools, value):
    if not isinstance(value, str) or not value.strip() or len(value) > 1500 or "\x00" in value:
        raise ValueError()
    if (available(tools) and confirm(tools.panel, "Replace clipboard text?",
            "Check the complete text below. Nothing will be pasted.\n\n" + value,
            "Copy text") and available(tools)):
        QApplication.clipboard().setText(value)
        return True
    return False


class DisplayReference:
    """Link a proposed location to one approved frame and its screen geometry."""
    def __init__(self, screen, data):
        self.screen = screen
        self.geometry = screen.geometry()
        self.until = monotonic() + 60
        self.image = QPixmap()
        if not self.image.loadFromData(data, "PNG"):
            raise ValueError()

    def destination(self, x, y):
        if any(type(n) is not int or not 0 <= n <= 1000 for n in (x, y)):
            raise ValueError()
        return self.geometry.topLeft() + QPoint(round(x * (self.geometry.width()-1)/1000),
                                                round(y * (self.geometry.height()-1)/1000))

    def point(self, tools, x, y):
        target = self.destination(x, y)

        def valid():
            return (available(tools) and monotonic() < self.until and
                    tools.panel.screen() is self.screen and self.screen.geometry() == self.geometry
                    and not QApplication.mouseButtons())

        if not valid():
            return False
        preview = self.image.scaled(650, 400, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pen = QPainter(preview)
        pen.setPen(QPen(Qt.red, 3))
        pen.drawEllipse(QPoint(round(x*(preview.width()-1)/1000),
                               round(y*(preview.height()-1)/1000)), 10, 10)
        pen.end()
        if confirm(tools.panel, "Point on this display?",
                   "Move the pointer to the red circle on this earlier screenshot? "
                   "The display may have changed. No click or typing.", "Move pointer", preview) and valid():
            QCursor.setPos(target)
            return QCursor.pos() == target
        return False
