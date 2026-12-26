import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np

from flake_searcher import framing
from flake_searcher.autoscan_tab import ScanWorker
from flake_searcher.chip_scan import ChipPlan, FramedRoute, UncertainView
from flake_searcher.stage_map import Axes, CornerSearch, edge_distance
from flake_searcher.quick_scan import QuickScan
from flake_searcher.scan_edits import local_edit
from flake_searcher.motion_controller import MotionController, StageCommunicationError
from test_motion_controller import FakeSerial, speed_ack
from test_scan_sequences import FakeStage, EmptyPipeline

CHIP = (142, 85, 70)


def surface():
    noise = np.random.default_rng(86).integers(-27, 28, (1200, 1900, 1))
    field = np.uint8(noise + CHIP)
    field[:200] = 12
    field[:, :250] = 12
    return field


class Navigation(unittest.TestCase):
    def test_interior_to_top_left_with_partial_backlash(self):
        sheet = surface()
        search = CornerSearch(ChipPlan(CHIP), Axes("right", "up"), "top left")
        x, y = 491, 369
        for i in range(30):
            frame = sheet[y:y+360, x:x+480].copy()
            frame[120:122, 120:230] = (255, 0, 0)
            move = search.observe(frame)
            if not move:
                break
            axis, n = move
            self.assertLessEqual(abs(n), 6000)
            if axis == "Y":
                self.assertGreater(n, 0)
                y -= round(n * (.035 if i == 0 else .055))
            else:
                self.assertLess(n, 0)
                self.assertGreaterEqual(edge_distance(search.plan.mask(frame), "up"), .08)
                x += round(n * .066)
        self.assertIsNone(move)
        self.assertGreaterEqual(edge_distance(search.plan.mask(frame), "left"), .08)
        self.assertGreaterEqual(edge_distance(search.plan.mask(frame), "up"), .08)
        self.assertTrue(all(1000 < n <= 10000 for n in search.used.values()))

    def test_low_contrast_texture_with_static_overlay(self):
        import cv2
        cells = np.random.default_rng(3).integers(84, 97, (200, 260), dtype=np.uint8)
        sheet = cv2.resize(cells, (1040, 800))
        def frame(y):
            rgb = np.repeat(sheet[y:y+600, :900, None], 3, axis=2)
            cv2.rectangle(rgb, (340, 210), (520, 400), (255, 0, 0), 2)
            return rgb

        before, after = frame(100), frame(0)
        self.assertIsNone(framing.displacement(framing.sample(before), framing.sample(after)))
        self.assertAlmostEqual(framing.progress(before, after, "Y", 1), 100/600, places=3)
        for end, axis, direction in ((before, "Y", 1), (after, "Y", -1), (after, "X", 1),
                                     (after[:-2], "Y", 1), (np.full_like(before, 91), "Y", 1)):
            with self.assertRaises(ValueError):
                framing.progress(before, end, axis, direction)

    def test_definite_wrong_motion_never_gets_another_estimate(self):
        frame = surface()[:200, :200]
        with patch.object(framing, "displacement", return_value=(0, -.12)), \
                patch.object(framing.field_registration, "features") as features:
            with self.assertRaisesRegex(ValueError, "reversed"):
                framing.progress(frame, frame, "Y", 1)
            features.assert_not_called()

    def test_long_search_still_checks_each_increment_and_stops_at_signed_limit(self):
        axes = Axes("up", "left")
        with self.assertRaises(ValueError):
            CornerSearch(ChipPlan(CHIP), axes, "top left", limits=(2**31, 100))
        search = CornerSearch(ChipPlan(CHIP), axes, "top left", increments=(1000, 1000), limits=(99987, 100000))
        view = np.full((120, 160, 3), CHIP, np.uint8)
        with patch.object(framing, "progress", return_value=.11) as measured:
            for i in range(100):
                view[1, 1] = i
                self.assertEqual(search.observe(view), ("X", 1000 if i < 99 else 987))
            view[1, 1] = 100
            with self.assertRaisesRegex(ValueError, "limit reached"):
                search.observe(view)
            self.assertEqual(measured.call_count, 100)
        self.assertEqual(search.used, {"X": 99987, "Y": 0})

    def test_corner_stall_and_wrong_direction_stop(self):
        sheet = surface()
        for y in (400, 440):
            search = CornerSearch(ChipPlan(CHIP), Axes("right", "up"), "top left",
                                  limits=(800, 320))
            self.assertEqual(search.observe(sheet[400:760, 400:880]), ("Y", 320))
            after = sheet[y:y+360, 400:880].copy()
            after[4, 6] = 0
            with self.assertRaisesRegex(ValueError, "reversed|landmarks|No clear image motion"):
                search.observe(after)

    def test_sloping_top_does_not_masquerade_as_a_side(self):
        y, x = np.mgrid[:100, :160]
        for drop, ripple in ((26, 0), (36, 2)):
            top = 48 + drop*(.5-x/159) + ripple*np.sin(x/8)
            frame = np.where((y >= top)[:, :, None], CHIP, 12).astype(np.uint8)
            plan = ChipPlan(CHIP)
            self.assertIsNone(edge_distance(plan.mask(frame), "left"))
            for vertical in ("top", "bottom"):
                for side in ("left", "right"):
                    with self.subTest(drop=drop, vertical=vertical, side=side):
                        view = frame if vertical == "top" else frame[::-1]
                        if side == "right":
                            view = view[:, ::-1]
                        # Rotated motor mapping, with only one step of clearance.
                        axes = Axes("down", "left")
                        search = CornerSearch(plan, axes, vertical+" "+side, limits=(9000, 1))
                        self.assertEqual(search.observe(view), ("Y", 1 if side == "left" else -1))
                        self.assertEqual(search.used, {"X": 0, "Y": 1})
            # A single-edge request has no confirmed top to exclude.
            with self.assertRaisesRegex(ValueError, "Unclear"):
                CornerSearch(plan, Axes("right", "up"), "left").observe(frame)
            # A visible second edge still completes the search immediately.
            frame[:, :32] = 12
            search = CornerSearch(plan, Axes("right", "up"), "top left")
            self.assertIsNone(search.observe(frame))
            self.assertEqual(search.used, {"X": 0, "Y": 0})

    def test_uncertain_strip_and_irregular_outline_still_stop(self):
        y, x = np.mgrid[:100, :160]
        tilted = y >= 48 + 36*(.5-x/159)
        for mask in (tilted & ~((x < 9) & (y > 83)),  # broken contact
                     y >= 61 + 36*(.5-x/159),        # insufficient clear strip
                     y >= np.where(x < 65, 64, 35),  # abrupt notch
                     y >= 48 + 52*(.5-x/159)):       # first edge ambiguous
            view = np.where(mask[:, :, None], CHIP, 12).astype(np.uint8)
            search = CornerSearch(ChipPlan(CHIP), Axes("right", "up"), "top left")
            with self.assertRaisesRegex(ValueError, "Unclear"):
                search.observe(view)
            self.assertEqual(search.used, {"X": 0, "Y": 0})

    def test_boundary_default_and_operator_limits(self):
        search = CornerSearch(ChipPlan(CHIP), Axes("right", "up"), "top left",
                              limits=(2**31 - 1, 7475))
        self.assertEqual(search.increments, {"X": 6000, "Y": 6000})
        view = np.full((120, 160, 3), CHIP, np.uint8)
        with patch.object(framing, "progress", side_effect=(.03, .18, .01425)):
            for i, amount in enumerate((1000, 6000, 475)):
                view[0, 0] = i
                self.assertEqual(search.observe(view), ("Y", amount))
            view[0, 0] = 4
            with self.assertRaisesRegex(ValueError, "limit reached"):
                search.observe(view)
        self.assertEqual(search.used, {"X": 0, "Y": 7475})

    def test_search_delayed_frame_requires_two_fresh_confirmations(self):
        from unittest.mock import Mock
        sheet = surface()
        first = sheet[410:770, 400:880].copy()
        for change in ("settled", "identical", "disagrees", "reverse", "cancel"):
            worker = Mock()
            search = CornerSearch(ChipPlan(CHIP), Axes("right", "up"), "top left")
            self.assertEqual(search.observe(first), ("Y", 1000))
            after = sheet[350:710, 400:880].copy()
            repeat = after.copy()
            repeat[0, 0] = 0
            if change == "disagrees":
                repeat = sheet[339:699, 400:880].copy()
            if change == "identical":
                repeat = after.copy()
            worker.read_frame.side_effect = (after, repeat)
            if change == "cancel":
                worker.guard.side_effect = InterruptedError()
            if change == "settled":
                self.assertEqual(search.observe(first, worker)[0], "Y")
                self.assertEqual(worker.read_frame.call_count, 2)
            else:
                if change == "reverse":
                    with self.assertRaisesRegex(ValueError, "reversed"):
                        search.observe(sheet[470:830, 400:880], worker)
                    worker.read_frame.assert_not_called()
                elif change == "cancel":
                    with self.assertRaises(InterruptedError):
                        search.observe(first, worker)
                    worker.read_frame.assert_not_called()
                else:
                    with self.assertRaisesRegex(ValueError, "disagree|Identical"):
                        search.observe(first, worker)
                self.assertEqual(search.used, {"X": 0, "Y": 1000})
            worker.move.assert_not_called()

    def test_periodic_field_and_static_markup_cannot_establish_motion(self):
        import cv2
        tile = np.random.default_rng(4).integers(80, 144, (48, 48, 3), dtype=np.uint8)
        frame = np.tile(tile, (8, 10, 1))
        shifted = np.roll(frame, 48, axis=0)
        for rgb in (frame, shifted):
            cv2.rectangle(rgb, (75, 130), (380, 320), (255, 0, 0), 3)
        shifted[0, 0] = 75
        with self.assertRaises(ValueError):
            framing.progress(frame, shifted, "Y", 1)
        self.assertEqual(framing.field_registration.landmark_mask(frame)[130, 90], 0)

    def test_framing_backlash_and_fractional_last_increment(self):
        sheet = surface()
        for vertical in (True, False):
            with self.subTest(vertical=vertical):
                plan = ChipPlan(CHIP, dx=100, dy=-100, width=1200, height=1200,
                                vertical=vertical, overlap=15)
                route = FramedRoute(plan)
                x = y = 300
                for i in range(15):
                    moves = route.observe(sheet[y:y+360, x:x+480])
                    if route.keep and i:
                        break
                    axis, n = moves[0]
                    self.assertEqual(axis, "Y" if vertical else "X")
                    self.assertLessEqual(abs(n), 100)
                    distance = round(abs(n)*(.28 if not i else .59))
                    if vertical:
                        y += distance
                    else:
                        x += distance
                self.assertGreater(i, 3)
                self.assertTrue(route.keep)
                self.assertAlmostEqual((y-300)/360 if vertical else (x-300)/480, .85, delta=.012)

    def test_multiple_chips_cross_gap_and_stop_at_full_base(self):
        sheet = surface()
        sheet[:, 600:703] = 5
        sheet[:, 1150:] = 5
        plan = ChipPlan(CHIP, dx=100, width=1100, height=0, overlap=15)
        route = FramedRoute(plan)
        x = 280
        for _ in range(16):
            moves = route.observe(sheet[350:710, x:x+480])
            if not moves:
                break
            x += moves[0][1]
        self.assertGreaterEqual(x, 1150)
        self.assertTrue(route.blank)
        self.assertEqual(route.reason, "Boundary found.")

    def test_worker_saves_only_sampled_fields(self):
        stage, sheet = FakeStage(), surface()
        class Camera:
            def get_screenshot(self):
                x = 280 + stage.x
                return sheet[350:710, x:x+480]
        with tempfile.TemporaryDirectory() as folder, patch("flake_searcher.autoscan_tab.time.sleep"):
            job = ScanWorker(stage, Camera(), EmptyPipeline(), "x", 11, 100, .1, 1, -10, .1,
                             True, folder, 5, 100, 1, True, object())
            job.route = FramedRoute(ChipPlan(CHIP, dx=100, width=1000, height=0, overlap=15))
            job.run()
            self.assertEqual(stage.x, 1000)
            self.assertEqual(len(list(Path(folder).glob("*.png"))), 4)
            self.assertGreater(job.route.checks, 10)
            self.assertIn("limit", job.reason)

    def test_no_motion_after_low_confidence_or_stall(self):
        frame = np.full((160, 240, 3), CHIP, np.uint8)
        route = FramedRoute(ChipPlan(CHIP, overlap=15))
        route.observe(frame)
        with self.assertRaises(UncertainView):
            route.observe(frame)

    def test_settings(self):
        plan = QuickScan()
        self.assertEqual((plan.smart, plan.framing, plan.overlap, plan.boundary, plan.vertical),
                         (True, True, 15, "base", False))
        self.assertEqual(local_edit(plan, "10% overlap").overlap, 10)
        self.assertFalse(local_edit(plan, "smart framing off").framing)
        self.assertEqual(local_edit(plan, "one chip").boundary, "edge")
        self.assertFalse(plan.edit("regular scan").save_all)

    def test_corner_truncated_speed_after_completed_chunks(self):
        from flake_searcher.stage_plans import Travel
        speed = speed_ack(195).replace(b"\n", b"\r\n")
        self.assertEqual(len(speed), 39)
        serial = FakeSerial([speed] + [b"Y moved 50 steps.\r\n"]*9 + [speed[:-1]])
        controller = MotionController("FAKE", serial_factory=lambda *a, **kw: serial, boot_wait_ms=0)
        search = CornerSearch(ChipPlan(CHIP), Axes("right", "up"), "top left")
        self.assertEqual(search.limits, {"X": 1000000, "Y": 1000000})
        job = Travel(controller, (), .4, search=search)
        self.assertTrue(job.arm())
        # End the first camera increment at 450, then truncate the next speed reply.
        frames = [("Y", 450), ("Y", 550)]
        def clock():
            return 3 if not serial.responses and not serial.tail else 0

        with patch.object(search, "observe", side_effect=frames), patch.object(job, "read_frame"), \
                patch("flake_searcher.motion_controller.time.monotonic", side_effect=clock):
            job.run()
        self.assertEqual(serial.writes, ["S 195"] + ["Y 50"]*9 + ["S 195"])
        self.assertEqual(job.executed, [("Y", 50)]*9)
        self.assertIn("450 steps acknowledged", job.result)
        self.assertIn("final newline", job.result)
        self.assertIn("38 bytes", controller.last_failure)
        self.assertFalse(job.ok)
        self.assertFalse(controller.is_position_valid())
        self.assertFalse(serial.is_open)

    def test_serial_byte_loss_prevents_next_command_at_either_rate(self):
        normal = speed_ack(1562).replace(b"\n", b"\r\n")
        for rate in ("2000000", "250000"):
            with patch.dict(os.environ, FLAKE_STAGE_BAUD=rate):
                # A representative deletion. The actual missing byte is unknown.
                serial = FakeSerial([normal]*22 + [normal[:7] + normal[8:]])
                def factory(*args, **kwargs):
                    self.assertEqual(kwargs["baudrate"], int(rate))
                    return serial
                controller = MotionController("FAKE", serial_factory=factory, boot_wait_ms=0)
                for _ in range(22):
                    controller.set_speed(.05)
                with self.assertRaisesRegex(StageCommunicationError, "39 bytes"):
                    controller.move_y(10, speed=.05)
                self.assertEqual(serial.writes, ["S 1562"]*23)
                self.assertFalse(controller.is_position_valid())
                self.assertFalse(serial.is_open)
