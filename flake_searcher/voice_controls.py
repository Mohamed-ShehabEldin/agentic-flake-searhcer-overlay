"""Keyboard-accessible, high-DPI voice buttons."""
from PyQt5.QtCore import Qt, QSize, QRectF
from PyQt5.QtGui import QIcon, QPainter, QPen, QPixmap, QColor
from PyQt5.QtWidgets import QToolButton


def voice_button(conversation):
    name = "Start voice" if conversation else "Dictate into message"
    button = QToolButton()
    button.setAccessibleName(name)
    button.setToolTip("Start or end voice across tabs. Browser speech may send audio to the browser's "
                      "speech service. Expert shows settings first." if conversation else
                      "Dictate text, then review it before sending")
    button.setCheckable(True)
    button.setFixedSize(34, 34)
    button.setIconSize(QSize(24, 24))
    button.setFocusPolicy(Qt.StrongFocus)
    icon = QIcon()
    for active in (False, True):
        pixmap = QPixmap(72, 72)
        pixmap.setDevicePixelRatio(3)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        color = "#ffffff" if conversation or active else "#172635"
        painter.setPen(QPen(QColor(color), 1.9, Qt.SolidLine, Qt.RoundCap))
        if active and conversation:
            # A handset distinguishes ending the call from stopping the stage.
            painter.setPen(QPen(QColor(color), 3.0, Qt.SolidLine, Qt.RoundCap))
            painter.drawArc(QRectF(3, 9, 18, 14), 20*16, 140*16)
            painter.drawLine(4, 14, 7, 13)
            painter.drawLine(17, 13, 20, 14)
        elif active:
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(7, 7, 10, 10), 1.4, 1.4)
        elif conversation:
            for x, h in ((4, 5), (8, 12), (12, 18), (16, 10), (20, 6)):
                painter.drawLine(x, 12 - h//2, x, 12 + h//2)
        else:
            painter.drawRoundedRect(QRectF(8.5, 2, 7, 12.5), 3.5, 3.5)
            painter.drawArc(QRectF(5, 4, 14, 14), 180*16, 180*16)
            painter.drawLine(12, 18, 12, 22)
        painter.end()
        icon.addPixmap(pixmap, QIcon.Normal, QIcon.On if active else QIcon.Off)
    button.setIcon(icon)
    base = "#16232c" if conversation else "#fff"
    button.setStyleSheet(
        "QToolButton {background:" + base + ";border:1px solid #becbd2;border-radius:17px;}"
        "QToolButton:hover, QToolButton:focus {border:2px solid #2097ba;}"
        "QToolButton:checked {background:#a33128; border-color:#a33128;}"
        "QToolButton:disabled {background:#cdd6dc;}")
    return button
