"""Local-only chat attachments. Links are issued here, never parsed from chat text."""
from collections import OrderedDict
from html import escape
from pathlib import Path
from uuid import uuid4

import cv2
from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices, QImage, QPixmap, QTextCursor, QTextDocument
from PyQt5.QtWidgets import QDialog, QLabel, QTextBrowser, QVBoxLayout


def candidate_count(mask, stats):
    if not stats["filtered"]:
        return 0
    if "regions" in stats:
        return int(stats["regions"])
    if mask is None:
        return None
    return cv2.connectedComponents(mask.astype("uint8"))[0] - 1


def field_summary(regions, points):
    if regions is None:
        return f"{points} matching points. Region count unavailable."
    if not regions:
        return "No matching regions in this image. The detector can miss flakes."
    unit = "region" if regions == 1 else "regions"
    return f"{regions} candidate {unit} in this image ({points} matching points)."


class ResultChat(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.images = OrderedDict()
        self.folders = OrderedDict()
        self.document().setDefaultStyleSheet("a {color: #056d73; text-decoration: none; font-weight: 600;}")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.anchorClicked.connect(self.open_attachment)

    def clear(self):
        for dialog in self.findChildren(QDialog):
            dialog.close()
        self.images.clear()
        self.folders.clear()
        super().clear()

    def loadResource(self, kind, url):
        # Never let a message retrieve a file or a network image.
        if kind == QTextDocument.ImageResource:
            return self.images.get(url.toString(), QImage())
        return None

    def append_attachment(self, html):
        self.append(html)
        self.moveCursor(QTextCursor.End)
        self.ensureCursorVisible()

    def picture(self, bgr, caption):
        if bgr is None:
            return
        h, w = bgr.shape[:2]
        factor = min(1, 1200 / max(h, w))
        if factor < 1:
            bgr = cv2.resize(bgr, (max(1, round(w*factor)), max(1, round(h*factor))),
                             interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        image = QImage(rgb.data, w, h, rgb.strides[0], QImage.Format_RGB888).copy()
        key = "preview:" + uuid4().hex
        self.images[key] = image
        if len(self.images) > 12:
            self.images.popitem(last=False)
        scale = min(250 / w, 160 / h)
        self.append_attachment(
            f'<a href="{key}"><img src="{key}" width="{max(1, int(w*scale))}" '
            f'height="{max(1, int(h*scale))}"><br>{escape(caption)} · Enlarge</a>')

    def folder(self, path, caption):
        if not path:
            return False
        try:
            folder = Path(path).resolve()
            if not folder.is_dir():
                return False
        except (OSError, RuntimeError):
            return False
        key = "folder:" + uuid4().hex
        self.folders[key] = folder
        if len(self.folders) > 80:
            self.folders.popitem(last=False)
        self.append_attachment(f'<a href="{key}" title="{escape(str(folder))}">{escape(caption)} ↗</a>')
        return True

    def open_attachment(self, url):
        key = url.toString()
        if key in self.folders:
            folder = self.folders[key]
            if folder.is_dir() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                return
            self.append_attachment("That folder is unavailable.")
        elif key in self.images:
            dialog = QDialog(self)
            dialog.setAttribute(Qt.WA_DeleteOnClose)
            dialog.setWindowTitle("Local detector result")
            label = QLabel()
            size = self.screen().availableGeometry().size() * .8
            label.setPixmap(QPixmap.fromImage(self.images[key]).scaled(
                size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            QVBoxLayout(dialog).addWidget(label)
            dialog.show()
        elif url.scheme() in ("preview", "folder"):
            self.append_attachment("This older attachment has expired.")
