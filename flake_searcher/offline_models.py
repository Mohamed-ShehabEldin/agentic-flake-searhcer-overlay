"""Download a chosen local Ollama model. No shell, cloud tags or automatic installs."""
import json
from PyQt5.QtCore import QUrl, QTimer
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkRequest
from PyQt5.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton, QComboBox, QProgressBar

PACKS = (
    ("qwen3-vl:4b", "Vision + text · 3.3 GB"),
    ("qwen3:4b", "Text · 2.5 GB"),
    ("qwen3-vl:8b", "Larger vision + text · 6.2 GB"),
)


class Downloads(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Offline models")
        self.setObjectName("offlineModels")
        self.setMinimumWidth(390)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(22, 20, 22, 20)
        heading = QLabel("Chat on this computer")
        heading.setProperty("heading", True)
        layout.addWidget(heading)
        label = QLabel("While online, install and open Ollama once. Then download a chat model. "
                       "Your flake detectors stay separate.")
        label.setWordWrap(True)
        layout.addWidget(label)
        install = QPushButton("Get Ollama ↗")
        install.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://ollama.com/download")))
        layout.addWidget(install)
        layout.addSpacing(6)
        layout.addWidget(QLabel("Choose a local chat model"))
        self.choice = QComboBox()
        for tag, info in PACKS:
            self.choice.addItem(f"{tag}   ·   {info}", tag)
        layout.addWidget(self.choice)
        self.button = QPushButton("Download model")
        self.button.setProperty("primary", True)
        self.button.clicked.connect(self.start)
        self.button.setAutoDefault(False)
        layout.addWidget(self.button)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.info = QLabel("After download, choose Ollama at the top of Agent and select your model.")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        self.net = QNetworkAccessManager(self)
        self.net.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.job = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.finish("No progress. Check your connection and retry."))
        self.finished.connect(lambda _: self.finish("Closed."))

    def start(self):
        if self.job is not None:
            self.finish("Download cancelled. Retry to resume.")
            return
        tag = self.choice.currentData()
        if tag not in dict(PACKS):
            return
        request = QNetworkRequest(QUrl("http://127.0.0.1:11434/api/pull"))
        request.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.ManualRedirectPolicy)
        request.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        self.info.setText("Connecting to Ollama…")
        self.button.setText("Cancel download")
        self.choice.setEnabled(False)
        self.progress.setValue(0)
        self.timer.start(120000)
        job = self.net.post(request, json.dumps(dict(model=tag, stream=True)).encode())
        self.job = job
        job.readyRead.connect(lambda: self.read(job))
        job.finished.connect(lambda: self.read(job, True))

    def read(self, job, done=False):
        if self.job is not job:
            return
        self.timer.start(120000)
        if job.bytesAvailable() > 2000000:
            self.finish("Unexpected response. Check the Ollama installation.")
            return
        while job.canReadLine() or (done and job.bytesAvailable()):
            try:
                data = json.loads(bytes(job.readLine()))
                if "error" in data:
                    self.finish("Ollama could not download the model. Check disk space and network.")
                    return
                if data.get("status") == "success":
                    self.progress.setValue(100)
                    self.finish("Ready. Select Ollama and choose " + self.choice.currentData() + ".")
                    return
                if data.get("total", 0) > 0:
                    self.progress.setValue(int(100*data.get("completed", 0)/data["total"]))
                self.info.setText("Downloading and verifying model layers…")
            except (AttributeError, TypeError, ValueError, OverflowError):
                self.finish("Could not read the Ollama response.")
                return
        if done:
            self.finish("Download incomplete. Start Ollama on this computer, check internet and retry.")

    def finish(self, message):
        job, self.job = self.job, None
        self.timer.stop()
        if job:
            if job.isRunning():
                job.abort()
            job.deleteLater()
        self.choice.setEnabled(True)
        self.button.setText("Download model")
        self.info.setText(message)
