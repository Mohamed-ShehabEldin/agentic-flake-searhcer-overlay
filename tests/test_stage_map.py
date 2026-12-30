"""No serial ports, physical moves or real profile directories in these tests."""
from itertools import product
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from PyQt5.QtCore import QEvent, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from flake_searcher.chip_scan import ChipPlan, ChipRoute
from flake_searcher.chip_dialog import ChipDialog
from flake_searcher.main_window import MainWindow
from flake_searcher.stage_map import (Axes, CORNERS, EDGES, CornerSearch, DIRECTIONS, device_key,
                                     save_mapping, saved_mapping)
from test_motion_controller import controller_with, DynamicSerial


CHIP = (212, 120, 156)


def field(x=0, y=0):
    """Signed camera displacement toward each edge, in percent."""
    frame = np.full((200, 300, 3), CHIP, np.uint8)
    if y > 0:
        frame[:2*y] = 0
    if y < 0:
        frame[2*y:] = 0
    if x < 0:
        frame[:, :-3*x] = 0
    if x > 0:
        frame[:, -3*x:] = 0
    return frame


class DirectionTests(unittest.TestCase):
    @patch("flake_searcher.framing.progress", return_value=.2)
    def test_all_four_corners_under_all_eight_orientations(self, measured):
        for x, y in product(DIRECTIONS, repeat=2):
            if (x in ("left", "right")) == (y in ("left", "right")):
                with self.assertRaises(ValueError):
                    Axes(x, y)
                continue
            axes = Axes(x, y)
            for corner in CORNERS:
                with self.subTest(mapping=axes, corner=corner):
                    route = CornerSearch(ChipPlan(CHIP), axes, corner, increments=(5, 5))
                    raw = {"X": 0, "Y": 0}
                    for _ in range(3):
                        dx, dy = axes.logical(raw["X"], raw["Y"])
                        step = route.observe(field(4*dx, 4*dy))
                        if step is None:
                            break
                        raw[step[0]] += step[1]
                    self.assertIsNone(step)
                    self.assertEqual(dx, -5 if corner.endswith("left") else 5)
                    self.assertEqual(dy, 5 if corner.startswith("top") else -5)
                    self.assertEqual(route.visits, {"X": 1, "Y": 1})

    @patch("flake_searcher.framing.progress", return_value=.2)
    def test_single_edges_never_touch_the_other_axis(self, measured):
        for x, y in product(DIRECTIONS, repeat=2):
            if (x in ("left", "right")) == (y in ("left", "right")):
                continue
            axes = Axes(x, y)
            for target, xy in zip(EDGES, ((0, 5), (0, -5), (-5, 0), (5, 0))):
                route = CornerSearch(ChipPlan(CHIP), axes, target, increments=(5, 5))
                motor, steps = route.observe(field())
                self.assertEqual(axes.logical(steps if motor=="X" else 0, steps if motor=="Y" else 0), xy)
                self.assertIsNone(route.observe(field(xy[0]*4, xy[1]*4)))

    def test_vertical_edge_turns_on_leading_side_only(self):
        for sign, mirrored in product((-1, 1), (True, False)):
            plan = ChipPlan(CHIP, mode="edge", vertical=True, dx=-4, dy=sign*7,
                            width=8, height=21, mirrored=mirrored)
            route = ChipRoute(plan)
            front = 30*sign*(-1 if mirrored else 1)
            self.assertEqual(route.observe(field(y=-front)), (("Y", sign*7),))
            self.assertEqual(route.observe(field(y=front)), (("X", -4),))
            self.assertEqual(route.observe(field(y=front)), (("Y", -sign*7),))
            self.assertEqual(route.observe(field(y=-front)), (("X", -4),))
        with self.assertRaises(ValueError):
            ChipPlan(CHIP, height=0, vertical=True).validate()

    def test_bad_feed_outside_chip_and_limit(self):
        seek = CornerSearch(ChipPlan(CHIP), Axes("right", "up"), "bottom left")
        self.assertEqual(seek.observe(field()), ("Y", -1000))
        with self.assertRaisesRegex(ValueError, "Identical"):
            seek.observe(field())
        with self.assertRaisesRegex(ValueError, "lost"):
            seek.observe(field(100))
        seek.used["Y"] = seek.limits["Y"]
        seek.pending = None
        with self.assertRaisesRegex(ValueError, "limit"):
            seek.observe(field()+1)

    def test_profiles_follow_usb_identity_across_ports(self):
        usb = SimpleNamespace(device="COM4", serial_number="mock", vid=19, pid=37)
        mc = SimpleNamespace(com_port="COM4")
        with TemporaryDirectory() as directory, \
             patch("flake_searcher.stage_map.library_root", return_value=Path(directory)), \
             patch("flake_searcher.stage_map.list_ports.comports", return_value=[usb]):
            axes = Axes("up", "left")
            save_mapping(device_key(mc), axes)
            mc.com_port = usb.device = "COM8"
            self.assertEqual(saved_mapping(device_key(mc)), axes)
            usb.serial_number = "other"
            self.assertIsNone(saved_mapping(device_key(mc)))
            usb.serial_number = None
            self.assertEqual(device_key(mc), "port:COM8")
            path = Path(directory) / "stage-directions.json"
            path.write_text("invalid", encoding="utf-8")
            self.assertIsNone(saved_mapping(device_key(mc)))


class SetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.root = Path(folder.name)
        self.addCleanup(folder.cleanup)
        for item in (patch("flake_searcher.stage_map.library_root", return_value=self.root),
                     patch("flake_searcher.stage_map.list_ports.comports", return_value=[]),
                     patch("flake_searcher.quick_scan.library_root", return_value=self.root),
                     patch("flake_searcher.autoscan_tab.SETTLE_S", .01)):
            item.start()
            self.addCleanup(item.stop)
        self.window = MainWindow()
        self.p = self.window.agent
        self.scan = self.window.autoscan_tab
        self.mc = controller_with(DynamicSerial())
        # The synthetic chip is scaled to five-step probes, independent of lab settings.
        self.window.manual_tab.x_angle_bx.setValue(5)
        self.window.manual_tab.y_angle_bx.setValue(5)
        self.window.manual_tab.motion_controller = self.mc
        self.window.tab_widget.setCurrentWidget(self.p)
        self.app.processEvents()

    def wait(self):
        for _ in range(650):
            if not self.p.travel.active and not self.scan.worker:
                return
            QTest.qWait(10)
        self.fail("Worker did not finish")

    def tearDown(self):
        self.p.travel.stop()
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

    def probe(self, x, y):
        self.p.apply.click()
        self.wait()
        self.p.heard(x)
        self.p.apply.click()
        self.wait()
        self.p.heard(y)

    def test_recalibration_requires_two_tests_and_explicit_save(self):
        key = device_key(self.mc)
        original = Axes("right", "down")
        save_mapping(key, original)
        self.send("check motor directions")
        self.assertEqual(self.p.axes.proposal[0], "reuse")
        self.send("use saved directions")
        self.assertEqual(self.p.axes.active(), original)
        self.assertEqual(self.mc.get_x(), 0)
        self.send("I changed the hardware. Update motor directions")
        self.assertEqual(self.p.axes.proposal[0], "probe")
        self.assertIsNone(self.p.axes.active())
        self.probe("up", "down")
        self.assertIsNone(self.p.pending)
        self.assertEqual(saved_mapping(key), original)
        self.send("retest motors")
        self.probe("down", "left")
        self.assertEqual(self.p.pending[0], "axis_setup")
        self.send("cancel")
        self.assertEqual(saved_mapping(key), original)
        self.send("update motor directions")
        self.probe("up", "right")
        self.assertEqual(saved_mapping(key), original)
        self.send("save directions")
        self.assertEqual(saved_mapping(key), Axes("up", "right"))
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (15, 15))
        self.window.manual_tab.motion_controller = controller_with(DynamicSerial())
        self.assertIsNone(self.p.axes.active())

    def test_compare_inconclusive_then_operator_reports_no_shift(self):
        self.window.image_frame_manager.get_screenshot = field
        for report in ("I didn't see movemt", "I didn’t see it move", "Nothing moved",
                       "Not sure", "I saw nothing", "I can't tell", "No movement"):
            with self.subTest(report=report):
                self.send("Retest motors")
                if report == "I didn't see movemt":
                    self.send("Compare views")
                self.p.apply.click()
                self.wait()
                self.assertIsNotNone(self.p.axes.waiting)
                if report == "I didn't see movemt":
                    self.assertFalse(self.p.options)
                    QTest.qWait(650)
                    self.assertEqual(self.p.options, ("No movement", "Not sure", "I saw a shift"))
                writes = list(self.mc.ser.writes)
                self.send(report)
                self.assertFalse(self.p.options)
                self.assertIsNone(self.p.axes.waiting)
                self.assertIsNone(self.p.pending)
                self.assertIsNone(self.p.axes.active())
                self.assertEqual(self.p.session.events[-1][1]["event"], "operator_shift_unclear")
                self.assertEqual(self.mc.ser.writes, writes)
                self.assertEqual(self.mc.get_y(), 0)

    def test_early_unclear_answer_is_not_overwritten_by_delayed_comparison(self):
        self.window.image_frame_manager.get_screenshot = field
        self.send("Retest motors")
        self.send("Compare views")
        self.p.apply.click()
        self.wait()
        self.p.heard("I didn't see any movement")
        QTest.qWait(620)
        self.assertFalse(self.p.options)
        self.assertIsNone(self.p.axes.waiting)
        self.assertIsNone(self.p.pending)
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (5, 0))

    def test_zero_estimate_allows_independent_manual_observation(self):
        self.window.image_frame_manager.get_screenshot = field
        estimate = dict(status="estimated feature motion", right_percent=0, down_percent=0)
        with patch("flake_searcher.axis_guide.shift_estimate", return_value=estimate):
            self.send("Retest motors")
            self.send("Compare views")
            self.p.apply.click()
            self.wait()
            QTest.qWait(620)
        self.assertIn("no measurable shift", self.p.log.toPlainText())
        self.assertNotIn("Which side showed", self.p.log.toPlainText())
        self.p.choose_option(2)
        self.assertEqual(self.p.options, ("Left", "Right", "Up", "Down"))
        self.send("Right")
        self.assertEqual(self.p.axes.first, "right")
        self.assertEqual(self.p.axes.pending_axis, "Y")
        self.assertEqual(self.mc.get_y(), 0)

    def test_stale_probe_and_stop_do_not_move(self):
        self.send("calibrate motors")
        self.mc.move_x(1, speed=.1)
        self.p.apply.click()
        self.assertIsNone(self.p.travel.active)
        self.send("retest motors")
        self.p.heard("stop")
        self.p.apply.click()
        self.assertIsNone(self.p.travel.active)
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (1, 0))

    def test_edge_disambiguation_and_scan_edits_do_not_move(self):
        self.send("Find a horizontal edge")
        self.assertEqual(self.p.options, ("Top edge", "Bottom edge"))
        self.p.heard("bottom")
        self.assertEqual(self.p.axes.requested, "bottom")
        self.send("find an edge")
        self.assertEqual(len(self.p.options), 4)
        self.send("right")
        self.assertEqual(self.p.axes.requested, "right")
        for message, target in (("go to the top", "top"), ("find the bottom edge of the chip", "bottom"),
                                ("go to the left edge", "left"), ("seek the right chip edge", "right")):
            self.send(message)
            self.assertEqual(self.p.axes.requested, target)
        self.send("start a vertical scan for photos only")
        self.assertTrue(self.p.scan_chat.draft.vertical)
        self.send("horizontal first and Y eight steps")
        self.assertFalse(self.p.scan_chat.draft.vertical)
        self.assertEqual(self.p.scan_chat.draft.dy, 8)
        self.send("undo")
        self.assertTrue(self.p.scan_chat.draft.vertical)
        self.assertEqual(self.p.scan_chat.draft.dy, 5)
        self.assertIsNone(self.scan.worker)
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (0, 0))

    def test_menu_chat_and_regular_grid_use_same_calibrated_plan(self):
        self.p.axes.binding, self.p.axes.mapping = self.mc.connection_id, Axes("down", "left")
        self.p.axes.anchor = self.p.axes.location(), "bottom right"
        self.send("start a vertical scan for photos only")
        self.send("x 7 and y 12")
        self.p.shortcut("smart_edge")
        d = self.p.scan_chat.draft
        self.assertTrue(d.smart and d.vertical and d.photos_only)
        self.assertEqual((d.step_x, d.step_y, d.boundary), (-7, 12, "edge"))
        self.assertEqual(self.p.scan_chat.public_state()["coordinates"], "view")
        self.p.shortcut("scan")
        self.assertFalse(self.p.scan_chat.draft.smart)
        self.assertIn("up first, step left", self.p.axes.direction())
        fields = []
        def camera(*args):
            fields.append((self.mc.get_x(), self.mc.get_y()))
            return field()
        with patch.object(self.window.image_frame_manager, "get_screenshot", side_effect=camera):
            self.p.apply.click()
            self.wait()
        self.assertEqual(fields, [(0, 0), (-12, 0), (-12, 7), (0, 7)])

    def test_full_corner_request_with_feature_motion_and_stage_defaults(self):
        from test_visual_navigation import surface
        scene = surface()
        self.p.axes.binding, self.p.axes.mapping = self.mc.connection_id, Axes("right", "up")
        for axis in "xy":
            getattr(self.window.manual_tab, axis + "_angle_bx").setValue(1000)

        def camera(*args):
            x = 270 + round(self.mc.get_x() * .077)
            y = 223 - round(self.mc.get_y() * .062)
            frame = scene[y:y+360, x:x+480].copy()
            frame[120:122, 120:232] = (255, 0, 0)
            return frame

        def approve(d):
            d.show()
            self.app.processEvents()
            QTest.mouseClick(d.image, Qt.LeftButton)
            d.confirm.setChecked(True)
            self.assertTrue(d.start.isEnabled())
            return 1

        with patch.object(ChipDialog, "exec_", new=approve), patch.object(
                self.window.image_frame_manager, "get_screenshot", side_effect=camera):
            self.send("Go to the top left corner of this chip")
            self.p.apply.click()
            self.wait()
        self.assertEqual(self.p.axes.corner(), "top left")
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (-1000, 1000))
        self.assertEqual(self.mc.ser.writes, ["S 195"] + ["Y 50"] * 20 + ["S 195"] + ["X -50"] * 20)
        self.assertIn("X +1000 then Y -1000", self.p.log.toPlainText())

    def test_corner_stop_during_first_command_blocks_next_chunk(self):
        from threading import Event
        self.p.axes.binding, self.p.axes.mapping = self.mc.connection_id, Axes("right", "up")
        self.window.manual_tab.y_angle_bx.setValue(1000)
        started, release = Event(), Event()
        write = self.mc.ser.write

        def pause(payload):
            count = write(payload)
            if payload.startswith(b"Y "):
                started.set()
                release.wait(2)
            return count

        def approve(d):
            d.reference = CHIP
            d.refresh()
            d.confirm.setChecked(True)
            return 1

        with patch.object(ChipDialog, "exec_", new=approve), patch.object(
                self.window.image_frame_manager, "get_screenshot", return_value=field()), \
                patch.object(self.mc.ser, "write", side_effect=pause):
            self.send("Find the top left corner")
            self.p.apply.click()
            try:
                self.assertEqual(self.p.stop.text(), "Stop motion")
                self.assertTrue(self.p.stop.isEnabled())
                for _ in range(200):
                    if started.is_set():
                        break
                    QTest.qWait(10)
                self.assertTrue(started.is_set())
                self.p.stop.click()
            finally:
                release.set()
            self.wait()
        self.assertEqual(self.mc.ser.writes, ["S 195", "Y 50"])
        self.assertFalse(self.p.axes.corner())

    def test_fresh_boundary_and_stage_share_6000_steps(self):
        from flake_searcher.main_window import MainWindow
        fresh = MainWindow()
        self.addCleanup(fresh.deleteLater)
        fresh.manual_tab.motion_controller = self.mc
        panel = fresh.agent
        panel.axes.binding, panel.axes.mapping = self.mc.connection_id, Axes("right", "up")
        seen = []
        def cancel(d):
            seen.append([d.pitch[a].value() for a in "XY"])
            self.assertEqual(d.caps["X"].maximum(), 2**31 - 1)
            return 0
        with patch.object(ChipDialog, "exec_", new=cancel), patch.object(
                fresh.image_frame_manager, "get_screenshot", return_value=field()):
            panel.axes.begin("top left")
            panel.apply.click()
        self.assertEqual(seen, [[6000, 6000]])
        self.assertEqual(fresh.manual_tab.y_angle_bx.value(), 6000)
        self.assertEqual(self.mc.ser.writes, [])

    def test_corner_review_keeps_guide_image_and_limits_separate(self):
        for w, h in ((320, 200), (1345, 884)):
            d = ChipDialog(self.p, np.full((h, w, 3), CHIP, np.uint8),
                           corner="top left", axes=Axes("right", "up"))
            d.show()
            self.app.processEvents()
            for selected in (False, True):
                if selected:
                    d.reference = CHIP
                    d.adjust.setChecked(True)
                    d.refresh()
                    self.app.processEvents()
                for label in (d.guide, d.note):
                    self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
                self.assertLess(d.image.geometry().bottom(), d.adjust.y())
                self.assertGreaterEqual(d.confirm.width(), d.confirm.sizeHint().width())
                for motor in "XY":
                    for field in (d.pitch[motor], d.caps[motor], d.rates[motor]):
                        self.assertGreaterEqual(field.width(), field.minimumSizeHint().width())
                self.assertLess(d.start.geometry().bottom(), d.height())
                self.assertFalse(d.start.isEnabled())
            d.reject()
        self.assertEqual(self.mc.ser.writes, [])

    def test_corner_limit_typed_values_preserve_signs_and_invalidate_review(self):
        d = ChipDialog(self.p, field(), corner="top left", axes=Axes("right", "up"))
        d.reference = CHIP
        d.refresh()
        d.show()
        self.app.processEvents()
        for motor, value in (("Y", 1), ("X", 10_000_000), ("X", 2**31 - 1)):
            d.confirm.setChecked(True)
            self.assertTrue(d.start.isEnabled())
            box = d.caps[motor]
            box.selectAll()
            QTest.keyClicks(box, str(value))
            self.assertEqual(box.value(), value)
            self.assertFalse(d.start.isEnabled())
        self.assertIn("Y +1, X -2147483647", d.note.text())
        d.reject()
        self.assertEqual(self.mc.ser.writes, [])

    def test_corner_review_uses_live_stage_speed_and_distance(self):
        self.p.axes.binding, self.p.axes.mapping = self.mc.connection_id, Axes("right", "up")
        for a in "xy":
            getattr(self.window.manual_tab, a+"_angle_bx").setValue(1000)
        self.window.manual_tab.y_speed_bx.setValue(.23)
        seen = []
        def cancel(d):
            seen.extend((d.pitch[a].value(), d.rates[a].value()) for a in "XY")
            self.assertIn("stops automatically", d.guide.text())
            self.assertIn("if the PC fails", d.guide.text())
            d.reference = CHIP
            d.refresh()
            self.assertIn("Y +1000000, X -1000000", d.note.text())
            self.assertFalse(d.start.isEnabled())
            for a in "XY":
                self.assertEqual(d.caps[a].value(), 1000000)
                d.confirm.setChecked(True)
                self.assertTrue(d.start.isEnabled())
                d.caps[a].setValue(1000)
                self.assertFalse(d.start.isEnabled())
            self.assertIn("Y +1000, X -1000", d.note.text())
            return 0
        with patch.object(ChipDialog, "exec_", new=cancel), patch.object(
                self.window.image_frame_manager, "get_screenshot", return_value=field()):
            self.send("Go to the top left corner")
            self.p.apply.click()
        self.assertEqual(seen, [(1000, .4), (1000, .23)])
        self.assertIn("X +1000 then Y -1000", self.p.axes.direction())
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (0, 0))

    def test_mapped_jog_label_and_changes_invalidate_approval(self):
        self.p.axes.binding, self.p.axes.mapping = self.mc.connection_id, Axes("down", "left")
        self.send("move right")
        self.assertIn("Y -5 steps · 0.4 rev/s", self.p.apply.text())
        self.p.axes.mapping = Axes("right", "up")
        with patch("flake_searcher.agent_actions.confirm") as confirm:
            self.p.apply.click()
            confirm.assert_not_called()
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (0, 0))
        self.send("move left")
        self.p.stop_scan()
        self.assertIsNone(self.p.pending)
        self.assertIsNone(self.p.request_key)

    def test_smart_review_blocks_outward_travel_from_any_corner(self):
        for start in CORNERS:
            dialog = ChipDialog(self.p, field(), "folder", axes=Axes("left", "down"), start_corner=start)
            dialog.show()
            self.app.processEvents()
            dx, dy = (-7 if "right" in start else 7), (12 if "bottom" in start else -12)
            dialog.dx.setValue(dx)
            dialog.dy.setValue(dy)
            QTest.mouseClick(dialog.image, Qt.LeftButton)
            dialog.review.click()
            for vertical in (False, True):
                dialog.vertical.setChecked(vertical)
                for box, pitch in ((dialog.dx, dx), (dialog.dy, dy)):
                    dialog.confirm.setChecked(True)
                    self.assertTrue(dialog.start.isEnabled())
                    box.setValue(-pitch)
                    dialog.confirm.setChecked(True)
                    self.assertIsNone(dialog.plan)
                    self.assertFalse(dialog.start.isEnabled())
                    box.setValue(pitch)
                    self.assertFalse(dialog.start.isEnabled())
            dialog.reject()
            dialog.deleteLater()

    def test_vertical_fixed_grid_preserves_field_counts(self):
        self.send("start a regular vertical scan for photos only")
        self.send("3 by 2")
        self.send("X seven steps and Y twelve steps")
        frames = []
        def camera(*args):
            frames.append((self.mc.get_x(), self.mc.get_y()))
            return field()
        with patch.object(self.window.image_frame_manager, "get_screenshot", side_effect=camera):
            self.p.apply.click()
            self.assertIn("Y +12", self.p.axes.direction())
            self.wait()
        self.assertEqual(frames, [(0, 0), (0, 12), (7, 12), (7, 0), (14, 0), (14, 12)])

    def test_vertical_trial_preserves_view_pitch_with_swapped_motors(self):
        axes = self.p.axes
        axes.binding, axes.mapping = self.mc.connection_id, Axes("down", "left")
        axes.anchor = axes.location(), "top right"
        self.send("start a vertical scan from there")
        self.send("photos only")
        self.send("X seven steps and Y twelve steps")
        self.send("try a trial")
        self.assertIn("down first, step left", axes.direction())
        frames = []
        def camera(*args):
            frames.append((self.mc.get_x(), self.mc.get_y()))
            return field()
        with patch.object(self.window.image_frame_manager, "get_screenshot", side_effect=camera), \
             patch("flake_searcher.trial.assess", return_value=None) as check:
            self.p.apply.click()
            self.wait()
        self.assertEqual(frames, [(0, 0), (12, 0), (12, 7), (0, 7)])
        self.assertEqual(check.call_args.args[1:], (7, 12))

    @patch("flake_searcher.framing.progress", return_value=.2)
    def test_single_edge_then_vertical_smart_scan(self, measured):
        axes = self.p.axes
        axes.binding, axes.mapping = self.mc.connection_id, Axes("down", "left")
        self.send("find a vertical edge")
        self.assertEqual(self.p.options, ("Left edge", "Right edge"))
        self.send("right")
        frames = []
        def camera(*args):
            x, y = self.mc.get_x(), self.mc.get_y()
            frames.append((x, y))
            return field(100 if x >= 20 else 20 if y <= -5 else 0)
        def approve(d):
            d.show()
            self.app.processEvents()
            QTest.mouseClick(d.image, Qt.LeftButton)
            if d.corner:
                d.pitch["Y"].setValue(5)
                d.caps["Y"].setValue(100)
                self.assertIn("Y -100", d.note.text())
                self.assertNotIn("X +100", d.note.text())
            else:
                self.assertTrue(d.vertical.isChecked())
                d.width_limit.setValue(10)
                d.height_limit.setValue(30)
                d.review.click()
                d.framing.setChecked(False)
                d.confirm.setChecked(True)
                d.vertical.click()
                self.assertFalse(d.start.isEnabled())
                d.vertical.click()
                self.assertIn("down first, step left", d.note.text())
            d.confirm.setChecked(True)
            self.assertTrue(d.start.isEnabled())
            return 1
        with patch.object(ChipDialog, "exec_", new=approve), \
             patch.object(self.window.image_frame_manager, "get_screenshot", side_effect=camera):
            self.p.apply.click()
            self.wait()
            self.assertEqual(axes.corner(), "right")
            self.assertEqual((self.mc.get_x(), self.mc.get_y()), (0, -5))
            self.send("start a vertical scan from there")
            self.send("10 steps")
            self.send("photos only")
            self.send("smart framing off, X limit 200, Y limit 100")
            self.assertFalse(self.p.scan_chat.draft.framing)
            self.send("review plan")
            frames.clear()
            self.p.apply.click()
            from flake_searcher.agent_actions import snapshot
            data = snapshot(self.window)
            self.assertEqual(data["active_plan"]["first_axis"], "y")
            self.assertEqual(data["active_plan"]["y_limit"], 30)
            self.assertEqual(data["active_plan"]["coordinates"], "view")
            self.assertIn("elapsed_seconds", data)
            self.wait()
        self.assertEqual(frames[1:], [(0, -5), (10, -5), (20, -5), (10, 5), (0, 5)])
        self.send("any flakes in this column?")
        self.assertIn("Column 2", self.p.log.toPlainText())

    @patch("flake_searcher.framing.progress", return_value=.2)
    def test_swapped_motor_corner_then_inward_smart_scan(self, measured):
        self.send("Go to the bottom right corner")
        self.probe("up", "right")
        self.send("save directions")
        self.assertEqual(self.p.axes.proposal[0], "corner")
        def seek(*args):
            return field((self.mc.get_y()-5)*4, (self.mc.get_x()-5)*4)
        def approve(d):
            d.show()
            self.app.processEvents()
            QTest.mouseClick(d.image, Qt.LeftButton)
            if d.corner:
                for box in d.pitch.values():
                    box.setValue(5)
            if not d.corner:
                d.width_limit.setValue(20)
                d.height_limit.setValue(10)
                d.review.click()
            self.assertFalse(d.start.isEnabled())
            d.confirm.setChecked(True)
            self.assertTrue(d.start.isEnabled())
            return 1
        with patch.object(ChipDialog, "exec_", new=approve), \
             patch.object(self.window.image_frame_manager, "get_screenshot", side_effect=seek):
            self.p.apply.click()
            self.wait()
        self.assertEqual(self.p.axes.corner(), "bottom right")
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (0, 10))
        self.assertTrue(self.p.log.images)
        self.send("Which way will the zigzag start?")
        self.assertIn("left first, step up", self.p.log.toPlainText())
        self.send("Start a scan from there")
        self.send("10 steps")
        self.send("photos only")
        self.assertEqual(self.p.scan_chat.draft.step_x, -10)
        self.assertEqual(self.p.scan_chat.draft.step_y, 10)
        self.send("smart framing off, X limit 200, Y limit 100")
        self.assertFalse(self.p.scan_chat.draft.framing)
        frames = []
        def camera(*args):
            x, y = self.mc.get_x(), self.mc.get_y()
            frames.append((x, y))
            return field(100) if y < 0 else field(20 if y > 0 else 0, -20 if x == 0 else 0)
        with patch.object(ChipDialog, "exec_", new=approve), \
             patch.object(self.window.image_frame_manager, "get_screenshot", side_effect=camera):
            self.p.apply.click()
            self.wait()
        self.assertEqual(frames[1:], [(0, 10), (0, 0), (0, -10), (10, 0), (10, 10)])
        self.assertFalse(self.p.axes.corner())
        self.assertTrue(self.scan.scan_counts["smart"])
        self.assertEqual(len(list(self.root.rglob("s*_x*_y*_z*.png"))), 5)
        self.assertEqual(len(list(self.root.rglob("meta*/outline.png"))), 1)
