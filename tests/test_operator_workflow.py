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
from unittest.mock import Mock, patch

import numpy as np
from PyQt5.QtCore import QUrl
from PyQt5.QtTest import QTest
from PyQt5.QtWebSockets import QWebSocket

import flake_searcher
from flake_searcher.agent_port import BANNER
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
        peer.connected.connect(lambda: peer.sendTextMessage(b.token))
        peer.open(QUrl(f"ws://127.0.0.1:{b.ws.serverPort()}"))
        self.voice.wait(lambda: messages)
        peer.sendTextMessage("v=0\r\nmock")
        self.voice.wait(lambda: self.voice.rpc.called)
        self.assertIn("stage", self.voice.rpc.call_args.kwargs["prompt"].lower())
        r.audio_event("started", dict(version="v3", realtimeSessionId="call"))
        r.audio_event("sdp", dict(sdp="fake"))
        self.voice.wait(lambda: len(messages) == 2)
        peer.sendTextMessage("live")
        self.voice.wait(lambda: b.live)

    def fresh_window(self, session):
        self.session = session
        self.voice = browser.LiveVoiceTest()
        session.callback(self.voice.doCleanups)
        self.voice.setUp()
        self.p, self.r = self.voice.p, self.voice.r
        p = self.p
        self.ids = count()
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

    def say(self, text, role="user"):
        item = dict(id=str(next(self.ids)), realtimeSessionId="call", type="transcriptSegment",
                    role=role, text=text)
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

    def setup_motion(self):
        self.say("Set up motion with 10000 steps")
        self.say("The path is clear")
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
            eye.select_model(starter_path("bn-thin-5x"))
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
            if self.restarted_after_stop:
                # Normal user action to start another call, with the provider handshake stubbed.
                self.r.thread, self.r.active = "fixture", True
                self.r.identity, self.r.proc = self.r.current(), Mock()
                self.open_call()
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
