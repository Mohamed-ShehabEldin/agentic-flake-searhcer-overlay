from PyQt5.QtWidgets import QWidget, QComboBox
from PyQt5.QtCore import Qt
from PyQt5 import uic
import serial.tools.list_ports
from collections import deque

from .motion_controller import MotionController, MotionWorker
from .paths import ui_path
from .ui_feedback import set_status

CONTINUOUS_STEPS = 100


class ManualTab(QWidget):
    def __init__(self):
        super().__init__()
        uic.loadUi(str(ui_path("manual_tab.ui")), self)

        self.motion_controller  = None
        self._current_worker    = None
        self._workers           = []   # strong refs — prevent GC while thread runs
        self._move_queue        = deque()
        self._worker_busy       = False
        self._continuous_active = False
        self._continuous_fn     = None
        self._held_keys         = set()
        self._arrows_running    = False
        self._scan_active       = False
        self.agent_running = False

        ports = [port.device for port in serial.tools.list_ports.comports()]
        self.combo_connect_M.addItems(ports)
        self.stage_rate = QComboBox(self)
        self.stage_rate.setAccessibleName("Stage baud rate")
        from .motion_controller import stage_baud
        try:
            default_rate = f"{stage_baud():,} baud · launcher"
        except ValueError:
            default_rate = "Invalid launcher rate"
        self.stage_rate.addItem(default_rate, None)
        self.stage_rate.addItem("250,000 baud", 250000)
        self.stage_rate.addItem("2,000,000 baud", 2000000)
        self.stage_rate.setToolTip("For Stage and Agent in this window. Match your firmware before connecting.")
        self.connection_layout.insertWidget(1, self.stage_rate)
        self.stage_rate.hide()
        self.push_connect_M.clicked.connect(self.connect_M_device)
        self.disconnect_M_btn.clicked.connect(self.disconnect_M_device)

        # Boundary searches have their own default until an operator sets a
        # Stage pitch. This keeps manual Step and direction probes independent.
        for box in (self.x_angle_bx, self.y_angle_bx):
            box.valueChanged.connect(lambda _, b=box: b.setProperty("stepEdited", True))
            box.editingFinished.connect(lambda b=box: b.setProperty("stepEdited", True))

        # single-step buttons
        self.xp.pressed.connect(self.xpf)
        self.xm.pressed.connect(self.xmf)
        self.yp.pressed.connect(self.ypf)
        self.ym.pressed.connect(self.ymf)
        self.zp.pressed.connect(self.zpf)
        self.zm.pressed.connect(self.zmf)

        # held buttons — continuous while pressed, stop on release
        self.xpp.pressed.connect(lambda: self._start_continuous('x',  CONTINUOUS_STEPS, self.x_speed_bx))
        self.xmm.pressed.connect(lambda: self._start_continuous('x', -CONTINUOUS_STEPS, self.x_speed_bx))
        self.ypp.pressed.connect(lambda: self._start_continuous('y',  CONTINUOUS_STEPS, self.y_speed_bx))
        self.ymm.pressed.connect(lambda: self._start_continuous('y', -CONTINUOUS_STEPS, self.y_speed_bx))
        self.zpp.pressed.connect(lambda: self._start_continuous('z',  CONTINUOUS_STEPS, self.z_speed_bx))
        self.zmm.pressed.connect(lambda: self._start_continuous('z', -CONTINUOUS_STEPS, self.z_speed_bx))

        self.xpp.released.connect(self._stop_continuous)
        self.xmm.released.connect(self._stop_continuous)
        self.ypp.released.connect(self._stop_continuous)
        self.ymm.released.connect(self._stop_continuous)
        self.zpp.released.connect(self._stop_continuous)
        self.zmm.released.connect(self._stop_continuous)

        # move-to absolute position
        self.move_to_x_btn.clicked.connect(self.move_to_x)
        self.move_to_y_btn.clicked.connect(self.move_to_y)
        self.move_to_z_btn.clicked.connect(self.move_to_z)

        self.setFocusPolicy(Qt.StrongFocus)
        self._refresh_axis_controls()
        self._refresh_connection_controls()
        self.show_coords()

    def _supports_axis(self, axis):
        if self.motion_controller is not None:
            return self.motion_controller.supports_axis(axis)
        return MotionController.DEFAULT_CAPABILITIES.supports_axis(axis)

    def _axis_widgets(self, axis):
        return {
            'X': (
                self.xp, self.xm, self.xpp, self.xmm,
                self.move_to_x_btn, self.move_to_x_spinbx,
                self.x_speed_bx, self.x_angle_bx,
            ),
            'Y': (
                self.yp, self.ym, self.ypp, self.ymm,
                self.move_to_y_btn, self.move_to_y_spinbx,
                self.y_speed_bx, self.y_angle_bx,
            ),
            'Z': (
                self.zp, self.zm, self.zpp, self.zmm,
                self.move_to_z_btn, self.move_to_z_spinbx,
                self.z_speed_bx, self.z_angle_bx,
            ),
        }[axis]

    def _refresh_axis_controls(self):
        for axis in ('X', 'Y', 'Z'):
            supported = self._supports_axis(axis)
            enabled = supported and not self._scan_active
            tooltip = "" if supported else f"{axis} axis unavailable in controller firmware."
            for widget in self._axis_widgets(axis):
                widget.setEnabled(enabled)
                widget.setToolTip(tooltip)
        z_supported = self._supports_axis('Z')
        self.z_capability_note.setVisible(not z_supported)
        self.z_capability_note.setText(
            "" if z_supported else "Z unavailable — current controller firmware supports X/Y only."
        )
        self.arrows_ctrl_chkBx.setEnabled(
            not self._scan_active and (self._supports_axis('X') or self._supports_axis('Y'))
        )

    def _controller_connected(self):
        return self.motion_controller is not None and self.motion_controller.is_connected()

    def _refresh_connection_controls(self):
        connected = self._controller_connected()
        available = not self._scan_active and not getattr(self, "_checking_port", False)
        self.stage_rate.setEnabled(not connected and available)
        self.combo_connect_M.setEnabled(available)
        self.push_connect_M.setEnabled(available)
        self.push_connect_M.setText("Reconnect" if connected else "Connect")
        self.disconnect_M_btn.setEnabled(connected)

    def _set_controller_status(self, text, state="neutral"):
        set_status(self.MController_status, text, state)

    def set_scan_active(self, active):
        self._scan_active = active
        self._refresh_axis_controls()
        self._refresh_connection_controls()

    def has_active_motion(self):
        return bool(
            self.agent_running or self._workers or self._move_queue or self._worker_busy
            or self._continuous_active or self._arrows_running
        )

    def _controller_ready(self):
        mc = self.motion_controller
        return mc is not None and mc.is_connected() and mc.is_position_valid()

    def _require_controller(self, axis=None):
        if self._scan_active:
            self._set_controller_status("Auto scan owns stage", "busy")
            return None
        if not self._controller_ready():
            failure = getattr(self.motion_controller, "last_failure", "")
            if failure:
                self._set_controller_status(f"Motion error — {failure}", "error")
            else:
                self._set_controller_status("Connect stage first — position unknown", "unknown")
            self.show_coords()
            return None
        if axis is not None and not self.motion_controller.supports_axis(axis):
            self._set_controller_status(
                f"{axis.upper()} axis unavailable in controller firmware", "warning"
            )
            return None
        return self.motion_controller


    ######## arrow key control ########

    def keyPressEvent(self, event):
        if not self.arrows_ctrl_chkBx.isChecked() or event.isAutoRepeat():
            return super().keyPressEvent(event)
        if not self._controller_ready() or self._scan_active:
            return super().keyPressEvent(event)
        key = event.key()
        if key in (Qt.Key_Right, Qt.Key_Left, Qt.Key_Up, Qt.Key_Down):
            self._held_keys.add(key)
            if not self._arrows_running:
                self._arrows_running = True
                self._fire_arrows()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if not self.arrows_ctrl_chkBx.isChecked() or event.isAutoRepeat():
            return super().keyReleaseEvent(event)
        key = event.key()
        if key in (Qt.Key_Right, Qt.Key_Left, Qt.Key_Up, Qt.Key_Down):
            self._held_keys.discard(key)
            if not self._held_keys:
                self._arrows_running = False
        else:
            super().keyReleaseEvent(event)

    def _arrow_fn(self):
        mc = self.motion_controller
        if mc is None or not mc.is_connected() or not mc.is_position_valid():
            return
        x_steps = 0
        y_steps = 0
        if Qt.Key_Right in self._held_keys: x_steps += CONTINUOUS_STEPS
        if Qt.Key_Left  in self._held_keys: x_steps -= CONTINUOUS_STEPS
        if Qt.Key_Up    in self._held_keys: y_steps += CONTINUOUS_STEPS
        if Qt.Key_Down  in self._held_keys: y_steps -= CONTINUOUS_STEPS
        if x_steps != 0 and mc.supports_axis('X'):
            mc.move_x(x_steps, speed=self.x_speed_bx.value(), owner=self)
        if y_steps != 0 and mc.supports_axis('Y'):
            mc.move_y(y_steps, speed=self.y_speed_bx.value(), owner=self)

    def _fire_arrows(self):
        if not self._arrows_running or not self._held_keys:
            self._arrows_running = False
            return
        mc = self.motion_controller
        if mc is None or not mc.is_connected() or not mc.is_position_valid():
            self._arrows_running = False
            return
        worker = MotionWorker(self._arrow_fn)
        self._workers.append(worker)
        worker.done.connect(self._on_arrows_done)
        worker.failed.connect(self._on_motion_failed)
        worker.finished.connect(lambda w=worker: self._workers.remove(w) if w in self._workers else None)
        worker.start()

    def _on_arrows_done(self):
        if self.sender() and self.sender().cancelled.is_set():
            self.show_coords()
            return
        if self._arrows_running and self._held_keys:
            self._fire_arrows()
        else:
            self._arrows_running = False
            self.show_coords()

    ######## connection ########

    def connect_M_device(self):
        if self._scan_active:
            self._set_controller_status("Auto scan owns stage; use Disconnect for safety", "busy")
            return
        if getattr(self, "_checking_port", False):
            return

        comPort = self.combo_connect_M.currentText()
        if not comPort:
            self._set_controller_status("No serial port selected", "warning")
            return
        if self.has_active_motion():
            self._set_controller_status("Wait for current motion before reconnecting", "warning")
            return
        if self.motion_controller:
            self.motion_controller.disconnect()
        from .agent_port import verified_controller
        rate = self.stage_rate.currentData()
        from .port_check import check_one
        agent = getattr(self.window(), "agent", None)
        if agent and hasattr(agent, "voice_motion"):
            agent.voice_motion.connection_result = None
        self._checking_port = True
        self._set_controller_status(f"Checking {comPort} firmware…", "busy")
        try:
            result = check_one(self, comPort, verified_controller, rate)
        finally:
            self._checking_port = False
        if not result:
            self._set_controller_status(f"Could not check {comPort}. Position unknown.", "error")
            return
        self.motion_controller = result
        if not self.motion_controller.is_connected():
            print(f"Failed to connect on {comPort}!")
            reason = getattr(self.motion_controller, "connection_problem", "") or "Firmware greeting failed."
            self._set_controller_status(reason + " Position unknown.", "error")
            self._refresh_axis_controls()
            self._refresh_connection_controls()
            self.show_coords()
            return
        print(f"Connected on {comPort}")
        rate = getattr(self.motion_controller, "connection_baud", None)
        self._set_controller_status(f"Verified · {comPort} · {rate:,} baud" if rate else "Connected", "connected")
        self._refresh_axis_controls()
        self._refresh_connection_controls()
        self.show_coords()

    def disconnect_M_device(self):
        if self.motion_controller is not None:
            self.motion_controller.disconnect()
        state = "unknown" if self._scan_active else "neutral"
        message = (
            "Disconnected — scan stopping; position unknown"
            if self._scan_active
            else "Disconnected — position unknown"
        )
        self._set_controller_status(message, state)
        self._refresh_axis_controls()
        self._refresh_connection_controls()
        self.show_coords()


    ######## worker helper ########

    def _run(self, fn):
        self._move_queue.append(fn)
        self._dispatch()

    def _dispatch(self):
        if self._worker_busy or not self._move_queue:
            return
        fn = self._move_queue.popleft()
        self._worker_busy = True
        worker = MotionWorker(fn)
        self._workers.append(worker)
        worker.done.connect(self._on_move_done)
        worker.failed.connect(self._on_motion_failed)
        worker.finished.connect(lambda w=worker: self._workers.remove(w) if w in self._workers else None)
        self._current_worker = worker
        worker.start()

    def _on_move_done(self):
        self._worker_busy = False
        self.show_coords()
        self._dispatch()


    ######## continuous (held) motion ########

    def _start_continuous(self, axis, steps, speed_bx):
        mc = self._require_controller(axis)
        if mc is None:
            return
        speed = speed_bx.value()
        self._continuous_active = True
        move_fn = {'x': mc.move_x, 'y': mc.move_y, 'z': mc.move_z}[axis]
        self._continuous_fn = lambda: move_fn(steps, speed=speed, owner=self)
        self._fire_continuous()

    def _fire_continuous(self):
        if not self._continuous_active:
            return
        if not self._controller_ready() or self._scan_active:
            self._continuous_active = False
            return
        worker = MotionWorker(self._continuous_fn)
        self._workers.append(worker)
        worker.done.connect(self._on_continuous_done)
        worker.failed.connect(self._on_motion_failed)
        worker.finished.connect(lambda w=worker: self._workers.remove(w) if w in self._workers else None)
        self._current_worker = worker
        worker.start()

    def _on_continuous_done(self):
        if self.sender() and self.sender().cancelled.is_set():
            self.show_coords()
            return
        if self._continuous_active:
            self._fire_continuous()
        else:
            self.show_coords()

    def hideEvent(self, event):
        # A hidden tab can miss the key or button release.
        if self._continuous_active or self._arrows_running:
            self.stop_jogs()
        super().hideEvent(event)

    def stop_jogs(self):
        MotionWorker.stop_jogs(self)
        self._held_keys.clear()
        self._arrows_running = False

    def _stop_continuous(self):
        self._continuous_active = False

    def _on_motion_failed(self, message):
        self._continuous_active = False
        self._arrows_running = False
        self._held_keys.clear()
        self._move_queue.clear()
        failure = getattr(self.motion_controller, "last_failure", "")
        self._set_controller_status(f"Motion error — {failure or message}", "error")
        self.show_coords()


    ######## single-step motion ########

    def xpf(self):
        mc = self._require_controller('X')
        if mc is None:
            return
        speed, steps = self.x_speed_bx.value(), self.x_angle_bx.value()
        self._run(lambda: mc.move_x(steps, speed=speed, owner=self))

    def xmf(self):
        mc = self._require_controller('X')
        if mc is None:
            return
        speed, steps = self.x_speed_bx.value(), self.x_angle_bx.value()
        self._run(lambda: mc.move_x(-steps, speed=speed, owner=self))

    def ypf(self):
        mc = self._require_controller('Y')
        if mc is None:
            return
        speed, steps = self.y_speed_bx.value(), self.y_angle_bx.value()
        self._run(lambda: mc.move_y(steps, speed=speed, owner=self))

    def ymf(self):
        mc = self._require_controller('Y')
        if mc is None:
            return
        speed, steps = self.y_speed_bx.value(), self.y_angle_bx.value()
        self._run(lambda: mc.move_y(-steps, speed=speed, owner=self))

    def zpf(self):
        mc = self._require_controller('Z')
        if mc is None:
            return
        speed, steps = self.z_speed_bx.value(), self.z_angle_bx.value()
        self._run(lambda: mc.move_z(steps, speed=speed, owner=self))

    def zmf(self):
        mc = self._require_controller('Z')
        if mc is None:
            return
        speed, steps = self.z_speed_bx.value(), self.z_angle_bx.value()
        self._run(lambda: mc.move_z(-steps, speed=speed, owner=self))

    def move_to_x(self):
        mc = self._require_controller('X')
        if mc is None:
            return
        steps = self.move_to_x_spinbx.value() - mc.get_x()
        if steps != 0:
            speed = self.x_speed_bx.value()
            self._run(lambda: mc.move_x(steps, speed=speed, owner=self))

    def move_to_y(self):
        mc = self._require_controller('Y')
        if mc is None:
            return
        steps = self.move_to_y_spinbx.value() - mc.get_y()
        if steps != 0:
            speed = self.y_speed_bx.value()
            self._run(lambda: mc.move_y(steps, speed=speed, owner=self))

    def move_to_z(self):
        mc = self._require_controller('Z')
        if mc is None:
            return
        steps = self.move_to_z_spinbx.value() - mc.get_z()
        if steps != 0:
            speed = self.z_speed_bx.value()
            self._run(lambda: mc.move_z(steps, speed=speed, owner=self))

    def show_coords(self):
        mc = self.motion_controller
        if mc is None:
            z = "?" if self._supports_axis('Z') else "unavailable"
            set_status(self.coord_display, f"X: ?, Y: ?, Z: {z} — not connected", "unknown")
        elif not mc.is_position_valid():
            self._refresh_connection_controls()
            z = "?" if mc.supports_axis('Z') else "unavailable"
            set_status(self.coord_display, f"X: ?, Y: ?, Z: {z} — POSITION UNKNOWN", "unknown")
        else:
            z = mc.get_z() if mc.supports_axis('Z') else "unavailable"
            set_status(self.coord_display, f"X: {mc.get_x()}, Y: {mc.get_y()}, Z: {z}", "connected")
