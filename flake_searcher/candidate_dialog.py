"""Explicit crop review for the optional image classifier."""
import cv2
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QSizePolicy, QVBoxLayout

from . import candidate_cnn as cnn
from .library import library_root
from .review_dialog import button, run_job
from .training.review import read_record, save_review


class CandidateReview(QDialog):
    def __init__(self, review, detector, candidates):
        super().__init__(review)
        self.review = review
        self.detector = detector
        self.candidates = candidates
        self.cached = None
        self.setWindowTitle("Contours + CNN · Review candidates")
        self.resize(710, 580)
        root = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setObjectName("reviewTitle")
        root.addWidget(self.summary)
        self.hint = QLabel("Judge the object in the box. Each choice saves automatically. Skip uncertain examples."
                           if any(c.marked for c in candidates) else
                           "No contour covered a confirmed point. Check your points before training. "
                           "The CNN can only filter the proposed contours.")
        self.hint.setObjectName("guidance")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)
        self.photo = QLabel()
        self.photo.setAlignment(Qt.AlignCenter)
        self.photo.setStyleSheet("background: #16242d")
        self.photo.setMinimumSize(240, 170)
        self.photo.setScaledContents(False)
        self.photo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        root.addWidget(self.photo, 1)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setWordWrap(True)
        root.addWidget(self.caption)
        navigation = QHBoxLayout()
        root.addLayout(navigation)
        self.previous = button("Previous", lambda: self.show_item(self.index-1))
        navigation.addWidget(self.previous)
        self.keep = button("Keep flake", lambda: self.mark("keep"))
        self.keep.setObjectName("confirm")
        navigation.addWidget(self.keep)
        self.reject_btn = button("Reject", lambda: self.mark("reject"))
        navigation.addWidget(self.reject_btn)
        self.skip = button("Skip", lambda: self.mark("skip"))
        navigation.addWidget(self.skip)
        self.next = button("Next", lambda: self.show_item(self.index+1))
        navigation.addWidget(self.next)
        self.status = QLabel()
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        bottom = QHBoxLayout()
        root.addLayout(bottom)
        bottom.addWidget(button("Back to points", self.reject))
        bottom.addStretch()
        self.train_btn = button("Train and save CNN", self.train)
        self.train_btn.setObjectName("train")
        bottom.addWidget(self.train_btn)
        first = next((i for i, obj in enumerate(candidates) if cnn.decision(review.project, obj) is None), 0)
        self.show_item(first)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "pixmap"):
            self.scale_image()

    def scale_image(self):
        self.photo.setPixmap(self.pixmap.scaled(self.photo.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def show_item(self, index):
        item = self.candidates[index]
        row = self.review.rows[item.photo]
        if self.cached != item.photo:
            try:
                frame = read_record(self.review.project, row)
            except Exception as exc:
                if self.cached is None:
                    raise
                QMessageBox.warning(self, "Cannot read photo", str(exc))
                self.train_btn.setEnabled(False)
                return
            self.frame, self.cached = frame, item.photo
        self.index = index
        patch, (x,y,w,h) = cnn.context(self.frame, item.box)
        display = patch.copy()
        for colour, thickness in (((15,15,15), 3), ((255,255,255), 1)):
            cv2.rectangle(display, (x,y), (x+w-1,y+h-1), colour, thickness)
        self.pixmap = QPixmap.fromImage(QImage(display.data, display.shape[1], display.shape[0],
                                               display.strides[0], QImage.Format_BGR888))
        self.scale_image()
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(index+1 < len(self.candidates))
        self.refresh()

    def refresh(self):
        choices = [cnn.decision(self.review.project, c) for c in self.candidates]
        kept, rejected = choices.count("keep"), choices.count("reject")
        self.summary.setText(f"Candidate {self.index+1} of {len(choices)}    ·    Kept {kept}    ·    Rejected {rejected}")
        item = self.candidates[self.index]
        value = {None: "Unreviewed", "keep": "Kept", "reject": "Rejected", "skip": "Skipped"}[choices[self.index]]
        if item.marked:
            value += "   ·   Includes your point"
        self.caption.setText(f"{value}   ·   {self.review.rows[item.photo]['name']}   ·   {item.box[2]} × {item.box[3]} px")
        self.train_btn.setEnabled(bool(kept and rejected))
        self.status.setText("Use several examples of each class from different photos. Test the saved detector on unseen fields."
                            if kept and rejected else "Training needs both kept and rejected candidates. Only labelled crops are used.")

    def mark(self, value):
        item = self.candidates[self.index]
        review = self.review
        row = review.rows[item.photo]
        labels = dict(row.get("candidate_labels", {}))
        labels[item.key] = value
        rows = list(review.rows)
        rows[item.photo] = dict(row, candidate_labels=labels)
        try:
            save_review(review.path, dict(review.project, images=rows))
        except Exception as exc:
            QMessageBox.warning(self, "Could not save choice", str(exc))
            return
        review.rows[item.photo] = rows[item.photo]
        review.row = review.rows[review.index]
        review.use_button.hide()
        review.saved_model = None
        review.info.setText("Candidate choices saved. Train again to include your changes.")
        self.refresh()
        if self.index+1 < len(self.candidates):
            self.show_item(self.index+1)

    def train(self):
        d = self.review
        root = d.path.parent if d.expert else library_root()
        try:
            path = run_job(self, "Training the image classifier…", lambda progress:
                           cnn.train(d.project, self.detector, self.candidates, root/"models", progress))
        except InterruptedError:
            return
        except Exception as exc:
            QMessageBox.warning(self, "Could not train candidate model", str(exc))
            return
        d.saved(path)
        self.accept()


def start(review):
    try:
        mode = review.method.currentData()
        detector, items = run_job(review, "Finding candidate contours in the review…",
                                  lambda progress: cnn.propose(review.project, progress, mode))
        dialog = CandidateReview(review, detector, items)
        dialog.exec_()
        dialog.deleteLater()
    except InterruptedError:
        return
    except Exception as exc:
        QMessageBox.warning(review, "Could not review candidates", str(exc))
