"""Local review of proposed actions. Only validated coordinates may enter a path preview."""
from pathlib import Path
import re

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QComboBox, QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
                             QLabel, QMessageBox, QPushButton, QSpinBox)

from .motion_draft import stage_settings, stage_values
from .agent_port import ports, verified_controller
from .agent import CHECK_JOGS, JOGS, STARTERS, starter_path
from .library import public_label, catalog, display_name, model_files

LABELS = {
    "alerts_voice": "Enable voice and chat alerts", "alerts_chat": "Enable chat alerts",
    "alerts_off": "Turn off flake alerts",
    "visit": "Review return to candidate…", "origin": "Review return to scan start…",
    "smart_edge": "Smart scan by edge…", "smart_base": "Smart zigzag by full frame…",
    "seek_edge": "Find chip edge…", "seek_base": "Find a full base frame…",
    "diagnose": "Recheck missed flake locally", "connect": "Find and check stage port…", "scan": "Regular grid setup…",
    "vision": "Preview image for AI…", "inspect": "Check view locally",
    "colour": "Choose colour training photos…", "neural": "Choose neural training photos…",
    "local_pick": "Load selected local detector",
    "review": "Resume training review…", "load": "Choose primary model…",
    "second": "Choose second model…", "stop": "Request stop",
    "path": "Preview stage path…", "continue": "Continue movement…",
    "repeat": "Repeat movement…", "reverse": "Retrace last movement…",
    "focus": "Check focus locally", "autofocus": "Review Z focus sweep…",
    "slower": "Reduce both speeds by 20%",
}
LABELS.update({key: f"Move {direction} and check…" for key, direction in CHECK_JOGS.items()})
LABELS.update({key: f"Load {label}" for key, label in STARTERS.items()})
LABELS.update({key: f"Review {key} jog…" for key in JOGS})


def confirm(parent, title, text):
    box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.Ok | QMessageBox.Cancel, parent)
    box.setTextFormat(Qt.PlainText)
    box.setDefaultButton(QMessageBox.Cancel)
    return box.exec_() == QMessageBox.Ok


def snapshot(window):
    scan = window.autoscan_tab
    mc = scan.mc()
    ready = bool(mc and mc.is_connected() and mc.is_position_valid())
    pipeline = scan.worker.pipeline if scan.worker else window.A_Eye_Tab.pipeline
    # No paths, custom model names, raw exceptions or images in ordinary requests.
    models = []
    for path in (pipeline.active_path, pipeline.second_path):
        if path:
            models.append(public_label(path))
    data = dict(stage="ready" if ready else "disconnected or position unknown",
                models=models, scan=scan.scan_counts.copy())
    data["stage_jog_settings"] = stage_settings(window)
    if scan.trial_report:
        data["last_trial"] = scan.trial_report
    if ready:
        data["acknowledged_position_steps"] = data["motor_steps"] = [mc.get_x(), mc.get_y()]
        data["z_supported"] = mc.supports_axis("Z")
        if data["z_supported"]:
            data["motor_steps"].append(mc.get_z())
    travel = getattr(getattr(window, "agent", None), "travel", None)
    if travel:
        action, moves = travel.last(state_key(window))
        if action:
            data["recent_action"] = action
            if moves:
                data["recent_xy_displacement"] = [sum(n for a, n in moves if a == axis) for axis in "XY"]
    if getattr(window.agent, "training_summary", None):
        data["training_review"] = window.agent.training_summary
    worker = scan.worker
    source = window.A_Eye_Tab
    data["detector_settings"] = dict(
        ratio=worker.ratio if worker else source.ratio_spin.value(),
        radius=worker.radius if worker else source.radius_spin.value())
    data["overlay_size_px"] = list(window.image_frame_manager.region()[2:])
    data["motion_active"] = bool(travel and travel.active)
    if scan.row_counts:
        index = next(reversed(scan.row_counts))
        data["last_sampled_pass"] = dict(index=index, **scan.row_counts[index])
    if worker:
        data["fast_axis"] = worker.fast_axis
        data["fast_and_slow_rev_s"] = worker.speeds()
        run = scan.journal.read(scan.scan_counts)
        if run:
            data["elapsed_seconds"] = int(run.seconds)
        details = dict(coordinates="view" if worker.axes else "motor",
                       first_axis=worker.fast_axis, zigzag=worker.zigzag,
                       first_pass_step=worker.fast_angle, between_passes_step=worker.slow_angle,
                       max_passes=worker.slow_n, max_fields_per_pass=worker.fast_n)
        if worker.route:
            plan = worker.route.original
            details.update(boundary=plan.mode, empty_frames=plan.gap if plan.mode == "base" else None,
                           x_limit=plan.width, y_limit=plan.height, framing=bool(plan.overlap), overlap=plan.overlap)
        data["active_plan"] = details
    return data


def state_key(window):
    """Bind proposals to the exact scan, stage and detector configuration."""
    scan = window.autoscan_tab
    worker = scan.worker
    mc = scan.mc()
    pipeline = window.A_Eye_Tab.pipeline
    position = None
    if not worker and mc and mc.is_position_valid():
        position = (mc.get_x(), mc.get_y(), mc.get_z(), mc.revision)
    return (scan.scan_number, worker, worker.speeds() if worker else None, mc, position,
            pipeline.active_path, pipeline.second_path, window.agent.travel.version,
            getattr(mc, "connection_id", None), window.agent.axes.active(),
            window.agent.travel.view_key(), window.agent.detector_key(), stage_values(window))


class ScanPlan(QDialog):
    def __init__(self, parent, scan, draft=None, detector_name=None):
        super().__init__(parent)
        self.setWindowTitle("Review a new scan")
        self.scan = scan
        self.draft = draft
        layout = QFormLayout(self)
        self.fields = []
        for axis in "xy":
            row = QHBoxLayout()
            for field, low, high, initial, suffix in [
                ("multible", 1, 100, 2, " fields"), ("angle_bx", 1, 6000, 6000, " steps"),
                ("speed_bx", 0.008, 0.4, 0.1, " rev/s")
            ]:
                target = getattr(scan, f"{axis}_{field}")
                control = QDoubleSpinBox() if field == "speed_bx" else QSpinBox()
                if field == "speed_bx":
                    control.setDecimals(3)
                    control.setSingleStep(0.01)
                control.setRange(low, high)
                if not draft and field != "multible" and hasattr(parent, "host"):
                    initial = getattr(parent.host.manual_tab, f"{axis}_{field}").value()
                    if field == "angle_bx":
                        initial = int(initial)
                control.setValue(initial)
                control.setSuffix(suffix)
                row.addWidget(control)
                self.fields.append((target, control))
            layout.addRow(axis.upper(), row)
        self.vertical = QCheckBox("Vertical first · scan columns")
        self.vertical.setChecked(bool(draft and draft.vertical))
        layout.addRow(self.vertical)
        self.zigzag = QCheckBox("Zigzag")
        self.zigzag.setChecked(True)
        layout.addRow(self.zigzag)
        self.travel = QLabel()
        layout.addRow(self.travel)
        for _, control in self.fields:
            control.valueChanged.connect(self.update_travel)
        self.zigzag.toggled.connect(self.update_travel)
        self.update_travel()
        pipeline = scan.a_eye_tab.pipeline
        names = ([detector_name] if detector_name else
                 [display_name(p) for p in (pipeline.active_path, pipeline.second_path) if p])
        from .scan_files import LABELS, ALL
        mandatory = not names or bool(draft and (draft.photos_only or draft.trial_only))
        self.saving = QComboBox()
        for key, text in LABELS.items():
            self.saving.addItem(text, key)
        choice = ALL if mandatory else draft.saving if draft else scan.saving_mode()
        self.saving.setCurrentIndex(self.saving.findData(choice))
        self.saving.setEnabled(not mandatory)
        layout.addRow("Save", self.saving)
        info = QLabel(" + ".join(names) or "No detector loaded")
        info.setTextFormat(Qt.PlainText)
        info.setWordWrap(True)
        layout.addRow(info)
        self.folder = QPushButton("Choose output folder…")
        self.folder.clicked.connect(self.choose)
        self.destination = None
        layout.addRow(self.folder)
        layout.addRow(QLabel("Check travel and clearance. Keep the power disconnect accessible."))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.start = buttons.button(QDialogButtonBox.Ok)
        self.start.setText("Start scan")
        self.start.setEnabled(False)
        if draft:
            self.setWindowTitle("Edit scan plan")
            for (_, control), value in zip(self.fields, draft.values()):
                control.setValue(value)
            self.zigzag.setChecked(draft.zigzag)
            if draft.mode == "base":
                self.zigzag.hide()
                self.fields[5][1].hide()
                self.fields[2][1].valueChanged.connect(self.fields[5][1].setValue)
                for index in (0, 3):
                    control = self.fields[index][1]
                    if draft.smart:
                        control.hide()
                    else:
                        control.setMaximum(2)
            self.update_travel()
            self.destination = str(draft.destination)
            self.folder.setText("Change output folder…")
            self.folder.setToolTip(self.destination)
            self.start.setText("Update plan")
            self.start.setEnabled(True)
        self.start.setAutoDefault(False)
        buttons.button(QDialogButtonBox.Cancel).setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "Save frames here")
        if path:
            self.destination = path
            self.folder.setText(Path(path).name or path)
            self.folder.setToolTip(path)
            self.start.setEnabled(True)

    def update_travel(self):
        nx, dx, _, ny, dy, _ = [c.value() for _, c in self.fields]
        if self.draft:
            dx = -dx if self.draft.step_x < 0 else dx
            dy = -dy if self.draft.step_y < 0 else dy
            if self.draft.smart:
                self.travel.setText(f"Smart zigzag · X {dx:+}, Y {dy} steps · Shared speed")
                return
        self.travel.setText(f"{nx*ny} positions · Planned travel from start X 0…{(nx-1)*dx:+}, Y 0…{(ny-1)*dy:+} steps")

    def preference(self):
        from .scan_files import preference
        if self.draft and not self.saving.isEnabled():
            return self.draft.save_all
        return preference(self.saving.currentData())

    def run_scan(self):
        if not self.destination:
            return
        for target, control in self.fields:
            target.setValue(control.value())
        (self.scan.fast_y_rad if self.vertical.isChecked() else self.scan.fast_x_rad).setChecked(True)
        self.scan.zigizag_chkbx.setChecked(self.zigzag.isChecked())
        {True: self.scan.save_all_rad, False: self.scan.save_relevant_rad,
         None: self.scan.save_mixed_rad}[self.preference()].setChecked(True)
        self.scan.saving_folder_lineEdit.setText(self.destination)
        self.scan.start_scan()


def apply_action(panel, action, key, points=(), number=0, spoken=False, *, still_current=None, select_ports=False,
                 requested_port=None, automatic_only=False, remember=False):
    window = panel.host
    scan, stage, find = window.autoscan_tab, window.manual_tab, window.A_Eye_Tab

    def unchanged():
        return key == state_key(window) and (still_current is None or still_current())

    if action not in LABELS or not unchanged():
        return "Settings changed. Ask again."
    if action == "stop":
        panel.stop_scan()
        return
    if action == "slower":
        worker = scan.worker
        if not worker or not worker.isRunning() or not scan._controller_ready():
            return "No active scan with a valid stage position."
        if worker.reduce_speed(key[2]):
            panel.travel.remember(state_key(window), "slower")
            fast, slow = worker.speeds()
            return f"Next moves use {fast:g} and {slow:g} rev/s on the fast and slow axes. This scan only."
        return "Cannot reduce the speed further or the scan is stopping."
    if scan.worker or stage.has_active_motion() or scan.has_active_jogging():
        return "Stage busy. Wait for motion to finish."
    if find.worker and find.worker.isRunning():
        return "Wait for the current image check."
    if action == "connect":
        if getattr(stage, "_checking_port", False):
            return "Already checking the stage port."
        if stage._controller_connected():
            return "Stage already connected. Disconnect in Stage before testing another port."
        choices = ports()
        if not choices:
            return "No ports detected. Check USB cable and driver, then try again."
        from .motion_controller import stage_baud
        try:
            override = stage.stage_rate.currentData()
            baud = override or stage_baud()
        except ValueError as exc:
            return str(exc)
        reserved = None
        if select_ports:
            from .port_check import PortCheck, remember_port
            generation = panel.travel.cancel_count
            dialog = PortCheck(panel, choices, baud, lambda: (
                generation == panel.travel.cancel_count and stage.stage_rate.currentData() == override and unchanged()))
            dialog.rate_override = override
            try:
                matched = panel.voice_motion.level.currentIndex() == 1 and dialog.match_saved(requested_port)
                if not matched and (automatic_only or requested_port):
                    if requested_port:
                        return "That port is unavailable. No connection attempted."
                    names = [name for name in choices.values() if re.fullmatch(r"COM[1-9]\d*", name)]
                    if names and len(names) <= 5:
                        return ("No unique saved USB identity. Available ports include " + ", ".join(names)
                                + ". If idle and reset-safe, say the stage COM number.")
                    return "No unique saved USB identity. Choose an idle, reset-safe port in Stage."
                if not (dialog.run_inline(panel, stage) if matched else dialog.exec_()):
                    return "Connection cancelled."
                mc = dialog.controller
                if not mc:
                    failure = " ".join(dialog.failures) or "No port verified."
                    stage._set_controller_status(failure + " Position unknown.", "error")
                    return failure
                port = mc.com_port
                if remember and requested_port == port:
                    reserved = dialog.selected_signature
            finally:
                dialog.deleteLater()
        else:
            name, ok = QInputDialog.getItem(panel, "Identify controller",
                "Select the stage port. Opening it may reset the board.\n"
                f"Check the firmware greeting at {baud:,} baud for 4 seconds. No commands sent.",
                list(choices), 0, False)
            if not ok or not unchanged():
                return "Connection cancelled."
            port = choices[name]
            # Don't attach a serial device until the expected firmware identifies itself.
            from .port_check import check_one
            mc = check_one(panel, port, verified_controller, override)
            if mc is None:
                return f"Could not check {port} at {baud:,} baud."
        if not mc.is_connected():
            return getattr(mc, "connection_problem", "") or "Could not verify the stage controller."
        if not unchanged():
            mc.disconnect()
            return "Stage changed. Connection cancelled."
        stage.motion_controller = mc
        combo = stage.combo_connect_M
        if combo.findText(port) < 0:
            combo.addItem(port)
        combo.setCurrentText(port)
        stage._set_controller_status(f"Verified firmware · {port} · {baud:,} baud", "connected")
        stage._refresh_axis_controls()
        stage.z_axis_group.setVisible(window.expert.isChecked() or mc.supports_axis("Z"))
        stage._refresh_connection_controls()
        stage.show_coords()
        result = "Firmware greeting verified. Coordinates start at zero. No motion tested."
        if select_ports:
            result += f" Connected on {port}."
        if remember:
            if reserved:
                try:
                    remember_port(reserved)
                    return result + f" {port} saved for connect requests. Say forget stage port before reusing it."
                except OSError:
                    pass
            return result + " Could not save that port."
        return result
    if action in ("visit", "origin"):
        return panel.travel.revisit(key, number, lambda: state_key(window), spoken)
    if action in ("seek_edge", "seek_base"):
        draft = panel.scan_chat.fresh()
        return scan.smart_scan(action.split("_")[1], True, draft=draft, still_valid=unchanged)
    if action in CHECK_JOGS:
        if find.pipeline._model is None:
            return "Choose a flake detector before moving and checking."
        return panel.travel.action(CHECK_JOGS[action], key, (), lambda: state_key(window),
                                   confirm, check_after=True)
    if action in JOGS or action in ("path", "continue", "repeat", "reverse", "focus", "autofocus"):
        return panel.travel.action(action, key, points, lambda: state_key(window), confirm)
    if action == "scan":
        if not scan._controller_ready():
            return "Connect the stage and confirm its position first."
        plan = ScanPlan(panel, scan)
        if plan.exec_() and unchanged() and scan._controller_ready():
            plan.run_scan()
            return scan.scan_info.text()
        return "Scan cancelled."
    if action in ("colour", "neural", "review"):
        train = window.ai_tab
        if train.worker and train.worker.isRunning():
            return "Training is busy."
        if action != "review":
            train.training_method.setCurrentIndex(int(action == "neural"))
        train.requested_target = panel.lab.target if action != "review" else ""
        try:
            train.review(action != "review")
        finally:
            train.requested_target = ""
        return "Review closed."
    if action == "diagnose":
        return panel.recheck()
    if action in ("inspect", "vision"):
        return panel.capture(action == "vision")
    if action == "local_pick":
        path = panel.lab.selected
        if path is None or path not in model_files():
            return "The model list changed. Ask for the list again."
    elif action in STARTERS:
        path = starter_path(action)
    else:
        entries = list(catalog(model_files()))
        choice, ok = QInputDialog.getItem(panel, "Choose a trusted detector", "Model",
            [name for name, _ in entries] + ["Browse…"], 0, False)
        if not ok:
            return "Selection cancelled."
        if choice == "Browse…":
            path, _ = QFileDialog.getOpenFileName(panel, "Trusted model", "", "Models (*.flake.json *.h5)")
            if not path:
                return "Selection cancelled."
        else:
            path = dict(entries)[choice]
    if not unchanged():
        return "Selection changed. Try again."
    find.select_model(path, second=action == "second")
    return find.info.text()
