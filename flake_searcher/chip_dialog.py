"""Pick a chip reference in a local capture and approve finite bounds."""
import cv2
import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import (QSizePolicy, QGroupBox, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout)
from .chip_scan import ChipPlan
from .stage_map import (CORNERS, DEFAULT_SEARCH_STEPS, MAX_SEARCH_STEPS,
                        MAX_SEARCH_INCREMENT, route_description, seek_axes)


def spin(low, high, value):
    field = QSpinBox()
    field.setRange(low, high)
    field.setValue(value)
    return field


def row(*widgets):
    box = QHBoxLayout()
    box.setSpacing(6)
    for widget in widgets:
        box.addWidget(widget)
    return box


def example_frame():
    frame = np.full((240, 480, 3), (38, 40, 54), np.uint8)
    cv2.fillConvexPoly(frame, np.array([[92, 40], [479, 18], [479, 239], [104, 239]]),
                       (212, 146, 188))
    for x, y in ((185, 127), (368, 181)):
        cv2.fillConvexPoly(frame, np.array([[x-15, y], [x, y-12], [x+24, y+4], [x-2, y+11]]),
                           (103, 115, 188))
    return frame


class ChipDialog(QDialog):
    def __init__(self, parent, frame, folder="", mode="base", single=False, *, connected=True, example=False,
                 corner="", axes=None, start_corner="", expert=False):
        super().__init__(parent)
        self.corner, self.axes, self.start_corner = corner, axes, start_corner
        self.setWindowTitle(f"Find {corner}" if corner else ("Find boundary" if single else "Smart scan"))
        self.setObjectName("chipPreview")
        self.setProperty("boundary", bool(corner))
        self.setMinimumWidth(500)
        self.connected = connected and not example
        self.frame = frame
        self.reference = None
        self.sample_xy = None
        self.folder = folder
        self.plan = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        self.resize(520, 520)
        title = QLabel("Practice on a sample chip" if example else "Pick the chip colour")
        title.setProperty("heading", True)
        layout.addWidget(title)
        guide = QLabel("Click bare substrate, such as pink or violet silicon. Avoid flakes and the base. "
                       "This sets the colour for this scan only.")
        self.guide, self.title = guide, title
        guide.setWordWrap(True)
        layout.addWidget(guide)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setCursor(Qt.CrossCursor)
        self.image.mousePressEvent = self.pick
        layout.addWidget(self.image, 0, Qt.AlignHCenter)
        self.form = form = QFormLayout()
        form.setContentsMargins(10, 10, 10, 14)
        form.setVerticalSpacing(10)
        form.setRowWrapPolicy(QFormLayout.DontWrapRows)
        self.save_label = "Full hits + small previews"
        self.settings = QGroupBox("Travel and saving")
        self.settings.setLayout(form)
        self.settings.setSizePolicy(self.settings.sizePolicy().horizontalPolicy(), QSizePolicy.Minimum)
        self.mode = QComboBox()
        self.mode.addItems(["One chip · turn at the edge", "Multiple chips · wait for full base"])
        self.mode.setCurrentIndex(int(mode == "base"))
        self.gap = spin(1, 5, 1)
        self.gap.setSuffix(" empty")
        self.gap.setToolTip("Consecutive base frames needed. Increase to bridge a narrow gap between chips.")
        layout.addLayout(row(self.mode, self.gap))
        self.tolerance = spin(10, 90, 40)
        self.mirror = QCheckBox("Positive X reveals the left side")
        self.adjust = QCheckBox("Adjust colour tolerance")
        layout.addLayout(row(self.adjust, self.tolerance))
        self.tolerance.hide()
        self.adjust.toggled.connect(self.tolerance.setVisible)
        self.adjust.toggled.connect(self.fit_content)
        self.vertical = QCheckBox("Vertical first · scan columns")
        self.vertical.setVisible(not single)
        form.addRow(self.vertical)
        form.addRow(self.mirror)
        self.framing = QCheckBox("Smart Framing")
        self.framing.setChecked(True)
        self.overlap = spin(5, 50, 15)
        self.overlap.setSuffix("% overlap")
        self.overlap.setVisible(expert)
        self.framing.toggled.connect(self.overlap.setEnabled)
        form.addRow(row(self.framing, self.overlap))
        self.dx, self.dy = spin(-6000, 6000, 6000), spin(-6000, 6000, -6000)
        self.width_limit, self.height_limit = spin(1, 20000, 10000), spin(0, 20000, 0 if single else 10000)
        self.dy.setEnabled(not single)
        self.height_limit.setEnabled(not single)
        form.addRow("Motor increment", row(QLabel("X"), self.dx, QLabel("Y"), self.dy))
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
        self.review = QPushButton("Review travel and saving…")
        self.review.setProperty("primary", True)
        self.review.setVisible(self.connected)
        self.review.clicked.connect(self.review_travel)
        layout.addWidget(self.review)
        layout.addWidget(self.settings)
        self.settings.hide()
        if not self.connected:
            notice = QLabel("Practice only. No hardware will move." if example else
                            "Preview only. Connect and initialise the stage in Stage, then reopen this preview.")
            notice.setWordWrap(True)
            layout.addWidget(notice)
        self.confirm = QCheckBox("I checked orientation, clearance, limits and live capture")
        layout.addWidget(self.confirm)
        self.confirm.hide()
        self.start = QPushButton(self)
        self.start.setText("Find boundary" if single else "Start smart scan")
        self.start.setAutoDefault(False)
        self.start.hide()
        self.start.setProperty("primary", True)
        close = QPushButton("Cancel" if self.connected else "Done")
        close.setDefault(True)
        self.start.clicked.connect(self.accept)
        close.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(close)
        buttons.addWidget(self.start)
        layout.addLayout(buttons)
        self.confirm.toggled.connect(self.enable)
        for field in (self.gap, self.tolerance, self.dx, self.dy, self.width_limit, self.height_limit, self.speed):
            field.valueChanged.connect(self.refresh)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.vertical.toggled.connect(self.change_axis)
        self.mirror.toggled.connect(self.refresh)
        self.framing.toggled.connect(self.refresh)
        self.overlap.valueChanged.connect(self.refresh)
        if axes:
            self.mirror.hide()
        if corner:
            layout.setSpacing(6)
            layout.setContentsMargins(16, 10, 16, 10)
            self.setMinimumWidth(620)
            self.mode.hide()
            self.pitch, self.caps, self.rates = {}, {}, {}
            # Shared column headings leave room for ten digits and the
            # speed suffix even with large, fixed-pitch Qt fallback fonts.
            bounds = QGridLayout()
            bounds.setSpacing(6)
            for column, name in enumerate(("Motor", "Increment", "Limit", "Speed")):
                bounds.addWidget(QLabel(name), 0, column)
            motors = [axes.command(a, d)[0] for a, d in seek_axes(corner)]
            for motor in "XY":
                self.pitch[motor] = spin(1, MAX_SEARCH_INCREMENT, MAX_SEARCH_INCREMENT)
                self.pitch[motor].setToolTip("Most steps between camera checks. The last step can be smaller.")
                self.caps[motor] = spin(1, MAX_SEARCH_STEPS, DEFAULT_SEARCH_STEPS)
                self.caps[motor].setToolTip(
                    f"Maximum total {motor} travel from here in steps (1–{MAX_SEARCH_STEPS:,}). "
                    "Enter only the distance you have checked clear.")
                rate = self.rates[motor] = QDoubleSpinBox()
                rate.setDecimals(3)
                rate.setRange(.008, .4)
                rate.setSingleStep(.01)
                rate.setValue(.4)
                rate.setSuffix(" rev/s")
                for box in (self.pitch[motor], self.caps[motor], rate):
                    box.setVisible(motor in motors)
                    box.valueChanged.connect(self.refresh)
                if motor in motors:
                    line = bounds.rowCount()
                    bounds.addWidget(QLabel(motor + " steps"), line, 0)
                    for column, control in enumerate((self.pitch[motor], self.caps[motor], rate), 1):
                        bounds.addWidget(control, line, column)
            layout.insertLayout(layout.indexOf(self.note), bounds)
            self.destination.hide()
            self.settings.hide()
            self.review.hide()
            self.confirm.show()
            self.start.show()
            self.start.setText(f"Find {corner}")
            label = "corner" if corner in CORNERS else "edge"
            title.setText(f"Find the {corner} {label}")
            target = "both edges are visible together" if corner in CORNERS else "the requested edge is visible"
            guide.setText(f"Click bare chip. Check the green mask. {axes.describe()}.\n"
                          "First move up to 1,000 steps per axis, then up to Increment. "
                          "Set each Limit to the travel checked clear. The Nano cannot sense end stops.\n"
                          f"The stage stops automatically when {target}, tracking fails, "
                          "or a limit is reached (travel, 200 increments per axis or 180 s).\n"
                          "Stop or Esc blocks the next command. Use the independent stop if the PC fails.")
            self.confirm.setText("I checked live video, directions, clearance and independent stop")
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        if self.corner:
            if self.confirm.sizeHint().width() > self.layout().contentsRect().width():
                self.setMinimumWidth(748)
                self.confirm.setText("I checked live video, directions,\nclearance and independent stop")
            self.fit_content()

    def change_axis(self, vertical):
        self.mirror.setText("Positive Y reveals the bottom" if vertical else "Positive X reveals the left side")
        self.mirror.setChecked(False)
        self.refresh()

    def review_travel(self):
        if self.connected and self.plan:
            self.guide.hide()
            self.title.hide()
            self.layout().setSpacing(5)
            self.layout().setContentsMargins(14, 8, 14, 8)
            self.form.setVerticalSpacing(5)
            self.settings.show()
            self.adjust.setChecked(False)
            self.confirm.show()
            self.start.show()
            self.review.hide()
            self.refresh()

    def fit_content(self):
        self.layout().invalidate()
        self.layout().activate()
        self.resize(self.width(), max(self.sizeHint().height(), self.layout().totalHeightForWidth(self.width())) + 12)

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "Save smart scan frames", self.folder)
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
            self.sample_xy = (x, y)
            self.reference = tuple(map(int, np.median(patch, axis=(0, 1))))
            self.refresh()

    def enable(self):
        ready = self.connected and self.plan and (self.corner or (not self.settings.isHidden() and self.folder))
        self.start.setEnabled(bool(ready and self.confirm.isChecked()))

    def refresh(self):
        self.confirm.setChecked(False)
        self.gap.setVisible(not self.corner and bool(self.mode.currentIndex()))
        self.plan = None
        h, w = self.frame.shape[:2]
        scale = min(444/w, (92 if not self.settings.isHidden() else 150 if self.corner else 216)/h)
        view = cv2.resize(self.frame, (max(1, round(w*scale)), max(1, round(h*scale))))
        message = "Green will show where the software sees chip material."
        if self.reference:
            try:
                plan = ChipPlan(self.reference, ("edge", "base")[self.mode.currentIndex()],
                                self.dx.value(), self.dy.value(), self.width_limit.value(),
                                self.height_limit.value(), self.tolerance.value(), self.gap.value(),
                                self.mirror.isChecked(), self.vertical.isChecked(),
                                self.overlap.value() if self.framing.isChecked() and not self.corner else None).validate()
                if self.start_corner:
                    for axis, outward in seek_axes(self.start_corner):
                        if (plan.dx if axis == "X" else plan.dy) * outward > 0:
                            raise ValueError(f"Reverse the {axis} pitch to scan into the chip from {self.start_corner}.")
                mask = plan.mask(self.frame)
                selected = cv2.resize(mask, (view.shape[1], view.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
                view[selected] = view[selected]*.60 + np.array([0, 95, 35])
                if mask.mean() < .08:
                    raise ValueError("Less than 8% chip. Select a representative substrate patch.")
                self.plan = plan
                message = (f"Green covers {mask.mean():.0%} of this view. Check it follows the chip. "
                           "Click again to change the sample.")
                if self.corner:
                    bounds = [(motor, sign*self.caps[motor].value()) for motor, sign in
                              (self.axes.command(a, d) for a, d in seek_axes(self.corner))]
                    limits = ", ".join(f"{axis} {count:+}" for axis, count in bounds)
                    message = f"Travel limits from here {limits} steps. Verify the full path."
                elif not self.settings.isHidden():
                    x = min(plan.width, (plan.cols-1)*abs(plan.dx)) * (1 if plan.dx > 0 else -1)
                    y = min(plan.height, (plan.rows-1)*abs(plan.dy)) * (1 if plan.dy > 0 else -1)
                    fields = min(plan.cols*plan.rows, 10000)
                    message = (f"{mask.mean():.0%} chip · From here X {x:+} and "
                           f"Y {y:+} steps max. {self.save_label}, up to "
                           f"{fields}. Stop at limits even if no edge appears.")
                    if self.axes:
                        message = (route_description(self.start_corner, self.axes, plan.dx, plan.dy, plan.vertical) +
                                   " Motor limits " + self.axes.travel(x, y, plan.vertical)
                                   + f" steps. {self.save_label}, up to {fields}.")
                    if plan.rows == 1:
                        motor, count = self.axes.command("X", plan.dx) if self.axes else ("X", plan.dx)
                        message = (f"Single pass · motor {motor} {count:+} per move. "
                                   f"Up to {abs(x)} steps and {fields} fields. {self.save_label}.")
                    message += (f" Smart Framing · target {plan.overlap}% overlap. "
                                "Earlier stops at boundaries. Tracking images stay in memory."
                                if plan.overlap else " Fixed steps per field.")
            except ValueError as exc:
                self.plan = None
                message = str(exc)
        if self.sample_xy:
            x, y = self.sample_xy
            centre = (round(x * scale), round(y * scale))
            cv2.circle(view, centre, 7, (15, 35, 46), 4, cv2.LINE_AA)
            cv2.circle(view, centre, 7, (255, 255, 255), 2, cv2.LINE_AA)
        q = QImage(view.data, view.shape[1], view.shape[0], view.strides[0], QImage.Format_RGB888)
        self.image.setFixedSize(q.size())
        self.image.setPixmap(QPixmap.fromImage(q))
        self.review.setEnabled(bool(self.connected and self.plan))
        self.note.setText(message)
        self.enable()
        if self.isVisible():
            self.fit_content()
