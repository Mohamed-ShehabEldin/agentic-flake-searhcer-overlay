from PyQt5.QtWidgets import QWidget, QFileDialog, QComboBox, QLabel
from PyQt5.QtCore import QEvent, QThread, Qt, pyqtSignal
from PyQt5 import uic
import shutil

from .pipeline import AutoScanPipeline
from .training.review import COLOUR_METHODS
from .library import catalog, review_files, library_root
from .paths import DEFAULT_SAM2_CHECKPOINT, ui_path
from .ui_feedback import report, set_status

DEFAULT_HIERA = str(DEFAULT_SAM2_CHECKPOINT)


class PipelineWorker(QThread):
    done = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.fn()
            self.done.emit("done")
        except Exception as e:
            self.done.emit(f"error: {e}")


class TrainingAiTab(QWidget):
    use_model = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        uic.loadUi(str(ui_path("train_ai_tab.ui")), self)

        self.pipeline = None
        self.worker = None

        # set default hiera path
        self.hierapath_lineEdit.setText(DEFAULT_HIERA)

        # tooltips
        self.savepath_lineEdit.setToolTip("Directory for datapoints/ and versioned models/.")
        self.hierapath_lineEdit.setToolTip("Path to the SAM2 checkpoint file (sam2.1_hiera_small.pt).\nUsed by 'collect invalid' to segment flakes.")
        self.max_display_width_spin.setToolTip("Downscale images wider than this for display during invalid data collection.\nDoes not affect the saved data quality.")
        self.grid_sample_size_spin.setToolTip("Number of sample points along each axis when building the invalid datapoints grid.\nHigher = more datapoints, slower collection.")
        self.epochs_spin.setToolTip("Maximum number of training epochs.\nEarly stopping will halt training sooner if the model stops improving.")
        self.batch_size_spin.setToolTip("Number of samples processed per gradient update.\nSmaller = slower but sometimes better generalisation. Default: 32.")
        self.test_size_spin.setToolTip("Fraction of data held out for final accuracy evaluation (e.g. 0.2 = 20%).\nNot used during training.")
        self.patience_spin.setToolTip("How many epochs to wait without improvement in val_loss before stopping early.\nPrevents overfitting.")

        self.savepath_btn.clicked.connect(self.pick_save_path)
        self.hierapath_btn.clicked.connect(self.pick_hiera_path)
        self.collect_valid_btn.clicked.connect(self.collect_valid)
        self.collect_invalid_btn.clicked.connect(self.collect_invalid)
        self.train_btn.clicked.connect(self.label_and_train)
        self.save_model_btn.clicked.connect(self.save_model)
        self.new_review_btn.clicked.connect(lambda: self.review(True, select_files=True))
        self.review_folder_btn.clicked.connect(lambda: self.review(True))
        self.examples_btn.clicked.connect(lambda: self.review(True, examples=True))
        self.open_review_btn.clicked.connect(lambda: self.review(False))
        self.reviews.installEventFilter(self)
        self.colour_label = QLabel("Colour method")
        self.colour_method = QComboBox()
        for mode, label in COLOUR_METHODS.items():
            self.colour_method.addItem(label, mode)
        self.colour_method.setCurrentIndex(self.colour_method.findData("auto"))
        self.colour_method.setAccessibleName("Colour method")
        self.training_content_layout.insertWidget(2, self.colour_label)
        self.training_content_layout.insertWidget(3, self.colour_method)
        self.colour_method.installEventFilter(self)
        self.colour_method.currentIndexChanged.connect(self.update_method)
        self.adapt_note.setText("Suggestions adapt after two confirmed photos. You approve each point.")
        self.training_method.installEventFilter(self)
        self.training_method.currentIndexChanged.connect(self.update_method)
        self.reviews.activated.connect(self.resume)
        self.refresh_reviews()
        self.set_expert(False)

    def set_expert(self, enabled):
        self.expert = enabled
        if enabled and self.training_method.count() == 3:
            self.training_method.addItem("Manual samples + SAM2 (.h5)")
        elif not enabled and self.training_method.count() == 4:
            if self.training_method.currentIndex() == 3:
                self.training_method.setCurrentIndex(1)
            self.training_method.removeItem(3)
        self.update_method()

    def update_method(self):
        self.neural = self.training_method.currentIndex() == 1
        self.cascade = self.training_method.currentIndex() == 2
        manual = self.expert and self.training_method.currentIndex() == 3
        self.colour_label.setVisible(self.training_method.currentIndex() == 0)
        self.colour_method.setVisible(self.training_method.currentIndex() == 0)
        self.review_group.setVisible(not manual)
        self.continue_group.setVisible(not manual)
        self.adapt_note.setText("Use Exclude for uncertain areas. The coloured overlay shows your labels."
                                if self.neural else "Suggestions adapt after two confirmed photos. You approve each point.")
        self.review_note.setText(
            "Auto estimates the substrate from your photos. Mark flakes, then keep or reject candidate images."
            if self.cascade else
            "Click good flakes and non-targets in any order. Good flakes are protected from background selection."
            if self.neural else
            ("Use absolute RGB with consistent lighting.",
             "Try when brightness varies. Use photos with bare substrate around the edges.",
             "Use border contrast, then filter regions by area and shape.",
             "Mark flakes at one magnification. Auto tries nearby substrate first, then the whole field for large flakes. No blank photo needed."
             )[self.colour_method.currentIndex()])
        for control in (self.workspace_group, self.samples_group, self.data_settings_group,
                        self.training_settings_group, self.train_btn, self.save_model_btn):
            control.setVisible(manual)
        self.training_scroll_area.verticalScrollBar().setValue(0)
        if manual:
            self._set_status("Choose a workspace. Training saves a new .h5 file in its models folder.")
        elif self.expert:
            self._set_status("New models save in the models folder beside your review.")
        else:
            self._set_status("Models save in Agentic Flake Searcher → models in your home folder.")
        self.training_status.setToolTip("" if self.expert else str(library_root() / "models"))

    def eventFilter(self, obj, event):
        if obj in (self.reviews, self.training_method, self.colour_method) and event.type() == QEvent.Wheel:
            event.ignore()
            return True
        return super().eventFilter(obj, event)

    def refresh_reviews(self):
        self.reviews.clear()
        self.reviews.addItem("Choose a saved review…")
        self.reviews.model().item(0).setEnabled(False)
        for name, path in catalog(review_files()):
            self.reviews.addItem(name, str(path))
            self.reviews.setItemData(self.reviews.count()-1, str(path), Qt.ToolTipRole)
        self.reviews.setVisible(self.reviews.count() > 1)

    def resume(self, index):
        path = self.reviews.itemData(index)
        self.reviews.setCurrentIndex(0)
        if path:
            self.review(False, path)

    def review(self, create, path=None, *, select_files=False, examples=False):
        from .review_dialog import open_review

        auto = getattr(self.window(), "autoscan_tab", None)
        if auto is not None and auto.worker is not None:
            self._set_status("Wait for Auto Scan to finish before opening a review.", "warning")
            return
        selected = open_review(self, create, path, select_files=select_files, use_examples=examples)
        self.refresh_reviews()
        if selected:
            self.use_model.emit(str(selected))

    def _set_status(self, text, state="neutral"):
        set_status(self.training_status, text, state)

    def _set_training_busy(self, busy):
        for widget in (self.training_method, self.train_btn, self.save_model_btn, self.workspace_group,
                       self.samples_group, self.review_group, self.continue_group):
            widget.setEnabled(not busy)

    def pick_save_path(self):
        folder = QFileDialog.getExistingDirectory(self, "Select save directory")
        if folder:
            self.savepath_lineEdit.setText(folder)
            self.pipeline = AutoScanPipeline(save_dir=folder)
            self._set_status(f"Workspace ready: {folder}", "connected")
            report(f"[TrainTab] Save dir → {folder}")

    def pick_hiera_path(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select SAM2 checkpoint", "", "Model (*.pt)")
        if path:
            self.hierapath_lineEdit.setText(path)
            self._set_status("SAM2 checkpoint selected.", "connected")

    def get_pipeline(self):
        if self.pipeline is None:
            save_dir = self.savepath_lineEdit.text().strip()
            if not save_dir:
                self._set_status("Choose a training workspace first.", "warning")
                report("[TrainTab] Please select a save path first.")
                return None
            self.pipeline = AutoScanPipeline(save_dir=save_dir)
        return self.pipeline

    def get_hiera_path(self):
        return self.hierapath_lineEdit.text().strip() or DEFAULT_HIERA

    def run_in_thread(self, fn):
        if self.worker is not None and self.worker.isRunning():
            self._set_status("Training is already running.", "warning")
            return
        self.worker = PipelineWorker(fn)
        self.worker.done.connect(self._on_worker_done)
        self._set_training_busy(True)
        self._set_status("Labelling data and training model…", "busy")
        self.worker.start()

    def _on_worker_done(self, message):
        self._set_training_busy(False)
        if message.startswith("error:"):
            self._set_status(f"Training failed — {message[6:].strip()}", "error")
        else:
            name = self.pipeline.model_path.name if self.pipeline else ""
            self._set_status(f"Training complete. Open models/{name} in Find.", "connected")
        report(f"[TrainTab] {message}")

    def collect_valid(self):
        pipeline = self.get_pipeline()
        if not pipeline:
            return
        folder = QFileDialog.getExistingDirectory(self, "Select folder with VALID flake images")
        if folder:
            self._set_status("Collecting valid samples…", "busy")
            try:
                pipeline.collect_valid(folder)  # must run on main thread (OpenCV GUI)
            except Exception as error:
                self._set_status(f"Valid-sample collection failed — {error}", "error")
                return
            self._set_status("Valid samples collected.", "connected")

    def collect_invalid(self):
        pipeline = self.get_pipeline()
        if not pipeline:
            return
        folder = QFileDialog.getExistingDirectory(self, "Select photos to sample outside the SAM2 mask")
        if folder:
            self._set_status("Collecting invalid samples with SAM2…", "busy")
            try:
                pipeline.collect_invalid(
                    folder,
                    checkpoint=self.get_hiera_path(),
                    max_display_width=self.max_display_width_spin.value(),
                    grid_sample_size=self.grid_sample_size_spin.value(),
                )  # main thread
            except Exception as error:
                self._set_status(f"Invalid-sample collection failed — {error}", "error")
                return
            self._set_status("Invalid samples collected.", "connected")

    def label_and_train(self):
        pipeline = self.get_pipeline()
        if pipeline:
            epochs     = self.epochs_spin.value()
            batch_size = self.batch_size_spin.value()
            test_size  = self.test_size_spin.value()
            patience   = self.patience_spin.value()
            def _run():
                pipeline.label()
                pipeline.train(epochs=epochs, batch_size=batch_size, test_size=test_size, patience=patience)
            self.run_in_thread(_run)

    def save_model(self):
        pipeline = self.get_pipeline()
        if not pipeline:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save model", "", "Model (*.h5)")
        if path:
            try:
                with pipeline.model_path.open("rb") as source, open(path, "xb") as destination:
                    shutil.copyfileobj(source, destination)
            except Exception as error:
                self._set_status(f"Could not save model — {error}", "error")
                return
            self._set_status(f"Model saved: {path}", "connected")
            report(f"[TrainTab] Model saved → {path}")
