"""Local-only chat attachments. Links are issued here, never parsed from chat text."""
from collections import OrderedDict
from html import escape
from pathlib import Path
import re
from uuid import uuid4

import cv2
from PyQt5.QtCore import Qt, QUrl, QTimer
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


def formatted_reply(text):
    """Format common replies without letting generated HTML, links or image URLs through."""
    def inline(line):
        safe = escape(line)
        safe = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", safe)
        return re.sub(r"\x60([^\x60\n]+)\x60", r"<code>\1</code>", safe)

    def cells(line):
        return [part.strip() for part in line.strip()[1:-1].split("|")]

    def row(line):
        return line.strip().startswith("|") and line.strip().endswith("|") and line.count("|") >= 3

    lines = text.splitlines()
    out, i, code = [], 0, False
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.startswith("\x60\x60\x60"):
            code = not code
        elif code:
            out.append("<code>" + escape(line).replace(" ", "&nbsp;") + "</code>")
        elif line.startswith(("# ", "## ", "### ")):
            out.append("<b>" + inline(line.lstrip("# ")) + "</b>")
        elif (row(line) and i < len(lines) and row(lines[i])
              and len(cells(line)) == len(cells(lines[i])) <= 6
              and all(re.fullmatch(":?-+:?", s) for s in cells(lines[i]))):
            i += 1
            header = cells(line)
            rows = [header]
            while i < len(lines) and row(lines[i]) and len(cells(lines[i])) == len(header):
                rows.append(cells(lines[i]))
                i += 1
            table = '<table width="100%" cellpadding="3" cellspacing="1">'
            for j, values in enumerate(rows):
                bg = "#dcecf2" if not j else "#f1f6f8"
                table += "<tr>" + "".join(f'<td bgcolor="{bg}">{inline(v)}</td>' for v in values) + "</tr>"
            out.append(table + "</table>")
        else:
            out.append(inline(line))
    return "<br>".join(out)


class ResultChat(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.reply_block = None
        self.fragments = []
        self.paint_reply = QTimer(self)
        self.paint_reply.setSingleShot(True)
        self.paint_reply.timeout.connect(self.flush_reply)
        self.images = OrderedDict()
        self.folders = OrderedDict()
        self.document().setDefaultStyleSheet("a {color: #056d73; text-decoration: none; font-weight: 600;}")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.anchorClicked.connect(self.open_attachment)

    def stream_reply(self, delta):
        """Append plain text immediately, coalescing bursts to keep the event loop free."""
        if not isinstance(delta, str) or not delta:
            return
        self.fragments.append(delta)
        if not self.paint_reply.isActive():
            self.flush_reply()
            self.paint_reply.start(33)

    def flush_reply(self):
        if not self.fragments:
            return
        bar = self.verticalScrollBar()
        follow = bar.maximum() - bar.value() <= 4
        if self.reply_block is None or not self.reply_block.isValid():
            self.append('<p><b style="color:#096584">Assistant</b><br></p>')
            self.reply_block = self.document().lastBlock()
        cursor = QTextCursor(self.reply_block)
        cursor.movePosition(QTextCursor.EndOfBlock)
        # One temporary paragraph, even for multiline Markdown. Never parse a
        # partial URL, image, table, command or tool invocation.
        text = "".join(self.fragments).replace("\r", "").replace("\n", "\u2028").replace("\u2029", "\u2028")
        self.fragments.clear()
        cursor.insertText(text)
        if follow:
            bar.setValue(bar.maximum())

    def discard_reply(self):
        self.paint_reply.stop()
        self.fragments.clear()
        block, self.reply_block = self.reply_block, None
        if block is None or not block.isValid():
            return
        cursor = QTextCursor(block)
        if block.previous().isValid():
            cursor.movePosition(QTextCursor.PreviousCharacter)
        cursor.setPosition(block.position() + block.length() - 1, QTextCursor.KeepAnchor)
        cursor.removeSelectedText()

    def completed_text(self):
        # Explicit export must not save an interrupted or partial answer.
        block = self.reply_block
        if block is None or not block.isValid():
            return self.toPlainText()
        result = []
        item = self.document().firstBlock()
        while item.isValid():
            if item != block:
                result.append(item.text().replace("\u2028", "\n"))
            item = item.next()
        return "\n".join(result)

    def clear(self):
        self.discard_reply()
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
