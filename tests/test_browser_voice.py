"""Exercise the browser boundary on loopback without login, microphone or speakers."""
from contextlib import ExitStack
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch, Mock

from PyQt5.QtCore import QUrl
from PyQt5.QtTest import QTest
from PyQt5.QtWebSockets import QWebSocket

from flake_searcher.provider_controls import CHATGPT
from tools.compare_agent import fixture


class LiveVoiceTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.p = fixture(stack, Path(stack.enter_context(tempfile.TemporaryDirectory()))).p
        p = self.p
        p.provider.setCurrentIndex(CHATGPT)
        p.transport.signed_in = True
        p.catalog_ready([dict(id="test-model", checked=True, effort=[], tools=True, vision=True)])
        self.r = p.native
        self.r.thread = "fixture"
        self.r.active = True
        self.r.identity = self.r.current()
        self.r.proc = Mock()
        self.rpc = stack.enter_context(patch.object(self.r, "rpc"))
        self.open = stack.enter_context(patch("flake_searcher.browser_voice.QDesktopServices.openUrl", return_value=True))
        self.mic = stack.enter_context(patch.object(self.r.audio, "start"))
        self.listen = stack.enter_context(patch.object(p.voice, "listen"))
        self.speak = stack.enter_context(patch.object(p.voice, "speak"))
        self.addCleanup(self.r.reset)

    def wait(self, condition):
        for _ in range(100):
            QTest.qWait(10)
            if condition():
                return
        self.fail("Voice signal timed out")

    def test_no_downgrade_to_text_or_microphone(self):
        self.p.voice.local_only = True
        self.p.hands_free.click()
        self.assertFalse(self.p.hands_free.isChecked())
        self.open.assert_not_called()
        self.p.voice.local_only = False
        self.open.return_value = False
        self.p.hands_free.click()
        self.open.assert_called_once()
        self.assertFalse(self.r.realtime)
        self.assertFalse(self.p.hands_free.isChecked())
        self.listen.assert_not_called()
        self.speak.assert_not_called()
        self.mic.assert_not_called()

    def test_consent_and_two_way_transport(self):
        p, r = self.p, self.r
        p.entry.setText("unsent draft")
        p.hands_free.click()
        b = r.browser_voice
        self.assertTrue(r.realtime)
        self.assertTrue(r.busy)
        self.assertEqual(self.open.call_args.args[0].fragment(), b.token)
        self.assertNotIn(b.token.encode(), b.html)
        self.assertIn(b"Start live voice", b.html)
        self.assertNotIn(b"__BRIDGE__", b.html)
        self.rpc.assert_not_called()
        url = QUrl(f"ws://127.0.0.1:{b.ws.serverPort()}")
        bad = QWebSocket(b.origin)
        bad.connected.connect(lambda: bad.sendTextMessage("wrong"))
        bad.open(url)
        QTest.qWait(60)
        self.assertIsNone(b.page)
        sock = QWebSocket(b.origin)
        messages = []
        sock.textMessageReceived.connect(messages.append)
        sock.connected.connect(lambda: sock.sendTextMessage(b.token))
        sock.open(url)
        self.wait(lambda: messages)
        self.assertEqual(messages, ["ready"])
        self.rpc.assert_not_called()
        offer = "v=0\r\nsynthetic"
        sock.sendTextMessage(offer)
        self.wait(lambda: self.rpc.called)
        self.assertEqual(self.rpc.call_args.args, (6, "thread/realtime/start"))
        params = self.rpc.call_args.kwargs
        self.assertEqual(params["transport"], dict(type="webrtc", sdp=offer))
        self.assertIn("tungsten diselenide", params["prompt"])
        self.assertFalse(params["includeStartupContext"])
        r.audio_event("sdp", {"sdp":"answer"})
        self.assertEqual(messages, ["ready"])
        r.audio_event("started", {})
        self.wait(lambda: len(messages)==2)
        self.assertIn("answer", messages[1])
        sock.sendTextMessage("live")
        self.wait(lambda: b.live)
        self.assertFalse(r.busy)
        r.audio_event("transcript/delta", dict(role="user", delta="hello"))
        self.assertEqual(p.caption.text(), "hello")
        r.audio_event("transcript/done", dict(role="user", text="hello world"))
        r.audio_event("transcript/done", dict(role="assistant", text="Hi"))
        self.assertIn("hello world", p.log.toPlainText())
        self.assertEqual(p.entry.text(), "unsent draft")
        self.assertEqual(self.rpc.call_count, 1)
        self.listen.assert_not_called()
        self.mic.assert_not_called()
        self.speak.assert_not_called()
        sock.close()
        self.wait(lambda: not r.realtime)
        self.assertFalse(p.hands_free.isChecked())

    def test_access_failure_and_cancel_preserve_draft(self):
        self.p.entry.setText("unsent")
        self.p.hands_free.click()
        self.r.audio_event("error", dict(message="private error detail"))
        self.assertNotIn("private error", self.p.log.toPlainText())
        self.assertIn("live audio unavailable", self.p.log.toPlainText())
        self.assertEqual(self.p.entry.text(), "unsent")
        self.assertIsNone(self.r.browser_voice)
        self.assertFalse(self.r.realtime)
        self.listen.assert_not_called()
        self.mic.assert_not_called()
