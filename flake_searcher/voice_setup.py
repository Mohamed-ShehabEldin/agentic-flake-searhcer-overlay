"""Local-only setup. Neither the selected image nor the clearance is sent to chat."""
import cv2
import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel,
                             QPushButton, QSpinBox, QVBoxLayout)

from .auto_axes import AxisCheck
from .motion_draft import stage_settings
from .chip_scan import ChipPlan
from .stage_map import MAX_SEARCH_STEPS


def sample_patch(frame, x, y):
    patch = frame[max(0,y-3):y+4, max(0,x-3):x+4]
    rgb = tuple(map(int, np.median(patch, axis=(0, 1))))
    mask = ChipPlan(rgb).validate().mask(frame)
    if mask.mean() < .08:
        raise ValueError("Too little chip. Choose a different bare patch.")
    return rgb, mask


class VoiceSetup(QDialog):
    def __init__(self, panel, start, frame):
        super().__init__(panel)
        self.setWindowTitle("Hands-free XY")
        layout = QVBoxLayout(self)

        def note(text):
            label = QLabel(text)
            label.setWordWrap(True)
            layout.addWidget(label)
            return label

        controls = QGridLayout()
        layout.addLayout(controls)
        self.level = QComboBox()
        self.level.addItems(["Review each route", "Direct commands"])
        self.level.setCurrentIndex(panel.voice_motion.level.currentIndex())
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 60)
        self.minutes.setValue(10)
        self.minutes.setSuffix(" min")
        controls.addWidget(self.level, 0, 0)
        controls.addWidget(QLabel("Motor access"), 0, 1)
        controls.addWidget(self.minutes, 0, 2)
        help_text = note("")
        def explain():
            help_text.setText(
                "Say the session prefix and a direction to move one Stage increment. "
                "Keep going, frame and line commands can travel up to 20,000 steps each. "
                "Camera moves can slow near the target. Lines save hits locally or all fields "
                "if there is no detector. Other routes need a spoken code." if self.level.currentIndex() else
                "Review each route and say its code to start.")
        explain()
        self.level.currentIndexChanged.connect(explain)
        values = stage_settings(panel.host)
        note("Stage · " + "  ·  ".join(
            f"{a} {v['steps']:,.0f} steps at {v['rev_s']:.3f} rev/s" for a,v in values.items()))
        axes = panel.axes.active()
        self.check = None if axes else AxisCheck.for_stage(panel.host)
        if self.check:
            note("Enabling starts a camera direction check. " + self.check.description() +
                 ". The stage stays there. Use a textured, live field.")
        else:
            note(axes.describe())
        note(f"Clear travel from X {start[0]}, Y {start[1]} in motor steps. "
             "Check all four distances including backlash. Zero blocks that direction.")
        self.distances = []
        grid = QGridLayout()
        layout.addLayout(grid)
        for i, name in enumerate(("−X", "+X", "−Y", "+Y")):
            box = QSpinBox()
            box.setRange(0, MAX_SEARCH_STEPS)
            box.setAccessibleName(name + " clear steps")
            if self.level.currentIndex():
                n = values[name[-1]]["steps"]
                if float(n).is_integer() and 1 <= n <= 6000:
                    box.setValue(int(n))
            grid.addWidget(QLabel(name), i//2, 2*(i%2))
            grid.addWidget(box, i//2, 2*(i%2)+1)
            self.distances.append(box)
        self.link = QCheckBox("Apply the next distance I edit to all four directions")
        layout.addWidget(self.link)
        def sync(value):
            if self.link.isChecked():
                for field in self.distances:
                    if field.value() != value:
                        previous = field.blockSignals(True)
                        field.setValue(value)
                        field.blockSignals(previous)
        for field in self.distances:
            field.valueChanged.connect(sync)
        self.rgb = None
        self.frame = frame
        self.info = note("Optional for Smart Scan and edges. Click bare chip below and verify the green area."
                         if frame is not None else "No image available for chip sampling.")
        if frame is not None:
            self.image = QLabel()
            layout.addWidget(self.image, alignment=Qt.AlignCenter)
            self.image.mousePressEvent = self.pick
            self.paint_sample()
        note("Anyone audible could start motion. Stay at the microscope. "
             "Stop or Esc blocks the next command. The current command can finish.")
        self.confirm = QCheckBox("I verified the full area, live feed and independent stop")
        layout.addWidget(self.confirm)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.enable = QPushButton("Start direction check" if self.check else "Enable XY")
        self.enable.setAutoDefault(False)
        self.enable.setEnabled(False)
        buttons.addButton(self.enable, QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for box in self.distances + [self.minutes]:
            box.valueChanged.connect(lambda: self.confirm.setChecked(False))
        self.level.currentIndexChanged.connect(lambda: self.confirm.setChecked(False))
        def update():
            allowed = any(box.value() for box in self.distances)
            if self.check:
                allowed = self.frame is not None and all(box.value() >= steps for box, steps in
                                                        zip(self.distances[1::2], self.check.steps))
            self.enable.setEnabled(self.confirm.isChecked() and allowed)
        self.confirm.toggled.connect(update)
        layout.setSizeConstraint(layout.SetMinimumSize)
        self.resize(510, self.heightForWidth(510))

    def paint_sample(self, mask=None):
        h, w = self.frame.shape[:2]
        scale = min(380/w, 98/h)
        img = cv2.resize(self.frame, (max(1, round(w*scale)), max(1, round(h*scale))))
        if mask is not None:
            selected = cv2.resize(mask, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
            img[selected] = img[selected]*.6 + np.array([0, 95, 35])
        self.image.setPixmap(QPixmap.fromImage(QImage(img.data, img.shape[1], img.shape[0],
                                                      img.strides[0], QImage.Format_RGB888)))

    def pick(self, event):
        self.confirm.setChecked(False)
        h, w = self.frame.shape[:2]
        x, y = int(event.x()*w/self.image.width()), int(event.y()*h/self.image.height())
        self.rgb = None
        try:
            rgb, mask = sample_patch(self.frame, x, y)
            self.paint_sample(mask)
            self.rgb = rgb
            self.info.setText(f"Green covers {mask.mean():.0%}. Verify it follows the chip.")
        except ValueError as exc:
            self.paint_sample()
            self.info.setText(str(exc))
