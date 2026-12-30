"""Exercise the supervised scan flow with a simulated XY controller."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from PyQt5.QtCore import Qt, QEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from flake_searcher.agent import Reply, starter_path
from flake_searcher.agent_actions import snapshot, state_key
from flake_searcher.chip_dialog import ChipDialog
from flake_searcher.main_window import MainWindow
from flake_searcher.pipeline import AutoScanPipeline
from flake_searcher.quick_scan import QuickScan, scan_request
from flake_searcher.trial import assess, advice
from test_motion_controller import DynamicSerial, controller_with


class PlanTests(unittest.TestCase):
    def test_parsing_and_limits(self):
        plan = QuickScan().edit(scan_request("Start an 8 by 6 scan for graphene gate"))
        self.assertFalse(plan.smart)
        self.assertEqual(plan.values(), (8, 10, .1, 6, 10, .1))
        new = plan.edit("make it 100x 3 by 2 with 25 steps at 0.05 rev/s")
        self.assertEqual(new.values(), (3, 25, .05, 2, 25, .05))
        self.assertEqual(new.objective, 100)
        self.assertEqual(new.edit("3x 4").ny, 4)
        self.assertTrue(new.edit("defaults").smart)
        for phrase in ("0 by 4", "101 by 1", "2 steps and 3 steps", "0 rev/s",
                       "6001 steps", "-10 steps", "don't use 20 steps"):
            with self.subTest(phrase=phrase), self.assertRaises(ValueError):
                plan.edit(phrase)
        for phrase in ("scan status", "do not scan", "scan until the edge", "stop scan"):
            self.assertIsNone(scan_request(phrase))

    def test_lowest_available_matching_detector(self):
        plan = QuickScan().edit("graphene gate")
        active = AutoScanPipeline()
        self.assertIn("5×", plan.detector(active)[1])
        with patch("flake_searcher.quick_scan.starter_path",
                   side_effect=lambda key: starter_path(key) if "100x" in key else Path("missing")):
            self.assertIn("100×", plan.detector(active)[1])
            self.assertIsNone(plan.edit("5x").detector(active)[0])
        self.assertIsNone(plan.edit("few layer graphene").detector(active)[0])
        self.assertIsNone(active._model)

    def test_frozen_and_featureless_views_never_raise_pitch(self):
        blank = np.zeros((160, 230), np.uint8)
        for second in (blank.copy(), blank + 2):
            report = assess([(0, 0, blank), (10, 0, second)], 10, 10)
            self.assertFalse(report["suggested_steps"])
            self.assertFalse(report["shift_percent"])
            self.assertTrue(advice(report, {"detectors": 0}))
        self.assertTrue(assess([(0, 0, blank), (0, 10, blank)], 10, 10)["identical_views"])


class QuickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for setting in (patch("flake_searcher.quick_scan.library_root", return_value=self.root),
                        patch("flake_searcher.autoscan_tab.SETTLE_S", .01)):
            setting.start()
            self.addCleanup(setting.stop)
        self.window = MainWindow()
        self.p = self.window.agent
        self.chat = self.p.scan_chat
        self.scan = self.window.autoscan_tab
        self.mc = controller_with(DynamicSerial())
        self.window.manual_tab.motion_controller = self.mc
        self.window.tab_widget.setCurrentWidget(self.p)
        self.app.processEvents()

    def wait(self):
        for _ in range(500):
            if self.scan.worker is None:
                return
            QTest.qWait(10)
        self.fail("Stage did not finish")

    def tearDown(self):
        if self.scan.worker:
            self.scan.stop_scan()
            self.wait()
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def send(self, text):
        self.p.entry.setText(text)
        self.p.send()

    def test_live_stage_defaults_and_requested_override(self):
        stage = self.window.manual_tab
        self.assertEqual(self.chat.fresh().values(), (2, 6000, .4, 2, 6000, .4))
        stage.y_speed_bx.setValue(.17)
        stage.x_angle_bx.setValue(613)
        self.assertEqual(self.chat.fresh().values(), (2, 613, .17, 2, 6000, .17))
        self.assertEqual(self.chat.proposed((("mode", "grid"),)).values(),
                         (2, 613, .4, 2, 6000, .17))
        self.send("regular scan for photos only at 0.17 rev/s")
        self.assertEqual(self.chat.draft.values(), (2, 613, .17, 2, 6000, .17))
        self.assertEqual(stage.x_speed_bx.value(), .4)
        self.assertIsNone(self.scan.worker)

    def test_ask_edit_and_require_fresh_click(self):
        with patch.object(self.p, "ask") as remote:
            self.send("Can you start a scan?")
            self.assertEqual(self.chat.operation, "load")
            self.send("graphene")
            self.assertEqual(self.chat.operation, "load")
            self.p.heard("gate")
            self.assertIn("5×", self.chat.name)
            self.assertTrue(self.chat.draft.smart)
            self.assertIn("full non-chip frame", self.p.log.toPlainText())
            self.assertIn("Preview chip", self.p.apply.text())
            self.send("100x")
            self.assertIn("100×", self.chat.name)
            self.p.trial_btn.click()
            self.send("20 steps")
            self.p.heard("yes")
            self.assertEqual(self.chat.draft.step_y, -20)
            self.assertFalse(self.scan.worker)
            self.mc.move_x(1, speed=.1)
            self.p.apply.click()
            self.assertFalse(self.scan.worker)
            self.assertFalse(list(self.root.iterdir()))
            remote.assert_not_called()

    def test_smart_turn_after_non_chip_frame_and_confirm_travel(self):
        self.send("Start a scan for graphene gate")
        self.send("12 steps")
        self.send("0.08 rev/s")
        observed = []
        def camera(region):
            x, y = self.mc.get_x(), self.mc.get_y()
            observed.append((x, y))
            image = np.full((220, 340, 3), [220, 106, 151], np.uint8)
            if x == 12:
                image[:, 180:] = 0
            if x >= 24 or y <= -24:
                image[:] = 0
            return image

        def preview(dialog):
            self.assertIsNone(self.scan.worker)
            self.assertEqual(dialog.mode.currentIndex(), 1)
            self.assertEqual(dialog.gap.value(), 1)
            self.assertEqual(dialog.speed.value(), .08)
            self.assertEqual((dialog.dx.value(), dialog.dy.value()), (12, -12))
            self.assertTrue(dialog.framing.isChecked())
            dialog.framing.setChecked(False)
            dialog.width_limit.setValue(24)
            dialog.height_limit.setValue(24)
            dialog.show()
            self.app.processEvents()
            QTest.mouseClick(dialog.image, Qt.LeftButton)
            dialog.review.click()
            self.assertFalse(dialog.start.isEnabled())
            dialog.confirm.setChecked(True)
            self.assertTrue(dialog.start.isEnabled())
            return 1

        with patch.object(self.window.image_frame_manager, "get_screenshot", side_effect=camera), \
             patch.object(ChipDialog, "exec_", new=preview):
            self.p.apply.click()
            self.wait()
        self.assertEqual(observed[1:], [(0, 0), (12, 0), (24, 0), (12, -12), (0, -12),
                                       (0, -24), (12, -24), (24, -24)])
        self.assertTrue(self.scan.scan_counts["smart"])
        self.assertEqual(self.scan.scan_counts["detectors"], 1)
        self.assertIsNone(self.window.A_Eye_Tab.pipeline._model)
        self.assertIsNone(self.scan.trial_report)

    def test_smart_trial_preserves_direction_and_settings(self):
        self.send("Start a scan for photos only")
        self.p.trial_btn.click()
        with patch.object(self.window.image_frame_manager, "get_screenshot",
                          return_value=np.zeros((140, 180, 3), np.uint8)):
            self.p.apply.click()
            self.wait()
        self.assertEqual(self.mc.get_y(), -6000)
        self.assertTrue(self.scan.trial_report["identical_views"])
        self.assertTrue(self.scan.smart_btn.isChecked())
        self.assertEqual(self.scan.boundary.currentIndex(), 1)
        self.send("try suggestion")
        self.assertIsNone(self.p.pending)
        self.p.request_key = state_key(self.window)
        self.p.receive(Reply("Review smart scan", "trial_full"))
        self.assertTrue(self.chat.draft.smart)
        self.assertTrue(self.chat.draft.photos_only)
        self.assertIn("Start X 0, Y -6000", self.p.log.toPlainText())
        self.assertIsNone(self.scan.worker)

    def test_measured_trial_keeps_larger_grid_and_pinned_model(self):
        for axis in "xy":
            getattr(self.window.manual_tab, axis+"_angle_bx").setValue(10)
            getattr(self.window.manual_tab, axis+"_speed_bx").setValue(.1)
        base = np.random.default_rng(18).integers(0, 255, (520, 630), dtype=np.uint8)
        def camera(region):
            x, y = self.mc.get_x()*4, self.mc.get_y()*5
            return np.repeat(base[y:y+320, x:x+450, None], 3, axis=2)
        active = self.window.A_Eye_Tab.pipeline
        active.load_model_from_path(starter_path("bn-thin-5x"))
        pinned = active._model
        self.send("Start a scan")
        self.assertIs(self.chat.preview._model, pinned)
        self.send("graphene gate")
        self.send("8 by 6")
        self.p.trial_btn.click()
        with patch.object(self.window.image_frame_manager, "get_screenshot", side_effect=camera):
            self.p.apply.click()
            self.wait()
            self.assertEqual(self.scan.scan_counts["positions"], 4)
            self.assertEqual(self.scan.trial_report["suggested_steps"], {"X": 12})
            data = snapshot(self.window)
            self.assertIn("last_trial", data)
            self.assertNotIn(str(self.root), json.dumps(data))
            self.send("try suggestion")
            self.assertEqual(self.chat.draft.dx, 12)
            self.assertEqual(self.chat.draft.dy, 10)
            self.p.apply.click()
            self.wait()
        self.send("full scan")
        self.assertEqual(self.chat.draft.values(), (8, 12, .1, 6, 10, .1))
        self.assertIn("Start X 0, Y 20", self.p.log.toPlainText())
        self.assertIs(active._model, pinned)
        self.assertEqual(len(list(self.root.rglob("s*_x*_y*_z*.png"))), 8)
        self.assertEqual(len(list(self.root.rglob("meta*/outline.png"))), 2)
        self.assertIsNone(self.scan.worker)

    def test_invalid_capture_stops_before_first_move(self):
        self.send("start a trial scan for photos only")
        with patch.object(self.window.image_frame_manager, "get_screenshot", side_effect=OSError):
            self.p.apply.click()
            self.wait()
        self.assertEqual(self.scan.scan_counts["state"], "stopped")
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (0, 0))
        self.assertIsNone(self.scan.trial_report)

    def test_voice_and_button_choices_share_the_draft(self):
        self.send("Can you start a scan?")
        self.assertEqual(self.p.options, ("Graphene", "hBN", "Photos only"))
        self.p.option_buttons[0].click()
        self.assertEqual(self.p.options, ("Monolayer", "Few-layer", "Gate"))
        self.p.heard("the third one")
        self.assertEqual(self.chat.draft.kind, "gate")
        self.p.heard("X twelve steps, Y eight steps and half speed")
        first = self.chat.draft
        self.assertEqual(first.values(), (2, 12, .2, 2, 8, .2))
        self.send("wait for two empty frames and X limit 180")
        second = self.chat.draft
        self.assertEqual((second.gap, second.x_limit), (2, 180))
        self.send("scan status")
        self.send("show folders")
        self.p.heard("undo that")
        self.assertEqual(self.chat.draft, first)
        self.send("redo")
        self.assertEqual(self.chat.draft, second)
        self.send("X 13 and Y 6001")
        self.assertEqual(self.chat.draft, second)
        self.assertIsNone(self.p.pending)
        self.send("review plan")
        self.assertEqual(self.chat.draft, second)
        self.p.trial_btn.click()
        self.send("undo")
        self.assertTrue(self.chat.draft.smart)
        self.send("redo")
        self.assertTrue(self.chat.draft.trial_only)
        self.p.heard("yes")
        self.assertIsNone(self.scan.worker)
        self.assertFalse(self.root.exists() and list(self.root.iterdir()))

    def test_model_numbers_follow_the_displayed_order_and_keep_names_local(self):
        paths = [starter_path("gr-good_for_gate-5x"), starter_path("bn-thin-100x")]
        with patch("flake_searcher.lab_guide.model_files", return_value=paths):
            self.send("list models")
            self.assertIn("2. hBN thin", self.p.log.toPlainText())
            self.p.heard("load number two")
            self.assertEqual(self.p.pending[0], "bn-thin-100x")
            self.assertIsNone(self.window.A_Eye_Tab.pipeline._model)
            self.send("yes")
            self.assertEqual(self.window.A_Eye_Tab.pipeline.active_path, paths[1])
            self.send("Start a scan")
            self.send("list models")
            self.send("the first one")
            self.assertEqual(self.chat.preview.active_path, paths[0])
            self.assertEqual(self.window.A_Eye_Tab.pipeline.active_path, paths[1])
        self.p.clear_chat()
        private = self.root / "private-target.h5"
        with patch("flake_searcher.lab_guide.model_files", return_value=[private]):
            self.send("list models")
            self.send("first")
            self.assertEqual(self.p.pending[0], "local_pick")
            self.p.heard("yes")
            self.assertEqual(self.window.A_Eye_Tab.pipeline.active_path, paths[1])
            self.assertNotIn("private-target", json.dumps(list(self.p.history)))
        self.p.clear_chat()
        self.assertIsNone(self.p.lab.selected)

    def test_question_interrupts_scan_without_losing_work_or_approving_motion(self):
        self.send("start a scan for graphene gate")
        self.send("45 steps")
        original = self.chat.draft
        self.send("move right")
        self.assertEqual(self.p.pending[0], "right")
        self.p.heard("yes")
        self.assertEqual(self.mc.get_x(), 0)
        self.send("review plan")
        self.assertEqual(self.chat.draft, original)
        self.send("undo")
        self.send("25 steps")
        self.send("redo")
        self.assertEqual(self.chat.draft.dx, 25)
        self.p.clear_chat()
        self.assertIsNone(self.chat.public_state())
        self.assertFalse(self.chat.past)

    def test_preview_receives_boundary_and_travel_edits(self):
        self.send("Start a scan for graphene gate")
        self.send("X limit 150, Y limit 60 and three empty frames")
        self.send("X 15, Y 6 and half speed")
        values = []
        def cancel(dialog):
            values.append((dialog.dx.value(), dialog.dy.value(), dialog.speed.value(),
                           dialog.width_limit.value(), dialog.height_limit.value(),
                           dialog.gap.value(), dialog.mode.currentIndex()))
            return 0
        with patch.object(ChipDialog, "exec_", new=cancel), patch.object(
                self.window.image_frame_manager, "get_screenshot",
                return_value=np.zeros((220, 340, 3), np.uint8)):
            self.p.apply.click()
            self.send("turn at the edge")
            self.p.apply.click()
        self.assertEqual(values, [(15, -6, .2, 150, 60, 3, 1), (15, -6, .2, 150, 60, 3, 0)])
        self.assertIsNone(self.scan.worker)

    def test_connected_models_get_plan_and_can_only_propose_validated_edits(self):
        from flake_searcher.provider_controls import CHATGPT, OLLAMA, OPENAI, CLAUDE, DEEPSEEK
        message = dict(action="edit_scan", reply="Done", number=0, points=[],
                       edits=[dict(field="x_steps", value="15"), dict(field="empty_frames", value="3")])
        p = self.p
        with patch.object(p, "account_action"), patch.object(p.transport, "codex") as cli, \
                patch.object(p.transport, "ollama") as local, patch.object(p.transport, "cloud") as api:
            for index in (CHATGPT, OLLAMA, OPENAI, CLAUDE, DEEPSEEK):
                with self.subTest(provider=index):
                    p.provider.setCurrentIndex(index)
                    p.api_key = "dummy"
                    p.transport.signed_in = True
                    p.catalog_ready([{"id": "test", "effort": []}])
                    p.host.expert.setChecked(True)
                    p._comparison = "classic"  # Classic structured scan editing
                    p.clear_chat()
                    p.select_efforts()
                    def answer(action, **changes):
                        body = dict(action=action, reply="Review", edits=[
                            dict(field=k, value=v) for k, v in changes.items()])
                        p.transport._decode(json.dumps(body).encode())
                    self.send("start a scan for graphene gate")
                    answer("edit_scan", material="Graphene", kind="gate")
                    self.send("X 13 steps")
                    answer("edit_scan", x_steps="13")
                    self.send("I'd like slightly more space horizontally and to bridge wider gaps")
                    query = (cli.call_args.args[1] if index == CHATGPT else local.call_args.args[1]
                             if index == OLLAMA else api.call_args.args[4])
                    self.assertNotIn(str(self.root), query)
                    draft = json.loads(query)["current"]["scan_draft"]
                    self.assertEqual(draft["x_steps"], 13)
                    self.assertEqual(draft["previous_values"]["x_steps"], 6000)
                    self.assertIn("5×", draft["proposed_detector"])
                    p.transport._decode(json.dumps(message).encode())
                    self.assertEqual((self.chat.draft.dx, self.chat.draft.gap), (15, 3))
                    self.assertNotIn("Done", p.log.toPlainText())
                    self.assertIsNone(self.scan.worker)
                    self.send("undo")
                    answer("undo_scan")
                    self.assertEqual(self.chat.draft.dx, 13)
            self.send("Change my horizontal spacing a bit")
            self.mc.move_x(1, speed=.1)
            p.transport._decode(json.dumps(message).encode())
            self.assertEqual(self.chat.draft.dx, 13)
            self.assertIsNone(p.pending)
            self.assertIsNone(self.scan.worker)
            p.transport.signed_in = False

    def test_edit_after_completed_trial_and_reject_unverified_motion(self):
        self.send("Start a trial scan for photos only")
        with patch.object(self.window.image_frame_manager, "get_screenshot",
                          return_value=np.zeros((140, 180, 3), np.uint8)):
            self.p.apply.click()
            self.wait()
        self.send("15 steps")
        self.assertEqual(self.chat.draft.dx, 15)
        self.assertTrue(self.chat.draft.trial_only)
        self.send("undo")
        self.assertEqual(self.chat.draft.dx, 6000)
        self.send("move and check")
        self.assertEqual(self.p.options, ("Left", "Right", "Up", "Down"))
        self.send("option four")
        self.assertNotIn(self.p.pending[0], ("visit", "origin"))
        self.assertIsNone(self.scan.worker)

    def test_provider_cannot_smuggle_invalid_settings_or_other_actions(self):
        from flake_searcher.agent import parse_reply
        from flake_searcher.scan_edits import revise
        change = dict(field="x_steps", value="42")
        for bad in ([change, change], [dict(field="destination", value="path")],
                    [dict(field="speed", value=1)], "bad", [], [dict(field="run", value="yes")]):
            with self.assertRaises(ValueError):
                parse_reply(json.dumps(dict(action="edit_scan", reply="ok", edits=bad)))
        with self.assertRaises(ValueError):
            parse_reply(json.dumps(dict(action="right", reply="ok", edits=[change])))
        for field, value in (("speed", "NaN"), ("speed", "0.401"), ("x_limit", "0"),
                             ("x_steps", "6001"), ("kind", "invented"), ("empty_frames", "7")):
            with self.assertRaises(ValueError):
                revise(QuickScan(), [(field, value)])
        self.send("start a scan for graphene gate")
        original = self.chat.draft
        self.chat.revise((("x_steps", "20"), ("x_limit", "2")))
        self.assertEqual(original, self.chat.draft)
        self.assertIsNone(self.scan.worker)
