"""Synthetic frames and an acknowledging serial double only."""
import json
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import cv2
import numpy as np
from PyQt5.QtWidgets import QApplication

from flake_searcher.agent import parse_reply, local_motion
from flake_searcher.agent_port import verified_controller, XYZ_BANNER, BANNER
from flake_searcher.motion_controller import StageCapabilities
from flake_searcher.stage_plans import (N_SHAPE, Sweep, Travel, focus_score,
                                         line_steps, reverse_steps, trace)
from flake_searcher.travel_controls import PlanDialog
from test_motion_controller import controller_with, DynamicSerial


def texture(blur):
    pattern = ((np.indices((96, 96)) // 8).sum(axis=0) % 2 * 120 + 60).astype(np.uint8)
    if blur:
        pattern = cv2.GaussianBlur(pattern, (13, 13), blur)
    return np.repeat(pattern[:, :, None], 3, axis=2)


class TravelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.device = DynamicSerial()
        self.mc = controller_with(self.device, StageCapabilities(frozenset("XYZ")))

    def test_arbitrary_path_round_trip(self):
        points = [[0, 0], [-11, 3], [19, 7], [6, -20]]
        reply = parse_reply(json.dumps(dict(reply="ok", action="path", points=points)))
        self.assertEqual(reply.points, local_motion("path 0,0 -11,3 19,7 6,-20").points)
        moves = line_steps(reply.points)
        self.assertEqual(trace(moves)[-1], (6, -20))
        self.assertEqual(trace(moves + reverse_steps(moves))[-1], (0, 0))
        self.assertIsNone(local_motion("don't move up"))
        self.assertEqual(local_motion("slow down a bit").action, "slower")
        self.assertEqual(local_motion("please keep moving").action, "continue")
        self.assertEqual(local_motion("draw an N shape").points, N_SHAPE)

    def test_invalid_or_unrelated_coordinates(self):
        for points in ([], [[2, 0], [3, 0]], [[0, 0], [True, 5]], [[0, 0], [-1001, 0]],
                       [[0, 0], [0, 0]], [[0, 0], ["1", 1]], [[0, 0]]*129):
            with self.assertRaises(ValueError):
                parse_reply(json.dumps(dict(reply="ok", action="path", points=points)))
        with self.assertRaises(ValueError):
            line_steps([[0, 0], [1000, 1000], [-1000, -1000]])
        with self.assertRaises(ValueError):
            parse_reply(json.dumps(dict(reply="ok", action="left", points=N_SHAPE)))

    def test_approval_resets_when_resized_and_disconnected(self):
        for connected in (True, False):
            plan = PlanDialog(None, points=N_SHAPE, connected=connected)
            plan.show()
            self.app.processEvents()
            for height in (plan.height(), 310):
                plan.resize(plan.width(), height)
                self.app.processEvents()
                self.assertGreaterEqual(plan.canvas.height(), 200)
                self.assertLess(plan.canvas.geometry().bottom(), plan.legend.y())
                self.assertLess(plan.scroll.geometry().bottom(), plan.approval.y())
            self.assertGreater(plan.scroll.verticalScrollBar().maximum(), 0)
            self.assertFalse(plan.run.isEnabled())
            plan.approval.setChecked(True)
            self.assertEqual(plan.run.isEnabled(), connected)
            plan.scale.setValue(50)
            self.assertFalse(plan.run.isEnabled())
            self.assertEqual(trace(plan.moves)[-1], (50, 50))
            self.assertFalse(plan.canvas.pixmap().isNull())
            plan.reject()

    def test_timeout_and_heartbeat_each_prevent_writes(self):
        for field in ("deadline", "heartbeat"):
            job = Travel(self.mc, (("X", 10),), .02, continuous=True)
            self.assertTrue(job.arm())
            setattr(job, field, 0)
            job.pulse()
            job.run()
            self.assertIn("timeout", job.result)
            self.assertEqual(self.device.writes, [])

    def test_slowing_continuation_keeps_step_budget_and_deadline(self):
        job = Travel(self.mc, (("X", 10), ("X", 5)), .02, continuous=True)
        self.assertTrue(job.arm())
        deadline = job.deadline
        job.slow_down()
        self.assertAlmostEqual(job.speed, .016)
        self.assertEqual(deadline, job.deadline)
        job.run()
        self.assertEqual(self.mc.get_x(), 15)

    def test_stop_between_speed_and_move(self):
        job = Travel(self.mc, (("X", 10),), .02)
        self.assertTrue(job.arm())
        read = self.device.readline

        def stop():
            job.stop()
            return read()

        self.device.readline = stop
        job.run()
        self.assertEqual(len(self.device.writes), 1)
        self.assertTrue(self.device.writes[0].startswith("S "))
        self.assertFalse(job.executed)
        self.assertTrue(self.mc.is_position_valid())

    def test_only_matching_xyz_greeting_enables_z(self):
        for banner, supported in [(BANNER, False), (XYZ_BANNER, True)]:
            self.device.read_until = lambda *a, **kw: banner + b"\n"
            mc = verified_controller("mock", lambda *a, **kw: self.device)
            self.assertEqual(mc.supports_axis("Z"), supported)
            job = Travel(mc, (), .01, sweep=Sweep(1, 2))
            self.assertEqual(job.arm(), supported)
            if supported:
                job.stop()
                job.run()
            self.assertEqual(self.device.writes, [])

    def test_flat_field_no_motion(self):
        self.assertGreater(focus_score(texture(0)), focus_score(texture(2)))
        job = self.sweep(lambda z: np.zeros((100, 100, 3), np.uint8))
        self.assertFalse(job.ok)
        self.assertFalse(self.device.writes)

    def test_repeated_jog_never_reconfigures_port_while_reply_pending(self):
        class Port(DynamicSerial):
            changes = 0
            @property
            def timeout(self):
                return self._timeout
            @timeout.setter
            def timeout(self, value):
                if getattr(self, "_responses", None):
                    raise OSError("port reconfigured with a reply in flight")
                self.changes += 1
                self._timeout = value
        device = Port()
        mc = controller_with(device)
        previous = device.changes
        job = Travel(mc, (("X", 10),) * 100, .1)
        self.assertTrue(job.arm())
        job.start()
        while not job.wait(50):
            job.pulse()
        self.assertTrue(job.ok, job.result)
        self.assertEqual(mc.get_x(), 1000)
        self.assertEqual(device.changes - previous, 1)
        self.assertEqual(device.writes, ["S 781", "X 10"] * 100)

    def test_partial_reply_preserves_only_confirmed_steps_and_no_retry(self):
        from test_motion_controller import FakeSerial, speed_ack
        for phase, replies in [("speed", [b""]), ("Y move", [speed_ack(781), b"bad private data\n"]),
                               ("Y move", [speed_ack(781), b"Y moved -10 steps."])]:
            device = FakeSerial([speed_ack(781), b"Y moved -10 steps.\n"] * 2 + replies)
            mc = controller_with(device)
            job = Travel(mc, (("Y", -10),) * 25, .1)
            self.assertTrue(job.arm())
            job.run()
            self.assertFalse(job.ok)
            self.assertFalse(mc.is_position_valid())
            self.assertFalse(device.is_open)
            self.assertEqual(mc.get_y(), -20)
            self.assertEqual(len(device.writes), 4 + len(replies))
            self.assertEqual(job.communication_failure["phase"], phase)
            self.assertIn("20 steps acknowledged", job.result)
            self.assertIn("next move was not sent" if phase == "speed" else "last move may have occurred",
                          job.result)
            self.assertNotIn("private", job.result)

    def sweep(self, source):
        job = Travel(self.mc, (), .01, sweep=Sweep(1, 2))
        self.assertTrue(job.arm())

        def capture():
            job.frame = source(self.mc.get_z())
            job.ready.set()

        job.capture.connect(capture)
        with patch.object(job.halt, "wait", return_value=False):
            job.run()
        return job

    def test_best_plane(self):
        job = self.sweep(lambda z: texture(abs(z-1)))
        self.assertTrue(job.ok, job.result)
        self.assertEqual(self.mc.get_z(), 1)

    def test_edge_peak_and_no_peak_return_to_start(self):
        for source in (lambda z: texture(abs(z-2)), lambda z: texture(0)):
            job = self.sweep(source)
            self.assertTrue(job.ok, job.result)
            self.assertIn("Returned", job.result)
            self.assertEqual(self.mc.get_z(), 0)
