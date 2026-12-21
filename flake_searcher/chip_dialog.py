"""Pick a chip reference in a local capture and approve finite bounds."""
import cv2
import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import (QSizePolicy, QGroupBox, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout)
from .chip_scan import ChipPlan
from .stage_map import CORNERS, route_description, seek_axes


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
                 corner="", axes=None, start_corner=""):
        super().__init__(parent)
        self.corner, self.axes, self.start_corner = corner, axes, start_corner
        self.setWindowTitle(f"Find {corner}" if corner else ("Find boundary" if single else "Smart scan"))
        self.setObjectName("chipPreview")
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
        guide.setWordWrap(True)
        layout.addWidget(guide)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setCursor(Qt.CrossCursor)
        self.image.mousePressEvent = self.pick
        layout.addWidget(self.image, 0, Qt.AlignHCenter)
        form = QFormLayout()
        form.setContentsMargins(10, 10, 10, 14)
        form.setVerticalSpacing(10)
        form.setRowWrapPolicy(QFormLayout.DontWrapRows)
        self.settings = QGroupBox("Travel and saving")
        self.settings.setLayout(form)
        self.settings.setSizePolicy(self.settings.sizePolicy().horizontalPolicy(), QSizePolicy.Minimum)
        self.mode = QComboBox()
        self.mode.addItems(["Turn at chip edge", "Wait for full base frame"])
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
        self.enhanced = QCheckBox("Enhanced smart scan · follow tilt (experimental)")
        self.enhanced.setVisible(bool(not single and start_corner in CORNERS and axes))
        form.addRow(self.enhanced)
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
        self.enhanced.toggled.connect(self.refresh)
        if axes:
            self.mirror.hide()
        if corner:
            self.mode.hide()
            self.destination.hide()
            self.settings.hide()
            self.review.hide()
            self.confirm.show()
            self.start.show()
            self.start.setText(f"Find {corner}")
            label = "corner" if corner in CORNERS else "edge"
            title.setText(f"Find the {corner} {label}")
            guide.setText(f"Click bare chip. Check the green area. {axes.describe()}. "
                          "5 steps per move at 0.05 rev/s. Up to 100 steps per motor or 60 seconds. "
                          "Check clearance and keep the physical stop accessible.")
        self.refresh()

    def change_axis(self, vertical):
        self.mirror.setText("Positive Y reveals the bottom" if vertical else "Positive X reveals the left side")
        self.mirror.setChecked(False)
        self.refresh()

    def review_travel(self):
        if self.connected and self.plan:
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
        scale = min(444/w, (110 if not self.settings.isHidden() else 216)/h)
        view = cv2.resize(self.frame, (max(1, round(w*scale)), max(1, round(h*scale))))
        message = "Green will show where the software sees chip material."
        if self.reference:
            try:
                plan = ChipPlan(self.reference, ("edge", "base")[self.mode.currentIndex()],
                                self.dx.value(), self.dy.value(), self.width_limit.value(),
                                self.height_limit.value(), self.tolerance.value(), self.gap.value(),
                                self.mirror.isChecked(), self.enhanced.isChecked(), self.vertical.isChecked()).validate()
                pitch = plan.dx if plan.vertical else plan.dy
                if self.start_corner:
                    for axis, outward in seek_axes(self.start_corner):
                        if (plan.dx if axis == "X" else plan.dy) * outward > 0:
                            raise ValueError(f"Reverse the {axis} pitch to scan into the chip from {self.start_corner}.")
                if plan.enhanced and (plan.rows == 1 or self.start_corner not in CORNERS or not self.axes or abs(pitch) < 2
                                      or (plan.dy < 0) != self.start_corner.startswith("top")
                                      or (plan.dx > 0) != self.start_corner.endswith("left")):
                    raise ValueError("Use an inward scan and at least two steps between passes.")
                mask = plan.mask(self.frame)
                selected = cv2.resize(mask, (view.shape[1], view.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
                view[selected] = view[selected]*.60 + np.array([0, 95, 35])
                if mask.mean() < .08:
                    raise ValueError("Less than 8% chip. Select a representative substrate patch.")
                self.plan = plan
                message = (f"Green covers {mask.mean():.0%} of this view. Check it follows the chip. "
                           "Click again to change the sample.")
                if self.corner:
                    bounds = [self.axes.command(axis, 100*sign) for axis, sign in seek_axes(self.corner)]
                    limits = ", ".join(f"{axis} {count:+}" for axis, count in bounds)
                    message = f"Motor limits from here {limits}. Check direction before starting."
                elif not self.settings.isHidden():
                    message = (f"{mask.mean():.0%} chip · From here X {(plan.cols-1)*plan.dx:+} and "
                           f"Y {(plan.rows-1)*plan.dy:+} steps max. Save all frames, up to "
                           f"{plan.cols*plan.rows}. Stop at limits even if no edge appears.")
                    if self.axes:
                        message = (route_description(self.start_corner, self.axes, plan.dx, plan.dy, plan.vertical) +
                                   " Motor limits " + self.axes.travel((plan.cols-1)*plan.dx, (plan.rows-1)*plan.dy, plan.vertical)
                                   + f" steps. Save all frames, up to {plan.cols*plan.rows}.")
                    if plan.rows == 1:
                        motor, count = self.axes.command("X", plan.dx) if self.axes else ("X", plan.dx)
                        message = (f"Single pass · motor {motor} {count:+} per move. "
                                   f"Up to {(plan.cols-1)*abs(count)} steps and {plan.cols} saved frames.")
                    if plan.enhanced:
                        margin = min(5, abs(pitch)//2)
                        raw, extra = self.axes.command("X" if plan.vertical else "Y", margin if pitch < 0 else -margin)
                        message += (f" Tilt correction can also travel {raw} {extra:+} steps behind the start. "
                                    "Skip detection on base frames.")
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
