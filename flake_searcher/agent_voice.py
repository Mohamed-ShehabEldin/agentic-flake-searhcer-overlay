"""One user-initiated utterance via the installed Windows speech recognizer."""
import os
from pathlib import Path

from PyQt5.QtCore import QObject, QProcess, QTimer, pyqtSignal


# Fixed script only. No transcript, chat text, file name or model output is interpolated.
RECOGNIZE = """
$ErrorActionPreference='Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine
try {
  $r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $r.SetInputToDefaultAudioDevice()
  $heard = $r.Recognize([TimeSpan]::FromSeconds(8))
  if ($heard -and $heard.Confidence -ge 0.55) { [Console]::Write($heard.Text) }
} finally { $r.Dispose() }
"""


class Voice(QObject):
    transcript = pyqtSignal(str)
    failed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.listener = None
        self.engine = None
        self.limit = QTimer(self)
        self.limit.setSingleShot(True)
        self.limit.timeout.connect(self.finish)

    def speak(self, text):
        try:
            if not self.engine:
                from PyQt5.QtTextToSpeech import QTextToSpeech
                if not QTextToSpeech.availableEngines():
                    return False
                self.engine = QTextToSpeech(self)
            self.engine.stop()
            self.engine.say(text[:700])
            return True
        except (ImportError, RuntimeError):
            return False

    def listen(self):
        self.stop()
        path = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        job = QProcess(self)
        self.listener = job
        job.finished.connect(lambda code, state: self.finish(job, code))
        job.errorOccurred.connect(lambda err: self.finish(job))
        self.limit.start(30000)
        job.start(str(path), ["-NoProfile", "-NonInteractive", "-Command", RECOGNIZE])

    def finish(self, job=None, code=-1):
        if not self.listener or (job is not None and self.listener is not job):
            return
        text = bytes(self.listener.readAllStandardOutput()).decode("utf-8", "replace") if code == 0 else ""
        self.stop()
        if code:
            self.failed.emit()
        else:
            self.transcript.emit(text.strip())

    def stop(self):
        self.limit.stop()
        if self.engine:
            self.engine.stop()
        if self.listener:
            job, self.listener = self.listener, None
            job.kill()
            job.waitForFinished(500)
            job.deleteLater()
