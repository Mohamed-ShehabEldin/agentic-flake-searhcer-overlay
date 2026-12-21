"""Local history queries across app sessions without real photos or hardware."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QEvent
from PyQt5.QtWidgets import QApplication

from flake_searcher.agent import starter_path, parse_reply
from flake_searcher.agent_actions import snapshot
from flake_searcher.main_window import MainWindow
from flake_searcher.scan_history import ScanLog, duration


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root/"scan-history.jsonl"
        self.window = MainWindow()
        self.panel = self.window.agent
        self.scan = self.window.autoscan_tab
        self.window.tab_widget.setCurrentWidget(self.panel)
        self.app.processEvents()
        self.scan.journal = ScanLog(self.path)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def send(self, text):
        self.panel.entry.setText(text)
        self.panel.send()
        return self.panel.log.toPlainText().split("You\n")[-1]

    def run_saved(self, hour, detector, stopped=False, second=None):
        folder = self.root/f"private-run-{hour}"
        folder.mkdir()
        job = SimpleNamespace(pipeline=SimpleNamespace(active_path=starter_path(detector),
                              second_path=starter_path(second) if second else None),
                              route=None, trial_frames=None)
        journal = self.scan.journal
        times = [datetime(2026, 10, 7, hour, minute, tzinfo=timezone.utc) for minute in (0, 3)]
        ticks = [5, 182, 185] if stopped else [5, 185]
        with patch("flake_searcher.scan_history.now", side_effect=times), \
             patch("flake_searcher.scan_history.monotonic", side_effect=ticks):
            journal.start(job, folder)
            if stopped:
                journal.stop()
                journal.stop()
            journal.finish(dict(positions=12, candidate_regions=2,
                                state="stopped" if stopped else "finished"))
        return folder

    def test_last_material_after_restart_and_followups(self):
        older = self.run_saved(7, "bn-thin-5x")
        expected = self.run_saved(8, "bn-good_for_gate-5x", True)
        self.run_saved(9, "gr-monolayer-5x")
        self.scan.scan_folder = str(self.root)
        self.scan.journal = ScanLog(self.path)
        with patch.object(self.panel, "ask") as model:
            result = self.send("Where were the scan images for the last hBN searching saved?")
            self.assertIn("08:00:00", result)
            self.assertIn(str(expected), result)
            self.assertIn(expected.resolve(), self.panel.log.folders.values())
            self.assertIn("08:03:00", self.send("What time was it?"))
            result = self.send("How long did it take before I stopped it?")
            self.assertIn("Duration 3 minutes", result)
            self.assertIn("Stop requested after 2 minutes 57 seconds", result)
            self.assertIn(str(older), self.send("The one before that"))
            self.assertIn("Local time", self.send("What time is it now?"))
            self.assertIn("No matching", self.send("when was my last MoSe2 scan?"))
            model.assert_not_called()
        self.assertNotIn(str(self.root), json.dumps(snapshot(self.window)))
        self.assertNotIn(str(self.root), json.dumps(list(self.panel.history)))
        self.assertIsNone(self.scan.worker)

    def test_history_list_lookup_and_moved_folder(self):
        folder = self.run_saved(7, "gr-good_for_gate-100x", second="bn-thin-5x")
        self.run_saved(9, "gr-monolayer-5x")
        self.assertIn("09:00", self.send("show scan history"))
        self.assertIn(str(folder), self.send("scan number two"))
        self.assertIn("No matching", self.send("When was the last hBN gate search?"))
        folder.rename(self.root/"relocated")
        reply = self.send("Where are the images from my last thin boron nitride scan?")
        self.assertIn("Folder unavailable", reply)
        self.panel.clear_chat()
        self.assertFalse(self.panel.records.matches)
        self.assertTrue(self.path.is_file())
        payload = dict(reply="unused", action="lookup_scan", number=1,
                       edits=[dict(field="material", value="hBN")])
        self.panel.receive(parse_reply(json.dumps(payload)))
        self.assertIn("07:00", self.panel.log.toPlainText())
        self.assertNotIn("unused", self.panel.log.toPlainText())
        with self.assertRaises(ValueError):
            parse_reply(json.dumps(dict(payload, edits=[dict(field="x_limit", value="1")])))

    def test_elapsed_during_scan_and_bad_record(self):
        self.path.write_text("bad record\n", encoding="utf-8")
        self.run_saved(9, "gr-monolayer-5x")
        self.assertIn("09:00", self.send("Where is the last graphene scan folder?"))
        job = SimpleNamespace(pipeline=SimpleNamespace(active_path=None, second_path=None),
                              route=None, trial_frames=[])
        with patch("flake_searcher.scan_history.monotonic", return_value=50) as clock:
            self.scan.journal.start(job, self.root)
            self.scan.scan_counts = dict(state="running", positions=1, candidate_regions=0)
            clock.return_value = 85
            result = self.send("How long has the scan taken?")
            self.assertIn("1 field", result)
            self.assertNotIn("1 fields", result)
            result = self.send("How long has this scan been running?")
            self.assertIn("Elapsed 35 seconds", result)
        self.assertEqual(duration(3662), "1 hour 1 minute 2 seconds")
        self.scan.scan_counts = {}

    def test_no_folder_fabricated_or_history_saved_on_failure(self):
        self.scan.journal = ScanLog(self.root)
        self.run_saved(8, "bn-thin-5x")
        self.assertTrue(self.scan.journal.warning)
        self.assertIn("08:00", self.send("What time was the last hBN scan?"))
        self.assertIsNone(self.panel.pending)
