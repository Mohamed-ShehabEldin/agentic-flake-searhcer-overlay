"""Operator-selected, receive-only identification of the supplied stage firmware."""
import time

import serial
from serial.tools import list_ports

from .motion_controller import MotionController, StageCapabilities

XYZ_BANNER = b"Flake Searcher v1 XYZ 6400"
BANNER = b"Ready. Commands: 'X 200', 'Y -500' (steps), 'S 78' (speed delay \xc2\xb5s)"


def hint(port):
    """USB metadata can suggest hardware, never the role of a device."""
    text = " ".join(str(getattr(port, field, "") or "").lower()
                    for field in ("description", "manufacturer", "product"))
    vid = getattr(port, "vid", None)
    if "arduino" in text or vid in (0x2341, 0x2A03):
        return "Arduino"
    if "espressif" in text or "esp32" in text or "esp8266" in text or vid == 0x303A:
        return "ESP"
    if (vid in (0x10C4, 0x1A86, 0x0403) or
            any(x in text for x in ("cp210", "ch340", "ch341", "ch910", "ftdi", "usb serial"))):
        return "USB serial adapter"
    return "Other"


def ports():
    ranked = sorted(list_ports.comports(), key=lambda p: (
        {"Arduino": 0, "ESP": 0, "USB serial adapter": 1, "Other": 2}[hint(p)], p.device))
    return {f"{p.device} · {hint(p)} · {p.description}": p.device for p in ranked}


def connection_summary(status):
    """Only pass known diagnosis categories and configured rates to the model."""
    rate = next((s for s in ("250,000", "2,000,000") if s + " baud" in status), None)
    suffix = f" at {rate} baud" if rate else ""
    if "busy or access denied" in status:
        return "Port busy or access denied. Check for another open session."
    if "incomplete firmware greeting" in status:
        return "Incomplete firmware greeting" + suffix + ". Check that Stage baud matches the controller."
    if "no firmware greeting" in status or "no matching stage firmware greeting" in status:
        return "No matching firmware greeting" + suffix + ". Check the controller and baud rate."
    if "No ports detected" in status:
        return "No serial ports detected. Check the USB connection."
    if "Available ports include" in status or "No unique saved" in status:
        return "No eligible stage detected. The app can accept a named port."
    if "cancelled" in status or "No connection attempted" in status:
        return "Cancelled or unavailable. No connection established."
    return "No verified controller. Check the USB cable and firmware settings."


def verified_controller(port, factory=None, *, baud=None):
    """One open and one receive-only check. Keep the requested rate for this connection."""
    if baud is not None and baud not in (250000, 2000000):
        raise ValueError("Unknown stage baud rate.")
    rate = None
    xyz = False
    problem = "could not open the serial port"

    def opened(*args, **kwargs):
        nonlocal xyz, problem, rate
        rate = kwargs["baudrate"] = baud or kwargs["baudrate"]
        kwargs["timeout"] = .25  # Configure before open so Windows need not reconfigure during boot.
        try:
            connection = (factory or serial.Serial)(*args, **kwargs)
        except OSError as exc:
            detail = str(exc).casefold()
            if (isinstance(exc, PermissionError) or exc.errno in (13, 16)
                    or getattr(exc, "winerror", None) in (5, 32)
                    or any(s in detail for s in ("permissionerror", "access is denied", "resource busy"))):
                problem = ("busy or access denied. Check for another Agentic window or serial monitor "
                           "using this port. The firmware greeting could not be checked")
            raise
        problem = "opened but received no firmware greeting. Check the baud rate and reset settings"
        try:
            # Ignore bounded startup chatter, including ESP ROM messages. No writes.
            deadline = time.monotonic() + 4
            partial = b""
            # Some USB drivers split a greeting across reads. Keep incomplete
            # bytes from this open only. Never join across a line terminator.
            for _ in range(64):
                if time.monotonic() >= deadline:
                    break
                chunk = connection.read_until(b"\n", size=256-len(partial))
                if not chunk:
                    continue
                line = partial + chunk
                if not line.endswith(b"\n"):
                    problem = "received an incomplete firmware greeting"
                    if len(line) >= 256:
                        break
                    partial = line
                    continue
                partial = b""
                problem = "received serial data but no matching stage firmware greeting"
                banner = line[:-1].removesuffix(b"\r")
                if banner in (BANNER, XYZ_BANNER):
                    xyz = banner == XYZ_BANNER
                    return connection
            raise ValueError("Expected the Flake Searcher firmware startup message.")
        except Exception:
            connection.close()
            raise

    controller = MotionController(port, serial_factory=opened, boot_wait_ms=0)
    controller.connection_baud = rate
    controller.connection_problem = "" if controller.is_connected() else (
        f"{port} · {rate:,} baud · {problem}." if rate else "Invalid stage baud setting.")
    if xyz and controller.is_connected():
        controller.capabilities = StageCapabilities(frozenset("XYZ"))
    return controller
