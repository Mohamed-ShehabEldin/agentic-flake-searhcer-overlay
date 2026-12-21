"""Pick a chip reference in a local capture and approve finite bounds."""
import cv2
import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout)
from .chip_scan import ChipPlan


def spin(low, high, value):
    field = QSpinBox()
    field.setRange(low, high)
    field.setValue(value)
    return field


def row(*widgets):
    box = QHBoxLayout()
    for widget in widgets:
        box.addWidget(widget)
    return box


class ChipDialog(QDialog):
    def __init__(self, parent, frame, folder="", mode="edge", single=False):
        super().__init__(parent)
        self.setWindowTitle("Find boundary" if single else "Smart scan")
        self.frame = frame
        self.reference = None
        self.folder = folder
        self.plan = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Click bare chip in this view. Green shading shows the chip."))
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setCursor(Qt.CrossCursor)
        self.image.mousePressEvent = self.pick
        layout.addWidget(self.image, 0, Qt.AlignHCenter)
        form = QFormLayout()
        layout.addLayout(form)
        self.mode = QComboBox()
        self.mode.addItems(["Turn at chip edge", "Wait for full base frame"])
        self.mode.setCurrentIndex(int(mode == "base"))
        self.gap = spin(1, 5, 1)
        self.gap.setSuffix(" empty")
        self.gap.setToolTip("Consecutive base frames needed. Increase to bridge a narrow gap between chips.")
        form.addRow("Boundary", row(self.mode, self.gap))
        self.tolerance = spin(10, 90, 40)
        self.mirror = QCheckBox("Positive X reveals the left side")
        form.addRow("Colour tolerance", row(self.tolerance, self.mirror))
        self.dx, self.dy = spin(-1000, 1000, 10), spin(-1000, 1000, -10)
        self.width_limit, self.height_limit = spin(1, 20000, 200), spin(0, 20000, 0 if single else 100)
        self.dy.setEnabled(not single)
        self.height_limit.setEnabled(not single)
        form.addRow("Pitch in steps", row(QLabel("X"), self.dx, QLabel("Y"), self.dy))
        form.addRow("Max travel", row(QLabel("X"), self.width_limit, QLabel("Y"), self.height_limit))
        self.speed = QDoubleSpinBox()
        self.speed.setDecimals(3)
        self.speed.setRange(.008, .4)
        self.speed.setSingleStep(.01)
        self.speed.setValue(.1)
        self.destination = QPushButton("Change folder…" if folder else "Save frames in…")
        self.destination.clicked.connect(self.choose)
        self.destination.setToolTip(folder)
        form.addRow("Speed (rev/s)", row(self.speed, self.destination))
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.confirm = QCheckBox("I checked orientation, clearance, limits and live capture")
        layout.addWidget(self.confirm)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
        self.start = buttons.button(QDialogButtonBox.Ok)
        self.start.setText("Find boundary" if single else "Start smart scan")
        self.start.setAutoDefault(False)
        buttons.button(QDialogButtonBox.Cancel).setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.confirm.toggled.connect(self.enable)
        for field in (self.gap, self.tolerance, self.dx, self.dy, self.width_limit, self.height_limit, self.speed):
            field.valueChanged.connect(self.refresh)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.mirror.toggled.connect(self.refresh)
        self.refresh()

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "Save all smart scan frames", self.folder)
        if path:
            self.folder = path
            self.destination.setToolTip(path)
            self.destination.setText("Change folder…")
            self.refresh()

    def pick(self, event):
        h, w = self.frame.shape[:2]
        x, y = int(event.x()*w/self.image.width()), int(event.y()*h/self.image.height())
        patch = self.frame[max(0,y-3):y+4, max(0,x-3):x+4]
        if patch.size:
            self.reference = tuple(map(int, np.median(patch, axis=(0, 1))))
            self.refresh()

    def enable(self):
        self.start.setEnabled(bool(self.plan and self.folder and self.confirm.isChecked()))

    def refresh(self):
        self.confirm.setChecked(False)
        self.gap.setEnabled(bool(self.mode.currentIndex()))
        self.plan = None
        h, w = self.frame.shape[:2]
        scale = min(406/w, 156/h)
        view = cv2.resize(self.frame, (max(1, round(w*scale)), max(1, round(h*scale))))
        message = "Select the chip, then check the shaded area. Start at a side or corner."
        if self.reference:
            try:
                plan = ChipPlan(self.reference, ("edge", "base")[self.mode.currentIndex()],
                                self.dx.value(), self.dy.value(), self.width_limit.value(),
                                self.height_limit.value(), self.tolerance.value(), self.gap.value(),
                                self.mirror.isChecked()).validate()
                mask = plan.mask(self.frame)
                selected = cv2.resize(mask, (view.shape[1], view.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
                view[selected] = view[selected]*.60 + np.array([0, 95, 35])
                if mask.mean() < .08:
                    raise ValueError("Less than 8% chip. Select a representative substrate patch.")
                self.plan = plan
                message = (f"{mask.mean():.0%} chip · From here X {(plan.cols-1)*plan.dx:+} and "
                           f"Y {(plan.rows-1)*plan.dy:+} steps max. Save all frames, up to "
                           f"{plan.cols*plan.rows}. Stop at limits even if no edge appears.")
            except ValueError as exc:
                message = str(exc)
        q = QImage(view.data, view.shape[1], view.shape[0], view.strides[0], QImage.Format_RGB888)
        self.image.setFixedSize(q.size())
        self.image.setPixmap(QPixmap.fromImage(q))
        self.note.setText(message)
        self.enable()
