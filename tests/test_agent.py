"""Agent integration checks. No account, network, microphone or hardware needed."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt5.QtCore import QProcess
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from flake_searcher.agent import Guide, Reply, STARTERS, parse_reply, starter_path
from flake_searcher.agent_actions import ScanPlan, snapshot
from flake_searcher.agent_port import BANNER, ports, verified_controller
from flake_searcher.agent_transport import private_environment
from flake_searcher.autoscan_tab import ScanWorker
from flake_searcher.main_window import MainWindow
from flake_searcher.motion_controller import MotionController
from flake_searcher.paths import FIRMWARE_ROOT
from test_motion_controller import DynamicSerial, FakeSerial
from test_scan_sequences import FakeStage, EmptyPipeline, RecordingFrameManager


class PolicyTests(unittest.TestCase):
    def test_hbn_clarification_and_no_fake_few_layer(self):
        guide = Guide()
        self.assertIn("gate", guide.respond("Boron nitride", {}).text)
        self.assertIn("objective", guide.respond("thin", {}).text)
        self.assertEqual(guide.respond("100×", {}).action, "bn-thin-100x")
        self.assertEqual(guide.respond("few-layer graphene 5x", {}).action, "colour")
        self.assertEqual(guide.respond("graphene gate 5x", {}).action, "gr-good_for_gate-5x")
        self.assertEqual(guide.respond("don't move right", {}).action, "none")
        self.assertEqual(guide.respond("move the motor a little bit up", {}).action, "none")
        for key in STARTERS:
            self.assertTrue(starter_path(key).exists())

    def test_reject_arbitrary_commands_and_paths(self):
        for message in ("run", "{}", "[]", '{"reply":"ok","action":"shell"}',
                        '{"reply":"go","action":"right","speed":10}',
                        '{"reply":"ok","action":"../../secret.h5"}'):
            with self.assertRaises(ValueError):
                parse_reply(message)
        with self.assertRaises(ValueError):
            starter_path("../other")
        self.assertEqual(parse_reply('{"reply":"hello","action":"none"}'), Reply("hello"))

    def test_arduino_esp_and_common_bridges_rank_ahead_of_unrelated_ports(self):
        devices = [SimpleNamespace(device=f"COM{i}", description=desc) for i, desc in enumerate(
            ["Other device", "CH340", "CP210x", "Arduino Nano", "ESP32-S3"])]
        with patch("flake_searcher.agent_port.list_ports.comports", return_value=devices), \
                patch("flake_searcher.agent_port.serial.Serial") as opened:
            self.assertEqual(list(ports().values()), ["COM3", "COM4", "COM1", "COM2", "COM0"])
            opened.assert_not_called()

    def test_split_greeting_on_one_open_at_selected_rate(self):
        from unittest.mock import Mock
        for baud in (250000, 2000000):
            for separator, ok in ((b"", True), (b"\n", False)):
                device = FakeSerial([BANNER[:19] + separator, b"", BANNER[19:] + b"\r", b"\n"])
                device.read_until = lambda marker, size: device.readline()
                factory = Mock(return_value=device)
                mc = verified_controller("COM3", factory, baud=baud)
                self.assertEqual(mc.is_connected(), ok)
                self.assertEqual(factory.call_count, 1)
                self.assertEqual(factory.call_args.kwargs["baudrate"], baud)
                self.assertFalse(device.writes)
                self.assertEqual(device.is_open, ok)
                device.close()

    def test_port_busy_and_silent_and_wrong_device_are_distinct(self):
        import serial
        def busy(*args, **kwargs):
            raise serial.SerialException("could not open port COM3: PermissionError(13, 'Access is denied.')")
        mc = verified_controller("COM3", busy)
        self.assertIn("busy or access denied", mc.connection_problem)
        self.assertFalse(mc.is_connected())
        for greeting, expected in ((b"", "no firmware greeting"), (b"other device\n", "no matching"),
                                   (BANNER[:-2], "incomplete")):
            device = FakeSerial([])
            device.read_until = lambda marker, size: greeting
            mc = verified_controller("COM3", lambda *a, **k: device)
            self.assertFalse(mc.is_connected())
            self.assertFalse(device.is_open)
            self.assertFalse(device.writes)
            self.assertIn(expected, mc.connection_problem)

    def test_port_verification_accepts_boot_messages_and_never_writes(self):
        self.assertIn(BANNER, (FIRMWARE_ROOT / "stage_controller.ino").read_bytes())
        for greeting in (BANNER, b"other serial device", b""):
            device = FakeSerial([b"ESP-ROM boot\r\n", greeting + b"\r\n"])
            device.read_until = lambda marker, size: device.readline()
            mc = verified_controller("test", lambda *a, **k: device)
            self.assertEqual(mc.is_connected(), greeting == BANNER)
            self.assertEqual(device.is_open, greeting == BANNER)
            self.assertFalse(device.writes)
            mc.disconnect()

    def test_truncated_boot_message_is_not_a_verified_connection(self):
        device = FakeSerial([BANNER + b"\r"])
        device.read_until = lambda marker, size: device.readline()
        mc = verified_controller("test", lambda *a, **k: device)
        self.assertFalse(mc.is_connected())
        self.assertFalse(device.is_open)
        self.assertFalse(device.writes)

    def test_private_cli_session(self):
        with patch.dict(os.environ, OPENAI_API_KEY="dummy", CODEX_HOME="other"):
            env = private_environment("isolated")
        self.assertFalse(env.contains("OPENAI_API_KEY"))
        self.assertEqual(env.value("CODEX_HOME"), "isolated")

    def test_change_at_next_boundary_only_and_suppress_motion_after_stop(self):
        stage = FakeStage()
        worker = ScanWorker(stage, RecordingFrameManager(stage), EmptyPipeline(),
                            "x", 4, 5, .4, 2, 10, .2, False, "", 5, 128, 0, False, object())
        with patch.object(stage, "move_x", wraps=stage.move_x) as move:
            worker._move_fast(stage, 5)
            self.assertTrue(worker.reduce_speed((.4, .2)))
            self.assertFalse(worker.reduce_speed((.4, .2)))
            self.assertEqual(worker.speeds(), (.32, .16))
            worker._move_fast(stage, 5)
            worker.stop()
            self.assertFalse(worker.reduce_speed(worker.speeds()))
            worker._move_fast(stage, 5)
            worker._move_slow(stage)
            self.assertEqual([c.kwargs["speed"] for c in move.call_args_list], [.4, .32])
            self.assertEqual((stage.x, stage.y), (10, 0))


class AgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()
        self.panel = self.window.agent
        self.scan = self.window.autoscan_tab
        self.window.tab_widget.setCurrentWidget(self.panel)
        self.app.processEvents()

    def test_chatgpt_sign_in_on_a_fresh_pc(self):
        from flake_searcher.provider_controls import CHATGPT
        with patch("flake_searcher.agent_transport.codex_program", return_value=None), \
                patch.object(self.panel.transport, "_prepare_codex") as setup:
            self.panel.provider.setCurrentIndex(CHATGPT)
            self.assertEqual(self.panel.account.text(), "Sign in")
            self.panel.account.click()
            setup.assert_called_once()
            self.assertEqual(self.panel.send_btn.text(), "Cancel")

    def tearDown(self):
        if self.scan.worker:
            self.scan.stop_scan()
            self.wait_for(lambda: self.scan.worker is None)
        self.window.close()
        self.app.processEvents()

    def wait_for(self, test):
        for _ in range(300):
            if test():
                return
            QTest.qWait(10)
        self.fail("Timed out")

    def send(self, message):
        self.panel.entry.setText(message)
        self.panel.send()
        self.app.processEvents()

    def stage(self):
        device = DynamicSerial(delay=.0005)
        self.window.manual_tab.motion_controller = MotionController(
            "test", serial_factory=lambda *a, **kw: device, boot_wait_ms=0)
        return device

    def test_direction_preview_uses_stage_steps_without_moving(self):
        device = self.stage()
        p = self.panel
        self.send("Check axes")
        self.assertEqual([(m.amount, m.speed) for m in p.axes.moves], [(6000, .4), (6000, .4)])
        self.assertIn("+X by 6000 steps", p.apply.text())
        self.send("Compare views")
        self.assertTrue(all(m.compare and m.amount == 6000 for m in p.axes.moves))
        self.window.manual_tab.x_angle_bx.setValue(12)
        p.apply.click()
        self.assertIsNone(p.pending)
        self.assertFalse(device.writes)
        self.send("Retest motors")
        self.assertEqual([m.amount for m in p.axes.moves], [12, 6000])
        self.assertFalse(device.writes)

    def test_expired_connection_offers_fresh_review_without_opening_port(self):
        p = self.panel
        with patch("flake_searcher.agent_actions.ports") as ports:
            for expiry in ("timer", "click"):
                self.send("Connect stage")
                old = p.pending
                self.assertEqual(old[0], "connect")
                with patch("flake_searcher.agent_tab.monotonic", return_value=old[2]+1):
                    if expiry == "click":
                        p.apply.click()
                    p.refresh()
                    p.refresh()
                    self.assertIsNone(p.pending)
                    self.assertTrue(p.apply.isHidden())
                    self.assertIn("Connection review expired", p.log.toPlainText())
                    self.assertEqual(p.options, ("Connect stage",))
                    p.option_buttons[0].click()
                    self.assertEqual(p.pending[0], "connect")
                    self.assertGreater(p.pending[2], old[2])
                    self.assertTrue(p.apply.isVisible())
                p.dismiss()
            ports.assert_not_called()

    def test_guide_requires_confirmation_and_expires_on_context_change(self):
        self.send("hBN thin 5x")
        self.assertIsNone(self.window.A_Eye_Tab.pipeline.active_path)
        self.scan.scan_number += 1
        self.panel.accept()
        self.assertIsNone(self.window.A_Eye_Tab.pipeline.active_path)
        self.send("hBN thin 5x")
        self.panel.accept()
        self.assertEqual(self.window.A_Eye_Tab.pipeline.active_path, starter_path("bn-thin-5x"))

    def test_beginner_on_small_capture_keeps_plan_and_controls_separate(self):
        from PyQt5.QtCore import QSize
        p = self.panel
        self.assertEqual(p.options, ("List models", "Check view", "Start scan"))
        self.window.resize_capture_frame(QSize(320, 240))
        self.send("start a scan for graphene gate")
        self.assertEqual(self.window.image_frame.size(), QSize(320, 240))
        self.assertGreaterEqual(p.log.height(), 90)
        self.assertLess(p.apply.geometry().bottom(), p.entry.y())
        self.assertLess(p.entry.geometry().bottom(), p.quick.y())
        self.assertTrue(p.stop.isVisible())
        self.assertIsNone(self.scan.worker)

    def test_check_view_remains_local_and_rejects_stale_capture(self):
        p = self.panel
        p.provider.setCurrentIndex(1)
        p.transport.signed_in = True
        self.window.expert.setChecked(True)
        p.list_models(['fixture'])
        p._comparison = "classic"  # Exercise classic controls explicitly.
        p.clear_chat()
        p.select_efforts()
        self.window.A_Eye_Tab.select_model(str(starter_path("bn-thin-5x")))
        with patch.object(p.transport, "codex") as ask, patch.object(p, "capture") as capture:
            p.shortcut("inspect")
            self.assertEqual(p.pending[0], "inspect")
            self.window.move(self.window.x()+4, self.window.y())
            p.accept()
            capture.assert_not_called()
            p.shortcut("inspect")
            p.accept()
            capture.assert_called_once_with(False)
            ask.assert_not_called()

    def test_hands_free_dialogue_rearms_and_stops(self):
        p = self.panel
        with patch.object(p.voice, "speak", return_value=True), patch.object(p.voice, "listen") as listen:
            p.hands_free.setChecked(True)
            p.next_listen = 0
            p.listen_again()
            self.assertEqual(listen.call_count, 1)
            p.heard("graphene")
            p.heard("monolayer")
            p.heard("5x")
            p.heard("Load that model.")
            self.assertEqual(self.window.A_Eye_Tab.pipeline.active_path, starter_path("gr-monolayer-5x"))
            p.heard("stop listening")
            self.assertFalse(p.hands_free.isChecked())
            p.listen_again()
            self.assertEqual(listen.call_count, 1)

    def test_no_voice_approval_for_motion_or_photos(self):
        self.stage()
        p = self.panel
        for phrase in ("move left", "start scan", "take a look"):
            with patch("flake_searcher.agent_tab.apply_action") as act:
                p.heard(phrase)
                p.heard("load that model")
                act.assert_not_called()

    def test_block_disconnected_or_rejected_jog(self):
        self.send("right")
        self.panel.accept()
        self.assertIn("Connect the stage", self.panel.log.toPlainText())
        self.stage()
        with patch("flake_searcher.agent_actions.confirm", return_value=False):
            self.send("move right")
            self.panel.accept()
        self.assertEqual(self.scan.mc().get_x(), 0)

    def test_reviewed_jog_uses_manual_worker(self):
        self.stage()
        with patch("flake_searcher.agent_actions.confirm", return_value=True):
            self.send("right")
            self.panel.accept()
            self.wait_for(lambda: not self.window.manual_tab.has_active_motion())
        self.wait_for(lambda: not self.panel.travel.active)
        self.assertEqual(self.scan.mc().get_x(), 6000)
        self.assertIn("acknowledged", self.panel.log.toPlainText())

    def test_followups_and_position_memory(self):
        from flake_searcher.travel_controls import PlanDialog
        self.stage()
        self.window.manual_tab.y_angle_bx.setValue(10)
        def approve(dialog):
            dialog.approval.setChecked(True)
            dialog.distance.setValue(20)
            dialog.approval.setChecked(True)
            return 1

        with patch("flake_searcher.agent_actions.confirm", return_value=True), patch.object(
                PlanDialog, "exec_", approve):
            for phrase, expected in [("move up", 10), ("more", 20), ("again", 30),
                                     ("keep moving", 50), ("go back", 30)]:
                self.send(phrase)
                self.panel.accept()
                self.wait_for(lambda: self.panel.travel.active is None)
                self.assertEqual(self.scan.mc().get_y(), expected, self.panel.log.toPlainText())
        self.scan.mc().move_x(1, speed=.02)
        self.scan.mc().move_x(-1, speed=.02)
        self.send("more")
        self.assertIsNone(self.panel.pending)

    def test_preview_and_stop_in_flight_without_provider(self):
        from flake_searcher.travel_controls import PlanDialog
        self.stage()
        self.send("draw an N")
        def approve(dialog):
            dialog.approval.setChecked(True)
            return 1
        with patch.object(PlanDialog, "exec_", approve):
            self.panel.accept()
        self.assertTrue(self.panel.stop.isEnabled())
        self.panel.heard("stop")
        self.wait_for(lambda: self.panel.travel.active is None)
        self.assertLess(self.scan.mc().get_y(), 100)

    def test_voice_stop_keeps_listening_until_explicit_exit(self):
        p = self.panel
        with patch.object(p.voice, "listen"), patch.object(p.voice, "speak", return_value=True), \
             patch.object(p, "stop_scan") as stop:
            p.hands_free.setChecked(True)
            p.heard("Stop.")
            stop.assert_called_once()
            self.assertTrue(p.hands_free.isChecked())
            p.heard("stop listening")
            self.assertFalse(p.hands_free.isChecked())

    def test_neural_review_and_photo_picker(self):
        with patch.object(self.window.ai_tab, "review") as review:
            self.send("train a neural network")
            review.assert_not_called()
            self.panel.accept()
            review.assert_called_once_with(True)
            self.assertTrue(self.window.ai_tab.neural)

    def test_same_frame_recheck_preserves_scan_settings(self):
        self.send("graphene gate 5x")
        self.panel.accept()
        find = self.window.A_Eye_Tab
        grid = find.ratio_spin.value()
        frame = np.full((220, 310, 3), [220, 108, 91], np.uint8)
        with patch.object(find.image_frame_manager, "get_screenshot", return_value=frame) as grab, \
                patch("flake_searcher.agent_tab.QMessageBox.exec_", return_value=0):
            self.send("check the current window")
            self.panel.accept()
            self.wait_for(lambda: self.panel.last_check and not find.worker.isRunning())
            self.send("you missed a flake")
            self.panel.accept()
            self.wait_for(lambda: "finer_points" in self.panel.last_check[1] and not find.worker.isRunning())
            self.assertEqual(grab.call_count, 1)
            self.assertEqual(find.ratio_spin.value(), grid)

    def test_vision_always_needs_approval_and_cannot_propose_actions(self):
        p = self.panel
        p.provider.setCurrentIndex(1)
        frame = np.zeros((64, 80, 3), np.uint8)
        with patch.object(self.window.image_frame_manager, "get_screenshot", return_value=frame), \
                patch("flake_searcher.agent_tab.QMessageBox.exec_", return_value=0), \
                patch.object(p, "ask") as ask:
            p.shortcut("vision")
            p.accept()
            ask.assert_not_called()
        p.image_request = True
        p.receive(Reply("go", "right"))
        self.assertIsNone(p.pending)

    def test_direct_question_with_approved_frame_and_read_only_reply(self):
        from PyQt5.QtWidgets import QMessageBox
        p = self.panel
        p.provider.setCurrentIndex(1)
        p.transport.signed_in = True
        self.window.expert.setChecked(True)
        p.catalog_ready([dict(id="fixture", vision=True)])
        p._comparison = "classic"  # Exercise classic controls explicitly.
        p.clear_chat()
        p.select_efforts()
        image = np.zeros((64, 80, 3), np.uint8)
        with patch.object(self.window.image_frame_manager, "get_screenshot", return_value=image) as shot, \
                patch("flake_searcher.agent_tab.QMessageBox.exec_", return_value=QMessageBox.Yes), \
                patch.object(p.transport, "codex") as ask:
            self.send("Ask AI about this view, why did the model miss the lower flake?")
            shot.assert_not_called()
            ask.assert_not_called()
            self.assertEqual(p.pending[0], "vision")
            p.accept()
            args = ask.call_args.args
            context = json.loads(args[1])
            self.assertTrue(context["current"]["image_attached"])
            self.assertIn("lower flake", str(context["conversation"]))
            self.assertTrue(args[2].startswith(b"\x89PNG"))
            self.assertTrue(p.log.images)
            p.receive(Reply("Edge visible", "edge_right"))
            self.assertIsNone(p.pending)
            self.assertIsNone(p.axes.requested)
            self.send("Ask AI if I should move left or change magnification")
            follow = json.loads(ask.call_args.args[1])
            self.assertFalse(follow["current"]["image_attached"])
            self.assertIsNone(ask.call_args.args[2])
            self.assertIn("detector_settings", follow["current"])
            self.assertEqual(shot.call_count, 1)
            p.receive(Reply("What magnification are you using?"))

    def test_provider_directions_are_checked_proposals(self):
        p = self.panel
        self.stage()
        p.provider.setCurrentIndex(1)
        p.transport.signed_in = True
        self.window.expert.setChecked(True)
        p.list_models(['fixture'])
        p._comparison = "classic"  # Exercise classic controls explicitly.
        p.clear_chat()
        p.select_efforts()
        with patch.object(p.transport, "codex"):
            self.send("Ask AI to find the western boundary")
            p.receive(parse_reply('{"reply":"Review","action":"edge_left"}'))
            self.assertEqual(p.axes.requested, "left")
            self.send("Ask AI to sweep up and down the columns")
            p.receive(Reply("Review", "edit_scan", edits=(("first_axis","vertical"),("detector","photos"))))
            self.assertTrue(p.scan_chat.draft.vertical)
            self.send("Ask AI to do the opposite")
            p.receive(Reply("Review", "edit_scan", edits=(("first_axis","diagonal"),)))
            self.assertTrue(p.scan_chat.draft.vertical)
            self.assertIsNone(self.scan.worker)
            self.assertIsNone(p.travel.active)

    def test_chat_history_bounded_and_cleared_between_providers(self):
        p = self.panel
        for _ in range(30):
            self.send("private chat")
        self.assertEqual(len(p.history), 12)
        p.provider.setCurrentIndex(1)
        self.assertFalse(p.history)
        self.assertNotIn("private chat", p.log.toPlainText())
        p.transport._decode(b'{"message":{"content":"bad"}}', "chat")
        self.assertIn("Unrecognized", p.log.toPlainText())
        self.assertIsNone(p.pending)

    def test_no_scan_waits_for_provider_or_exposes_destination(self):
        self.stage()
        p = self.panel
        p.provider.setCurrentIndex(1)
        with TemporaryDirectory() as folder, patch("flake_searcher.autoscan_tab.SETTLE_S", .01), \
                patch.object(self.window.image_frame_manager, "get_screenshot",
                             return_value=np.zeros((64, 80, 3), np.uint8)):
            job = QProcess(p.transport)
            p.transport.job = job   # deliberately never replies
            p.busy(True)
            plan = ScanPlan(p, self.scan)
            plan.destination = folder
            plan.run_scan()
            p.refresh()
            self.assertTrue(p.stop.isEnabled())
            self.wait_for(lambda: self.scan.worker is None)
            self.assertEqual(self.scan.scan_counts["positions"], 4)
            self.assertEqual(len(list(Path(folder).glob("*.png"))), 4)
            self.assertIs(p.transport.job, job)
            self.assertNotIn(folder, json.dumps(snapshot(self.window)))
            self.assertNotIn("test", json.dumps(snapshot(self.window)))
            p.transport.timeout()
            self.assertIsNone(p.transport.job)

    def test_local_stop_and_count_under_blocked_chat(self):
        self.stage()
        self.send("graphene gate 5x")
        self.panel.accept()
        with TemporaryDirectory() as folder, patch("flake_searcher.autoscan_tab.SETTLE_S", .08), \
                patch.object(self.window.image_frame_manager, "get_screenshot",
                             return_value=np.zeros((64, 80, 3), np.uint8)):
            pipeline = self.window.A_Eye_Tab.pipeline
            with patch.object(pipeline, "test", return_value=(None, None, dict(filtered=450))):
                plan = ScanPlan(self.panel, self.scan)
                plan.destination = folder
                plan.run_scan()
                self.wait_for(lambda: self.scan.scan_counts["positions"] > 0)
                self.panel.transport.job = QProcess(self.panel.transport)
                self.send("stop scan")
                self.wait_for(lambda: self.scan.worker is None)
                stats = self.scan.scan_counts
                self.assertEqual(stats["state"], "stopped")
                self.assertEqual(stats["positions"], stats["candidate_frames"])
                self.assertLess(stats["candidate_frames"], 4)
