"""Exercise voice UI and worker protocol without opening an audio device."""
import base64
import io
import os
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from PyQt5.QtCore import QPoint, QSize
from PyQt5.QtWidgets import QApplication
from flake_searcher import neural_voice
from flake_searcher.main_window import MainWindow


def partial(text):
    return b"partial " + base64.b64encode(text.encode()) + b"\r\n"


class SpeechUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.p = self.window.agent
        self.window.tab_widget.setCurrentWidget(self.p)
        self.app.processEvents()
        self.voice = self.p.voice
        self.voice.speaker = None
        self.voice.route = None

    def worker(self, hands_free=False):
        p = self.p
        if hands_free:
            p.hands_free.blockSignals(True)
            p.hands_free.setChecked(True)
            p.hands_free.blockSignals(False)
        else:
            with patch.object(self.voice, "listen"):
                p.talk.click()
        job = Mock()
        self.voice.listener = job
        self.voice.draft = not hands_free
        self.voice.input_hint = ""
        job.readAllStandardError.return_value = b""
        job.readAllStandardOutput.return_value = b""
        return job

    def test_revisions_preserve_draft_and_capture_geometry(self):
        p = self.p
        p.entry.setText("Find ")
        job = self.worker()
        with patch.object(p, "send") as send:
            event = partial("graphène")
            job.readAllStandardError.side_effect = [
                b"ready\r\nsound\npartial !!!\n" + event[:11],
                event[11:], partial("hBN") + partial("thin hBN"), b""]
            self.voice.ready(job)
            self.assertIn("sound", p.hint.text())
            self.assertTrue(p.caption.isHidden())
            self.voice.ready(job)
            self.assertEqual(p.caption.text(), "graphène")
            self.voice.ready(job)
            self.assertEqual(p.caption.text(), "thin hBN")
            self.assertEqual(p.entry.text(), "Find ")
            for size in (QSize(320, 240), QSize(1280, 720)):
                self.window.resize_capture_frame(size)
                self.app.processEvents()
                frame = self.window.image_frame
                origin = frame.mapToGlobal(QPoint())
                self.voice.preview.emit("test phrase " * 80)
                self.app.processEvents()
                self.assertEqual(frame.mapToGlobal(QPoint()), origin)
                self.assertEqual(frame.size(), size)
                self.assertTrue(p.caption.isVisible() and p.caption.isReadOnly())
                self.assertFalse(p.caption.geometry().intersects(p.entry.geometry()))
            job.readAllStandardOutput.return_value = b"thin boron nitride"
            self.voice.finish(job, 0)
            self.assertEqual(p.entry.text(), "Find thin boron nitride")
            self.assertTrue(p.caption.isHidden())
            send.assert_not_called()

    def test_hands_free_uses_only_final(self):
        p = self.p
        job = self.worker(hands_free=True)
        job.readAllStandardError.side_effect = [partial("stop"), partial("confirm return"), b""]
        with patch.object(p, "stop_scan") as stop, patch.object(p, "accept") as accept, \
                patch.object(p, "send") as send:
            self.voice.ready(job)
            self.voice.ready(job)
            self.assertEqual(p.caption.text(), "confirm return")
            self.assertTrue(p.use_draft.isHidden())
            send.assert_not_called()
            self.assertFalse(p.entry.text())
            job.readAllStandardOutput.return_value = b"list models"
            self.voice.finish(job, 0)
            self.voice.finish(job, 0)
            self.assertEqual(p.entry.text(), "list models")
            self.assertFalse(p.caption.text())
            send.assert_called_once_with()
            stop.assert_not_called()
            accept.assert_not_called()

    def test_cancel_and_stale_results(self):
        job = self.worker()
        job.readAllStandardError.return_value = partial("cancel")
        self.voice.ready(job)
        self.p.talk.click()
        self.assertFalse(self.p.caption.text())
        self.worker()
        job.readAllStandardOutput.return_value = b"stale"
        self.voice.ready(job)
        self.voice.finish(job, 0)
        self.assertFalse(self.p.caption.text() or self.p.entry.text())

    def test_mic_hint_is_specific_and_weak_speech_never_sends(self):
        for marker, message in [(b"quiet", "No input"), (b"noise", "Sound detected"),
                                (b"uncertain", "Speech detected")]:
            job = self.worker()
            job.readAllStandardError.return_value = marker + b"\n"
            self.voice.finish(job, 0)
            self.assertIn(message, self.p.log.toPlainText().splitlines()[-1])
            self.assertFalse(self.p.entry.text())
        job = self.worker(hands_free=True)
        job.readAllStandardError.return_value = partial("stop") + b"uncertain\n"
        with patch.object(self.p, "stop_scan") as stop, patch.object(self.p, "send") as send:
            self.voice.finish(job, 0)
            stop.assert_not_called()
            send.assert_not_called()
            self.assertIn("Speech detected", self.p.hint.text())

    def test_use_draft_requires_click_and_never_sends(self):
        p = self.p
        with patch.object(p, "send") as send, patch.object(p, "stop_scan") as stop:
            for case in ("active", "uncertain", "timeout"):
                p.entry.clear()
                job = self.worker()
                job.readAllStandardError.side_effect = [partial("stop"), b"uncertain\n"]
                self.voice.ready(job)
                if case == "uncertain":
                    self.voice.finish(job, 0)
                elif case == "timeout":
                    self.voice.finish()
                    self.assertIn("timed out", self.voice.last_error)
                self.assertFalse(p.use_draft.isHidden())
                self.assertFalse(p.entry.text())
                p.use_draft.click()
                self.assertEqual(p.entry.text(), "stop")
                self.assertTrue(p.use_draft.isHidden() and p.caption.isHidden())
                job.readAllStandardOutput.return_value = b"stale"
                self.voice.finish(job, 0)
                self.assertEqual(p.entry.text(), "stop")
            send.assert_not_called()
            stop.assert_not_called()

    def test_material_repair_requires_a_choice_and_only_edits_the_draft(self):
        from PyQt5.QtWidgets import QPushButton
        p = self.p
        phrase = "Find monolayer, dancing in the light."
        with patch.object(p, "send") as send:
            for draft in (True, False):
                p.entry.clear()
                p.dictating = draft
                p.heard(phrase)
                self.assertEqual(p.entry.text(), phrase)
                self.assertTrue(p.material_choices.isVisible())
                choices = {b.text(): b for b in p.material_choices.findChildren(QPushButton)}
                self.assertEqual(len(choices), 6)
                choices["WSe2"].click()
                self.assertEqual(p.entry.text(), "Find monolayer WSe2")
                self.assertTrue(p.material_choices.isHidden())
                p.entry.clear()
                p.heard(phrase)
                p.entry.setText("manual correction")
                choices["WS2"].click()
                self.assertEqual(p.entry.text(), "manual correction")
            send.assert_not_called()

    def test_recognized_material_and_spelled_formula(self):
        from flake_searcher.lab_guide import LabGuide
        from flake_searcher.material_words import speech_target
        for words, formula in (("tungsten diselenide", "WSe2"), ("tungsten diselnide", "WSe2"),
                               ("tungsten disulfide", "WS2"), ("W S E two", "WSe2"),
                               ("molybdenum diselenide", "MoSe2"), ("Mo S 2", "MoS2"),
                               ("molybdenum disulphide", "MoS2")):
            text = "Find monolayer " + words + " at 20x."
            self.assertEqual(speech_target(text), f"Find monolayer {formula} at 20x")
            guide = LabGuide()
            with patch("flake_searcher.lab_guide.model_files", return_value=[]):
                guide.models(text)
            self.assertEqual(guide.target, f"{formula} monolayer 20x")
        for text in ("Stop", "Do not find monolayer tungsten diselenide",
                     "Compare tungsten diselenide and tungsten disulfide",
                     "Find monolayer WSe2 or WS2", "Find monolayer WS2 then move"):
            self.assertIsNone(speech_target(text))
        self.p.dictating = True
        self.p.heard("Find monolayer tungsten diselenide")
        self.assertEqual(self.p.entry.text(), "Find monolayer WSe2")

    def test_windows_failure_reasons(self):
        for code, hint in [(20, "speech language"), (21, "desktop microphone access"),
                           (22, "recognition stopped")]:
            job = self.worker()
            with patch.object(sys, "platform", "win32"):
                self.voice.finish(job, code)
            self.assertIn(hint, self.voice.last_error)


class LocalEnglish(unittest.TestCase):
    def test_offline_preview_is_separate_from_final(self):
        sd = Mock()
        sd.query_devices.return_value = {"default_samplerate": 16000}
        mic = sd.InputStream.return_value = MagicMock()
        stream = mic.__enter__.return_value
        speech = np.full((800, 1), .1, dtype="float32")
        stream.read.side_effect = [(speech, False)] * 28 + [(speech * 0, False)] * 16
        model = Mock()
        worker = Mock()

        def run(function, *args):
            future = Mock()
            future.result.return_value = function(*args)
            return future

        worker.submit.side_effect = run
        with patch.dict(sys.modules, sounddevice=sd), patch("sys.stderr", new_callable=io.StringIO) as err, \
                patch.object(neural_voice, "speech_model", return_value=model) as load, \
                patch.object(neural_voice, "transcribe", side_effect=["first", "complete"]) as decode:
            self.assertEqual(neural_voice._record(worker), "complete")
        load.assert_called_once_with()
        self.assertIn(partial("first").decode().strip(), err.getvalue())
        self.assertEqual([len(c.args[0]) for c in decode.call_args_list], [24 * 800, 44 * 800])
