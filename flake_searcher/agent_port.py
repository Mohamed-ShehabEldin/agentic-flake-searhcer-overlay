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


def verified_controller(port, factory=None):
    xyz = False
    problem = "could not open the serial port"

    def opened(*args, **kwargs):
        nonlocal xyz, problem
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
            for _ in range(32):
                connection.timeout = max(0, deadline - time.monotonic())
                if not connection.timeout:
                    break
                line = connection.read_until(b"\n", size=256)
                if not line:
                    break
                if not line.endswith(b"\n"):
                    problem = "received an incomplete firmware greeting"
                    break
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
    controller.connection_problem = "" if controller.is_connected() else f"{port} · {problem}."
    if xyz and controller.is_connected():
        controller.capabilities = StageCapabilities(frozenset("XYZ"))
    return controller
