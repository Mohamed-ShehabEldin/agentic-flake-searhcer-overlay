"""Exercise the installed app using real Windows widgets and a synthetic frame."""

import faulthandler
from pathlib import Path
import sys
import os
import subprocess

import numpy as np
from PyQt5.QtCore import QEvent
from PyQt5.QtWidgets import QApplication

from flake_searcher.main_window import MainWindow
from flake_searcher.local_detector import LocalDetector
from flake_searcher.paths import PROJECT_ROOT, MODELS_ROOT


def main():
    faulthandler.enable()
    assert sys.platform == "win32" and sys.maxsize > 2**32
    assert PROJECT_ROOT == Path(sys.argv[1]).resolve(), PROJECT_ROOT
    print("Checking the installed application in", PROJECT_ROOT, flush=True)
    from tensorflow import keras

    from flake_searcher.agent import STARTERS, starter_path
    import json
    starters = [starter_path(key) for key in STARTERS]
    manifest = json.loads((PROJECT_ROOT / "assets/manifest.json").read_text(encoding="utf-8"))
    networks = [MODELS_ROOT / name for name in manifest["detector_models"]]
    assert len(starters) == 8 and len(networks) == 6, "Missing bundled models"
    for path in starters:
        LocalDetector.load(path)
    for path in networks:
        keras.models.load_model(str(path), compile=False)
    print("Loaded 8 colour models and 6 neural networks.", flush=True)
    app = QApplication([])
    assert app.platformName() == "windows"
    try:
        from PyQt5.QtTextToSpeech import QTextToSpeech
        print("Speech engines available", QTextToSpeech.availableEngines(), flush=True)
    except ImportError:
        print("Speech module unavailable. Text chat is still supported.", flush=True)
    # Parse the actual listening script and query installed speech engines without
    # requesting microphone access (including on headless CI runners).
    from flake_searcher.agent_voice import RECOGNIZE
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command",
        "$ErrorActionPreference='Stop'; [void][ScriptBlock]::Create([Console]::In.ReadToEnd()); "
        "Add-Type -AssemblyName System.Speech; "
        "[System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers().Count"],
        input=RECOGNIZE, text=True, capture_output=True, timeout=20)
    if result.returncode == 0:
        print("Windows speech recognizers available", result.stdout.strip(), flush=True)
    else:
        print("Windows speech recognition unavailable. Check the installed speech language.", flush=True)
    window = MainWindow()
    try:
        assert window.tab_widget.count() == 5
        app.processEvents()
        assert window.autoscan_tab.saving_mode() == "mixed"
        assert window.control_panel.x() == 0
        capture = window.image_frame_manager.region()
        for left in (False, True):
            window.side_btn.click()
            app.processEvents()
            assert (window.control_panel.x() == 0) == left
            assert window.image_frame_manager.region() == capture
        assert window.tab_widget.currentWidget() is window.agent and not window.expert.isChecked()
        assert window.hands_free.isChecked() and not window.agent.hands_free.isChecked()
        assert window.agent.voice_motion.scope is None
        assert window.agent.voice_motion.level.currentIndex() == 1
        assert window.agent.options == ("List models", "Check view", "Start scan")
        for i in range(window.tab_widget.count()):
            window.tab_widget.setCurrentIndex(i)
            app.processEvents()
            assert window.tab_widget.currentWidget().isVisible()
        window.tab_widget.setCurrentWidget(window.agent)
        for text in ("boron nitride", "thin", "5x"):
            window.agent.entry.setText(text)
            window.agent.send()
        app.processEvents()
        assert window.agent.apply.isVisible()
        assert window.agent.pending[0] == "bn-thin-5x"
        assert window.agent.transport.job is None
        panel = window.agent
        assert panel.provider.count() == 6
        assert panel.offline_btn.isVisible() and not panel.hint.isVisible()
        assert panel.talk.toolTip() and panel.hands_free.toolTip()
        assert panel.talk.isVisible() and panel.hands_free.isVisible()
        panel.entry.setText("draw an N")
        panel.send()
        from flake_searcher.travel_controls import PlanDialog
        plan = PlanDialog(panel, points=panel.pending[3], connected=False)
        plan.show()
        app.processEvents()
        assert plan.canvas.geometry().bottom() < plan.legend.y()
        assert plan.moves and not plan.canvas.pixmap().isNull() and not plan.run.isEnabled()
        plan.reject()
        plan.deleteLater()
        print("Voice buttons, six providers and disconnected path preview passed.", flush=True)
        bar = window.tab_widget.tabBar()
        assert all(bar.rect().contains(bar.tabRect(i)) for i in range(bar.count()))
        from flake_searcher.chip_dialog import ChipDialog
        from PyQt5.QtTest import QTest
        from PyQt5.QtCore import Qt
        edge = np.full((128, 240, 3), [200, 110, 152], np.uint8)
        edge[:, :50] = 10
        scan = window.autoscan_tab
        window.tab_widget.setCurrentWidget(scan)
        assert scan.smart_btn.isChecked() and scan.boundary.currentIndex() == 1
        app.processEvents()
        assert scan.boundary.isVisibleTo(scan) and not scan.x_multible.isVisibleTo(scan)
        scan.regular_btn.click()
        assert scan.x_multible.isVisibleTo(scan) and not scan.smart_box.isVisibleTo(scan)
        plan = ChipDialog(window, edge, "test")
        plan.show()
        app.processEvents()
        QTest.mouseClick(plan.image, Qt.LeftButton)
        assert plan.plan and plan.plan.mode == "base" and plan.plan.gap == 1 and not plan.start.isEnabled()
        plan.review.click()
        plan.confirm.setChecked(True)
        assert plan.start.isEnabled()
        plan.reject()
        plan.deleteLater()
        print("Chip calibration and travel confirmation passed.", flush=True)
        find = window.A_Eye_Tab
        window.tab_widget.setCurrentWidget(find)
        for slot, target in enumerate(("gr-monolayer-5x", "gr-good_for_gate-5x")):
            path = starter_path(target)
            find.select_model(str(path), second=bool(slot))
            assert find.info.property("statusState") == "connected", find.info.text()
        app.processEvents()
        assert find.pipeline.second_model is not None, find.info.text()
        image = np.full((401, 607, 3), [91, 108, 220], np.uint8)
        image[50:105, 100:140] = [93, 98, 217]
        image[250:320, 400:470] = [96, 98, 198]
        result = find.pipeline.test(image, ratio=5, radius=2)
        assert result[2]["matches"] == "AB", result[2]
        find._show_result(*result)
        app.processEvents()
        assert not find.graphicsView.grab().isNull()
        window.tab_widget.setCurrentWidget(panel)
        panel.log.picture(result[1], "Two detector check")
        panel.show_folders()
        app.processEvents()
        assert panel.log.images and panel.log.folders and "<img" in panel.log.toHtml()
        assert not panel.log.grab().isNull()
        panel.clear_chat()
        assert not panel.log.images and not panel.log.folders
        print("In-chat detector overlay and local folder links passed.", flush=True)
        panel.entry.setText("Start a scan for graphene")
        panel.send()
        app.processEvents()
        assert panel.options == ("Monolayer", "Few-layer", "Gate")
        assert panel.option_buttons[2].isVisible()
        panel.option_buttons[2].click()
        stage = window.manual_tab
        defaults = (2, stage.x_angle_bx.value(), stage.x_speed_bx.value(),
                    2, stage.y_angle_bx.value(), stage.y_speed_bx.value())
        assert defaults == (2, 6000, .4, 2, 6000, .4), defaults
        assert (scan.x_angle_bx.value(), scan.x_speed_bx.value(),
                scan.y_angle_bx.value(), scan.y_speed_bx.value()) == (6000, .4, 6000, .4)
        assert panel.scan_chat.draft.values() == defaults
        assert panel.scan_chat.draft.framing and panel.scan_chat.draft.overlap == 15
        panel.heard("X twelve steps, Y eight steps and half speed")
        assert panel.scan_chat.draft.values() == (2, 12, .2, 2, 8, .2)
        panel.entry.setText("undo")
        panel.send()
        app.processEvents()
        assert panel.scan_chat.draft.smart and panel.scan_chat.operation == "connect"
        assert panel.trial_btn.isVisible() and panel.edit_scan.isVisible()
        from PyQt5.QtCore import QSize
        original_size = window.image_frame.size()
        window.resize_capture_frame(QSize(320, 240))
        app.processEvents()
        assert window.image_frame.size() == QSize(320, 240)
        assert panel.log.height() >= 90 and panel.stop.isVisible()
        assert panel.apply.geometry().bottom() < panel.entry.y()
        assert panel.entry.geometry().bottom() < panel.quick.y()
        window.resize_capture_frame(original_size)
        app.processEvents()
        print("Beginner panel and independent small capture geometry passed.", flush=True)
        panel.trial_btn.click()
        assert panel.scan_chat.draft.trial_only and panel.scan_chat.draft.step_y == -defaults[4]
        assert panel.scan_chat.draft.values() == defaults
        assert scan.worker is None
        panel.clear_chat()
        print("Smart zigzag defaults and a disconnected trial preview passed.", flush=True)
        panel.entry.setText("What time is it now?")
        panel.send()
        assert "Local time" in panel.log.toPlainText()
        panel.entry.setText("Where were the images for my last hBN scan saved?")
        panel.send()
        assert "No matching past scan" in panel.log.toPlainText()
        panel.entry.setText("find a corner")
        panel.send()
        app.processEvents()
        assert len(panel.options) == 4
        panel.option_buttons[0].click()
        assert "Connect the XY stage" in panel.log.toPlainText()
        assert not panel.travel.active and scan.worker is None
        from flake_searcher.stage_map import Axes
        corner = ChipDialog(panel, edge, corner="top left", axes=Axes("up", "right"))
        corner.show()
        app.processEvents()
        QTest.mouseClick(corner.image, Qt.LeftButton)
        assert corner.plan and not corner.start.isEnabled()
        corner.reject()
        corner.deleteLater()
        print("Disconnected corner setup and swapped-axis preview passed.", flush=True)
        panel.entry.setText("find a vertical edge")
        panel.send()
        assert panel.options == ("Left edge", "Right edge")
        panel.entry.setText("right")
        panel.send()
        assert panel.axes.requested == "right" and not panel.travel.active
        panel.entry.setText("start a vertical scan for photos only")
        panel.send()
        assert panel.scan_chat.draft.vertical and panel.scan_chat.draft.smart
        assert scan.worker is None
        print("Single-edge choices and vertical smart scan preview passed.", flush=True)
        print("PASS - All five tabs opened and both graphene detectors matched the test image.")
        print("No hardware was connected. Camera capture and stage movement still require lab checks.")
    finally:
        window.close()
        window.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        print("Closed native Qt windows.", flush=True)


if __name__ == "__main__":
    main()
