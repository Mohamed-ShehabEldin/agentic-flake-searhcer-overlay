from PyQt5.QtWidgets import QWidget, QFileDialog, QDialog, QLabel, QScrollArea, QVBoxLayout
from PyQt5.QtCore import QThread, pyqtSignal, QEvent, Qt
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import QGraphicsScene
from PyQt5 import uic
import cv2
import os
import shutil

from .pipeline import AutoScanPipeline
from .local_detector import read_image
from .library import catalog, model_files, model_folders, model_format, display_name, objective_from_name
from .library import METHODS, example_method
from .image_frame_manager import ImageFrameManager
from .paths import ui_path
from .ui_feedback import report, set_status


class InferenceWorker(QThread):
    done = pyqtSignal(object, object, object)  # cls_mat, img_disp, stats
    error = pyqtSignal(str)

    def __init__(self, pipeline, image, ratio, batch_size, radius):
        super().__init__()
        self.pipeline   = pipeline
        self.image      = image   # file path or BGR numpy array
        self.ratio      = ratio
        self.batch_size = batch_size
        self.radius     = radius

    def run(self):
        try:
            cls_mat, img_disp, stats = self.pipeline.test(
                self.image,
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
        self.worker = None
        self._last_pixmap = None

        self.graphicsView.viewport().installEventFilter(self)

        self.ratio_spin.setToolTip("Grid density: one sample point every N pixels. Lower = more points, slower.")
        self.pred_batch_size_spin.setToolTip("Number of grid points sent to the model at once. Higher = faster (if GPU memory allows).")
        self.radius_spin.setToolTip("Radius in pixels of the circles drawn on detected flake locations.")

        self.chose_model_btn.clicked.connect(self.load_model)
        self.check_an_img_btn.clicked.connect(self.check_image)
        self.check_current_win_btn.clicked.connect(self.check_current_window)
        self.check_fldr_btn.clicked.connect(self.check_folder)
        self.models.installEventFilter(self)
        self.collection.installEventFilter(self)
        self.collection.addItem("Starters & saved models")
        for key, label in METHODS.items():
            self.collection.addItem("Examples · " + label, key)
        self.collection.currentIndexChanged.connect(self.refresh_models)
        self.second_models.installEventFilter(self)
        self.second_models.activated.connect(self.choose_second)
        self.models.activated.connect(self.choose_entry)
        self.refresh_models()
        self.set_expert(False)

    def set_expert(self, enabled):
        self.expert = enabled
        self.a_eye_settings_scroll_area.setMinimumHeight(0 if enabled else 335)
        for control in (self.detector_settings_group, self.chose_model_lineEdit,
                        self.check_fldr_btn):
            control.setVisible(enabled)
        self.inspection_layout.addWidget(self.check_an_img_btn, 0, 0, 1, 1 if enabled else 2)

    def refresh_models(self):
        active = self.pipeline.active_path
        method = self.collection.currentData()
        files = [p for p in model_files() if example_method(p) == method]
        second = self.pipeline.second_path
        for path in (active, second):
            if path and path not in files:
                files.insert(0, path)
        self.second_models.setVisible(bool(active))
        self.second_models.clear()
        self.second_models.addItem("Remove model B" if second else "Add second model (optional)")
        self.second_models.setToolTip(str(second) if second else "Search for either target in the same frame.")
        self.model_group.setTitle("1. Search with two models" if second else "1. Choose a model")
        self.chose_model_btn.setText("Open file for A…" if second else "Open file (.flake.json or .h5)…")
        self.models.clear()
        self.models.addItem("Select a saved model…")
        self.models.model().item(0).setEnabled(False)
        objective = objective_from_name(display_name(active)) if active else None
        for name, path in catalog(files):
            compatible = not objective or objective_from_name(name) in (None, objective)
            if path != active and (compatible or path == second):
                self.second_models.addItem(("B · " if second else "") + name, str(path))
                index = self.second_models.count() - 1
                self.second_models.setItemData(index, str(path), Qt.ToolTipRole)
                if path == second:
                    self.second_models.setCurrentIndex(index)
            if path == second or (second and not compatible and path != active):
                continue
            self.models.addItem(("A · " if second else "") + name, str(path))
            self.models.setItemData(self.models.count()-1, str(path), Qt.ToolTipRole)
            if path == active:
                self.models.setCurrentIndex(self.models.count()-1)
        self.second_models.addItem("Open second file (.flake.json or .h5)…")
        folders = model_folders()
        locations = "Local model folders\n" + "\n".join(str(folder) for folder in folders)
        self.models.setToolTip(str(active) if active else locations)
        self.fixed_model_note.setToolTip(str(active) if active else locations)
        if active:
            origin = folders.get(active.parent, "Opened file")
            note = f"{origin} · {model_format(active)}"
            if second:
                note = f"A {model_format(active)} · B {model_format(second)}"
            self.fixed_model_note.setText(note)
        else:
            self.fixed_model_note.setText("Experimental examples" if method else "Models on this computer")
        self.inspection_group.setEnabled(self.pipeline._model is not None)

    def choose_entry(self, index):
        path = self.models.itemData(index)
        if path:
            self.select_model(path)

    def choose_second(self, index):
        if index == 0:
            self.select_model(None, second=True)
        elif self.second_models.itemData(index):
            self.select_model(self.second_models.itemData(index), second=True)
        else:
            self.load_model(second=True)

    def _set_status(self, text, state="neutral"):
        set_status(self.info, text, state)

    def _set_busy(self, busy):
        for button in (
            self.chose_model_btn,
            self.collection,
            self.models,
            self.second_models,
            self.check_an_img_btn,
            self.check_current_win_btn,
            self.check_fldr_btn,
        ):
            button.setEnabled(not busy)

    def eventFilter(self, obj, event):
        if obj in (self.models, self.second_models, self.collection) and event.type() == QEvent.Wheel:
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

    def load_model(self, *, second=False):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open a trusted detector", self.chose_model_lineEdit.text(),
            "Flake Searcher models (*.flake.json *.h5);;Colour models (*.flake.json);;Neural networks (*.h5)")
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
            if second and path is None:
                self.pipeline.clear_second()
            else:
                self.pipeline.load_model_from_path(path, second=second)
            if not second:
                self.chose_model_lineEdit.setText(str(path))
                self.chose_model_lineEdit.setToolTip(str(path))
            self._last_pixmap = None
            self.graphicsView.setScene(None)
            if self.pipeline.second_path:
                message = "Find either target. Green = A, magenta = B, yellow = both."
            else:
                message = f"{display_name(self.pipeline.active_path)} ready. Test a known photo first."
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
        if active and example_method(active):
            from .example_photos import photo_root
            folder = photo_root().joinpath(*active.name.rsplit("-", 1)[0].split("-"))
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
            self._set_status(message if a or b else "Neither model found a match.", "connected")
            return

        regions = f"{stats['regions']} regions  |  " if 'regions' in stats else ""
        if stats.get("largest_bbox"):
            _, _, width, height = stats["largest_bbox"]
            regions += f"Largest (white box) ~{width} × {height} px  |  "
        info_text = (
            f"{regions}points: {stats['filtered']}  (raw: {stats['raw']})  |  "
            f"{stats['h']}x{stats['w']}px  |  "
            f"bg: {stats['bg']}  |  "
            f"{stats['elapsed']:.1f}s"
        )
        if not self.expert:
            if not stats['filtered']:
                info_text = "No matching regions found."
            elif 'regions' in stats:
                info_text = f"{stats['regions']} candidate regions in green. White marks the largest."
            else:
                info_text = "Matching points are marked in green."
        self._set_busy(False)
        self._set_status(info_text, "connected")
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
