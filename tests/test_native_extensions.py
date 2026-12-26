"""Exercise real Qt simulator state independently of any model's chosen language."""
from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile

import numpy as np
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QMessageBox

from tools.compare_agent import fixture, wait_until
from flake_searcher.native_archive import Archive
from flake_searcher.native_tools import NativeTools
from flake_searcher.provider_controls import CLAUDE, OPENAI
from flake_searcher.scan_history import Record


class SavedTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.folder = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch("flake_searcher.native_archive.root", return_value=self.folder))
        self.trial = fixture(stack, self.folder)
        p = self.panel = self.trial.p
        p.provider.setCurrentIndex(OPENAI)
        p.api_key = "not-a-real-credential"
        p.catalog_ready([dict(id="mock", tools=True, checked=True, vision=True)])
        self.assertTrue(p.in_app)
        self.r = p.native

    def begin(self):
        r = self.r
        r.claude = False
        r.identity = r.current()
        r.active = r.busy = r.vision = True
        r.tools = NativeTools(r)
        r.thread, r.turn = "test-thread", "test-turn"
        return r.tools

    def test_full_native_file_and_visible_history_survive_restart(self):
        a = Archive(self.r.current())
        a.session_id = str(uuid4())
        a.source = self.folder / f"rollout-2026-01-02T12-01-00-{a.session_id}.jsonl"
        a.source.write_bytes(b'{"event":"fake measurement"}\n')
        for i in range(15):
            a.commit("q"*2200+str(i), "a"*3250)
        with ZipFile(a.file) as z:
            self.assertEqual(z.namelist(), ["visible.json", "session.jsonl"])
            self.assertNotIn(self.panel.api_key.encode(), z.read("visible.json"))
        b = Archive(self.r.current())
        b.read(a.file)
        self.assertEqual(b.turns, a.turns)
        self.assertEqual(b.restore(SimpleNamespace(home=self.folder)).read_bytes(), a.source.read_bytes())
        with self.assertRaises(ValueError):
            Archive((CLAUDE,"mock")).read(a.file)
        with self.assertRaises(ValueError):
            Archive((OPENAI,"other")).read(a.file)
        self.r.archive = b
        tools = self.begin()
        self.r.resuming = True
        with patch.object(self.r, "rpc") as rpc:
            self.r.cwd = self.folder
            self.r.start_thread()
            self.assertEqual(rpc.call_args.args[1], "thread/resume")
            self.assertEqual(rpc.call_args.kwargs["threadId"], a.session_id)
        self.r.from_codex(dict(id=2,result=dict(model="mock",thread=dict(id="other"))))
        self.assertFalse(self.r.active)
        self.assertTrue(tools.call("request_run", {})["isError"])
        self.panel.clear_chat()
        self.assertIsNone(self.r.archive)
        self.assertTrue(a.file.exists())

    def test_bad_checkpoint_does_not_replace_previous(self):
        a = Archive(self.r.current())
        a.session_id = str(uuid4())
        a.source = self.folder / "test.jsonl"
        a.source.write_bytes(b"checkpoint")
        a.commit("good", "reply")
        with patch("flake_searcher.native_archive.os.replace",side_effect=OSError):
            with self.assertRaises(OSError):
                a.commit("failed", "discard")
        a.read(a.file)
        self.assertEqual(a.turns, [["good", "reply"]])
        with self.assertRaises(ValueError):
            a.restore(SimpleNamespace(home=self.folder))

    def test_watch_is_read_only_coalesces_and_expires(self):
        tools = self.begin()
        p, r, scan = self.panel, self.r, self.trial.scan
        scan.worker = Mock()
        self.addCleanup(setattr, scan, "worker", None)
        scan.scan_counts = dict(state="running", positions=3)
        scan.latest_frame = (2, 3, np.zeros((20,20,3), dtype=np.uint8), 0, 0)
        w = r.observer
        w.arm(r.current(), scan.worker, "Review changes", True)
        with patch.object(r, "ask") as ask, patch("flake_searcher.scan_observer.measure",return_value={}):
            w.poll()
            ask.assert_not_called()
            r.busy = False
            w.poll()
            self.assertTrue(ask.call_args.kwargs["picture"])
            self.assertTrue(ask.call_args.kwargs["observation"])
            w.next = 0
            w.poll()
            ask.assert_called_once()
            scan.scan_number += 1
            w.poll()
            self.assertFalse(w.timer.isActive())
        r.observing = r.busy = True
        tools.read_only = True
        self.assertTrue(tools.call("stop_motion", {})["isError"])
        self.assertTrue(tools.call("request_run", {})["isError"])
        self.assertTrue(tools.call("desktop_view", {})["isError"])
        self.assertTrue(tools.call("scan_history", dict(offset=0,show_folder=False))["isError"])

    def test_voice_correction_waits_for_cancel_ack(self):
        self.begin()
        p, r = self.panel, self.r
        r.proc = Mock()
        self.addCleanup(setattr, r, "proc", None)
        p.interrupt_voice = True
        p.hands_free.blockSignals(True)
        p.hands_free.setChecked(True)
        p.hands_free.blockSignals(False)
        with patch.object(r,"send_turn") as send, patch.object(p.voice,"listen"):
            p.heard("Wait, what about the other sample?")
            self.assertTrue(r.cancelling)
            send.assert_not_called()
            r.cancelled()
            QTest.qWait(10)
            send.assert_called_once()
            self.assertEqual(r.question, "Wait, what about the other sample?")
            self.assertIsNone(p.pending)

    def test_history_is_consented_and_redacts_private_paths_and_models(self):
        t = self.begin()
        self.trial.scan.journal.session = [Record("2026-01-01T12:00:00", "smart", ["private-name"],
                                                  str(self.folder), seconds=80, regions=4)]
        with patch("flake_searcher.desktop_review.confirm",return_value=False) as confirm:
            params = dict(offset=0,show_folder=True)
            self.assertTrue(t.call("scan_history", params)["isError"])
            confirm.return_value = True
            result = t.call("scan_history", params)
            self.assertFalse(result["isError"])
            self.assertNotIn(str(self.folder), str(result))
            self.assertNotIn("private-name", str(result))
            self.assertEqual(json.loads(result["content"][0]["text"])["newest_first"][0]["regions"],4)
            self.assertTrue(self.panel.log.folders)

    def test_actual_simulated_jog_result_reaches_runtime(self):
        t = self.begin()
        r = self.r
        self.assertFalse(t.call("move_stage",dict(direction="-X", steps=17))["isError"])
        with patch.object(QMessageBox, "exec_", side_effect=AssertionError("duplicate modal")), patch.object(r, "write") as send:
            r.from_codex(dict(method="item/tool/call",id=34,params=dict(threadId=r.thread,
                turnId=r.turn,tool="request_run",arguments={})))
            send.assert_not_called()
            self.assertTrue(self.panel.decline.isVisible())
            self.panel.apply.click()
            wait_until(lambda: send.called, 3)
            report = json.loads(send.call_args.args[0]["result"]["contentItems"][0]["text"])
            self.assertEqual(report["controller_result"]["acknowledged_delta_steps"],-17)
            self.assertEqual(report["actual_motion"], "unverified")
            self.assertEqual(self.trial.mc.get_x(),-17)

    def test_stage_reports_reference_continuity_without_disclosing_identity(self):
        from test_motion_controller import DynamicSerial, controller_with
        t = self.begin()
        mc = self.trial.mc
        def read():
            report = json.loads(t.call("stage", {})["content"][0]["text"])
            ref = report["reading"]["coordinate_reference"]
            return (ref["same_connection_as_last_agent_travel"], ref["unchanged_since_last_agent_travel"],
                    ref["same_connection_as_last_scan"])
        self.assertEqual(read(), (None, None, None))
        self.trial.scan.scan_connection = mc.connection_id
        self.panel.axes.prepare("move_stage", (("direction", "+X"), ("steps", "10")))
        self.panel.apply.click()
        self.trial.wait()
        self.assertEqual(mc.get_x(), 10)
        self.assertEqual(read(), (True, True, True))
        mc.move_x(-10, speed=.1)
        mc.move_x(10, speed=.1)
        self.assertEqual(read(), (True, False, True))
        mc.disconnect()
        self.assertEqual(read(), (None, None, None))
        new = controller_with(DynamicSerial())
        new.move_x(10, speed=.1)
        self.trial.window.manual_tab.motion_controller = new
        self.assertEqual(read(), (False, False, False))

    def test_connect_returns_result_and_boundary_carries_goal_through_review(self):
        from test_motion_controller import DynamicSerial, controller_with
        t = self.begin()
        p = self.panel
        self.trial.mc.disconnect()
        device = DynamicSerial()
        with patch("flake_searcher.agent_actions.ports", return_value={"private": "COM5"}), \
                patch("flake_searcher.agent_actions.QInputDialog.getItem", return_value=("private", True)) as choose, \
                patch("flake_searcher.agent_actions.verified_controller", return_value=controller_with(device)):
            for _ in range(2):
                result = t.call("controls", dict(action="connect", detail=""))
                self.assertFalse(result["isError"])
                self.assertIn("ready", str(result))
                self.assertNotIn("COM5", str(result))
            choose.assert_called_once()
        self.assertIsNone(p.pending)
        self.assertFalse(t.call("preview_boundary", dict(target="top left"))["isError"])
        self.assertEqual(p.axes.proposal[0], "probe")
        self.assertFalse(device.writes)
        self.r.done("Choose whether to test the axes.")
        with patch.object(self.trial.window.image_frame_manager, "get_screenshot",
                          return_value=np.full((90, 120, 3), 90, np.uint8)):
            self.trial.probe("left", "down")
        self.assertEqual(p.axes.proposal[0], "save")
        p.apply.click()
        self.assertEqual(p.axes.proposal[:2], ("corner", "top left"))
        self.assertEqual(p.axes.active().x, "left")
        self.assertEqual(p.axes.active().y, "down")
        self.assertIsNone(p.travel.active)

    def test_disconnected_preview_keeps_signed_values_through_connection(self):
        from test_motion_controller import DynamicSerial, controller_with
        t = self.begin()
        self.trial.mc.disconnect()
        device = DynamicSerial()
        with patch("flake_searcher.agent_actions.ports", return_value={"private": "COM5"}), \
                patch("flake_searcher.agent_actions.QInputDialog.getItem", return_value=("private", True)) as choose, \
                patch("flake_searcher.agent_actions.verified_controller", return_value=controller_with(device)):
            self.assertTrue(t.call("move_stage", dict(direction="+X", steps=-17))["isError"])
            choose.assert_not_called()
            result = t.call("move_stage", dict(direction="-Y", steps=41))
            self.assertFalse(result["isError"])
            choose.assert_called_once()
            self.assertEqual(t.drafts()["motion"]["moves"][0]["signed_steps"], -41)
            self.assertFalse(t.call("motion_rate", dict(axis="Y", rev_per_second=.05))["isError"])
            self.assertEqual(t.drafts()["motion"]["moves"][0]["signed_steps"], -41)
            self.assertFalse(device.writes)

    def test_declined_connect_does_not_prompt_again_or_move(self):
        t = self.begin()
        self.trial.mc.disconnect()
        with patch("flake_searcher.agent_actions.ports", return_value={"label":"COM1"}), \
                patch("flake_searcher.agent_actions.QInputDialog.getItem", return_value=("", False)) as choose, \
                patch("flake_searcher.agent_actions.verified_controller") as opened:
            for _ in range(2):
                self.assertTrue(t.call("controls", dict(action="connect", detail=""))["isError"])
            choose.assert_called_once()
            opened.assert_not_called()
        self.assertIsNone(self.panel.pending)
        self.assertTrue(t.call("move_stage", dict(direction="+X"))["isError"])

    def test_stale_or_declined_inline_decision_returns_once_without_motion(self):
        p, r = self.panel, self.r
        t = self.begin()
        t.call("move_stage",dict(direction="-X", steps=17))
        result = t.call("request_run", {})
        sent = Mock()
        r.deliver_tool(result, sent)
        self.trial.window.manual_tab.x_angle_bx.setValue(42)
        p.apply.click()
        wait_until(lambda: sent.called, 2)
        sent.assert_called_once()
        self.assertTrue(result["isError"])
        self.assertIsNone(p.pending)
        self.assertTrue(t.read_only)
        self.assertFalse(self.trial.mc.ser.writes)

    def test_enter_replaces_busy_reply_after_ack_unless_text_changed(self):
        p, r = self.panel, self.r
        tools = self.begin()
        self.assertFalse(tools.call("move_stage", dict(direction="-Y", steps=38))["isError"])
        request = tools.call("request_run", {})
        sent = Mock()
        r.deliver_tool(request, sent)
        r.proc = Mock()
        self.addCleanup(setattr, r, "proc", None)
        p.entry.setText("What else do we know about the sample?")
        with patch.object(r, "send_turn") as send:
            p.entry.returnPressed.emit()
            self.assertTrue(r.cancelling)
            send.assert_not_called()
            r.cancelled()
            QTest.qWait(15)
            send.assert_called_once()
            self.assertEqual(r.question, "What else do we know about the sample?")
            self.assertIsNone(p.pending)
            self.assertEqual(p.axes.describe_draft()["moves"][0]["signed_steps"], -38)
            self.assertTrue(tools.call("request_run", {})["isError"])
            self.assertFalse(tools.call("motion_rate", dict(axis="Y", rev_per_second=.09))["isError"])
            self.assertEqual(p.axes.describe_draft()["moves"][0]["signed_steps"], -38)
            self.assertFalse(self.trial.mc.ser.writes)
            sent.assert_not_called()
            r.turn = "next"
            p.entry.setText("Wait")
            p.entry.returnPressed.emit()
            p.entry.setText("Revising")
            r.cancelled()
            QTest.qWait(15)
            send.assert_called_once()
            self.assertEqual(p.entry.text(), "Revising")

    def test_nested_scan_preview_waits_for_real_result_and_cannot_restart(self):
        t = self.begin()
        p, r = self.panel, self.r
        self.assertFalse(t.call("edit_scan", dict(detector="photos", mode="smart",
            first_axis="vertical", x_steps="15", y_steps="28"))["isError"])
        result = t.call("request_run", {})
        send = Mock()
        r.deliver_tool(result, send)
        def cancel_preview(*args, **kwargs):
            QTest.qWait(150)
            send.assert_not_called()
            return "Cancelled"
        with patch.object(self.trial.scan, "smart_scan", side_effect=cancel_preview) as preview:
            p.apply.click()
            preview.assert_called_once()
        wait_until(lambda: send.called, 2)
        send.assert_called_once()
        self.assertTrue(result["isError"])
        self.assertIsNone(p.pending)
        self.assertIsNone(self.trial.scan.worker)
        self.assertFalse(self.trial.mc.ser.writes)

    def test_stop_revokes_queued_correction_and_scan_values(self):
        tools = self.begin()
        p, r = self.panel, self.r
        self.assertFalse(tools.call("edit_scan", dict(detector="photos", mode="smart",
            x_steps="31", y_steps="42"))["isError"])
        r.proc = Mock()
        self.addCleanup(setattr, r, "proc", None)
        with patch.object(r, "send_turn") as send:
            p.entry.setText("Reduce only Y.")
            p.entry.returnPressed.emit()
            self.assertIsNone(p.pending)
            self.assertIsNone(p.scan_chat.token)
            self.assertEqual(tools.drafts()["scan"]["x_steps"], 31)
            r.cancelled()
            p.stop_scan()
            QTest.qWait(30)
            send.assert_not_called()
            self.assertIsNone(tools.drafts()["scan"])
            self.assertFalse(self.trial.mc.ser.writes)

    def test_unverified_view_directions_never_guess_motors(self):
        t = self.begin()
        for side in ("left", "up", "down", "right"):
            self.assertTrue(t.call("move_stage", dict(direction=side))["isError"])
        self.assertIsNone(self.panel.pending)
        self.assertFalse(self.trial.mc.ser.writes)

    def test_incomplete_move_reaches_claude_as_failure_without_private_driver_text(self):
        from test_motion_controller import FakeSerial, speed_ack
        t = self.begin()
        p, r = self.panel, self.r
        r.claude = True
        port = FakeSerial([speed_ack(781), b"X moved 10 steps.\r\n"] * 69 +
                          [speed_ack(781), OSError("private driver details")])
        self.trial.mc.ser = port
        t.call("move_stage", dict(direction="+X", steps=1000))
        t.call("motion_rate", dict(axis="X", rev_per_second=.1))
        with patch.object(r, "write") as send:
            r.from_claude(dict(type="control_request", request_id="move",
                request=dict(subtype="mcp_message", server_name="flake", message=dict(
                    jsonrpc="2.0", id=9, method="tools/call", params=dict(name="request_run", arguments={})))))
            send.assert_not_called()
            p.apply.click()
            wait_until(lambda: send.called, 4)
            send.assert_called_once()
            result = send.call_args.args[0]["response"]["response"]["mcp_response"]["result"]
            receipt = json.loads(result["content"][0]["text"])["controller_result"]
            self.assertEqual(receipt["acknowledged_delta_steps"], 690)
            self.assertFalse(receipt["completed"])
            self.assertEqual(receipt["communication_failure"]["phase"], "X move")
            self.assertNotIn("private driver", str(result))
            self.assertIn("Position unknown", p.log.toPlainText())
            self.assertFalse(port.is_open)
            self.assertEqual(len(port.writes), 140)
            self.assertTrue(t.read_only)

    def test_js_calculation_requires_review_and_has_no_host_bindings(self):
        from flake_searcher.lab_compute import calculate
        source = "return [Math.sqrt(81),typeof require,typeof process,typeof Qt]"
        self.assertEqual(calculate(source, lambda: True), [9,"undefined","undefined","undefined"])
        tools = self.begin()
        with patch("PyQt5.QtWidgets.QDialog.exec_", return_value=0), \
                patch("flake_searcher.lab_compute.calculate") as calc:
            self.assertTrue(tools.call("calculate", dict(source=source))["isError"])
            calc.assert_not_called()

    def test_navigation_blocks_connected_stage_and_consumes_reference(self):
        from flake_searcher.desktop_review import DisplayReference
        tools = self.begin()
        ref = self.folder / "panel.png"
        self.panel.grab().save(str(ref))
        tools.display = DisplayReference(self.panel.screen(), ref.read_bytes())
        with patch("flake_searcher.desktop_review.confirm") as approve:
            self.assertTrue(tools.call("navigate_display",dict(x=40,y=40,action="click"))["isError"])
            approve.assert_not_called()
            self.assertIsNone(tools.display)

    def test_approved_navigation_requires_fresh_pixels_and_only_fires_once(self):
        from flake_searcher.desktop_review import DisplayReference
        tools = self.begin()
        ref = self.folder / "panel.png"
        self.panel.grab().save(str(ref))
        t = tools.display = DisplayReference(self.panel.screen(), ref.read_bytes())
        fake = Mock()
        target = t.destination(200, 100)
        with patch.object(self.trial.mc, "is_connected", return_value=False), \
                patch.object(t, "unchanged", return_value=True), \
                patch("flake_searcher.desktop_review.QApplication") as app, \
                patch("flake_searcher.desktop_review.confirm", return_value=True), \
                patch("flake_searcher.desktop_review.QCursor") as cursor, \
                patch.dict("sys.modules", {"pyautogui":fake}):
            app.queryKeyboardModifiers.return_value = app.mouseButtons.return_value = False
            cursor.pos.return_value = target
            params = dict(x=200, y=100, action="click")
            self.assertFalse(tools.call("navigate_display",params)["isError"])
            self.assertTrue(tools.call("navigate_display",params)["isError"])
            fake.click.assert_called_once()
            tools.display = t
            t.unchanged.side_effect = [True,False]
            self.assertTrue(tools.call("navigate_display",params)["isError"])
            fake.click.assert_called_once()

    def test_real_starter_detector_returns_counts_only_to_agent(self):
        from flake_searcher.agent import starter_path
        self.begin()
        r, w = self.r, self.trial.window
        w.A_Eye_Tab.select_model(str(starter_path("bn-thin-5x")))
        image = np.full((240, 360, 3), [201, 93, 171], np.uint8)
        with patch.object(w.image_frame_manager, "get_screenshot", return_value=image), \
                patch("flake_searcher.desktop_review.confirm", side_effect=AssertionError("unexpected prompt")), \
                patch.object(r, "write") as send:
            r.from_codex(dict(method="item/tool/call",id=39,params=dict(threadId=r.thread,
                turnId=r.turn,tool="check_detector",arguments={})))
            wait_until(lambda: send.called, 4)
            items = send.call_args.args[0]["result"]["contentItems"]
            self.assertEqual([i["type"] for i in items], ["inputText"])
            self.assertEqual(json.loads(items[0]["text"])["local_detection"], self.panel.last_check[1])
            self.assertEqual(self.trial.mc.get_x(), 0)

    def test_microscope_and_find_share_one_capture_per_turn(self):
        from flake_searcher.library import starter_path
        tools = self.begin()
        w = self.trial.window
        w.A_Eye_Tab.select_model(starter_path("gr-monolayer-5x"))
        rgb = np.full((240, 360, 3), [201, 93, 171], np.uint8)
        dialogs = []
        def approve(box):
            dialogs.append(box.windowTitle())
            self.assertIsNotNone(box.checkBox())
            self.assertFalse(box.checkBox().isChecked())
            return QMessageBox.Yes
        with patch.object(w.image_frame_manager, "get_screenshot", return_value=rgb) as grab, \
                patch.object(QMessageBox, "exec_", approve):
            first = tools.call("view", {})
            self.assertFalse(first["isError"])
            self.assertEqual(first["content"][1]["type"], "image")
            self.assertEqual(len(tools.call("view", {})["content"]), 1)
            self.assertFalse(tools.call("check_detector", {})["isError"])
            wait_until(lambda: self.panel.last_check is not None, 5)
            np.testing.assert_array_equal(self.panel.last_check[2], rgb[:, :, ::-1])
            self.assertEqual(grab.call_count, 1)
            self.assertEqual(len(dialogs), 1)
            self.r.turn = "another"
            self.assertFalse(tools.call("check_detector", {})["isError"])
            wait_until(lambda: self.panel.last_check is not None, 5)
            self.assertFalse(tools.call("view", {})["isError"])
            self.assertEqual(grab.call_count, 2)
            self.assertEqual(len(dialogs), 2)

    def test_image_permission_ends_on_area_change_and_decline_blocks_reprompt(self):
        tools = self.begin()
        p = self.panel
        rgb = np.zeros((150, 160, 3), np.uint8)
        def allow(box):
            box.checkBox().setChecked(True)
            return QMessageBox.Yes
        with patch.object(p.host.image_frame_manager, "get_screenshot", return_value=rgb), \
                patch.object(QMessageBox, "exec_", allow):
            self.assertFalse(tools.call("view", {})["isError"])
        self.assertTrue(p.end_sharing.isVisible())
        with patch.object(p.host.image_frame_manager, "get_screenshot", return_value=rgb), \
                patch.object(QMessageBox, "exec_", return_value=QMessageBox.Cancel) as dialog:
            self.r.turn = "new"
            self.assertFalse(tools.call("view", {})["isError"])
            dialog.assert_not_called()
            with patch.object(p.travel, "view_key", return_value=(8, 10, 20, 30)):
                self.r.update_status()
                self.assertFalse(p.end_sharing.isVisible())
                self.assertTrue(tools.call("view", {})["isError"])
                self.assertTrue(tools.call("view", {})["isError"])
                dialog.assert_called_once()
        self.r.allow_sharing()
        self.panel.clear_chat()
        self.assertIsNone(self.r.share_area)

    def test_detector_identity_switch_and_private_redaction(self):
        from flake_searcher.library import EXAMPLES, display_name, bundled_detectors, models_in
        tools = self.begin()
        w = self.trial.window
        find = w.A_Eye_Tab
        def read():
            return json.loads(tools.call("detectors", {})["content"][0]["text"])["reading"]
        self.assertEqual(set(bundled_detectors().values()), set(models_in(EXAMPLES)))
        first = EXAMPLES / "Graphene-monolayer-5x-Contours-CNN.flake.json"
        second = EXAMPLES / "hBN-thin-5x-Colour-RGB.flake.json"
        find.select_model(first)
        self.assertEqual(read()["models"], [display_name(first)])
        self.assertIn("CNN", read()["find"]["slots"]["A"]["type"])
        with patch("flake_searcher.desktop_review.confirm", return_value=True) as approve:
            self.assertTrue(tools.call("select_detector", dict(slot="A", label="../secret.h5"))["isError"])
            approve.assert_not_called()
            self.assertFalse(tools.call("select_detector", dict(slot="B", label=display_name(second)))["isError"])
            self.assertEqual(read()["find"]["slots"]["B"]["label"], display_name(second))
            self.assertFalse(tools.call("select_detector", dict(slot="B", label=""))["isError"])
            self.assertFalse(tools.call("select_detector", dict(slot="A", label=display_name(second)))["isError"])
        self.assertEqual(find.pipeline.active_path, second)
        with patch("flake_searcher.desktop_review.confirm", return_value=False):
            self.assertTrue(tools.call("select_detector", dict(slot="A", label=display_name(first)))["isError"])
        self.assertEqual(find.pipeline.active_path, second)
        private = self.folder / "private-lab-name.flake.json"
        private.write_bytes(first.read_bytes())
        find.select_model(private)
        self.assertNotIn("private-lab-name", json.dumps(read()))
        self.assertEqual(read()["models"], ["custom detector"])

    def test_training_advice_reuses_native_thread_and_blocks_changes(self):
        tools = self.begin()
        r = self.r
        r.busy = False
        r.proc = Mock()
        self.addCleanup(setattr, r, "proc", None)
        done = self.panel.training_answer = Mock()
        with patch.object(r, "rpc") as rpc:
            r.ask("A scientific question", observation=True)
            self.assertEqual(rpc.call_args.kwargs["threadId"], "test-thread")
            self.assertTrue(tools.call("move_stage",dict(direction="+X",steps=43))["isError"])
            self.assertTrue(tools.call("stop_motion",{})["isError"])
            r.done("Review counts.")
            done.assert_called_once_with("Review counts.")
            self.assertIsNone(self.panel.training_answer)

    def test_delayed_observation_labels_original_and_current_counts(self):
        self.begin()
        self.r.sample = (3, 4)
        self.trial.scan.scan_number = 3
        self.trial.scan.scan_counts = dict(state="finished", positions=20, candidate_regions=40)
        self.r.done("Eight candidates at sampling time.")
        shown = self.panel.log.toPlainText()
        self.assertIn("Scan 3, field 4", shown)
        self.assertIn("finished at 20 fields with 40 candidate regions", shown)
        self.assertIn("Eight candidates at sampling time.", shown)
