from PyQt5.QtWidgets import QWidget, QFileDialog, QLabel, QPushButton, QButtonGroup, QHBoxLayout, QVBoxLayout, QGroupBox, QComboBox, QGridLayout
from PyQt5.QtCore import QThread, pyqtSignal, QTimer, Qt
from PyQt5 import uic
import os
import cv2
import time
from threading import Event, Lock
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from copy import copy

from .chip_scan import ChipRoute, FramedRoute, UncertainView
from .scan_history import ScanLog
from .voice_line import LineRoute
from .return_map import Field
from .scan_files import ScanFiles, ALL, HITS, MIXED, LABELS
from .scan_maps import Atlas
from .motion_controller import MotionController, MotionError, MotionWorker
from .paths import ui_path
from .library import display_name
from .local_detector import LocalDetector, ViewSettings
from .ui_feedback import report, set_status

CONTINUOUS_STEPS = 100
CONTINUOUS_MS    = 50
SETTLE_S         = 0.5   # wait after each motor move before screenshot


class DiscardFiles(QThread):
    def __init__(self, files):
        super().__init__()
        self.files = files
        self.failures = 0

    def run(self):
        self.failures = self.files.discard()


class ScanWorker(QThread):
    step_done  = pyqtSignal(dict)   # info dict for UI update
    stage_failed = pyqtSignal(str)
    save_failed = pyqtSignal(str)
    mapping = pyqtSignal()

    def __init__(self, mc, image_frame_manager, pipeline,
                 fast_axis, fast_n, fast_angle, fast_speed,
                 slow_n, slow_angle, slow_speed,
                 save_all, save_folder,
                 ratio, batch_size, radius, zigzag, owner):
        super().__init__()
        self.mc                  = mc
        self.image_frame_manager = image_frame_manager
        # Snapshot the selected model reference, including an empty selection.
        # Choosing another file in Find only affects subsequent scans.
        self.pipeline            = copy(pipeline)
        self.fast_axis           = fast_axis
        self.fast_n              = fast_n
        self.fast_angle          = fast_angle
        self.fast_speed          = fast_speed
        self.slow_n              = slow_n
        self.slow_angle          = slow_angle
        self.slow_speed          = slow_speed
        self.save_all            = save_all
        self.save_folder         = save_folder
        self.mode = ALL if save_all else HITS
        self.files = ScanFiles(save_folder)
        self.atlas = None
        self.skip = Event()
        self.rendering = False
        self.map_note = ""
        self.map_error = False
        self.ratio               = ratio
        self.batch_size          = batch_size
        self.radius              = radius
        self.zigzag              = zigzag
        self.owner               = owner
        self._stop               = False
        self.route = None
        self.capture_region = None
        self.axes = None
        self.smart_trial = False
        self.trial_frames = None
        self.trial_report = None
        self.reason = ""
        self.heartbeat = None
        self._speed_lock = Lock()

    def speeds(self):
        with self._speed_lock:
            return self.fast_speed, self.slow_speed

    def reduce_speed(self, expected):
        """Only the scan owner issues serial commands, at the next move boundary."""
        with self._speed_lock:
            if self._stop or expected != (self.fast_speed, self.slow_speed):
                return False
            proposed = tuple(round(v * 0.8, 6) for v in expected)
            try:
                for before, after in zip(expected, proposed):
                    if MotionController._speed_to_delay(after) <= MotionController._speed_to_delay(before):
                        return False
            except MotionError:
                return False
            self.fast_speed, self.slow_speed = proposed
            return True

    def restore_speed(self):
        with self._speed_lock:
            if self._stop:
                return False
            prior = self.fast_speed, self.slow_speed
            self.fast_speed, self.slow_speed = tuple(min(limit, round(rate*1.25, 6))
                                                     for limit, rate in zip(self.reviewed_speeds, prior))
            return prior != (self.fast_speed, self.slow_speed)

    def stop(self):
        self._stop = True

    def _move_fast(self, mc, steps):
        speed = self.speeds()[0]
        if self.motion_cancelled():
            return
        if self.axes:
            axis, delta = self.axes.command(self.fast_axis.upper(), steps)
            (mc.move_x if axis == "X" else mc.move_y)(delta, speed=speed, owner=self.owner)
        elif self.fast_axis == 'x':
            mc.move_x(steps, speed=speed, owner=self.owner)
        else:
            mc.move_y(steps, speed=speed, owner=self.owner)

    def _move_slow(self, mc):
        speed = self.speeds()[1]
        if self.motion_cancelled():
            return
        if self.axes:
            axis, delta = self.axes.command("X" if self.fast_axis == "y" else "Y", self.slow_angle)
            (mc.move_x if axis == "X" else mc.move_y)(delta, speed=speed, owner=self.owner)
        elif self.fast_axis == 'x':
            mc.move_y(self.slow_angle, speed=speed, owner=self.owner)
        else:
            mc.move_x(self.slow_angle, speed=speed, owner=self.owner)

    def motion_cancelled(self):
        if self.heartbeat is not None and time.monotonic() > self.heartbeat:
            self.reason = "UI timeout."
            self.stop()
        return self._stop

    def _smart_move(self, moves):
        for axis, delta in moves:
            if self.axes:
                axis, delta = self.axes.command(axis, delta)
            command = self.mc.move_x if axis == "X" else self.mc.move_y
            while delta:
                if self.motion_cancelled():
                    return
                chunk = max(-50, min(50, delta))
                speed = self.speeds()[int(axis == "Y")]
                if getattr(getattr(self, "voice_permit", None), "adaptive", False):
                    speed = min(speed, max(.008, speed * getattr(self.route, "speed_factor", 1.)))
                command(chunk, speed=speed, owner=self.owner)
                delta -= chunk

    def finish_tile(self):
        if self.tile is not None:
            try:
                self.tile.result()
            except Exception as exc:
                self.atlas = None
                self.map_error = True
                self.map_note = f"Maps unavailable. {exc}"
            self.tile = None

    def run(self):
        # Build the preceding tile while moving, settling and analyzing the next.
        # Only one immutable capture can be outstanding. Save and stage checks
        # remain synchronous and owned exclusively by this worker.
        self.tile = None
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="scan-map") as self.mapper:
            self.acquire_fields()
            self.finish_tile()
        if self.skip.is_set():
            self.map_note = "Maps skipped."
        elif self.atlas and self.atlas.tiles:
            self.rendering = True
            self.mapping.emit()
            try:
                self.atlas.render(self.skip, self._stop or self.failed)
                if not self.skip.is_set():
                    self.map_note = f"Estimated maps in {self.files.meta.name}."
            except Exception as exc:
                self.map_error = True
                self.map_note = f"Map generation failed. {exc}"
            if self.skip.is_set() or self.map_error:
                remaining = self.files.discard(maps_only=True)
                if self.skip.is_set():
                    self.map_note = "Maps skipped."
                if remaining:
                    self.map_note += " Some map files could not be removed."

    def acquire_fields(self):
        self.failed = False
        # A blank first field may skip inference entirely. Prepare both pinned
        # CNNs here, on the worker, before any route can issue a move.
        for model in (self.pipeline._model, getattr(self.pipeline, "second_model", None)):
            if self._stop:
                return
            if isinstance(model, LocalDetector) and model.verifier is not None:
                try:
                    model.verifier.prepare()
                except Exception:
                    self.failed = True
                    self.reason = "CNN initialization failed. Check the detector in Find."
                    self.stop()
                    return
        mc    = self.mc
        total = self.slow_n * self.fast_n
        done  = 0
        previous = None
        identical = 0

        try:
            for slow_i in range(self.slow_n):
                if self._stop:
                    break

                direction = 1 if (not self.zigzag or slow_i % 2 == 0) else -1

                fast_j = -1
                while fast_j + 1 < self.fast_n:
                    fast_j += 1
                    if self._stop:
                        break

                    # screenshot at current position first (no pre-move)
                    time.sleep(min(.23, SETTLE_S) if isinstance(self.route, (FramedRoute, LineRoute)) else SETTLE_S)
                    if self.motion_cancelled():
                        return
                    if not mc.is_connected() or not mc.is_position_valid():
                        raise MotionError("Stage disconnected or its position became unknown.")
                    x, y, z = mc.get_x(), mc.get_y(), mc.get_z()

                    try:
                        grab = self.image_frame_manager.get_screenshot
                        region = self.capture_region or (self.image_frame_manager.region()
                                                        if hasattr(self.image_frame_manager, "region") else None)
                        rgb = grab(self.capture_region) if self.capture_region else grab()
                        if self.route:
                            # The stage has moved between captures. An exact repeat can be
                            # a slow camera. Stop if the next frame is still unchanged.
                            same = (previous is not None and previous.shape == rgb.shape and
                                    cv2.norm(previous, rgb, cv2.NORM_INF) == 0)
                            identical = identical + 1 if same else 0
                            previous = rgb.copy()
                            moves = self.route.observe(rgb)
                            if moves and identical >= 2:
                                self.reason = ("Three identical frames after motion. Check the camera, "
                                               "stage and live view before restarting.")
                                self.stop()
                                moves = ()
                        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                    except Exception as e:
                        self.failed = True
                        self.step_done.emit({'error': str(e), 'done': done, 'total': total,
                                             'slow_i': slow_i, 'fast_j': fast_j,
                                             'x': x, 'y': y, 'z': z})
                        if self.capture_region or self.route:
                            self.reason = str(e) if isinstance(e, UncertainView) else "Image check failed. Check live capture."
                            self.stop()
                            return
                        done += 1
                        if fast_j < self.fast_n - 1:
                            self._move_fast(mc, direction * self.fast_angle)
                        continue

                    if isinstance(self.route, (FramedRoute, LineRoute)) and not self.route.keep:
                        if not moves:
                            self.reason = self.route.reason
                            self.stop()
                            return
                        self._smart_move(moves)
                        fast_j -= 1
                        continue

                    if self.trial_frames is not None:
                        from .trial import thumbnail
                        xy = self.axes.logical(x, y) if self.axes else (x, y)
                        self.trial_frames.append((*xy, thumbnail(bgr)))

                    # AI inference — always run if model is loaded (to get flake_size)
                    display = None
                    tag = ""
                    regions = 0
                    mask = None
                    flake_found = False
                    flake_size  = 0
                    if self.pipeline._model is not None and not getattr(self.route, "blank", False):
                        try:
                            mask, display, stats = self.pipeline.test(
                                bgr,
                                live=True,
                                ratio=self.ratio,
                                batch_size=self.batch_size,
                                radius=self.radius,
                            )
                            flake_size  = stats['filtered']
                            flake_found = flake_size > 0
                            if flake_found:
                                regions = stats.get("regions")
                                if regions is None:
                                    regions = (cv2.connectedComponents(mask.astype("uint8"))[0] - 1
                                               if mask is not None else 1)
                            if stats.get("matches"):
                                tag = "_" + stats["matches"]
                        except Exception as e:
                            self.failed = True
                            self.step_done.emit({'error': f"Inference: {e}", 'done': done,
                                                  'total': total, 'slow_i': slow_i,
                                                  'fast_j': fast_j, 'x': x, 'y': y, 'z': z})

                            if self.capture_region or self.route:
                                self.reason = "Detector failed."
                                self.stop()
                                return

                    field = path = None
                    if self.mode != HITS or flake_found:
                        stem = f"s{flake_size:03d}{tag}_x{x}_y{y}_z{z}"
                        preview = self.mode == MIXED and not flake_found
                        try:
                            path, data = self.files.photo(bgr, stem, preview)
                            if region and not preview:
                                field = Field.saved(path, data, region, (x, y, z))
                        except (cv2.error, OSError) as error:
                            self.failed = True
                            self.save_failed.emit(f"{self.save_folder} — {error}")
                            return

                    self.finish_tile()
                    if self.atlas and not self.skip.is_set():
                        try:
                            self.tile = self.mapper.submit(
                                self.atlas.add, rgb, bgr, (x, y, z), path,
                                mask.copy() if flake_found and mask is not None else None,
                                max(1, int(regions)) if flake_found else 0,
                                getattr(self.route, "last_overlap", None))
                        except Exception as exc:
                            self.atlas = None
                            self.map_error = True
                            self.map_note = f"Maps unavailable. {exc}"

                    done += 1
                    self.step_done.emit({
                        'done': done, 'total': total,
                        'slow_i': slow_i, 'fast_j': fast_j,
                        'x': x, 'y': y, 'z': z,
                        'flake_found': flake_found, 'flake_size': flake_size,
                        'overlap': getattr(self.route, 'last_overlap', None),
                        'regions': int(regions), 'display': display, 'saved_field': field,
                        'skipped_base': bool(getattr(self.route, "blank", False) and self.pipeline._model is not None),
                    })

                    if self.route:
                        if not moves:
                            if not self._stop:
                                self.reason = self.route.reason
                                if ("before the boundary" in self.reason or "before the requested" in self.reason or self.reason.startswith(
                                        ("Time limit", "No chip at start", "No clear starting edge"))):
                                    self.stop()
                            return
                        self._smart_move(moves)
                        if self.route.row != slow_i:
                            break
                        continue

                    # move to next position (not after the last frame in the row)
                    if fast_j < self.fast_n - 1:
                        self._move_fast(mc, direction * self.fast_angle)

                if self._stop:
                    break

                if not self.route and slow_i < self.slow_n - 1:
                    self._move_slow(mc)
                    if not self.zigzag:
                        # return fast axis to row start
                        self._move_fast(mc, -(self.fast_n - 1) * self.fast_angle)
            if self.trial_frames and done == total and not self._stop:
                from .trial import assess
                try:
                    pitch = abs(self.fast_angle), abs(self.slow_angle)
                    self.trial_report = assess(self.trial_frames, *(pitch[::-1] if self.fast_axis == "y" else pitch))
                except (cv2.error, ValueError):
                    self.reason = "Could not estimate image shift."
                self.trial_frames.clear()
        except MotionError as e:
            if not self._stop or not mc.is_position_valid():
                self.failed = True
                self.stage_failed.emit(str(e))


class AutoScan(QWidget):
    scan_completed = pyqtSignal()

    def __init__(self, manual_tab, image_frame_manager, a_eye_tab):
        super().__init__()
        uic.loadUi(str(ui_path("autoscan_tab.ui")), self)

        self.manual_tab          = manual_tab
        self.image_frame_manager = image_frame_manager
        self.a_eye_tab           = a_eye_tab
        self.worker              = None
        self.journal = ScanLog()
        self.scan_number = 0
        self.scan_counts = {}
        self.trial_report = None
        self.scan_folder = None
        self.row_counts = {}
        self.latest_frame = self.latest_match = None
        self.candidates = []
        self.scan_fields = []
        self.candidate_fields = []
        self.scan_start = self.scan_controller = None
        self.setup_modes()
        self.guard_timer = QTimer(self)
        self.guard_timer.setInterval(250)
        self.guard_timer.timeout.connect(self.guard_smart_scan)
        self._workers            = []   # strong refs — prevent GC while thread runs
        self._move_queue         = deque()
        self._worker_busy        = False
        self._scan_owner         = None
        self._scan_error         = None

        # defaults
        self.save_mixed_rad.setChecked(True)
        self._deciding = self._deferred = self._discard_requested = False
        self._cleanup = None
        self.abort_btn = QPushButton("Abort…")
        self.abort_btn.setToolTip("Stop now, then choose whether to discard this scan’s files.")
        self.abort_btn.clicked.connect(self.abort_scan)
        self.scan_actions_layout.addWidget(self.abort_btn)
        self.abort_btn.hide()
        self.skip_btn = QPushButton("Skip maps")
        self.skip_btn.setToolTip("Keep the scan and photos without generating maps.")
        self.skip_btn.clicked.connect(self.skip_maps)
        self.scan_actions_layout.addWidget(self.skip_btn)
        self.skip_btn.hide()
        self.fast_x_rad.setChecked(True)

        # timer for live coord display
        self.coord_timer = QTimer()
        self.coord_timer.timeout.connect(self._update_coords)
        self.coord_timer.start(500)
        self._update_coords()

        # worker-based continuous motion state
        self._current_worker    = None
        self._continuous_active = False
        self._continuous_fn     = None

        # saving folder
        self.saving_folder_btn.clicked.connect(self.pick_save_folder)

        # single-step
        self.xp.pressed.connect(self.xpf)
        self.xm.pressed.connect(self.xmf)
        self.yp.pressed.connect(self.ypf)
        self.ym.pressed.connect(self.ymf)

        # held (continuous)
        self.xpp.pressed.connect(lambda: self._start_continuous('x',  CONTINUOUS_STEPS, self.x_speed_bx))
        self.xmm.pressed.connect(lambda: self._start_continuous('x', -CONTINUOUS_STEPS, self.x_speed_bx))
        self.ypp.pressed.connect(lambda: self._start_continuous('y',  CONTINUOUS_STEPS, self.y_speed_bx))
        self.ymm.pressed.connect(lambda: self._start_continuous('y', -CONTINUOUS_STEPS, self.y_speed_bx))
        self.xpp.released.connect(self._stop_continuous)
        self.xmm.released.connect(self._stop_continuous)
        self.ypp.released.connect(self._stop_continuous)
        self.ymm.released.connect(self._stop_continuous)

        # multi-step (xppp/xmmm = X multiple, yppp/ymmm = Y multiple)
        self.xppp.clicked.connect(self.xpppf)
        self.xmmm.clicked.connect(self.xmmmf)
        self.yppp.clicked.connect(self.ypppf)
        self.ymmm.clicked.connect(self.ymmmf)

        # scan
        self.start_btn.clicked.connect(self.run_selected)
        self.stop_btn.setText("Stop scan")
        self.stop_btn.setToolTip("Stop scanning and save partial results. Voice stays on. Esc also stops motion.")
        self.stop_btn.clicked.connect(self.request_stop)
        self.stop_btn.setEnabled(False)
        self.scan_progress.setRange(0, 1)
        self.scan_progress.setValue(0)
        self.detector_label = QLabel()
        self.detector_label.setWordWrap(True)
        self.detector_label.setTextFormat(Qt.PlainText)
        self.output_layout.addWidget(self.detector_label, 2, 0, 1, 2)

    def setup_modes(self):
        self.modes = QButtonGroup(self)
        bar = QHBoxLayout()
        for index, title in enumerate(("Regular", "Smart")):
            button = QPushButton(title)
            button.setProperty("segment", True)
            button.setCheckable(True)
            self.modes.addButton(button, index)
            bar.addWidget(button)
        self.auto_root_layout.insertLayout(0, bar)
        self.regular_btn, self.smart_btn = self.modes.buttons()
        self.start_btn.setProperty("primary", True)
        self.scan_progress.setFormat("Idle")
        self._set_scan_status("Set the frame counts and choose an output folder.")
        self.scan_actions_layout.setStretch(0, 2)
        self.scan_actions_layout.setStretch(1, 1)
        self.grid_box = QGroupBox("Scan area")
        grid = QGridLayout(self.grid_box)
        for column, axis in enumerate(("x", "y"), 1):
            grid.addWidget(QLabel(axis.upper()), 0, column)
            for i, (label, suffix) in enumerate((("Frames", "multible"), ("Steps", "angle_bx"),
                                                 ("Rev/s", "speed_bx")), 1):
                if column == 1:
                    grid.addWidget(QLabel(label), i, 0)
                field = getattr(self, axis + "_" + suffix)
                field.setAccessibleName(axis.upper() + " " + label)
                grid.addWidget(field, i, column)
            for label in ("speed", "step", "count"):
                getattr(self, axis + "_" + label + "_label").hide()
        self.auto_content_layout.insertWidget(0, self.grid_box)
        self.smart_box = QGroupBox("When should the stage turn?")
        content = QVBoxLayout(self.smart_box)
        content.setSpacing(10)
        self.boundary = QComboBox()
        self.boundary.addItems(["One chip · turn at the edge", "Multiple chips · full non-chip frame"])
        content.addWidget(self.boundary)
        from PyQt5.QtWidgets import QCheckBox, QSpinBox
        self.framing = QCheckBox("Smart Framing")
        self.framing.setChecked(True)
        self.overlap = QSpinBox()
        self.overlap.setRange(5, 50)
        self.overlap.setSuffix("% overlap")
        self.overlap.setValue(15)
        self.framing.toggled.connect(self.overlap.setEnabled)
        self.overlap.valueChanged.connect(lambda n: self.framing.setText(f"Smart Framing · {n}% overlap"))
        self.framing.setText("Smart Framing · 15% overlap")
        content.addWidget(self.framing)
        content.addWidget(self.overlap)
        def paragraph(text):
            label = QLabel(text)
            label.setWordWrap(True)
            content.addWidget(label)
            return label
        description = paragraph("")
        def explain(index):
            description.setText(("Turn when the leading side leaves the chip.",
                                 "Cross small gaps. Turn when almost no chip is visible.")[index])
        self.boundary.currentIndexChanged.connect(explain)
        self.boundary.setCurrentIndex(1)
        paragraph("Set up a preview").setProperty("heading", True)
        paragraph("1   Start at a corner. A corner found by Agent sets the inward directions.")
        paragraph("2   Open Preview chip and click bare substrate. Check the green area.")
        paragraph("3   Review travel limits and where to save frames before starting.")
        self.example_btn = QPushButton("Try an example without a stage")
        self.example_btn.clicked.connect(self.example)
        content.addWidget(self.example_btn)
        self.auto_content_layout.insertWidget(0, self.smart_box)
        self.smart_detector = QLabel()
        self.smart_detector.setWordWrap(True)
        self.smart_detector.setTextFormat(Qt.PlainText)
        self.smart_detector.setProperty("secondary", True)
        self.auto_content_layout.insertWidget(1, self.smart_detector)
        self.running_plan = QLabel()
        self.running_plan.setTextFormat(Qt.PlainText)
        self.running_plan.setWordWrap(True)
        self.auto_content_layout.insertWidget(0, self.running_plan)
        self.expert = False
        self.smart_btn.toggled.connect(self.mode_changed)
        self.smart_btn.setChecked(True)
        self.update_mode()

    def mode_changed(self, smart):
        self.update_mode()
        if not self.worker:
            self.scan_progress.setVisible(not smart)
            self.scan_progress.setFormat("Idle")
            self._set_progress(0, 1)
            self._set_scan_status("Preview first. No movement until you confirm." if smart else
                                  "Set the frame counts and choose an output folder.")

    def update_mode(self):
        self.overlap.setVisible(self.expert)
        smart = self.smart_btn.isChecked()
        quick = self.worker is not None and bool(self.running_plan.text())
        self.running_plan.setVisible(quick)
        self.saving_grp.setVisible(not quick)
        for group in (self.grid_box, self.output_group, self.fast_axis_grp):
            group.setVisible(not smart and not quick)
        for group in (self.x_axis_group, self.y_axis_group):
            group.setVisible(self.expert and not smart and not quick)
        self.smart_box.setVisible(smart)
        self.smart_detector.setVisible(smart)
        self.start_btn.setText("Preview chip…" if smart else "Start regular scan")
        self.auto_scroll_area.verticalScrollBar().setValue(0)

    def run_selected(self):
        if self.smart_btn.isChecked():
            self.smart_scan(("edge", "base")[self.boundary.currentIndex()])
        else:
            self.start_scan()

    def example(self):
        from .chip_dialog import ChipDialog, example_frame
        mode = ("edge", "base")[self.boundary.currentIndex()]
        dialog = ChipDialog(self, example_frame(), mode=mode, example=True)
        try:
            dialog.exec_()
        finally:
            dialog.deleteLater()

    def saving_mode(self):
        return ALL if self.save_all_rad.isChecked() else HITS if self.save_relevant_rad.isChecked() else MIXED

    def show_detector(self):
        pipeline = self.worker.pipeline if self.worker else self.a_eye_tab.pipeline
        path = pipeline.active_path
        view = getattr(pipeline, "view", None)
        suffix = f"\nView · {view.label}" if view and view != ViewSettings() else ""
        if pipeline.second_path:
            self.smart_detector.setText(f"{display_name(path)} + {display_name(pipeline.second_path)}" + suffix)
            self.detector_label.setText(
                f"A · {display_name(path)}\nB · {display_name(pipeline.second_path)}\n"
                "Either model counts as a match." + suffix)
            self.detector_label.setToolTip(f"{path}\n{pipeline.second_path}")
            return
        self.smart_detector.setText((display_name(path) if path else "No detector · saving all frames at full quality") + suffix)
        self.detector_label.setText(
            f"Model · {display_name(path)}" + suffix if path else
            "No model selected. All frames will be saved. Select a model in Find to filter.")
        self.detector_label.setToolTip(str(path or ""))

    def _set_scan_status(self, text, state="neutral"):
        set_status(self.scan_info, text, state)

    def _set_progress(self, done, total):
        if done and self.scan_progress.format() == "Idle":
            self.scan_progress.setFormat("%v / %m frames")
        total = max(1, int(total))
        self.scan_progress.setRange(0, total)
        self.scan_progress.setValue(min(total, max(0, int(done))))

    def mc(self):
        return self.manual_tab.motion_controller

    def _controller_ready(self):
        mc = self.mc()
        return (
            mc is not None
            and mc.is_connected()
            and mc.is_position_valid()
            and mc.supports_axis('X')
            and mc.supports_axis('Y')
        )

    def _supports_axis(self, axis):
        mc = self.mc()
        if mc is not None:
            return mc.supports_axis(axis)
        return MotionController.DEFAULT_CAPABILITIES.supports_axis(axis)

    def _require_controller(self):
        if not self._controller_ready():
            self._set_scan_status("Connect stage first — position unknown.", "unknown")
            self._update_coords()
            return None
        return self.mc()

    def has_active_jogging(self):
        return bool(
            self._workers or self._move_queue or self._worker_busy
            or self._continuous_active
        )

    def _set_jogging_enabled(self, enabled):
        for widget in (
            self.xp, self.xm, self.yp, self.ym,
            self.xpp, self.xmm, self.ypp, self.ymm,
            self.xppp, self.xmmm, self.yppp, self.ymmm,
            self.x_speed_bx, self.y_speed_bx,
            self.x_angle_bx, self.y_angle_bx,
            self.x_multible, self.y_multible,
        ):
            widget.setEnabled(enabled)

    # ── folder ─────────────────────────────────────────────────────────────

    def pick_save_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select save folder")
        if folder:
            self.saving_folder_lineEdit.setText(folder)
            self._set_scan_status("Output folder selected. Ready to scan.", "connected")

    # ── worker helper ───────────────────────────────────────────────────────

    def _run(self, fn):
        self._move_queue.append(fn)
        self._dispatch()

    def _dispatch(self):
        if self._worker_busy or not self._move_queue:
            return
        fn = self._move_queue.popleft()
        self._worker_busy = True
        worker = MotionWorker(fn)
        self._workers.append(worker)
        worker.done.connect(self._on_move_done)
        worker.failed.connect(self._on_motion_failed)
        worker.finished.connect(lambda w=worker: self._workers.remove(w) if w in self._workers else None)
        self._current_worker = worker
        worker.start()

    def _on_move_done(self):
        self._worker_busy = False
        self.show_coords()
        self._dispatch()

    # ── continuous ──────────────────────────────────────────────────────────

    def _start_continuous(self, axis, steps, speed_bx):
        mc = self._require_controller()
        if mc is None or self.worker is not None:
            return
        speed = speed_bx.value()
        self._continuous_active = True
        move_fn = mc.move_x if axis == 'x' else mc.move_y
        self._continuous_fn = lambda: move_fn(steps, speed=speed, owner=self)
        self._fire_continuous()

    def _fire_continuous(self):
        if not self._continuous_active:
            return
        mc = self.mc()
        if mc is None or not mc.is_connected() or not mc.is_position_valid() or self.worker is not None:
            self._continuous_active = False
            return
        worker = MotionWorker(self._continuous_fn)
        self._workers.append(worker)
        worker.done.connect(self._on_continuous_done)
        worker.failed.connect(self._on_motion_failed)
        worker.finished.connect(lambda w=worker: self._workers.remove(w) if w in self._workers else None)
        self._current_worker = worker
        worker.start()

    def _on_continuous_done(self):
        if self.sender() and self.sender().cancelled.is_set():
            self.show_coords()
            return
        if self._continuous_active:
            self._fire_continuous()
        else:
            self.show_coords()

    def hideEvent(self, event):
        if self._continuous_active:
            self.stop_jogs()
        super().hideEvent(event)

    def stop_jogs(self):
        MotionWorker.stop_jogs(self)

    def _stop_continuous(self):
        self._continuous_active = False

    def _on_motion_failed(self, message):
        self._continuous_active = False
        self._move_queue.clear()
        self._set_scan_status(f"Motion error — {message}", "error")
        self._update_coords()

    # ── single-step ─────────────────────────────────────────────────────────

    def xpf(self):
        mc = self._require_controller()
        if mc is None:
            return
        speed, steps = self.x_speed_bx.value(), self.x_angle_bx.value()
        self._run(lambda: mc.move_x(steps, speed=speed, owner=self))

    def xmf(self):
        mc = self._require_controller()
        if mc is None:
            return
        speed, steps = self.x_speed_bx.value(), self.x_angle_bx.value()
        self._run(lambda: mc.move_x(-steps, speed=speed, owner=self))

    def ypf(self):
        mc = self._require_controller()
        if mc is None:
            return
        speed, steps = self.y_speed_bx.value(), self.y_angle_bx.value()
        self._run(lambda: mc.move_y(steps, speed=speed, owner=self))

    def ymf(self):
        mc = self._require_controller()
        if mc is None:
            return
        speed, steps = self.y_speed_bx.value(), self.y_angle_bx.value()
        self._run(lambda: mc.move_y(-steps, speed=speed, owner=self))

    # ── multi-step ──────────────────────────────────────────────────────────

    def xpppf(self):
        mc = self._require_controller()
        if mc is None:
            return
        speed, steps = self.x_speed_bx.value(), self.x_multible.value() * self.x_angle_bx.value()
        self._run(lambda: mc.move_x(steps, speed=speed, owner=self))

    def xmmmf(self):
        mc = self._require_controller()
        if mc is None:
            return
        speed, steps = self.x_speed_bx.value(), self.x_multible.value() * self.x_angle_bx.value()
        self._run(lambda: mc.move_x(-steps, speed=speed, owner=self))

    def ypppf(self):
        mc = self._require_controller()
        if mc is None:
            return
        speed, steps = self.y_speed_bx.value(), self.y_multible.value() * self.y_angle_bx.value()
        self._run(lambda: mc.move_y(steps, speed=speed, owner=self))

    def ymmmf(self):
        mc = self._require_controller()
        if mc is None:
            return
        speed, steps = self.y_speed_bx.value(), self.y_multible.value() * self.y_angle_bx.value()
        self._run(lambda: mc.move_y(-steps, speed=speed, owner=self))

    def _update_coords(self):
        mc = self.mc()
        if mc is None:
            set_status(self.coord_display, "Stage not connected", "neutral")
        elif not mc.is_position_valid():
            z = "?" if mc.supports_axis('Z') else "unavailable"
            set_status(
                self.coord_display,
                f"X: ?, Y: ?, Z: {z} — POSITION UNKNOWN",
                "unknown",
            )
        else:
            z = mc.get_z() if mc.supports_axis('Z') else "unavailable"
            set_status(
                self.coord_display,
                f"X: {mc.get_x()}, Y: {mc.get_y()}, Z: {z}",
                "connected",
            )

    def show_coords(self):
        self._update_coords()

    # ── scan ────────────────────────────────────────────────────────────────

    def guard_smart_scan(self):
        job = self.worker
        if job and not job.rendering and job.capture_region and not job.motion_cancelled():
            if self.window().isMinimized() or self.image_frame_manager.region() != job.capture_region:
                job.reason = "Capture area changed."
                self.stop_scan()
            else:
                job.heartbeat = time.monotonic() + 2

    def smart_scan(self, mode="base", single=False, *, draft=None, detector=None, still_valid=None):
        from .chip_dialog import ChipDialog
        if self.worker or self.manual_tab.has_active_motion() or self.has_active_jogging():
            self._set_scan_status("Wait for motion to finish first.", "warning")
            return self.scan_info.text()
        self.smart_btn.setChecked(True)
        self.boundary.setCurrentIndex(int(mode == "base"))
        mc = self.mc() if self._controller_ready() else None
        region = self.image_frame_manager.region()
        revision = mc.revision if mc else None
        try:
            frame = self.image_frame_manager.get_screenshot(region)
            if frame.ndim != 3 or frame.shape[2] != 3 or min(frame.shape[:2]) < 32:
                raise ValueError("Invalid capture")
        except Exception:
            self._set_scan_status("Check microscope capture permissions.", "error")
            return self.scan_info.text()
        folder = str(draft.destination) if draft else self.saving_folder_lineEdit.text().strip()
        guide = getattr(getattr(self.window(), "agent", None), "axes", None)
        corner = draft.corner if draft else guide.corner() if guide else ""
        axes = draft.axes if draft else guide.active() if guide else None
        dialog = ChipDialog(self, frame, folder, mode, single, connected=mc is not None,
                            axes=axes, start_corner=corner, expert=self.expert)
        mode_choice = draft.saving if draft else self.saving_mode()
        if (detector if detector is not None else self.a_eye_tab.pipeline)._model is None:
            mode_choice = ALL
        dialog.save_label = LABELS[mode_choice]
        dialog.framing.setChecked(draft.framing if draft else self.framing.isChecked())
        dialog.overlap.setValue(draft.overlap if draft else self.overlap.value())
        if not draft:
            if guide:
                first = self.window().agent.scan_chat.fresh()
                dialog.dx.setValue(first.dx)
                dialog.dy.setValue(-first.dy)
                dialog.speed.setValue(first.sx)
            if corner.endswith("right"):
                dialog.dx.setValue(-abs(dialog.dx.value()))
            if corner.startswith("bottom"):
                dialog.dy.setValue(abs(dialog.dy.value()))
        if draft:
            dialog.width_limit.setValue(draft.x_limit)
            dialog.height_limit.setValue(0 if single else draft.y_limit)
            dialog.gap.setValue(draft.gap)
            dialog.vertical.setChecked(not single and draft.vertical)
            dialog.dx.setValue(draft.step_x)
            dialog.dy.setValue(draft.step_y)
            dialog.speed.setValue(draft.sx)
        try:
            if not dialog.exec_() or mc is None or not dialog.start.isEnabled():
                return "Smart scan cancelled."
            folder, plan, speed = dialog.folder, dialog.plan, dialog.speed.value()
        finally:
            dialog.deleteLater()
        if (self.window().isMinimized() or self.mc() is not mc or not self._controller_ready() or mc.revision != revision
                or self.image_frame_manager.region() != region or (still_valid and not still_valid())
                or (not draft and guide and (axes != guide.active() or corner != guide.corner()))):
            self._set_scan_status("Stage or view changed. Review the scan again.", "warning")
            return self.scan_info.text()
        created_root = None
        if draft:
            from .scan_files import prepare_folder
            try:
                created_root = prepare_folder(folder)
            except OSError:
                return "Cannot create the output folder. Change it and review again."
        else:
            self.saving_folder_lineEdit.setText(folder)
        self.boundary.setCurrentIndex(int(plan.mode == "base"))
        self.framing.setChecked(bool(plan.overlap))
        if plan.overlap:
            self.overlap.setValue(plan.overlap)
        self.start_scan(smart=plan, speed=speed, detector=detector, smart_folder=folder,
                        axes=axes, saving=mode_choice, created_root=created_root)
        return self.scan_info.text()

    def start_scan(self, checked=False, *, smart=None, speed=None, draft=None, detector=None, smart_folder=None, axes=None, permit=None, line=None, saving=None, created_root=None):
        mc = self._require_controller()
        if mc is None:
            report("[AutoScan] No live motion controller — connect from the Stage tab first.")
            return
        if self.worker is not None:
            self._set_scan_status("A scan is already running.", "warning")
            return
        if self.manual_tab.has_active_motion() or self.has_active_jogging():
            self._set_scan_status(
                "Wait for current manual motion to finish before scanning.", "warning"
            )
            return
        save_folder = str(draft.destination) if draft else smart_folder or self.saving_folder_lineEdit.text().strip()
        if not save_folder:
            self._set_scan_status("Choose a scan output folder first.", "warning")
            report("[AutoScan] Please select a save folder first.")
            return

        fast_axis = 'x' if self.fast_x_rad.isChecked() else 'y'
        saving = draft.saving if draft else saving or self.saving_mode()

        if fast_axis == 'x':
            fast_n, fast_angle, fast_speed = self.x_multible.value(), self.x_angle_bx.value(), self.x_speed_bx.value()
            slow_n, slow_angle, slow_speed = self.y_multible.value(), self.y_angle_bx.value(), self.y_speed_bx.value()
        else:
            fast_n, fast_angle, fast_speed = self.y_multible.value(), self.y_angle_bx.value(), self.y_speed_bx.value()
            slow_n, slow_angle, slow_speed = self.x_multible.value(), self.x_angle_bx.value(), self.x_speed_bx.value()

        # read inference params from Find tab
        ratio      = self.a_eye_tab.ratio_spin.value()
        batch_size = self.a_eye_tab.pred_batch_size_spin.value()
        radius     = self.a_eye_tab.radius_spin.value()

        zigzag = self.zigizag_chkbx.isChecked()

        route = None
        if line:
            if (not axes or smart or draft or not permit or not line.scan
                    or line.detector is not detector or speed != line.speed):
                self._set_scan_status("Line review changed. No scan started.", "warning")
                return
            if detector is None:
                from .pipeline import AutoScanPipeline
                detector = AutoScanPipeline()
            route = LineRoute(line)
            axis, sign = line.logical
            fast_axis, fast_n, slow_n = axis.lower(), min(10000, line.steps+1), 1
            fast_angle, slow_angle = sign*line.increment, 0
            fast_speed = slow_speed = speed
            zigzag, saving = True, line.saving
        if smart:
            route = FramedRoute(smart) if smart.overlap else ChipRoute(smart)
            fast_axis = "y" if smart.vertical else "x"
            fast_n, slow_n = route.plan.cols, route.plan.rows
            fast_angle, slow_angle = route.plan.dx, route.plan.dy
            fast_speed = slow_speed = speed
            zigzag = True
        if draft:
            fast_axis, zigzag = "x", draft.zigzag
            fast_n, fast_angle, fast_speed, slow_n, _, slow_speed = draft.validate().values()
            fast_angle, slow_angle = draft.step_x, draft.step_y
            if draft.vertical:
                fast_axis = "y"
                fast_n, slow_n = slow_n, fast_n
                fast_angle, slow_angle = slow_angle, fast_angle
                fast_speed, slow_speed = slow_speed, fast_speed
        pipeline = detector if detector is not None else self.a_eye_tab.pipeline
        if pipeline._model is None:
            saving = ALL
        job = ScanWorker(mc, self.image_frame_manager, pipeline,
                         fast_axis, fast_n, fast_angle, fast_speed, slow_n, slow_angle, slow_speed,
                         saving == ALL, save_folder, ratio, batch_size, radius, zigzag, None)
        job.mode = saving
        job.files.created_root = created_root
        job.voice_permit = permit
        job.reviewed_speeds = job.speeds()
        job.route = route
        job.axes = draft.axes if draft else axes
        job.atlas = Atlas(job)
        if not job.axes and not route:
            guide = getattr(getattr(self.window(), "agent", None), "axes", None)
            job.atlas.axes = guide.active() if guide else None
            if job.atlas.axes and job.atlas.axes.x in ("up", "down"):
                job.atlas.pitch = job.atlas.pitch[::-1]
        if line:
            job.direction_note = line.describe(axes)
        elif job.axes:
            from .stage_map import route_description
            dx, dy = (smart.dx, smart.dy) if smart else (draft.step_x, draft.step_y)
            job.direction_note = route_description("", job.axes, dx, dy, fast_axis == "y", zigzag)
        if draft and max(draft.nx, draft.ny) <= 2:
            job.trial_frames = []
            job.smart_trial = draft.mode == "base"
        if route or draft:
            job.capture_region = self.image_frame_manager.region()
            job.heartbeat = time.monotonic() + 2
        owner = job
        job.owner = owner
        if not mc.acquire_exclusive(owner):
            self._set_scan_status("Stage is busy or its position is unknown.", "unknown")
            return

        self._scan_owner = owner
        self._scan_error = None
        self.worker = job
        self.show_detector()
        if line:
            self.running_plan.setText(line.describe(axes) + "\n" + save_folder)
        elif draft:
            self.running_plan.setText(
                f"Agent scan · {draft.nx} × {draft.ny} fields\n"
                f"X {draft.step_x} steps · Y {draft.step_y} steps\n"
                f"{self.detector_label.text()}\n{LABELS[saving]} in {save_folder}")
        else:
            self.running_plan.clear()
        self.scan_controller = mc
        self.scan_folder = os.path.abspath(save_folder)
        self.row_counts = {}
        self.latest_frame = self.latest_match = None
        self.scan_connection = mc.connection_id
        self.scan_start = mc.get_x(), mc.get_y(), mc.get_z()
        self.candidates = []
        self.scan_fields = []
        self.candidate_fields = []
        (self.smart_btn if route else self.regular_btn).setChecked(True)
        self.update_mode()
        self.regular_btn.setEnabled(False)
        self.smart_btn.setEnabled(False)
        self.auto_scroll_area.setEnabled(False)
        if route or draft:
            self.guard_timer.start()
        self.trial_report = None
        self.scan_number += 1
        self.scan_counts = dict(state="running", positions=0, total=slow_n * fast_n,
                                candidate_frames=0, candidate_regions=0, errors=0, smart=bool(route), vertical=fast_axis == "y",
                                detectors=1 + int(bool(self.worker.pipeline.second_path))
                                if self.worker.pipeline._model is not None else 0)
        self.worker.step_done.connect(self.on_step_done)
        self.worker.stage_failed.connect(self.on_stage_failed)
        self.worker.save_failed.connect(self.on_save_failed)
        self.worker.mapping.connect(self.on_mapping)
        self.worker.finished.connect(self.on_finished)
        self._discard_requested = self._deferred = False
        self.start_btn.hide()
        self.stop_btn.setText("Stop scan")
        self.abort_btn.show()
        self.skip_btn.show()
        self.skip_btn.setEnabled(True)

        self.manual_tab.set_scan_active(True)
        self._set_jogging_enabled(False)
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.scan_progress.show()
        self.scan_progress.setFormat("%v frames · limit %m" if route else "%v / %m frames")
        self._set_progress(0, slow_n * fast_n)
        self._set_scan_status(
            "Line scan running. Press Stop to interrupt." if line else
            "Smart scan running. Press Stop to interrupt." if route else
            f"Scanning {fast_n} × {slow_n} positions — press Stop to interrupt.",
            "busy",
        )
        self.journal.start(job, self.scan_folder)
        self.worker.start()
        report(f"[AutoScan] Started — {slow_n}×{fast_n} grid, fast={fast_axis}, save={saving}")

    def on_mapping(self):
        self.guard_timer.stop()
        self.stop_btn.setEnabled(False)
        if self.worker and not self._discard_requested and not self._scan_error:
            self._set_scan_status("Building maps from captured fields…", "busy")

    def skip_maps(self):
        if self.worker:
            self.worker.skip.set()
            self.skip_btn.setEnabled(False)
            if not self._scan_error:
                self._set_scan_status("Skipping maps. Keeping scan photos.")

    def abort_scan(self):
        from PyQt5.QtWidgets import QMessageBox
        if not self.worker or self._deciding or self._cleanup:
            return
        self._deciding = True
        self.stop_scan()
        try:
            answer = QMessageBox.question(self, "Discard this scan?",
                "Stop requested. Delete only this scan’s photos, previews and maps? "
                "Earlier scans stay on disk. The stage will not return to its start.",
                QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
            self._discard_requested = answer == QMessageBox.Discard
            if self._discard_requested:
                self.skip_maps()
                self._set_scan_status("Discarding this scan…", "warning")
        finally:
            self._deciding = False
            if self._deferred:
                self.on_finished()

    def request_stop(self):
        # User Stop revokes voice permissions too. Internal worker stops are separate.
        agent = getattr(self.window(), "agent", None)
        if agent:
            agent.stop_scan()
        else:
            self.stop_jogs()
            self.stop_scan()

    def stop_scan(self):
        if self.worker and not self.worker.rendering:
            if not self.worker.reason:
                self.journal.stop()
            self.worker.stop()
            self.scan_counts["state"] = "stopping"
            self._set_scan_status("Stopping after the current operation…", "warning")
            report("[AutoScan] Stop requested.")

    def on_save_failed(self, message):
        self.scan_counts["state"] = "save failed"
        self._scan_error = message
        self._set_scan_status(f"Scan stopped. Could not save the frame at {message}", "error")

    def on_stage_failed(self, message):
        self.scan_counts["state"] = "stage error"
        self._scan_error = message
        self._set_scan_status(f"Scan aborted — stage error: {message}", "error")
        self.manual_tab._set_controller_status(f"Stage error — {message}", "error")
        self.manual_tab.show_coords()
        report(f"[AutoScan] Scan aborted — stage error: {message}")

    def on_step_done(self, info):
        if self.scan_counts:
            # A failed inference also emits a normal progress event for this position.
            visited = info["done"] + int("error" in info)
            self.scan_counts["positions"] = visited
            if info.get("skipped_base"):
                self.scan_counts["skipped_base"] = self.scan_counts.get("skipped_base", 0) + 1
            row = info["slow_i"] + 1
            counts = self.row_counts.setdefault(row, dict(positions=0, candidate_regions=0,
                                                           candidate_frames=0, errors=0))
            counts["positions"] = max(counts["positions"], info["fast_j"] + 1)
            counts["errors"] += int("error" in info)
            if info.get("display") is not None:
                # Reuse the detector's overlay. No extra inference, resizing or disk access on the scan thread.
                self.latest_frame = (row, info["fast_j"] + 1, info["display"],
                                     info.get("regions", 0), int(info["flake_size"]))
                if info.get("flake_found"):
                    self.latest_match = self.latest_frame
            if info.get("saved_field"):
                self.scan_fields.append(info["saved_field"])
            if info.get("flake_found"):
                self.candidate_fields.append(info.get("saved_field"))
                regions = max(1, info.get("regions", 1))
                counts["candidate_regions"] += regions
                counts["candidate_frames"] += 1
                self.scan_counts["candidate_regions"] += regions
                self.candidates.append((info["x"], info["y"], info["z"], regions))
            self.scan_counts["errors"] += int("error" in info)
            self.scan_counts["candidate_frames"] += int(bool(info.get("flake_found")))
        self._set_progress(info.get('done', 0), info.get('total', 1))
        if 'error' in info:
            self._set_scan_status(f"Frame error: {info['error']}", "warning")
            return
        x, y, z = info['x'], info['y'], info['z']
        z_text = z if self._supports_axis('Z') else "unavailable"
        set_status(self.coord_display, f"X: {x}, Y: {y}, Z: {z_text}", "connected")
        flake_txt = f"flake=YES ({info['flake_size']}pts)" if info['flake_found'] else "flake=no"
        if info.get("overlap") is not None:
            flake_txt += f" · overlap {info['overlap']:.1%}"
        self._set_scan_status(
            f"Step {info['done']}/{info['total']}  s={info['slow_i']} f={info['fast_j']}  {flake_txt}",
            "busy",
        )

    def on_finished(self):
        self.guard_timer.stop()
        if self._deciding:
            self._deferred = True
            return
        if self._discard_requested and not self._cleanup:
            self._cleanup = DiscardFiles(self.worker.files)
            self._cleanup.finished.connect(self.on_finished)
            self._cleanup.start()
            return
        job = self.worker
        self.skip_btn.hide()
        self.abort_btn.hide()
        self.start_btn.show()
        self.regular_btn.setEnabled(True)
        self.smart_btn.setEnabled(True)
        self.auto_scroll_area.setEnabled(True)
        self.trial_report = self.worker.trial_report
        reason = self.worker.reason
        if getattr(job, "failed", False) and not self.scan_counts.get("positions") and not self.scan_counts.get("errors"):
            self.scan_counts["errors"] = 1
        if reason:
            self.scan_counts["reason"] = reason
        if self.scan_counts.get("state") in ("running", "stopping"):
            self.scan_counts["state"] = "stopped" if self.worker._stop else "finished"
        mc = self.mc()
        if mc is not None and self._scan_owner is not None:
            mc.release_exclusive(self._scan_owner)
        self._scan_owner = None
        permit = getattr(self.worker, "voice_permit", None)
        if permit and (self._discard_requested or self.scan_counts.get("state") != "finished" or self.scan_counts.get("errors")):
            permit.revoked.set()
        self.worker.owner = None
        if self.worker.smart_trial:
            self.smart_btn.setChecked(True)
            self.boundary.setCurrentIndex(1)
        self.worker = None
        self.running_plan.clear()
        self.update_mode()
        self.show_detector()
        self.manual_tab.set_scan_active(False)
        self._set_jogging_enabled(True)
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if self._discard_requested:
            failures = self._cleanup.failures
            self._cleanup = None
            self._discard_requested = False
            self.journal.current = None
            self.scan_folder = self.scan_start = self.scan_controller = self.scan_connection = None
            self.trial_report = self.latest_frame = self.latest_match = None
            self.scan_fields, self.candidate_fields, self.candidates = [], [], []
            self.row_counts, self.scan_counts = {}, {}
            self.scan_progress.setFormat("Idle")
            self._set_progress(0, 1)
            note = f"Abort incomplete. {failures} files changed or could not be removed." if failures else "Scan discarded."
            if self._scan_error:
                note += " " + self._scan_error
            self._set_scan_status(note, "error" if failures or self._scan_error else "warning")
            self.scan_completed.emit()
            return
        if job.map_note:
            self.scan_counts["maps"] = job.map_note
        if self._scan_error is None:
            state = "Scan stopped." if self.scan_counts["state"] == "stopped" else "Scan finished."
            self._set_scan_status(f"{state} {reason} {job.map_note}".strip(),
                                  "warning" if job.map_error or self.scan_counts["state"] == "stopped" else "connected")
            report(f"[AutoScan] {state} {reason}".strip())
        self.journal.finish(self.scan_counts)
        self.scan_completed.emit()
