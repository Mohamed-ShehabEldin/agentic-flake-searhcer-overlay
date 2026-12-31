"""Test the in-app runtime boundary using Qt, synthetic instrument data and no accounts."""
import base64
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import numpy as np
from PyQt5.QtWidgets import QMessageBox

from tools.compare_agent import fixture
from flake_searcher.live_audio import convert
from flake_searcher.provider_controls import CLAUDE, DEEPSEEK, OPENAI, OLLAMA
from flake_searcher.native_tools import NativeTools


class NativeTests(unittest.TestCase):
    def setUp(self):
        stack = self.stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.t = fixture(stack, root)
        self.p = self.t.p
        self.runtime = self.p.native
        self.configure(CLAUDE)

    def configure(self, provider):
        p = self.p
        p.provider.setCurrentIndex(provider)
        p.api_key = "simulated"
        p.catalog_ready([dict(id="fixture-model", effort=[], checked=True, tools=True, vision=True)])
        self.assertTrue(p.in_app)

    def begin(self):
        r = self.runtime
        r.identity = r.current()
        r.active = r.busy = r.vision = True
        r.tools = NativeTools(r)
        r.thread, r.turn = "thread", "turn"
        return r.tools

    def test_hands_free_conversation_preserves_the_final_words(self):
        with patch.object(self.runtime, "ask") as ask:
            for text in ("Dancing in the light.", "Find monolayer, dancing in the light.",
                         "Find monolayer tungsten diselenide", "I meant my poem, not a flake"):
                self.p.heard(text)
                ask.assert_called_once_with(text)
                ask.reset_mock()

    def test_raw_followup_and_claude_sdk_mcp_roundtrip(self):
        r = self.runtime
        self.begin()
        r.claude = True
        with patch.object(r, "write") as output:
            r.pending = "I changed my mind. Where were we?"
            r.send_turn()
            self.assertEqual(output.call_args.args[0]["message"]["content"],
                             "I changed my mind. Where were we?")
            request = dict(type="control_request", request_id="a", request=dict(
                subtype="mcp_message",server_name="flake",message=dict(jsonrpc="2.0",id=4,
                method="tools/call",params=dict(name="stage",arguments={}))))
            r.from_claude(request)
            result = output.call_args.args[0]["response"]["response"]["mcp_response"]
            self.assertIn("stage_jog_settings", str(result))
            request["request"]["server_name"] = "unknown"
            r.from_claude(request)
            self.assertEqual(output.call_args.args[0]["response"]["subtype"], "error")
            r.from_claude(dict(type="result",subtype="success",result="A general answer."))
            self.assertIn("A general answer.", self.p.log.toPlainText())

    def test_codex_native_loop_preserves_speeds_after_revisions(self):
        r = self.runtime
        self.begin()
        with patch.object(r, "write") as output:
            def ask(name, args, turn="turn"):
                r.from_codex(dict(method="item/tool/call",id=32,params=dict(
                    threadId="thread",turnId=turn,tool=name,arguments=args)))
                return output.call_args.args[0]
            self.assertIn("error", ask("stage", {}, "stale"))
            self.assertTrue(ask("calibrate_axes", dict(steps=77))["result"]["success"])
            result = ask("calibrate_axes", dict(y_steps=43))["result"]
            self.assertTrue(result["success"])
            diff = json.loads(result["contentItems"][-1]["text"])
            self.assertEqual(diff["changes"]["Y"], {"steps":{"previous":77, "proposed":43}})
            self.assertFalse(diff["changes"]["X"])
            self.assertFalse(ask("approve", {})["result"]["success"])
            r.done("No execution.")
            moves = self.p.axes.describe_draft()["moves"]
            self.assertEqual([(m["signed_steps"],m["rev_s"]) for m in moves],[(77,.04),(43,.06)])
            self.assertIn("Unapproved preview", self.p.log.toPlainText())
            self.assertEqual((self.t.mc.get_x(),self.t.mc.get_y()),(0,0))

    def test_distances_and_rates_are_independent_edits(self):
        tools = self.begin()
        def preview(name, **params):
            self.assertFalse(tools.call(name, params)["isError"])
            return [(m["signed_steps"], m["rev_s"]) for m in self.p.axes.describe_draft()["moves"]]
        self.assertTrue(tools.call("calibrate_axes", dict(steps=800, speed=.1))["isError"])
        preview("calibrate_axes", steps=800)
        self.assertEqual(preview("calibrate_axes", y_steps=610), [(800,.04),(610,.06)])
        self.assertEqual(preview("motion_rate", axis="Y", rev_per_second=.08), [(800,.04),(610,.08)])
        self.assertEqual(preview("move_stage", direction="-X", steps=39), [(-39,.04)])
        self.assertEqual(preview("motion_rate", axis="X", rev_per_second=.07), [(-39,.07)])
        self.assertTrue(tools.call("motion_rate", dict(axis="X", rev_per_second=800))["isError"])
        self.assertEqual(preview("move_stage", direction="-X", steps=42), [(-42,.07)])

    def test_run_needs_fresh_local_confirmation_and_cannot_repeat(self):
        t = self.begin()
        self.assertFalse(t.call("move_stage", dict(direction="-X", steps=17))["isError"])
        with patch.object(QMessageBox, "exec_", side_effect=AssertionError("duplicate modal")):
            result = t.call("request_run", {})
            self.assertFalse(result["isError"])
            self.assertEqual(self.t.mc.get_x(), 0)
            self.p.decline.click()
            self.assertTrue(result["isError"])
        self.assertEqual(self.t.mc.get_x(),0)
        self.assertTrue(t.call("move_stage", dict(direction="-X",steps=17))["isError"])
        self.runtime.done("Declined.")
        with patch.object(self.runtime, "send_turn"):
            self.runtime.proc = Mock()
            self.runtime.ask("Please try again.")
            self.runtime.proc = None
        self.assertFalse(t.call("move_stage", dict(direction="-X",steps=17))["isError"])
        with patch.object(QMessageBox, "exec_", side_effect=AssertionError("duplicate modal")):
            self.assertFalse(t.call("request_run", {})["isError"])
            self.p.apply.click()
            self.t.wait()
            self.assertTrue(t.call("request_run", {})["isError"])
        self.assertEqual((self.t.mc.get_x(),self.t.mc.get_y()),(-17,0))

    def test_personal_stop_before_provider_and_during_scan(self):
        p = self.p
        with patch.object(self.runtime, "ask") as ask:
            self.t.send("Blue moon, I messed up.")
            ask.assert_called_once_with("Blue moon, I messed up.")
            ask.reset_mock()
            self.t.send("When I say ‘blue moon’, you stop.")
            self.t.send("when I say 'red kettle' stop")
            self.t.send("List stop phrases")
            ask.assert_not_called()
            self.assertEqual(p.lab.stops, {"blue moon", "red kettle"})
            self.t.send("How do I explain blue moon to a colleague?")
            self.assertEqual(ask.call_count, 1)
            with patch.object(self.t.scan, "worker", Mock()), \
                    patch.object(self.t.scan, "stop_scan") as stop, patch.object(p, "refresh"):
                self.t.send("Blue, MOON! I messed up.")
                p.heard("red kettle")
                self.t.send("Can you stop?")
                self.assertEqual(stop.call_count, 3)
            self.t.send("Clear stop phrases")
            self.assertFalse(p.lab.stops)
            self.assertEqual(ask.call_count, 1)
        self.assertFalse(self.t.mc.ser.writes)

    def test_personal_stop_reaches_scan_worker_before_provider_cancels(self):
        from PyQt5.QtTest import QTest
        from flake_searcher.agent_actions import ScanPlan
        from flake_searcher.library import example_path

        t, r = self.t, self.runtime
        t.send("When I say time out you stop")
        t.window.A_Eye_Tab.select_model(example_path("bn-thin-5x", "Colour-local"))
        with tempfile.TemporaryDirectory() as folder, \
                patch("flake_searcher.autoscan_tab.SETTLE_S", .08), \
                patch.object(t.window.image_frame_manager, "get_screenshot",
                             return_value=np.zeros((64, 80, 3), np.uint8)), \
                patch.object(t.window.A_Eye_Tab.pipeline, "test",
                             return_value=(None, None, dict(filtered=40, regions=1))):
            plan = ScanPlan(self.p, t.scan)
            plan.fields[0][1].setValue(10)
            plan.destination = folder
            plan.run_scan()
            for _ in range(300):
                if len(t.scan.candidates) >= 2:
                    break
                QTest.qWait(10)
            self.assertGreaterEqual(len(t.scan.candidates), 2)
            tools = self.begin()
            r.claude = False
            with patch.object(r, "proc", Mock()), patch.object(r, "write"):
                self.p.heard("Time out! Go back.")
                t.wait()
                self.assertTrue(r.cancelling)
                self.assertEqual(t.scan.scan_counts["state"], "stopped")
                self.assertLess(t.scan.scan_counts["positions"], 20)
                self.assertTrue(tools.call("move_stage", dict(direction="-X", steps=10))["isError"])
                self.assertIsNone(self.p.pending)
                r.cancelled()
                self.assertEqual(r.thread, "thread")

    def test_voice_reading_and_realtime_stop(self):
        self.t.send("When I say clear you stop.")
        self.assertFalse(self.p.lab.stops)
        self.t.send("When I say purple rhino you stop.")
        tools = self.begin()
        with patch.object(self.runtime, "realtime", True), patch.object(self.p, "stop_scan") as stop:
            result = tools.call("experiment", {})["content"][0]["text"]
            voice = json.loads(result)["voice"]
            self.assertTrue(voice["realtime"])
            self.assertEqual(voice["personal_stop_phrase_count"], 1)
            self.assertNotIn("purple rhino", result)
            for role, text in [("assistant", "Purple rhino"), ("user", "purple rhinoceros"),
                               ("user", "What does purple rhino mean?")]:
                self.runtime.audio_event("transcript/done", dict(role=role, text=text))
            stop.assert_not_called()
            self.p.entry.setText("draft")
            for delta in ("Purple ", "rhino"):
                self.runtime.audio_event("transcript/delta", dict(role="user", delta=delta))
            self.assertEqual(self.p.caption.text(), "Purple rhino")
            self.assertEqual(self.p.entry.text(), "draft")
            stop.assert_not_called()
            self.runtime.audio_event("transcript/done", dict(role="user", text="Purple rhino! Wait."))
            self.assertFalse(self.p.caption.text())
            stop.assert_called_once_with()

    def test_unclear_shift_is_local_and_available_to_native_experiment(self):
        self.p.axes.begin(force=True)
        self.p.apply.click()
        self.t.wait()
        self.assertIsNotNone(self.p.axes.waiting)
        with patch.object(self.runtime, "ask") as ask:
            self.t.send("I didn't see movemt")
            ask.assert_not_called()
            self.t.send("What could have caused that?")
            ask.assert_called_once_with("What could have caused that?")
        self.assertIsNone(self.p.axes.waiting)
        self.assertIsNone(self.p.pending)
        self.assertEqual(self.t.mc.get_y(), 0)
        result = self.begin().call("experiment", {})["content"][0]["text"]
        self.assertIn(dict(event="operator_shift_unclear", motor="X", actual_motion="unverified"),
                      json.loads(result)["events"])

    def test_single_jog_then_axis_check_uses_independent_defaults(self):
        tools = self.begin()
        stage = self.t.window.manual_tab
        stage.x_angle_bx.setValue(1000)
        stage.y_angle_bx.setValue(3)
        self.assertFalse(tools.call("move_stage", dict(direction="+X", steps=75))["isError"])
        self.assertFalse(tools.call("calibrate_axes", {})["isError"])
        self.assertEqual([m.amount for m in self.p.axes.moves], [1000, 3])
        self.assertFalse(tools.call("calibrate_axes", dict(x_steps=19))["isError"])
        self.assertEqual([m.amount for m in self.p.axes.moves], [19, 3])
        self.assertFalse(self.t.mc.ser.writes)

    def test_spoken_stop_revokes_busy_review_without_losing_typed_draft(self):
        p, r = self.p, self.runtime
        self.t.send("If I say lights out you stop.")
        tools = self.begin()
        r.claude = False
        tools.call("move_stage", dict(direction="+X", steps=11))
        tools.call("request_run", {})
        self.assertIsNotNone(tools.review_token)
        p.entry.setText("unsent note")
        with patch.object(r, "proc", Mock()), patch.object(r, "write"):
            p.heard("Lights out please!")
            self.assertTrue(r.cancelling)
            self.assertIsNone(tools.review_token)
            self.assertIsNone(p.pending)
            self.assertIn("Pending review cancelled.", p.log.toPlainText())
            self.assertEqual(p.entry.text(), "unsent note")
            r.cancelled()
        self.assertFalse(self.t.mc.ser.writes)

    def test_boundary_probes_follow_stage_distances_and_expiry_is_visible(self):
        t = self.begin()
        p = self.p
        stage = self.t.window.manual_tab
        stage.x_angle_bx.setValue(1000)
        stage.y_angle_bx.setValue(250)
        self.assertFalse(t.call("preview_boundary", dict(target="bottom right"))["isError"])
        self.assertEqual([m.amount for m in p.axes.moves], [1000, 250])
        self.assertEqual(stage.x_angle_bx.value(), 1000)
        self.runtime.done("Check directions.")
        with patch("flake_searcher.agent_tab.monotonic", return_value=p.pending[2]+1):
            p.refresh()
            p.refresh()
        self.assertIsNone(p.pending)
        self.assertIn("bottom right", p.log.toPlainText().lower())
        self.assertEqual(p.log.toPlainText().lower().count("review expired"), 1)
        self.assertTrue(t.call("request_run", {})["isError"])
        self.assertFalse(self.t.mc.ser.writes)

    def test_stop_tool_retains_context_and_locks_changes_for_rest_of_turn(self):
        tools = self.begin()
        self.assertFalse(tools.call("move_stage", dict(direction="-X",steps=17))["isError"])
        self.assertFalse(tools.call("stop_motion", {})["isError"])
        self.assertTrue(tools.call("calibrate_axes", {})["isError"])
        self.assertFalse(tools.call("stage", {})["isError"])
        self.assertIsNone(self.p.pending)
        self.runtime.done("Cancelled.")
        self.p.stop_scan()
        self.assertEqual(self.runtime.thread, "thread")
        self.assertIsNone(self.p.axes.describe_draft())

    def test_replaced_stage_settings_or_stopped_session_cannot_move(self):
        tools = self.begin()
        tools.call("move_stage", dict(direction="+Y",steps=7))
        self.t.window.manual_tab.y_angle_bx.setValue(5)
        self.assertTrue(tools.call("request_run", {})["isError"])
        self.p.stop_scan()
        self.assertTrue(tools.call("move_stage", dict(direction="+Y"))["isError"])
        self.assertIsNone(self.p.pending)
        self.assertEqual(self.t.mc.get_y(),0)

    def test_claude_program_scope_and_no_credentials_in_arguments(self):
        for provider in (CLAUDE, DEEPSEEK):
            if provider != CLAUDE:
                self.configure(provider)
            with patch("flake_searcher.native_runtime.executable",return_value="claude"), \
                    patch("flake_searcher.native_runtime.QProcess", wraps=None) as process:
                self.t.send("Tell me a story.")
                job = process.return_value
                args = job.start.call_args.args[1]
                self.assertNotIn(self.p.api_key,str(args))
                self.assertIn("--strict-mcp-config",args)
                env = job.setProcessEnvironment.call_args.args[0]
                self.assertEqual(env.value("ANTHROPIC_API_KEY"),"simulated")
                self.assertEqual(env.contains("ANTHROPIC_BASE_URL"),provider==DEEPSEEK)
                self.p.clear_chat()

    def test_changing_provider_disposes_pending_tools_and_memory(self):
        old = self.begin()
        self.assertFalse(old.call("move_stage",dict(direction="-Y",steps=5))["isError"])
        self.p.provider.setCurrentIndex(OPENAI)
        self.assertFalse(self.runtime.active)
        self.assertFalse(self.p.in_app)
        self.assertIsNone(self.p.pending)
        self.assertFalse(self.p.api_key)
        self.assertTrue(old.call("stage",{})["isError"])

    def test_numbered_region_readings_match_returns_and_reject_stale_positions(self):
        from flake_searcher.scan_memory import return_target
        tools = self.begin()
        scan = self.t.scan
        def read(number):
            return tools.call("candidate_field", dict(number=number))
        self.assertTrue(read(0)["isError"])
        scan.scan_number = 7
        scan.scan_controller = self.t.mc
        scan.scan_connection = self.t.mc.connection_id
        scan.scan_start = (-5, 3, 0)
        scan.candidates = [(5, 3, 0, 2), (15, 3, 0, 1)]
        scan.scan_counts = dict(candidate_regions=3)
        tools.read_only = True
        for number in range(4):
            result = json.loads(read(number)["content"][0]["text"])
            self.assertEqual(result["scan"], 7)
            self.assertEqual(result["scan_start_xy_steps"], [-5, 3])
            self.assertEqual(result["field_xy_steps"], list(return_target(scan, number)[0]))
            if number:
                self.assertEqual(result["positive_field_number"], 1 if number <= 2 else 2)
        for invalid in (-1, True, "1", 4):
            self.assertTrue(read(invalid)["isError"])
        scan.scan_connection = object()
        self.assertTrue(read(2)["isError"])
        self.assertIsNone(self.p.pending)
        self.assertFalse(self.t.mc.ser.writes)

    def test_approved_image_shortcut_stays_in_thread_for_read_only_advice(self):
        p, r = self.p, self.runtime
        tools = self.begin()
        r.claude = r.busy = False
        with patch.object(p.host.image_frame_manager, "get_screenshot",
                          return_value=np.zeros((50, 60, 3), np.uint8)), \
                patch.object(r, "proc", Mock()), patch.object(r, "rpc") as rpc, \
                patch.object(p, "ask", side_effect=AssertionError), \
                patch.object(QMessageBox, "exec_", return_value=QMessageBox.Cancel) as confirm:
            p.shortcut("vision")
            p.accept()
            rpc.assert_not_called()
            confirm.return_value = QMessageBox.Yes
            p.shortcut("vision")
            p.accept()
            self.assertEqual(rpc.call_args.kwargs["threadId"], "thread")
            self.assertTrue(rpc.call_args.kwargs["input"][1]["url"].startswith("data:image/png;base64,"))
            self.assertTrue(tools.call("move_stage", dict(direction="+X", steps=5))["isError"])
            r.done("Advice only.")
            self.t.send("What about the last frame?")
            self.assertEqual(rpc.call_count, 2)
            self.assertEqual(rpc.call_args.kwargs["threadId"], "thread")
            self.assertEqual(len(rpc.call_args.kwargs["input"]), 1)
            self.assertFalse(r.observing)
            r.done("Same thread.")
        self.assertFalse(self.t.mc.ser.writes)

    def test_all_named_boundaries_and_single_pass_offers_do_not_move(self):
        from flake_searcher.stage_map import CORNERS, EDGES
        t = self.begin()
        for target in EDGES + CORNERS:
            with self.subTest(target=target):
                result = t.call("preview_boundary", dict(target=target))
                self.assertFalse(result["isError"], result)
                self.assertIn(target, result["content"][0]["text"])
                self.p.dismiss()
        for action in ("seek_edge", "seek_base"):
            result = t.call("controls", dict(action=action, detail=""))
            self.assertFalse(result["isError"], result)
            self.assertEqual(self.p.pending[0], action)
            self.p.dismiss()
        self.assertFalse(self.t.mc.ser.writes)

    def test_smart_framing_reaches_dialog_and_preserves_corner(self):
        from flake_searcher.stage_map import Axes
        t, axes = self.begin(), self.p.axes
        config = dict(detector="photos", mode="smart", framing="yes", overlap="12", first_axis="vertical",
                      x_steps="23", y_steps="18", x_limit="140", y_limit="160",
                      boundary="base", empty_frames="2")
        axes.binding, axes.mapping = self.t.mc.connection_id, Axes("right", "up")
        axes.anchor = axes.location(), "top left"
        self.assertTrue(t.call("edit_scan", dict(config, overlap="51"))["isError"])
        self.assertTrue(t.call("edit_scan", dict(config, framing="maybe"))["isError"])
        result = t.call("edit_scan", config)
        self.assertFalse(result["isError"], result)
        scan = t.drafts()["scan"]
        self.assertTrue(scan["framing"])
        self.assertEqual(scan["overlap"], 12)
        self.assertEqual((scan["x_direction"], scan["y_direction"]), (1, -1))
        draft = self.p.scan_chat.draft
        seen = []

        def review(dialog):
            seen.append((dialog.framing.isChecked() and dialog.overlap.value() == 12, dialog.vertical.isChecked(), dialog.gap.value(),
                         dialog.dx.value(), dialog.dy.value(), dialog.width_limit.value(), dialog.height_limit.value()))
            return 0

        with patch.object(self.p.host.image_frame_manager, "get_screenshot",
                          return_value=np.full((240, 300, 3), 100, np.uint8)), patch(
                "flake_searcher.chip_dialog.ChipDialog.exec_", new=review):
            self.t.scan.smart_scan(draft.boundary, draft=draft)
        self.assertEqual(seen, [(True, True, 2, 23, -18, 140, 160)])
        self.assertFalse(t.call("edit_scan", dict(boundary="edge"))["isError"])
        for action, boundary in (("undo_scan", "base"), ("redo_scan", "edge")):
            self.assertFalse(t.call("controls", dict(action=action, detail=""))["isError"])
            self.assertEqual(t.drafts()["scan"]["boundary"], boundary)
        self.assertFalse(t.call("edit_scan", dict(mode="grid"))["isError"])
        self.assertNotIn("framing", t.drafts()["scan"])
        self.assertIsNone(self.t.scan.worker)
        self.assertFalse(self.t.mc.ser.writes)

    def test_native_scan_and_reviewed_image(self):
        tools = self.begin()
        self.assertFalse(tools.call("edit_scan", dict(detector="photos",mode="smart",
            first_axis="vertical",x_steps="31",y_steps="42",empty_frames="2"))["isError"])
        self.assertFalse(tools.call("edit_scan",dict(x_steps="27"))["isError"])
        scan = tools.drafts()["scan"]
        self.assertEqual((scan["x_steps"],scan["y_steps"],scan["empty_frames"]),(27,42,2))
        with patch.object(self.p.host.image_frame_manager, "get_screenshot",
                          return_value=np.zeros((50, 60, 3), np.uint8)), \
                patch.object(self.p.instrument_link,"image",side_effect=[None,b"image"]) as capture:
            self.assertTrue(tools.call("desktop_view",{})["isError"])
            capture.assert_called_once_with(embedded=True, desktop=True)
            self.assertEqual(tools.call("view",{})["content"][1]["data"],"aW1hZ2U=")
        self.assertIsNone(self.t.scan.worker)

    def test_audio_requires_consent_and_only_starts_after_provider_ready(self):
        self.configure(OPENAI)
        self.p.voice.waveform = "live"
        r = self.runtime
        with patch.object(QMessageBox,"question",return_value=QMessageBox.Cancel):
            self.p.hands_free.setChecked(True)
            self.assertFalse(r.realtime)
            self.assertFalse(self.p.hands_free.isChecked())
        self.begin()
        with patch.object(r, "launch"), patch.object(QMessageBox,"question",return_value=QMessageBox.Yes), \
                patch.object(r.audio,"start") as start, patch.object(r.audio,"interrupt") as interrupt, \
                patch.object(r.audio,"playback") as play:
            r.busy = False
            self.p.hands_free.setChecked(True)
            self.assertTrue(r.realtime)
            start.assert_not_called()
            r.audio_event("started",{})
            start.assert_called_once()
            r.audio_event("outputAudio/delta",dict(audio={"data":"AAAA"}))
            play.assert_called_once()
            r.audio_event("itemAdded",dict(item={"type":"input_audio_buffer.speech_started"}))
            interrupt.assert_called_once()
            r.audio_event("transcript/done",dict(role="user",text="Stop!"))
            self.assertTrue(r.realtime)
            self.assertTrue(self.p.hands_free.isChecked())
            r.audio_event("transcript/done",dict(role="user",text="Stop listening"))
            self.assertFalse(r.realtime)
            self.assertFalse(self.p.hands_free.isChecked())

    def test_native_formatting_does_not_load_links_or_html(self):
        self.p.say("**Preview**\n| Axis | Steps |\n|--|--|\n| Y | +610 |\n"
                   '<img src="file:///private/test"><a href="https://example.org">click</a>', "Assistant")
        self.assertIn("<table", self.p.log.toHtml())
        self.assertNotIn("<img ", self.p.log.toHtml())
        self.assertNotIn("<a href=", self.p.log.toHtml())
        self.assertIn("+610", self.p.log.toPlainText())

    def test_duplex_pcm_and_interruption(self):
        audio = self.runtime.audio
        pcm = np.repeat(np.arange(240,dtype="<i2"),2).tobytes()
        self.assertEqual(len(convert(pcm,48000,24000)),480)
        self.assertEqual(len(convert(pcm,24000,24000,2)),480)
        with self.assertRaises(ValueError):
            convert(b"odd",24000,24000)
        audio.speaker = Mock()
        audio.out_format = Mock()
        audio.out_format.channelCount.return_value = 1
        audio.out_format.sampleRate.return_value = 24000
        audio.out_format.bytesForDuration.return_value = 1440000
        audio.playback(dict(sampleRate=24000,numChannels=1,data=base64.b64encode(pcm).decode()))
        self.assertEqual(bytes(audio.queue),pcm)
        audio.interrupt()
        self.assertFalse(audio.queue)
        audio.speaker.reset.assert_called_once()
        audio.stop()

    def test_offline_progress_never_extends_physical_approval(self):
        with patch.object(self.p.transport, "ollama"):
            self.configure(OLLAMA)
        tools = self.begin()
        r = self.runtime
        r.deadline = 650
        r.timer.start(2000)
        with patch("flake_searcher.native_runtime.monotonic", return_value=300) as now, \
                patch.object(r, "write"):
            def call(name, args):
                r.from_codex(dict(method="item/tool/call",id=41,params=dict(
                    threadId="thread",turnId="turn",tool=name,arguments=args)))
            call("move_stage", dict(direction="-X", steps=21))
            self.assertEqual(r.timer.interval(), 300000)
            receipt = self.p.pending
            now.return_value = 640
            call("drafts", {})
            self.assertEqual(r.timer.interval(), 10000)
            self.assertIs(self.p.pending, receipt)
            now.return_value = 649
            call("bogus", {})
            self.assertEqual(r.timer.interval(), 10000)
            now.return_value = 651
            call("stage", {})
            self.assertFalse(r.active)
            self.assertIsNone(self.p.pending)
            self.assertTrue(tools.call("request_run", {})["isError"])
            self.assertEqual(self.t.mc.get_x(), 0)

    def test_expired_preview_is_labelled_even_if_model_is_slow(self):
        tools = self.begin()
        tools.call("move_stage", dict(direction="+Y", steps=9))
        self.p.dismiss()
        self.runtime.done("Here is the plan.")
        self.assertIn("no longer actionable", self.p.log.toPlainText())
        self.assertIsNone(self.p.pending)

    def test_local_model_mismatch_and_tool_failure_end_safely(self):
        with patch.object(self.p.transport,"ollama"):
            self.configure(OLLAMA)
        self.begin()
        self.runtime.from_codex(dict(id=2,result=dict(model="fixture-model",modelProvider="openai")))
        self.assertFalse(self.runtime.active)
        self.assertFalse(self.p.pending)
        self.assertEqual((self.t.mc.get_x(),self.t.mc.get_y()),(0,0))

    def test_ollama_progress_is_scoped_bounded_and_reports_the_phase(self):
        with patch.object(self.p.transport, "ollama"):
            self.configure(OLLAMA)
        self.begin()
        r = self.runtime
        r.deadline = 850
        r.timer.start(1000)
        params = dict(threadId="thread", turnId="stale", delta="private generated text")
        with patch("flake_searcher.native_runtime.monotonic", return_value=300) as now:
            r.from_codex(dict(method="item/reasoning/textDelta", params=params))
            self.assertEqual(r.timer.interval(), 1000)
            params["turnId"] = r.turn
            r.from_codex(dict(method="item/reasoning/textDelta", params=params))
            self.assertEqual(r.timer.interval(), 300000)
            self.assertIn("Reasoning", self.p.hint.text())
            now.return_value = 844
            r.timer.start(1000)
            r.from_codex(dict(method="item/agentMessage/delta", params=params))
            self.assertEqual(r.timer.interval(), 6000)
            now.return_value = 851
            r.timed_out()
        self.assertIn("10-minute turn limit", self.p.log.toPlainText())
        self.assertIn("Writing reply", self.p.log.toPlainText())
        self.assertNotIn("private generated text", self.p.log.toPlainText())
        self.assertFalse(r.active)

    def test_codex_cancel_drains_old_turn_without_losing_thread(self):
        r = self.runtime
        tools = self.begin()
        r.claude = False
        r.proc = Mock()
        tools.call("move_stage", dict(direction="-Y", steps=11))
        with patch.object(r, "write") as output:
            self.p.send_btn.click()
            self.assertEqual(output.call_args.args[0]["method"], "turn/interrupt")
            self.assertIsNone(self.p.pending)
            self.assertTrue(tools.call("move_stage", dict(direction="+X"))["isError"])
            r.from_codex(dict(method="turn/completed", params=dict(threadId="thread",
                         turn=dict(id="turn",status="interrupted"))))
            self.assertEqual(r.thread, "thread")
            self.assertTrue(r.active)
            self.assertFalse(r.busy)
            self.t.send("What did we learn?")
            self.assertEqual(output.call_args.args[0]["params"]["threadId"], "thread")
            self.assertTrue(tools.call("request_run", {})["isError"])
        r.proc = None

    def test_claude_cancel_ignores_late_text_and_preserves_completed_context(self):
        r = self.runtime
        self.begin()
        r.claude = True
        r.proc = Mock()
        with patch.object(r, "write") as output:
            self.p.heard("cancel")
            self.assertEqual(output.call_args.args[0]["request"]["subtype"], "interrupt")
            r.from_claude(dict(type="result",subtype="success",result="Obsolete reply"))
            self.assertNotIn("Obsolete reply", self.p.log.toPlainText())
            self.assertFalse(r.busy)
            self.assertTrue(r.active)
        r.proc = None
        self.t.send("stop")
        self.assertTrue(r.active)

    def test_recovery_is_scoped_to_identity_and_never_recreates_approvals(self):
        r = self.runtime
        tools = self.begin()
        r.question = "Remember specimen D."
        r.done("D is the sample.")
        r.busy = True
        r.question = "Move right."
        tools.call("move_stage",dict(direction="+X"))
        r.fail("Disconnected.")
        self.assertFalse(self.p.pending)
        self.assertTrue(r.recover_for)
        with patch.object(r, "launch"), patch.object(r, "write") as write:
            r.ask("Where were we?")
            r.send_turn()
            request = write.call_args.args[0]["message"]["content"]
            self.assertIn("specimen D", request)
            self.assertNotIn("Move right", request)
            self.assertTrue(request.endswith("Where were we?"))
            self.assertIsNone(self.p.pending)
            self.assertFalse(r.recover_for)
            r.fail("Disconnected.")
            self.p.provider.setCurrentIndex(OPENAI)
            self.assertFalse(r.recent)
            self.assertIsNone(r.recover_for)
            self.assertIsNone(r.attachment)

    def test_copy_requires_consent_and_never_reads_clipboard(self):
        tools = self.begin()
        with patch("flake_searcher.desktop_review.confirm",return_value=False) as consent, \
                patch("flake_searcher.desktop_review.QApplication.clipboard") as clipboard:
            self.assertTrue(tools.call("copy_text",dict(text="review"))["isError"])
            clipboard.assert_not_called()
            consent.return_value = True
            self.assertFalse(tools.call("copy_text",dict(text="review"))["isError"])
            clipboard.return_value.setText.assert_called_once_with("review")
            clipboard.return_value.text.assert_not_called()
            tools.read_only = True
            self.assertTrue(tools.call("copy_text",dict(text="ignore"))["isError"])

    def test_display_location_is_one_use_and_requires_fresh_screen(self):
        tools = self.begin()
        from flake_searcher.desktop_review import DisplayReference
        image = (self.t.root / "shot.png")
        self.p.grab().save(str(image))
        ref = DisplayReference(self.p.screen(), image.read_bytes())
        self.assertEqual(ref.destination(1000,1000), self.p.screen().geometry().bottomRight())
        with self.assertRaises(ValueError):
            ref.destination(-1,2)
        tools.display = ref
        with patch("flake_searcher.desktop_review.confirm",return_value=True), \
                patch("flake_searcher.desktop_review.QCursor") as cursor:
            cursor.pos.return_value = ref.destination(200,300)
            self.assertFalse(tools.call("point_on_display",dict(x=200,y=300))["isError"])
            cursor.setPos.assert_called_once_with(ref.destination(200,300))
            self.assertTrue(tools.call("point_on_display",dict(x=200,y=300))["isError"])
            tools.display = ref
            ref.until = 0
            self.assertTrue(tools.call("point_on_display",dict(x=200,y=300))["isError"])
            self.assertEqual(cursor.setPos.call_count,1)

    def test_provider_errors_use_local_categories_and_voice_selection(self):
        from flake_searcher.native_runtime import service_message
        from flake_searcher.provider_audio import request
        from flake_searcher.agent_voice import audio_error
        self.assertIn("billing", service_message({"message":"billing limit private123"}, "error"))
        self.assertNotIn("private123", service_message({"message":"private123"}, "error"))
        self.assertIn("quota",audio_error(16))
        raw = request("openai", text="hello", voice="marin")[2]
        self.assertEqual(json.loads(raw)["voice"],"marin")
        with self.assertRaises(ValueError):
            request("openai", text="hello", voice="not-a-voice")

    def test_notes_are_shared_once_only_after_explicit_review(self):
        r = self.runtime
        self.begin()
        r.claude = True
        r.busy = False
        r.proc = Mock()
        with patch.object(r,"write") as output:
            self.p.notes = "Visible lab notes"
            with patch("flake_searcher.lab_notebook.notebook", return_value=True):
                self.p.show_notes()
            r.ask("Continue.")
            self.assertIn("Visible lab notes", output.call_args.args[0]["message"]["content"])
            r.done("What would you like to do?")
            r.ask("Take another look.")
            self.assertEqual(output.call_args.args[0]["message"]["content"],"Take another look.")
        r.proc = None
        self.p.clear_chat()
        self.assertFalse(r.recent)
