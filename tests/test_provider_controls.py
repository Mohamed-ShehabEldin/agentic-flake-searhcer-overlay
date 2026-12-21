import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication
from flake_searcher.main_window import MainWindow
from flake_searcher.agent_api import handle, model_catalog, chat_request, read_reply, request_json, ProviderError
from flake_searcher.provider_controls import OPENAI, CLAUDE, DEEPSEEK, CHATGPT
from flake_searcher.agent import SCHEMA


class CloudProtocol(unittest.TestCase):
    def test_each_provider_format_and_effort(self):
        for name, endpoint in [("openai", "/v1/responses"), ("claude", "/v1/messages"),
                               ("deepseek", "/chat/completions")]:
            path, body = chat_request(name, "model-a", "high", "query", None, SCHEMA)
            self.assertEqual(path, endpoint)
            self.assertEqual(body["model"], "model-a")
            self.assertIn("high", str(body))
            self.assertNotIn("api-key", str(body))
        for name in ("openai", "claude", "deepseek"):
            _, body = chat_request(name, "model-a", "", "query", "base64test", SCHEMA)
            self.assertIn("base64test", str(body))
        items = model_catalog("deepseek", [{"id": "text"}, {"id": "both",
            "input_modalities": ["image", "text"], "effort": {"supported_levels": ["high"]}}])
        self.assertFalse(items[0]["vision"])
        self.assertTrue(items[1]["vision"])
        self.assertEqual(items[1]["effort"], ["none", "high"])

    def test_result_extraction(self):
        self.assertEqual(read_reply("openai", {"output": [{"type": "reasoning"}, {"type": "message",
            "content": [{"type": "output_text", "text": "output"}]}]}), "output")
        self.assertEqual(read_reply("claude", {"content": [{"type": "thinking"},
                                                            {"type": "text", "text": "output"}]}), "output")
        self.assertEqual(read_reply("deepseek", {"choices": [
            {"message": {"reasoning_content": "private", "content": "output"}}]}), "output")

    def test_catalog_defaults_capabilities_and_pages(self):
        data = model_catalog("codex", [{"model": "hidden", "hidden": True}, {"model": "model-b"},
            {"model": "preferred", "isDefault": True, "inputModalities": ["text"],
             "supportedReasoningEfforts": [{"reasoningEffort": "medium"}]}])
        self.assertEqual([x["id"] for x in data], ["preferred", "model-b"])
        self.assertFalse(data[0]["vision"])
        self.assertEqual(data[0]["effort"], ["medium"])
        with patch("flake_searcher.agent_api.request_json", side_effect=[
            {"data": [{"id": "one"}], "has_more": True, "last_id": "one"},
            {"data": [{"id": "two", "capabilities": {"effort": {"low": {"supported": True}}}}]}]) as call:
            items = handle({"provider": "claude", "key": "fixture"})["catalog"]
            self.assertIn("after_id=one", call.call_args.args[-1])
            self.assertEqual(items[1]["effort"], ["low"])

    @patch("flake_searcher.agent_api.http.client.HTTPSConnection")
    def test_no_credential_forwarding_or_redirects(self, connection):
        client = connection.return_value
        client.getresponse.return_value.status = 307
        with self.assertRaises(ProviderError):
            request_json("claude", "example", "/v1/models")
        self.assertEqual(client.request.call_count, 1)
        self.assertEqual(connection.call_args.args[0], "api.anthropic.com")
        self.assertEqual(client.request.call_args.args[-1]["x-api-key"], "example")
        client.close.assert_called_once()


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.panel = self.window.agent
        self.window.tab_widget.setCurrentWidget(self.panel)
        self.app.processEvents()

    def test_dictation_is_editable_even_for_stop(self):
        p = self.panel
        self.assertTrue(p.hands_free.isVisible() and p.talk.isVisible())
        with patch.object(p.voice, "listen"), patch.object(p, "send") as send:
            p.talk.click()
            p.voice.transcript.emit("stop")
            self.assertEqual(p.entry.text(), "stop")
            self.assertFalse(p.talk.isChecked())
            send.assert_not_called()

    def test_sign_out_drops_keys_and_provider_history(self):
        p = self.panel
        for index in (CLAUDE, OPENAI, DEEPSEEK):
            p.provider.setCurrentIndex(index)
            with patch("flake_searcher.provider_controls.ask_key", return_value="secret-fixture"), \
                    patch.object(p.transport, "cloud") as api:
                p.account_action()
                p.catalog_ready([dict(id="model-id", effort=["high"])])
                p.effort.setCurrentIndex(1)
                p.entry.setText("question")
                p.send()
                self.assertEqual(api.call_args.args[2:4], ("model-id", "high"))
                self.assertNotIn("secret-fixture", p.log.toPlainText())
                self.assertNotIn("secret-fixture", api.call_args.args[4])
                p.provider.setCurrentIndex(CHATGPT)
                self.assertFalse(p.api_key)
                self.assertFalse(p.history)

    def test_codex_model_and_effort_passed_on_each_turn(self):
        p = self.panel
        p.provider.setCurrentIndex(CHATGPT)
        p.transport.signed_in = True
        with patch.object(p.transport, "codex") as ask:
            p.catalog_ready([dict(id="a"), dict(id="b", effort=["medium"])])
            p.model.setCurrentIndex(1)
            p.effort.setCurrentIndex(1)
            p.entry.setText("discuss an image")
            p.send()
            self.assertEqual(ask.call_args.args[-2:], ("b", "medium"))
