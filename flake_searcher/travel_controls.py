"""Preview, approve and supervise movement outside the chat and scan loops."""
from time import monotonic

from PyQt5.QtCore import QObject, QPointF, Qt, QTimer
from PyQt5.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout,
                             QSpinBox, QDoubleSpinBox, QScrollArea, QWidget)

from .agent import JOGS
from .smart_go import SmartGo, Check, reference
from .stage_plans import Sweep, Travel, focus_score, line_steps, reverse_steps, trace


def chunks(dx, dy):
    return tuple((axis, (1 if n > 0 else -1)*min(10, abs(n)-i))
                 for axis, n in (("X", dx), ("Y", dy)) for i in range(0, abs(n), 10))


def spin(low, high, value):
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(value)
    return box


def preview(points):
    xs, ys = zip(*points)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    scale = min(324 / max(1, x1-x0), 168 / max(1, y1-y0))
    coords = QPolygonF([QPointF(180 + (x-(x0+x1)/2)*scale, 100 - (y-(y0+y1)/2)*scale)
                        for x, y in points])
    pix = QPixmap(720, 400)
    pix.setDevicePixelRatio(2)
    pix.fill(QColor("#f2f6f9"))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor("#186790"), 1.8))
    painter.drawPolyline(coords)
    painter.setPen(QPen(QColor("#20815b"), 3))
    painter.drawEllipse(coords[0], 6, 6)
    painter.setPen(QPen(QColor("#c75e22"), 6))
    painter.drawPoint(coords[-1])
    painter.end()
    return pix, f"X {x0:+} to {x1:+}  ·  Y {y0:+} to {y1:+} steps"


class PlanDialog(QDialog):
    def __init__(self, parent, *, moves=(), points=(), direction=None, z=False, connected=True, destination="", smart_option=False):
        super().__init__(parent)
        self.setWindowTitle("Review Z focus sweep" if z else "Review stage path")
        self.setMinimumWidth(396)
        self.original, self.points, self.direction, self.z = moves, points, direction, z
        self.moves, self.sweep = (), None
        self.connected = connected
        self.destination = destination
        outer = QVBoxLayout(self)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.content = QWidget()
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scroll.setWidget(self.content)
        outer.addWidget(self.scroll)
        form = QFormLayout()
        self.canvas = QLabel()
        self.canvas.setAlignment(Qt.AlignCenter)
        if not z:
            self.canvas.setFixedSize(360, 200)
            layout.addWidget(self.canvas, 0, Qt.AlignHCenter)
            self.legend = QLabel("Green ring = start     Orange dot = end     +Y up")
            self.legend.setAlignment(Qt.AlignCenter)
            layout.addWidget(self.legend)
        layout.addLayout(form)
        self.scale = spin(1, 100, 100)
        self.distance = spin(1, 1000, 100)
        self.spacing = spin(1, 10, 1)
        self.radius = spin(2, 6, 2)
        self.speed = QDoubleSpinBox()
        self.speed.setDecimals(3)
        self.speed.setSingleStep(.005)
        self.speed.setRange(.008, .1 if z else .4)
        if not z and hasattr(parent, "host"):
            from .motion_draft import stage_settings
            settings = stage_settings(parent.host)
            axes = {a for a, _ in moves} or ({direction[0]} if direction else set("XY"))
            self.speed.setValue(min(settings[a]["rev_s"] for a in axes))
            if direction:
                self.distance.setValue(int(settings[direction[0]]["steps"]))
        else:
            self.speed.setValue(.01 if z else .1)
        if points:
            form.addRow("Size (%)", self.scale)
        if direction:
            form.addRow("Stop after (steps)", self.distance)
        if z:
            form.addRow("Z steps between samples", self.spacing)
            form.addRow("Samples each side", self.radius)
        form.addRow("Speed (rev/s)", self.speed)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.smart_go = QCheckBox("Smart Go · compare with the saved field")
        if smart_option:
            layout.addWidget(self.smart_go)
            info = QLabel("Uses two live images locally. Keep the same optics and overlay. "
                          "Any fine adjustment needs separate approval.")
            info.setWordWrap(True)
            layout.addWidget(info)
        self.smart_go.toggled.connect(lambda: self.approval.setChecked(False))
        note = QLabel("Disconnected preview. Connect the stage before running." if not connected else
                      "Check the route and how to stop the stage if the PC fails. "
                      "Stop or Esc prevents further steps after an in-flight command.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.approval = QCheckBox("I verified clearance in both Z directions" if z else
                                   "I verified travel, direction and clearance")
        outer.addWidget(self.approval)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.run = buttons.button(QDialogButtonBox.Ok)
        self.run.setText("Start focus sweep" if z else "Start movement")
        self.run.setAutoDefault(False)
        buttons.button(QDialogButtonBox.Cancel).setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.approval.toggled.connect(self.enable)
        for field in (self.scale, self.distance, self.spacing, self.radius, self.speed):
            field.valueChanged.connect(self.render)
        self.render()
        self.resize(self.minimumWidth(), self.content.minimumHeight() + self.sizeHint().height()
                    - self.scroll.sizeHint().height() + 8)

    def enable(self):
        self.run.setEnabled(self.connected and self.approval.isChecked()
                            and bool(self.moves or self.sweep))

    def render(self):
        self.approval.setChecked(False)
        self.moves, self.sweep = (), None
        try:
            if self.z:
                self.sweep = Sweep(self.spacing.value(), self.radius.value())
                offsets = self.sweep.offsets()
                msg = (f"{len(offsets)} sample planes from {offsets[0]} to +{offsets[-1]} "
                       "steps relative to start. An unclear peak returns to start. "
                       "A stop or failure leaves Z at its last position.")
            else:
                moves = self.original
                if self.points:
                    moves = line_steps(self.points, self.scale.value())
                if self.direction:
                    axis, sign = self.direction
                    distance = self.distance.value()
                    moves = tuple((axis, sign * min(10, distance-i)) for i in range(0, distance, 10))
                pix, extent = preview(trace(moves, 20000) if self.destination else trace(moves))
                self.canvas.setPixmap(pix)
                self.moves = moves
                duration = 5 if self.direction else 60
                msg = (f"{extent} relative to start. {sum(abs(n) for _, n in moves)} motor steps. "
                       f"Time limit {duration} s.")
        except ValueError as error:
            self.canvas.clear()
            msg = str(error)
        self.summary.setText(self.destination + msg)
        # Never squeeze the route to fit the desktop. Scroll the details on small
        # displays, keeping confirmation and cancellation outside the viewport.
        layout = self.content.layout()
        layout.invalidate()
        outer = self.layout().contentsMargins()
        width = max(360, layout.minimumSize().width())
        self.setMinimumWidth(max(396, width + outer.left() + outer.right()
                                 + self.scroll.verticalScrollBar().sizeHint().width()))
        height = max(layout.minimumSize().height(), layout.totalHeightForWidth(width))
        self.content.setMinimumSize(width, height)
        self.scroll.setMinimumHeight(min(160, height))
        self.enable()


class Supervisor(QObject):
    """Own only one travel worker. A missed UI heartbeat prevents further commands."""
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.host = panel.host
        self.active = None
        self.memory = None
        self.last_travel_reference = None
        self.focus = None
        self.smart = SmartGo(self)
        self.cancel_count = 0
        self.version = 0
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.heartbeat)

    def heartbeat(self):
        if not self.active:
            return
        if (not self.panel.isVisible() or self.host.isMinimized()
                or ((self.active.search or self.active.smart or self.active.line or self.active.axis_check) and self.view_key() != self.capture_area)):
            self.stop()
        else:
            self.active.pulse()

    def stop(self):
        self.cancel_count += 1
        self.smart.cancel()
        if self.active:
            self.active.stop()

    def remember(self, key, action, moves=()):
        self.memory = (key, action, moves, monotonic()+120)

    def last(self, key):
        if self.memory and self.memory[0] == key and monotonic() < self.memory[3]:
            return self.memory[1:3]
        return None, ()

    def view_key(self):
        frame = self.host.image_frame
        rect = frame.rect()
        origin = frame.mapToGlobal(rect.topLeft())
        return origin.x(), origin.y(), rect.width(), rect.height()

    def check_focus(self):
        key = self.view_key()
        try:
            value = focus_score(self.host.image_frame_manager.get_screenshot())
        except ValueError as error:
            return str(error)
        message = f"Centre sharpness {value:.2f}."
        if self.focus and self.focus[0] == key:
            message += f" Previous value {self.focus[1]:.2f}."
        self.focus = (key, value)
        return message + " Higher is sharper for the same field, exposure and objective."

    def action(self, action, key, points, current_key, confirm, *, check_after=False):
        scan = self.host.autoscan_tab
        stage = self.host.manual_tab
        if action == "focus":
            return self.check_focus()
        mc = scan.mc()
        if action != "path" and not scan._controller_ready():
            return "Connect the stage and verify the position first."
        if action == "autofocus" and not mc.supports_axis("Z"):
            return "No verified Z axis. Use Check focus to compare the view as you focus manually."
        _, previous = self.last(key)
        continuous = action == "continue"
        if action in ("repeat", "reverse", "continue") and not previous:
            return "No recent movement to repeat. Specify a direction first."
        if action in JOGS:
            mapping = self.panel.axes.active()
            from .motion_draft import resolve
            try:
                move, = resolve(self.host, "move_stage", (("direction", action),), mapping)
            except ValueError as exc:
                return str(exc)
            moves = move.chunks()
            axis, steps, speed = move.axis, move.amount, move.speed
            extra = "Then check the captured view locally. " if check_after else ""
            if not confirm(self.panel, "Confirm one jog",
                           f"Move {axis} by {steps:+d} steps at {speed:g} rev/s?\n"
                           f"{extra}Check clearance and axis orientation. Image motion can be reversed."):
                return "Jog cancelled."
            sweep = None
        else:
            direction = None
            moves = ()
            if action == "repeat":
                moves = previous
            if action == "reverse":
                moves = reverse_steps(previous)
            if continuous:
                axes = {(axis, 1 if n > 0 else -1) for axis, n in previous}
                if len(axes) != 1:
                    return "Please specify a single direction first."
                direction = axes.pop()
            plan = PlanDialog(self.panel, moves=moves, points=points, direction=direction,
                              z=action == "autofocus", connected=scan._controller_ready())
            if not plan.exec_() or not plan.run.isEnabled():
                return "Movement cancelled."
            moves, sweep, speed = plan.moves, plan.sweep, plan.speed.value()
        result = self.start(key, current_key, moves, speed, continuous, sweep)
        if check_after and self.active:
            self.active.check_after = self.panel.detector_key()
        return result

    def to_counts(self, key, args, current_key, permit=None):
        x, y, speed = args
        mc = self.host.autoscan_tab.mc()
        if not mc or key != current_key() or not self.panel.axes.active():
            return "Controller reference changed. No movement."
        dx, dy = x-mc.get_x(), y-mc.get_y()
        if not 0 < abs(dx)+abs(dy) <= 20000:
            return "Use a nonzero route within 20,000 steps."
        moves = chunks(dx, dy)
        if permit is None:
            plan = PlanDialog(self.panel, moves=moves, destination=f"Controller X {x}, Y {y}. X first. ")
            plan.speed.setValue(speed)
            generation, serial = self.panel.chat_generation, self.cancel_count
            if (not plan.exec_() or not plan.run.isEnabled() or generation != self.panel.chat_generation
                    or serial != self.cancel_count):
                return "Route cancelled."
            speed = plan.speed.value()
        return self.start(key, current_key, moves, speed, destination=("Controller target", x, y, 0),
                          spoken=permit is not None, permit=permit)

    def revisit(self, key, number, current_key, spoken, smart_requested=False, *, permit=None):
        from .scan_memory import return_target
        scan = self.host.autoscan_tab
        try:
            (x, y), (dx, dy) = return_target(scan, number)
        except ValueError as error:
            return str(error)
        label = f"Candidate {number}" if number else "Scan start"
        field = reference(scan, number) if number and (not spoken or permit is not None and smart_requested) else None
        remaining = 20000 - abs(dx) - abs(dy)
        if remaining < 0:
            return "Return exceeds 20,000 steps. Reposition closer under manual supervision."
        if smart_requested and not field:
            return "No saved field available for Smart Go. No motion."
        if not dx and not dy:
            if smart_requested:
                self.smart.begin(Check(number, field, remaining), permit=permit)
                return "Counts match. Comparing live images locally with the saved field."
            return f"Controller counts match {label}, X {x}, Y {y}. Optical position unverified."
        moves = chunks(dx, dy)
        smart = None
        if spoken:
            if permit is None and not self.panel.returns.allowed(scan):
                return "Voice returns expired. Review the move on screen."
            speed = .1
        else:
            plan = PlanDialog(self.panel, moves=moves, smart_option=bool(field),
                              destination=f"{label} · X {x}, Y {y}. X first, then Y. ")
            plan.smart_go.setChecked(smart_requested)
            generation, serial = self.panel.chat_generation, self.cancel_count
            if (not plan.exec_() or not plan.run.isEnabled() or serial != self.cancel_count
                    or generation != self.panel.chat_generation):
                return "Return cancelled."
            speed = plan.speed.value()
        if field and (smart_requested if spoken else plan.smart_go.isChecked()):
            if field.region != self.host.image_frame_manager.region():
                return "Smart Go needs the original overlay position and size. No motion."
            try:
                field.load()
            except Exception:
                return "Smart Go could not verify the original photo. No motion."
            smart = Check(number, field, remaining)
        return self.start(key, current_key, moves, speed, destination=(label, x, y, number),
                          spoken=spoken, smart=smart, permit=permit)

    def start(self, key, current_key, moves, speed, continuous=False, sweep=None, destination=None, spoken=False, search=None, probe=None, smart=None, permit=None, line=None, axis_check=None):
        scan, stage = self.host.autoscan_tab, self.host.manual_tab
        mc = scan.mc()
        if (not mc or not scan._controller_ready() or stage.has_active_motion() or
                scan.worker or scan.has_active_jogging() or self.active or key != current_key()):
            return "Stage changed. Movement cancelled."
        job = Travel(mc, moves, speed, continuous=continuous, sweep=sweep, returning=bool(destination),
                     search=search, probe=probe)
        job.voice_permit = permit
        job.line = line
        job.axis_check = axis_check
        job.reviewed_speed = speed
        job.destination = destination
        job.smart = smart
        job.chat_generation = self.panel.chat_generation
        job.spoken = spoken
        if not job.arm():
            return "Stage unavailable. Check the connection and axis capabilities."
        # Compare the original app reference even if the controller is reconnected
        # before the completion signal is processed. Never expose the token.
        job.start_connection = mc.connection_id
        self.smart.cancel()
        self.active = job
        self.last_travel_reference = None
        self.memory = None
        self.version += 1
        self.capture_area = self.view_key()
        stage.agent_running = True
        stage.set_scan_active(True)
        scan._set_jogging_enabled(False)
        scan.start_btn.setEnabled(False)
        job.capture.connect(self.capture)
        job.progress.connect(self.panel.live.setText)
        job.measured.connect(self.report_measurement)
        job.finished.connect(self.finished)
        self.timer.start()
        self.panel.live.setText("Focusing…" if sweep else "Stage moving…")
        self.panel.stop.setText("Stop motion")
        self.panel.stop.setEnabled(True)
        job.start()
        if search:
            bounds = []
            for axis, sign in search.targets:
                motor, direction = search.axes.command(axis, sign)
                bounds.append(f"{motor} {direction * search.limits[motor]:+d} max "
                              f"(up to {search.increments[motor]} steps at {search.speeds[motor]:g} rev/s)")
            return f"Finding {search.corner}. Use Stop or Esc. Reviewed travel " + " then ".join(bounds) + "."
        return "Moving. Use Stop or Esc to interrupt."

    def report_measurement(self, message):
        job = self.sender()
        if job is self.active and job.axis_check and not job.halt.is_set():
            self.panel.line("App", message)
            if message.startswith("Two frames agree. Positive X"):
                self.panel.native.speak_status(message)

    def capture(self):
        worker = self.sender()
        if worker is not self.active or worker.motion_cancelled():
            return
        try:
            if self.view_key() == self.capture_area and self.panel.isVisible() and not self.host.isMinimized():
                worker.frame = self.host.image_frame_manager.get_screenshot()
        except Exception:
            worker.frame = None
        finally:
            worker.ready.set()

    def finished(self):
        from .agent_actions import state_key
        job = self.active
        if job.ok and job.executed and job.start_connection is not None:
            self.last_travel_reference = (job.start_connection, job.revision)
        self.timer.stop()
        self.active = None
        self.panel.voice_motion.completed(job)
        if job.axis_check:
            axes = self.panel.axes.active()
            if job.ok and axes and self.panel.voice_motion.valid():
                self.panel.native.speak_status("Direction check complete. " + axes.describe())
            else:
                self.panel.native.speak_status("Direction check stopped. No new mapping applied.")
        stage, scan = self.host.manual_tab, self.host.autoscan_tab
        stage.agent_running = False
        stage.set_scan_active(False)
        if job.communication_failure:
            stage._set_controller_status(job.result + " " + getattr(job.mc, "last_failure", ""), "error")
        stage.show_coords()
        scan._set_jogging_enabled(True)
        scan.start_btn.setEnabled(True)
        if job.destination:
            label, x, y, number = job.destination
            if (job.ok and not job.halt.is_set() and job.mc is scan.mc() and job.mc.is_position_valid()
                    and job.mc.connection_id is job.start_connection and job.revision == job.mc.revision
                    and (job.mc.get_x(), job.mc.get_y()) == (x, y)):
                self.panel.last_visit = (state_key(self.host), number) if number else None
                job.result = f"Controller ready. Counts match {label} at X {x}, Y {y}. Optical position unverified."
                if job.spoken and self.panel.returns.binding and self.panel.hands_free.isChecked():
                    self.panel.returns.binding = (scan.scan_number, job.mc.connection_id, job.mc.revision)
            else:
                self.panel.returns.clear()
        elif job.smart:
            self.panel.returns.clear()
        elif not job.search and not job.axis_check and not job.probe and job.executed and not job.sweep and job.mc is scan.mc() and job.mc.is_position_valid():
            self.remember(state_key(self.host), "travel", job.moves if job.voice_packets() and job.moves else tuple(job.executed))
        if job.probe or job.search:
            self.panel.axes.finished(job, self.capture_area)
        elif getattr(job, "check_after", None) and job.ok and not job.halt.is_set():
            self.panel.schedule_check(job, self.capture_area)
        else:
            self.panel.announce(job.result)
        if hasattr(job, "reviewed_move"):
            self.panel.axes.measured(job, self.capture_area)
        elif job.chat_generation == self.panel.chat_generation:
            self.panel.session.record("travel_result", completed=job.ok,
                stop_requested=job.halt.is_set(), actual_motion="unverified",
                requested_boundary=job.search.corner if job.search else None,
                acknowledged_steps_by_axis={a: sum(n for axis, n in job.executed if axis == a)
                                            for a in "XYZ" if any(axis == a for axis, _ in job.executed)},
                communication_failure=job.communication_failure)
        if (job.smart and job.ok and not job.halt.is_set() and job.mc is scan.mc()
                and job.mc.is_position_valid() and job.mc.connection_id is job.start_connection
                and job.mc.revision == job.revision and job.chat_generation == self.panel.chat_generation
                and (not job.destination or (job.mc.get_x(), job.mc.get_y()) == job.destination[1:3])):
            self.panel.last_visit = (state_key(self.host), job.smart.number)
            self.panel.announce("Smart Go · comparing the settled view locally…")
            self.smart.begin(job.smart, permit=job.voice_permit)
        self.panel.refresh()
        job.deleteLater()
