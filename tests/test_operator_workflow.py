"""Operator regressions. Real Qt dispatch, simulated speech, frames, serial and provider."""
from contextlib import ExitStack
from itertools import count
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PyQt5.QtCore import QUrl, Qt, QSize
from PyQt5.QtTest import QTest
from PyQt5.QtWebSockets import QWebSocket

import flake_searcher
from flake_searcher.agent_port import BANNER
from flake_searcher.live_speaker import READ
from flake_searcher.library import starter_path
from flake_searcher.native_tools import NativeTools
from flake_searcher.stage_map import Axes
import test_browser_voice as browser
from test_motion_controller import DynamicSerial


class OperatorWorkflow(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        home = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.dict(os.environ, HOME=home, USERPROFILE=home))
        os.environ.pop("FLAKE_STAGE_BAUD", None)
        self.root = Path(home) / "Agentic Flake Searcher"
        self.root.mkdir()
        (self.root / "stage-baud.txt").write_text("250000\n", encoding="ascii")

    def test_daily_then_chooser_then_reopen(self):
        # Use the package's actual launchers. Stop at the installer boundary.
        app = Path(flake_searcher.__file__).resolve().parents[1]
        tag = "v" + flake_searcher.__version__
        folder = self.root / "app" / tag
        state = folder / ".flake-searcher/install-state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps(dict(environment="agentic-flake-searcher-" + tag,
                                         environment_prefix=sys.prefix, profile="runtime")))
        (folder.parent / "current.txt").write_text(tag)
        (folder / "deploy_flake_searcher.py").write_text(
            "import sys, os, json, pathlib\n"
            "sys.path.insert(0, os.environ['TEST_APP'])\n"
            "from flake_searcher.motion_controller import stage_baud\n"
            "pathlib.Path('result.json').write_text(json.dumps([sys.argv[1:],stage_baud()]))\n")
        marker = folder / "result.json"
        for choose, override in ((False, None), (True, None), (False, "2000000"), (True, None)):
            with self.subTest(choose=choose, override=override):
                env = dict(os.environ, CONDA_PYTHON_EXE=sys.executable, TEST_APP=str(app),
                           HTTPS_PROXY="http://127.0.0.1:1", NO_PROXY="", PYTHONDONTWRITEBYTECODE="1")
                for key in ("https_proxy", "no_proxy", "PYTHONPATH", "PYTHONHOME"):
                    env.pop(key, None)
                if override:
                    env["FLAKE_STAGE_BAUD"] = override
                if os.name == "nt":
                    name = "Choose Agentic version.cmd" if choose else "Start Agentic Flake Searcher.cmd"
                    cmd = [os.environ["COMSPEC"], "/d", "/c", "call", name]
                else:
                    cmd = [sys.executable, "-I", "launcher.py"] + (["--choose"] if choose else [])
                result = subprocess.run(cmd, cwd=app / "deploy", env=env, timeout=30,
                                        input=b"\n", capture_output=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads(marker.read_text()),
                                 [["--release", tag, "--launch"], int(override or 250000)])
                marker.unlink()

    def open_call(self):
        p, r = self.p, self.r
        r.tools = NativeTools(r)
        r.vision = True
        self.voice.rpc.reset_mock()
        p.hands_free.click()
        b = r.browser_voice
        self.assertTrue(b.direct)
        peer = self.peer = QWebSocket(b.origin)
        self.session.callback(peer.close)
        messages = []
        peer.textMessageReceived.connect(messages.append)
        self.messages = messages
        peer.connected.connect(lambda: peer.sendTextMessage(b.token))
        peer.open(QUrl(f"ws://127.0.0.1:{b.ws.serverPort()}"))
        self.voice.wait(lambda: messages)
        peer.sendTextMessage("v=0\r\nmock")
        self.voice.wait(lambda: self.voice.rpc.called)
        self.assertIn("stage", self.voice.rpc.call_args.kwargs["prompt"].lower())
        r.audio_event("started", dict(version="v3", realtimeSessionId="call"))
        r.audio_event("sdp", dict(sdp="fake"))
        self.voice.wait(lambda: len(messages) == 2)
        if b.managed:
            r.cwd = Path.cwd()
            peer.sendTextMessage("speaker v=0\r\nmock")
            self.voice.wait(lambda: b.speaker)
            r.from_codex(dict(id="speaker-open", result=dict(thread=dict(id="speaker"), model=r.identity[1])))
            for kind in ("sdp", "started"):
                r.from_codex(dict(method="thread/realtime/"+kind, params=dict(
                    threadId="speaker", realtimeSessionId="out", sdp="voice")))
            self.voice.wait(lambda: any('"speakerSdp"' in m for m in messages))
        peer.sendTextMessage("live")
        self.voice.wait(lambda: b.live)

    def fresh_window(self, session, *, strategy="B"):
        self.session = session
        self.voice = browser.LiveVoiceTest()
        session.callback(self.voice.doCleanups)
        self.voice.setUp()
        self.p, self.r = self.voice.p, self.voice.r
        p = self.p
        self.ids = count()
        p.policy.strategy.setCurrentIndex("ABCD".index(strategy))
        p.voice.waveform = "auto"
        self.stage, self.scan = p.host.manual_tab, p.host.autoscan_tab
        self.stage.motion_controller = None
        self.stage.y_angle_bx.setValue(5)
        self.v = p.voice_motion
        texture = np.random.default_rng(84).integers(30, 225, (240, 320, 3), dtype=np.uint8)

        def camera(*args):
            mc = self.stage.motion_controller
            if not mc:
                return texture.copy()
            return np.roll(texture, (4*mc.get_y(), -4*mc.get_x()), axis=(0, 1))

        p.host.image_frame_manager.get_screenshot = camera
        self.port = DynamicSerial()
        parts = iter([BANNER[:15], b"", BANNER[15:] + b"\r\n"])
        self.port.read_until = lambda *args, **kwargs: next(parts, b"")
        ports = [SimpleNamespace(device="COM1", vid=None, pid=None, serial_number=None, description="UART"),
                 SimpleNamespace(device="COM3", vid=0x1a86, pid=0x7523, serial_number=None, description="CH340")]
        session.enter_context(patch("flake_searcher.port_check.list_ports.comports", return_value=ports))
        session.enter_context(patch("flake_searcher.port_check.saved_mapping", return_value=None))
        self.serial = session.enter_context(patch("flake_searcher.agent_port.serial.Serial", return_value=self.port))
        self.open_call()

    def say(self, text, role="user", *, paired=False):
        item = dict(id=str(next(self.ids)), realtimeSessionId="call", type="transcriptSegment",
                    role=role, text=text)
        if paired:
            self.r.from_codex(dict(method="thread/realtime/item/started",
                                   params=dict(threadId=self.r.thread, item=dict(item, text=""))))
        self.r.from_codex(dict(method="thread/realtime/item/completed",
                               params=dict(threadId=self.r.thread, item=item)))

    def wait(self, condition):
        for _ in range(800):
            if condition():
                return
            QTest.qWait(10)
        self.fail(self.p.log.toPlainText()[-800:])

    def idle(self):
        self.wait(lambda: not self.p.travel.active and not self.scan.worker)

    def approve(self):
        self.assertTrue(self.v.code, self.p.log.toPlainText()[-700:])
        self.say("Approve " + " ".join(self.v.code))
        self.assertIsNone(self.v.code)

    def setup_motion(self, *, paired=False):
        self.say("Set up motion with 10000 steps", paired=paired)
        self.say("The path is clear", paired=paired)
        self.assertTrue(self.v.valid(), self.p.log.toPlainText()[-700:])

    def test_conversation_to_interrupted_search_and_return(self):
        with ExitStack() as session:
            self.fresh_window(session)
            p, v, stage = self.p, self.v, self.stage
            for text in ("Write a song about this moment", "كيف حالك", "你好", "Grazie"):
                self.say(text)
                self.assertIn(text, p.log.toPlainText())
            self.say("Connect stage", "assistant")
            self.serial.assert_not_called()
            self.say("Can you move the stage up?")
            self.serial.assert_called_once()
            call = self.serial.call_args
            self.assertEqual(call.kwargs.get("port") or call.args[0], "COM3")
            self.assertEqual(call.kwargs["baudrate"], 250000)
            self.assertTrue(stage._controller_connected())
            mc = stage.motion_controller
            self.say("Connect stage")
            self.serial.assert_called_once()
            self.assertFalse(self.port.writes)
            self.assertIsNone(v.scope)
            self.assertIsNone(v.spoken.pending)
            self.say("Check the motor directions with 500 steps for 20 minutes")
            self.assertFalse(self.port.writes)
            self.say("The path is clear")
            self.idle()
            self.assertTrue(v.valid(), p.log.toPlainText()[-700:])
            self.assertEqual(p.axes.active(), Axes("right", "up"))
            self.assertEqual((mc.get_x(), mc.get_y()), (5, 5))
            self.say("Set both axes to 5 steps at 0.2 revolutions per second")
            self.assertEqual((stage.x_speed_bx.value(), stage.y_speed_bx.value()), (.2, .2))
            self.setup_motion()
            stale = "Stage " + v.prefix + " up"
            self.say(stale)
            self.idle()
            self.assertEqual((mc.get_x(), mc.get_y()), (5, 10))
            self.assertEqual(self.port.writes[-2:], ["S 390", "Y 5"])
            eye = p.host.A_Eye_Tab
            self.say("Load thin hBN at five times")
            self.assertEqual(eye.pipeline.active_path, starter_path("bn-thin-5x"))
            session.enter_context(patch.object(eye.pipeline, "test",
                                               return_value=(None, None, dict(filtered=40, regions=1))))
            session.enter_context(patch("flake_searcher.autoscan_tab.SETTLE_S", .08))
            self.say("Regular scan 12 by 1")
            self.approve()
            self.wait(lambda: len(self.scan.candidates) >= 2)
            self.say("Stop")
            self.idle()
            self.assertLess(len(self.scan.candidates), 12)
            self.assertIsNone(v.scope)
            self.assertFalse(self.voice.mic.called or self.voice.listen.called)
            self.assertNotEqual((mc.get_x(), mc.get_y()), (5, 10))
            self.restarted_after_stop = not self.r.realtime
            self.assertFalse(self.restarted_after_stop, "Motion Stop ended Live Audio")
            self.assertTrue(self.r.browser_voice.live)
            self.assertTrue(self.p.hands_free.isChecked())
            self.say(stale)
            self.assertIsNone(self.p.travel.active)
            self.setup_motion()
            self.say("Go to flake 1")
            self.approve()
            self.idle()
            self.assertEqual((mc.get_x(), mc.get_y()), tuple(self.scan.candidates[0][:2]))
            self.assertEqual((mc.get_x(), mc.get_y()), (5, 10))
        with ExitStack() as session:
            self.fresh_window(session)
            self.assertIsNone(self.v.scope)
            self.assertIsNone(self.v.code)
            self.assertFalse(self.scan.candidates)
            self.say(stale)
            self.assertFalse(self.port.writes)

    def test_manual_and_voice_use_the_same_changed_settings(self):
        with ExitStack() as session:
            self.fresh_window(session)
            self.say("Connect stage")
            stage = self.stage
            mc = stage.motion_controller
            self.p.axes.binding, self.p.axes.mapping = mc.connection_id, Axes("right", "up")
            self.p.host.tab_widget.setCurrentWidget(stage)
            stage.y_angle_bx.setValue(17)
            stage.y_speed_bx.setValue(.2)
            stage.yp.click()
            self.wait(lambda: not stage._worker_busy and not stage._workers)
            self.assertEqual(mc.get_y(), 17)
            manual = self.port.writes.copy()
            self.assertEqual(manual, ["S 390", "Y 17"])
            self.p.host.tab_widget.setCurrentWidget(self.p)
            self.assertTrue(self.r.realtime)
            self.setup_motion()
            self.say("Stage " + self.v.prefix + " up")
            self.idle()
            self.assertEqual(self.port.writes, manual * 2)
            self.assertEqual(mc.get_y(), 34)

    def test_interruptions_across_tabs_and_repeated_stops(self):
        """One call, multiple reviews and stops, including a stale command after each."""
        with ExitStack() as session:
            self.fresh_window(session)
            p, v, win = self.p, self.v, self.p.host
            self.say("connect stage")
            mc = self.stage.motion_controller
            p.axes.binding, p.axes.mapping = mc.connection_id, Axes("right", "up")
            bridge = self.r.browser_voice
            p.entry.setText("unsent note")
            for i, stop in enumerate(("Stop motion", "stop scan", "Stop!", "Stop the stage", "browser")):
                with self.subTest(stop=stop):
                    self.setup_motion()
                    stale = "Stage " + v.prefix + " right"
                    self.say("Regular scan three by one and photos only")
                    code = v.code
                    self.assertTrue(code)
                    if stop == "browser":
                        bridge.receive(bridge.page, "stage-stop")
                    else:
                        self.say(stop)
                    self.say("Stop")
                    self.assertIsNone(v.scope)
                    self.assertIsNone(v.code)
                    self.say("Approve " + code)
                    self.say(stale)
                    self.assertIsNone(self.scan.worker)
                    self.assertFalse(self.port.writes)
                    self.assertTrue(bridge.live)
                    self.assertIs(self.r.browser_voice, bridge)
                    self.assertTrue(p.hands_free.isChecked())
                    self.say("Mute replies")
                    self.assertFalse(p.call_speak.isChecked())
                    for tab in (self.stage, win.A_Eye_Tab, self.scan, win.ai_tab, p):
                        win.tab_widget.setCurrentWidget(tab)
                        QTest.qWait(10)
                        self.assertTrue(win.end_call.isVisible())
                        self.assertIs(self.r.browser_voice, bridge)
                    self.say("Speak replies")
                    self.assertTrue(p.call_speak.isChecked())
                    self.assertEqual(p.entry.text(), "unsent note")
            self.say("End voice")
            self.assertFalse(self.r.realtime)
            self.assertEqual(self.v.caption.text(), "Start with waveform")
            self.assertFalse(win.end_call.isVisible())
            self.assertFalse(self.port.writes)

    def test_panel_stop_during_speed_ack_blocks_queue_hold_and_arrows(self):
        from threading import Event
        with ExitStack() as session:
            self.fresh_window(session)
            self.say("Connect stage")
            win = self.p.host
            for tab, mode in ((self.stage, "queued"), (self.scan, "hold"),
                              (self.stage, "arrows"), (self.scan, "queued"), (self.stage, "hold"),
                              (self.stage, "switch"), (self.scan, "switch")):
                with self.subTest(tab=type(tab).__name__, mode=mode):
                    win.tab_widget.setCurrentWidget(tab)
                    before = len(self.port.writes)
                    waiting, release = Event(), Event()
                    read = self.port.readline

                    def delayed():
                        waiting.set()
                        release.wait(4)
                        return read()

                    with patch.object(self.port, "readline", delayed):
                        try:
                            if mode == "queued":
                                tab.xp.click()
                                tab.yp.click()
                            elif mode in ("hold", "switch"):
                                tab.xpp.pressed.emit()
                            else:
                                tab.arrows_ctrl_chkBx.setChecked(True)
                                QTest.keyPress(tab, Qt.Key_Right)
                            self.wait(waiting.is_set)
                            if mode == "queued":
                                win.stop_shortcut.activated.emit()
                            elif mode == "switch":
                                win.tab_widget.setCurrentWidget(self.p)
                            elif mode == "hold":
                                self.say("Stop")
                            else:
                                self.r.browser_voice.receive(self.r.browser_voice.page, "stage-stop")
                            cancelled = not tab._continuous_active and not tab._move_queue and not self.stage._held_keys
                        finally:
                            tab.xpp.released.emit()
                            QTest.keyRelease(tab, Qt.Key_Right)
                            release.set()
                        self.wait(lambda: not tab._workers and not tab._worker_busy)
                    self.assertTrue(cancelled)
                    self.assertEqual(len(self.port.writes[before:]), 1)
                    self.assertTrue(self.port.writes[before].startswith("S "))
                    self.assertTrue(self.stage._controller_ready())
                    self.assertTrue(self.r.realtime)
            self.stage.xp.click()
            self.wait(lambda: not self.stage._workers)
            self.assertEqual(self.stage.motion_controller.get_x(), 5)

    def test_visible_stop_and_end_voice_have_separate_effects(self):
        with ExitStack() as session:
            self.fresh_window(session)
            p, win = self.p, self.p.host
            self.say("Connect stage")
            bridge = self.r.browser_voice
            self.assertEqual(p.hands_free.accessibleName(), "End voice")
            self.assertEqual(win.end_call.text(), "End voice")
            self.assertIn("microphone", win.end_call.toolTip())
            for size in (QSize(320, 240), QSize(1220, 840)):
                win.resize_capture_frame(size)
                QTest.qWait(30)
                origin = win.image_frame_manager.region()
                for tab in (self.stage, win.A_Eye_Tab, win.ai_tab, self.scan, p):
                    with self.subTest(size=size, tab=type(tab).__name__):
                        win.tab_widget.setCurrentWidget(tab)
                        # Stand in for an interruptible manual scan. Real scans and files
                        # are separately exercised in ScanIntegrationTests.
                        with patch.object(self.scan, "worker", SimpleNamespace(rendering=False)), \
                                patch.object(self.scan, "stop_scan") as stop:
                            self.scan.stop_btn.setEnabled(True)
                            self.scan.stop_btn.setText("Stop scan")
                            win.sync_motion_stop()
                            p.refresh()
                            QTest.qWait(20)
                            target = (p.stop if tab is p else self.scan.stop_btn
                                      if tab is self.scan else win.other_stop)
                            for button in (target, win.end_call):
                                self.assertTrue(button.isVisible() and button.isEnabled())
                                self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()))
                                self.assertIs(win.childAt(button.mapTo(win, button.rect().center())), button)
                            self.assertEqual(target.text(), "Stop scan")
                            self.assertEqual(origin, win.image_frame_manager.region())
                            QTest.mouseClick(target, Qt.LeftButton)
                            stop.assert_called_once()
                            self.assertTrue(self.r.realtime)
                            self.assertIs(self.r.browser_voice, bridge)
                        self.scan.stop_btn.setEnabled(False)
            self.v.refresh()
            win.end_call.click()
            self.assertFalse(self.r.realtime)
            self.assertEqual(self.v.caption.text(), "Start with waveform")
            self.assertFalse(p.hands_free.isChecked())
            self.assertEqual(p.hands_free.accessibleName(), "Start voice")
            self.assertFalse(self.port.writes)

    def test_cancel_reply_does_not_execute_draft(self):
        with ExitStack() as session:
            self.fresh_window(session)
            p, r = self.p, self.r
            win = p.host
            win.end_call.click()
            r.busy = True
            p.busy(True)
            self.assertEqual(p.send_btn.text(), "Cancel reply")
            with patch.object(p, "stop_scan") as stop, patch.object(r, "cancel_reply") as cancel:
                for text in ("stop", "move up", "connect stage", "Stop sharing", "a new question"):
                    p.entry.setText(text)
                    p.send_btn.click()
                    self.assertEqual(p.entry.text(), text)
                    cancel.assert_called_once()
                    cancel.reset_mock()
                    stop.assert_not_called()
                    self.serial.assert_not_called()
            r.busy = False
            p.busy(False)
            self.assertEqual(p.send_btn.text(), "Send")

    def test_reordered_interruptions_never_replay_a_review(self):
        """Exercise all ordered triples in one call, checking each intermediate state."""
        from itertools import permutations
        with ExitStack() as session:
            self.fresh_window(session)
            p, win, v = self.p, self.p.host, self.v
            self.say("Connect stage")
            mc = self.stage.motion_controller
            p.axes.binding, p.axes.mapping = mc.connection_id, Axes("right", "up")
            bridge = self.r.browser_voice
            self.completed_paths = 0
            for path in permutations(("stop", "gap", "tab", "speed"), 3):
                with self.subTest(path=path):
                    self.setup_motion(paired=True)
                    command = f"Stage {v.prefix} up"
                    self.say("Regular scan three by one and photos only", paired=True)
                    self.assertTrue(v.code)
                    late = "Approve " + v.code
                    for event in path:
                        if event == "stop":
                            self.say("stop")
                        elif event == "gap":
                            bridge.receive(bridge.page, "listening-gap")
                            bridge.receive(bridge.page, "listening-resumed")
                            # A delayed completion alone cannot resume control after a gap.
                            self.say("Set up motion with 10000 steps")
                            self.assertIsNone(v.spoken.pending)
                        elif event == "tab":
                            win.tab_widget.setCurrentWidget(self.stage)
                            win.tab_widget.setCurrentWidget(p)
                        else:
                            box = self.stage.x_speed_bx
                            box.setValue(.12 if box.value() != .12 else .14)
                        p.refresh()
                        self.assertIsNone(v.scope)
                        self.assertIsNone(v.code)
                        self.say(late, paired=True)
                        self.say(command, paired=True)
                        QTest.qWait(5)
                        self.assertFalse(self.port.writes)
                        self.assertIsNone(self.scan.worker)
                        self.assertIsNone(p.travel.active)
                        self.assertIs(self.r.browser_voice, bridge)
                        self.assertTrue(bridge.live)
                    self.completed_paths += 1
            self.assertEqual(self.completed_paths, 24)
            self.setup_motion(paired=True)
            self.say(f"Stage {v.prefix} right", paired=True)
            self.idle()
            self.assertEqual((mc.get_x(), mc.get_y()), (5, 0))

    def instrument(self):
        result = self.r.tools.call("experiment", {})
        self.assertFalse(result["isError"], result)
        return json.loads(result["content"][0]["text"])

    def test_status_to_search_after_interruption(self):
        from flake_searcher.library import example_path, public_label
        with ExitStack() as session:
            self.fresh_window(session)
            p, r = self.p, self.r
            bridge = r.browser_voice
            self.say("move the stage up")
            self.assertEqual(self.instrument()["stage"]["verified_port"], "COM3")
            self.assertFalse(self.port.writes)
            win = p.host
            win.tab_widget.setCurrentWidget(self.stage)
            win.tab_widget.setCurrentWidget(p)
            bridge.receive(bridge.page, "listening-gap")
            bridge.receive(bridge.page, "listening-resumed")
            for question, response in (("Are you sure it is COM3?", "Yes."),
                                       ("Is it on COM four?", "No."),
                                       ("Which port did you use?", "")):
                self.say(question, paired=True)
                result = p.log.toPlainText().splitlines()[-1]
                self.assertTrue(result.startswith(response), result)
                self.assertIn("COM3", result)
                self.assertIn("firmware", result)
            self.assertEqual(self.serial.call_count, 1)
            self.say("Can we search for hBN today?", paired=True)
            self.assertIn("hbn", self.instrument()["search_filters"])
            self.say("I want to scan for hBN I meant for you to load the model", paired=True)
            self.assertFalse(self.instrument()["detectors"]["slots"])
            self.say("Thin hBN let's use 5x and CNN model!", paired=True)
            target = example_path("bn-thin-5x", "Contours-CNN")
            pipe = win.A_Eye_Tab.pipeline
            self.assertEqual(pipe.active_path, target, p.log.toPlainText()[-400:])
            self.assertIsNone(pipe.second_path)
            self.assertIsNone(self.v.workflow.choice)
            self.assertIsNone(p.pending)
            self.say("Tell me a story about penguins", paired=True)
            self.say("Back to my experiment, where did we get to?", paired=True)
            now = self.instrument()
            self.assertEqual(now["stage"]["verified_port"], "COM3")
            self.assertEqual(now["detectors"]["slots"]["A"]["label"], public_label(target))
            self.assertNotIn("B", now["detectors"]["slots"])
            self.assertFalse(self.port.writes)
            self.assertIsNone(self.scan.worker)
            self.assertIs(r.browser_voice, bridge)
            self.stage.motion_controller.disconnect()
            self.assertFalse(self.instrument()["stage"].get("verified_port"))
            self.say("Are you sure it is COM3?", paired=True)
            self.assertNotIn("matched the firmware", p.log.toPlainText().splitlines()[-1])
            self.assertEqual(self.serial.call_count, 1)

    def test_live_instrument_questions_return_readings_not_promises(self):
        from flake_searcher.library import example_path, public_label
        with ExitStack() as session:
            self.fresh_window(session)
            self.say("Move the stage up.", paired=True)
            self.wait(lambda: any('"done"' in m for m in self.messages))
            pipe = self.p.host.A_Eye_Tab.pipeline
            bridge = self.r.browser_voice
            def check(words, *required):
                self.messages.clear()
                self.say(words, paired=True)
                self.assertTrue(bridge.local_turn, words)
                self.say("I'll check that now.", "assistant", paired=True)
                if bridge.reading_timer.isActive():
                    bridge.flush_readings()
                self.wait(lambda: any('"done"' in m for m in self.messages))
                replies = [json.loads(m)["done"] for m in self.messages if '"done"' in m]
                self.assertEqual(len(replies), 1, replies)
                for fragment in required:
                    self.assertIn(fragment, replies[0])
                self.assertNotIn("I'll check", self.p.log.toPlainText())
            check("Are you sure it's on COM3? Which port does the app actually show", "COM3", "firmware")
            check("Can we search for boron nitride today", "hBN", "thin", "gate", "5×", "100×")
            self.assertIsNone(pipe.active_path)
            check("I want to scan. Load the thin hexagonal boron nitride detector at five times. "
                  "Use the contours C N N model.", "hBN", "CNN")
            target = example_path("bn-thin-5x", "Contours-CNN")
            self.assertEqual(pipe.active_path, target)
            with patch.object(self.p.host.A_Eye_Tab, "select_model") as select:
                result = self.r.tools.call("select_detector", dict(slot="A", label=public_label(target)))
                self.assertFalse(result["isError"])
                self.assertTrue(json.loads(result["content"][0]["text"])["already_selected"])
                self.assertTrue(self.r.tools.call("select_detector", dict(slot="B", label=public_label(target)))["isError"])
                select.assert_not_called()
            check("Which detector is actually loaded? Is there a second one? Check the application",
                  "hBN", "CNN", "No second detector")
            self.say("Suggest a cat name.", paired=True)
            self.assertFalse(bridge.local_turn)
            check("Back to the microscope: which port and detector are active, and has anything moved",
                  "COM3", "hBN", "No moves acknowledged")
            self.assertEqual(self.serial.call_count, 1)
            self.assertFalse(self.port.writes)
            mc = self.stage.motion_controller
            mc.move_x(1, speed=.4)
            mc.move_x(-1, speed=.4)
            check("Has the stage moved?", "acknowledged movement")
            mc.disconnect()
            check("What port and detector are active? Has anything moved?", "unknown", "hBN")
            self.assertEqual(self.serial.call_count, 1)

    def test_split_instrument_readings_and_interruption(self):
        with ExitStack() as session:
            self.fresh_window(session)
            self.say("Move the stage up", paired=True)
            self.wait(lambda: any('"done"' in m for m in self.messages))
            b = self.r.browser_voice
            self.messages.clear()
            self.say("Load the thin hexagonal boron nitride detector at five times.", paired=True)
            self.assertTrue(b.reading_timer.isActive())
            self.say("Use the Contours CNN model.", paired=True)
            self.assertIsNone(b.menu_prompt)
            self.wait(lambda: any('"done"' in m for m in self.messages))
            self.assertEqual(len([m for m in self.messages if '"done"' in m]), 1)
            self.assertIn("CNN", "".join(self.messages))
            for first, next_part, required in (
                    ("Are you sure it's on COM3", "Which port does the app actually show", ["COM3"]),
                    ("Which detector is actually loaded", "? Is there a second one? Check the application",
                     ["Primary detector", "No second detector"]),
                    ("Back to the microscope: which port and detector are active", "? Has anything moved",
                     ["COM3", "Primary detector", "No moves acknowledged"])):
                self.messages.clear()
                for part in (first, next_part):
                    self.say(part, paired=True)
                    QTest.qWait(30)
                    self.assertTrue(b.reading_timer.isActive())
                    self.assertFalse(any('"done"' in m for m in self.messages))
                b.flush_readings()
                self.wait(lambda: any('"done"' in m for m in self.messages))
                replies = [json.loads(m)["done"] for m in self.messages if '"done"' in m]
                self.assertEqual(len(replies), 1)
                for term in required:
                    self.assertEqual(replies[0].count(term), 1)
            for interruption in ("Stop", "Tell me a joke", "gap"):
                self.say("Which port is active?", paired=True)
                if interruption == "gap":
                    b.receive(b.page, "listening-gap")
                else:
                    self.say(interruption, paired=True)
                self.assertFalse(b.reading_timer.isActive())
                self.assertFalse(b.readings)
            self.assertFalse(self.port.writes)

    def test_delayed_status_followup_reads_current_state(self):
        with ExitStack() as session:
            self.fresh_window(session)
            b = self.r.browser_voice
            eye = self.p.host.A_Eye_Tab
            eye.select_model(starter_path("bn-thin-5x"))
            clock = session.enter_context(patch("flake_searcher.browser_voice.monotonic"))
            clock.return_value = 344.73
            self.say("Which detector is actually loaded? Is there a second one?", paired=True)
            self.assertTrue(b.reading_timer.isActive())
            item = dict(id=str(next(self.ids)), realtimeSessionId="call",
                        type="transcriptSegment", role="user", text="")
            self.r.audio_event("item/started", dict(threadId=self.r.thread, item=item))
            self.assertFalse(b.reading_timer.isActive())
            from flake_searcher.library import example_path
            eye.select_model(example_path("gr-monolayer-100x", "Contours-CNN"))
            clock.return_value = 352.27
            item["text"] = "Check the application."
            self.r.audio_event("item/completed", dict(threadId=self.r.thread, item=item))
            self.assertTrue(b.local_turn)
            self.say("I'll verify the active detector.", "assistant", paired=True)
            b.flush_readings()
            self.wait(lambda: any('"done"' in m for m in self.messages))
            replies = [json.loads(m)["done"] for m in self.messages if '"done"' in m]
            self.assertEqual(replies, [self.v.workflow.detector_status()])
            self.assertIn("100×", replies[0])
            # Playback has finished. A later check still has a subject, but
            # an unrelated sentence, mute or Stop must forget it.
            for interruption in ("Suggest a cat name.", "Stop", "mute"):
                clock.return_value += 90
                self.say("Is there a second one?", paired=True)
                self.assertTrue(b.local_turn)
                if interruption == "mute":
                    b.set_output(False)
                else:
                    self.say(interruption, paired=True)
                self.say("Are you sure?", paired=True)
                self.assertFalse(b.local_turn)
                self.say("Which detector is active?", paired=True)
            self.serial.assert_not_called()

    def test_delegated_choice_readback_and_manual_change(self):
        from flake_searcher.library import example_path, public_label
        with ExitStack() as session:
            self.fresh_window(session)
            first = example_path("gr-monolayer-100x", "Contours-CNN")
            other = starter_path("bn-thin-5x")
            eye = self.p.host.A_Eye_Tab
            # Delegate a paraphrase to the real app tool boundary. No local detector syntax.
            self.say("For today's monolayer graphene, put the hundred times convolutional one in charge")
            result = self.r.tools.call("select_detector", dict(label=public_label(first), slot="A"))
            self.assertFalse(result["isError"], result)
            self.assertTrue(json.loads(result["content"][0]["text"])["applied"])
            self.assertEqual(eye.pipeline.active_path, first)
            self.assertIsNone(self.v.workflow.choice)
            self.assertFalse(self.instrument()["detector_review"])
            eye.select_model(other)
            self.assertEqual(self.instrument()["detectors"]["slots"]["A"]["label"], public_label(other))
            self.say("Stop")
            self.r.tools.call("select_detector", dict(label=public_label(first), slot="A"))
            self.assertEqual(eye.pipeline.active_path, other)
            self.assertFalse(self.port.writes)

    def test_review_questions_then_change_or_cancel(self):
        from flake_searcher.library import public_label
        with ExitStack() as session:
            self.fresh_window(session)
            self.v.level.setCurrentIndex(0)
            target = starter_path("bn-thin-5x")
            pipe = self.p.host.A_Eye_Tab.pipeline
            for cancel in (True, False):
                self.say("Load thin hBN five times")
                self.say("And also what do you mean slot A")
                self.assertEqual(self.instrument()["detector_review"]["detector"], public_label(target))
                self.assertIsNone(pipe.active_path)
                if cancel:
                    self.say("Cancel")
                self.say("Use that detector")
                self.assertEqual(pipe.active_path, None if cancel else target)
                self.assertIsNone(self.instrument()["detector_review"])

    def test_noisy_detector_name_retains_filters_without_guessing(self):
        from flake_searcher.library import example_path
        with ExitStack() as session:
            self.fresh_window(session)
            pipe = self.p.host.A_Eye_Tab.pipeline
            request = ("I want to scan Load the thin hexagonal boron nitride detector at five times. "
                       "Use the Basler Conure CNN model")
            self.say(request, paired=True)
            self.assertIsNone(pipe.active_path)
            self.assertTrue(self.r.browser_voice.local_turn)
            self.assertIn("Contours CNN", self.p.log.toPlainText().splitlines()[-1])
            self.assertIsNotNone(self.v.workflow.current_choice())
            self.say("Cancel", paired=True)
            self.assertIsNone(self.v.workflow.current_choice())
            self.say(request.replace("Basler Conure", "my custom"), paired=True)
            self.assertIsNone(self.v.workflow.current_choice())
            self.assertIsNone(pipe.active_path)
            self.say(request, paired=True)
            self.say("Just the CNN", paired=True)
            self.assertEqual(pipe.active_path, example_path("bn-thin-5x", "Contours-CNN"))
            self.assertIsNone(pipe.second_path)
            self.assertFalse(self.scan.worker)
            self.assertFalse(self.port.writes)

    def test_goal_corrections_and_topic_changes(self):
        from flake_searcher.library import example_path
        with ExitStack() as session:
            self.fresh_window(session)
            pipe = self.p.host.A_Eye_Tab.pipeline
            for phrase in ("Can we search for graphene today?", "Show yesterday's scans",
                           "CNN at 5x", "Don't load thin hBN 5x CNN", "What if we use hBN?",
                           "Can we look for graphene?", "monolayer", "five times"):
                self.say(phrase)
                self.assertIsNone(pipe.active_path)
            self.say("Actually 100x, use the CNN")
            self.assertEqual(pipe.active_path, example_path("gr-monolayer-100x", "Contours-CNN"))
            self.assertFalse(self.port.writes)

    def test_direction_check_conversation(self):
        with ExitStack() as session:
            self.fresh_window(session)
            for axis in "xy":
                getattr(self.stage, axis+"_angle_bx").setValue(6000)
                getattr(self.stage, axis+"_speed_bx").setValue(.4)
            self.port.delay = 0
            texture = np.random.default_rng(84).integers(30, 225, (240, 320, 3), dtype=np.uint8)
            frames = []

            def camera():
                stage = self.stage.motion_controller
                x, y = stage.get_x(), stage.get_y()
                frames.append((x, y))
                return np.roll(texture, (y//25, -x//25), axis=(0, 1))

            self.p.host.image_frame_manager.get_screenshot = camera
            self.p.call_speak.setChecked(True)
            self.say("move the stage up", paired=True)
            self.assertEqual(self.instrument()["stage"]["verified_port"], "COM3")
            self.assertFalse(self.v.spoken.pending)
            self.say("set up motion to check direction", paired=True)
            review = self.v.spoken.pending
            self.assertIsNotNone(review)
            self.assertEqual(review.check.steps, (1000, 1000))
            self.assertEqual(review.check.speeds, (.4, .4))
            self.wait(lambda: sum('"receipt"' in m for m in self.messages) == 2)
            self.assertIn("X +1000", self.instrument()["voice"]["clearance"]["camera_check"])
            for phrase in ("It's been a minute, I see nothing", "go up", "the stage!!!",
                           "default testing please", "6000", "yes", "yes", "I said yes", "why!"):
                self.messages.clear()
                self.say(phrase, paired=True)
                self.assertIs(self.v.spoken.pending, review)
                self.assertTrue(self.r.browser_voice.local_turn, phrase)
                self.wait(lambda: any('"receipt"' in m for m in self.messages))
                speech = [m["done"] for m in map(json.loads, self.messages) if m.get("receipt")]
                self.assertEqual(len(speech), 1, phrase)
                self.assertIn("The path is clear", speech[0])
                self.assertFalse(self.port.writes)
                self.assertFalse(frames)
            self.say("The path is clear", role="assistant", paired=True)
            self.assertFalse(self.port.writes)
            self.say("Yes, the path is clear?", paired=True)
            self.say("Yes, the path is clear, but wait", paired=True)
            self.assertFalse(self.port.writes)
            self.say("Yes, the path is clear.", paired=True)
            self.idle()
            self.assertEqual(self.p.axes.active(), Axes("right", "up"))
            self.assertEqual(frames, [(0, 0)] + [(1000, 0)]*3 + [(1000, 1000)]*2)
            self.assertEqual(self.port.writes, ["S 195", "X 100"]*10 + ["S 195", "Y 100"]*10)
            self.assertIsNone(self.v.spoken.pending)
            self.assertTrue(self.r.browser_voice.live)

    def test_native_speaker_and_local_controls_share_one_call(self):
        with ExitStack() as session:
            self.fresh_window(session)
            b, r, rpc = self.r.browser_voice, self.r, self.voice.rpc
            self.assertTrue(b.direct and b.managed and self.p.call_speak.isChecked())
            params = next(call.kwargs for call in rpc.call_args_list
                          if call.args[1] == "thread/realtime/start")
            self.assertNotIn("clientManagedHandoffs", params)
            self.assertTrue(b.speaker.sent)
            self.assertTrue(next(c.kwargs["clientManagedHandoffs"] for c in rpc.call_args_list
                                 if c.args[0] == "speaker-start"))
            r.from_codex(dict(method="thread/realtime/transcript/done",
                              params=dict(threadId="speaker", role="user", text="Move the stage up")))
            self.assertNotIn("Move the stage up", self.p.log.toPlainText())
            self.assertFalse(params["delegationAckFiller"])
            self.assertEqual(params["transport"]["type"], "webrtc")
            self.wait(lambda: any('"muted": false' in m for m in self.messages))

            def event(method, **kwargs):
                r.from_codex(dict(method=method, params=dict(threadId=r.thread, **kwargs)))

            def answer(key, words, phase="final_answer"):
                event("item/completed", turnId=key, item=dict(type="agentMessage", text=words, phase=phase))

            def spoken():
                return [json.loads(c.kwargs["text"].removeprefix(READ)) for c in rpc.call_args_list
                        if c.args[1] == "thread/realtime/appendText"]

            self.say("What is a good cat name?", paired=True)
            event("turn/started", turn={"id": "cat"})
            answer("cat", "Thinking out loud", "commentary")
            answer("cat", "Pixel.")
            answer("cat", "Duplicate.")
            event("turn/completed", turn={"id": "cat", "status": "completed"})
            self.assertEqual(spoken(), [])
            self.say("Pixel.", "assistant", paired=True)
            self.assertEqual(rpc.call_args.kwargs["threadId"], "speaker")
            self.assertEqual(spoken(), ["Pixel."])
            self.say("What is Raman scattering?", paired=True)
            event("turn/started", turn={"id": "late"})
            self.say("Move the stage up", paired=True)
            answer("late", "This answer was interrupted.")
            self.wait(lambda: len(spoken()) >= 2)
            self.assertIn("COM3", spoken()[1])
            event("turn/completed", turn={"id": "late", "status": "completed"})
            event("turn/started", turn={"id": "move"})
            answer("move", "Moving the stage up.")
            self.assertEqual(len(spoken()), 2)
            self.assertFalse(self.port.writes)
            self.assertIs(r.browser_voice, b)
            self.voice.speak.assert_not_called()

    def test_native_setup_interruptions_in_each_control_strategy(self):
        for mode in "BCD":
            with self.subTest(mode=mode), ExitStack() as session:
                self.fresh_window(session, strategy=mode)
                b = self.r.browser_voice
                self.assertTrue(b.speaker.sent and b.managed)
                self.say("Move the stage up", paired=True)
                self.say("Set up motion to check direction", paired=True)
                self.assertTrue(self.v.spoken.current())
                self.voice.rpc.reset_mock()
                self.say("  ", paired=True)
                self.say("Got it, moving the stage up.", role="assistant", paired=True)
                # Neither a speaker event nor a delayed action from the
                # listening model can respond to the operator's challenge.
                self.r.from_codex(dict(method="thread/realtime/transcript/done", params=dict(
                    threadId="speaker", role="user", text="The path is clear")))
                self.assertTrue(self.v.spoken.current())
                self.assertFalse(self.voice.rpc.called)
                b.receive(b.page, "listening-gap")
                b.receive(b.page, "listening-resumed")
                self.say("The path is clear", paired=True)
                self.assertFalse(self.v.spoken.current())
                self.assertFalse(self.v.scope)
                self.say("Check directions", paired=True)
                self.assertTrue(self.v.spoken.current())
                self.say("Cancel", paired=True)
                self.assertFalse(self.v.spoken.current())
                self.assertFalse(self.port.writes)
                receipts = [c.kwargs for c in self.voice.rpc.call_args_list
                            if c.args[1] == "thread/realtime/appendText"]
                self.assertTrue(receipts)
                self.assertEqual({c["threadId"] for c in receipts}, {"speaker"})
                self.assertNotIn("Got it, moving", str(receipts))
                self.assertTrue(b.live)

    def test_live_reply_ownership_across_turns(self):
        # Exercise the panel and the actual loopback playback channel, including
        # a late answer which straddles a new question and an interrupted call.
        with ExitStack() as session:
            self.fresh_window(session)
            b, r = self.r.browser_voice, self.r
            self.p.call_speak.setChecked(True)
            self.assertIn(b"const managed=true", b.html)
            def output():
                return [json.loads(m)["done"] for m in self.messages if '"done"' in m]
            def stale():
                r.audio_event("transcript/delta", dict(role="assistant", delta="Stray progress"))
                self.assertNotIn("Stray progress", self.p.log.toPlainText())
                self.say("Stray progress reported.", "assistant", paired=True)
            stale()
            for n, text in enumerate(("Move the stage up", "Set up motion to check direction",
                                      "Default testing please", "Yes", "I said yes", "Why?", "Cancel"), 1):
                self.say(text, paired=True)
                stale()
                self.wait(lambda: len(output()) == n)
                self.assertTrue(b.local_turn)
                self.assertFalse(self.port.writes)
            item = dict(type="transcriptSegment", id="stale", role="assistant", realtimeSessionId="call")
            r.audio_event("item/started", dict(item=item))
            self.say("What is Raman scattering?", paired=True)
            r.audio_event("item/completed", dict(item=dict(item, text="Stray progress from a prior request.")))
            self.say("It is inelastic scattering.", "assistant", paired=True)
            self.wait(lambda: "It is inelastic scattering." in output())
            self.assertFalse(b.local_turn)
            self.say("Stop", paired=True)
            stale()
            self.say("What does hBN mean?", paired=True)
            b.receive(b.page, "listening-gap")
            stale()
            b.receive(b.page, "listening-resumed")
            stale()
            self.say("What does hBN mean?", paired=True)
            self.say("Hexagonal boron nitride.", "assistant", paired=True)
            self.wait(lambda: "Hexagonal boron nitride." in output())
            self.assertNotIn("Stray progress", self.p.log.toPlainText())
            self.assertNotIn("Stray progress", str(output()))
            self.assertIn("COM3", output()[0])
            self.assertEqual(output().count("It is inelastic scattering."), 1)
            self.say("Could you move the stage left?", paired=True)
            stale()
            self.wait(lambda: "check directions" in output()[-1])
            self.assertIn("No move queued", output()[-1])
            self.serial.assert_called_once()
            self.assertIsNone(self.v.spoken.pending)
            self.assertNotIn("Stray progress", self.p.log.toPlainText())
            spoken = [json.loads(call.kwargs["text"].removeprefix(READ)) for call in self.voice.rpc.call_args_list
                      if call.args[1] == "thread/realtime/appendText"]
            self.assertEqual(spoken, output())
            self.assertFalse(self.port.writes)

    def test_timed_direction_followups_after_expiry(self):
        # Replay the transcript spacing observed on Windows, including the
        # operator's minute-long wait. Advance only the review clocks.
        from time import monotonic
        with ExitStack() as session:
            self.fresh_window(session)
            self.p.call_speak.setChecked(True)
            now = monotonic()
            for module in ("spoken_setup", "voice_motion"):
                session.enter_context(patch(f"flake_searcher.{module}.monotonic", new=lambda: now))
            for axis in "xy":
                getattr(self.stage, axis + "_angle_bx").setValue(6000)
                getattr(self.stage, axis + "_speed_bx").setValue(.4)
            turns = [
                ("Move the stage up", 29.6), ("Set up motion to check direction", 60.1),
                ("It has been one minute. I see nothing", 20.1), ("Go up", 18), ("The stage", 17),
                ("Default testing, please", 28.8), ("Six thousand", 27.1),
                ("Yes", 18.9), ("Yes", 18.3), ("I said yes", 24), ("Why", 18.2),
            ]
            for n, (words, delay) in enumerate(turns, 1):
                self.v.refresh()
                self.say(words, paired=True)
                self.assertTrue(self.r.browser_voice.local_turn, words)
                self.assertEqual(bool(self.v.spoken.current()), 2 <= n <= 6)
                if n in (1, 2, 7):
                    original = self.v.spoken.pending
                    reply = self.r.tools.call("preview_voice_setup", {"measure": True})
                    self.assertFalse(reply["isError"], reply)
                    reading = json.loads(reply["content"][0]["text"])
                    self.assertFalse(reading["created"] or reading["executed"])
                    self.assertEqual(reading["preview"], n == 2)
                    self.assertIs(original, self.v.spoken.pending)
                    # In the live Windows run the model also requested these tools
                    # after the app had consumed the operator's final transcript.
                    # Exercise the real dispatcher without the live harness allowlist.
                    for tool, args in (("move_stage", {"direction": "up", "steps": 6000}),
                                       ("calibrate_axes", {"x_steps": 1000, "y_steps": 1000})):
                        denied = self.r.tools.call(tool, args)
                        self.assertTrue(denied["isError"], denied)
                        self.assertIn("handled this turn locally", denied["content"][0]["text"])
                        self.assertIs(original, self.v.spoken.pending)
                        self.assertIsNone(self.p.axes.describe_draft())
                        self.assertFalse(self.p.travel.active or self.v.checking)
                if n >= 7:
                    self.assertFalse(self.instrument()["voice"]["clearance"]["pending"])
                    self.assertNotIn("The path is clear", self.p.log.toPlainText().splitlines()[-1])
                self.assertFalse(self.port.writes)
                now += delay
            self.assertIn("two-minute review expired", self.p.log.toPlainText().splitlines()[-1])
            self.say("The path is clear", paired=True)
            self.assertFalse(self.port.writes)
            self.assertIsNone(self.v.scope)
            self.say("Tell me about graphene", paired=True)
            self.assertFalse(self.r.browser_voice.local_turn)
            self.say("Yes", paired=True)
            self.assertFalse(self.r.browser_voice.local_turn)
            self.say("Check directions", paired=True)
            self.assertTrue(self.v.spoken.current())
            self.say("Cancel", paired=True)
            self.assertFalse(self.port.writes)

    def test_connection_prompts_are_actionable(self):
        with ExitStack() as session:
            self.fresh_window(session)
            self.p.call_speak.setChecked(True)
            self.say("move the stage left", paired=True)
            panel = self.p.log.toPlainText().splitlines()[-1]
            self.wait(lambda: any('"receipt"' in m for m in self.messages))
            audio = next(json.loads(m)["done"] for m in self.messages if '"receipt"' in m)
            for phrase in (panel.split("Say ")[-1].split(".")[0], audio.split("Say ")[-1],
                           "Could you check the direction of the motors?", "test stage direction",
                           "Please set up motion and verify the directions"):
                self.say(phrase, paired=True)
                self.assertTrue(self.v.spoken.current(), phrase)
                self.say("Cancel", paired=True)
                self.assertIsNone(self.v.spoken.pending)
            for phrase in ("Don't check directions", "Set up motion and move up",
                           "What happens if I set up motion?", "The path is clear"):
                self.say(phrase, paired=True)
                self.assertIsNone(self.v.spoken.pending, phrase)
            self.assertFalse(self.port.writes)
