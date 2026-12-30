"""Offline dialogue through real Qt signals and a simulated, acknowledging stage."""
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
from PyQt5.QtWidgets import QApplication
from PyQt5.QtTest import QTest

from flake_searcher.agent import Reply, parse_reply
from flake_searcher.agent_actions import ScanPlan, state_key
from flake_searcher.lab_guide import LabGuide
from flake_searcher.main_window import MainWindow
from flake_searcher.scan_memory import navigation, smart_request, field_at, return_target
from flake_searcher.offline_models import Downloads
from flake_searcher.training_guide import advice
from test_motion_controller import controller_with, DynamicSerial


class ConversationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()
        self.p = self.window.agent
        self.scan = self.window.autoscan_tab
        self.device = DynamicSerial(delay=.0005)
        self.mc = controller_with(self.device)
        self.window.manual_tab.motion_controller = self.mc
        self.window.tab_widget.setCurrentWidget(self.p)
        self.app.processEvents()

    def wait(self, condition):
        for _ in range(500):
            if condition():
                return
            QTest.qWait(10)
        self.fail("Worker did not finish")

    def tearDown(self):
        self.p.travel.stop()
        if self.scan.worker:
            self.scan.stop_scan()
        self.wait(lambda: self.p.travel.active is None and self.scan.worker is None)
        self.window.close()
        self.app.processEvents()

    def send(self, message):
        self.p.entry.setText(message)
        self.p.send()

    def test_check_correct_direction_and_report_in_chat(self):
        self.send("graphene gate 5x")
        self.p.accept()
        frame = np.full((240, 360, 3), [220, 108, 91], np.uint8)
        frame[100:160, 140:210] = [198, 98, 96]
        find = self.window.A_Eye_Tab
        with patch.object(find.image_frame_manager, "get_screenshot", return_value=frame) as grab, \
             patch("flake_searcher.agent_actions.confirm", return_value=True), \
             patch.object(self.p, "ask") as remote:
            self.send("Can you check the current window?")
            self.assertEqual(self.p.pending[0], "inspect")
            self.p.accept()
            self.wait(lambda: self.p.last_check and not find.worker.isRunning())
            self.assertIn("<img", self.p.log.toHtml())
            self.send("Does it have any flakes?")
            self.assertIn("Last check.", self.p.log.toPlainText())
            self.assertEqual(grab.call_count, 1)
            self.send("Can you move and check?")
            self.assertIn("Which way", self.p.log.toPlainText())
            self.assertIsNone(self.p.pending)
            self.p.heard("Oh, I meant move to the right and check!")
            self.assertEqual(self.p.pending[0], "check_right")
            self.assertEqual(self.mc.get_x(), 0)
            self.p.accept()
            self.wait(lambda: len(self.p.log.images) == 2 and not find.worker.isRunning())
            self.assertEqual(self.mc.get_x(), 6000)
            self.assertEqual(grab.call_count, 2)
            self.assertIs(self.window.tab_widget.currentWidget(), self.p)
            self.send("maybe Can you do a scan?")
            self.assertEqual(self.p.pending[0], "scan")
            self.send("A smart scan please.")
            self.assertEqual(self.p.pending[0], "scan")
            self.assertTrue(self.p.scan_chat.draft.smart)
            self.assertIsNone(self.scan.worker)
            remote.assert_not_called()

    def test_no_capture_on_cancel_stop_or_changed_detector(self):
        self.send("move and check")
        self.send("left")
        self.assertEqual(self.p.pending[0], "load")
        self.send("graphene gate 5x")
        self.p.accept()
        with patch.object(self.window.image_frame_manager, "get_screenshot") as grab:
            with patch("flake_searcher.agent_actions.confirm", return_value=False):
                self.send("move right and check")
                self.p.accept()
            self.assertEqual(self.mc.get_x(), 0)
            with patch("flake_searcher.agent_actions.confirm", return_value=True):
                self.send("move and check")
                self.send("right")
                self.assertEqual(self.p.pending[0], "check_right")
                self.p.accept()
                self.wait(self.p.check_timer.isActive)
                self.p.heard("stop")
                self.assertFalse(self.p.check_timer.isActive())
                self.send("move up and check")
                self.p.accept()
                self.wait(self.p.check_timer.isActive)
                self.window.A_Eye_Tab.ratio_spin.setValue(2)
                self.wait(lambda: not self.p.check_timer.isActive())
                self.assertIn("Check skipped", self.p.log.toPlainText())
            grab.assert_not_called()

    def test_smart_row_followups_and_local_folders(self):
        from pathlib import Path
        from PyQt5.QtCore import Qt, QUrl
        from flake_searcher.chip_dialog import ChipDialog
        from flake_searcher.agent_actions import snapshot
        self.send("graphene gate 5x")
        self.p.accept()
        frame = np.full((120, 240, 3), [214, 145, 179], np.uint8)
        end = frame.copy()
        end[:, 160:] = 10
        with TemporaryDirectory() as folder:
            def approve(dialog):
                dialog.folder = folder
                dialog.framing.setChecked(False)
                dialog.dx.setValue(1000)  # Exercise three distinct fields before the limit.
                dialog.show()
                self.app.processEvents()
                QTest.mouseClick(dialog.image, Qt.LeftButton)
                dialog.review.click()
                dialog.confirm.setChecked(True)
                self.assertTrue(dialog.start.isEnabled())
                self.assertEqual(dialog.plan.height, 0)
                dialog.hide()
                return 1
            with patch.object(ChipDialog, "exec_", new=approve), \
                 patch("flake_searcher.autoscan_tab.SETTLE_S", .12), \
                 patch.object(self.window.image_frame_manager, "get_screenshot",
                              side_effect=[frame, frame, frame, end]) as grab, \
                 patch.object(self.window.A_Eye_Tab.pipeline, "test",
                              return_value=(None, frame, dict(filtered=50, regions=2))) as detect:
                self.send("Can you check for the end of the row?")
                self.assertEqual(self.p.pending[0], "seek_edge")
                self.p.accept()
                self.wait(lambda: self.scan.scan_counts["positions"] >= 1)
                self.send("Any extra flakes?")
                self.assertIn("2 new candidate regions", self.p.log.toPlainText())
                self.p.heard("Did you find any extra flakes?")
                self.assertIn("0 new candidate regions", self.p.log.toPlainText())
                self.wait(lambda: self.scan.worker is None)
                self.assertEqual(grab.call_count, 4)
                self.assertEqual(detect.call_count, 3)
                self.assertEqual(self.mc.get_y(), 0)
                self.assertFalse(self.p.stop.isEnabled())
            self.send("Did you find any flakes for the end of the row, for this row?")
            self.assertIn("Row 1 · 3 fields sampled. 6 candidate regions", self.p.log.toPlainText())
            self.send("Did you find additional flakes?")
            self.assertIn("4 new candidate regions", self.p.log.toPlainText())
            self.assertIn("<img", self.p.log.toHtml())
            self.scan.saving_folder_lineEdit.setText("changed")
            self.send("Show me the folders")
            log = self.p.log
            url = next(k for k, v in log.folders.items() if v == Path(folder).resolve())
            self.assertNotIn(folder, json.dumps(snapshot(self.window)))
            self.assertNotIn(folder, str(self.p.history))
            with patch("flake_searcher.chat_results.QDesktopServices.openUrl", return_value=True) as open_dir:
                log.anchorClicked.emit(QUrl.fromLocalFile(folder))
                log.anchorClicked.emit(QUrl("https://example.invalid"))
                open_dir.assert_not_called()
                log.anchorClicked.emit(QUrl(url))
                self.assertEqual(Path(open_dir.call_args.args[0].toLocalFile()), Path(folder).resolve())
                self.p.clear_chat()
                self.assertFalse(log.images or log.folders)
                log.anchorClicked.emit(QUrl(url))
                open_dir.assert_called_once()

    def test_row_counts_are_scoped_and_ignore_failed_inference_duplicates(self):
        self.scan.scan_counts = dict(candidate_regions=0, state="running", positions=0, total=5,
                                     detectors=1, candidate_frames=0, errors=0)
        for i, j, n in ((0, 0, 1), (0, 1, 2), (1, 0, 0)):
            event = dict(slow_i=i, fast_j=j, total=5, done=i*2+j+1, x=0, y=0, z=0)
            if not n:
                self.scan.on_step_done(dict(event, error="inference", done=2))
            self.scan.on_step_done(dict(event, flake_found=bool(n), regions=n, flake_size=n*10))
        self.send("Any flakes in this row?")
        self.assertIn("Row 2 · 1 field", self.p.log.toPlainText())
        self.assertIn("incomplete", self.p.log.toPlainText())
        self.send("How many flakes in the previous row?")
        self.assertIn("Row 1 · 2 fields sampled. 3 candidate regions", self.p.log.toPlainText())
        self.scan.scan_counts["detectors"] = 0
        self.send("Did you find any flakes in this row?")
        self.assertIn("No detector was active", self.p.log.toPlainText())

    def test_only_explicit_offline_guide_interprets_commands_without_a_model(self):
        from flake_searcher.provider_controls import PROVIDERS
        p = self.p
        self.send("graphene gate 5x")
        p.accept()
        with patch.object(p, "account_action"), patch.object(p, "ask") as remote, \
             patch.object(p.voice, "speak", return_value=True) as speak:
            for index, name in enumerate(PROVIDERS):
                with self.subTest(provider=name):
                    p.provider.setCurrentIndex(index)
                    self.send("Can you check the current window?")
                    if index:
                        self.assertIn("unavailable", p.log.toPlainText())
                        self.assertIsNone(p.pending)
                        self.assertEqual(p.entry.text(), "Can you check the current window?")
                        continue
                    self.assertEqual(p.pending[0], "inspect")
                    self.send("move and check")
                    self.send("right")
                    self.assertEqual(p.pending[0], "check_right")
                    self.send("Can you check for the end of the row?")
                    self.assertEqual(p.pending[0], "seek_edge")
                    self.send("a smart scan please")
                    self.assertEqual(p.pending[0], "scan")
                    self.assertTrue(p.scan_chat.draft.smart)
                    p.heard("Tell me out loud when you find a flake")
                    self.assertEqual(p.alerts.mode, "alerts_voice")
                    self.assertTrue(p.alert_button.isVisible())
                    self.assertFalse(p.hands_free.isChecked())
                    self.send("stop alerts")
                    self.assertFalse(p.alerts.mode)
                    self.send("Did you find any extra flakes?")
                    self.send("show folders")
                    self.assertTrue(p.log.folders)
            remote.assert_not_called()
            self.assertEqual(speak.call_count, 1)
            self.assertEqual(self.mc.get_x(), 0)

    def test_alerts_group_hits_wait_for_listener_and_expire(self):
        p = self.p
        self.send("graphene gate 5x")
        p.accept()
        with patch.object(p.voice, "speak", return_value=True) as speak, \
             patch.object(p, "ask") as remote:
            self.send("Update me when you find a flake")
            self.assertEqual(p.alerts.number, self.scan.scan_number+1)
            self.scan.scan_number += 1
            counts = dict(state="running", detectors=1, candidate_regions=0, candidate_frames=0,
                          errors=0, positions=0, total=12)
            self.scan.scan_counts = counts
            p.alerts.poll()
            self.assertNotIn("Flake alert\n", p.log.toPlainText())
            self.window.tab_widget.setCurrentWidget(self.scan)
            counts.update(candidate_regions=2, candidate_frames=1, positions=1)
            self.scan.latest_match = (1, 1, np.zeros((80, 120, 3), np.uint8), 2, 130)
            p.alerts.poll()
            self.assertIn("2 new candidates", speak.call_args.args[0])
            self.assertEqual(len(p.log.images), 1)
            counts.update(candidate_regions=5, candidate_frames=2, positions=2)
            p.alerts.poll()
            self.assertEqual(len(p.log.images), 1)
            p.alerts.next_update = 0
            with patch.object(p.voice, "listener", object()):
                p.alerts.poll()
                self.assertIn("3 new candidates", p.alerts.pending)
            p.alerts.poll()
            self.assertIn("3 new candidates", speak.call_args.args[0])
            counts["state"] = "finished"
            self.scan.scan_completed.emit()
            self.assertIn("5 candidate regions", speak.call_args.args[0])
            self.assertFalse(p.alerts.mode or p.alerts.timer.isActive())
            self.assertEqual(len(p.log.images), 2)
            remote.assert_not_called()

    def test_silent_alerts_while_provider_busy_and_stop_is_independent(self):
        from PyQt5.QtCore import QProcess
        p = self.p
        self.send("graphene gate 5x")
        p.accept()
        with TemporaryDirectory() as folder, patch.object(p.voice, "speak") as voice, \
             patch("flake_searcher.autoscan_tab.SETTLE_S", .15), \
             patch.object(self.window.image_frame_manager, "get_screenshot",
                          return_value=np.zeros((64, 80, 3), np.uint8)), \
             patch.object(self.window.A_Eye_Tab.pipeline, "test",
                          return_value=(None, None, dict(filtered=60, regions=1))):
            plan = ScanPlan(p, self.scan)
            plan.destination = folder
            plan.fields[0][1].setValue(12)
            plan.run_scan()
            job = QProcess(p.transport)
            p.transport.job = job
            p.heard("Notify me in chat whenever you find a flake")
            self.assertEqual(p.alerts.mode, "alerts_chat")
            self.wait(lambda: "Flake alert" in p.log.toPlainText())
            self.assertIs(p.transport.job, job)
            self.send("Stop alerts")
            self.assertFalse(p.alerts.mode)
            self.assertEqual(self.scan.scan_counts["state"], "running")
            p.heard("stop")
            self.wait(lambda: self.scan.worker is None)
            self.assertEqual(self.scan.scan_counts["state"], "stopped")
            voice.assert_not_called()

    def test_remote_alerts_are_proposals_and_speech_falls_back_to_chat(self):
        from flake_searcher.scan_alerts import alert_request
        self.assertIsNone(alert_request("Tell me if this is a flake"))
        self.assertIsNone(alert_request("Don't tell me when you find flakes"))
        self.assertIsNone(alert_request("When I say alerts you stop"))
        p = self.p
        p.request_key = state_key(self.window)
        p.receive(parse_reply('{"reply":"Alert me?","action":"alerts_voice"}'))
        self.assertIsNone(p.alerts.mode)
        with patch.object(p.voice, "speak", return_value=False):
            p.accept()
        self.assertEqual(p.alerts.mode, "alerts_chat")
        self.assertIn("Speech is unavailable", p.log.toPlainText())
        p.clear_chat()
        self.assertFalse(p.alerts.mode or p.alerts.timer.isActive())

    def test_stop_count_second_third_origin(self):
        self.mc.move_x(13, speed=.1)
        self.send("graphene gate 5x")
        self.p.accept()
        with TemporaryDirectory() as folder, patch("flake_searcher.autoscan_tab.SETTLE_S", .065), \
                patch.object(self.window.image_frame_manager, "get_screenshot",
                             return_value=np.zeros((64,80,3), np.uint8)), \
                patch.object(self.window.A_Eye_Tab.pipeline, "test",
                             return_value=(None,None,dict(filtered=40, regions=1))):
            plan = ScanPlan(self.p, self.scan)
            plan.fields[0][1].setValue(10)
            plan.fields[1][1].setValue(10)
            plan.destination = folder
            plan.run_scan()
            self.wait(lambda: len(self.scan.candidates)>=3)
            self.send("stop")
            self.wait(lambda: self.scan.worker is None)
        self.assertEqual(self.scan.scan_counts["state"], "stopped")
        self.send("how many flakes were found?")
        self.assertIn("candidate regions",self.p.log.toPlainText())
        self.assertEqual(field_at(self.scan,2), (23,0,0))
        with patch.object(self.p.voice,"listen"), patch.object(self.p.voice,"speak",return_value=True), \
                patch("flake_searcher.agent_actions.confirm", return_value=True):
            self.p.hands_free.setChecked(True)
            self.p.arm_returns()
            self.assertTrue(self.p.returns.allowed(self.scan))
            for message, expected in [("can you go to the second found flake?",23),
                                      ("now the third!",33),("to where the scan began",13)]:
                before = self.mc.get_x()
                self.p.heard(message)
                self.assertEqual(self.mc.get_x(), before)
                if before != expected:
                    self.assertTrue(self.p.pending, self.p.log.toPlainText())
                    self.p.heard("confirm return")
                    self.wait(lambda:self.p.travel.active is None)
                    self.assertIn("Optical position unverified.", self.p.log.toPlainText())
                self.assertEqual(self.mc.get_x(),expected)
            self.p.heard("go to the first flake")
            self.p.heard("next one")
            self.assertEqual(self.p.pending[4],2)
            self.p.dismiss()
            self.mc.move_x(1,speed=.1)
            self.assertFalse(self.p.returns.allowed(self.scan))
            self.mc.connect_device()
            with self.assertRaises(ValueError):
                return_target(self.scan,1)

    def test_unarmed_stale_and_out_of_range_returns_never_move(self):
        self.scan.scan_start = (0,0,0)
        self.scan.candidates = [(10,0,0,2),(20,0,0,1)]
        self.scan.scan_controller = self.mc
        self.scan.scan_connection = self.mc.connection_id
        self.scan.scan_counts = dict(candidate_regions=3, state="stopped", positions=2,
                                     total=2,detectors=1,candidate_frames=2,errors=0)
        self.assertEqual(field_at(self.scan,1),field_at(self.scan,2))
        self.send("go to the fourth flake")
        self.assertIsNone(self.p.pending)
        self.send("go to the third flake")
        self.p.accept(spoken=True)
        self.assertFalse(self.device.writes)
        self.p.returns.arm(self.scan)
        self.send("go to the first flake")
        self.scan.scan_number += 1
        self.p.accept(spoken=True)
        self.assertFalse(self.device.writes)

    def test_local_stop_alias_and_smart_requests(self):
        self.send('when I say "oh shit" you stop')
        with patch.object(self.p,"stop_scan") as stop:
            self.p.heard("Oh, shit!")
            stop.assert_called_once()
            self.send("clear stop phrases")
            self.send("oh shit")
            stop.assert_called_once()
        self.assertEqual(smart_request("Keep moving until you find the edge of the chip").action,"seek_edge")
        self.assertEqual(smart_request("smart scan by full frame").action,"smart_base")
        self.assertIsNone(navigation("don't go to the third flake",True))
        self.assertEqual(navigation("now number 11",True).number,11)
        self.assertEqual(parse_reply(json.dumps(dict(reply="review", action="visit",number=3,points=[]))).number,3)
        for bad in (True, 0, -3, "3", 2.5):
            with self.assertRaises(ValueError):
                parse_reply(json.dumps(dict(reply="no", action="visit", number=bad)))

    def test_model_missing_and_follow_up(self):
        guide = LabGuide()
        with patch("flake_searcher.lab_guide.model_files",return_value=[]):
            self.assertIn("elsewhere",guide.models("Find monolayer graphene").text)
            self.assertEqual(guide.models("no, I don't have that").action,"colour")
            self.assertEqual(guide.target,"Graphene monolayer")
            guide.models("MoSe2 monolayer 20x")
            self.assertEqual(guide.models("yes").action,"load")
        self.assertIn("objective",guide.models("monolayer graphene").text)
        self.assertEqual(guide.models("5x").action,"gr-monolayer-5x")

    def test_training_advice_never_executes_actions(self):
        p = self.p
        p.request_key = state_key(self.window)
        messages = []
        p.training_answer = messages.append
        p.receive(Reply("Advice", "right"))
        self.assertEqual(messages,["Advice"])
        self.assertFalse(p.pending)
        self.assertIn("non-target",advice(dict(confirmed=1,negatives=0,method="neural")))
        self.assertIn("rgb",advice(dict(confirmed=3,negatives=0,saved=False,method="RGB",
            comparison={"rgb":dict(hits=3,regions=4),"contour":dict(hits=3,regions=6)})))

    def test_download_requires_explicit_start_and_tracks_progress(self):
        dialog = Downloads(self.p)
        self.assertIsNone(dialog.job)
        lines = [b'{"total":100,"completed":50}\n', b'{"status":"success"}\n']
        job = SimpleNamespace(bytesAvailable=lambda:80, canReadLine=lambda:bool(lines),
            readLine=lambda:lines.pop(0),isRunning=lambda:False,deleteLater=lambda:None)
        dialog.job = job
        dialog.read(job)
        self.assertEqual(dialog.progress.value(),100)
        self.assertIsNone(dialog.job)
        dialog.close()
