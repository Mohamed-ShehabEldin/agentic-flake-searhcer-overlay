import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication
from flake_searcher.main_window import MainWindow
from flake_searcher.agent_api import handle, model_catalog, chat_request, read_reply, request_json, ProviderError
from flake_searcher.provider_controls import OPENAI, CLAUDE, DEEPSEEK, CHATGPT, OLLAMA, OFFLINE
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

    def test_native_default_and_expert_visibility_preserve_the_selected_thread(self):
        p = self.panel
        with patch.object(p.transport, "ollama"), patch.object(p.native, "ask") as ask:
            for provider in (CHATGPT, OPENAI, OLLAMA, CLAUDE, DEEPSEEK):
                with self.subTest(provider=provider):
                    p.provider.setCurrentIndex(provider)
                    p.transport.signed_in = provider == CHATGPT
                    p.api_key = "fixture"
                    p.catalog_ready([dict(id="sample", checked=True, tools=True, effort=["high"])])
                    self.assertTrue(p.in_app)
                    self.assertEqual(p.quick.text(), "Shortcuts")
                    self.assertTrue(p.watch_scan.isVisible() and p.saved_chats.isVisible())
                    self.assertFalse(p.instrument_link.action.isVisible())
                    self.assertIsNone(p.native.proc)
                    ask.reset_mock()
                    p.entry.setText("Where were we?")
                    p.send()
                    ask.assert_called_once_with("Where were we?")
                    generation = p.chat_generation
                    self.window.expert.setChecked(True)
                    self.assertNotIn("chat mode", self.window.expert.toolTip().lower())
                    actions = [a.text() for a in p.quick.menu().actions()]
                    for removed in ("Switch to classic chat", "Start in-app agent",
                                    "Supervised agent", "Investigate · read only"):
                        self.assertNotIn(removed, actions)
                    p.model.activated.emit(p.model.currentIndex())
                    self.assertEqual(p.quick.text(), "Shortcuts")
                    self.assertTrue(p.stop.isVisible())
                    self.window.expert.setChecked(False)
                    self.assertEqual(p.chat_generation, generation)
                    self.assertTrue(p.in_app)
                    p.clear.click()
                    self.assertEqual(p.quick.text(), "Shortcuts")
            p.provider.setCurrentIndex(OFFLINE)
            self.assertFalse(p.in_app)
            self.assertEqual(p.quick.text(), "Shortcuts")
            self.assertFalse(p.instrument_link.action.isVisible())
            self.window.expert.setChecked(True)
            self.assertTrue(p.instrument_link.action.isVisible())

    def test_native_default_reselect_and_shortcuts_keep_chat_until_model_changes(self):
        p = self.panel
        p.provider.setCurrentIndex(CLAUDE)
        p.api_key = "fixture"
        p.catalog_ready([dict(id="one", vision=True), dict(id="two", vision=True)])
        p.native.thread = "same"
        p.entry.setText("unfinished question")
        with patch("flake_searcher.offline_models.Downloads") as downloads:
            p.downloads()
            downloads.return_value.exec_.assert_called_once()
        p.model.activated.emit(0)
        self.assertEqual(p.entry.text(), "unfinished question")
        self.assertEqual(p.native.thread, "same")
        p.model.setCurrentIndex(1)
        p.model.activated.emit(1)
        self.assertIsNone(p.native.thread)
        self.assertTrue(p.in_app)
        p.account_action()
        self.assertFalse(p.in_app)
        self.assertFalse(p.saved_chats.isVisible())

    def test_no_model_does_not_silently_use_classic_chat(self):
        p = self.panel
        p.provider.setCurrentIndex(CHATGPT)
        p.transport.signed_in = True
        p.catalog_ready([])
        with patch.object(p.transport, "codex") as classic, patch.object(p.native, "ask") as native:
            p.entry.setText("Check the stage")
            p.send()
            classic.assert_not_called()
            native.assert_not_called()
            self.assertEqual(p.entry.text(), "Check the stage")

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
                self.window.expert.setChecked(True)
                p._comparison = "classic"
                p.clear_chat()
                p.select_efforts()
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
            self.window.expert.setChecked(True)
            p._comparison = "classic"
            p.clear_chat()
            p.select_efforts()
            p.model.setCurrentIndex(1)
            p.effort.setCurrentIndex(1)
            p.entry.setText("discuss an image")
            p.send()
            self.assertEqual(ask.call_args.args[-2:], ("b", "medium"))
