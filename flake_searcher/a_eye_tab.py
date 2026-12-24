from PyQt5.QtWidgets import QWidget, QFileDialog, QDialog, QLabel, QScrollArea, QVBoxLayout
from PyQt5.QtCore import QThread, pyqtSignal, QEvent, Qt
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import QGraphicsScene, QComboBox, QDialogButtonBox, QSpinBox, QPushButton, QCheckBox
from copy import copy
from pathlib import Path
from PyQt5 import uic
import cv2
import os
import shutil

from .pipeline import AutoScanPipeline
from .local_detector import LocalDetector, ViewSettings, read_image
from .library import (EXAMPLES, EXAMPLE_KEYS, STARTER_KEYS, display_name, model_folders, picker_entries,
                      objective_from_name, loaded_description)
from .image_frame_manager import ImageFrameManager
from .paths import ui_path
from .ui_feedback import report, set_status
from .starter_features import REFERENCES


class ViewDialog(QDialog):
    def __init__(self, parent, view, photo_bg, uses_border):
        super().__init__(parent)
        self.setWindowTitle("Microscope view setup")
        layout = QVBoxLayout(self)

        def note(text):
            label = QLabel(text)
            label.setWordWrap(True)
            layout.addWidget(label)

        models = parent.view_models()
        self.defaults = parent.default_view()
        self.calibrated = any(m.data["min_width_um"] or m.data["min_height_um"] for m in models)
        limits = [m.data.get("min_area_px", 1000) for m in models]
        note("Minimum flake area in this view")
        self.area_mode = QComboBox()
        self.area_mode.setAccessibleName("Minimum flake area")
        self.area_mode.addItem("Model default" + (f" ({limits[0]:,} px²)" if len(set(limits)) == 1 else " per model"))
        self.area_mode.addItem("Set area in screen pixels")
        self.area_mode.addItem("No minimum area")
        self.area_mode.setCurrentIndex(0 if view.min_area_px is None else 1 if view.min_area_px else 2)
        layout.addWidget(self.area_mode)
        self.area = QSpinBox()
        self.area.setRange(1, 1_000_000_000)
        self.area.setSuffix(" px²")
        self.area.setAccessibleName("Minimum area in square screen pixels")
        self.area.setValue(view.min_area_px or 200)
        layout.addWidget(self.area)
        note("Lower values keep smaller candidates and can add noise. "
             "Shape, width, height and CNN checks still apply.")
        self.scale_option = QCheckBox("Use viewer zoom for calibrated sizes" if self.calibrated
                                     else "Scale the model minimum by viewer zoom")
        self.scale_option.setChecked(view.percent != 100)
        layout.addWidget(self.scale_option)
        self.zoom = QSpinBox()
        self.zoom.setRange(5, 800)
        self.zoom.setSuffix("%")
        self.zoom.setAccessibleName("Display zoom")
        self.zoom.setValue(view.percent)
        layout.addWidget(self.zoom)
        self.scale_option.toggled.connect(self.toggle_zoom)
        self.area_mode.currentIndexChanged.connect(self.show_area)
        self.show_area()
        self.reference = None
        locked = [REFERENCES[m.data["mode"]] for m in models if m.data["mode"] in REFERENCES]
        if locked:
            note("Trained background · " + " / ".join(locked) +
                 ". Recomputed in each image using the saved method.")
        if uses_border:
            note("Background for border models" if locked else "Background")
            self.reference = QComboBox()
            self.reference.setAccessibleName("Background reference")
            self.reference.addItem("Estimate from view edges", None)
            if view.background:
                self.reference.addItem(f"Keep current RGB {view.background}", view.background)
                self.reference.setCurrentIndex(1)
            if photo_bg and photo_bg != view.background:
                self.reference.addItem(f"Last test photo RGB {photo_bg}", photo_bg)
            if parent.supports_local():
                self.reference.addItem("Local contrast · nearby substrate", "local")
                if view.local:
                    self.reference.setCurrentIndex(self.reference.count()-1)
            layout.addWidget(self.reference)
            if parent.supports_local():
                note("Local contrast uses the matching 5× Colour local model on this view "
                     "before the usual contour and optional CNN checks.")
            note("For fixed RGB, test a full photo under the same lighting first.")
        note("Only live .flake.json checks and new scans use these settings. "
             "Check a known flake and a blank field.")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Reset).clicked.connect(self.reset_view)
        layout.addWidget(buttons)
        self.resize(380, self.sizeHint().height())

    def toggle_zoom(self, enabled):
        self.zoom.setVisible(enabled)
        if not enabled:
            self.zoom.setValue(100)

    def show_area(self):
        self.area.setVisible(self.area_mode.currentIndex() == 1)
        allow_scale = self.calibrated or self.area_mode.currentIndex() == 0
        self.scale_option.setVisible(allow_scale)
        if not allow_scale:
            self.scale_option.setChecked(False)
        self.zoom.setVisible(allow_scale and self.scale_option.isChecked())

    def reset_view(self):
        self.area_mode.setCurrentIndex(2 if self.defaults.min_area_px == 0 else 0)
        self.area.setValue(200)
        self.scale_option.setChecked(False)
        self.zoom.setValue(100)
        if self.reference is not None:
            self.reference.setCurrentIndex(self.reference.findData("local") if self.defaults.local else 0)

    def settings(self):
        ref = self.reference.currentData() if self.reference else None
        area = (None, self.area.value(), 0)[self.area_mode.currentIndex()]
        return ViewSettings(self.zoom.value(), None if ref == "local" else ref, area, ref == "local")


class InferenceWorker(QThread):
    done = pyqtSignal(object, object, object)  # cls_mat, img_disp, stats
    error = pyqtSignal(str)

    def __init__(self, pipeline, image, ratio, batch_size, radius):
        super().__init__()
        self.pipeline   = copy(pipeline)
        self.image      = image   # file path or BGR numpy array
        self.ratio      = ratio
        self.batch_size = batch_size
        self.radius     = radius

    def run(self):
        try:
            cls_mat, img_disp, stats = self.pipeline.test(
                self.image,
                live=not isinstance(self.image, (str, Path)),
                ratio=self.ratio,
                batch_size=self.batch_size,
                radius=self.radius,
            )
            self.done.emit(cls_mat, img_disp, stats)
        except Exception as e:
            self.error.emit(str(e))


class FolderInferenceWorker(QThread):
    done = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, pipeline, folder, ratio, batch_size, radius):
        super().__init__()
        self.pipeline   = pipeline
        self.folder     = folder
        self.ratio      = ratio
        self.batch_size = batch_size
        self.radius     = radius

    def run(self):
        try:
            output_folder = os.path.join(self.folder, "a_eye_results")
            os.makedirs(output_folder, exist_ok=True)

            total_files = 0
            saved_files = 0

            for name in os.listdir(self.folder):
                path = os.path.join(self.folder, name)
                if not os.path.isfile(path):
                    continue

                try:
                    img = read_image(path)[0]
                except (ValueError, cv2.error):
                    continue

                total_files += 1

                _, _, stats = self.pipeline.test(
                    img,
                    ratio=self.ratio,
                    batch_size=self.batch_size,
                    radius=self.radius,
                )

                flake_size = stats['filtered']
                if flake_size <= 0:
                    continue

                tag = f"_{stats['matches']}" if stats.get("matches") else ""
                new_name = f"s{flake_size:03d}{tag}_{name}"
                save_path = os.path.join(output_folder, new_name)
                shutil.copy2(path, save_path)
                saved_files += 1

            self.done.emit(
                f"Folder done. checked: {total_files}  saved: {saved_files}  folder: {output_folder}"
            )
        except Exception as e:
            self.error.emit(str(e))


class A_Eye_Tab(QWidget):
    def __init__(self, image_frame_manager: ImageFrameManager):
        super().__init__()
        uic.loadUi(str(ui_path("a_eye_tab.ui")), self)

        self.image_frame_manager = image_frame_manager
        self.pipeline = AutoScanPipeline()
        self.photo_bg = None
        self.worker = None
        self._last_pixmap = None

        self.graphicsView.viewport().installEventFilter(self)

        self.ratio_spin.setToolTip("Grid density: one sample point every N pixels. Lower = more points, slower.")
        self.pred_batch_size_spin.setToolTip("Number of grid points sent to the model at once. Higher = faster (if GPU memory allows).")
        self.radius_spin.setToolTip("Radius in pixels of the circles drawn on detected flake locations.")

        self.chose_model_btn.clicked.connect(self.load_model)
        self.check_an_img_btn.clicked.connect(self.check_image)
        self.check_current_win_btn.clicked.connect(self.check_current_window)
        self.view_btn = QPushButton("View setup…")
        self.view_btn.clicked.connect(self.setup_view)
        self.inspection_layout.addWidget(self.view_btn, 2, 0, 1, 2)
        self.check_fldr_btn.clicked.connect(self.check_folder)
        self.examples_btn.clicked.connect(lambda: self.load_model(folder=EXAMPLES))
        for combo in (self.models, self.second_models):
            combo.installEventFilter(self)
            combo.setSizeAdjustPolicy(combo.AdjustToMinimumContentsLengthWithIcon)
            combo.setMaxVisibleItems(14)
        self.second_models.activated.connect(self.choose_second)
        self.models.activated.connect(self.choose_entry)
        self.refresh_models()
        self.set_expert(False)

    def set_expert(self, enabled):
        self.expert = enabled
        self.a_eye_settings_scroll_area.setMinimumHeight(0 if enabled else 344)
        for control in (self.detector_settings_group, self.chose_model_lineEdit,
                        self.check_fldr_btn):
            control.setVisible(enabled)
        self.inspection_layout.addWidget(self.check_an_img_btn, 0, 0, 1, 1 if enabled else 2)

    def refresh_models(self):
        active, second = self.pipeline.active_path, self.pipeline.second_path
        folder = active.parent if active else EXAMPLES
        outside = folder != EXAMPLES
        self.examples_btn.setVisible(outside)
        self.chose_model_btn.setText("Open model A…" if second else
                                     "Open model…" if outside else "Open file (.flake.json or .h5)…")
        self.model_group.setTitle("1. Search with two models" if second else "1. Choose a model")
        self.second_models.setVisible(bool(active))
        other_folder = second.parent if second else folder
        # A and B each follow the last successful load in their own slot.
        entries = picker_entries(folder)
        other_entries = entries if other_folder == folder else picker_entries(other_folder)
        for combo, selected, other, choices in (
            (self.models, active, second, entries),
            (self.second_models, second, active, other_entries),
        ):
            combo.clear()
            if combo is self.models:
                combo.addItem("Choose a target and objective…" if folder == EXAMPLES else "Choose a model…")
                combo.model().item(0).setEnabled(False)
            else:
                combo.addItem("Remove model B" if second else "Add second model (optional)")
            objective = objective_from_name(display_name(other)) if other else None
            for label, path in sorted(choices, key=lambda entry: entry[1] not in STARTER_KEYS):
                if path == other:
                    continue
                if path != selected and objective and objective_from_name(label) not in (None, objective):
                    continue
                if path in STARTER_KEYS:
                    label = label.replace("Colour local", "Local").replace("Colour radial", "Radial")
                    label = "First pass · " + label
                combo.addItem(label, str(path))
                combo.setItemData(combo.count()-1, str(path), Qt.ToolTipRole)
            if selected:
                index = combo.findData(str(selected))
                if index < 0:  # A loaded model survives moving or removing its file.
                    combo.addItem(selected.name, str(selected))
                    index = combo.count()-1
                combo.setCurrentIndex(index)
            combo.setToolTip(str(selected or folder))
        if other_folder != EXAMPLES:
            self.second_models.addItem("Choose B from examples…")
        self.second_models.addItem("Open second file (.flake.json or .h5)…")
        if active:
            locations = model_folders()

            def describe(path, model):
                source = locations.get(path.parent, path.parent.name or str(path.parent))
                return f"{loaded_description(model)} · {source}"

            note = describe(active, self.pipeline._model)
            if second:
                note = f"A · {note}"
                self.second_note.setText(f"B · {describe(second, self.pipeline.second_model)}")
                self.second_note.setToolTip(str(second))
            self.fixed_model_note.setText(note)
        self.second_note.setVisible(bool(second))
        self.fixed_model_note.setVisible(bool(active))
        self.fixed_model_note.setToolTip("\n".join(str(p) for p in (active, second) if p))
        self.inspection_group.setEnabled(self.pipeline._model is not None)
        self.view_btn.setVisible(bool(self.view_modes()))
        self.update_view_button()

    def update_view_button(self):
        view = self.pipeline.view
        self.view_btn.setText("View setup…" if view == ViewSettings() else f"View · {view.label}…")
        self.view_btn.setToolTip("Minimum area and background for live checks and new scans. " +
                                 (f"Fixed RGB {view.background}" if view.background else view.label))

    def view_models(self):
        return [m for m in (self.pipeline._model, self.pipeline.second_model) if isinstance(m, LocalDetector)]

    def supports_local(self):
        border = [m for m in self.view_models() if m.data["mode"] in ("contrast", "contour")]
        return bool(border) and all(m.local_proposals is not None for m in border)

    def default_view(self):
        # Both JSON detectors share one area setting. Don't disable the size
        # filter on a different detector just because its partner supports local.
        models = self.view_models()
        if models and all(m.local_proposals is not None or m.data["mode"] in REFERENCES for m in models):
            return ViewSettings(min_area_px=0, local=self.supports_local())
        return ViewSettings()

    def view_modes(self):
        return {model.data["mode"] for model in self.view_models()}

    def setup_view(self):
        uses_border = bool(self.view_modes() & {"contrast", "contour"})
        dialog = ViewDialog(self, self.pipeline.view, self.photo_bg, uses_border)
        try:
            if dialog.exec_() == QDialog.Accepted and dialog.settings() != self.pipeline.view:
                self.pipeline.view = dialog.settings()
                self._last_pixmap = None
                self.graphicsView.setScene(None)
                self.update_view_button()
                self._set_status("Check the microscope view again. Running scans keep their settings.")
        finally:
            dialog.deleteLater()

    def choose_entry(self, index):
        path = self.models.itemData(index)
        if path:
            self.select_model(path)

    def choose_second(self, index):
        if index == 0:
            self.select_model(None, second=True)
        elif self.second_models.itemData(index):
            self.select_model(self.second_models.itemData(index), second=True)
        elif index == self.second_models.count() - 2:
            self.load_model(second=True, folder=EXAMPLES)
        else:
            self.load_model(second=True)

    def _set_status(self, text, state="neutral"):
        set_status(self.info, text, state)

    def _set_busy(self, busy):
        for button in (
            self.chose_model_btn,
            self.examples_btn,
            self.models,
            self.second_models,
            self.check_an_img_btn,
            self.check_current_win_btn,
            self.view_btn,
            self.check_fldr_btn,
        ):
            button.setEnabled(not busy)

    def eventFilter(self, obj, event):
        if obj in (self.models, self.second_models) and event.type() == QEvent.Wheel:
            event.ignore()
            return True
        if obj is self.graphicsView.viewport():
            if event.type() == QEvent.MouseButtonDblClick:
                self._open_fullsize()
            elif event.type() == QEvent.Resize:
                self._fit_result()
        return super().eventFilter(obj, event)

    def _fit_result(self):
        scene = self.graphicsView.scene()
        if scene is not None and not scene.itemsBoundingRect().isEmpty():
            self.graphicsView.fitInView(scene.itemsBoundingRect(), Qt.KeepAspectRatio)

    def _open_fullsize(self):
        if self._last_pixmap is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Find · Full size")
        dlg.resize(900, 700)
        label = QLabel()
        label.setPixmap(self._last_pixmap)
        scroll = QScrollArea()
        scroll.setWidget(label)
        scroll.setWidgetResizable(False)
        layout = QVBoxLayout()
        layout.addWidget(scroll)
        dlg.setLayout(layout)
        dlg.show()

    def load_model(self, *, second=False, folder=None):
        current = (self.pipeline.second_path if second else None) or self.pipeline.active_path
        start = folder or (current.parent if current else EXAMPLES)
        path, _ = QFileDialog.getOpenFileName(
            self, "Open a trusted detector", str(start),
            "Flake Searcher models (*.flake.json *.h5);;Colour and CNN (*.flake.json);;Neural networks (*.h5)")
        if path:
            self.select_model(path, second=second)
        else:
            self.refresh_models()

    def select_model(self, path, *, second=False):
        if self.worker and self.worker.isRunning():
            self.refresh_models()
            self._set_status("Wait for the current check to finish before switching.", "warning")
            return
        try:
            follow_defaults = not second or self.pipeline.view == self.default_view()
            if second and path is None:
                self.pipeline.clear_second()
            else:
                self.pipeline.load_model_from_path(path, second=second)
            if not second:
                self.photo_bg = None
                self.chose_model_lineEdit.setText(str(path))
                self.chose_model_lineEdit.setToolTip(str(path))
            if follow_defaults or not self.view_modes():
                self.pipeline.view = self.default_view()
            elif not self.view_modes() & {"contrast", "contour"} or (
                    self.pipeline.view.local and not self.supports_local()):
                view = self.pipeline.view
                self.pipeline.view = ViewSettings(view.percent, min_area_px=view.min_area_px)
            self._last_pixmap = None
            self.graphicsView.setScene(None)
            if self.pipeline.second_path:
                message = "Find either target. Green = A, magenta = B, yellow = both."
            else:
                message = ("Ready. Check the microscope view." if self.pipeline.active_path in STARTER_KEYS
                           else "Model ready. Test a known photo first.")
            self._set_status(message, "connected")
        except Exception as e:
            self._set_status(f"Selection unchanged. Model load failed — {e}", "error")
        self.refresh_models()

    def _get_params(self):
        return (
            self.ratio_spin.value(),
            self.pred_batch_size_spin.value(),
            self.radius_spin.value(),
        )

    def _run_inference(self, image, *, done=None, failed=None):
        if self.pipeline._model is None:
            self._set_status("Choose a detector model first.", "warning")
            report("[A-Eye] Please load a model first.")
            return
        ratio, batch_size, radius = self._get_params()
        self.worker = InferenceWorker(self.pipeline, image, ratio, batch_size, radius)
        self._set_busy(True)
        self._set_status("Running inference…", "busy")
        self.worker.done.connect(self._show_result)
        self.worker.error.connect(self._on_inference_error)
        if done:
            self.worker.done.connect(done)
        if failed:
            self.worker.error.connect(failed)
        self.worker.start()

    def check_image(self):
        if self.pipeline._model is None:
            self._set_status("Choose a model above before selecting a photo.", "warning")
            return
        start = ""
        active = self.pipeline.active_path
        if active in EXAMPLE_KEYS:
            from .example_photos import photo_root
            folder = photo_root().joinpath(*EXAMPLE_KEYS[active].split("-"))
            if folder.is_dir():
                start = str(folder)
        path, _ = QFileDialog.getOpenFileName(self, "Select image", start, "Images (*.png *.jpg *.tif *.bmp)")
        if path:
            self._run_inference(path)

    def check_folder(self):
        if self.pipeline._model is None:
            self._set_status("Choose a detector model first.", "warning")
            report("[A-Eye] Please load a model first.")
            return

        folder = QFileDialog.getExistingDirectory(self, "Select folder")
        if not folder:
            return

        ratio, batch_size, radius = self._get_params()
        self.worker = FolderInferenceWorker(self.pipeline, folder, ratio, batch_size, radius)
        self._set_busy(True)
        self._set_status("Checking folder…", "busy")
        self.worker.done.connect(self._on_folder_done)
        self.worker.error.connect(self._on_folder_error)
        self.worker.start()

    def check_current_window(self, *, done=None, failed=None):
        try:
            rgb = self.image_frame_manager.get_screenshot()
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            self._run_inference(bgr, done=done, failed=failed)
        except Exception as e:
            self._set_status(f"Microscope capture failed — {e}", "error")
            report(f"[A-Eye] Screenshot failed: {e}")

    def _show_result(self, _cls_mat, img_disp, stats):
        photo = isinstance(getattr(self.worker, "image", None), (str, Path))
        if photo and "bg" in stats and self.view_modes() & {"contrast", "contour"}:
            self.photo_bg = tuple(stats["bg"])
        hint = (" Check View setup and lighting." if not photo and self.view_modes() else "")
        h, w = img_disp.shape[:2]
        rgb = cv2.cvtColor(img_disp, cv2.COLOR_BGR2RGB)
        qimg = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg)

        self._last_pixmap = pixmap

        self._scene = QGraphicsScene()
        self._scene.addPixmap(pixmap)
        self.graphicsView.setScene(self._scene)
        self._fit_result()

        if "per_model" in stats:
            a, b = stats["per_model"]
            shared = stats["overlap"]
            message = (f"A · {a-shared} green   B · {b-shared} magenta\n"
                       f"Both · {shared} yellow   Total · {stats['filtered']} points")
            self._set_busy(False)
            self._set_status(message if a or b else "Neither model found a match." + hint, "connected")
            return

        unit = "region" if stats.get("regions") == 1 else "regions"
        regions = f"{stats['regions']} {unit}  |  " if 'regions' in stats else ""
        if stats.get("largest_bbox"):
            _, _, width, height = stats["largest_bbox"]
            regions += f"Largest (white box) ~{width} × {height} px  |  "
        info_text = (
            f"{regions}points: {stats['filtered']}  (raw: {stats['raw']})  |  "
            f"{stats['h']}x{stats['w']}px  |  "
            f"bg: {'local' if not photo and self.pipeline.view.local else stats['bg']}  |  "
            f"{stats['elapsed']:.1f}s"
        )
        if not self.expert:
            if not stats['filtered']:
                info_text = "No matching regions found."
            elif 'regions' in stats:
                info_text = f"{stats['regions']} candidate {unit} in green. White marks the largest."
            else:
                info_text = "Matching points are marked in green."
        if not stats["filtered"]:
            info_text += hint
        # A dense positive grid may be substrate. Keep the model's output
        # intact, but give the operator a visible check before starting a scan.
        level = "connected"
        if 'regions' not in stats and stats['filtered']:
            fraction = stats['filtered'] / (stats['rows'] * stats['cols'])
            if fraction > .5:
                info_text = (f"NN matched {fraction:.1%} of grid points. "
                             "Check a blank field before scanning." +
                             (f" {info_text}" if self.expert else ""))
                level = "warning"
        self._set_busy(False)
        self._set_status(info_text, level)
        report(f"[A-Eye] {info_text}")

    def _on_inference_error(self, message):
        self._set_busy(False)
        self._set_status(f"Inference failed — {message}", "error")
        report(f"[A-Eye] Error: {message}")

    def _on_folder_done(self, msg):
        self._set_busy(False)
        self._set_status(msg, "connected")
        report(f"[A-Eye] {msg}")

    def _on_folder_error(self, msg):
        self._set_busy(False)
        self._set_status(f"Folder check failed — {msg}", "error")
        report(f"[A-Eye] Error: {msg}")
