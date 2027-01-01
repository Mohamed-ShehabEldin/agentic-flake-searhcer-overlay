import math
import os
import numbers
import threading
import time
from pathlib import Path
from dataclasses import dataclass

from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5 import QtTest
import serial


def stage_baud():
    value = os.getenv("FLAKE_STAGE_BAUD")
    if value is None:
        # Per-PC setting survives switching versions, including --choose.
        try:
            value = (Path.home() / "Agentic Flake Searcher" / "stage-baud.txt").read_text(encoding="ascii").strip()
        except FileNotFoundError:
            value = "2000000"
        except (OSError, UnicodeError) as exc:
            raise ValueError("Cannot read stage-baud.txt. Check the local stage setting.") from exc
    if value not in ("2000000", "250000"):
        raise ValueError("Use 2000000 or 250000 baud with matching firmware.")
    return int(value)


STEPS_PER_REV = 6400
DEFAULT_STEP_DELAY_US = 78
MIN_STEP_DELAY_US = 10
MAX_STEP_DELAY_US = 10000
MIN_ACK_TIMEOUT_S = 2.0
ACK_MARGIN_S = 2.0


@dataclass(frozen=True)
class StageCapabilities:
    supported_axes: frozenset[str]

    def __post_init__(self):
        normalized = frozenset(axis.upper() for axis in self.supported_axes)
        if not normalized <= {"X", "Y", "Z"}:
            raise ValueError("Controller capabilities contain an unknown axis.")
        object.__setattr__(self, "supported_axes", normalized)

    def supports_axis(self, axis):
        return axis.upper() in self.supported_axes


# This is the single switch for axes implemented by the connected firmware.
# Add "Z" here only when matching firmware has been deployed and verified.
CURRENT_FIRMWARE_CAPABILITIES = StageCapabilities(frozenset({"X", "Y"}))


class MotionError(RuntimeError):
    pass


class MotionNotConnectedError(MotionError):
    pass


class MotionPositionUnknownError(MotionError):
    pass


class MotionBusyError(MotionError):
    pass


class InvalidMotionCommandError(MotionError):
    pass


class UnsupportedAxisError(MotionError):
    pass


class StageCommunicationError(MotionError):
    """Only controlled categories may enter chat. Keep driver text local."""
    def __init__(self, message, reason="serial I/O failure", phase="controller", *, missing_lf=False):
        super().__init__(message)
        self.reason = reason
        self.phase = phase
        self.missing_lf = missing_lf


class MotionWorker(QThread):
    """Run a motion function in a background thread so the GUI stays responsive."""
    done = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.cancelled = threading.Event()

    @staticmethod
    def stop_jogs(panel):
        # Manual steps and holds in both panels use separate MotionWorkers.
        # Never clear a previous worker's cancellation when a new jog starts.
        panel._continuous_active = False
        panel._move_queue.clear()
        for worker in panel._workers:
            worker.cancelled.set()

    @staticmethod
    def cancelled_here():
        worker = QThread.currentThread()
        return isinstance(worker, MotionWorker) and worker.cancelled.is_set()

    def run(self):
        try:
            if not self.cancelled.is_set():
                self.fn()
        except Exception as e:
            print(f"[MotionWorker] {e}")
            self.failed.emit(str(e))
        finally:
            self.done.emit()


class MotionController:
    DEFAULT_CAPABILITIES = CURRENT_FIRMWARE_CAPABILITIES

    def __init__(self, com_port, serial_factory=None, boot_wait_ms=2000, capabilities=None):
        self.com_port = com_port
        self.capabilities = (
            capabilities if capabilities is not None else self.DEFAULT_CAPABILITIES
        )
        self.motion_controller = None
        self.absolute_x = 0
        self.absolute_y = 0
        self.absolute_z = 0
        self.revision = 0
        self.acknowledged_moves = 0
        self.connection_id = None
        self.ser = None
        self.position_valid = False
        self.position_error = "Not connected"
        self.last_failure = ""
        self._step_delay_us = DEFAULT_STEP_DELAY_US
        self._continuation = None
        self._serial_factory = serial_factory or serial.Serial
        self._boot_wait_ms = boot_wait_ms
        self._transaction_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._exclusive_owner = None
        self.connect_device()

    def connect_device(self):
        with self._transaction_lock:
            self.disconnect()
            new_serial = None
            try:
                new_serial = self._serial_factory(
                    self.com_port,
                    baudrate=stage_baud(),
                    timeout=2,
                    write_timeout=2,
                )
                with self._state_lock:
                    self.ser = new_serial
                QtTest.QTest.qWait(self._boot_wait_ms)
                new_serial.reset_input_buffer()
                new_serial.timeout = MIN_ACK_TIMEOUT_S
                with self._state_lock:
                    self.ser = new_serial
                    self.absolute_x = 0
                    self.absolute_y = 0
                    self.absolute_z = 0
                    self.connection_id = object()
                    self.acknowledged_moves = 0
                    self.revision += 1
                    self._step_delay_us = DEFAULT_STEP_DELAY_US
                    self.position_valid = True
                    self.position_error = ""
                    self.last_failure = ""
                return True
            except Exception as e:
                self._invalidate_and_close(f"Connection failed: {e}")
                print(e)
                return False

    def is_connected(self):
        with self._state_lock:
            ser = self.ser
            return ser is not None and getattr(ser, "is_open", True)

    def is_position_valid(self):
        with self._state_lock:
            ser = self.ser
            connected = ser is not None and getattr(ser, "is_open", True)
            return self.position_valid and connected

    def supports_axis(self, axis):
        return self.capabilities.supports_axis(axis)

    def acquire_exclusive(self, owner):
        if owner is None:
            raise ValueError("An owner token is required.")
        if not self._transaction_lock.acquire(blocking=False):
            return False
        try:
            if not self.is_connected() or not self.is_position_valid():
                return False
            with self._state_lock:
                if self._exclusive_owner not in (None, owner):
                    return False
                self._exclusive_owner = owner
            return True
        finally:
            self._transaction_lock.release()

    def release_exclusive(self, owner):
        with self._state_lock:
            if self._exclusive_owner is owner:
                self._exclusive_owner = None
                self._continuation = None

    def _validate_owner_locked(self, owner):
        with self._state_lock:
            exclusive_owner = self._exclusive_owner
        if exclusive_owner is not None and exclusive_owner is not owner:
            raise MotionBusyError("Stage is reserved by the active automatic scan.")

    @staticmethod
    def _validate_steps(step):
        if isinstance(step, bool) or not isinstance(step, numbers.Real):
            raise InvalidMotionCommandError("Motor steps must be an integer.")
        value = float(step)
        if not math.isfinite(value) or not value.is_integer():
            raise InvalidMotionCommandError("Fractional motor steps are not supported.")
        value = int(value)
        if not -2_147_483_647 <= value <= 2_147_483_647:
            raise InvalidMotionCommandError("Motor step command is outside the firmware range.")
        return value

    @staticmethod
    def _speed_to_delay(speed):
        if isinstance(speed, bool) or not isinstance(speed, numbers.Real):
            raise InvalidMotionCommandError("Motor speed must be a positive number.")
        speed = float(speed)
        if not math.isfinite(speed) or speed <= 0:
            raise InvalidMotionCommandError("Motor speed must be greater than zero.")
        delay = int(1_000_000 / (2 * speed * STEPS_PER_REV))
        if not MIN_STEP_DELAY_US <= delay <= MAX_STEP_DELAY_US:
            min_speed = 1_000_000 / (2 * MAX_STEP_DELAY_US * STEPS_PER_REV)
            max_speed = 1_000_000 / (2 * MIN_STEP_DELAY_US * STEPS_PER_REV)
            raise InvalidMotionCommandError(
                f"Motor speed must be between {min_speed:.6f} and {max_speed:.4f} rev/s."
            )
        return delay

    def _require_ready_locked(self):
        if not self.is_connected():
            if self.ser is not None:
                self._invalidate_and_close("Stage controller disconnected; position is unknown.")
            raise MotionNotConnectedError("Stage controller is not connected.")
        if not self.is_position_valid():
            raise MotionPositionUnknownError(
                self.position_error or "Stage position is unknown; reconnect before moving."
            )

    def _read_ack_locked(self, expected, timeout):
        ser = self.ser
        # One reply per command. Read the known payload plus one terminator
        # byte together instead of issuing a Windows read for every character.
        body = expected.encode("ascii")
        deadline = time.monotonic() + timeout
        raw = ser.read(len(body) + 1)
        if raw == body + b"\r":
            # Arduino println writes CRLF. Allow LF to arrive in a later
            # packet, without extending the deadline or changing port settings.
            while time.monotonic() < deadline:
                if ser.in_waiting:
                    raw += ser.read(1)
                    break
                time.sleep(.001)
        if not raw:
            raise StageCommunicationError(
                f"Timed out after {timeout:.1f}s waiting for: {expected}", "reply timeout"
            )
        if raw in (body + b"\n", body + b"\r\n"):
            if ser.in_waiting:
                raise StageCommunicationError("Unexpected extra data after stage reply.", "unexpected reply")
            return
        if raw in (body, body + b"\r"):
            ending = "CR only" if raw.endswith(b"\r") else "no terminator"
            raise StageCommunicationError(
                f"Incomplete reply, missing newline ({ending}, {len(raw)} bytes).",
                "incomplete reply", missing_lf=True
            )
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError as e:
            raise StageCommunicationError("Stage returned a malformed response.", "malformed reply") from e
        reason = "incomplete reply" if body.startswith(raw) else "unexpected reply"
        raise StageCommunicationError(
            f"{reason.capitalize()} ({len(raw)} bytes, expected {len(body)} plus line ending, "
            f"first difference at byte {next((i for i, (a, b) in enumerate(zip(raw, body), 1) if a != b), min(len(raw), len(body))+1)}, "
            f"ends in LF={raw.endswith(bytes([10]))}).", reason
        )

    def _write_command_locked(self, command, expected, timeout):
        ser = self.ser
        payload = f"{command}\n".encode("ascii")
        # On Windows setting timeout reconfigures the port. Never do that
        # while a reply is arriving, or between identical short commands.
        if ser.timeout != timeout:
            ser.timeout = timeout
        written = ser.write(payload)
        if written is not None and written != len(payload):
            raise StageCommunicationError("Stage serial write was incomplete.", "incomplete write")
        if hasattr(ser, "flush"):
            ser.flush()
        self._read_ack_locked(expected, timeout)

    def _set_speed_locked(self, speed, timeout=MIN_ACK_TIMEOUT_S):
        delay = self._speed_to_delay(speed)
        expected_rps = 1_000_000 // (2 * delay * STEPS_PER_REV)
        expected = f"Speed set: stepDelay={delay}us (~{expected_rps} rev/s)"
        self._write_command_locked(f"S {delay}", expected, timeout)
        self._step_delay_us = delay
        return delay

    def set_speed(self, revs_per_sec, owner=None):
        self._speed_to_delay(revs_per_sec)
        with self._transaction_lock:
            self._validate_owner_locked(owner)
            self._require_ready_locked()
            try:
                self._continuation = None
                return self._set_speed_locked(revs_per_sec)
            except (InvalidMotionCommandError, MotionBusyError):
                raise
            except Exception as e:
                self._communication_failed(e)

    def _move(self, axis, step, speed=None, owner=None):
        axis = axis.upper()
        if not self.supports_axis(axis):
            raise UnsupportedAxisError(
                f"{axis} axis is unavailable in the connected controller firmware."
            )
        steps = self._validate_steps(step)
        delay = self._speed_to_delay(speed)
        expected_motion_s = abs(steps) * 2 * delay / 1_000_000
        short_timeout = MIN_ACK_TIMEOUT_S + 0.5
        timeout = max(short_timeout, expected_motion_s * 1.5 + ACK_MARGIN_S)

        with self._transaction_lock:
            self._validate_owner_locked(owner)
            self._require_ready_locked()
            if MotionWorker.cancelled_here():
                return
            try:
                permit = getattr(owner, "voice_permit", None)
                if permit is not None:
                    permit.check(self, axis, steps)
                phase = "speed"
                # Only the supplied XY sketch retains the reviewed delay across
                # chunks of one camera increment. Never carry it across frames.
                group = getattr(owner, "search_increment", None)
                eligible = (group is not None and owner is self._exclusive_owner
                            and self.capabilities.supported_axes == frozenset("XY")
                            and 1 <= abs(steps) <= 50)
                key = (group, self.connection_id, axis, steps > 0, delay)
                previous, self._continuation = self._continuation, None
                continuing = (eligible and previous is not None and previous[0] == key
                              and previous[1] == self.revision and time.monotonic() < previous[2])
                if not continuing:
                    if eligible and self.ser.in_waiting:
                        raise StageCommunicationError("Unsolicited data before search command.", "unexpected reply")
                    self._set_speed_locked(speed, short_timeout)
                if eligible and self.ser.in_waiting:
                    raise StageCommunicationError("Unsolicited data before search move.", "unexpected reply")
                # A stop can arrive while the speed acknowledgement is in flight.
                if MotionWorker.cancelled_here():
                    return
                cancelled = getattr(owner, "motion_cancelled", None)
                if callable(cancelled) and cancelled():
                    raise MotionBusyError("Move was cancelled before dispatch.")
                if permit is not None:
                    permit.check(self, axis, steps)
                phase = f"{axis} move"
                expected = f"{axis} moved {steps} steps."
                self._write_command_locked(f"{axis} {steps}", expected, timeout)
            except (InvalidMotionCommandError, MotionBusyError):
                raise
            except Exception as e:
                self._communication_failed(e, phase)

            with self._state_lock:
                self.revision += 1
                if steps:
                    self.acknowledged_moves += 1
                if eligible and self._exclusive_owner is owner and self.position_valid:
                    self._continuation = (key, self.revision, time.monotonic() + .1)
                if axis == "X":
                    self.absolute_x += steps
                    return self.absolute_x
                if axis == "Y":
                    self.absolute_y += steps
                    return self.absolute_y
                self.absolute_z += steps
                return self.absolute_z

    def move_x(self, step=1, speed=None, owner=None):
        return self._move("X", step, speed=speed, owner=owner)

    def move_y(self, step=1, speed=None, owner=None):
        return self._move("Y", step, speed=speed, owner=owner)

    def move_z(self, step=1, speed=None, owner=None):
        return self._move("Z", step, speed=speed, owner=owner)

    def _communication_failed(self, error, phase="speed"):
        if isinstance(error, StageCommunicationError):
            message = str(error)
        else:
            message = f"Serial communication failed: {error}"
        reason = error.reason if isinstance(error, StageCommunicationError) else "serial I/O failure"
        outcome = "Move not sent." if phase == "speed" else "Stage may have moved. Check position."
        message = f"{phase.capitalize()}: {message} {outcome}"
        self._invalidate_and_close(message, failure=True)
        print(f"[MC] {message}")
        raise StageCommunicationError(
            message, reason, phase,
            missing_lf=isinstance(error, StageCommunicationError) and error.missing_lf
        ) from error

    def _invalidate_and_close(self, reason, *, failure=False):
        with self._state_lock:
            ser = self.ser
            self.ser = None
            self.position_valid = False
            self.position_error = reason
            self.last_failure = reason if failure else ''
            self._exclusive_owner = None
            self._continuation = None
        if ser:
            try:
                ser.close()
            except Exception:
                pass

    def get_x(self):
        with self._state_lock:
            return self.absolute_x

    def get_y(self):
        with self._state_lock:
            return self.absolute_y

    def get_z(self):
        with self._state_lock:
            return self.absolute_z

    def disconnect(self):
        self._invalidate_and_close("Disconnected; stage position is unknown.")


if __name__ == "__main__":
    print("__main__")
    COM_PORT = "/dev/cu.usbserial-1140"
    SPEED = 1
    STEPS = 9000
    REPEATS = 2

    mc = MotionController(COM_PORT)
    for i in range(REPEATS):
        print(f"Cycle {i+1}/{REPEATS} — moving X+ Y+")
        mc.move_x(STEPS, speed=SPEED)
        mc.move_y(STEPS, speed=SPEED)
        print(f"Cycle {i+1}/{REPEATS} — moving X- Y-")
        mc.move_x(-STEPS, speed=SPEED)
        mc.move_y(-STEPS, speed=SPEED)
    mc.disconnect()
    print("Test complete.")
