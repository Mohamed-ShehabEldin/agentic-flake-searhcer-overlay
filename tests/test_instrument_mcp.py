"""Exercise the real Qt panel and the stdio channel with a simulated controller."""
import base64
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.compare_agent import fixture, wait_until
from flake_searcher import instrument_mcp
from flake_searcher.instrument_tools import InstrumentTools
from PyQt5.QtCore import QProcess
from PyQt5.QtWidgets import QMessageBox


class InstrumentTests(unittest.TestCase):
    def setUp(self):
        stack = self.stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.t = fixture(stack, root)
        self.p = self.t.p
        self.link = self.p.instrument_link
        self.tools = InstrumentTools(self.p, True, (root / "stage.png").read_bytes)

    def assert_stationary(self):
        self.assertEqual((self.t.mc.get_x(), self.t.mc.get_y()), (0, 0))
        self.assertFalse(self.p.travel.active)
        self.assertIsNone(self.t.scan.worker)

    def test_simulator_has_no_approval_tool(self):
        names = {item["name"] for item in self.tools.tools()}
        self.assertTrue({"view", "stage", "detectors", "drafts", "calibrate_axes"} <= names)
        self.assertFalse({"approve", "apply", "start_scan", "instrument"} & names)
        spec = next(t for t in self.tools.tools() if t["name"] == "calibrate_axes")
        self.assertFalse({"motor", "observation"} & spec["inputSchema"]["properties"].keys())
        self.assertTrue(self.tools.call("calibrate_axes", {"motor": "X", "steps": 10})["isError"])
        for name, args in [("approve", {}), ("calibrate_axes", {"steps": -1}),
                           ("calibrate_axes", {"observation": "left"}), ("stage", {"port": 3})]:
            self.assertTrue(self.tools.call(name, args)["isError"])
        request = dict(jsonrpc="2.0", method="tools/call",
                       params=dict(name="calibrate_axes", arguments=dict(steps=500)))
        self.assertIsNone(instrument_mcp.dispatch(request, self.tools))
        result = instrument_mcp.dispatch(dict(request, id=0, method="exec"), self.tools)
        self.assertEqual(result["error"]["code"], -32601)
        self.assertIsNone(self.p.pending)
        self.assert_stationary()

    def test_scan_preview_patch(self):
        args = dict(mode="smart", detector="photos", first_axis="vertical", x_steps="31",
                    y_steps="42", empty_frames="2")
        for change in (args, dict(x_steps="27")):
            result = self.tools.call("edit_scan", change)
            self.assertFalse(result["isError"], result)
        plan = self.tools.drafts()["scan"]
        self.assertEqual((plan["first_axis"], plan["x_steps"], plan["y_steps"], plan["empty_frames"]),
                         ("vertical", 27, 42, 2))
        self.assert_stationary()

    def connect(self):
        proc = self.proc = QProcess()
        def cleanup():
            self.link.close()
            if proc.state() != QProcess.NotRunning:
                proc.kill()
                proc.waitForFinished(3000)
        self.stack.callback(cleanup)
        proc.start(sys.executable, [str(Path(instrument_mcp.__file__).resolve()),
                                    "--connect", self.link.listen()])
        self.assertTrue(proc.waitForStarted(10000))
        result = self.rpc("initialize", protocolVersion="2025-06-18")
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertTrue(self.rpc("tools/list")["tools"])
        self.assertFalse(self.link.authorized)

    def send(self, method, **params):
        request = dict(jsonrpc="2.0", id=1, method=method, params=params)
        self.proc.write(json.dumps(request).encode() + b"\n")

    def rpc(self, method, **params):
        self.send(method, **params)
        wait_until(lambda: self.proc.canReadLine() or self.proc.state() == QProcess.NotRunning, 15)
        self.assertTrue(self.proc.canReadLine(), bytes(self.proc.readAllStandardError()))
        return json.loads(bytes(self.proc.readLine()))["result"]

    def test_no_modal_during_motion_and_no_stale_preview(self):
        self.connect()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                patch.object(self.t.window.manual_tab, "has_active_motion", return_value=True):
            self.assertTrue(self.rpc("tools/call", name="view")["isError"])
            self.assertFalse(self.link.authorized)
        def change_stage(*args):
            self.t.window.manual_tab.x_angle_bx.setValue(18)
            return QMessageBox.Yes
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.assertFalse(self.rpc("tools/call", name="stage")["isError"])
        with patch.object(QMessageBox, "question", side_effect=change_stage):
            self.assertTrue(self.rpc("tools/call", name="calibrate_axes")["isError"])
        self.assertIsNone(self.p.pending)
        self.assert_stationary()

    def test_decline_session(self):
        self.connect()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            self.send("tools/call", name="stage")
            wait_until(lambda: self.link.client is None, 5)
        self.assertFalse(self.link.authorized)
        self.assertFalse(self.proc.canReadLine())
        self.assert_stationary()

    def test_app_link_proposes_and_clears(self):
        self.connect()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as dialog:
            stage = self.rpc("tools/call", name="stage")
            self.assertFalse(stage["isError"])
            self.assertIsNone(json.loads(stage["content"][0]["text"])["simulation"])
            self.assertTrue(self.link.authorized)
            for args in (dict(steps=800), dict(y_steps=610)):
                reply = self.rpc("tools/call", name="calibrate_axes", arguments=args)
                self.assertFalse(reply["isError"], reply)
            self.assertEqual(dialog.call_count, 3)
        moves = self.p.axes.describe_draft()["moves"]
        self.assertEqual([(m["signed_steps"], m["rev_s"]) for m in moves], [(800, .04), (610, .06)])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            self.assertTrue(self.rpc("tools/call", name="calibrate_axes", arguments=dict(steps=9))["isError"])
        self.assertEqual(self.p.axes.describe_draft()["moves"], moves)
        self.p.clear_chat()
        self.assertIsNone(self.link.client)
        self.assertIsNone(self.p.pending)
        self.assertIsNone(self.p.axes.describe_draft())
        self.assert_stationary()

    def test_image_is_individually_approved_and_stop_disconnects(self):
        import numpy as np
        self.connect()
        rgb = np.random.default_rng(1).integers(0, 256, (300, 400, 3), dtype=np.uint8)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                patch.object(self.t.window.image_frame_manager, "get_screenshot", return_value=rgb), \
                patch.object(QMessageBox, "exec_", side_effect=[QMessageBox.Yes, QMessageBox.Cancel]):
            result = self.rpc("tools/call", name="view")
            self.assertTrue(base64.b64decode(result["content"][1]["data"]).startswith(b"\x89PNG"))
            declined = self.rpc("tools/call", name="view")
            self.assertTrue(declined["isError"])
            self.assertNotIn("image/png", json.dumps(declined))
        self.p.stop_scan()
        self.assertIsNone(self.link.client)
        self.assert_stationary()
