"""Private, opt-in native conversation checkpoints. Never archive a runtime home."""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID, uuid4
from zipfile import ZipFile, BadZipFile

from PyQt5.QtWidgets import QInputDialog, QMessageBox

from .provider_controls import PROVIDERS, CLAUDE, DEEPSEEK

LIMIT = 128 * 1024 * 1024
ERRORS = (ValueError, OSError, TypeError, KeyError, BadZipFile, RuntimeError, RecursionError, EOFError)


def root():
    return Path.home() / "Agentic Flake Searcher" / "conversations"


class Archive:
    """Store the runtime's own JSONL, plus completed visible turns for the UI."""
    def __init__(self, identity):
        self.provider, self.model = identity[:2]
        self.file = root() / (uuid4().hex + ".chat")
        self.turns = []
        self.session_id = self.source = None
        self.claude = self.provider in (CLAUDE, DEEPSEEK)

    def matches(self, identity):
        return identity[:2] == (self.provider, self.model)

    def commit(self, question, answer):
        if not self.source or not self.source.is_file() or self.source.is_symlink():
            raise ValueError("Missing native session")
        if str(UUID(self.session_id)) != self.session_id:
            raise ValueError("Invalid session")
        size = self.source.stat().st_size
        if not 0 < size <= LIMIT:
            raise ValueError("Invalid checkpoint size")
        turns = self.turns + [[question, answer]]
        meta = dict(version=1, provider=PROVIDERS[self.provider], model=self.model,
                    session=self.session_id, filename=self.source.name, turns=turns)
        content = json.dumps(meta, ensure_ascii=False).encode()
        if len(content) > LIMIT:
            raise ValueError("Conversation too large")
        self.file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.file.parent, delete=False) as f:
            temp = Path(f.name)
        try:
            with ZipFile(temp, "w") as z:
                z.writestr("visible.json", content)
                z.write(self.source, "session.jsonl")
            os.replace(temp, self.file)
            self.filename = self.source.name
            self.turns = turns
        finally:
            temp.unlink(missing_ok=True)

    def read(self, file, destination=None, *, private_login=False):
        if (file.parent != root() or not re.fullmatch(r"[a-f0-9]{32}\.chat", file.name)
                or file.is_symlink() or file.stat().st_size > LIMIT*2 + 4096):
            raise ValueError("Invalid archive")
        with ZipFile(file) as z:
            if (z.namelist() != ["visible.json", "session.jsonl"] or
                    any(i.compress_type or not 0 < i.file_size <= LIMIT for i in z.infolist())):
                raise ValueError("Invalid archive")
            meta = json.loads(z.read("visible.json"))
            if (not isinstance(meta, dict) or meta["version"] != 1 or meta["provider"] != PROVIDERS[self.provider]
                    or meta["model"] != self.model or not isinstance(meta["session"], str)
                    or str(UUID(meta["session"])) != meta["session"] or not isinstance(meta["turns"], list)
                    or not meta["turns"] or any(not isinstance(row, list) or len(row) != 2 or
                    not all(isinstance(s, str) for s in row) for row in meta["turns"])):
                raise ValueError("Incompatible conversation")
            if destination:
                if meta["session"] != self.session_id or meta["turns"] != self.turns:
                    raise ValueError("Checkpoint changed")
                destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                body = z.read("session.jsonl")
                if destination.is_symlink():
                    raise ValueError("Invalid session destination")
                if destination.exists():
                    if destination.read_bytes() != body:
                        if not private_login:
                            raise ValueError("Sign in again to discard stale runtime history")
                        # A failed request may have appended an incomplete turn in
                        # our temporary login directory. Restore only our saved copy.
                        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as f:
                            f.write(body)
                        os.replace(f.name, destination)
                else:
                    with destination.open("xb") as f:
                        f.write(body)
            self.filename = meta["filename"]
            self.session_id, self.turns, self.file = meta["session"], meta["turns"], file

    def restore(self, runtime):
        # Only into a new temporary directory. Never extract supplied paths/config.
        if self.claude:
            project = re.sub(r"[^a-zA-Z0-9]", "-", str(runtime.cwd.resolve()))
            path = Path(runtime.home) / "projects" / project / (self.session_id + ".jsonl")
        else:
            match = re.fullmatch(r"rollout-([0-9]{4})-([0-9]{2})-([0-9]{2})T[0-9-]{8}-"
                                 + re.escape(self.session_id) + r"\.jsonl", self.filename)
            if not match:
                raise ValueError("Invalid rollout filename")
            path = Path(runtime.home).joinpath("sessions", *match.groups(), self.filename)
        login = getattr(getattr(runtime, "panel", None), "transport", None)
        session = getattr(login, "session", None)
        private = (isinstance(session, tempfile.TemporaryDirectory) and
                   runtime.home == session.name and Path(runtime.home).name.startswith("flake-login-")
                   and path.resolve().is_relative_to(Path(runtime.home).resolve()))
        self.read(self.file, path, private_login=private)
        self.source = path
        return path

    def checkpoint(self, runtime, question, answer):
        if runtime.claude:
            candidates = list((Path(runtime.home) / "projects").glob("*/" + self.session_id + ".jsonl"))
            if len(candidates) != 1:
                raise ValueError("No unique Claude transcript")
            self.source = candidates[0]
        self.commit(question, answer)


def manage(runtime):
    p = runtime.panel
    if runtime.busy or runtime.realtime or p.instrument_link.moving() or not p.model_ready():
        p.line("App", "Connect a model and wait for the agent and stage to be idle.")
        return
    identity = runtime.current()
    choices = {}
    try:
        for file in sorted(root().glob("*.chat"), key=lambda f: f.stat().st_mtime, reverse=True):
            try:
                item = Archive(identity)
                item.read(file)
                stamp = datetime.fromtimestamp(file.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                choices[f"{stamp} · {len(item.turns)} exchanges · {file.stem[:8]}"] = file
            except ERRORS:
                continue
        new = "New saved conversation"
        selection, ok = QInputDialog.getItem(p, "Local conversations",
            f"{PROVIDERS[identity[0]]} · {identity[1]}\nChoose a conversation to resume or delete.",
            [new, *choices], 0, False)
        if not ok:
            return
        saved = Archive(identity)
        actions = QMessageBox.Yes | QMessageBox.Cancel
        if selection != new:
            saved.read(choices[selection])
            actions |= QMessageBox.Discard
        question = ("Start a new saved chat?" if selection == new else
                    "Resume this chat with the currently connected account? Discard deletes the local copy.")
        answer = QMessageBox.question(p, "Private device only", question +
            "\nThis replaces the open chat. Completed exchanges, tool results and shared images "
            "can be saved unencrypted under your OS account and sent back to the selected provider. "
            "Anyone using this OS account may have access. Clear closes the chat but keeps saved copies.",
            actions, QMessageBox.Cancel)
        if runtime.current() != identity or runtime.busy or runtime.realtime or p.instrument_link.moving():
            return
        if answer == QMessageBox.Discard and saved.turns:
            if QMessageBox.question(p, "Delete saved chat?", "Permanently delete this local checkpoint?",
                                    QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) == QMessageBox.Yes:
                if runtime.archive and runtime.archive.file == saved.file:
                    p.clear_chat()
                saved.file.unlink()
                p.line("App", "Local checkpoint deleted.")
            return
        if answer != QMessageBox.Yes:
            return
        p.clear_chat()
        runtime.archive = saved
        for user, assistant in saved.turns:
            p.line("You", user)
            p.line("Assistant", assistant)
        p.line("App", ("Saved history. The next message resumes the native session. "
                       "Old approvals and hardware state have expired." if saved.turns else
                       "Local saving enabled for this conversation. Clear to close it."))
    except ERRORS:
        p.line("App", "Cannot open local conversations. Check the folder and selected model.")
