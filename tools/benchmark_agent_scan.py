"""Time a synthetic scan against a local baseline without contacting any device.

Run with the Python used for Flake Searcher. The target checkout must be trusted.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


def measure(root, chat, n, settle):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.path.insert(0, str(root))
    sys.path.insert(1, str(root / "tests"))
    import numpy as np
    from PyQt5.QtWidgets import QApplication
    from PyQt5.QtCore import QEventLoop, QTimer
    from flake_searcher import autoscan_tab
    from flake_searcher.agent import starter_path
    from flake_searcher.main_window import MainWindow
    from flake_searcher.motion_controller import MotionController
    from test_motion_controller import DynamicSerial

    assert Path(autoscan_tab.__file__).resolve().is_relative_to(root)
    autoscan_tab.SETTLE_S = settle
    app = QApplication([])
    window = MainWindow()
    scan = window.autoscan_tab
    stage = DynamicSerial()
    window.manual_tab.motion_controller = MotionController(
        "synthetic", serial_factory=lambda *a, **kw: stage, boot_wait_ms=0)
    for key in ("monolayer", "good_for_gate"):
        path = starter_path(f"gr-{key}-5x")
        window.A_Eye_Tab.select_model(str(path), second=key != "monolayer")
    assert window.A_Eye_Tab.pipeline.second_path
    window.A_Eye_Tab.ratio_spin.setValue(5)
    frame = np.full((480, 640, 3), [220, 108, 91], np.uint8)
    frame[50:105, 100:140] = [217, 98, 93]
    frame[250:320, 400:470] = [198, 98, 96]
    window.image_frame_manager.get_screenshot = lambda: frame
    window.tab_widget.setCurrentWidget(window.agent if chat else scan)
    # Compare identical requested paths even across releases with different defaults.
    scan.x_angle_bx.setValue(1000)
    scan.y_angle_bx.setValue(1000)
    scan.x_speed_bx.setValue(.4)
    scan.y_speed_bx.setValue(.4)
    scan.x_multible.setValue(4)
    scan.y_multible.setValue(5)
    scan.zigizag_chkbx.setChecked(True)
    scan.save_all_rad.setChecked(True)
    app.processEvents()
    turns = []
    timer = QTimer()

    def talk():
        window.agent.entry.setText("scan status")
        window.agent.send()
        turns.append(1)

    if chat:
        timer.timeout.connect(talk)
        timer.start(100)
    durations, acquisition = [], []
    signatures = []
    for _ in range(n + 1):
        with tempfile.TemporaryDirectory() as dest:
            scan.saving_folder_lineEdit.setText(dest)
            loop = QEventLoop()
            start = time.perf_counter()
            scan.start_scan()
            collected = []
            if hasattr(scan.worker, "mapping"):
                scan.worker.mapping.connect(lambda: collected.append(time.perf_counter() - start))
            scan.worker.finished.connect(loop.quit)
            loop.exec_()
            durations.append(time.perf_counter() - start)
            acquisition.append(collected[0] if collected else durations[-1])
            paths = sorted(Path(dest).glob("*.png"))
            assert len(paths) == 20 and all("_AB_" in f.name for f in paths)
            signatures.append(hashlib.sha256(b"".join(
                f.name.encode() + f.read_bytes() for f in paths)).hexdigest())
    timer.stop()
    window.close()
    print(json.dumps(dict(seconds=durations[1:], capture=acquisition[1:], digests=signatures, turns=len(turns),
                          commands=stage.writes)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--settle", type=float, default=0)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--chat", action="store_true")
    args = parser.parse_args()
    if args.measure:
        return measure(args.baseline.resolve(), args.chat, args.runs, args.settle)
    current = Path(__file__).resolve().parents[1]
    results = []
    for root, chatting in [(args.baseline, False), (current, False), (current, True)]:
        command = [sys.executable, str(Path(__file__).resolve()), str(root.resolve()),
                   "--measure", "--runs", str(args.runs), "--settle", str(args.settle)]
        if chatting:
            command.append("--chat")
        data = json.loads(subprocess.check_output(command, text=True).splitlines()[-1])
        results.append(data)
        assert data["digests"] == results[0]["digests"]
        assert data["commands"] == results[0]["commands"]
        print(root.name, "chat" if chatting else "scan", f"{statistics.median(data['seconds']):.4f}s",
              "per 20 frames including maps,", f"{statistics.median(data['capture']):.4f}s",
              "through capture, turns including warmup", data["turns"])
    print("Matched serial commands, names and image bytes across all runs.")


if __name__ == "__main__":
    main()
