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
        p.native_mode.trigger()
        self.assertTrue(p.native_mode.isChecked())

    def begin(self):
        r = self.runtime
        r.identity = r.current()
        r.active = r.busy = r.vision = True
        r.tools = NativeTools(r)
        r.thread, r.turn = "thread", "turn"
        return r.tools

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
        with patch.object(QMessageBox, "exec_", return_value=QMessageBox.Cancel):
            self.assertTrue(t.call("request_run", {})["isError"])
        self.assertEqual(self.t.mc.get_x(),0)
        self.assertTrue(t.call("move_stage", dict(direction="-X",steps=17))["isError"])
        self.runtime.done("Declined.")
        with patch.object(self.runtime, "send_turn"):
            self.runtime.proc = Mock()
            self.runtime.ask("Please try again.")
            self.runtime.proc = None
        self.assertFalse(t.call("move_stage", dict(direction="-X",steps=17))["isError"])
        def yes(box):
            next(b for b in box.buttons() if box.buttonRole(b)==QMessageBox.AcceptRole).click()
        with patch.object(QMessageBox, "exec_", yes):
            self.assertFalse(t.call("request_run", {})["isError"])
            self.t.wait()
            self.assertTrue(t.call("request_run", {})["isError"])
        self.assertEqual((self.t.mc.get_x(),self.t.mc.get_y()),(-17,0))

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
        self.assertFalse(self.p.native_mode.isChecked())
        self.assertIsNone(self.p.pending)
        self.assertFalse(self.p.api_key)
        self.assertTrue(old.call("stage",{})["isError"])

    def test_native_scan_and_reviewed_image(self):
        tools = self.begin()
        self.assertFalse(tools.call("edit_scan", dict(detector="photos",mode="smart",
            first_axis="vertical",x_steps="31",y_steps="42",empty_frames="2"))["isError"])
        self.assertFalse(tools.call("edit_scan",dict(x_steps="27"))["isError"])
        scan = tools.drafts()["scan"]
        self.assertEqual((scan["x_steps"],scan["y_steps"],scan["empty_frames"]),(27,42,2))
        with patch.object(self.p.instrument_link,"image",side_effect=[None,b"image"]) as capture:
            self.assertTrue(tools.call("desktop_view",{})["isError"])
            capture.assert_called_once_with(embedded=True, desktop=True)
            self.assertEqual(tools.call("view",{})["content"][1]["data"],"aW1hZ2U=")
        self.assertIsNone(self.t.scan.worker)

    def test_audio_requires_consent_and_only_starts_after_provider_ready(self):
        self.configure(OPENAI)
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
