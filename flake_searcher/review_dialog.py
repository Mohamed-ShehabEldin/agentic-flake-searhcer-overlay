"""Offline, per-photo review. Decisions save immediately, training is explicit."""

import json
from statistics import median
from pathlib import Path

from PyQt5.QtCore import QPointF, QRectF, Qt, QThread, pyqtSignal
from PyQt5.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QProgressDialog,
    QPushButton, QVBoxLayout, QWidget,
)

from .local_detector import LocalDetector, version_name
from .library import library_root, display_name
from .training.suggestions import examples, suggest_flake, suggest_background
from .training.regions import FORMAT
from .training.review import (
    COLOUR_METHODS, NoTrainingPhotos, PHOTO_EXTENSIONS, review_photos,
    positives, patches_overlap,
    check_destination, compare, fit, make_review, outline, read_record, point_features,
    sample, sample_area, save_model, save_review, short_name, suggest_pending, verify_samples,
)


class Job(QThread):
    progress = pyqtSignal(int, int)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.error = None

    def update(self, current, total):
        if self.isInterruptionRequested():
            raise InterruptedError()
        self.progress.emit(current, total)

    def run(self):
        try:
            self.result = self.fn(self.update)
        except Exception as exc:
            self.error = exc


def run_job(parent, title, fn):
    dialog = QProgressDialog(title, "Cancel", 0, 0, parent)
    dialog.setWindowTitle("Local flake review")
    dialog.setMinimumDuration(0)
    dialog.setAutoClose(False)
    job = Job(fn)

    def update(current, total):
        dialog.setMaximum(total)
        dialog.setValue(current)

    job.progress.connect(update)
    job.finished.connect(dialog.accept)
    dialog.canceled.connect(job.requestInterruption)
    job.start()
    dialog.exec_()
    if job.isRunning():
        job.requestInterruption()
    job.wait()
    if job.error:
        raise job.error
    return job.result


class ImageView(QWidget):
    selected = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(180, 160)
        self.setCursor(Qt.CrossCursor)
        self.image = None

    def display(self, image, rect, xy, points, labels):
        self.image, self.source = image, rect
        self.xy, self.points, self.labels = xy, points, labels
        self.update()

    def viewport(self):
        scale = min(self.width()/self.source.width(), self.height()/self.source.height())
        w, h = self.source.width()*scale, self.source.height()*scale
        return QRectF((self.width()-w)/2, (self.height()-h)/2, w, h)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#19272e"))
        if self.image is None:
            return
        frame = self.viewport()
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawImage(frame, self.image, self.source)
        scale = frame.width()/self.source.width()
        painter.setClipRect(frame)
        painter.translate(frame.topLeft() - self.source.topLeft()*scale)
        painter.scale(scale, scale)
        painter.setRenderHint(QPainter.Antialiasing)
        for point, colour in self.labels:
            painter.setPen(QPen(Qt.black, 4/scale))
            painter.drawEllipse(QPointF(*point), 7/scale, 7/scale)
            painter.setPen(QPen(QColor(colour), 2.5/scale))
            painter.drawEllipse(QPointF(*point), 7/scale, 7/scale)
        if self.xy is None:
            return
        for color, width in ((Qt.black, 3.5), (Qt.white, 1.6)):
            painter.setPen(QPen(color, width/scale))
            if self.points:
                painter.drawPolygon(QPolygonF([QPointF(*p) for p in self.points]))
            painter.drawEllipse(QPointF(*self.xy), 5/scale, 5/scale)

    def mousePressEvent(self, event):
        if self.image is None or event.button() != Qt.LeftButton:
            return
        frame = self.viewport()
        if frame.contains(event.localPos()):
            scale = self.source.width()/frame.width()
            point = self.source.topLeft() + (event.localPos()-frame.topLeft()) * scale
            # Select the existing mark when clicking its ring in either view.
            if self.labels:
                distance, nearest = min((((point.x()-x)**2 + (point.y()-y)**2), [x, y])
                                        for (x, y), _ in self.labels)
                if distance <= (7 * scale)**2:
                    self.selected.emit(nearest)
                    return
            self.selected.emit([min(self.image.width()-1, int(point.x())),
                                min(self.image.height()-1, int(point.y()))])


def button(text, fn):
    control = QPushButton(text)
    control.setAutoDefault(False)
    control.clicked.connect(fn)
    return control


def pick_files(parent, start=""):
    patterns = " ".join("*" + ext for ext in PHOTO_EXTENSIONS)
    names, _ = QFileDialog.getOpenFileNames(
        parent, "Select photos for one target and magnification", start, f"Photos ({patterns})")
    return [Path(name) for name in names]


def choose_photos(parent, select_files):
    if select_files:
        return pick_files(parent), True
    title = "Select a folder — only folders are shown here"
    source = QFileDialog.getExistingDirectory(parent, title)
    while source:
        try:
            return review_photos(source), False
        except NoTrainingPhotos as exc:
            box = QMessageBox(parent)
            box.setWindowTitle("Locate training photos")
            box.setIcon(QMessageBox.Warning)
            box.setTextFormat(Qt.PlainText)
            box.setText(str(exc))
            box.setInformativeText("You can select individual images instead. Only the selected photos will be used.")
            pick = box.addButton("Choose photos…", QMessageBox.AcceptRole)
            retry = box.addButton("Choose folder…", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Cancel)
            box.exec_()
            if box.clickedButton() is pick:
                return pick_files(parent, source), True
            elif box.clickedButton() is retry:
                source = QFileDialog.getExistingDirectory(parent, title, source)
            else:
                break
    return [], False


def choose_examples(parent):
    from .example_photos import MANIFEST, install
    from .library import target_name

    packs = json.loads(MANIFEST.read_text(encoding="utf-8"))["packs"]
    groups = {target_name(p["name"][7:-4]): p for p in packs}
    target, ok = QInputDialog.getItem(
        parent, "Example photos", "Choose one group. Missing photos download from GitHub.",
        sorted(groups), 0, False)
    if not ok:
        return [], ""
    pack = groups[target]
    root = run_job(parent, "Checking example photos…",
                   lambda progress: install(progress, only=pack["name"]))
    return [root / item["path"] for item in pack["files"]], target


def open_review(parent, create, name=None, *, select_files=False, use_examples=False):
    try:
        if create:
            default_target = ""
            if use_examples:
                files, default_target = choose_examples(parent)
                selected_only = True
            else:
                files, selected_only = choose_photos(parent, select_files)
            if not files:
                return
            source, count = files[0].parent, len(files)
            target, ok = QInputDialog.getText(
                parent, "Name your model",
                f"{count} photo{'s' if count != 1 else ''} in {source.name}\n"
                "Material, layers and objective (e.g. Few-layer graphene 5×)",
                text=default_target or getattr(parent, "requested_target", "") or source.name)
            if not ok:
                return
            folder = library_root()
            if parent.expert:
                folder = QFileDialog.getExistingDirectory(
                    parent, "Save reviews and models outside the photo folder", str(folder))
                if not folder:
                    return
            check_destination(folder, source)
            path = Path(folder) / f"{short_name(target)}-{version_name()}.review.json"
            project = run_job(parent, "Finding candidate flakes…",
                              lambda progress: make_review(source, target, progress=progress,
                                                           files=files, selected_only=selected_only))
            if parent.neural:
                project["format"] = FORMAT
            save_review(path, project)
        else:
            if not name:
                name, _ = QFileDialog.getOpenFileName(
                    parent, "Open saved review", str(library_root()), "Reviews (*.review.json)")
            if not name:
                return
            path = Path(name)
            project = json.loads(path.read_text(encoding="utf-8"))
            if project.get("format") not in ("flake-review-v1", FORMAT) or not project["images"]:
                raise ValueError("Expected a .review.json file")
            if project["format"] == FORMAT and not parent.neural:
                raise ValueError("This review contains neural regions. Select Neural network (.h5) in Train and reopen it.")
            copy_points = parent.neural and project["format"] != FORMAT
            if copy_points:
                path = path.with_name(f"{short_name(project['target'])}-regions-{version_name()}.review.json")
                project = dict(project, format=FORMAT)
            if not Path(project["source"]).is_dir():
                source = QFileDialog.getExistingDirectory(parent, "Locate the original photo folder")
                if not source:
                    return
                project = run_job(parent, "Verifying photos…",
                                  lambda progress: make_review(source, project["target"], project, progress))
                save_review(path, project)
            elif copy_points:
                save_review(path, project)
        review = ReviewDialog(path, project, parent, expert=parent.expert, neural=parent.neural)
        if not create and copy_points:
            review.info.setText("Saved a new neural review with your existing patches. Your point review is unchanged.")
        review.exec_()
        if review.agent is not None:
            from .training_guide import summary
            review.agent.training_summary = summary(review)
        review.deleteLater()
        return review.selected_model
    except InterruptedError:
        return
    except Exception as exc:
        QMessageBox.warning(parent, "Could not open review", str(exc))


class ReviewDialog(QDialog):
    def __init__(self, path, project, parent=None, expert=False, neural=False):
        super().__init__(parent)
        self.path, self.project = Path(path), project
        self.expert, self.neural = expert, neural
        self.cascade = bool(getattr(parent, "cascade", False)) and not neural
        self.editor = None
        self.saved_model = self.selected_model = None
        self.measurements = {}
        check_destination(self.path.parent, project["source"])
        self.setWindowTitle("Review · " + display_name(path))
        self.resize(1040, 690)
        self.setStyleSheet("""
            QDialog { background: #f4f7f9; }
            QLabel, QCheckBox { color: #243947; }
            QLabel#guidance { background: #e0eff7; color: #104b68; padding: 9px; border-radius: 5px; }
            QLabel#reviewTitle { font-size: 18px; font-weight: 600; }
            QPushButton { color: #243947; background: white; border: 1px solid #baccd6;
                          border-radius: 5px; padding: 7px 11px; }
            QPushButton:hover { background: #e6f1f6; }
            QPushButton:disabled { color: #728390; background: #e5ebef; border-color: #d7e1e7; }
            QPushButton#confirm:enabled { background: #076957; color: white; border-color: #076957; }
            QPushButton#train:enabled { background: #135d84; color: white; border-color: #135d84; }
            QComboBox { background: white; color: #243947; padding: 5px; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)
        title = QHBoxLayout()
        root.addLayout(title)
        heading = QLabel("Neural network · .h5" if neural else "Colour model · .flake.json")
        if self.cascade:
            heading.setText("Flinder-style · 1. Mark flake colours")
        heading.setObjectName("reviewTitle")
        title.addWidget(heading)
        self.agent = getattr(parent.window(), "agent", None) if parent else None
        if self.agent is not None:
            from .training_guide import coach
            title.addWidget(button("Training help", lambda: coach(self, self.agent)))
        title.addStretch()
        self.adapt = QCheckBox("Adapt suggestions")
        self.adapt.setToolTip("Use confirmed colours relative to the substrate in this review only.")
        self.adapt.setChecked(True)
        self.adapt.toggled.connect(self.refresh_suggestion)
        title.addWidget(self.adapt)
        nav = QHBoxLayout()
        root.addLayout(nav)
        self.files = QComboBox()
        self.files.activated.connect(self.go)
        nav.addWidget(button("Previous", lambda: self.go(self.index-1)))
        nav.addWidget(self.files, 1)
        nav.addWidget(button("Next", lambda: self.go(self.index+1)))
        self.counter = QLabel()
        nav.addWidget(self.counter)
        if expert and not project.get("selected_only"):
            nav.addWidget(button("Refresh folder", self.refresh_folder))
        self.note = QLabel()
        self.note.setObjectName("guidance")
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        if neural and project["format"] == FORMAT:
            from .region_editor import RegionEditor
            self.editor = RegionEditor(self)
            root.addWidget(self.editor, 1)
        else:
            self.build_points(root)
        self.build_footer(root, parent)
        self.index = 0
        self.load_first()

    def build_points(self, root):
        neural, expert = self.neural, self.expert
        views = QHBoxLayout()
        root.addLayout(views, 1)
        self.field, self.detail = ImageView(), ImageView()
        for view in (self.field, self.detail):
            views.addWidget(view)
            view.selected.connect(self.select)
        options = QHBoxLayout()
        root.addLayout(options)
        self.marks = QCheckBox("Show markers and outline" if neural else "Show points and preview outline")
        self.marks.setToolTip("White is the selected point. Green marks saved flakes and gold marks non-targets.")
        self.marks.setChecked(True)
        self.marks.toggled.connect(self.render)
        options.addWidget(self.marks)
        if neural:
            self.here = QLabel()
            options.addWidget(self.here)
            self.remove_button = button("Remove mark", self.remove_mark)
            self.remove_button.setToolTip("Click a saved green or gold ring first.")
            options.addWidget(self.remove_button)
        self.colors = QLabel()
        self.colors.setVisible(expert or not neural)
        self.colors.setWordWrap(True)
        options.addStretch()
        options.addWidget(self.colors)
        actions = QHBoxLayout()
        root.addLayout(actions)
        self.yes = button("Confirm flake", self.confirm)
        self.yes.setObjectName("confirm")
        actions.addWidget(self.yes)
        self.add_more = button("+ Add another", self.add_another)
        self.add_more.setToolTip("Save this point and stay on the same photo to mark another.")
        actions.addWidget(self.add_more)
        if expert or neural:
            self.reject_button = button("Mark non-target", self.mark_other)
            self.reject_button.setVisible(not self.cascade)
            actions.addWidget(self.reject_button)
        self.skip = button("Skip photo", self.skip_step)
        actions.addWidget(self.skip)
        if neural:
            options.addWidget(button("Clear photo labels", self.clear_labels))
        else:
            actions.addWidget(button("Clear photo labels", self.clear_labels))
        actions.addStretch()
        self.status = QLabel()
        actions.addWidget(self.status)

    def build_footer(self, root, parent):
        neural, expert = self.neural, self.expert
        tools = QHBoxLayout()
        root.addLayout(tools)
        self.method = QComboBox()
        self.method.setAccessibleName("Colour detector method")
        for mode, label in COLOUR_METHODS.items():
            if not self.cascade or mode in ("auto", "contour"):
                self.method.addItem(label, mode)
        self.method.setCurrentIndex(self.method.findData("auto"))
        self.method.setToolTip("Contours check colour relative to the substrate, then area and aspect ratio.")
        if self.cascade:
            tools.addWidget(self.method)
        elif not neural:
            if hasattr(parent, "colour_method"):
                self.method.setCurrentIndex(parent.colour_method.currentIndex())
                self.method.currentIndexChanged.connect(parent.colour_method.setCurrentIndex)
            tools.addWidget(self.method)
            tools.addWidget(button("Compare methods", self.compare_methods))
        if not neural:
            self.method.currentIndexChanged.connect(self.refresh_suggestion)
        if expert:
            tools.addWidget(button("Suggest for pending…", self.suggest))
        self.train_button = button("Train new version…" if expert else "Train and save", self.train)
        if neural:
            self.train_button.setText("Train and save .h5")
        elif self.cascade:
            self.train_button.setText("2. Review candidates…")
        self.train_button.setObjectName("train")
        tools.addWidget(self.train_button)
        self.use_button = button("Use in Find", self.use_saved)
        self.use_button.hide()
        tools.addWidget(self.use_button)
        tools.addStretch()
        tools.addWidget(button("Close", self.accept))
        self.info = QLabel("Only marked patches train the network. Click a green or gold ring to change or remove it."
                           if neural else "Confirm at least one flake to train. Each run saves a new model.")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.PlainText)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if self.editor is not None:
            self.info.setText("Edits save automatically. Use Undo before leaving this photo.")
        elif self.cascade:
            self.info.setText("Confirm good flake colours, then review matching contours from all photos in this review.")
        root.addWidget(self.info)

    def load_first(self):
        self.rows = self.project["images"]
        self.files.clear()
        self.files.addItems([r["name"] for r in self.rows])
        self.load(next((i for i, r in enumerate(self.rows) if self.needs_review(r)), 0))

    def needs_review(self, row):
        if self.editor is not None:
            return row["decision"] == "pending" and "regions" not in row
        return row["decision"] == "pending" or (
            self.neural and row["decision"] == "yes" and not row["rejected"]
            and not row.get("background_skipped"))

    def use_saved(self):
        self.selected_model = self.saved_model
        self.accept()

    def load(self, index):
        index %= len(self.rows)
        record = self.rows[index]
        bgr = read_record(self.project, record)
        if self.editor is not None:
            self.editor.load(index, record, bgr)
            return
        self.index, self.row, self.bgr = index, record, bgr
        self.files.setCurrentIndex(index)
        h, w = bgr.shape[:2]
        self.image = QImage(bgr.data, w, h, bgr.strides[0], QImage.Format_BGR888)
        self.adding = False
        self.manual = False
        self.background = self.neural and record["decision"] == "yes" and self.needs_review(record)
        self.refresh_suggestion()

    def refresh_suggestion(self):
        if self.editor is not None:
            self.editor.show_suggestion()
            return
        if not self.manual:
            self.xy = self.row["xy"]
            self.suggested = False
            if self.background:
                self.xy = suggest_background(self.bgr, self.row)
            elif self.adapt.isChecked() and self.row["decision"] == "pending":
                point = suggest_flake(self.project, self.row, self.bgr,
                                      auto_cache=self.measurements if self.automatic else None)
                if point is not None:
                    self.xy = point
                    self.suggested = True
        self.render()

    def go(self, index):
        try:
            self.load(index)
        except Exception as exc:
            self.files.setCurrentIndex(self.index)
            QMessageBox.warning(self, "Cannot display this photo", str(exc))

    def select(self, xy):
        self.xy = xy
        self.manual = True
        self.render()

    @property
    def automatic(self):
        return not self.neural and self.method.currentData() == "auto"

    def render(self):
        h, w = self.bgr.shape[:2]
        xy = self.xy if self.marks.isChecked() else None
        preview_bg = self.row["bg"]
        if self.automatic and self.xy:
            samples = self.measurements.setdefault(self.row["sha256"], {})
            if tuple(self.xy) not in samples:
                samples.update(point_features(self.bgr, [self.xy]))
            values = samples[tuple(self.xy)]
            local = values["local-contour"]
            preview_bg = [v-d for v,d in zip(sample(self.bgr, self.xy), local)]
        points = outline(self.bgr, xy, preview_bg) if xy and not self.background else []
        saved = []
        if self.marks.isChecked():
            saved.extend((p["xy"], "#3bffc0") for p in positives(self.row))
            saved.extend((p["xy"], "#ffbc40") for p in self.row["rejected"] if "xy" in p)
        self.field.display(self.image, QRectF(0, 0, w, h), xy, points, saved)
        size = max(1, min(w, h)//5)
        x, y = self.xy or self.row["xy"]
        detail = QRectF(max(0, min(w-size, x-size//2)), max(0, min(h-size, y-size//2)), size, size)
        self.detail.display(self.image, detail, xy, points, saved)
        rgb = sample(self.bgr, self.xy) if self.xy else "—"
        self.colors.setText(f"Patch RGB {rgb}    Border RGB {self.row['bg']}")
        if self.automatic:
            self.colors.setText(f"Local ΔRGB {local}   ·   Field median ΔRGB {values['median-contour']}"
                                if self.xy else "Auto measures contrast at each saved point")
            self.colors.setToolTip("Preview only. Training chooses one reference using all confirmed flakes.")
        elif not self.neural:
            if self.xy:
                ph, pw = sample_area(self.bgr, self.xy).shape[:2]
                self.colors.setText(f"At dot · {pw} × {ph} median RGB {rgb}")
            else:
                self.colors.setText("One median colour per saved point")
            self.colors.setToolTip(f"Border RGB {self.row['bg']}. The outline is a visual guide only.")
        yes = sum(len(positives(r)) for r in self.rows)
        negatives = sum(len(r["rejected"]) for r in self.rows)
        count = sum(bool(positives(r)) for r in self.rows) if self.automatic else len(examples(self.project))
        state = self.row["decision"]
        labels = {"yes": "Confirmed", "no": "Non-target saved", "unsure": "Skipped",
                  "pending": "Awaiting review"}
        changed = self.manual and self.xy != self.row["xy"]
        saved_point = any(p["xy"] == self.xy for p in positives(self.row))
        gold = any(p.get("xy") == self.xy for p in self.row["rejected"]) if self.xy else False
        conflict = self.neural and self.xy and any(patches_overlap(p["xy"], self.xy)
                                                   for p in positives(self.row))
        near_gold = self.neural and self.xy and any(
            p["xy"] != self.xy and patches_overlap(p["xy"], self.xy) for p in self.row["rejected"])
        can_reject = bool(self.xy) and not (saved_point or gold or conflict)
        can_confirm = bool(self.xy) and not (saved_point and self.adding or near_gold
                                             or self.neural and gold and not self.manual)
        self.yes.setText("Confirm non-target" if self.background else
                         "Change to flake" if self.neural and gold else "Confirm flake")
        self.yes.setEnabled(can_reject if self.background else can_confirm)
        self.add_more.setText("+ Add non-target" if self.background else "+ Add another")
        self.add_more.setEnabled(self.yes.isEnabled() and not (self.neural and gold))
        self.skip.setText("Skip background" if self.background else "Skip photo")
        if self.adding:
            self.skip.setText("Cancel addition" if self.xy else "Done adding")
        if self.expert or self.neural:
            self.reject_button.setText(("Change to flake" if gold else "Add flake instead")
                                       if self.background else "Mark non-target")
            self.reject_button.setEnabled(
                bool(self.xy and self.manual and not saved_point and not near_gold)
                if self.background else can_reject)
        if self.neural:
            self.remove_button.setEnabled(self.manual and (saved_point or gold))
            self.here.setText(f"This photo · Flakes {len(positives(self.row))} · Non-targets {len(self.row['rejected'])}")
        if self.background:
            hint = "Select bare substrate or a distractor. + Add non-target saves it and stays here. Confirm non-target finishes this photo."
            if not self.xy:
                hint = "Click another background or distractor. Only confirmed patches count as non-targets."
            if self.row["rejected"]:
                self.skip.setText("Done with photo")
            status = "Flake saved"
        else:
            prefix = "Step 1 of 2 · " if self.neural else ""
            hint = prefix + "Click the flake, then confirm it. For multiple flakes, use + Add another after each except the last."
            status = "Confirm this change" if changed else labels[state]
            if state == "yes" and not changed and self.neural:
                hint = "Green marks the confirmed flake. Gold marks non-targets. Click to select another point."
            if state == "pending" and self.adapt.isChecked() and not self.manual:
                if count < 2:
                    status = f"{count} / 2 examples to adapt"
                elif self.suggested:
                    status = f"Suggested from {count} photos"
                else:
                    status = "No close match"
                    hint = prefix + "Check the original suggestion. Click the intended flake or skip this photo."
        if self.neural and state == "yes" and not self.background and not negatives:
            hint = "Select a background patch and choose Mark non-target to provide a contrasting example."
        if self.adding:
            hint = "Click another flake. Confirm to finish, or use + Add another to keep marking this photo."
            status = f"{len(positives(self.row))} saved here"
        if self.neural and self.manual and self.xy:
            if gold:
                hint = "Gold marks a saved non-target. Change it to a flake or remove it."
            elif saved_point:
                hint = "Green marks a saved flake. Use Remove mark to undo this label."
            elif conflict or near_gold:
                hint = "Keep green and gold patches separate. Choose a point farther from the other label."
        if not self.neural:
            hint += " Training samples the dot’s neighbourhood. The outline is a preview."
        self.note.setText(hint)
        self.status.setText(status)
        ready = yes > 0 and (not self.neural or negatives > 0)
        self.train_button.setEnabled(ready and not changed and not self.background)
        self.counter.setText(f"{self.index+1} / {len(self.rows)}  ·  Confirmed {yes}"
                             + (f"  ·  Non-targets {negatives}" if self.neural else ""))

    def advance(self):
        for offset in range(1, len(self.rows)):
            index = (self.index + offset) % len(self.rows)
            if self.needs_review(self.rows[index]):
                self.go(index)
                return
        if self.cascade and self.train_button.isEnabled():
            self.info.setText("Choose Review candidates to label the matching images and train your CNN.")
        elif self.train_button.isEnabled():
            self.info.setText("Review complete. Train and save when ready, then test a separate photo in Find.")
        elif self.neural:
            self.info.setText("Training needs both a confirmed flake and a confirmed non-target patch.")

    def add_another(self):
        background = self.background
        if not self.decide("no" if background else "yes", stay=True):
            return
        self.background = background
        self.adding = not background
        self.manual = True
        self.xy = None
        self.render()

    def mark_other(self):
        self.decide("yes" if self.background else "no", stay=True)

    def confirm(self):
        if not self.background:
            correcting = self.neural and any(p["xy"] == self.xy for p in self.row["rejected"])
            self.decide("yes", stay=correcting)
            return
        if self.decide("no", stay=True):
            self.advance()

    def skip_step(self):
        if self.adding or (not self.background and positives(self.row)):
            self.load(self.index)
            if not self.background:
                self.advance()
            return
        if not self.background:
            self.decide("unsure")
        elif self.row["rejected"]:
            self.load(self.index)
            self.advance()
        elif self.commit(dict(self.row, background_skipped=True)):
            self.advance()

    def commit(self, new):
        self.last_comparison = None
        records = self.rows.copy()
        records[self.index] = new
        try:
            save_review(self.path, dict(self.project, images=records))
        except Exception as exc:
            QMessageBox.warning(self, "Could not save decision", str(exc))
            return False
        self.rows[self.index] = self.row = new
        if self.saved_model is not None:
            self.saved_model = None
            self.use_button.hide()
            self.info.setText("Review updated. Train again to include these changes in a new model.")
        self.adding = False
        self.manual = False
        self.background = self.neural and new["decision"] == "yes" and self.needs_review(new)
        self.refresh_suggestion()
        return True

    def clear_labels(self):
        cleared = dict(self.row, decision="pending", additional=[], rejected=[], background_skipped=False)
        cleared.pop("candidate_labels", None)
        self.commit(cleared)

    def remove_mark(self):
        if not self.manual or not self.xy:
            return
        keep = [p for p in positives(self.row) if p["xy"] != self.xy]
        rejected = [p for p in self.row["rejected"] if p["xy"] != self.xy]
        new = dict(self.row, rejected=rejected, additional=keep[1:])
        if keep:
            new.update(xy=keep[0]["xy"], rgb=keep[0]["rgb"])
        else:
            new.update(decision="no" if rejected else "pending", background_skipped=False)
        self.commit(new)

    def decide(self, decision, stay=False):
        if self.xy is None:
            return False
        saved = positives(self.row)
        duplicate = any(p["xy"] == self.xy for p in saved)
        if self.neural:
            if decision == "no" and (any(patches_overlap(p["xy"], self.xy) for p in saved)
                                     or any(p["xy"] == self.xy for p in self.row["rejected"])):
                return False
            if decision == "yes" and any(p["xy"] != self.xy and patches_overlap(p["xy"], self.xy)
                                         for p in self.row["rejected"]):
                return False
        if duplicate and decision == "no":
            return False
        rgb = sample(self.bgr, self.xy)
        rejected = [p for p in self.row["rejected"] if p["xy"] != self.xy]
        if decision == "no":
            rejected.append(dict(xy=self.xy, rgb=rgb))
        new = dict(self.row, decision=decision, xy=self.xy, rgb=rgb, rejected=rejected)
        if decision == "no" and self.row["decision"] == "yes" and self.xy != self.row["xy"]:
            new = dict(self.row, rejected=rejected)
            self.xy = self.row["xy"]
        if decision == "yes":
            if saved:
                extra = list(self.row.get("additional", []))
                if not duplicate:
                    extra.append(dict(xy=self.xy, rgb=rgb))
                new = dict(self.row, additional=extra, rejected=rejected)
            new.pop("background_skipped", None)
        if not self.commit(new):
            return False
        if not stay and decision != "no" and not self.background:
            self.advance()
        return True

    def refresh_folder(self):
        self.last_comparison = None
        try:
            current = self.project
            updated = run_job(self, "Checking original photos and proposing new ones…",
                              lambda progress: make_review(current["source"], current["target"],
                                                           current, progress))
            save_review(self.path, updated)
            self.project = updated
            self.load_first()
        except InterruptedError:
            pass
        except Exception as exc:
            QMessageBox.warning(self, "Could not refresh", str(exc))

    def suggest(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Suggest only for pending photos", str(self.path.parent), "Local model (*.flake.json)")
        if not name:
            return
        try:
            model = LocalDetector.load(name)
            updated, count = run_job(self, "Looking for matching regions…",
                                     lambda progress: suggest_pending(self.project, model, progress))
            save_review(self.path, updated)
            self.project = updated
            self.adapt.setChecked(False)
            self.load_first()
            self.info.setText(f"{count} pending suggestions updated using {Path(name).name}. "
                              "Photos without a match kept their previous suggestion.")
        except InterruptedError:
            pass
        except Exception as exc:
            QMessageBox.warning(self, "Could not suggest candidates", str(exc))

    def compare_methods(self):
        try:
            results = run_job(self, "Leaving one confirmed image out per test…",
                              lambda progress: compare(self.project, progress))
            lines = []
            self.last_comparison = {}
            for mode in COLOUR_METHODS:
                hits = sum(row[mode]["hits"] for row in results)
                total = sum(row[mode]["targets"] for row in results)
                regions = sum(row[mode]["regions"] for row in results)
                self.last_comparison[mode] = dict(hits=hits, targets=total, regions=regions)
                ms = median(row[mode]["region_ms"] for row in results)
                label = COLOUR_METHODS[mode]
                lines.append(f"{label}  ·  {hits}/{total} points  ·  {regions} regions  ·  {ms:.1f} ms")
            self.info.setText("\n".join(lines) + "\nOne photo held out at a time. Median detection per photo "
                              "at 5 px spacing, excluding display. Extra regions need review.")
        except InterruptedError:
            pass
        except Exception as exc:
            QMessageBox.warning(self, "Could not compare models", str(exc))

    def train(self):
        if self.cascade:
            from .candidate_dialog import start
            start(self)
            return
        if self.neural:
            from .training.review_network import train_review

            root = self.path.parent if self.expert else library_root()
            try:
                path = run_job(self, "Reading labelled pixels and training the network…",
                               lambda progress: train_review(self.project, root / "models", progress))
                self.saved(path)
            except InterruptedError:
                pass
            except Exception as exc:
                QMessageBox.warning(self, "Could not train network", str(exc))
            return
        choice = self.method.currentData()
        if not self.expert:
            self.train_version(choice, 0, 0, 0)
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("New local model version")
        form = QFormLayout(dialog)
        form.addRow("Target", QLabel(self.project["target"]))
        form.addRow("Method", QLabel(self.method.currentText()))
        note = QLabel("Optional size filter on region bounding boxes. Leave at zero to disable. "
                      "Use calibration for the actual image or capture resolution.")
        note.setWordWrap(True)
        form.addRow(note)
        sizes = []
        for name in ("Calibration (µm/px)", "Minimum width (µm)", "Minimum height (µm)"):
            spin = QDoubleSpinBox()
            spin.setDecimals(5)
            spin.setRange(0, 1e6)
            form.addRow(name, spin)
            sizes.append(spin)
        if choice in ("contour", "auto"):
            for label, default, maximum in (("Minimum area (px²)", 1000, 1e9),
                                            ("Maximum aspect ratio", 10, 1000)):
                field = QDoubleSpinBox()
                field.setRange(1, maximum)
                field.setValue(default)
                form.addRow(label, field)
                sizes.append(field)
        form.addRow(button("Cancel", dialog.reject), button("Train and save", dialog.accept))
        if dialog.exec_() != QDialog.Accepted:
            dialog.deleteLater()
            return
        self.train_version(choice, *(s.value() for s in sizes))
        dialog.deleteLater()

    def train_version(self, mode, calibration, width, height, *shape):
        try:
            def train(progress):
                if mode != "auto":
                    verify_samples(self.project, progress)
                return fit(self.project, mode, calibration, width, height, *shape, progress=progress)
            model = run_job(self, "Checking photos and measuring flake colours…", train)
            root = self.path.parent if self.expert else library_root()
            path = save_model(root / "models", self.project, model)
            self.saved(path)
        except InterruptedError:
            return
        except Exception as exc:
            QMessageBox.warning(self, "Could not train model", str(exc))

    def saved(self, path):
        self.saved_model = path
        self.use_button.show()
        self.info.setText(f"Saved {display_name(path)}. Your active model is unchanged.\n{path}")
