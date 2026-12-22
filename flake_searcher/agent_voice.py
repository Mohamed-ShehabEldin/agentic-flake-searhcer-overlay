"""Platform speech and an optional local neural voice and dictation worker."""
import os
import re
import sys
from pathlib import Path

from . import neural_voice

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
  [Console]::Error.WriteLine("ready")
  $heard = $r.Recognize([TimeSpan]::FromSeconds(8))
  if ($heard -and $heard.Confidence -ge 0.55) { [Console]::Write($heard.Text) }
} finally { $r.Dispose() }
"""


def spoken_text(text):
    """Keep signs audible even on speech engines that discard punctuation."""
    text = re.sub(r"(?<!\w)([+−-])([XYZ])\b",
                  lambda m: ("positive " if m[1] == "+" else "negative ") + m[2], text)
    text = re.sub(r"(?<!\w)([+−-])(?=\d)",
                  lambda m: "plus " if m[1] == "+" else "minus ", text)
    text = re.sub(r"\brev/s\b", "revolutions per second", text)
    if len(text) > 700:
        end = max((m.end() for m in re.finditer(r"[.!?](?=\s)", text[:650])), default=0)
        return (text[:end] + " Read the full reply in chat.").strip()
    return text


class Voice(QObject):
    transcript = pyqtSignal(str)
    failed = pyqtSignal()
    status = pyqtSignal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.listener = None
        self.building = False
        self.last_error = ""
        self.engine = None
        self.player = self.setup = None
        self.speaker = 0 if neural_voice.ready() else None
        self.local_only = False
        self.limit = QTimer(self)
        self.limit.setSingleShot(True)
        self.limit.timeout.connect(self.finish)

    def menu(self, parent):
        from PyQt5.QtWidgets import QMenu, QMessageBox
        from PyQt5.QtCore import QPoint
        options = QMenu()
        system = options.addAction("System voice and dictation")
        voices = [options.addAction(f"Local English · {name}") for name in ("Voice 1", "Voice 2")]
        for action, value in zip([system, *voices], (None, 0, 3)):
            action.setCheckable(True)
            action.setChecked(value == self.speaker)
        chosen = options.exec_(parent.quick.mapToGlobal(QPoint(0, 0)))
        if not chosen:
            return
        parent.hands_free.setChecked(False)
        self.stop()
        if chosen == system:
            self.speaker = None
            parent.say("System voice and dictation selected.")
            return
        speaker = 0 if chosen == voices[0] else 3
        if neural_voice.ready():
            self.speaker = speaker
            self.speak("I'm ready. What are we looking for today?")
            return
        if self.setup:
            parent.line("App", "Speech setup is still running.")
            return
        if QMessageBox.question(parent, "Download offline speech?",
                "Download Kokoro and Whisper for English voice and dictation? "
                "About 550 MB from GitHub and PyPI. Allow 1.5 GB free space. "
                "Audio stays on this PC. Sent transcripts go to the selected chat provider.",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        self.setup = job = QProcess(self)
        def progress():
            lines = bytes(job.readAllStandardOutput()).decode("utf8", "replace").splitlines()
            if lines:
                parent.voice_status(lines[-1])
        def finish(code):
            if self.setup is not job:
                return
            self.setup = None
            job.deleteLater()
            parent.voice_status("")
            if code or not neural_voice.ready():
                parent.line("App", "Speech setup failed. Check storage and network. System speech is available.")
                return
            self.speaker = speaker
            parent.line("App", "Local English voice and dictation are ready.")
        job.readyReadStandardOutput.connect(progress)
        job.finished.connect(lambda code, _: finish(code))
        job.errorOccurred.connect(lambda _: finish(-1))
        job.start(sys.executable, ["-I", str(neural_voice.__file__), "install"])

    def silence(self):
        if self.engine:
            self.engine.stop()
        if self.player:
            player, self.player = self.player, None
            player.finished.connect(player.deleteLater)
            player.kill()
            if player.state() == QProcess.NotRunning:
                player.deleteLater()

    def speak(self, text):
        text = spoken_text(text)
        if self.speaker is not None:
            self.silence()
            self.player = job = QProcess(self)
            def finished(code):
                if self.player is job:
                    self.player = None
                    job.deleteLater()
                    if code:
                        self.last_error = "Local speech failed. Check output or select System voice in Actions."
                        self.failed.emit()
            job.finished.connect(lambda code, _: finished(code))
            job.errorOccurred.connect(lambda _: finished(-1))
            job.start(sys.executable, ["-I", str(neural_voice.__file__), "speak", str(self.speaker)])
            job.write(text.encode("utf-8"))
            job.closeWriteChannel()
            return True
        try:
            if not self.engine:
                from PyQt5.QtTextToSpeech import QTextToSpeech
                if not QTextToSpeech.availableEngines():
                    return False
                self.engine = QTextToSpeech(self)
            self.engine.stop()
            self.engine.say(text)
            return True
        except (ImportError, RuntimeError):
            return False

    def listen(self):
        self.stop()
        self.building = False
        self.last_error = ""
        if self.speaker is not None:
            program, args = sys.executable, ["-I", str(neural_voice.__file__), "listen"]
        elif sys.platform == "darwin":
            from .voice_macos.build import BINARY, HERE
            source = HERE / "listen.m"
            build = HERE / "build.py"
            self.building = (not BINARY.is_file() or
                             BINARY.stat().st_mtime < max(source.stat().st_mtime, build.stat().st_mtime))
            program, args = (sys.executable, ["-I", str(build)]) if self.building else (str(BINARY), ["--local-only"] if self.local_only else [])
        elif sys.platform == "win32":
            path = Path(os.environ.get("SystemRoot", "C:/Windows"))
            program = str(path / "System32/WindowsPowerShell/v1.0/powershell.exe")
            args = ["-NoProfile", "-NonInteractive", "-Command", RECOGNIZE]
        else:
            self.failed.emit()
            return
        self.status.emit("Preparing speech…" if self.building else "Starting microphone…")
        job = QProcess(self)
        self.listener = job
        job.finished.connect(lambda code, state: self.finish(job, code))
        job.errorOccurred.connect(lambda err: self.finish(job))
        job.readyReadStandardError.connect(lambda: self.ready(job))
        self.limit.start(90000)
        job.start(program, args)

    def ready(self, job):
        if self.listener is job and b"ready" in bytes(job.readAllStandardError()):
            self.limit.start(30000)
            self.status.emit("Listening…")

    def finish(self, job=None, code=-1):
        if not self.listener or (job is not None and self.listener is not job):
            return
        text = bytes(self.listener.readAllStandardOutput()).decode("utf-8", "replace") if code == 0 else ""
        self.stop()
        if self.building and not code:
            self.listen()
            return
        if code:
            if self.speaker is not None:
                self.last_error = "Local dictation failed. Check microphone access or select System voice."
            elif self.building:
                self.last_error = "Install Apple Command Line Tools (xcode-select --install), then retry."
            elif sys.platform == "darwin":
                self.last_error = {
                    2: "Allow Microphone access in System Settings → Privacy & Security.",
                    3: "Allow Speech Recognition in System Settings → Privacy & Security.",
                    4: "Speech recognition unavailable. Check the Mac language and network.",
                    5: "Check the selected microphone in Sound settings.",
                    9: "On-device recognition unavailable for this language. Check Mac speech downloads or type instead.",
                }.get(code, "Could not hear a complete phrase. Check Mac speech and microphone access.")
            self.failed.emit()
        else:
            self.transcript.emit(text.strip())

    def stop(self):
        self.limit.stop()
        self.silence()
        if self.listener:
            job, self.listener = self.listener, None
            job.kill()
            job.waitForFinished(500)
            job.deleteLater()
