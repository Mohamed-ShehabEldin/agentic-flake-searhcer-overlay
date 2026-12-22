"""Reviewable scientific computation in a short-lived JS engine without host bindings."""
import json
import sys
from pathlib import Path

from PyQt5.QtCore import QCoreApplication, QEventLoop, QProcess, QProcessEnvironment, QTimer


def worker():
    from PyQt5.QtQml import QJSEngine
    app = QCoreApplication([])
    engine = QJSEngine()
    # Never install host objects, network clients, modules, or Qt extensions.
    source = sys.stdin.buffer.read(32001).decode("utf8")
    if len(source) > 8000:
        return 1
    result = engine.evaluate('"use strict"; JSON.stringify((function(){\n' + source + '\n})())')
    if result.isError() or not result.isString():
        return 1
    data = result.toString().encode("utf8")
    if len(data) > 24000:
        return 1
    sys.stdout.buffer.write(data)
    return 0


def calculate(source, still_allowed):
    import os
    from tempfile import TemporaryDirectory
    if not isinstance(source, str) or not 1 <= len(source) <= 8000 or not still_allowed():
        raise ValueError()
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        loop = QEventLoop()
        job = QProcess()
        env = QProcessEnvironment()
        for key in ("SystemRoot", "WINDIR", "PATH", "LANG"):
            if key in os.environ:
                env.insert(key, os.environ[key])
        job.setProcessEnvironment(env)
        job.setWorkingDirectory(folder)
        job.setStandardErrorFile(QProcess.nullDevice())
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        watch = QTimer()
        watch.timeout.connect(lambda: None if still_allowed() else loop.quit())
        job.finished.connect(loop.quit)
        job.errorOccurred.connect(loop.quit)
        job.start(sys.executable, ["-I", str(Path(__file__).resolve()), "--calculate"])
        job.write(source.encode("utf8"))
        job.closeWriteChannel()
        timeout.start(4000)
        watch.start(100)
        loop.exec_()
        watch.stop()
        timeout.stop()
        if job.state() != QProcess.NotRunning:
            job.kill()
            job.waitForFinished(500)
            raise ValueError()
        if job.exitCode() or job.exitStatus() != QProcess.NormalExit or not still_allowed():
            raise ValueError()
        return json.loads(bytes(job.readAllStandardOutput()))


def review(tools, source):
    from PyQt5.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout
    from .desktop_review import available
    from .instrument_tools import text
    if not available(tools) or not isinstance(source, str) or not 1 <= len(source) <= 8000:
        raise ValueError()
    dialog = QDialog(tools.panel)
    dialog.setWindowTitle("Run a local calculation?")
    layout = QVBoxLayout(dialog)
    label = QLabel("Review the JavaScript. It runs in a separate process with no app, file or motor "
                   "tools. The returned value will go to " + tools.panel.provider.currentText() + ".")
    label.setWordWrap(True)
    layout.addWidget(label)
    code = QPlainTextEdit()
    code.setReadOnly(True)
    code.setPlainText(source)
    layout.addWidget(code)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText("Run calculation")
    buttons.button(QDialogButtonBox.Cancel).setDefault(True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(570, 410)
    agreed = dialog.exec_()
    dialog.deleteLater()
    if not agreed or not available(tools):
        tools.read_only = True
        return text("Calculation declined. Do not retry.", True)
    try:
        return text(dict(result=calculate(source, lambda: available(tools))))
    except (ValueError, RuntimeError, OSError, RecursionError):
        return text("Calculation failed or timed out. Check the code and return a small JSON value.", True)


if __name__ == "__main__" and sys.argv[1:] == ["--calculate"]:
    raise SystemExit(worker())
