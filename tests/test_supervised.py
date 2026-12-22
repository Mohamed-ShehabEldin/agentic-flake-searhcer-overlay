"""Simulated selected providers, never real hardware or account access."""
import json
import unittest
from unittest.mock import patch

import test_stage_map
from flake_searcher import provider_audio
from flake_searcher.agent import Reply
from flake_searcher.lab_notebook import csv_summary, open_text, save_text
from flake_searcher.lab_providers import user_message, payload
from flake_searcher.provider_controls import CHATGPT, CLAUDE, DEEPSEEK, OPENAI, OLLAMA
from flake_searcher.supervised import SupervisedTurn


class SupervisedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_stage_map.SetupTests.setUpClass()

    def setUp(self):
        t = self.t = test_stage_map.SetupTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.addCleanup(t.tearDown)
        self.p = t.p
        self.lab = self.p.other_lab
        self.configure(CLAUDE)
        mock = patch.object(self.lab.transport, "cloud")
        self.cloud = mock.start()
        self.addCleanup(mock.stop)

    def configure(self, provider):
        p = self.p
        with patch.object(p.transport, "ollama"):
            p.provider.setCurrentIndex(provider)
        p.api_key = "test"
        p.catalog_ready([dict(id="fixture", effort=[], checked=True, tools=True, vision=True)])
        p.operator_mode.trigger()

    def claude(self, name, **args):
        self.lab.receive(dict(stop_reason="tool_use", content=[
            dict(type="tool_use", id="test", name=name, input=args)]))

    def finish(self, text="Review first."):
        self.lab.receive(dict(stop_reason="end_turn", content=[dict(type="text", text=text)]))

    def test_multiturn_revision_retains_untouched_axis_after_interruption(self):
        self.t.send("Choose the test")
        self.claude("stage")
        self.claude("calibrate_axes", steps=800, speed=.04)
        self.assertIsNone(self.p.pending)
        self.finish()
        self.assertEqual(self.p.pending[0], "axis_setup")
        self.t.send("Wait. Why?")
        self.finish("An acknowledgement is not a physical measurement.")
        self.assertFalse(self.p.pending)
        self.t.send("Only the second")
        current = json.loads(self.lab.messages[-1]["content"])["instrument"]
        self.assertEqual(current["motion_draft"]["moves"][0]["signed_steps"], 800)
        self.claude("calibrate_axes", y_steps=650)
        self.finish()
        self.assertEqual([(m.amount,m.speed) for m in self.p.axes.current_moves()], [(800,.04),(650,.04)])
        self.assertEqual(self.t.mc.get_x(), 0)
        self.assertFalse(self.t.scan.worker)

    def test_multiple_tools_do_not_approve_or_replace_a_proposal(self):
        self.t.send("conflicting movement")
        self.claude("move_stage", direction="-X", steps=19)
        self.claude("move_stage", direction="+Y", steps=57)
        self.finish()
        self.assertFalse(self.p.pending)
        self.assertEqual(self.t.mc.get_x(), 0)

    def test_stale_move_is_rejected_even_between_tool_and_final_message(self):
        self.t.send("test")
        self.claude("move_stage", direction="+Y", steps=21)
        self.t.window.manual_tab.y_angle_bx.setValue(80)
        self.finish()
        self.assertFalse(self.p.pending)
        self.assertEqual(self.t.mc.get_y(), 0)

    def test_scan_patch_preserves_boundary_and_pitch(self):
        self.t.send("preview")
        self.claude("edit_scan", detector="photos", mode="smart", empty_frames="2", first_axis="vertical",
                    x_steps="31", y_steps="42")
        self.finish()
        self.t.send("change one")
        self.claude("edit_scan", x_steps="27")
        self.finish()
        plan = self.p.scan_chat.public_state()
        self.assertEqual((plan["first_axis"],plan["x_steps"],plan["y_steps"],plan["empty_frames"]),
                         ("vertical",27,42,2))
        self.assertFalse(self.t.scan.worker)

    def test_wrong_tool_and_model_text_never_become_controls(self):
        for tool, args in [("shell", {}), ("move_stage",dict(direction="+Y",steps=5000)),
                           ("edit_scan",dict(mode="smart",columns="8"))]:
            self.t.send("proposal")
            self.claude(tool, **args)
            self.finish('{"action":"left"}')
            self.assertIsNone(self.p.pending)
        self.assertEqual(self.t.mc.get_x(), 0)

    def test_review_disagreement_withdraws_preview(self):
        self.p.effort.setCurrentIndex(self.p.effort.findData("review"))
        self.t.send("move")
        self.claude("move_stage", direction="-X", steps=7)
        self.finish()
        self.assertFalse(self.p.pending)
        self.claude("move_stage", direction="+X", steps=7)
        self.finish()
        self.assertFalse(self.p.pending)
        self.assertIn("disagreed", self.p.log.toPlainText())

    def test_only_one_approved_image_reaches_provider_then_removed(self):
        for provider in ("claude","ollama","openai","deepseek"):
            self.assertIn("YWJj", json.dumps(user_message(provider,"view",b"abc")))
        self.p.history.append(dict(user="What is in this image?"))
        self.p.ask(b"abc")
        self.assertIn("YWJj", json.dumps(self.lab.messages))
        self.claude("move_stage",direction="-X",steps=50)
        self.finish("visual answer")
        self.assertIsNone(self.p.pending)
        self.assertNotIn("YWJj", json.dumps(self.lab.messages))

    def test_each_native_provider_uses_the_same_tools(self):
        op = SupervisedTurn(self.p,{},False)
        for provider in ("claude","ollama","openai","deepseek"):
            body = payload(provider,"test","",[],op)
            self.assertEqual(body["model"],"test")
            names = {t.get("function",t)["name"] for t in body["tools"]}
            self.assertTrue({"stage","runs","edit_scan","move_stage","calibrate_axes","instrument"} <= names)

    def test_cancel_stop_switch_and_clear_discard_pending_proposals(self):
        for outcome in ("cancel","stop","switch","clear"):
            if not self.p.operator_mode.isChecked():
                self.configure(CLAUDE)
            self.p.notes = "private"
            self.t.send("stage")
            self.claude("move_stage", direction="+X", steps=18)
            if outcome == "switch":
                self.p.provider.setCurrentIndex(CHATGPT)
                self.assertFalse(self.p.notes)
            elif outcome == "stop":
                self.t.send("stop")
            elif outcome == "clear":
                self.p.clear.click()
                self.assertFalse(self.p.notes)
            else:
                self.p.cancel()
            self.finish("delayed")
            self.assertIsNone(self.p.pending)
            self.assertFalse(self.p.turn)
            self.assertEqual(self.t.mc.get_x(),0)

    def test_voice_follows_selected_account_and_requires_explicit_consent(self):
        for provider, expected in ((CLAUDE,None),(OPENAI,"openai"),(DEEPSEEK,"deepseek"),
                                   (OLLAMA,"ollama"),(CHATGPT,None)):
            self.configure(provider)
            self.assertIsNone(self.p.voice.route)
            self.assertEqual(self.p.voice.provider_option(self.p)[0],expected)
            self.p.voice.route = dict(provider="test")

    def test_audio_routes_never_send_claude_or_chatgpt_credentials(self):
        for provider in ("openai","ollama","deepseek"):
            path, mime, body = provider_audio.request(provider, audio=b"my-wave", model="asr")
            self.assertIn("multipart/form-data",mime)
            self.assertIn(b"my-wave",body)
            self.assertTrue(path.endswith(("/transcriptions","/asr")))
            path, mime, body = provider_audio.request(provider, text="hello",model="tts")
            self.assertIn("hello",json.dumps(json.loads(body)))
            self.assertTrue(path.endswith(("/speech","/tts")))
        for provider in ("claude","chatgpt"):
            with self.assertRaises(ValueError):
                provider_audio.request(provider,text="never")

    def test_explicit_local_notes_and_aggregate_csv(self):
        path = self.t.root/"experiment.txt"
        save_text(path,"test µm")
        self.assertEqual(open_text(path),"test µm")
        with self.assertRaises(ValueError):
            save_text(self.t.root/"run.py","test")
        report = csv_summary("sample,pitch\nprivate,10\nsecret,30\n")
        self.assertNotIn("private",report)
        self.assertEqual(json.loads(report)["numeric_columns"][0]["median"],20)
