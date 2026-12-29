"""The comparison records outcomes without prescribing an answer or tool order."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from tools.native_comparison import fixture, observe, plain_thread
from flake_searcher.provider_controls import OPENAI
from flake_searcher.native_tools import NativeTools


class NativeComparisonTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.t = fixture(stack, self.folder)
        p = self.p = self.t.p
        p.provider.setCurrentIndex(OPENAI)
        p.api_key = "fixture"
        p.catalog_ready([dict(id="fixture", effort=[], checked=True, tools=True, vision=True)])
        self.assertTrue(p.in_app)

    def test_multiple_approaches_no_score(self):
        r = self.p.native
        r.identity = r.current()
        r.tools = NativeTools(r)
        r.active = True
        paths = iter([[], ["drafts", "stage"], ["stage", "drafts"]])

        def send(prompt):
            r.busy = True
            for action in next(paths):
                r.tools.call(action, {})
            r.done(prompt)
        rows = []
        with patch.object(self.t, "send", send):
            observe(self.t, ["A", "B", "C"], lambda **data: rows.append(data))
        self.assertEqual([[t["tool"] for t in row["tools"]] for row in rows],
                         [[], ["drafts","stage"], ["stage","drafts"]])
        self.assertTrue(all("score" not in row and row["position"] == (0,0) for row in rows))

    def test_plain_keeps_same_provider_without_lab_tools(self):
        runtime = Mock()
        runtime.identity = (2, "test-model", 0)
        plain_thread(runtime)
        kwargs = runtime.rpc.call_args.kwargs
        self.assertNotIn("dynamicTools", kwargs)
        self.assertNotIn("developerInstructions", kwargs)
        self.assertEqual(kwargs["model"], "test-model")
        self.assertEqual(kwargs["modelProvider"], "localflake")
        self.assertFalse(kwargs["allowProviderModelFallback"])

    def test_local_export_never_shares_files_or_approvals(self):
        from PyQt5.QtCore import QTimer
        from PyQt5.QtWidgets import QApplication, QFileDialog, QDialogButtonBox
        target = self.folder / "conversation.md"
        self.p.native.recent = [dict(user="Sample",assistant="Cedar")]
        self.p.line("Assistant", "Cedar")
        def click_save():
            box = QApplication.activeModalWidget()
            buttons = box.findChild(QDialogButtonBox)
            buttons.button(QDialogButtonBox.Save).click()
        with patch.object(QFileDialog,"getSaveFileName",return_value=(str(target),"")):
            QTimer.singleShot(20,click_save)
            self.p.save_conversation()
        self.assertIn("Cedar",target.read_text(encoding="utf8"))
        self.assertIsNone(self.p.native.attachment)
        self.assertFalse(self.p.pending)

    def test_provider_voice_respects_selected_audio_path(self):
        with patch("PyQt5.QtWidgets.QMessageBox.question", return_value=0x4000), \
                patch("PyQt5.QtWidgets.QInputDialog.getItem",return_value=("cedar",True)):
            self.p.voice.select_route(self.p, "openai")
        self.assertEqual(self.p.voice.waveform, "browser")
        self.p.voice.waveform = "standard"
        self.assertEqual(self.p.voice.route, {"provider":"openai","voice":"cedar"})
        with patch.object(self.p.native,"start_voice") as realtime, \
                patch.object(self.p.voice,"speak",return_value=True):
            self.p.hands_free.setChecked(True)
            self.p.hands_free.setChecked(False)
            realtime.assert_not_called()
