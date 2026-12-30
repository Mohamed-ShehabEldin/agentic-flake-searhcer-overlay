"""Exercise real chat widgets and simulated serial I/O with scripted provider replies."""
import json
import os
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from flake_searcher.agent import parse_reply
from flake_searcher import neural_voice
from flake_searcher.main_window import MainWindow
from flake_searcher.motion_draft import shift_estimate
from flake_searcher.provider_controls import CHATGPT, OPENAI, CLAUDE, DEEPSEEK, OLLAMA
from test_motion_controller import controller_with, DynamicSerial


def wire(action, **args):
    return json.dumps(dict(reply="Proposed", action=action, explanation="",
                           edits=[dict(field=k, value=str(v)) for k, v in args.items()])).encode()


class SpeechTests(unittest.TestCase):
    def test_signs_and_speed_survive_speech_punctuation(self):
        from flake_searcher.agent_voice import spoken_text
        self.assertEqual(spoken_text("Move -X at 0.04 rev/s. +Y, −Z, -37, −15, +1,000."),
                         "Move negative X at 0.04 revolutions per second. "
                         "positive Y, negative Z, minus 37, minus 15, plus 1,000.")
        self.assertEqual(spoken_text("2-4 steps with a 5× detector"), "2-4 steps with a 5× detector")
        self.assertEqual(spoken_text("Ready. " + "a"*620 + " -37.5 " + "b"*80),
                         "Ready. Read the full reply in chat.")


class OperatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch("flake_searcher.stage_map.library_root", return_value=Path(folder.name)))
        self.enterContext(patch("flake_searcher.stage_map.list_ports.comports", return_value=[]))
        self.window = MainWindow()
        self.p = self.window.agent
        self.mc = controller_with(DynamicSerial(delay=.0005))
        self.stage = self.window.manual_tab
        self.stage.motion_controller = self.mc
        self.window.tab_widget.setCurrentWidget(self.p)
        self.app.processEvents()
        self.calls = {name: self.enterContext(patch.object(self.p.transport, name))
                      for name in ("codex", "ollama", "cloud")}
        self.enterContext(patch.object(self.p, "account_action"))
        self.choose(CHATGPT)

    def choose(self, provider):
        self.p.provider.setCurrentIndex(provider)
        self.p.transport.signed_in = True
        self.p.api_key = "placeholder"
        self.p.host.expert.setChecked(True)
        self.p.catalog_ready([dict(id="synthetic", effort=[])])
        self.p._comparison = "classic"  # Exercise the retained classic transport.
        self.p.clear_chat()
        self.p.select_efforts()

    def tearDown(self):
        self.p.travel.stop()
        self.wait()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def wait(self):
        for _ in range(600):
            if not self.p.travel.active:
                return
            QTest.qWait(10)
        self.fail("Motion did not end")

    def send(self, message):
        self.p.entry.setText(message)
        self.p.send()

    def query(self):
        return json.loads(self.calls["codex"].call_args.args[1])

    def reply(self, action, **args):
        self.p.transport._decode(wire(action, **args))

    def test_scan_finishing_during_chat_requires_fresh_readonly_answer(self):
        from flake_searcher.agent_actions import ScanPlan
        from flake_searcher.agent import starter_path
        self.window.A_Eye_Tab.select_model(str(starter_path("gr-good_for_gate-5x")))
        p = self.p
        scan = self.window.autoscan_tab
        p.catalog_ready([dict(id="fixed", effort=["low", "medium", "high"])])
        p._comparison = "classic"
        p.clear_chat()
        p.select_efforts()
        with tempfile.TemporaryDirectory() as folder, patch(
                "flake_searcher.autoscan_tab.SETTLE_S", .02), patch.object(
                self.window.image_frame_manager, "get_screenshot",
                return_value=np.zeros((90, 120, 3), np.uint8)):
            plan = ScanPlan(p, scan)
            plan.destination = folder
            plan.run_scan()
            self.send("What evidence is there so far?")
            self.assertEqual(self.calls["codex"].call_args.args[-2:], ("fixed", "medium"))
            for _ in range(500):
                if scan.worker is None:
                    break
                QTest.qWait(10)
            self.assertIsNone(scan.worker)
            self.reply("none")
            self.assertEqual(self.calls["codex"].call_args.args[-2:], ("fixed", "high"))
            self.assertEqual(self.query()["current"]["scan"]["positions"], 4)
            self.assertIn("previous_run", self.query()["current"])
            self.reply("move_stage", direction="+X", steps=33)
            self.assertIsNone(p.pending)
            self.assertIsNone(p.session.refresh)

    def test_review_requires_matching_intent_and_does_not_auto_approve(self):
        p = self.p
        p.catalog_ready([dict(id="lab-model", effort=["medium", "high", "max"])])
        p._comparison = "classic"
        p.clear_chat()
        p.select_efforts()
        p.effort.setCurrentIndex(p.effort.findData("review"))
        self.send("Please prepare a motor adjustment")
        self.reply("move_stage", direction="-Y", steps=39)
        self.assertIsNone(p.pending)
        self.assertEqual(self.calls["codex"].call_args.args[-1], "max")
        self.assertIn("draft_for_review", self.query()["current"])
        self.reply("move_stage", direction="+Y", steps=39)
        self.assertIsNone(p.pending)
        self.assertIn("disagreed", p.log.toPlainText())
        self.send("Let's try the same again")
        self.reply("move_stage", direction="-Y", steps=39)
        self.reply("move_stage", steps=39, direction="-Y")
        self.assertIn("-Y by 39", p.apply.text())
        self.assertEqual(self.mc.get_y(), 0)

    def test_review_cannot_add_an_action_or_overwrite_stop(self):
        p = self.p
        p.effort.setCurrentIndex(p.effort.findData("review"))
        self.send("What's our status?")
        self.reply("none")
        self.reply("move_stage", direction="-Y", steps=39)
        self.assertIsNone(p.pending)
        self.send("Any concerns?")
        self.reply("none")
        self.send("stop")
        self.reply("move_stage", direction="-Y", steps=39)
        self.assertIsNone(p.pending)
        self.assertIsNone(p.session.review)

    def test_review_never_delays_a_stop_and_state_change_expires_a_draft(self):
        p = self.p
        p.effort.setCurrentIndex(p.effort.findData("review"))
        self.send("Something is going wrong")
        self.reply("stop")
        self.assertEqual(self.calls["codex"].call_count, 1)
        self.send("prepare a move")
        self.reply("move_stage", direction="-Y", steps=39)
        self.stage.y_angle_bx.setValue(123)
        self.reply("move_stage", direction="-Y", steps=39)
        self.assertIsNone(p.pending)
        self.assertIsNone(p.session.review)

    def test_dialogue_review_does_not_speak_unvalidated_motion_parameters(self):
        p = self.p
        p.speak.blockSignals(True)
        p.speak.setChecked(True)
        p.speak.blockSignals(False)
        with patch.object(p.voice, "speak", return_value=True) as speech:
            self.send("prepare a move")
            response = json.loads(wire("move_stage", direction="-Y", steps=39))
            response["explanation"] = "A possible change"
            p.transport._decode(json.dumps(response).encode())
            self.assertIn("-Y by 39", speech.call_args.args[0])
            self.assertIn("A possible change", p.log.toPlainText())

    def test_unavailable_provider_cannot_fall_back_to_rules(self):
        self.p.transport.signed_in = False
        self.send("move right")
        self.assertEqual(self.p.entry.text(), "move right")
        self.assertFalse(self.p.pending)
        self.assertIn("unavailable", self.p.log.toPlainText())

    def test_model_first_for_every_transport_with_immediate_stop(self):
        for provider, adapter in [(CHATGPT, "codex"), (OPENAI, "cloud"), (CLAUDE, "cloud"),
                                  (DEEPSEEK, "cloud"), (OLLAMA, "ollama")]:
            with self.subTest(provider=provider):
                self.choose(provider)
                api = self.calls[adapter]
                api.reset_mock()
                self.send("move and check")
                self.assertEqual(api.call_count, 1)
                self.reply("read_stage")
                self.assertEqual(api.call_count, 2)
                self.reply("move_stage", direction="-X", steps=231)
                self.assertIn("-X by 231", self.p.apply.text())
                self.p.heard("stop")
                self.p.apply.click()
                self.assertIsNone(self.p.pending)
                self.assertEqual(api.call_count, 2)
                self.assertEqual(self.mc.get_x(), 0)

    def test_conversational_axis_edits_from_request_to_acknowledgement(self):
        self.stage.y_angle_bx.setValue(623)
        self.send("Which motor is which?")
        self.reply("calibrate_axes", motor="X", steps=5)
        self.p.apply.click()
        self.wait()
        self.assertEqual(self.mc.get_x(), 5)
        evidence = self.query()["current"]
        self.assertEqual(evidence["events"][-1]["acknowledged_delta_steps"], 5)
        self.assertEqual(evidence["stage_jog_settings"]["X"]["steps"], 6000)
        self.assertEqual(evidence["acknowledged_position_steps"][:2], [5, 0])
        self.reply("move_stage", direction="+X", steps=100)
        self.assertIsNone(self.p.pending, "post-motion interpretation must be read-only")
        self.send("I can't see the shift. Use the Stage values.")
        self.reply("calibrate_axes", source="stage", observation="retry", motor="X")
        self.assertIn("+X by 6000", self.p.apply.text())
        self.assertIn("0.4 rev/s", self.p.log.toPlainText())
        self.p.heard("yes")
        self.assertEqual(self.mc.get_x(), 5)
        self.p.apply.click()
        self.wait()
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (6005, 0))
        self.reply("none")
        self.send("Fresh material appeared from my right. Do the other one now.")
        self.reply("calibrate_axes", source="draft", observation="right", motor="Y")
        self.assertIn("+Y by 623", self.p.apply.text())
        self.send("Actually use one third of 900 steps on the second motor")
        self.reply("calibrate_axes", source="draft", y_steps=300, motor="Y")
        self.assertIn("+Y by 300", self.p.apply.text())
        self.p.apply.click()
        self.wait()
        self.assertEqual(self.mc.get_y(), 300)
        self.reply("none")
        self.send("New material entered from above")
        self.reply("calibrate_axes", source="draft", observation="up")
        self.assertEqual(self.p.axes.proposal[0], "save")
        self.assertIsNone(self.p.axes.active())
        self.assertNotIn("Choose a flake detector", self.p.log.toPlainText())

    def test_unresolved_axis_and_stale_changes_block_motion(self):
        self.send("Please test the motors")
        self.reply("calibrate_axes", steps=8)
        self.p.apply.click()
        self.wait()
        self.reply("none")
        self.send("What next?")
        self.reply("calibrate_axes", motor="Y")
        self.assertIsNone(self.p.pending)
        self.send("Try bigger")
        self.reply("calibrate_axes", observation="retry", steps=43)
        self.stage.x_speed_bx.setValue(.01)
        self.p.apply.click()
        self.assertEqual(self.mc.get_x(), 8)
        self.send("read")
        self.stage.x_angle_bx.setValue(837)
        self.reply("move_stage", direction="left", steps=13)
        self.assertIsNone(self.p.pending)

    def test_tool_loop_and_account_memory_are_bounded(self):
        self.send("What could be wrong?")
        self.reply("read_stage")
        self.reply("read_scan")
        self.reply("read_results")
        self.reply("read_training")
        self.assertEqual(self.calls["codex"].call_count, 4)
        self.assertIsNone(self.p.pending)
        self.p.session.record("old")
        self.choose(OLLAMA)
        self.assertFalse(self.p.session.events)
        self.assertFalse(self.p.history)

    def test_movement_evidence_survives_stop_but_no_stale_callback(self):
        epoch = self.p.session.epoch
        self.p.stop_scan()
        self.p.session.completed(epoch, "motor_result", action="move_stage",
                                 completed=False, acknowledged_delta_steps=73)
        self.calls["codex"].assert_not_called()
        self.send("Did you actually move?")
        self.assertEqual(self.query()["current"]["events"][-1]["acknowledged_delta_steps"], 73)
        self.p.stop_scan()
        self.reply("move_stage", direction="-Y", steps=80)
        self.assertIsNone(self.p.pending)

    def test_measurements_are_numeric_and_directional(self):
        frame = np.random.default_rng(98).integers(0, 255, (300, 400), np.uint8)
        self.assertIn("identical", shift_estimate(frame, frame)["status"])
        offset = shift_estimate(frame, np.roll(frame, -40, axis=1))
        self.assertAlmostEqual(offset["right_percent"], -10, places=1)
        self.assertAlmostEqual(offset["down_percent"], 0, places=1)

    def test_detection_is_an_explicit_post_move_measurement(self):
        from flake_searcher.agent import starter_path
        self.window.A_Eye_Tab.select_model(str(starter_path("bn-thin-5x")))
        image = np.full((240, 360, 3), [201, 93, 171], np.uint8)
        with patch.object(self.window.image_frame_manager, "get_screenshot", return_value=image) as capture:
            self.send("Move and then find flakes")
            self.reply("move_stage", direction="+X", steps=37, detect="yes")
            capture.assert_not_called()
            self.assertEqual(self.mc.get_x(), 0)
            self.p.apply.click()
            self.wait()
            for _ in range(500):
                if self.p.last_check:
                    break
                QTest.qWait(10)
            self.assertEqual(self.mc.get_x(), 37)
            capture.assert_called_once()
            self.assertTrue(self.p.last_check)
            events = self.query()["current"]["events"]
            self.assertEqual(events[-2]["acknowledged_delta_steps"], 37)
            self.assertEqual(events[-1]["event"], "detector_result")
            self.reply("move_stage", direction="-X", steps=37)
            self.assertIsNone(self.p.pending)

    def test_visible_command_and_readback_match_the_approved_move(self):
        self.send("Review the distances")
        self.reply("move_stage", direction="+Y", steps=717, speed=.031)
        self.assertIn("717 steps", self.p.apply.text())
        self.assertIn("0.031 rev/s", self.p.apply.text())
        self.assertEqual(self.mc.get_y(), 0)
        self.p.apply.click()
        self.wait()
        event = self.query()["current"]["events"][-1]
        self.assertEqual((event["action"], event["acknowledged_delta_steps"],
                          event["final_rev_s"]), ("move_stage", 717, .031))
        self.assertEqual(self.mc.get_y(), 717)

    def test_local_voice_stream_preserves_order_and_does_not_capture(self):
        import contextlib
        from types import SimpleNamespace
        output = []
        def generate(text, sid, callback):
            for i in range(3):
                chunk = np.array([i], dtype=np.float32)
                self.assertEqual(callback(chunk, (i+1)/3), 1)
                chunk[0] = -1
        def stream(**args):
            self.assertEqual(args["channels"], 1)
            return contextlib.nullcontext(SimpleNamespace(write=output.append))
        model = SimpleNamespace(sample_rate=24000, generate=generate)
        with patch.object(neural_voice, "voice_model", return_value=model):
            neural_voice.play("A short test.", 0, stream)
        self.assertEqual([int(a[0]) for a in output], [0, 1, 2])

    def test_motion_rejects_unsafe_or_mixed_edits(self):
        for action, args in [("move_stage", {"direction":"left","steps":-5}),
                             ("move_stage", {"direction":"right","speed":"NaN"}),
                             ("calibrate_axes", {"steps":6001}),
                             ("calibrate_axes", {"speed":.401}),
                             ("calibrate_axes", {"steps":50, "x_steps":10}),
                             ("move_stage", {"direction":"Z"}),
                             ("edit_scan", {"steps":7})]:
            with self.subTest(action=action, args=args), self.assertRaises(ValueError):
                parse_reply(wire(action, **args).decode())
