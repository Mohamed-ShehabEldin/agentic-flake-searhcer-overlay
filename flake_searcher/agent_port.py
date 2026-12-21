"""Operator-selected, receive-only identification of the supplied stage firmware."""
from serial.tools import list_ports

from .motion_controller import MotionController

BANNER = b"Ready. Commands: 'X 200', 'Y -500' (steps), 'S 78' (speed delay \xc2\xb5s)"


def ports():
    def rank(port):
        text = f"{port.description} {port.manufacturer}".lower()
        return (not any(token in text for token in ("arduino", "ch340", "ch341", "ftdi", "usb serial")),
                port.device)

    return {f"{item.device} · {item.description}": item.device
            for item in sorted(list_ports.comports(), key=rank)}


def verified_controller(port, factory=None):
    import serial

    def opened(*args, **kwargs):
        connection = (factory or serial.Serial)(*args, **kwargs)
        try:
            connection.timeout = 4
            if connection.readline().strip() != BANNER:
                raise ValueError("Expected the Flake Searcher firmware startup message.")
            return connection
        except Exception:
            connection.close()
            raise

    return MotionController(port, serial_factory=opened, boot_wait_ms=0)
