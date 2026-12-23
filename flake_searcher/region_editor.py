"""Editable neural labels in source pixel coordinates."""
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QImage, QPainter, QPen, QKeySequence, QPolygonF
from PyQt5.QtWidgets import (
    QButtonGroup, QComboBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QSlider, QSpinBox, QVBoxLayout, QWidget,
)
import numpy as np

from .training.regions import (
    EMPTY, GOOD, NEGATIVE, EXCLUDED, encode, labels_for, lasso, paint, region_record, select_region,
)
from .training.review import save_review
from .training.suggestions import suggest_flake

COLOURS = ("#ffffff", "#00ed99", "#ff9933", "#44baff")
REGION, LASSO, BRUSH, POINT, PIXEL = range(5)


class Canvas(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setMinimumSize(260, 160)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.zoom = 1.
        self.offset = QPointF()
        self.drag = self.pan = self.cursor_xy = None
        self.vertices = []
        self.suggestion = None
        self.preview = False

    def display(self, frame, mask):
        h, w = mask.shape
        self.frame = frame
        self.image = QImage(frame.data, w, h, frame.strides[0], QImage.Format_BGR888)
        self.mask = mask
        self.vertices.clear()
        self.drag = self.pan = self.cursor_xy = None
        self.preview = False
        self.fit()

    def fit(self):
        self.zoom = 1.
        self.offset = QPointF()
        self.update()

    def bounds(self):
        h, w = self.mask.shape
        scale = self.zoom * min(self.width()/w, self.height()/h)
        cx, cy = self.width()/2, self.height()/2
        dx = max(0., w*scale/2-cx)
        dy = max(0., h*scale/2-cy)
        self.offset = QPointF(max(-dx, min(dx, self.offset.x())), max(-dy, min(dy, self.offset.y())))
        return QRectF(cx-w*scale/2+self.offset.x(), cy-h*scale/2+self.offset.y(), w*scale, h*scale)

    def position(self, pos):
        rect = self.bounds()
        x = int((pos.x()-rect.left()) * self.image.width()/rect.width())
        y = int((pos.y()-rect.top()) * self.image.height()/rect.height())
        if rect.contains(pos) and x < self.image.width() and y < self.image.height():
            return (x, y)
        return None

    def magnify(self, factor, centre=None):
        if self.drag is not None or self.vertices:
            return
        zoom = min(64., max(1., self.zoom*factor))
        anchor = centre - QPointF(self.width()/2, self.height()/2) if centre is not None else QPointF()
        self.offset = anchor - (anchor-self.offset)*(zoom/self.zoom)
        self.zoom = zoom
        self.update()

    def wheelEvent(self, event):
        self.magnify(1.4 if event.angleDelta().y() > 0 else 1/1.4, event.posF())
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#16242d"))
        if not hasattr(self, "mask"):
            return
        bounds = self.bounds()
        painter.drawImage(bounds, self.image)
        h, w = self.mask.shape
        layer = QImage(self.mask.data, w, h, self.mask.strides[0], QImage.Format_Indexed8)
        alpha = self.editor.opacity.value()*255//100
        palette = [QColor(colour) for colour in COLOURS]
        for index, colour in enumerate(palette):
            colour.setAlpha(alpha if index else 0)
        if self.preview:
            palette[EMPTY] = palette[NEGATIVE]
        layer.setColorTable([c.rgba() for c in palette])
        painter.drawImage(bounds, layer)
        scale = bounds.width()/w
        painter.setRenderHint(QPainter.Antialiasing)
        if alpha:
            for x, y, label in self.editor.dialog.row.get("pins", []):
                pt = bounds.topLeft() + QPointF(x+.5, y+.5)*scale
                for colour, width in ((Qt.black, 4), (QColor(COLOURS[label]), 2)):
                    painter.setPen(QPen(colour, width))
                    painter.drawEllipse(pt, 6., 6.)
        if self.vertices:
            polygon = QPolygonF([bounds.topLeft() + QPointF(x+.5,y+.5)*scale for x,y in self.vertices])
            painter.setPen(QPen(Qt.black, 3))
            painter.drawPolyline(polygon)
            painter.setPen(QPen(Qt.white, 1.5))
            painter.drawPolyline(polygon)
            painter.setPen(QPen(Qt.white, 1.5, Qt.DashLine))
            painter.drawLine(polygon.last(), polygon.first())
        if self.suggestion and not self.preview:
            pt = bounds.topLeft() + (QPointF(*self.suggestion)+QPointF(.5,.5))*scale
            painter.setPen(QPen(Qt.black, 3))
            painter.drawEllipse(pt, 9., 9.)
            painter.setPen(QPen(Qt.white, 2, Qt.DashLine))
            painter.drawEllipse(pt, 9., 9.)
        if self.cursor_xy is not None and self.editor.brushing() and not self.preview:
            pt = bounds.topLeft() + (QPointF(*self.cursor_xy)+QPointF(.5,.5))*scale
            radius = max(2., (self.editor.radius.value()+.5)*scale)
            for colour, width in ((Qt.black, 3), (QColor(COLOURS[self.editor.label]), 1.5)):
                painter.setPen(QPen(colour, width))
                painter.drawEllipse(pt, radius, radius)

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.pan = event.localPos()
            return
        pos = self.position(event.localPos())
        if event.button() != Qt.LeftButton or pos is None or self.preview:
            return
        if self.editor.opacity.value() == 0:
            self.editor.opacity.setValue(55)
        if self.editor.brushing():
            self.drag = pos
            self.stroke(pos)
        elif self.editor.tool.currentIndex() == LASSO:
            self.vertices = [pos]
            self.update()
        else:
            self.editor.grow(pos)

    def stroke(self, pos):
        paint(self.mask, self.drag, pos, self.editor.radius.value(), self.editor.label)
        self.drag = pos
        self.update()

    def mouseMoveEvent(self, event):
        if self.pan is not None:
            self.offset += event.localPos()-self.pan
            self.pan = event.localPos()
        self.cursor_xy = self.position(event.localPos())
        if self.vertices and self.cursor_xy is not None and self.cursor_xy != self.vertices[-1]:
            self.vertices.append(self.cursor_xy)
        if self.drag is not None and self.cursor_xy is not None:
            self.stroke(self.cursor_xy)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.RightButton:
            self.pan = None
        if event.button() == Qt.LeftButton and self.vertices:
            pos = self.position(event.localPos())
            if pos is not None:
                self.vertices.append(pos)
            lasso(self.mask, self.vertices, self.editor.label)
            self.vertices.clear()
            self.editor.commit()
        if event.button() == Qt.LeftButton and self.drag is not None:
            pos = self.position(event.localPos())
            if pos is not None:
                self.stroke(pos)
            self.drag = None
            self.editor.commit()

    def leaveEvent(self, event):
        self.cursor_xy = None
        self.update()


class RegionEditor(QWidget):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        row = QHBoxLayout()
        root.addLayout(row)
        self.labels = QButtonGroup(self)
        for index, name, colour in (
            (GOOD, "Good flake", "#047553"), (NEGATIVE, "Non-target", "#a84606"),
            (EXCLUDED, "Exclude", "#1265a2"), (EMPTY, "Erase", "#475767"),
        ):
            btn = QPushButton(name)
            btn.setAutoDefault(False)
            btn.setCheckable(True)
            btn.setStyleSheet(f"QPushButton {{ color: {colour}; font-weight: bold; }}"
                              f"QPushButton:checked {{ background: {colour}; color: white; }}")
            self.labels.addButton(btn, index)
            row.addWidget(btn)
        self.labels.button(GOOD).setChecked(True)
        self.labels.buttonClicked.connect(self.update_tools)
        row.addStretch()
        self.undo = self.button(row, "Undo", lambda: self.restore(-1))
        self.undo.setShortcut(QKeySequence.Undo)
        self.redo = self.button(row, "Redo", lambda: self.restore(1))
        self.redo.setShortcut(QKeySequence.Redo)
        self.reset = self.button(row, "Reset photo", self.reset_photo)
        self.reset.setToolTip("Clear this photo’s labels only. Undo restores them before you move on.")
        tools = QHBoxLayout()
        root.addLayout(tools)
        self.tool = QComboBox()
        self.tool.addItems(["Connected area", "Freehand outline", "Brush", "Small patch", "Single pixel"])
        tools.addWidget(self.tool)
        self.tool.currentIndexChanged.connect(self.update_tools)
        self.tolerance = QSpinBox()
        self.tolerance.setPrefix("Tolerance  ")
        self.tolerance.setRange(0, 80)
        self.tolerance.setValue(8)
        self.tolerance.setToolTip("Maximum change per colour channel from the clicked pixel. Reduce if the selection spreads.")
        tools.addWidget(self.tolerance)
        self.radius = QSpinBox()
        self.radius.setRange(0, 100)
        self.radius.setValue(6)
        self.radius.setPrefix("Radius  ")
        self.radius.setSuffix(" px")
        tools.addWidget(self.radius)
        tools.addStretch()
        self.fill = self.button(tools, "Preview remaining background", self.preview_fill)
        self.cancel = self.button(tools, "Cancel", self.cancel_fill)
        self.cancel.hide()
        self.canvas = Canvas(self)
        root.addWidget(self.canvas, 1)
        bottom = QHBoxLayout()
        root.addLayout(bottom)
        self.counts = QLabel()
        bottom.addWidget(self.counts)
        bottom.addStretch()
        bottom.addWidget(QLabel("Overlay"))
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(55)
        self.opacity.setFixedWidth(85)
        self.opacity.valueChanged.connect(lambda: self.canvas.update())
        bottom.addWidget(self.opacity)
        self.button(bottom, "−", lambda: self.canvas.magnify(.7))
        self.button(bottom, "+", lambda: self.canvas.magnify(1.4))
        self.button(bottom, "Fit", self.canvas.fit)
        self.canvas.setToolTip("Wheel to zoom. Right-drag to pan. The dashed white ring is a suggestion.")
        self.update_tools()

    @staticmethod
    def button(layout, text, slot):
        btn = QPushButton(text)
        btn.setAutoDefault(False)
        btn.clicked.connect(slot)
        layout.addWidget(btn)
        return btn

    @property
    def label(self):
        return self.labels.checkedId()

    def brushing(self):
        return self.label == EMPTY or self.tool.currentIndex() == BRUSH

    def update_tools(self):
        self.tool.setEnabled(self.label != EMPTY)
        self.radius.setVisible(self.brushing())
        self.tolerance.setVisible(not self.brushing() and self.tool.currentIndex() == REGION)
        action = ("Drag to erase labels." if self.label == EMPTY else
                  "Drag to paint." if self.brushing() else
                  "Drag around the edge. Release to close and fill the outline." if self.tool.currentIndex() == LASSO else
                  "Click for a small 5 × 5 sample." if self.tool.currentIndex() == POINT else
                  "Each click labels one original pixel. Exclude the rest of the flake before a background fill."
                  if self.tool.currentIndex() == PIXEL else
                  "Click inside a region. For faint edges, try Freehand outline.")
        hint = {GOOD: "Green teaches flakes and replaces orange.",
                NEGATIVE: "Orange teaches background or distractors. Green and blue stay protected.",
                EXCLUDED: "Blue removes background labels and keeps these pixels out of training. Green stays protected.",
                EMPTY: "Erased pixels are unlabeled. Use Exclude to protect them from a later fill."}
        self.dialog.note.setText(action + " " + hint[self.label])
        self.canvas.update()

    def load(self, index, record, frame):
        mask = labels_for(record, frame)
        d = self.dialog
        d.index, d.row, d.bgr = index, record, frame
        d.files.setCurrentIndex(index)
        self.history = [record]
        self.current = 0
        self.current_mask = record.get("regions") or encode(mask)
        self.canvas.display(frame, mask)
        self.labels.button(GOOD).setChecked(True)
        self.cancel_fill()
        self.show_suggestion()
        self.refresh()

    def show_suggestion(self):
        d = self.dialog
        xy = None
        if d.adapt.isChecked() and d.row["decision"] == "pending" and "regions" not in d.row:
            # Each region record has at most 32 interior seeds per class.
            # Keep the suggestion detector below its 4096-prototype limit.
            labelled = [r for r in d.rows if r["decision"] == "yes" or r["rejected"]]
            recent = dict(d.project, images=labelled[-128:])
            try:
                xy = suggest_flake(recent, d.row, d.bgr)
            except ValueError:
                xy = None
            xy = xy or d.row["xy"]
        self.canvas.suggestion = xy
        self.canvas.update()

    def refresh(self):
        d = self.dialog
        self.undo.setEnabled(self.current > 0)
        self.redo.setEnabled(self.current+1 < len(self.history))
        mask = self.canvas.mask
        counts = [np.count_nonzero(mask == n) for n in (GOOD, NEGATIVE, EXCLUDED)]
        self.counts.setText("Pixels   •   Green {:,}   •   Orange {:,}   •   Blue {:,}".format(*counts))
        n_good = sum(r["decision"] == "yes" for r in d.rows)
        n_neg = sum(bool(r["rejected"]) for r in d.rows)
        d.counter.setText(f"{d.index+1} / {len(d.rows)}   ·   Flake photos {n_good}   ·   Non-target photos {n_neg}")
        d.train_button.setEnabled(bool(n_good and n_neg) and not self.canvas.preview)
        self.reset.setEnabled(any(counts) and not self.canvas.preview)
        self.canvas.update()

    def grow(self, xy):
        if self.tool.currentIndex() == PIXEL:
            x, y = xy
            label = self.label
            previous = self.canvas.mask[y, x]
            if label != GOOD and (previous == GOOD or previous == EXCLUDED and label == NEGATIVE):
                return
            self.canvas.mask[y, x] = label
            self.commit([x, y, label])
            return
        select_region(self.canvas.frame, self.canvas.mask, xy, self.label, self.tolerance.value(),
                      point=self.tool.currentIndex() == POINT)
        self.commit()

    def preview_fill(self):
        if self.canvas.preview:
            self.canvas.mask[self.canvas.mask == EMPTY] = NEGATIVE
            self.cancel_fill()
            self.commit()
            return
        self.canvas.preview = True
        self.tool.setEnabled(False)
        self.opacity.setMinimum(35)
        self.opacity.setValue(max(self.opacity.value(), 45))
        self.fill.setText("Apply background")
        self.cancel.show()
        self.dialog.note.setText("Preview only. All unmarked pixels will become non-targets. Cancel to protect any missed flakes first.")
        self.dialog.train_button.setEnabled(False)
        self.undo.setEnabled(False)
        self.redo.setEnabled(False)
        self.reset.setEnabled(False)
        for btn in self.labels.buttons():
            btn.setEnabled(False)
        self.canvas.update()

    def cancel_fill(self):
        self.canvas.preview = False
        self.opacity.setMinimum(0)
        self.fill.setText("Preview remaining background")
        self.cancel.hide()
        for btn in self.labels.buttons():
            btn.setEnabled(True)
        self.update_tools()
        self.refresh()

    def write(self, record):
        d = self.dialog
        rows = list(d.rows)
        rows[d.index] = record
        try:
            save_review(d.path, dict(d.project, images=rows))
        except Exception as exc:
            self.canvas.mask = labels_for(d.row, d.bgr)
            self.refresh()
            QMessageBox.warning(d, "Could not save labels", str(exc))
            return False
        d.rows[d.index] = d.row = record
        d.saved_model = None
        d.use_button.hide()
        d.info.setText("Saved to review. Undo and Redo apply to this photo. Right-drag to pan.")
        self.show_suggestion()
        return True

    def reset_photo(self):
        if not self.canvas.preview:
            self.canvas.mask.fill(EMPTY)
            self.commit()

    def commit(self, pin=None):
        mask = self.canvas.mask
        data = encode(mask)
        old = self.dialog.row.get("pins", [])
        pins = [p for p in old if mask[p[1], p[0]] == p[2]]
        if pin and pin not in pins:
            pins.append(pin)
        if data == self.current_mask and pins == old:
            self.canvas.update()
            return
        new = region_record(self.dialog.row, self.canvas.frame, mask, data)
        new["pins"] = pins
        if self.write(new):
            self.current_mask = new["regions"]
            self.history = (self.history[:self.current+1]+[new])[-31:]
            self.current = len(self.history)-1
            self.refresh()

    def restore(self, step):
        if self.canvas.preview or not 0 <= self.current+step < len(self.history):
            return
        record = self.history[self.current+step]
        if self.write(record):
            self.current += step
            self.canvas.mask = labels_for(record, self.canvas.frame)
            self.current_mask = encode(self.canvas.mask)
            self.refresh()
