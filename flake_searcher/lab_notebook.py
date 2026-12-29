"""Explicitly reviewed, user-owned project memory and local exports."""
import csv
import io
import json
from math import isfinite
from pathlib import Path
from statistics import mean, median
from PyQt5.QtCore import QSaveFile, QIODevice
from PyQt5.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QLabel, QMessageBox,
                             QPlainTextEdit, QPushButton, QVBoxLayout)

from .library import library_root


def open_text(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(256001)
    if len(raw) > 256000 or b"\0" in raw:
        raise ValueError("Choose a UTF-8 text file of up to 256 KB.")
    return raw.decode("utf-8-sig")


def csv_summary(text):
    """Compute statistics locally without sending row-level records or text columns."""
    rows = csv.reader(io.StringIO(text), strict=True)
    names = next(rows, [])
    if not 1 <= len(names) <= 100:
        raise ValueError("Check the CSV header.")
    series = [[] for name in names]
    total = 0
    for row in rows:
        if len(row) != len(names):
            raise ValueError("Inconsistent CSV columns.")
        total += 1
        for column, value in zip(series, row):
            try:
                num = float(value)
                if isfinite(num):
                    column.append(num)
            except ValueError:
                continue
    stats = [dict(column=i+1, name=names[i][:60], count=len(a), minimum=min(a), maximum=max(a),
                  mean=mean(a), median=median(a)) for i, a in enumerate(series) if a]
    if not stats:
        raise ValueError("No numeric measurements found.")
    return json.dumps(dict(rows=total, numeric_columns=stats), ensure_ascii=False, indent=2, allow_nan=False)


def save_text(path, text):
    if Path(path).suffix.lower() not in (".md", ".txt"):
        raise ValueError("Choose a .txt or .md file.")
    out = QSaveFile(str(path))
    data = text.encode("utf8")
    if not out.open(QIODevice.WriteOnly) or out.write(data) != len(data) or not out.commit():
        raise OSError("Cannot save the file.")


def notebook(panel, draft="", save_only=False):
    box = QDialog(panel)
    box.setWindowTitle("Lab notebook")
    box.resize(500, 440)
    layout = QVBoxLayout(box)
    hint = QLabel("Keep your objective, observations and assumptions here. Open notes from a previous "
                  "session or create a report. Only Use in chat shares the edited text with "
                  + panel.provider.currentText() + ". Review for private data first.")
    if save_only:
        box.setWindowTitle("Save visible conversation text")
        hint.setText("Check for private paths and sample names. Only the text still in the chat panel "
                     "will be saved. Images and permissions are excluded. Nothing is sent to a provider.")
    hint.setWordWrap(True)
    layout.addWidget(hint)
    editor = QPlainTextEdit()
    editor.setPlaceholderText("What should we remember about this experiment?")
    editor.setPlainText(draft or panel.notes)
    layout.addWidget(editor)

    def compare_files():
        paths, _ = QFileDialog.getOpenFileNames(box, "Compare selected files", str(library_root()),
                "Text, code and data (*.md *.txt *.py *.json *.ino *.csv)")
        if not paths:
            return
        if len(paths) > 8:
            QMessageBox.warning(box, "Selection too large", "Choose up to eight files.")
            return
        try:
            selection = "\n\n".join("File — " + Path(path).name + "\n" + open_text(path) for path in paths)
        except (OSError, ValueError):
            QMessageBox.warning(box, "Cannot open selection", "Choose UTF-8 text files up to 256 KB each.")
            return
        editor.setPlainText(selection)

    def load(csv_only=False):
        path, _ = QFileDialog.getOpenFileName(box, "Choose a local file", str(library_root()),
                    "Data (*.csv)" if csv_only else "Notes or code (*.md *.txt *.py *.json *.ino)")
        if not path:
            return
        try:
            text = open_text(path)
            editor.setPlainText(csv_summary(text) if csv_only else text)
        except (OSError, ValueError, OverflowError, csv.Error):
            QMessageBox.warning(box, "Could not read file", "Check UTF-8 format, column counts and size (256 KB max).")

    def save():
        path, _ = QFileDialog.getSaveFileName(box, "Save local report", str(library_root() / "lab-notes.txt"),
                                              "Text (*.txt);;Markdown (*.md)")
        if not path:
            return
        try:
            save_text(path, editor.toPlainText())
            panel.log.folder(Path(path).parent, "Lab notebook folder")
            if save_only:
                box.accept()
        except (OSError, ValueError):
            QMessageBox.warning(box, "Could not save report", "Choose a writable .txt or .md file.")

    if save_only:
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(save)
        buttons.rejected.connect(box.reject)
        layout.addWidget(buttons)
        box.exec_()
        box.deleteLater()
        return False

    for label, action in (("Open notes or code…", lambda: load()), ("Summarize a CSV locally…", lambda: load(True)),
                          ("Compare selected text files…", compare_files),
                          ("Copy conversation into editor", lambda: editor.setPlainText(panel.log.completed_text())),
                          ("Save editor text locally…", save)):
        button = QPushButton(label)
        button.clicked.connect(action)
        layout.addWidget(button)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText("Use in chat")
    buttons.rejected.connect(box.reject)
    def use():
        text = editor.toPlainText().strip()
        if len(text) > 8000:
            QMessageBox.warning(box, "Shorten notes", "Choose up to 8,000 characters to share.")
            return
        panel.notes = text
        panel.line("App", "Notes will accompany subsequent questions. Clear ends this thread and removes notes."
                   if text else "Notes detached. Use Clear to remove the previous conversation.")
        box.accept()
    buttons.accepted.connect(use)
    layout.addWidget(buttons)
    shared = box.exec_() == QDialog.Accepted
    box.deleteLater()
    return shared
