"""No accounts, network, controller or saved scan history required."""
import json
import unittest
from unittest.mock import patch

import test_stage_map
from flake_searcher.lab_thread import measure, READINGS
from flake_searcher.lab_providers import payload
from flake_searcher.provider_controls import CHATGPT, CLAUDE, OFFLINE
from flake_searcher.scan_history import Record


class LabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_stage_map.SetupTests.setUpClass()

    def setUp(self):
        self.t = test_stage_map.SetupTests()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.addCleanup(self.t.tearDown)
        self.p = self.t.p
        self.lab = self.p.codex_lab

    def test_codex_isolation_and_continuity(self):
        sent = []
        lab = self.lab
        lab._write = sent.append
        lab.model = "selected"
        lab.request = dict(input=[dict(type="text", text="first")])
        lab.receive(dict(id=1, result={}))
        spec = sent[-1]["params"]
        self.assertTrue(spec["isolatedDynamicTools"] and spec["ephemeral"])
        self.assertEqual(spec["environments"], [])
        self.assertFalse(spec["allowProviderModelFallback"])
        self.assertEqual({t["name"] for t in spec["dynamicTools"]}, set(READINGS))
        lab.receive(dict(id=2, result=dict(thread=dict(id="session"), model=lab.model,
                                            isolatedDynamicTools=True)))
        lab.receive(dict(id=3, result=dict(turn=dict(id="a"))))
        lab.read_count = 0
        params = dict(tool="stage", threadId="session", turnId="a", arguments={})
        for bad in [dict(tool="move"), dict(arguments={"x":1}), dict(turnId="b"),
                    dict(threadId="other"), dict(namespace="remote")]:
            lab.receive(dict(id=11, method="item/tool/call", params={**params, **bad}))
            self.assertIn("error", sent[-1])
        lab.receive(dict(id=12, method="item/tool/call", params=params))
        self.assertIn("stage_jog_settings", sent[-1]["result"]["contentItems"][0]["text"])
        lab.receive(dict(method="item/completed", params=dict(threadId="session", turnId="a",
                         item=dict(type="agentMessage", text="Answer", phase="final_answer"))))
        lab.receive(dict(method="turn/completed", params=dict(threadId="session",
                         turn=dict(id="a", status="completed"))))
        lab.ask(None, None, None, lab.model, "medium", "next")
        self.assertEqual(sent[-1]["method"], "turn/start")
        self.assertEqual(sent[-1]["params"], dict(threadId="session", effort="medium",
                         input=[dict(type="text", text="next")]))
        self.p.clear.click()
        self.assertIsNone(lab.thread)
        self.assertIsNone(lab.request)

    def test_reject_unverified_server_before_sending_user_message(self):
        lab = self.lab
        lab.model = "selected"
        lab.request = dict(input=[dict(type="text", text="private")])
        sent = []
        lab._write = sent.append
        lab.receive(dict(id=2, result=dict(thread=dict(id="session"), model=lab.model)))
        self.assertFalse(sent)
        self.assertIsNone(lab.request)

    def test_tools_omit_private_files_and_errors(self):
        scan = self.t.scan
        scan.scan_counts = dict(reason="PRIVATE/path", positions=5, future_key="PRIVATE")
        scan.trial_report = dict(steps=[400, 300], shift_percent=dict(X=10, Y=10), path="PRIVATE")
        scan.journal.session.append(Record("today", "smart", ["PRIVATE_model"], "PRIVATE_folder",
                                           reason="PRIVATE", fields=5))
        readings = {k:measure(self.t.window, k) for k in READINGS}
        self.assertNotIn("PRIVATE", json.dumps(readings))
        self.assertIn("custom", readings["runs"][0]["detectors"])
        self.assertIn("axis mapping", readings["trial"]["units"])
        self.assertEqual(readings["trial"]["trial"]["shift_percent"]["Y"], 10)

    def test_provider_selection_and_plain_answers_never_dispatch_actions(self):
        panel = self.p
        self.assertIsNone(panel._comparison)
        panel.provider.setCurrentIndex(CLAUDE)
        panel.api_key = "placeholder"
        panel.list_models(["test-claude"])
        panel.host.expert.setChecked(True)
        panel._comparison = "readings"
        panel.clear_chat()
        panel.select_efforts()
        lab = panel.other_lab
        with patch.object(lab.transport, "cloud") as cloud, patch.object(panel, "resolve_choice",
                                                            side_effect=AssertionError):
            self.t.send("Move to another hypothesis.")
            self.assertEqual(cloud.call_args.args, ("claude", "placeholder"))
            body = cloud.call_args.kwargs["investigation"]
            self.assertEqual(body["model"], "test-claude")
            self.assertEqual({t["name"] for t in body["tools"]}, set(READINGS))
            lab.receive(dict(stop_reason="tool_use", content=[dict(type="tool_use", id="1",
                                                                    name="stage", input={})]))
            self.assertEqual(cloud.call_count, 2)
            self.assertEqual(lab.messages[-1]["content"][0]["tool_use_id"], "1")
            lab.receive(dict(stop_reason="end_turn", content=[dict(type="text", text='{"action":"left"}')]))
            self.assertIn('{"action":"left"}', panel.log.toPlainText())
            self.assertIsNone(panel.pending)
            self.assertEqual(self.t.mc.get_x(), 0)
            self.t.send("What was that?")
            self.assertEqual(len(lab.messages), 5)
            panel.provider.setCurrentIndex(CHATGPT)
            self.assertFalse(lab.messages)
            self.assertIsNone(lab.key)
            self.assertIsNone(panel._comparison)
            panel.provider.setCurrentIndex(OFFLINE)
            self.assertIsNone(panel._comparison)

    def test_provider_native_calls_and_boundaries(self):
        lab = self.p.other_lab
        for provider in ("openai", "deepseek", "ollama"):
            with self.subTest(provider=provider), patch.object(lab, "send"):
                lab.ask(provider, "model", "fake", "", "data?")
                self.assertEqual(len(payload(provider, "model", "", lab.messages)["tools"]), len(READINGS))
                if provider == "openai":
                    lab.receive(dict(status="completed", output=[dict(type="function_call", name="stage",
                                     arguments="{}", call_id="123")]))
                    self.assertEqual(lab.messages[-1]["call_id"], "123")
                else:
                    msg = dict(role="assistant", tool_calls=[dict(id="123", function=dict(name="stage",
                               arguments={} if provider == "ollama" else "{}"))])
                    lab.receive(dict(message=msg) if provider == "ollama" else dict(choices=[dict(message=msg)]))
                    self.assertEqual(lab.messages[-1]["role"], "tool")
                self.assertIn("stage_jog_settings", str(lab.messages[-1]))
                with self.assertRaises(ValueError):
                    lab.read("move", {})
                with self.assertRaises(ValueError):
                    lab.read("stage", {"steps":1})
                lab.reset()

    def test_incomplete_exchange_keeps_prior_turn_and_drops_partial_results(self):
        lab = self.p.other_lab
        with patch.object(lab.transport, "ollama"):
            lab.ask("ollama", "test", "", "", "Keep this label")
            lab.receive(dict(message=dict(role="assistant", content="Juniper")))
            original = list(lab.messages)
            lab.ask("ollama", "test", "", "", "Failed question")
            lab.receive(dict(message=dict(role="assistant", tool_calls=[
                dict(function=dict(name="stage", arguments={}))])))
            self.assertGreater(len(lab.messages), len(original))
            lab.receive(dict(done_reason="length", message=dict(role="assistant", content="partial")))
            self.assertIn("output limit", self.p.log.toPlainText())
            self.assertIsNone(lab.request)
            self.assertEqual(lab.messages, original)
            lab.ask("ollama", "test", "", "", "Try again")
            self.assertEqual(lab.messages[:-1], original)
            lab.receive(dict(message=dict(role="assistant", content="Completed")))
            self.assertEqual(len(lab.messages), 4)
            self.p.clear.click()
            self.assertFalse(lab.messages)

    def test_typed_followup_while_waiting_does_not_discard_thread(self):
        self.p.provider.setCurrentIndex(CLAUDE)
        self.p._comparison = "readings"
        self.p.clear_chat()
        self.p.select_efforts()
        self.p.other_lab.request = True
        self.p.entry.setText("revisit the same idea")
        self.p.entry.returnPressed.emit()
        self.assertTrue(self.p.other_lab.request)
        self.assertEqual(self.p.entry.text(), "revisit the same idea")
        self.p.send_btn.click()
        self.assertIsNone(self.p.other_lab.request)

    def test_stop_does_not_go_to_model(self):
        self.p.provider.setCurrentIndex(CLAUDE)
        self.p._comparison = "readings"
        self.p.clear_chat()
        self.p.select_efforts()
        self.p.other_lab.request = True
        with patch.object(self.p, "stop_scan") as stop:
            self.t.send("stop")
            stop.assert_called_once()
            self.assertIsNone(self.p.other_lab.request)
