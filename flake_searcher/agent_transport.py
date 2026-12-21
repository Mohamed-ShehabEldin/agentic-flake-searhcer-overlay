"""Asynchronous providers with one cancellable request and no access to stage APIs."""
import base64
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from PyQt5.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, QUrl, pyqtSignal
from PyQt5.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkRequest

from .agent import SCHEMA, parse_reply


def codex_program():
    # QProcess needs the real executable, not an npm .cmd shell wrapper.
    candidates = [shutil.which("codex.exe" if os.name == "nt" else "codex")]
    if sys.platform == "darwin":
        candidates.extend(["/opt/homebrew/bin/codex", "/usr/local/bin/codex",
            "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"])
    if os.name == "nt":
        candidates.append(Path.home() / ".local/bin/codex.exe")
        npm = Path(os.environ.get("APPDATA", str(Path.home()))) / "npm/node_modules/@openai/codex"
        candidates.extend(npm.glob("**/vendor/*-pc-windows-msvc/codex/codex.exe"))
    return next((str(path) for path in candidates if path and Path(path).is_absolute()
                 and Path(path).is_file() and Path(path).parent != Path.cwd()), None)


def private_environment(folder):
    # Keep the operator's normal Codex session, API keys and project config out.
    env = QProcessEnvironment()
    for name in ("PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SystemRoot",
                 "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "PATHEXT",
                 "PROGRAMFILES", "COMSPEC", "USER", "USERNAME"):
        if name in os.environ:
            env.insert(name, os.environ[name])
    env.insert("CODEX_HOME", str(folder))
    return env


class Transport(QObject):
    result = pyqtSignal(object)
    error = pyqtSignal(str)
    connected = pyqtSignal(bool)
    models = pyqtSignal(list)
    catalog = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.session = None
        self.job = None
        self.signed_in = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.timeout)
        self.network = None

    def timeout(self):
        self.cancel()
        self.error.emit("Request timed out. The scan is independent. Try again or switch to Offline.")

    def cancel(self):
        self.timer.stop()
        job, self.job = self.job, None
        if job is not None:
            if isinstance(job, QProcess):
                job.kill()
                job.waitForFinished(500)
            else:
                job.abort()
            job.deleteLater()
        if not self.signed_in:
            self.clear_session()

        self._discard_view()

    def _discard_view(self):
        if self.session:
            try:
                (Path(self.session.name) / "view.png").unlink(missing_ok=True)
            except OSError:
                self.clear_session()
                self.connected.emit(False)
                self.error.emit("Could not clear the temporary image. Session ended.")

    def clear_session(self):
        self.signed_in = False
        if self.session:
            self.session.cleanup()
            self.session = None

    def close(self):
        self.cancel()
        self.clear_session()

    def codex(self, command, text=None, image=None, model="", effort=""):
        program = codex_program()
        if not program:
            if command == "logout":
                self.clear_session()
                self.connected.emit(False)
            self.error.emit("Install the official Codex CLI first, then reopen the app.")
            return
        if command == "login":
            self.close()
            self.session = tempfile.TemporaryDirectory(prefix="flake-login-", ignore_cleanup_errors=True)
        if not self.session:
            self.error.emit("Please sign in with ChatGPT first.")
            return
        home = Path(self.session.name)
        work = home / "empty"
        work.mkdir(exist_ok=True)
        args = [command, "-c", 'cli_auth_credentials_store="file"']
        if command == "exec":
            from .agent_api import MODEL_ID, EFFORTS
            if model and MODEL_ID.fullmatch(model):
                args.extend(["--model", model])
            if effort in EFFORTS:
                args.extend(["-c", f'model_reasoning_effort="{effort}"'])
            schema = home / "response.json"
            schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
            args += ["--sandbox", "read-only", "--ignore-user-config", "--ephemeral",
                     "--skip-git-repo-check", "--disable", "shell_tool", "--disable", "unified_exec",
                     "--disable", "multi_agent", "-c", 'web_search="disabled"',
                     "--output-schema", str(schema), "--color", "never", "-"]
            if image:
                frame = home / "view.png"
                frame.write_bytes(image)
                args[-1:] = ["-i", str(frame), "-"]
        job = QProcess(self)
        self.job = job
        job.setProcessEnvironment(private_environment(home))
        job.setWorkingDirectory(str(work))
        job.finished.connect(lambda code, state: self._codex_done(job, command, code))
        job.errorOccurred.connect(lambda err: self._codex_done(job, command, -1))
        self.timer.start(180000 if command == "login" else 90000)
        job.start(program, args)
        if text:
            job.write(text.encode("utf-8"))
        job.closeWriteChannel()

    def _codex_done(self, job, command, code):
        if self.job is not job:
            return
        self.job = None
        self.timer.stop()
        job.deleteLater()
        if command == "exec":
            self._discard_view()
        if command == "logout":
            self.clear_session()
            self.connected.emit(False)
            if code:
                self.error.emit("Local session cleared. Could not verify provider logout.")
        elif code:
            if command == "login":
                self.clear_session()
            self.error.emit("Codex could not complete the request. Check sign-in, connectivity and CLI version.")
        elif command == "login":
            self.signed_in = True
            self.connected.emit(True)
        else:
            self._decode(bytes(job.readAllStandardOutput()))

    def ollama(self, model=None, text=None, image=None):
        if self.network is None:
            self.network = QNetworkAccessManager(self)
            self.network.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        endpoint = "chat" if text else "tags"
        request = QNetworkRequest(QUrl("http://127.0.0.1:11434/api/" + endpoint))
        request.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.ManualRedirectPolicy)
        if text:
            request.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
            data = dict(model=model, stream=False, format=SCHEMA, options={"num_predict": 1600, "num_ctx": 8192},
                        messages=[{"role": "user", "content": text}])
            if model.startswith("qwen3:"):
                data["think"] = False
            if image:
                data["messages"][0]["images"] = [base64.b64encode(image).decode("ascii")]
            job = self.network.post(request, json.dumps(data).encode())
        else:
            job = self.network.get(request)
        self.job = job
        job.finished.connect(lambda: self._ollama_done(job, endpoint))
        self.timer.start(90000 if text else 5000)

    def _ollama_done(self, job, endpoint):
        if self.job is not job:
            return
        self.job = None
        self.timer.stop()
        job.deleteLater()
        if job.error() or job.attribute(QNetworkRequest.HttpStatusCodeAttribute) != 200:
            self.error.emit("Check Ollama is running and a local chat model is installed. Then reload.")
            return
        self._decode(bytes(job.readAll()), endpoint)

    def _decode(self, raw, endpoint=None):
        try:
            if len(raw) > 1000000:
                raise ValueError()
            text = raw.decode("utf-8")
            if endpoint == "tags":
                self.models.emit([m["name"] for m in json.loads(text)["models"]
                                  if isinstance(m["name"], str) and not m.get("remote_host")
                                  and "cloud" not in m["name"].lower()])
                return
            if endpoint == "chat":
                text = json.loads(text)["message"]["content"]
            reply = parse_reply(text)
        except (TypeError, KeyError, ValueError, RecursionError, AttributeError):
            self.error.emit("Unrecognized reply. No changes made. Try a shorter question.")
        else:
            self.result.emit(reply)

    def cloud(self, provider, key, model="", effort="", text=None, image=None):
        from .agent_api import HOSTS
        if provider not in HOSTS or self.job:
            return
        if not key or not key.isascii() or not key.isprintable():
            self.error.emit("Check the API key and try again.")
            return
        data = dict(provider=provider, key=key, model=model, effort=effort, text=text,
                    schema=SCHEMA, image=base64.b64encode(image).decode("ascii") if image else None)
        job = QProcess(self)
        self.job = job
        job.finished.connect(lambda code, state: self._cloud_done(job, code))
        job.errorOccurred.connect(lambda err: self._cloud_done(job, -1))
        self.timer.start(90000 if text else 25000)
        job.start(sys.executable, ["-I", str(Path(__file__).with_name("agent_api.py"))])
        job.write(json.dumps(data).encode())
        job.closeWriteChannel()

    def _cloud_done(self, job, code):
        if self.job is not job:
            return
        self.job = None
        self.timer.stop()
        job.deleteLater()
        try:
            result = json.loads(bytes(job.readAllStandardOutput())) if not code else {}
            if "catalog" in result:
                self.catalog.emit(result["catalog"])
            elif isinstance(result.get("text"), str):
                self._decode(result["text"].encode("utf-8"))
            else:
                self.error.emit({
                    400: "Model rejected this request. Try default effort or a different chat model.",
                    401: "Key rejected. Disconnect and enter a valid key for this provider.",
                    402: "Check your provider’s API credit balance.",
                    403: "This key lacks access. Check the provider account and model.",
                    404: "Model unavailable. Choose another model.",
                    429: "Usage limit reached. Check your API quota or try later.",
                }.get(result.get("status"), "Connection or response error. Check the provider and network."))
        except (TypeError, ValueError, AttributeError):
            self.error.emit("Could not read the provider reply.")

    def codex_models(self):
        """Use the signed-in Codex app-server catalog, never guess subscription access."""
        program = codex_program()
        if not self.session or not self.signed_in or not program or self.job:
            self.error.emit("Model list unavailable. Use the Codex default.")
            return
        home = Path(self.session.name)
        job = QProcess(self)
        self.job = job
        self.items = []
        job.setProcessEnvironment(private_environment(home))
        job.setWorkingDirectory(str(home / "empty"))
        job.readyReadStandardOutput.connect(lambda: self._catalog_line(job))
        job.finished.connect(lambda *args: self._finish_catalog(job))
        job.errorOccurred.connect(lambda *args: self._finish_catalog(job))
        self.timer.start(16000)
        job.start(program, ["app-server", "-c", 'cli_auth_credentials_store="file"'])
        self._rpc(job, "initialize", {"clientInfo": {"name": "flake_searcher", "version": "1.0"}}, 1)

    @staticmethod
    def _rpc(job, method, params, number=None):
        value = {"method": method, "params": params}
        if number:
            value["id"] = number
        job.write(json.dumps(value).encode() + b"\n")

    def _catalog_line(self, job):
        from .agent_api import model_catalog
        while job is self.job and job.canReadLine():
            try:
                msg = json.loads(bytes(job.readLine()))
                if "method" in msg or "id" not in msg:
                    continue
                if "error" in msg:
                    self._finish_catalog(job)
                elif msg["id"] == 1:
                    self._rpc(job, "initialized", {})
                    self._rpc(job, "model/list", {"limit": 100, "includeHidden": False}, 2)
                elif msg["id"] == 2:
                    batch = msg["result"]
                    self.items.extend(model_catalog("codex", batch["data"]))
                    if batch.get("nextCursor") and len(self.items) < 500:
                        self._rpc(job, "model/list", {"cursor": batch["nextCursor"], "limit": 100}, 2)
                    else:
                        self._finish_catalog(job, self.items)
            except (TypeError, AttributeError, ValueError, KeyError):
                self._finish_catalog(job)

    def _finish_catalog(self, job, items=None):
        if job is self.job:
            self.cancel()
            self.catalog.emit(items or [])
