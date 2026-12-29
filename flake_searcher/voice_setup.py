"""Local-only setup. Neither the selected image nor the clearance is sent to chat."""
import cv2
import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QLabel,
                             QPushButton, QSpinBox, QVBoxLayout)

from .chip_scan import ChipPlan
from .stage_map import MAX_SEARCH_STEPS


class VoiceSetup(QDialog):
    def __init__(self, panel, start, frame):
        super().__init__(panel)
        self.setWindowTitle("Hands-free XY · 10 minutes")
        layout = QVBoxLayout(self)

        def note(text):
            label = QLabel(text)
            label.setWordWrap(True)
            layout.addWidget(label)
            return label

        note(f"From X {start[0]}, Y {start[1]} · {panel.axes.active().describe()}. "
             "Enter clear distances in motor steps. Zero blocks that direction. "
             "Allow for backlash and check the entire rectangle.")
        self.distances = []
        grid = QGridLayout()
        layout.addLayout(grid)
        for i, name in enumerate(("−X", "+X", "−Y", "+Y")):
            box = QSpinBox()
            box.setRange(0, MAX_SEARCH_STEPS)
            box.setAccessibleName(name + " clear steps")
            grid.addWidget(QLabel(name), i//2, 2*(i%2))
            grid.addWidget(box, i//2, 2*(i%2)+1)
            self.distances.append(box)
        self.rgb = None
        self.frame = frame
        self.info = note("Optional for Smart Scan and edges. Click bare chip below and verify the green area."
                         if frame is not None else "No image available for chip sampling.")
        if frame is not None:
            self.image = QLabel()
            layout.addWidget(self.image, alignment=Qt.AlignCenter)
            self.image.mousePressEvent = self.pick
            self.paint_sample()
        note("Each route needs its own spoken code. Anyone audible could approve it. "
             "Stay at the microscope. Stop or Esc blocks the next command. "
             "The current command can finish. Ending voice cancels voice travel.")
        self.confirm = QCheckBox("I verified the full area, live feed and independent stop")
        layout.addWidget(self.confirm)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.enable = QPushButton("Enable voice review")
        self.enable.setAutoDefault(False)
        self.enable.setEnabled(False)
        buttons.addButton(self.enable, QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for box in self.distances:
            box.valueChanged.connect(lambda: self.confirm.setChecked(False))
        self.confirm.toggled.connect(lambda checked: self.enable.setEnabled(
            checked and any(box.value() for box in self.distances)))
        self.resize(460, self.sizeHint().height())

    def paint_sample(self, mask=None):
        h, w = self.frame.shape[:2]
        scale = min(380/w, 118/h)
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
        patch = self.frame[max(0,y-3):y+4, max(0,x-3):x+4]
        self.rgb = None
        try:
            rgb = tuple(map(int, np.median(patch, axis=(0, 1))))
            mask = ChipPlan(rgb).validate().mask(self.frame)
            if mask.mean() < .08:
                raise ValueError("Too little chip. Click a different bare patch.")
            self.paint_sample(mask)
            self.rgb = rgb
            self.info.setText(f"Green covers {mask.mean():.0%}. Verify it follows the chip.")
        except ValueError as exc:
            self.paint_sample()
            self.info.setText(str(exc))
