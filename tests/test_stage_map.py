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

from flake_searcher.chip_scan import ChipPlan, EnhancedRoute
from flake_searcher.chip_dialog import ChipDialog
from flake_searcher.main_window import MainWindow
from flake_searcher.stage_map import (Axes, CORNERS, CornerSearch, DIRECTIONS, device_key,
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
    def test_all_four_corners_under_all_eight_orientations(self):
        for x, y in product(DIRECTIONS, repeat=2):
            if (x in ("left", "right")) == (y in ("left", "right")):
                with self.assertRaises(ValueError):
                    Axes(x, y)
                continue
            axes = Axes(x, y)
            for corner in CORNERS:
                with self.subTest(mapping=axes, corner=corner):
                    route = CornerSearch(ChipPlan(CHIP), axes, corner)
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

    def test_bad_feed_outside_chip_and_limit(self):
        seek = CornerSearch(ChipPlan(CHIP), Axes("right", "up"), "bottom left")
        self.assertEqual(seek.observe(field()), ("Y", -5))
        with self.assertRaisesRegex(ValueError, "Identical"):
            seek.observe(field())
        with self.assertRaisesRegex(ValueError, "lost"):
            seek.observe(field(100))
        seek.visits["Y"] = 20
        with self.assertRaisesRegex(ValueError, "limit"):
            seek.observe(field()+1)

    def test_tilt_is_bounded_and_replayed_on_reverse_rows(self):
        for dy in (-10, 10):
            sign = 1 if dy < 0 else -1
            route = EnhancedRoute(ChipPlan(CHIP, dy=dy, width=100, height=20, enhanced=True))
            self.assertEqual(route.observe(field(y=20*sign)), (("X", 10),))
            self.assertEqual(route.observe(field(y=28*sign)), (("X", 10), ("Y", -sign)))
            self.assertEqual(route.observe(field(y=25*sign)), (("X", 10), ("Y", -sign)))
            self.assertEqual(route.observe(field(100)), (("X", -10), ("Y", dy+sign)))
            self.assertTrue(route.blank)
            self.assertEqual(route.observe(field()), (("X", -10), ("Y", sign)))
            self.assertFalse(route.blank)
            self.assertEqual(route.observe(field()), (("X", -10),))
            self.assertEqual(route.observe(field()), (("Y", dy),))
            self.assertEqual(route.observe(field()), (("X", 10),))
            self.assertEqual(route.observe(field()), (("X", 10),))
            self.assertEqual(route.offset, 0)
        missing = EnhancedRoute(ChipPlan(CHIP, enhanced=True))
        self.assertFalse(missing.observe(field()))
        self.assertIn("edge", missing.reason)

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

    def test_swapped_motor_corner_then_inward_smart_scan(self):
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
        self.send("photos only")
        self.assertEqual(self.p.scan_chat.draft.step_x, -10)
        self.assertEqual(self.p.scan_chat.draft.step_y, 10)
        self.send("enhanced smart scan")
        self.assertTrue(self.p.scan_chat.draft.enhanced)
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
        self.assertEqual(len(list(self.root.rglob("*.png"))), 5)
