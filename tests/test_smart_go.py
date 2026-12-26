"""Smart Go image measurements and the supervised Qt path. No hardware."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np
from PyQt5.QtCore import QSize
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from flake_searcher.agent_actions import ScanPlan
from flake_searcher.field_registration import Shift, measure
from flake_searcher.main_window import MainWindow
from flake_searcher.return_map import Field, calibration, correction, nearby_pairs
from flake_searcher.stage_map import Axes
from flake_searcher.travel_controls import PlanDialog
from test_motion_controller import controller_with, DynamicSerial


def field(seed=13):
    rng = np.random.default_rng(seed)
    img = np.full((240, 320, 3), (200, 115, 91), np.uint8)
    for _ in range(100):
        x, y = rng.integers((0, 0), (320, 240))
        cv2.fillConvexPoly(img, np.int32((x, y) + rng.integers(-12, 12, (3, 2))),
                           tuple(map(int, rng.integers(40, 220, 3))))
    return cv2.GaussianBlur(img, (3, 3), .8)


def frame(base, dx, dy, seed):
    rgb = cv2.warpAffine(base, np.float32([[1, 0, dx], [0, 1, dy]]),
                         (320, 240), borderValue=(200, 115, 91))
    noise = np.random.default_rng(seed).integers(-1, 2, rgb.shape)
    rgb = np.clip(rgb + noise, 0, 255).astype(np.uint8)
    cv2.rectangle(rgb, (110, 80), (205, 150), (255, 0, 0), 2)
    return rgb


class RegistrationTests(unittest.TestCase):
    def test_offsets_against_original_and_fixed_marker(self):
        img = field()
        for x, y in ((0, 0), (.75, 1.25), (-8, -15), (68, 5)):
            shift = measure(frame(img, 0, 0, 0), frame(img, x, y, 1), frame(img, x, y, 2))
            np.testing.assert_allclose(shift.vector(), (x, y), atol=.2)

    def test_reject_ambiguous_or_unsettled(self):
        img = field()
        live = frame(img, 0, 0, 1)
        blank = np.zeros_like(img)
        for a, b, c in [(img, live, live), (img, live, live[:80]),
                        (blank, blank+1, blank+2), (img, field(7), field(6)),
                        (img, live, frame(img, 10, 0, 3)),
                        (img, cv2.flip(live, 1), cv2.flip(frame(img, 1, 1, 3), 1))]:
            with self.assertRaises(ValueError):
                measure(a, b, c)

    def test_swapped_signed_axes_cross_coupling_and_bad_mapping(self):
        with TemporaryDirectory() as folder:
            fields = []
            for i, (x, y) in enumerate(((0, 0), (100, 0), (100, 100), (0, 100))):
                path = Path(folder) / f"{i}.png"
                rgb = frame(field(), .02*x+.25*y, -.3*x+.01*y, i)
                data = cv2.imencode(".png", rgb[:, :, ::-1])[1]
                path.write_bytes(data.tobytes())
                fields.append(Field.saved(path, data, (0, 0, 320, 240), (x, y, 0)))
            pairs = nearby_pairs(fields, fields[0])
            axes = Axes("down", "left")
            matrix = calibration(pairs, axes, rgb.shape)
            np.testing.assert_allclose(matrix, [[.02, .25], [-.3, .01]], atol=.002)
            shift = Shift(-8, -15, 40)
            steps = correction(matrix, shift, rgb.shape, 20000)
            self.assertLess(np.linalg.norm(matrix @ steps + shift.vector()), 4)
            with self.assertRaises(ValueError):
                calibration(pairs, Axes("up", "left"), rgb.shape)
            with self.assertRaises(ValueError):
                calibration(pairs, None, rgb.shape)
            with self.assertRaises(ValueError):
                calibration([pairs[0], []], axes, rgb.shape)
            path.write_bytes(b"x" * len(data))
            with self.assertRaises(ValueError):
                fields[-1].load()

    def test_refinements_require_improvement_and_share_budget(self):
        from flake_searcher.smart_go import Check
        a = Check(1, None, 20000).next_check((70, -40), 20)
        self.assertEqual(a.remaining, 90)
        self.assertFalse(a.can_refine(19.6))
        self.assertFalse(a.can_refine(21))
        self.assertTrue(a.can_refine(5))
        with self.assertRaises(ValueError):
            a.next_check((46, 45), 5)
        b = a.next_check((-5, 10), 5).next_check((3, 1), 3)
        self.assertFalse(b.can_refine(2))
        with self.assertRaises(ValueError):
            b.next_check((1, 0), 2)

    def test_no_unbounded_motion(self):
        shape = (600, 800, 3)
        self.assertIsNone(correction(np.eye(2), Shift(.2, -.3, 50), shape, 500))
        for px, factor, remaining in [(60, 1, 500), (10, .01, 500), (10, .1, 3), (2, 10, 500)]:
            with self.assertRaises(ValueError):
                correction(np.eye(2)*factor, Shift(px, 0, 50), shape, remaining)


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.w = MainWindow()
        self.p = self.w.agent
        self.scan = self.w.autoscan_tab
        self.mc = controller_with(DynamicSerial())
        self.w.manual_tab.motion_controller = self.mc
        self.w.tab_widget.setCurrentWidget(self.p)
        self.w.show()
        self.w.resize_capture_frame(QSize(350, 270))
        self.app.processEvents()
        self.p.axes.mapping = Axes("right", "up")
        self.p.axes.binding = self.mc.connection_id
        self.base = field()
        self.serial = self.dx = self.dy = 0

        def grab(*args):
            self.serial += 1
            return frame(self.base, -.4*self.mc.get_x()+self.dx, .4*self.mc.get_y()+self.dy, self.serial)

        for stub in (patch.object(self.w.image_frame_manager, "get_screenshot", side_effect=grab),
                     patch("flake_searcher.autoscan_tab.SETTLE_S", .005),
                     patch.object(self.w.A_Eye_Tab.pipeline, "test",
                                  return_value=(None, None, dict(filtered=40, regions=2)))):
            stub.start()
            self.addCleanup(stub.stop)
        self.p.entry.setText("graphene gate 5x")
        self.p.send()
        self.p.accept()
        plan = ScanPlan(self.p, self.scan)
        for i in (1, 4):
            plan.fields[i][1].setValue(100)
        plan.destination = folder.name
        plan.run_scan()
        self.wait()
        self.assertEqual(len(self.scan.candidate_fields), 4)
        self.assertEqual(self.xy(), (0, 100))
        self.dx, self.dy = -8, -12

    def xy(self):
        return self.mc.get_x(), self.mc.get_y()

    def wait(self):
        for _ in range(1200):
            if not (self.p.travel.active or self.scan.worker or self.p.travel.smart.ticket):
                return
            QTest.qWait(10)
        self.fail("Timed out")

    def tearDown(self):
        self.p.travel.stop()
        self.wait()
        self.w.close()
        self.app.processEvents()

    def ask(self, number):
        self.p.entry.setText(f"Smart Go to flake {number}")
        self.p.send()
        self.assertEqual(self.p.pending[0], "smart_visit", self.p.log.toPlainText())

    def approve(self):
        def approve_dialog(plan):
            self.assertFalse(plan.run.isEnabled())
            plan.approval.setChecked(True)
            return True
        with patch.object(PlanDialog, "exec_", approve_dialog):
            self.p.apply.click()

    def test_return_measure_refine_each_review_and_verify(self):
        self.ask(2)
        self.approve()
        self.wait()
        self.assertEqual(self.xy(), (0, 0))
        self.assertTrue(self.p.pending, self.p.log.toPlainText())
        self.assertEqual(self.p.pending[0], "smart_adjust")
        self.assertEqual(self.p.pending[3][2], (-16, 24))
        self.approve()
        self.wait()
        self.assertEqual(self.xy(), (-16, 24))
        self.assertEqual(self.p.pending[0], "smart_adjust")
        self.assertEqual(self.p.pending[3][0].remaining, 160)
        self.approve()
        self.wait()
        self.assertLessEqual(np.linalg.norm(np.array(self.xy()) * [-.4, .4] + [-8, -12]), 1)
        self.assertIsNone(self.p.pending)
        self.assertIn("Within 1 image pixel", self.p.log.toPlainText())

    def test_unresponsive_stage_never_authorizes_a_followup(self):
        self.ask(2)
        self.approve()
        self.wait()
        self.assertEqual(self.p.pending[0], "smart_adjust")
        self.approve()
        self.wait()
        self.assertEqual(self.p.pending[0], "smart_adjust")
        self.approve()
        x, y = self.p.travel.smart.ticket[-1][1]
        # Compensate for the mock controller's changes only after actual dispatch.
        original = self.p.travel.start
        def stalled(*args, **kwargs):
            result = original(*args, **kwargs)
            self.dx += x * .4
            self.dy -= y * .4
            return result
        with patch.object(self.p.travel, "start", side_effect=stalled):
            self.wait()
        self.assertIsNone(self.p.pending)
        self.assertIn("No reliable improvement", self.p.log.toPlainText())

    def test_matching_counts_stop_or_stale_review(self):
        self.ask(7)
        self.approve()
        self.assertTrue(self.p.stop.isEnabled())
        self.p.stop.click()
        self.assertFalse(self.p.travel.smart.ticket)
        self.ask(7)
        self.approve()
        self.wait()
        self.assertEqual(self.p.pending[0], "smart_adjust")
        self.mc.connect_device()
        self.approve()
        self.wait()
        self.assertEqual(self.xy(), (0, 0))
        self.assertFalse(self.p.travel.active)

    def test_change_after_review_cancels_correction(self):
        self.ask(8)
        self.approve()
        self.wait()
        self.assertEqual(self.p.pending[0], "smart_adjust")
        self.approve()
        self.dx = 5
        self.wait()
        self.assertEqual(self.xy(), (0, 100))
        self.assertIn("Adjustment cancelled", self.p.log.toPlainText())
