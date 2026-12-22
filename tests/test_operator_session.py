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
from flake_searcher.agent_actions import snapshot
from flake_searcher.main_window import MainWindow
from flake_searcher.motion_draft import shift_estimate
from flake_searcher.provider_controls import CHATGPT, OPENAI, CLAUDE, DEEPSEEK, OLLAMA
from test_motion_controller import controller_with, DynamicSerial


def wire(action, **args):
    return json.dumps(dict(reply="Proposed", action=action, explanation="",
                           edits=[dict(field=k, value=str(v)) for k, v in args.items()])).encode()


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
        self.mc = controller_with(DynamicSerial())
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
        self.p.catalog_ready([dict(id="synthetic", effort=[])])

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
        self.assertEqual(evidence["stage_jog_settings"]["X"]["steps"], 1000)
        self.assertEqual(evidence["acknowledged_position_steps"][:2], [5, 0])
        self.reply("move_stage", direction="+X", steps=100)
        self.assertIsNone(self.p.pending, "post-motion interpretation must be read-only")
        self.send("I can't see the shift. Use the Stage values.")
        self.reply("calibrate_axes", source="stage", observation="retry", motor="X")
        self.assertIn("+X by 1000", self.p.apply.text())
        self.assertIn("0.1 rev/s", self.p.log.toPlainText())
        self.p.heard("yes")
        self.assertEqual(self.mc.get_x(), 5)
        self.p.apply.click()
        self.wait()
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (1005, 0))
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

    def test_motion_rejects_unsafe_or_mixed_edits(self):
        for action, args in [("move_stage", {"direction":"left","steps":-5}),
                             ("move_stage", {"direction":"right","speed":"NaN"}),
                             ("calibrate_axes", {"steps":1001}),
                             ("calibrate_axes", {"speed":.4}),
                             ("calibrate_axes", {"steps":50, "x_steps":10}),
                             ("move_stage", {"direction":"Z"}),
                             ("edit_scan", {"steps":7})]:
            with self.subTest(action=action, args=args), self.assertRaises(ValueError):
                parse_reply(wire(action, **args).decode())
