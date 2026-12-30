"""Platform speech and an optional local neural voice and dictation worker."""
import base64
import os
import json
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
$failure = 20
try {
  $r = New-Object System.Speech.Recognition.SpeechRecognitionEngine
  $r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $r.InitialSilenceTimeout = [TimeSpan]::FromSeconds(8)
  $failure = 21
  $r.SetInputToDefaultAudioDevice()
  $failure = 22
  $events = 'AudioLevelUpdated','SpeechDetected','SpeechHypothesized','RecognizeCompleted'
  foreach ($name in $events) {
    Register-ObjectEvent -InputObject $r -EventName $name -SourceIdentifier $name | Out-Null
  }
  $r.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Single)
  [Console]::Error.WriteLine('ready')
  $sound = $false
  $speech = $false
  while ($true) {
    $eventRecord = Wait-Event -Timeout 30
    if (!$eventRecord) { exit 22 }
    $detail = $eventRecord.SourceEventArgs
    Remove-Event -EventIdentifier $eventRecord.EventIdentifier
    switch ($eventRecord.SourceIdentifier) {
      'AudioLevelUpdated' {
        if (!$sound -and $detail.AudioLevel -gt 0) {
          $sound = $true
          [Console]::Error.WriteLine('sound')
        }
      }
      'SpeechDetected' {
        $speech = $true
        if (!$sound) {
          $sound = $true
          [Console]::Error.WriteLine('sound')
        }
      }
      'SpeechHypothesized' {
        $speech = $true
        $bytes = [Text.Encoding]::UTF8.GetBytes($detail.Result.Text)
        [Console]::Error.WriteLine('partial ' + [Convert]::ToBase64String($bytes))
      }
      'RecognizeCompleted' {
        if ($detail.Error -or $detail.Cancelled) { exit 22 }
        $heard = $detail.Result
        if ($heard -and $heard.Confidence -ge 0.55) {
          [Console]::Write($heard.Text)
        } elseif ($speech -or $heard) {
          [Console]::Error.WriteLine('uncertain')
        } elseif ($sound) {
          [Console]::Error.WriteLine('noise')
        } else {
          [Console]::Error.WriteLine('quiet')
        }
        exit 0
      }
    }
  }
} catch {
  exit $failure
} finally {
  foreach ($name in $events) {
    Unregister-Event -SourceIdentifier $name -ErrorAction SilentlyContinue
  }
  if ($r) { $r.Dispose() }
}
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


def audio_error(code):
    return {11: "Audio key rejected. Reconnect your provider.",
            12: "This account lacks access to the requested audio service.",
            13: "The provider requires payment for audio.",
            14: "Audio endpoint or model unavailable.",
            15: "The audio service is rate limited. Try later.",
            16: "Audio quota exhausted. Check the provider's API billing.",
            17: "The audio service rejected the request."}.get(code)


class Voice(QObject):
    preview = pyqtSignal(str)
    transcript = pyqtSignal(str)
    failed = pyqtSignal()
    status = pyqtSignal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.listener = None
        self.overlap = False
        self.draft = False
        self.waveform = "auto"
        self.browser_voice_name = ""
        self.building = False
        self.last_error = ""
        self.input_hint = ""
        self._events = b""
        self.engine = None
        self.player = self.setup = None
        self.speaker = 0 if neural_voice.ready() else None
        self.local_only = False
        self.route = None
        self.limit = QTimer(self)
        self.limit.setSingleShot(True)
        self.limit.timeout.connect(self.finish)

    def provider_option(self, parent):
        from .provider_controls import API, CHATGPT, OLLAMA
        index = parent.provider.currentIndex()
        provider = "ollama" if index == OLLAMA else API.get(index)
        if provider == "claude":
            return None, "Claude API · use local or system speech"
        if index == CHATGPT:
            return None, "White mic · local or system dictation"
        if provider and parent.model_ready() and (not self.local_only or provider == "ollama"):
            return provider, parent.provider.currentText() + " · voice and dictation"
        return None, ""

    def select_route(self, parent, provider):
        from PyQt5.QtWidgets import QInputDialog, QMessageBox
        route = dict(provider=provider)
        if provider == "ollama":
            names = [parent.model.itemText(i) for i in range(parent.model.count())]
            for key, label, preferred in (("asr", "Audio transcription model", "gemma4"),
                                          ("tts", "Speech generation model", "phonon")):
                initial = next((i for i, n in enumerate(names) if n.startswith(preferred)), 0)
                name, ok = QInputDialog.getItem(parent, "Installed Ollama speech models",
                    label + ". Requires a compatible local model.", names, initial, False)
                if not ok or not name:
                    return
                route[key] = name
        elif QMessageBox.question(parent, "Enable provider audio?",
                "Send microphone clips for transcription and spoken reply text for AI speech to "
                + parent.provider.currentText() + " for this session? Separate API charges apply. "
                "Use a local voice to keep audio on this PC.",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        if provider == "openai":
            from .provider_audio import VOICES
            name, ok = QInputDialog.getItem(parent, "OpenAI speech", "Voice for spoken replies",
                                            list(VOICES), 0, False)
            if not ok:
                return
            route["voice"] = name
        self.route = route
        parent.line("App", "AI voice and dictation enabled through " + parent.provider.currentText()
                    + ". Switching accounts or providers turns this off.")

    def audio_job(self, job, text=None):
        from . import provider_audio
        data = self.route.copy()
        if data["provider"] != "ollama":
            data["key"] = self.parent().api_key
        if text:
            # Never read a generated path or link to a hosted speech service.
            if data["provider"] != "ollama":
                text = re.sub(r"(?im)(?:^|\s)(?:[a-z]:[\\/]|/|\\\\|file:|https?://|~/)[^\n]*",
                              " [see link on screen]", text)
            data["text"] = text
        job.start(sys.executable, ["-I", str(provider_audio.__file__)])
        job.write(json.dumps(data).encode())
        job.closeWriteChannel()

    def waveform_mode(self, parent):
        from .provider_controls import CHATGPT, OPENAI, OFFLINE, OLLAMA
        index = parent.provider.currentIndex()
        if index == OFFLINE or parent._comparison is not None or (self.local_only and self.waveform == "auto"):
            return "standard"
        if self.waveform == "auto":
            return "live" if index == CHATGPT else "standard" if index == OLLAMA else "browser"
        if self.waveform == "live" and index not in (CHATGPT, OPENAI):
            return "browser"
        return self.waveform

    def menu(self, parent):
        from PyQt5.QtWidgets import QMenu, QMessageBox
        from PyQt5.QtCore import QPoint
        options = QMenu()
        from .provider_controls import CHATGPT, OPENAI, OFFLINE
        index = parent.provider.currentIndex()
        modes = {}
        if index != OFFLINE:
            options.addSection("Hands-free waveform")
            labels = {"auto": "Automatic", "browser": "Browser speech", "standard": "Use dictation and spoken replies"}
            if index in (CHATGPT, OPENAI):
                labels["live"] = "ChatGPT live audio" if index == CHATGPT else "OpenAI realtime API · billed"
            for mode, title in labels.items():
                action = options.addAction(title)
                action.setCheckable(True)
                action.setChecked(self.waveform == mode)
                action.setEnabled(mode == "standard" or not self.local_only)
                modes[action] = mode
        options.addSection("White mic and spoken replies")
        provider, label = self.provider_option(parent)
        if self.route and self.route.get("voice"):
            label += " · " + self.route["voice"]
        online = options.addAction(label) if label else None
        if online:
            online.setEnabled(bool(provider))
            online.setCheckable(True)
            online.setChecked(bool(self.route))
        overlap = options.addAction("Allow voice interruptions · headphones")
        overlap.setCheckable(True)
        overlap.setChecked(parent.interrupt_voice)
        system = options.addAction("System voice and dictation")
        voices = [options.addAction(f"Local English · {name}") for name in ("Voice 1", "Voice 2")]
        for action, value in zip([system, *voices], (None, 0, 3)):
            action.setCheckable(True)
            action.setChecked(not self.route and value == self.speaker)
        chosen = options.exec_(parent.quick.mapToGlobal(QPoint(0, 0)))
        if not chosen:
            return
        parent.hands_free.setChecked(False)
        self.stop()
        if chosen in modes:
            self.waveform = modes[chosen]
            parent.policy.refresh()
            warning = (" Continuous microphone audio will go to OpenAI. Anyone nearby may be heard."
                       if self.waveform == "live" else " Your browser may send audio to its speech service."
                       if self.waveform == "browser" else "")
            if self.waveform == "auto":
                warning = " " + parent.policy.notice()
            parent.line("App", "Waveform · " + labels[self.waveform] + "." + warning + " Tap the waveform to begin.")
            return
        if chosen == overlap:
            parent.interrupt_voice = overlap.isChecked()
            parent.line("App", "The microphone will also listen during replies. Use headphones to avoid echo."
                        if parent.interrupt_voice else "The microphone will wait for replies to finish.")
            return
        if chosen == online and provider:
            self.select_route(parent, provider)
            return
        self.route = None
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
        if self.route or self.speaker is not None:
            self.silence()
            self.player = job = QProcess(self)
            def finished(code):
                if self.player is job:
                    self.player = None
                    job.deleteLater()
                    if code:
                        self.last_error = (audio_error(code) or "Provider speech failed. Check audio model support, access and output."
                                           if self.route else "Local speech failed. Check output or select System voice in Actions.")
                        self.failed.emit()
            job.finished.connect(lambda code, _: finished(code))
            job.errorOccurred.connect(lambda _: finished(-1))
            if self.route:
                self.audio_job(job, text)
                return True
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

    def listen(self, overlap=False, *, draft=False):
        if not overlap:
            self.stop()
        elif self.listener:
            return
        self.overlap = overlap
        self.draft = draft
        self._events = b""
        self.input_hint = ""
        self.building = False
        self.last_error = ""
        if self.route:
            program, args = None, None
        elif self.speaker is not None:
            program, args = sys.executable, ["-I", str(neural_voice.__file__), "listen"]
        elif sys.platform == "darwin":
            from .voice_macos.build import BINARY, HERE
            source = HERE / "listen.m"
            build = HERE / "build.py"
            self.building = (not BINARY.is_file() or
                             BINARY.stat().st_mtime < max(source.stat().st_mtime, build.stat().st_mtime))
            from .provider_controls import OFFLINE, OLLAMA
            panel = self.parent()
            local = self.local_only or (not draft and hasattr(panel, "provider")
                                        and panel.provider.currentIndex() in (OFFLINE, OLLAMA))
            program, args = ((sys.executable, ["-I", str(build)]) if self.building
                             else (str(BINARY), ["--local-only"] if local else []))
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
        if self.route:
            self.audio_job(job)
        else:
            job.start(program, args)

    def ready(self, job):
        if self.listener is not job:
            return
        # A pipe read may split a line or contain several revisions. Only
        # stdout from a successful, current worker can submit a final phrase.
        data = self._events + bytes(job.readAllStandardError())
        *lines, tail = data.split(b"\n")
        self._events = tail[:16384]
        for line in lines:
            if self.listener is not job:
                return
            line = line.rstrip(b"\r")
            if line == b"transcribing":
                self.limit.start(65000)
                self.status.emit("Transcribing…")
            elif line == b"ready":
                self.limit.start(30000)
                self.status.emit("Listening…")
            elif line == b"sound":
                self.status.emit("Listening · sound detected")
            elif line.startswith(b"partial ") and len(line) <= 16384:
                try:
                    words = base64.b64decode(line[8:], validate=True).decode("utf-8")
                except ValueError:
                    continue
                self.preview.emit(words[:2000])
            elif line == b"uncertain":
                self.input_hint = "Speech detected, but the words were unclear. Check the speech language and try again."
            elif line == b"noise":
                self.input_hint = "Sound detected, but no clear speech. Check the input level and speak closer to the mic."
            elif line == b"quiet":
                self.input_hint = "No input confirmed. Check the default microphone, mute and input volume."

    def finish(self, job=None, code=-1):
        if not self.listener or (job is not None and self.listener is not job):
            return
        self.ready(self.listener)
        text = bytes(self.listener.readAllStandardOutput()).decode("utf-8", "replace") if code == 0 else ""
        # A timed-out or rejected dictation can still be reviewed by hand.
        # Cancellation, stale workers and hands-free turns never retain it.
        keep_preview = self.draft and not text.strip() and (job is None or code == 0)
        self.stop(keep_playback=self.overlap and not text and not code, keep_preview=keep_preview)
        if self.building and not code:
            self.listen(draft=self.draft)
            return
        if code:
            if job is None:
                self.last_error = "Speech timed out before a final result. Try a shorter phrase and pause."
            elif self.route:
                self.last_error = audio_error(code) or "Provider dictation failed. Check microphone, audio model and provider access."
            elif self.speaker is not None:
                self.last_error = "Local dictation failed. Check microphone access or select System voice."
            elif sys.platform == "win32":
                self.last_error = {
                    20: "Windows dictation couldn't start. Check the installed speech language or choose Local English.",
                    21: "Can't open the default microphone. Check Windows Sound input and desktop microphone access.",
                    22: "Windows speech recognition stopped. Check the microphone and speech language.",
                }.get(code, "Windows speech failed. Check the microphone and speech settings.")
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

    def stop(self, keep_playback=False, *, keep_preview=False):
        self.limit.stop()
        self._events = b""
        if not keep_preview:
            self.preview.emit("")
        if not keep_playback:
            self.silence()
        if self.listener:
            job, self.listener = self.listener, None
            job.kill()
            job.waitForFinished(500)
            job.deleteLater()
