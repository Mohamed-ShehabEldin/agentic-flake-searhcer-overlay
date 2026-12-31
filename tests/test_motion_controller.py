import threading
import time
import unittest
from collections import deque

import serial

from flake_searcher.motion_controller import (
    InvalidMotionCommandError,
    MotionBusyError,
    MotionController,
    MotionNotConnectedError,
    StageCapabilities,
    StageCommunicationError,
    UnsupportedAxisError,
)


class StageBaudTest(unittest.TestCase):
    def test_machine_setting_shared_across_launchers(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from pathlib import Path
        import os
        from flake_searcher.motion_controller import stage_baud
        with TemporaryDirectory() as tmp, patch("pathlib.Path.home", return_value=Path(tmp)), patch.dict(os.environ):
            os.environ.pop("FLAKE_STAGE_BAUD", None)
            self.assertEqual(stage_baud(), 2000000)
            path = Path(tmp) / "Agentic Flake Searcher" / "stage-baud.txt"
            path.parent.mkdir()
            path.write_bytes(b"250000\r\n")
            self.assertEqual(stage_baud(), 250000)
            path.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                stage_baud()
            os.environ["FLAKE_STAGE_BAUD"] = "2000000"
            self.assertEqual(stage_baud(), 2000000)


def speed_ack(delay=195):
    rps = 1_000_000 // (2 * delay * 6400)
    return f"Speed set: stepDelay={delay}us (~{rps} rev/s)\n".encode()


class FakeSerial:
    def __init__(self, responses=()):
        self.responses = deque(responses)
        self.writes = []
        self.tail = b''
        self.read_sizes = []
        self.timeout = None
        self.is_open = True

    def write(self, payload):
        self.writes.append(payload.decode().strip())
        return len(payload)

    def flush(self):
        pass

    def readline(self):
        if not self.responses:
            return b""
        response = self.responses.popleft()
        if isinstance(response, Exception):
            raise response
        return response

    @property
    def in_waiting(self):
        return len(self.tail)

    def read(self, size):
        self.read_sizes.append(size)
        data = self.tail or self.readline()
        self.tail = data[size:]
        return data[:size]

    def reset_input_buffer(self):
        pass

    def close(self):
        self.is_open = False


class DynamicSerial(FakeSerial):
    def __init__(self, delay=.005):
        super().__init__()
        self.delay = delay
        self._responses = deque()
        self._lock = threading.Lock()

    def write(self, payload):
        command = payload.decode().strip()
        with self._lock:
            self.writes.append(command)
            if command.startswith("S "):
                delay = int(command.split()[1])
                self._responses.append(speed_ack(delay))
            else:
                axis, steps = command.split()
                self._responses.append(f"{axis} moved {steps} steps.\n".encode())
        return len(payload)

    def readline(self):
        time.sleep(self.delay)
        with self._lock:
            return self._responses.popleft()


def controller_with(fake, capabilities=None):
    return MotionController(
        "FAKE",
        serial_factory=lambda *args, **kwargs: fake,
        boot_wait_ms=0,
        capabilities=capabilities,
    )


class MotionControllerTests(unittest.TestCase):
    def test_search_speed_is_scoped_to_one_contiguous_signed_increment(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        fake = DynamicSerial()
        mc = controller_with(fake)
        owner = SimpleNamespace(search_increment=object())
        self.assertTrue(mc.acquire_exclusive(owner))
        with patch("flake_searcher.motion_controller.time.monotonic", return_value=5) as clock:
            mc.move_y(50, .4, owner)
            mc.move_y(50, .4, owner)
            mc.move_y(50, .1, owner)
            mc.move_y(-50, .1, owner)
            mc.move_x(-50, .1, owner)
            owner.search_increment = object()
            mc.move_x(-50, .1, owner)
            clock.return_value = 6
            mc.move_x(-50, .1, owner)
            mc.release_exclusive(owner)
            self.assertTrue(mc.acquire_exclusive(owner))
            mc.move_x(-50, .1, owner)
        self.assertEqual(fake.writes, ["S 195", "Y 50", "Y 50", "S 781", "Y 50",
                                       "S 781", "Y -50"] + ["S 781", "X -50"] * 4)

    def test_search_reset_banner_before_next_chunk_closes_port(self):
        from types import SimpleNamespace
        from flake_searcher.agent_port import BANNER
        fake = DynamicSerial()
        mc = controller_with(fake)
        owner = SimpleNamespace(search_increment=object())
        self.assertTrue(mc.acquire_exclusive(owner))
        mc.move_y(50, .4, owner)
        fake.tail = BANNER + b"\r\n"
        with self.assertRaisesRegex(StageCommunicationError, "Unsolicited"):
            mc.move_y(50, .4, owner)
        self.assertEqual(fake.writes, ["S 195", "Y 50"])
        self.assertFalse(mc.is_position_valid())
        self.assertFalse(fake.is_open)

    def test_search_stop_between_chunks_prevents_dispatch(self):
        from types import SimpleNamespace
        fake = DynamicSerial()
        mc = controller_with(fake)
        owner = SimpleNamespace(search_increment=object(), motion_cancelled=lambda: False)
        self.assertTrue(mc.acquire_exclusive(owner))
        mc.move_y(50, .4, owner)
        owner.motion_cancelled = lambda: True
        with self.assertRaises(MotionBusyError):
            mc.move_y(50, .4, owner)
        self.assertEqual(fake.writes, ["S 195", "Y 50"])
        self.assertEqual(mc.get_y(), 50)

    def test_xyz_does_not_assume_speed_retention(self):
        from types import SimpleNamespace
        fake = DynamicSerial()
        mc = controller_with(fake, StageCapabilities(frozenset("XYZ")))
        owner = SimpleNamespace(search_increment=object())
        self.assertTrue(mc.acquire_exclusive(owner))
        mc.move_y(50, .4, owner)
        mc.move_y(50, .4, owner)
        self.assertEqual(fake.writes, ["S 195", "Y 50"] * 2)

    def test_search_missing_motion_ack_after_450_steps_no_retry(self):
        from types import SimpleNamespace
        fake = FakeSerial([speed_ack()] + [b"Y moved 50 steps.\n"] * 9 + [b"Y moved 50 step"])
        mc = controller_with(fake)
        owner = SimpleNamespace(search_increment=object())
        self.assertTrue(mc.acquire_exclusive(owner))
        for _ in range(9):
            mc.move_y(50, .4, owner)
        with self.assertRaisesRegex(StageCommunicationError, "may have moved"):
            mc.move_y(50, .4, owner)
        self.assertEqual(fake.writes, ["S 195"] + ["Y 50"] * 10)
        self.assertEqual(mc.get_y(), 450)
        self.assertFalse(mc.is_position_valid())
        self.assertFalse(fake.is_open)

    def test_identical_speed_text_without_lf_stops_before_motion_and_preserves_diagnosis(self):
        for ending in (b"", b"\r"):
            with self.subTest(ending=ending):
                fake = FakeSerial([speed_ack()[:-1] + ending, b""])
                mc = controller_with(fake)
                with self.assertRaises(StageCommunicationError) as fault:
                    mc.move_y(100, speed=.4)
                self.assertEqual(fault.exception.reason, "incomplete reply")
                self.assertEqual(fault.exception.phase, "speed")
                self.assertIn("missing newline", str(fault.exception))
                self.assertIn("Move not sent", str(fault.exception))
                first = mc.position_error
                with self.assertRaises(MotionNotConnectedError):
                    mc.move_y(100, speed=.4)
                self.assertEqual(mc.position_error, first)
                self.assertEqual(fake.writes, ["S 195"])
                self.assertFalse(fake.is_open)
                self.assertFalse(mc.is_position_valid())

    def test_read_exact_speed_and_move_acks_in_bulk_with_either_line_ending(self):
        for ending in (b"\n", b"\r\n"):
            fake = FakeSerial([speed_ack()[:-1] + ending, b"Y moved -100 steps." + ending])
            mc = controller_with(fake)
            self.assertEqual(mc.move_y(-100, speed=.4), -100)
            self.assertIn(len(speed_ack()), fake.read_sizes)
            self.assertFalse(fake.tail)
            self.assertEqual(fake.writes, ["S 195", "Y -100"])

    def test_speed_reply_cannot_have_extra_spaces_or_a_wrong_delay(self):
        for reply in (speed_ack()[:-1]+b" \n", speed_ack(196), b"\n"+speed_ack()):
            fake = FakeSerial([reply])
            mc = controller_with(fake)
            with self.assertRaises(StageCommunicationError):
                mc.move_y(100, speed=.4)
            self.assertEqual(fake.writes, ["S 195"])
            self.assertFalse(mc.is_position_valid())

    def test_missing_move_newline_does_not_retry_or_count_move(self):
        fake = FakeSerial([speed_ack(), b"Y moved 100 steps.\r", b""])
        mc = controller_with(fake)
        with self.assertRaises(StageCommunicationError) as fault:
            mc.move_y(100, speed=.4)
        self.assertEqual(fault.exception.phase, "Y move")
        self.assertIn("may have moved", str(fault.exception))
        self.assertFalse(mc.is_position_valid())
        self.assertEqual(mc.get_y(), 0)
        self.assertEqual(fake.writes, ["S 195", "Y 100"])

    def test_delayed_lf_consumed_without_sending_again(self):
        class DelayedLF(FakeSerial):
            polls = 0

            @property
            def in_waiting(self):
                self.polls += 1
                return 0 if self.polls <= 2 else super().in_waiting

        fake = DelayedLF([speed_ack()[:-1] + b"\r\n", b"X moved 1 steps.\n"])
        mc = controller_with(fake)
        self.assertEqual(mc.move_x(1, speed=.4), 1)
        self.assertEqual(fake.writes, ["S 195", "X 1"])
        self.assertEqual(fake.read_sizes, [len(speed_ack()), 1, len(b"X moved 1 steps.\n")])

    def test_lf_outside_deadline_cannot_authorize_move(self):
        from unittest.mock import patch

        fake = FakeSerial([speed_ack()[:-1] + b"\r\n"])
        mc = controller_with(fake)
        with patch("flake_searcher.motion_controller.time.monotonic", side_effect=[0, 3]):
            with self.assertRaisesRegex(StageCommunicationError, "missing newline"):
                mc.move_x(1, speed=.4)
        self.assertEqual(fake.writes, ["S 195"])
        self.assertFalse(mc.is_position_valid())

    def test_extra_reply_blocks_dispatch(self):
        fake = FakeSerial([speed_ack() + b"X moved 1 steps.\n"])
        mc = controller_with(fake)
        with self.assertRaisesRegex(StageCommunicationError, "extra data"):
            mc.move_x(1, speed=.4)
        self.assertEqual(fake.writes, ["S 195"])
        self.assertFalse(mc.is_connected())

    def test_correct_acknowledgement_changes_coordinate(self):
        fake = FakeSerial([speed_ack(), b"X moved 100 steps.\n"])
        controller = controller_with(fake)

        result = controller.move_x(100, speed=0.4)

        self.assertEqual(result, 100)
        self.assertEqual(controller.get_x(), 100)
        self.assertTrue(controller.is_position_valid())
        self.assertEqual(fake.writes, ["S 195", "X 100"])

    def test_incorrect_acknowledgement_invalidates_position(self):
        fake = FakeSerial([speed_ack(), b"Y moved 100 steps.\n"])
        controller = controller_with(fake)

        with self.assertRaises(StageCommunicationError):
            controller.move_x(100, speed=0.4)

        self.assertEqual(controller.get_x(), 0)
        self.assertFalse(controller.is_position_valid())
        self.assertFalse(controller.is_connected())

    def test_malformed_response_invalidates_position(self):
        fake = FakeSerial([speed_ack(), b"\xff\xfe\n"])
        controller = controller_with(fake)

        with self.assertRaises(StageCommunicationError):
            controller.move_x(100, speed=0.4)

        self.assertFalse(controller.is_position_valid())

    def test_timeout_is_finite_and_invalidates_position(self):
        fake = FakeSerial([speed_ack(), b""])
        controller = controller_with(fake)

        with self.assertRaisesRegex(StageCommunicationError, "Timed out"):
            controller.move_x(100, speed=0.4)

        self.assertGreaterEqual(fake.timeout, 2.0)
        self.assertFalse(controller.is_position_valid())

    def test_serial_disconnect_invalidates_position(self):
        fake = FakeSerial([speed_ack(), serial.SerialException("disconnected")])
        controller = controller_with(fake)

        with self.assertRaises(StageCommunicationError):
            controller.move_x(100, speed=0.4)

        self.assertFalse(controller.is_position_valid())
        self.assertFalse(controller.is_connected())

    def test_closed_serial_is_not_reported_as_valid_position(self):
        fake = FakeSerial()
        controller = controller_with(fake)
        fake.is_open = False

        self.assertFalse(controller.is_connected())
        self.assertFalse(controller.is_position_valid())
        with self.assertRaises(MotionNotConnectedError):
            controller.move_x(100, speed=0.4)

    def test_coordinate_only_changes_after_successful_ack(self):
        fake = FakeSerial([
            speed_ack(), b"X moved 100 steps.\n",
            speed_ack(), b"invalid\n",
        ])
        controller = controller_with(fake)
        controller.move_x(100, speed=0.4)

        with self.assertRaises(StageCommunicationError):
            controller.move_x(50, speed=0.4)

        self.assertEqual(controller.get_x(), 100)
        self.assertFalse(controller.is_position_valid())

    def test_z_is_unsupported_and_never_written(self):
        fake = FakeSerial()
        controller = controller_with(fake)

        with self.assertRaises(UnsupportedAxisError):
            controller.move_z(100, speed=0.4)

        self.assertEqual(fake.writes, [])
        self.assertEqual(controller.get_z(), 0)

    def test_z_follows_controller_capability(self):
        fake = FakeSerial([speed_ack(), b"Z moved 100 steps.\n"])
        capabilities = StageCapabilities(frozenset({"X", "Y", "Z"}))
        controller = controller_with(fake, capabilities=capabilities)

        controller.move_z(100, speed=0.4)

        self.assertEqual(fake.writes, ["S 195", "Z 100"])
        self.assertEqual(controller.get_z(), 100)

    def test_fractional_steps_are_rejected_without_writing(self):
        fake = FakeSerial()
        controller = controller_with(fake)

        with self.assertRaises(InvalidMotionCommandError):
            controller.move_x(0.5, speed=0.4)

        self.assertEqual(fake.writes, [])
        self.assertTrue(controller.is_position_valid())

    def test_invalid_speed_is_rejected_without_writing(self):
        fake = FakeSerial()
        controller = controller_with(fake)

        for speed in (None, 0, -1):
            with self.subTest(speed=speed):
                with self.assertRaises(InvalidMotionCommandError):
                    controller.move_x(100, speed=speed)

        self.assertEqual(fake.writes, [])
        self.assertTrue(controller.is_position_valid())

    def test_preconnection_motion_fails_without_writing(self):
        def failed_factory(*args, **kwargs):
            raise serial.SerialException("not present")

        controller = MotionController("MISSING", serial_factory=failed_factory, boot_wait_ms=0)

        with self.assertRaises(MotionNotConnectedError):
            controller.move_x(100, speed=0.4)

        self.assertFalse(controller.is_position_valid())

    def test_concurrent_transactions_do_not_interleave(self):
        fake = DynamicSerial()
        controller = controller_with(fake)
        barrier = threading.Barrier(3)
        errors = []

        def move(fn):
            try:
                barrier.wait()
                fn(100, speed=0.4)
            except Exception as e:
                errors.append(e)

        x_thread = threading.Thread(target=move, args=(controller.move_x,))
        y_thread = threading.Thread(target=move, args=(controller.move_y,))
        x_thread.start()
        y_thread.start()
        barrier.wait()
        x_thread.join()
        y_thread.join()

        self.assertEqual(errors, [])
        self.assertIn(
            fake.writes,
            (["S 195", "X 100", "S 195", "Y 100"],
             ["S 195", "Y 100", "S 195", "X 100"]),
        )
        self.assertEqual((controller.get_x(), controller.get_y()), (100, 100))

    def test_exclusive_scan_owner_rejects_competing_motion(self):
        fake = FakeSerial([speed_ack(), b"X moved 100 steps.\n"])
        controller = controller_with(fake)
        scan_owner = object()
        self.assertTrue(controller.acquire_exclusive(scan_owner))

        with self.assertRaises(MotionBusyError):
            controller.move_y(100, speed=0.4, owner=object())

        controller.move_x(100, speed=0.4, owner=scan_owner)
        self.assertEqual(fake.writes, ["S 195", "X 100"])

    def test_reconnect_closes_previous_controller(self):
        first = FakeSerial()
        second = FakeSerial()
        serials = iter((first, second))
        controller = MotionController(
            "FAKE",
            serial_factory=lambda *args, **kwargs: next(serials),
            boot_wait_ms=0,
        )

        self.assertTrue(controller.connect_device())

        self.assertFalse(first.is_open)
        self.assertTrue(second.is_open)
        self.assertTrue(controller.is_position_valid())


if __name__ == "__main__":
    unittest.main()
