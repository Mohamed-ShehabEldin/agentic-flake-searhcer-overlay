"""Test the subprocess and HTTP adapters without using credentials or the network."""
import json
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch

from PyQt5.QtCore import QProcess
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from flake_searcher.agent_transport import Transport
from flake_searcher.agent import Reply

# A child process exercises real Qt pipes, environment isolation and UTF-8.
CLI_FIXTURE = r"""
import json, os, sys, pathlib
root = pathlib.Path(os.environ["CODEX_HOME"])
assert pathlib.Path.cwd().resolve() == (root / "empty").resolve()
assert "OPENAI_API_KEY" not in os.environ
if sys.argv[1] == "app-server":
    request = json.loads(sys.stdin.readline())
    assert request["method"] == "initialize"
    print(json.dumps({"id": request["id"], "result": {}}), flush=True)
    assert json.loads(sys.stdin.readline())["method"] == "initialized"
    request = json.loads(sys.stdin.readline())
    assert request["method"] == "account/login/start"
    assert request["params"]["type"] == "chatgpt"
    print(json.dumps({"id": request["id"], "result": {
        "type": "chatgpt", "loginId": "test", "authUrl": "https://auth.openai.com/oauth/authorize?state=test"}}), flush=True)
    print(json.dumps({"method": "account/login/completed", "params": {"loginId": "test", "success": True}}), flush=True)
    sys.stdin.read()
elif sys.argv[1] == "exec":
    assert "--ephemeral" in sys.argv and "read-only" in sys.argv
    assert "shell_tool" in sys.argv and "unified_exec" in sys.argv
    assert json.loads(sys.stdin.buffer.read()) == {"question": "5×?"}
    assert pathlib.Path(sys.argv[sys.argv.index("-i") + 1]).read_bytes() == b"test image"
    print(json.dumps(dict(reply="Which material?", action="none")))
else:
    assert sys.argv[1] == "logout"
"""


class FakeCLI(QProcess):
    def start(self, program, args):
        super().start(sys.executable, ["-I", "-c", CLI_FIXTURE, *args])


class ProviderTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.link = Transport()
        self.addCleanup(self.link.close)

    def complete(self):
        for _ in range(500):
            QTest.qWait(10)
            if self.link.job is None:
                return
        self.fail("No reply from CLI fixture")

    def test_login_talk_vision_logout(self):
        events, replies, errors, urls = [], [], [], []
        self.link.login_browser.connect(urls.append)
        self.link.result.connect(replies.append)
        self.link.error.connect(errors.append)
        self.link.connected.connect(events.append)
        with patch("flake_searcher.agent_transport.codex_program", return_value="fixture"), \
                patch("flake_searcher.agent_transport.QProcess", FakeCLI):
            self.link.codex("login")
            self.complete()
            self.assertFalse(errors)
            self.assertTrue(self.link.signed_in)
            self.assertEqual(urls, ["https://auth.openai.com/oauth/authorize?state=test"])
            root = Path(self.link.session.name)
            self.link.codex("exec", '{"question":"5×?"}', b"test image")
            self.complete()
            self.assertFalse(errors)
            self.assertEqual(replies, [Reply("Which material?")])
            self.assertFalse((root / "view.png").exists())
            self.link.codex("logout")
            self.complete()
            self.assertEqual(events, [True, False])
            self.assertFalse(root.exists())

    def test_ollama_replies_and_model_selection(self):
        events, names = [], []
        self.link.result.connect(events.append)
        self.link.models.connect(names.extend)
        self.link._decode(json.dumps({"models": [
            {"name": "local-chat"}, {"name": "remote-cloud"},
            {"name": "elsewhere", "remote_host": "https://example.org"}]}).encode(), "tags")
        self.assertEqual(names, ["local-chat"])
        self.link._decode(json.dumps({"message": {
            "content": json.dumps(dict(reply="Check?", action="inspect"))}}).encode(), "chat")
        self.assertEqual(events, [Reply("Check?", "inspect")])
