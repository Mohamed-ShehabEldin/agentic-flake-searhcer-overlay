"""Final speech, fake app tools and simulated serial. No accounts or devices."""
from dataclasses import replace
from time import monotonic
from unittest import TestCase
from unittest.mock import patch, Mock
import numpy as np
from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

import test_native_runtime
import flake_searcher
from flake_searcher.browser_voice import BrowserVoice
from flake_searcher.library import bundled_detectors, starter_path
from flake_searcher.motion_controller import MotionBusyError
from flake_searcher.stage_map import Axes
from flake_searcher.voice_motion import approval


class VoiceMotionTest(TestCase):
    def setUp(self):
        native = test_native_runtime.NativeTests()
        self.addCleanup(native.doCleanups)
        native.setUp()
        self.tools = native.begin()
        self.r, self.p, self.t = native.runtime, native.p, native.t
        self.v, self.mc = self.p.voice_motion, self.t.mc
        self.p.axes.binding, self.p.axes.mapping = self.mc.connection_id, Axes("right", "up")
        self.r.realtime, self.r.busy = True, False
        self.p.voice.waveform = "browser"
        self.bridge = self.r.browser_voice = BrowserVoice(self.r)
        self.bridge.speech = self.bridge.live = True
        self.bridge.page = Mock()
        self.p.hands_free.blockSignals(True)
        self.p.hands_free.setChecked(True)
        self.p.hands_free.blockSignals(False)
        self.rgb = (130, 65, 75)
        self.frame = np.full((100, 140, 3), self.rgb, np.uint8)
        self.t.window.image_frame_manager.get_screenshot = Mock(return_value=self.frame)

    def arm(self, limit=12000):
        self.v.arm([limit]*4, self.rgb)
        self.assertTrue(self.v.valid())

    def propose(self, name="move_stage", **kwargs):
        self.r.busy = True
        result = self.tools.call(name, kwargs or dict(direction="left"))
        self.assertFalse(result["isError"], result)
        self.r.done("Check the proposal.")
        self.p.refresh()
        return self.v.code

    def confirm(self):
        code = self.v.code
        self.assertTrue(code, self.v.notice.text())
        with patch.object(self.r, "ask") as ask:
            self.bridge.heard("Approve " + " ".join(code) + ".")
            ask.assert_not_called()
        self.assertIsNone(self.v.code)
        return code

    def test_setup_with_chip_and_local_approval(self):
        def fill():
            dialog = QApplication.activeModalWidget()
            dialog.distances[0].setValue(55)
            QTest.mouseClick(dialog.image, Qt.LeftButton)
            dialog.confirm.setChecked(True)
            dialog.enable.click()
        self.v.level.setCurrentIndex(0)
        QTimer.singleShot(20, fill)
        self.v.setup()
        self.assertEqual(self.v.rgb, self.rgb)
        self.assertEqual(self.v.scope.low, (-55, 0))
        self.assertIsNone(self.propose(direction="up"))
        self.propose()
        self.assertEqual(self.mc.ser.writes, [])
        code = self.confirm()
        self.t.wait()
        self.assertEqual(self.mc.get_x(), -5)
        self.bridge.heard("approve "+code)
        self.assertEqual(self.mc.get_x(), -5)
        self.p.hands_free.setChecked(False)
        self.assertFalse(self.v.valid())

    def test_no_approval_from_tools_partial_wrong_or_replayed_speech(self):
        self.assertEqual(approval("Approve one four zero nine."), "1409")
        for words in ("don't approve 1234", "yes", "approve 123", "approve 1234 and go"):
            self.assertIsNone(approval(words))
        self.assertIsNone(self.propose())
        self.arm()
        code = self.propose()
        self.assertTrue(code)
        self.p.preview_speech("approve "+code)
        self.assertNotIn("approve "+code, self.p.log.toPlainText().casefold())
        self.assertIsNone(self.p.travel.active)
        self.bridge.heard("approve 0000")
        self.assertIsNone(self.p.pending)
        self.assertNotEqual(self.propose(), code)
        self.bridge.heard("approve "+code)
        self.assertEqual(self.mc.ser.writes, [])

    def test_disconnect_deadline_and_state_change(self):
        self.arm()
        code = self.propose()
        self.mc.revision += 1
        self.bridge.heard("approve "+code)
        code = self.propose()
        self.v.scope = replace(self.v.scope, deadline=monotonic()-1)
        self.bridge.heard("approve "+code)
        self.v.refresh()
        self.assertIsNone(self.v.scope)
        self.arm()
        code = self.propose()
        self.mc.connection_id = object()
        self.bridge.heard("approve "+code)
        self.assertEqual(self.mc.ser.writes, [])

    def test_route_guard_even_during_speed_reply(self):
        self.arm()
        permit = self.v.scope.restrict((0, 0), (10, 0))
        owner = Mock(voice_permit=permit, motion_cancelled=lambda: False, search_increment=None)
        self.assertTrue(self.mc.acquire_exclusive(owner))
        try:
            for axis, steps in (("Y", 1), ("X", -1), ("X", 11)):
                with self.assertRaises(MotionBusyError):
                    self.mc._move(axis, steps, .04, owner)
            self.assertEqual(self.mc.ser.writes, [])
            speed = self.mc._set_speed_locked
            def interrupt(*args):
                speed(*args)
                permit.revoked.set()
            with patch.object(self.mc, "_set_speed_locked", interrupt), self.assertRaises(MotionBusyError):
                self.mc.move_x(5, speed=.04, owner=owner)
            self.assertEqual(self.mc.ser.writes, ["S 1953"])
            self.assertTrue(self.mc.is_position_valid())
        finally:
            self.mc.release_exclusive(owner)

    def test_sustained_leg_swapped_axes_and_zero(self):
        self.arm(53)
        self.p.axes.mapping = Axes("down", "left")
        self.v.refresh()
        self.assertIsNone(self.v.scope)
        self.arm(53)
        self.propose("preview_leg", direction="right", steps=0)
        self.confirm()
        self.t.wait()
        self.assertEqual(self.mc.get_y(), -53)
        self.propose("preview_position", x=0, y=0)
        self.confirm()
        self.t.wait()
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (0, 0))

    def test_grid_row_and_scan_start(self):
        self.arm()
        self.propose("edit_scan", mode="grid", columns="3", rows="1", detector="photos")
        self.confirm()
        self.t.wait()
        self.assertEqual(self.t.scan.scan_counts["positions"], 3)
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (10, 0))
        self.propose("controls", action="origin", detail="")
        self.confirm()
        self.t.wait()
        self.assertEqual(self.mc.get_x(), 0)

    def test_browser_status_during_scan_and_recovery_through_playback(self):
        import json
        from pathlib import Path
        from PyQt5.QtQml import QJSEngine

        # Drive the production page from a simulated recognizer and the actual
        # Python bridge. A test sink receives speech without playing it aloud.
        page = (Path(flake_searcher.__file__).parent / "ui/voice.html").read_text(encoding="utf-8")
        engine = QJSEngine()
        def js(source):
            value = engine.evaluate(source)
            self.assertFalse(value.isError(), value.toString())
            return value.toString()

        js("""
            var closed=false, unlock={hidden:true}, pc, stream, language={value:"en-US"}, voices={}, navigator={},
                document={querySelector(){return {}}}, window={addEventListener(){}},
                start={},end={},alt={},browser={},info={},statusLine={},words={textContent:""},route={},stopStage={},audio={},
                sent=[],played=[],timers=[],socket={readyState:1,send(x){sent.push(x)},close(){}},
                speechSynthesis={getVoices(){return [{lang:"en-US",name:"Local",localService:true}]},
                    speak(u){played.push(u.text);u.onstart();u.onend()},cancel(){}};
            function SpeechSynthesisUtterance(text){this.text=text}
            function setTimeout(f){timers.push(f);return timers.length}
            function clearTimeout(i){if(i)timers[i-1]=null}
            function Recognition(){this.start=()=>this.onstart();this.abort=()=>{}}
            function request(text){
                let result=[{transcript:text}];result.isFinal=true;
                speech.onresult({resultIndex:0,results:[result]});timers.pop()();
            }
        """ + page[page.index("let preferred="):page.index("function caption(")] + """
            function reconnect(){speech.onend();timers.filter(Boolean)[0]()}
            announced=true;listen();sent=[];
        """)
        def deliver(text):
            payload = json.loads(text)
            if "turn" in payload:
                js("reply("+text+");")
        self.bridge.page.sendTextMessage.side_effect = deliver
        def transmit(source):
            js(source)
            while js("sent.length") != "0":
                self.bridge.receive(self.bridge.page, js("sent.shift()"))

        self.arm()
        self.propose("edit_scan", mode="grid", columns="3", rows="1", detector="photos")
        self.confirm()
        self.assertIsNotNone(self.t.scan.worker)
        transmit('request("scan status")')
        self.t.wait()
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (10, 0))
        self.assertIn("fields checked", js('played.join(" ")'))
        transmit('reconnect()')
        self.assertFalse(self.v.scope)
        self.assertFalse(self.bridge.reconnecting)
        transmit('request("read scan results")')
        self.assertIn("3 fields checked", js('played.join(" ")'))
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (10, 0))
        # On Windows, verify that the actual text sent to the speech queue
        # produces non-silent PCM through a local installed system voice.
        import sys
        if sys.platform == "win32":
            import subprocess
            command = """
                $ErrorActionPreference = "Stop"
                Add-Type -AssemblyName System.Speech
                $speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
                $samples = New-Object System.IO.MemoryStream
                try {
                    $speaker.SetOutputToAudioStream($samples,
                        [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
                            16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
                            [System.Speech.AudioFormat.AudioChannel]::Mono))
                    $speaker.Speak([Console]::In.ReadToEnd())
                    $speaker.SetOutputToNull()
                    [Console]::Write([Convert]::ToBase64String($samples.ToArray()))
                } finally { $speaker.Dispose(); $samples.Dispose() }
            """
            import base64
            audio = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                   input=js('played.join(" ")'), capture_output=True, text=True,
                                   check=True, timeout=30)
            samples = np.frombuffer(base64.b64decode(audio.stdout), dtype="<i2")
            self.assertGreater(len(samples), 1600)
            self.assertGreater(np.ptp(samples.astype(np.int32)), 100)

    def test_smart_scans_and_single_pass(self):
        self.arm()
        for mode in ("base", "edge"):
            self.propose("edit_scan", mode="smart", boundary=mode, detector="photos")
            with patch.object(self.t.scan, "start_scan") as start:
                self.confirm()
                plan = start.call_args.kwargs["smart"]
                self.assertEqual((plan.mode, plan.overlap), (mode, 15))
                self.assertGreater(plan.height, 0)
            self.propose("controls", action="seek_"+mode, detail="")
            with patch.object(self.t.scan, "start_scan") as start:
                self.confirm()
                self.assertEqual(start.call_args.kwargs["smart"].height, 0)

    def test_changed_chip_blocks_corner(self):
        self.arm()
        self.propose("preview_boundary", target="top left")
        self.assertEqual(self.v.route.permit.low, (-12000, 0))
        self.assertEqual(self.v.route.permit.high, (0, 12000))
        self.frame[:] = (5, 5, 5)
        self.confirm()
        self.assertIsNone(self.p.travel.active)
        self.assertEqual(self.mc.ser.writes, [])

    def test_smart_return_first_and_second(self):
        self.arm()
        scan = self.t.scan
        scan.scan_start = (17, 4, 0)
        scan.scan_connection, scan.scan_controller = self.mc.connection_id, self.mc
        scan.candidates = [(12, 4, 0, 1), (18, 4, 0, 1)]
        scan.scan_counts = dict(candidate_regions=2, state='stopped', positions=4, total=4,
                                detectors=1, candidate_frames=2, errors=0)
        field = Mock(region=self.t.window.image_frame_manager.region())
        with patch("flake_searcher.smart_go.reference", return_value=field), \
             patch("flake_searcher.travel_controls.reference", return_value=field), \
             patch.object(self.p.travel.smart, "begin") as compare:
            for n, x in enumerate((12, 18), 1):
                self.propose("controls", action="smart_visit", detail=str(n))
                self.confirm()
                self.t.wait()
                self.assertEqual((self.mc.get_x(), self.mc.get_y()), (x, 4))
                self.assertEqual(compare.call_args.args[0].number, n)

    def test_browser_natural_request_and_local_only_review(self):
        self.arm()
        page = self.bridge.page
        phrase = "Could you take me back to where we zeroed these motors?"
        with patch.object(self.r, "ask") as ask:
            self.bridge.receive(page, "final "+phrase)
            ask.assert_called_once_with(phrase)
        self.mc.absolute_y = 21
        code = self.propose("preview_position", x=0, y=0)
        import json
        sent = json.loads(page.sendTextMessage.call_args.args[0])
        self.assertIn(" ".join(code), sent["routeReview"])
        self.assertNotIn(" ".join(code), self.p.log.toPlainText())
        self.bridge.receive(page, "final cancel")
        self.assertIsNone(self.v.code)
        self.assertFalse(self.mc.ser.writes)
        self.assertEqual(json.loads(page.sendTextMessage.call_args.args[0]), dict(routeReview=""))

    def test_browser_stop_revokes_permission_during_scan(self):
        self.arm()
        self.propose("edit_scan", mode="grid", columns="10", rows="1", detector="photos")
        self.confirm()
        self.assertTrue(self.t.scan.worker)
        self.bridge.receive(self.bridge.page, "stage-stop")
        self.t.wait()
        self.assertFalse(self.v.valid())
        self.assertFalse(self.mc.ser.writes)

    def test_one_chip_and_multiple_chip_turns_in_simulated_camera(self):
        first_row = []
        def camera(*args):
            x, y = self.mc.get_x(), self.mc.get_y()
            if not y:
                first_row.append(x)
            frame = self.frame.copy()
            if x >= 20 or y <= -10:
                frame[:] = 0
            elif x >= 10:
                frame[:, 95:] = 0
            return frame
        self.t.window.image_frame_manager.get_screenshot = camera
        self.arm(30)
        for mode, expected in (("edge", 10), ("base", 20)):
            first_row.clear()
            self.propose("edit_scan", mode="smart", boundary=mode, detector="photos",
                         framing="no", x_steps="10", y_steps="10", x_limit="30", y_limit="20")
            self.confirm()
            self.t.wait()
            self.assertEqual(max(first_row), expected)
            self.assertEqual((self.mc.get_x(), self.mc.get_y()), (0, -10))
            self.assertTrue(self.t.scan.scan_counts["smart"])
            self.propose("controls", action="origin", detail="")
            self.confirm()
            self.t.wait()
            self.assertEqual((self.mc.get_x(), self.mc.get_y()), (0, 0))

    def test_short_clearance_for_one_line_and_missing_camera(self):
        self.arm(60)
        self.propose("controls", action="seek_edge", detail="")
        self.assertEqual(self.v.route.chip.width, 60)
        self.t.window.image_frame_manager.get_screenshot.side_effect = OSError("no camera")
        self.confirm()
        self.assertFalse(self.mc.ser.writes)
        self.assertFalse(self.t.scan.worker)

    def test_adjustment_needs_separate_code_and_new_capture(self):
        from flake_searcher.agent_actions import state_key
        from flake_searcher.smart_go import Check
        self.arm()
        check = Check(2, Mock(), 190)
        self.p.pending = ("smart_adjust", state_key(self.t.window), monotonic()+60,
                          (check, Mock(), (4, -5), Mock()), 2)
        self.v.refresh()
        self.confirm()
        self.assertIsNotNone(self.p.travel.smart.voice_permit)
        self.assertTrue(self.p.travel.smart.ticket)
        self.assertFalse(self.mc.ser.writes)
        self.v.end()
        self.assertFalse(self.p.travel.smart.ticket)

    def test_short_followups_and_speed_ceiling(self):
        self.arm(55)
        with patch.object(self.r, "ask") as ask:
            self.bridge.heard("keep going")
            self.assertIsNone(self.p.pending)
            self.bridge.heard("left")
            first = self.v.code
            self.assertTrue(first)
            self.bridge.heard("faster")
            self.assertNotEqual(first, self.v.code)
            self.assertEqual(self.p.pending[3].speed, .05)
            self.bridge.heard("slower")
            self.assertEqual(self.p.pending[3].speed, .04)
            self.confirm()
            self.t.wait()
            self.assertEqual(self.mc.get_x(), -55)
            self.bridge.heard("keep going")
            self.assertIsNone(self.p.pending)
            ask.assert_not_called()
            self.bridge.heard("What if I just keep going?")
            ask.assert_called_once_with("What if I just keep going?")

    def test_frame_measured_with_synthetic_microscope(self):
        self.arm(70)
        texture = np.random.default_rng(94).integers(30, 225, (240, 1600, 3), dtype=np.uint8)
        def camera(*args):
            start = self.mc.get_x()*14
            return texture[:, start:start+320].copy()
        self.t.window.image_frame_manager.get_screenshot = camera
        self.propose(direction="right")
        self.confirm()
        self.t.wait()
        self.assertEqual(self.mc.get_x(), 5)
        self.bridge.heard("move by frame")
        self.assertEqual(self.p.pending[3].direction, "right")
        self.confirm()
        job = self.p.travel.active
        self.bridge.heard("slower")
        self.assertEqual(job.speed, .032)
        self.bridge.heard("faster")
        self.bridge.heard("faster")
        self.assertEqual(job.speed, .04)
        self.t.wait()
        self.assertEqual(self.mc.get_x(), 25, job.result)
        self.assertIn("One frame reached", job.result)
        self.assertEqual(self.t.scan.scan_number, 0)

    def test_frozen_frame_no_further_motion(self):
        self.arm()
        self.bridge.heard("move by frame right")
        self.confirm()
        self.t.wait()
        self.assertEqual(self.mc.get_x(), 5)
        self.assertIsNone(self.v.follow.last)

    def test_finder_saves_hits_only_on_the_way(self):
        from pathlib import Path
        self.arm(40)
        self.bridge.heard("activate flake finding and save the foudn flakes on the way")
        self.assertIsNone(self.p.pending)
        self.assertIn("Select a detector", self.p.log.toPlainText())
        pipe = self.t.window.A_Eye_Tab.pipeline
        pipe._model = Mock()
        def infer(bgr, **kwargs):
            hit = self.mc.get_x() == 10
            return None, None, dict(filtered=int(hit), regions=int(hit))
        pipe.test = Mock(side_effect=infer)
        def camera(*args):
            frame = self.frame.copy()
            x = self.mc.get_x()
            frame[0,0,0] += x
            if x >= 30:
                frame[:] = 0
            return frame
        self.t.window.image_frame_manager.get_screenshot = camera
        self.bridge.heard("activate flake finding and save the found flakes on the way")
        self.bridge.heard("scan to the end of the line")
        self.assertTrue(self.p.pending[3].scan)
        self.assertEqual(self.p.pending[3].mode, "base")
        with patch("flake_searcher.framing.progress", return_value=.43):
            self.confirm()
            self.bridge.heard("slower")
            self.assertEqual(self.t.scan.worker.speeds(), (.032, .032))
            self.bridge.heard("faster")
            self.assertEqual(self.t.scan.worker.speeds(), (.04, .04))
            self.t.wait()
        photos = list(Path(self.t.scan.scan_folder).glob("*.png"))
        self.assertEqual(len(photos), 1, self.t.scan.scan_counts)
        self.assertIn("_x10_y0", photos[0].name)
        self.assertEqual(self.mc.get_x(), 30)
        self.assertEqual(self.t.scan.candidates, [(10, 0, 0, 1)])

    def test_model_chooses_frame_tool_for_free_form_turn(self):
        self.arm()
        self.propose("preview_line", direction="up", mode="frame", detect=False)
        self.assertTrue(self.v.code)
        self.assertEqual(self.p.pending[3].mode, "frame")
        self.assertEqual(self.p.pending[3].direction, "up")
        self.assertFalse(self.mc.ser.writes)

    def test_direct_requires_exact_session_and_never_queues(self):
        self.assertTrue(self.p.host.hands_free.isChecked())
        self.v.arm([9]*4, None, direct=True, minutes=45)
        self.assertGreater(self.v.scope.deadline, monotonic()+2600)
        prefix = f"Stage {self.v.prefix} "
        with patch.object(self.r, "ask") as ask:
            for phrase in ("Stage 000 right", prefix+"don't go right", prefix+"left then right"):
                self.bridge.heard(phrase)
            self.assertFalse(self.mc.ser.writes)
            self.bridge.heard(prefix+"right")
            self.bridge.heard(prefix+"left")
            self.t.wait()
            self.assertEqual(self.mc.get_x(), 5)
            self.bridge.heard(prefix+"right")
            self.assertIsNone(self.p.travel.active)
            self.bridge.heard(prefix+"keep going")
            self.t.wait()
            self.assertEqual(self.mc.get_x(), 9)
            self.p.host.hands_free.setChecked(False)
            self.v.refresh()
            self.assertIsNone(self.v.scope)
            ask.assert_not_called()

    def test_direct_does_not_auto_approve_provider_or_override_pending(self):
        self.v.arm([12000]*4, None, direct=True)
        code = self.propose(direction="up")
        self.assertTrue(code)
        self.bridge.heard(f"Stage {self.v.prefix} right")
        self.assertFalse(self.mc.ser.writes)
        self.assertEqual(self.v.code, code)

    def prepare_auto(self, frozen=False):
        self.p.host.manual_tab.y_angle_bx.setValue(5)
        self.p.axes.binding = self.p.axes.mapping = None
        texture = np.random.default_rng(46).integers(45, 210, (240, 320, 3), dtype=np.uint8)
        def camera(*args):
            if frozen:
                return texture.copy()
            return np.roll(texture, (-4*self.mc.get_x(), 4*self.mc.get_y()), axis=(0, 1))
        self.t.window.image_frame_manager.get_screenshot = camera

    def test_auto_axes_measures_swapped_and_reversed(self):
        self.prepare_auto()
        def fill():
            dlg = QApplication.activeModalWidget()
            dlg.level.setCurrentIndex(1)
            dlg.distances[1].setValue(7)
            dlg.distances[3].setValue(7)
            dlg.confirm.setChecked(True)
            dlg.enable.click()
            if dlg.isVisible():
                dlg.reject()
        QTimer.singleShot(20, fill)
        self.v.setup()
        self.t.wait()
        self.assertEqual(self.p.axes.active(), Axes("down", "left"))
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (5,5))
        self.assertTrue(self.v.valid())
        self.assertTrue(self.v.direct)

    def test_auto_axes_no_blind_y(self):
        from flake_searcher.auto_axes import AxisCheck
        self.prepare_auto(frozen=True)
        check = AxisCheck.for_stage(self.p.host)
        self.v.arm([0, 5, 0, 3], None, check=check)
        self.assertFalse(self.mc.ser.writes)
        self.v.arm([0, 5, 0, 5], None, check=check)
        self.t.wait()
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (5,0))
        self.assertIsNone(self.p.axes.active())
        self.assertIsNone(self.v.scope)

    def test_selected_ports_only_and_stop_on_match(self):
        from flake_searcher.port_check import PortCheck
        dlg = PortCheck(self.p, {k:k for k in ("COM1","COM2","COM3","COM4")}, 250000, lambda: True)
        self.assertFalse(dlg.start.isEnabled())
        for i in (1,2,3):
            dlg.ports.item(i).setCheckState(Qt.Checked)
        with patch("flake_searcher.port_check.verified_controller", side_effect=[None, self.mc]) as check:
            QTimer.singleShot(10, dlg.start.click)
            QTimer.singleShot(2000, dlg.reject)
            self.assertTrue(dlg.exec_())
        self.assertEqual([c.args[0] for c in check.call_args_list], ["COM2","COM3"])
        self.assertIs(dlg.controller, self.mc)
        self.assertFalse(self.mc.ser.writes)

    def test_port_check_stale_choice_closes_connection(self):
        from flake_searcher.port_check import PortCheck
        current = Mock(side_effect=[True, False])
        dlg = PortCheck(self.p, {"first":"COM2","last":"COM3"}, 250000, current)
        for i in (0,1):
            dlg.ports.item(i).setCheckState(Qt.Checked)
        with patch("flake_searcher.port_check.verified_controller", return_value=self.mc) as check:
            QTimer.singleShot(10, dlg.start.click)
            QTimer.singleShot(2000, dlg.reject)
            self.assertFalse(dlg.exec_())
        check.assert_called_once_with("COM2")
        self.assertFalse(self.mc.is_connected())

    def test_direct_frame_uses_image_and_reduces_speed_near_target(self):
        self.v.arm([50]*4, None, direct=True)
        texture = np.random.default_rng(94).integers(30, 225, (240, 1600, 3), dtype=np.uint8)
        def camera(*args):
            start = self.mc.get_x()*16
            return texture[:, start:start+320].copy()
        self.t.window.image_frame_manager.get_screenshot = camera
        with patch.object(self.mc, "move_x", wraps=self.mc.move_x) as move:
            self.bridge.heard(f"Stage {self.v.prefix} move right by one frame")
            job = self.p.travel.active
            self.t.wait()
        self.assertTrue(job.ok, job.result)
        self.assertIn(self.mc.get_x(), (17,18))
        speeds = [c.kwargs["speed"] for c in move.call_args_list]
        self.assertEqual(max(speeds), .04)
        self.assertLess(speeds[-1], speeds[0])

    def test_direct_default_at_top_and_linked_limits(self):
        self.assertTrue(self.v.level.isVisible())
        self.assertEqual(self.v.level.currentIndex(), 1)
        self.assertIsNone(self.v.scope)
        self.assertEqual(self.v.level.currentText(), "Hands-free · Direct")
        self.assertLess(self.v.level.mapTo(self.p, self.v.level.rect().center()).y(), self.p.provider.y())
        from flake_searcher.voice_setup import VoiceSetup
        dialog = VoiceSetup(self.p, (0,0), self.frame)
        self.assertEqual(dialog.level.currentIndex(), 1)
        self.assertFalse(dialog.enable.isEnabled())
        dialog.link.setChecked(True)
        dialog.confirm.setChecked(True)
        dialog.distances[2].setValue(12000)
        self.assertFalse(dialog.confirm.isChecked())
        self.assertEqual([b.value() for b in dialog.distances], [12000]*4)
        dialog.reject()
        self.assertFalse(self.mc.ser.writes)

    def test_connect_by_voice_and_typing_without_opening_unrelated_ports(self):
        from types import SimpleNamespace
        stage = self.p.host.manual_tab
        usb = SimpleNamespace(device="COM3", vid=10, pid=23, serial_number="123",
                              description="Stage", hwid="fixture")
        other = SimpleNamespace(device="COM4", vid=99, pid=23, serial_number=None,
                                description="Other", hwid="other")
        stage.motion_controller = None
        with (patch("flake_searcher.port_check.list_ports.comports", return_value=[other, usb]),
              patch("flake_searcher.port_check.saved_mapping", return_value=Axes("right", "up")),
              patch("flake_searcher.port_check.verified_controller", return_value=self.mc) as check,
              patch.object(self.r, "ask") as ask):
            self.bridge.receive(self.bridge.page, "draft connect stage")
            for phrase in ("do not connect stage", "please connect stage and move up", "connect stage to"):
                self.assertFalse(self.v.request_connection(phrase, spoken=True))
            check.assert_not_called()
            self.bridge.heard("Could you please connect to the stage?")
            check.assert_called_once_with("COM3")
            self.assertIs(stage.motion_controller, self.mc)
            self.assertTrue(self.r.browser_speech)
            self.bridge.heard("Connect stage")
            self.assertEqual(check.call_count, 1)
            stage.motion_controller = None
            check.reset_mock()
            self.p.entry.setText("Connect the Arduino")
            self.p.entry.returnPressed.emit()
            check.assert_called_once_with("COM3")
            stage.motion_controller = None
            check.reset_mock()
            usb.serial_number = None
            self.p.host.tab_widget.setCurrentWidget(stage)
            self.bridge.heard("connect stage")
            self.assertIn("No unique saved USB identity", self.p.log.toPlainText())
            self.bridge.heard("connect COM seven")
            check.assert_not_called()
            self.bridge.heard("Connect COM three.")
            check.assert_called_once_with("COM3")
            self.assertIs(stage.motion_controller, self.mc)
            ask.assert_not_called()
            self.assertFalse(self.mc.ser.writes)

    def test_leaving_agent_revokes_motion_only(self):
        self.arm()
        scope = self.v.scope
        self.p.host.tab_widget.setCurrentWidget(self.p.host.ai_tab)
        self.assertTrue(scope.revoked.is_set())
        self.assertIsNone(self.v.source())
        self.assertTrue(self.r.browser_speech)
        self.assertTrue(self.p.hands_free.isChecked())
        self.assertFalse(self.mc.ser.writes)

    def test_legacy_port_only_ch340_skips_com1_and_rechecks_before_attaching(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from flake_searcher.port_check import known_stage
        stage = self.p.host.manual_tab
        stage.motion_controller = None
        usb = SimpleNamespace(device="COM3", vid=0x1a86, pid=0x7523, serial_number=None,
                              location="1-9", description="USB-SERIAL CH340")
        uart = SimpleNamespace(device="COM1", vid=None, pid=None, serial_number=None,
                               description="Communications Port")
        def mapping(key):
            return Axes("right", "up") if key=="port:COM3" else None
        with (TemporaryDirectory() as tmp,
              patch("flake_searcher.port_check.library_root", return_value=Path(tmp)),
              patch("flake_searcher.port_check.list_ports.comports", return_value=[uart,usb]) as enum,
              patch("flake_searcher.port_check.saved_mapping", side_effect=mapping),
              patch("flake_searcher.port_check.verified_controller", return_value=self.mc) as check):
            self.p.entry.setText("connect to the stage")
            self.p.entry.returnPressed.emit()
            check.assert_called_once_with("COM3")
            self.assertIs(stage.motion_controller, self.mc)
            self.assertFalse(self.mc.ser.writes)
            stage.motion_controller = None
            check.reset_mock()
            self.bridge.heard("move up")
            check.assert_called_once_with("COM3")
            self.assertIs(stage.motion_controller, self.mc)
            self.assertIn("No move queued", self.p.log.toPlainText())
            self.assertFalse(self.mc.ser.writes)
            stage.motion_controller = None
            enum.return_value = [uart,usb,usb]
            self.assertIsNone(known_stage())
            enum.return_value = [uart,usb]
            def swap(port):
                usb.location = "1-8"
                return self.mc
            check.side_effect = swap
            self.bridge.heard("Connect stage")
            self.assertIsNone(stage.motion_controller)
            self.assertFalse(self.mc.is_connected())
            self.assertEqual(check.call_count, 2)

    def test_explicit_dedicated_stage_without_serial_is_verified_each_time(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from flake_searcher.port_check import known_stage
        stage = self.p.host.manual_tab
        stage.motion_controller = None
        usb = SimpleNamespace(device="COM3", vid=10, pid=23, serial_number=None, location="1-4",
                              description="Stage", hwid="fixture")
        self.mc.com_port = "COM3"
        with (TemporaryDirectory() as tmp,
              patch("flake_searcher.port_check.library_root", return_value=Path(tmp)),
              patch("flake_searcher.port_check.list_ports.comports", return_value=[usb]),
              patch("flake_searcher.port_check.verified_controller", return_value=None) as check):
            self.bridge.heard("connect and remember COM three")
            self.assertIsNone(known_stage())
            check.return_value = self.mc
            self.bridge.heard("connect and remember COM three")
            self.assertEqual(known_stage()[0], "COM3")
            stage.motion_controller = None
            usb.location = "2-1"
            self.bridge.heard("connect stage")
            self.assertEqual(check.call_count, 2)
            usb.location = "1-4"
            self.bridge.heard("connect stage")
            self.assertEqual(check.call_count, 3)
            self.assertIs(stage.motion_controller, self.mc)
            self.bridge.heard("forget stage port")
            self.assertIsNone(known_stage())
            self.assertFalse(self.mc.ser.writes)

    def test_known_stage_requires_unique_usb_identity(self):
        from types import SimpleNamespace
        from flake_searcher.port_check import known_stage, PortCheck
        stage = SimpleNamespace(vid=10, pid=23, serial_number="123", device="COM4")
        other = SimpleNamespace(vid=10, pid=23, serial_number=None, device="COM2")
        with patch("flake_searcher.port_check.list_ports.comports") as enum, \
                patch("flake_searcher.port_check.saved_mapping", return_value=Axes("right","up")), \
                patch("flake_searcher.port_check.verified_controller", return_value=self.mc) as check:
            enum.return_value = [other]
            self.assertIsNone(known_stage())
            enum.return_value = [stage, stage]
            self.assertIsNone(known_stage())
            enum.return_value = [other, stage]
            self.assertEqual(known_stage(), ("COM4","usb:10:23:123"))
            dlg = PortCheck(self.p, {"a":"COM2","b":"COM4"}, 250000, lambda: True)
            dlg.match_saved()
            QTimer.singleShot(2000, dlg.reject)
            self.assertTrue(dlg.exec_())
            check.assert_called_once_with("COM4")
            self.assertFalse(self.mc.ser.writes)

    def test_direct_move_up_uses_local_route_only_after_setup(self):
        self.p.host.manual_tab.y_angle_bx.setValue(6000)
        self.p.host.manual_tab.y_speed_bx.setValue(.4)
        self.mc.ser.delay = .0005
        with patch.object(self.r, "ask") as ask:
            self.bridge.heard("move up")
            ask.assert_called_once_with("move up")
            ask.reset_mock()
            self.assertFalse(self.mc.ser.writes)
            self.v.arm([6000]*4, None, direct=True)
            self.bridge.heard(f"Stage {self.v.prefix}, move up")
            self.assertIsNotNone(self.p.travel.active)
            self.t.wait()
            self.assertEqual(self.mc.get_y(), 6000)
            self.assertEqual(self.mc.ser.writes, ["S 195", "Y 100"]*60)
            ask.assert_not_called()

    def test_listening_gap_preserves_conversation_but_never_rearms(self):
        self.arm()
        code = self.propose()
        b = self.bridge
        b.correction = "move up"
        with patch.object(self.r, "ask") as ask:
            b.receive(b.page, "listening-gap")
            self.assertFalse(self.v.scope)
            self.assertFalse(self.v.source())
            self.assertIsNone(b.correction)
            b.receive(b.page, "final approve " + code)
            ask.assert_not_called()
            b.receive(b.page, "listening-resumed")
            self.assertTrue(self.v.source())
            self.assertFalse(self.v.scope)
            b.receive(b.page, "final hello")
            ask.assert_called_once_with("hello")
        self.assertFalse(self.mc.ser.writes)

    def test_non_motion_direct_without_controller(self):
        hear = self.bridge.heard
        pipe = self.p.host.A_Eye_Tab.pipeline
        with patch.object(self.p.host.manual_tab, "motion_controller", None), patch.object(self.r, "ask") as ask:
            hear("Could you load thin hBN at five times please?")
            self.assertEqual(pipe.active_path, starter_path("bn-thin-5x"))
            hear("Which detector is active?")
            hear("Check focus")
            self.assertIn("Choose a textured", self.p.log.toPlainText())
            self.frame[30:60, 40:80] = (200, 150, 130)
            hear("Check focus")
            self.assertIn("Centre sharpness", self.p.log.toPlainText())
            hear("Check this view")
            self.wait_for_find()
            hear("Read the last check")
            self.assertIn("Last check found", self.p.log.toPlainText())
            hear("Scan status")
            with patch.object(self.p.host.autoscan_tab, "scan_counts", dict(
                    detectors=1, positions=4, candidate_regions=3, candidate_frames=2)):
                hear("How many flakes so far?")
                self.assertIn("3 candidate regions in 2 fields", self.p.log.toPlainText())
            hear("List detectors")
            labels = self.v.workflow.catalog[1]
            target = starter_path("gr-monolayer-5x")
            index = next(i for i, k in enumerate(labels, 1) if bundled_detectors()[k] == target)
            hear(f"Load detector {index} in slot B")
            self.assertEqual(pipe.second_path, target)
            hear("Clear detector B")
            self.assertIsNone(pipe.second_path)
            ask.assert_not_called()
            self.assertTrue(self.bridge.page.sendTextMessage.called)
            hear("What makes a good gate?")
            ask.assert_called_once_with("What makes a good gate?")
        self.assertFalse(self.mc.ser.writes)

    def wait_for_find(self):
        for _ in range(100):
            QTest.qWait(20)
            if not self.p.capture_context:
                break
        self.assertTrue(self.p.last_check, self.p.log.toPlainText())

    def test_voice_detector_cancel_stale_and_accept(self):
        self.v.level.setCurrentIndex(0)
        pipe = self.p.host.A_Eye_Tab.pipeline
        old = pipe.active_path
        with patch.object(self.r, "ask") as ask:
            for action in ("cancel", "timeout", "accept"):
                self.bridge.heard("Load monolayer graphene at 5x")
                self.assertIsNotNone(self.v.workflow.choice)
                self.assertEqual(pipe.active_path, old)
                if action == "cancel":
                    self.bridge.heard("Cancel")
                if action == "timeout":
                    self.v.workflow.choice = replace(self.v.workflow.choice, expires=0)
                self.bridge.heard("Use that detector")
            self.assertEqual(pipe.active_path, starter_path("gr-monolayer-5x"))
            ask.assert_not_called()
        self.assertFalse(self.mc.ser.writes)

    def test_model_detector_review_and_local_inspection_by_voice(self):
        pipe = self.p.host.A_Eye_Tab.pipeline
        target = starter_path("bn-thin-5x")
        label = next(k for k, v in bundled_detectors().items() if v == target)
        self.r.busy = True
        result = self.tools.call("select_detector", dict(slot="A", label=label))
        self.assertIn("voice_review", str(result))
        self.assertNotEqual(pipe.active_path, target)
        self.r.done("Review the proposed detector.")
        self.bridge.heard("Use that detector")
        self.assertEqual(pipe.active_path, target)
        self.r.busy = True
        result = self.tools.call("check_detector", {})
        self.assertFalse(result["isError"], result)
        self.wait_for_find()
        self.assertFalse(self.mc.ser.writes)

    def test_spoken_setup_check_both_motors_from_live_stage_values(self):
        self.prepare_auto()
        hear = self.bridge.heard
        stage = self.p.host.manual_tab
        stage.x_angle_bx.setValue(6)
        stage.x_speed_bx.setValue(.13)
        stage.y_angle_bx.setValue(8)
        stage.y_speed_bx.setValue(.31)
        with (patch.object(self.r, "ask") as ask,
              patch.object(self.mc, "move_x", wraps=self.mc.move_x) as x,
              patch.object(self.mc, "move_y", wraps=self.mc.move_y) as y):
            hear("Check the motor directions with 500 steps for 20 minutes")
            proposal = self.v.spoken.pending
            self.assertEqual(proposal.check.steps, (6,8))
            self.assertEqual(proposal.check.speeds, (.13,.31))
            self.assertFalse(self.mc.ser.writes)
            self.assertNotIn("clearance "+proposal.code, self.p.log.toPlainText().casefold())
            hear("Confirm clearance " + proposal.code)
            self.t.wait()
            self.assertTrue(self.v.valid(), self.p.log.toPlainText())
            self.assertEqual(self.p.axes.active(), Axes("down","left"))
            self.assertEqual((x.call_args.kwargs["speed"], y.call_args.kwargs["speed"]), (.13,.31))
            self.assertEqual((self.mc.get_x(),self.mc.get_y()), (6,8))
            self.assertIsNone(QApplication.activeModalWidget())
            hear("Confirm clearance " + proposal.code)
            self.assertIsNone(self.p.travel.active)
            ask.assert_not_called()

    def test_wrong_stale_or_interrupted_setup_cannot_move(self):
        hear = self.bridge.heard
        with patch.object(self.r, "ask") as ask:
            for reason in ("wrong", "expired", "gap", "stage", "cancel", "stop"):
                hear("Check axes")
                setup = self.v.spoken.pending
                self.assertIsNotNone(setup)
                if reason == "expired":
                    self.v.spoken.pending = replace(setup, expires=0)
                if reason == "gap":
                    self.bridge.receive(self.bridge.page, "listening-gap")
                    self.bridge.receive(self.bridge.page, "listening-resumed")
                if reason == "stage":
                    self.p.host.manual_tab.x_angle_bx.setValue(55)
                if reason in ("cancel","stop"):
                    hear(reason)
                hear("confirm clearance " + ("0000" if reason == "wrong" else setup.code))
                self.assertIsNone(self.v.scope, reason)
                self.assertFalse(self.mc.ser.writes)
            ask.assert_not_called()

    def test_spoken_stage_edit_sample_corner_revise_scan_setting_and_cancel(self):
        hear = self.bridge.heard
        with patch.object(self.r, "ask") as ask:
            hear("Set both axes to 3,000 steps at 0.2 revolutions per second")
            stage = self.p.host.manual_tab
            self.assertEqual(stage.y_angle_bx.value(), 3000)
            self.assertEqual(stage.x_speed_bx.value(), .2)
            hear("set up motion with 12000 steps")
            hear("confirm clearance "+self.v.spoken.pending.code)
            self.assertTrue(self.v.valid())
            hear("sample bare chip at bottom right")
            self.assertEqual(self.v.rgb, self.rgb)
            hear("Find the top left corner")
            code = self.v.code
            self.assertIsNotNone(code, self.v.notice.text())
            hear("change to the right edge")
            self.assertIsNotNone(self.v.code)
            self.assertNotEqual(code, self.v.code)
            self.assertEqual(self.v.route.search.corner, "right")
            hear("cancel")
            hear("load thin hBN at five times")
            self.t.scan.overlap.setValue(21)
            hear("smart scan one chip")
            self.assertIsNotNone(self.v.code, self.p.log.toPlainText())
            self.assertEqual(self.v.route.chip.mode,"edge")
            self.assertEqual(self.v.route.chip.overlap,21)
            hear("multiple chips")
            self.assertEqual(self.v.route.chip.mode,"base")
            hear("set overlap to 18 percent")
            self.assertEqual(self.v.route.chip.overlap,18)
            hear("cancel")
            self.assertFalse(self.mc.ser.writes)
            hear("set X to 20 steps")
            self.assertIsNone(self.v.scope)
            self.assertEqual(self.p.scan_chat.fresh().dx,20)
            ask.assert_not_called()

    def test_detector_library_synonyms_and_ambiguity(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from flake_searcher.library import example_path
        hear = self.bridge.heard
        pipe = self.p.host.A_Eye_Tab.pipeline
        with (TemporaryDirectory() as tmp, patch("flake_searcher.voice_detectors.library_root",return_value=Path(tmp)),
              patch.object(self.r,"ask") as ask):
            folder = Path(tmp)/"models"
            folder.mkdir()
            hear("Oh, let's use the CNN model for thin boron nitride at 5x")
            self.assertEqual(pipe.active_path, example_path("bn-thin-5x", "Contours-CNN"))
            path = folder/"Mohamed_hBN_thin.flake.json"
            path.write_bytes(starter_path("bn-thin-5x").read_bytes())
            hear("list my models")
            self.assertEqual(self.v.workflow.catalog[1], ("Library · Mohamed_hBN_thin",))
            hear("Load Mohamed’s thin H B N model")
            self.assertEqual(pipe.active_path, path.resolve())
            other = folder/"Mohamed_hBN_thin_100x.flake.json"
            other.write_bytes(starter_path("bn-thin-100x").read_bytes())
            hear("Load Mohamed's HBN thin model")
            self.assertEqual(len(self.v.workflow.catalog[1]), 2)
            self.assertEqual(pipe.active_path, path.resolve())
            other.write_bytes(b'{}')
            hear("load number two")
            self.assertEqual(pipe.active_path, path.resolve())
            hear("load unknown model for thin HBN")
            self.assertEqual(pipe.active_path, path.resolve())
            ask.assert_not_called()

    def test_default_6000_camera_stops_after_one_clear_measurement_per_axis(self):
        stage = self.p.host.manual_tab
        self.mc.ser.delay = 0
        for a in "xy":
            getattr(stage, a+"_angle_bx").setValue(6000)
            getattr(stage, a+"_speed_bx").setValue(.4)
        texture = np.random.default_rng(84).integers(30,225,(240,320,3),dtype=np.uint8)
        shots = []
        def camera():
            x,y = self.mc.get_x(), self.mc.get_y()
            shots.append((x,y))
            return np.roll(texture,(y//25,-x//25),axis=(0,1))
        self.p.host.image_frame_manager.get_screenshot = camera
        self.bridge.heard("check directions")
        code = self.v.spoken.pending.code
        self.bridge.heard("confirm clearance "+code)
        for i in range(1200):
            if not self.p.travel.active:
                break
            QTest.qWait(25)
        self.assertIsNone(self.p.travel.active)
        self.assertEqual((self.mc.get_x(), self.mc.get_y()), (1000,1000), self.p.log.toPlainText())
        self.assertEqual(shots, [(0,0)] + [(1000,0)]*3 + [(1000,1000)]*2)
        self.assertIn("Positive X reveals right", self.p.log.toPlainText())
        self.assertIn("Positive Y reveals up", self.p.log.toPlainText())
        self.assertEqual(self.mc.ser.writes, ["S 195", "X 100"]*10 + ["S 195", "Y 100"]*10)
        self.assertEqual(self.p.axes.active(), Axes("right","up"))
        self.assertTrue(self.v.valid())
        self.assertEqual({w for w in self.mc.ser.writes if w.startswith("S ")}, {"S 195"})

    def test_spoken_regular_scan_and_return_without_click(self):
        hear = self.bridge.heard
        with patch.object(self.r, "ask") as ask:
            hear("Set up motion with 10000 steps")
            hear("Confirm clearance " + self.v.spoken.pending.code)
            hear("Regular scan three by one and photos only")
            self.assertIsNotNone(self.v.code, self.p.log.toPlainText())
            self.confirm()
            self.t.wait()
            self.assertEqual(self.t.scan.scan_counts["positions"],3)
            self.assertEqual(self.mc.get_x(),10)
            hear("Return to scan start")
            self.confirm()
            self.t.wait()
            self.assertEqual(self.mc.get_x(),0)
            ask.assert_not_called()

    def live_input(self):
        self.bridge.direct, self.bridge.speech = True, False
        self.bridge.managed = self.p.policy.mode != "A"
        if self.bridge.managed:
            from flake_searcher.live_speaker import LiveSpeaker
            self.bridge.speaker = LiveSpeaker(self.bridge, "mock")
            self.bridge.speaker.thread = "speaker"
            self.bridge.speaker.sent = True
        from itertools import count
        serial = count()
        def send(text, role="user", key=None):
            item = dict(id=key or str(next(serial)), type="transcriptSegment", role=role)
            self.r.audio_event("item/started", dict(item=item))
            self.r.audio_event("item/completed", dict(item=dict(item, text=text)))
        self.bridge.heard = send
        return send

    def test_live_setup_and_camera_mapping(self):
        self.live_input()
        self.test_spoken_setup_check_both_motors_from_live_stage_values()

    def test_live_scan_return(self):
        self.live_input()
        self.test_spoken_regular_scan_and_return_without_click()

    def test_live_detector_corner_smart_overrides(self):
        self.live_input()
        self.test_spoken_stage_edit_sample_corner_revise_scan_setting_and_cancel()

    def test_live_final_once_only_gap_and_stop(self):
        send = self.live_input()
        self.v.arm([100]*4, None, direct=True)
        words = "Stage "+self.v.prefix+" right"
        with patch.object(self.r,"rpc") as rpc:
            send(words, role="assistant")
            self.r.audio_event("transcript/done", dict(role="user", text=words))
            self.r.audio_event("item/completed", dict(item=dict(id="late", type="transcriptSegment",
                                                               role="user", text=words)))
            self.r.audio_event("transcript/delta", dict(role="user", delta=words))
            self.assertFalse(self.mc.ser.writes)
            send(words, key="final")
            self.t.wait()
            self.assertEqual(self.mc.get_x(), 5)
            send(words, key="final")
            self.assertTrue(self.tools.call("move_stage",{"direction":"right"})["isError"])
            self.assertFalse(self.p.pending)
            self.assertIsNone(self.p.travel.active)
            self.assertEqual(self.mc.get_x(), 5)
            rpc.assert_not_called()
        self.bridge.receive(self.bridge.page, "listening-gap")
        self.assertIsNone(self.v.scope)
        self.bridge.receive(self.bridge.page, "listening-resumed")
        self.assertTrue(self.r.realtime)
        send(words)
        self.assertIsNone(self.p.travel.active)
        with patch.object(self.p,"stop_scan") as stop:
            self.bridge.receive(self.bridge.page, "stage-stop")
            stop.assert_called_once()

    def test_same_live_utterances_in_all_strategies(self):
        send = self.live_input()
        p = self.p
        self.assertEqual(p.policy.mode,"B")
        for index,mode in enumerate("ABCD"):
            with self.subTest(mode=mode):
                self.v.end()
                p.policy.strategy.setCurrentIndex(index)
                if mode != "A":
                    self.arm()
                for words in ("Is right the right direction?", "لا تتحرك", "不要移动", "don't move right"):
                    send(words)
                    self.assertFalse(p.pending)
                send("move right")
                self.assertEqual(bool(self.v.code), mode in "CD",p.log.toPlainText())
                if self.v.code:
                    send("cancel")
                send("start manual search")
                send("left")
                self.assertEqual(bool(self.v.code), mode == "D")
                if self.v.code:
                    send("cancel")
                send("start manual search")
                send("let's discuss the sample")
                send("right")
                self.assertFalse(p.pending)
                self.assertFalse(self.mc.ser.writes)
                send("mute replies")
                self.assertFalse(p.call_speak.isChecked())
                send("speak replies")
                self.assertTrue(p.call_speak.isChecked())
                self.assertTrue(self.r.realtime)

    def test_late_setup_tool_cannot_reopen_review(self):
        send = self.live_input()
        send("Check directions.")
        self.assertTrue(self.v.spoken.current())
        self.v.spoken.pending = replace(self.v.spoken.pending, expires=monotonic()-1)
        self.v.refresh()
        self.assertIsNone(self.v.spoken.pending)
        for phrase in ("", "  ", "Default testing please.", "Six thousand.", "Yes", "Why?", "Tell me a story"):
            send(phrase)
            self.tools.call("preview_voice_setup", {"measure": True})
            self.assertIsNone(self.v.spoken.pending)
            self.assertFalse(self.mc.ser.writes)
        send("Could we verify the orientation with the camera?")
        self.assertTrue(self.v.spoken.current())
        self.assertFalse(self.mc.ser.writes)

    def test_live_delegated_review_and_context(self):
        send = self.live_input()
        send("Cosa vuol dire hBN?")
        send("Boron nitride.", role="assistant")
        self.assertEqual(self.r.recent[-1]["user"], "Cosa vuol dire hBN?")
        send("Could we verify the orientation with the camera?")
        result = self.tools.call("preview_voice_setup", {"measure":True})
        self.assertFalse(result["isError"], result)
        review = self.v.spoken.pending
        self.assertTrue(review.check)
        self.assertNotIn(" ".join(review.code), str(result))
        self.assertFalse(self.mc.ser.writes)
        send("cancel")
        self.assertIsNone(self.v.spoken.pending)
        self.assertIsNone(self.v.scope)
        self.assertFalse(self.mc.ser.writes)

    def test_live_agent_and_stage_use_same_expert_rate(self):
        from types import SimpleNamespace
        send = self.live_input()
        stage = self.p.host.manual_tab
        stage.motion_controller = None
        self.mc.com_port = "COM3"
        stage.stage_rate.setCurrentIndex(1)
        port = SimpleNamespace(device="COM3", vid=0x1a86, pid=0x7523, serial_number=None,
                               location="1-9", description="USB-SERIAL CH340")
        with (patch("flake_searcher.port_check.list_ports.comports", return_value=[port]),
              patch("flake_searcher.port_check.known_stage", return_value=("COM3","fixed")),
              patch("flake_searcher.port_check.verified_controller", return_value=self.mc) as check):
            send("connect stage")
            check.assert_called_once_with("COM3", baud=250000)
            self.assertIs(stage.motion_controller, self.mc)
        stage.motion_controller = None
        with patch("flake_searcher.agent_port.verified_controller", return_value=self.mc) as verify:
            stage.connect_M_device()
            verify.assert_called_once_with("COM3", baud=250000)
        self.assertFalse(self.mc.ser.writes)

    def live_final(self, words, key=None, *, frame=False, role="user", session="call", thread="thread"):
        part = dict(role=role, text=words)
        if key:
            item = dict(id=key, realtimeSessionId=session)
            if frame:
                item.update(type="frame", channels=dict(voice_transcript=part))
            else:
                item.update(type="transcriptSegment", **part)
            method, params = "item/completed", dict(item=item)
        else:
            method, params = "transcript/done", part
        self.r.from_codex(dict(method="thread/realtime/" + method, params=dict(threadId=thread, **params)))

    def test_discovery_to_com3_on_live_final(self):
        from types import SimpleNamespace
        from tempfile import TemporaryDirectory
        from pathlib import Path
        self.live_input()
        self.r.audio_event("started", dict(realtimeSessionId="call"))
        self.mc.com_port = "COM3"
        stage = self.p.host.manual_tab
        stage.motion_controller = None
        def port(n, vid, pid):
            return SimpleNamespace(device="COM"+str(n), vid=vid, pid=pid,
                                   serial_number=None, description="test")
        ports = [port(1,None,None), port(2,0x2341,1), port(3,0x1a86,0x7523),
                 port(4,0x1a86,0x7523),port(5,99,99)]
        with (TemporaryDirectory() as tmp,
              patch("flake_searcher.port_check.library_root", return_value=Path(tmp)),
              patch("flake_searcher.port_check.list_ports.comports",return_value=ports),
              patch("flake_searcher.port_check.saved_mapping",return_value=None),
              patch("flake_searcher.port_check.verified_controller",side_effect=[None,self.mc]) as check):
            self.live_final("Connect stage", "a", role="assistant")
            self.live_final("Connect stage", "b", session="old")
            self.live_final("Connect stage", "c", thread="elsewhere")
            self.live_final("COM3", "d")
            check.assert_not_called()
            self.live_final("Connect stage", "e", frame=True)
            self.live_final("Connect stage")
            self.live_final("Connect stage", "e", frame=True)
            self.assertEqual([c.args[0] for c in check.call_args_list], ["COM2","COM3"])
            self.assertIs(stage.motion_controller, self.mc)
            self.assertIn("Connected on COM3", self.p.log.toPlainText())
            state = str(self.tools.call("experiment",{}))
            self.assertIn("Stage connected",state)
            self.assertIn('"verified_port": "COM3"',state)
            self.assertNotIn("COM2",state)
            self.mc.com_port = "/private/serial-device"
            self.assertNotIn("serial-device", str(self.tools.call("experiment", {})))
            self.assertFalse(self.mc.ser.writes)

    def test_live_direct_transcript_first_jog_only_connects(self):
        from types import SimpleNamespace
        self.live_input()
        stage = self.p.host.manual_tab
        usb = SimpleNamespace(device="COM3",vid=0x1a86,pid=0x7523,serial_number=None,description="CH340")
        self.mc.com_port = "COM3"
        with (patch("flake_searcher.port_check.list_ports.comports", return_value=[usb]),
              patch("flake_searcher.port_check.PortCheck.exec_", side_effect=AssertionError("modal picker")),
              patch("flake_searcher.port_check.verified_controller", return_value=self.mc) as check):
            for idx, words in enumerate(("Can you move the stage up?", "Okay, okay , enough . I want to move the stage up",
                                         ", I mean I want to connect to the motors", "Just connect!")):
                stage.motion_controller = None
                self.live_final(words, str(idx))
                self.assertIs(stage.motion_controller, self.mc, words)
                self.assertIsNone(self.v.spoken.pending)
                self.assertIsNone(self.v.scope)
                self.assertIsNone(self.p.pending)
                self.assertFalse(self.mc.ser.writes)
            self.assertEqual(check.call_count, 4)

    def test_live_connection_failure_is_read_only_and_explained(self):
        from types import SimpleNamespace
        self.live_input()
        stage = self.p.host.manual_tab
        stage.motion_controller = None
        usb = SimpleNamespace(device="COM3",vid=0x1a86,pid=0x7523,serial_number=None,description="CH340")
        failure = SimpleNamespace(is_connected=lambda:False,
            connection_problem="COM3 · 2,000,000 baud · received an incomplete firmware greeting.")
        with (patch("flake_searcher.port_check.list_ports.comports", return_value=[usb]),
              patch("flake_searcher.port_check.verified_controller", return_value=failure) as check):
            self.live_final("connect stage", "one")
            self.live_final("Why it's not connected", "two")
            self.assertIn("Incomplete firmware greeting at 2,000,000 baud", self.p.log.toPlainText())
            state = str(self.tools.call("experiment", {}))
            self.assertIn("Incomplete firmware greeting",state)
            self.assertNotIn("COM3",state)
            self.assertNotIn('"diagnose"', str(self.tools.tools()).replace("'", '"'))
            self.assertIsNone(self.p.pending)
            check.assert_called_once_with("COM3")

    def test_private_readings_stay_out_of_native_audio(self):
        self.live_input()
        self.p.call_speak.setChecked(True)
        with patch.object(self.r, "rpc") as rpc:
            for private in ("Library · secret", "Approve 5912", r"C:\\Users\\lab", "/Users/lab"):
                self.r.speak_status(private)
                from flake_searcher.live_speaker import READ
                self.assertEqual(rpc.call_args.kwargs["text"], READ + '"Check the private details in the Agent panel."')
                self.assertNotIn(private, str(rpc.call_args))
            self.assertEqual(rpc.call_count, 4)
            self.assertFalse(self.mc.ser.writes)

    def test_live_status_uses_audio_without_injecting_commands(self):
        self.live_input()
        with patch.object(self.r,"rpc") as rpc:
            self.p.call_speak.setChecked(False)
            self.r.speak_status("Stage connected.")
            rpc.assert_not_called()
            self.p.call_speak.setChecked(True)
            with patch.object(self.bridge, "deliver") as output:
                self.r.speak_status("Stage connected.")
                output.assert_called_once_with("Stage connected.", receipt=True)
                rpc.assert_called_once()
                from flake_searcher.live_speaker import READ
                self.assertEqual(rpc.call_args.args[1], "thread/realtime/appendText")
                self.assertEqual(rpc.call_args.kwargs["threadId"], "speaker")
                self.assertEqual(rpc.call_args.kwargs["text"], READ + '"Stage connected."')
                rpc.reset_mock()
            self.bridge.managed = False
            self.r.speak_status("Stage connected.")
            receipt, method = rpc.call_args.args
            self.assertEqual(method,"thread/realtime/appendSpeech")
            self.r.from_codex(dict(id=receipt, error={"message":"unsupported"}))
            self.assertTrue(self.r.realtime)
            self.r.speak_status("Stage connected.")
            rpc.assert_called_once()
            self.assertFalse(self.mc.ser.writes)

    def test_cancel_inline_keeps_call_closes_port_and_stops_discovery(self):
        from types import SimpleNamespace
        self.live_input()
        stage = self.p.host.manual_tab
        stage.motion_controller = None
        ports = [SimpleNamespace(device=n,vid=0x1a86,pid=0x7523,serial_number=None,description="CH340")
                 for n in ("COM3","COM4")]
        serial = self.mc.ser
        def delayed(port):
            from PyQt5.QtCore import QMetaObject
            QMetaObject.invokeMethod(self.p.stop, "click", Qt.QueuedConnection)
            return self.mc
        with (patch("flake_searcher.port_check.list_ports.comports",return_value=ports),
              patch("flake_searcher.port_check.verified_controller",side_effect=delayed) as check):
            self.live_final("connect stage","one")
            check.assert_called_once_with("COM3")
        self.assertIsNone(stage.motion_controller)
        self.assertFalse(self.mc.is_connected())
        self.assertTrue(self.r.realtime)
        self.assertFalse(serial.writes)

    def test_live_direct_clearance_without_digits_only_on_current_motion_setup(self):
        self.live_input()
        self.prepare_auto()
        self.live_final("The path is clear", "before")
        self.assertFalse(self.mc.ser.writes)
        self.live_final("check motor directions", "setup")
        self.assertIn("The path is clear",self.v.notice.text())
        self.assertNotIn(" ".join(self.v.spoken.pending.code),self.v.notice.text())
        self.live_final("Yes", "vague")
        self.assertFalse(self.mc.ser.writes)
        self.live_final("The path is clear.", "operator")
        self.t.wait()
        self.assertTrue(self.v.valid(), self.p.log.toPlainText())
        self.assertEqual(self.p.axes.active(), Axes("down","left"))
        self.live_final("The path is clear", "duplicate")
        self.assertEqual((self.mc.get_x(),self.mc.get_y()), (5,5))

    def test_follow_up_com_number_is_scoped(self):
        from types import SimpleNamespace
        self.live_input()
        stage = self.p.host.manual_tab
        stage.motion_controller = None
        other = SimpleNamespace(device="COM3",vid=10,pid=23,serial_number=None,description="Other")
        with (patch("flake_searcher.port_check.list_ports.comports", return_value=[other]),
              patch("flake_searcher.port_check.verified_controller", return_value=self.mc) as check):
            self.live_final("COM3", "one")
            self.live_final("Can you connect to the stage?", "two")
            check.assert_not_called()
            self.live_final("COM three", "three")
            check.assert_called_once_with("COM3")
            self.assertFalse(self.mc.ser.writes)

    def test_voice_clearance_survives_help_and_modal(self):
        from PyQt5.QtWidgets import QDialog
        self.live_input()
        self.prepare_auto()
        with patch.object(self.v, "new_code",return_value="4867"):
            self.live_final("Check motor directions")
        s = self.v.spoken.pending
        self.assertEqual(s.distances,(1000000,)*4)
        self.assertEqual(s.check.steps,(5,5))
        self.live_final("Where should I confirm everything is ready?", "a")
        self.p.dismiss()
        # Exercise the real Qt modal guard. An empty QMessageBox crashes
        # the Windows offscreen plugin before it receives a user turn.
        box = QDialog(self.p)
        box.setWindowTitle("Review")
        box.setModal(True)
        box.show()
        self.assertIs(QApplication.activeModalWidget(), box)
        self.v.refresh()
        self.assertIs(self.v.spoken.pending, s)
        self.live_final("Confirm clearance", "b")
        self.assertFalse(self.mc.ser.writes)
        box.close()
        QTest.qWait(20)
        state = str(self.tools.call("experiment", {}))
        self.assertIn("Yellow strip",state)
        self.assertNotIn(s.code,state)
        self.live_final("Confirm clearance four eight six seven", "c", frame=True)
        self.t.wait()
        self.assertTrue(self.v.valid(),self.p.log.toPlainText())
        self.assertEqual(self.p.axes.active(), Axes("down","left"))
        self.assertEqual((self.mc.get_x(),self.mc.get_y()), (5,5))
        self.assertNotIn("four eight six seven",self.p.log.toPlainText())

    def test_flat_user_receipt_once(self):
        self.live_input()
        self.live_final("set up motion")
        code = self.v.spoken.pending.code
        self.live_final("confirm clearance "+" ".join(code))
        self.assertTrue(self.v.valid())
        phrase = "Stage "+self.v.prefix+" right"
        self.live_final(phrase)
        self.t.wait()
        self.live_final(phrase)
        self.live_final(phrase,"mirror")
        self.t.wait()
        self.assertEqual(self.mc.get_x(),5)
        self.assertFalse(self.p.travel.active)

    def test_direct_voice_images_single_use_and_revocation(self):
        from PyQt5.QtGui import QPixmap
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QMessageBox
        self.live_input()
        self.r.enable_voice_images()
        self.assertTrue(self.r.voice_images())
        screen = Mock()
        screen.geometry.return_value = self.p.screen().geometry()
        pix = QPixmap(400,300)
        pix.fill(Qt.white)
        screen.grabWindow.return_value = pix
        with (patch.object(self.p,"screen",return_value=screen),
              patch.object(QMessageBox,"exec_",return_value=QMessageBox.Cancel) as dialog):
            self.r.enable_voice_images()
            self.live_final("Could you take a screenshot?", "ask")
            self.assertFalse(self.tools.call("desktop_view",{})["isError"])
            self.assertTrue(self.tools.call("desktop_view",{})["isError"])
            screen.grabWindow.assert_called_once()
            self.live_final("Can you look at my microscope?", "ask2")
            self.assertFalse(self.tools.call("view",{})["isError"])
            dialog.assert_not_called()
            self.live_final("stop sharing", "stop")
            self.assertFalse(self.r.voice_images())
            self.live_final("allow screenshots", "start")
            self.assertTrue(self.r.voice_images())
            self.bridge.receive(self.bridge.page, "listening-gap")
            self.assertFalse(self.r.voice_images())
