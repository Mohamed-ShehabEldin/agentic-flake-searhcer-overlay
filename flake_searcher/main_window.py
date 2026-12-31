from PyQt5.QtWidgets import QPushButton, QBoxLayout, QToolButton, QShortcut, QApplication, QCheckBox, QMainWindow, QStyle, QTabBar, QTabWidget
from PyQt5 import uic
from PyQt5.QtGui import QKeySequence
import sys
from PyQt5.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer

from .window_interaction_handler import WindowInteractionHandler

from .agent_tab import AgentTab
from .manual_tab import ManualTab
from .training_tab import TrainingAiTab
from .autoscan_tab import AutoScan
from .a_eye_tab import A_Eye_Tab

from .image_frame_manager import ImageFrameManager
from .paths import ui_path


INITIAL_CAPTURE_FRAME_SIZE = QSize(621, 611)
MIN_CAPTURE_FRAME_SIZE = QSize(46, 46)
PANEL_MIN_WIDTH = 300
PANEL_PREFERRED_WIDTH = 360
PANEL_MAX_WIDTH = 360
# Keep chat, the action review and Stop legible even with a tiny overlay.
# The microscope frame retains its requested dimensions independently.
PANEL_MIN_HEIGHT = 580


class PanelTabs(QTabBar):
    """Qt's Windows style can reserve more than a fifth of the panel per label."""

    def tabSizeHint(self, index):
        size = super().tabSizeHint(index)
        size.setWidth(PANEL_PREFERRED_WIDTH // 5 - 1)
        return size

    def minimumTabSizeHint(self, index):
        return self.tabSizeHint(index)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        uic.loadUi(str(ui_path("main_window.ui")), self)

        # transparent, frameless, always on top
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        # screenshot of the microscope view region
        self.image_frame_manager = ImageFrameManager(self.image_frame)

        # tabs
        self.tab_widget: QTabWidget = self.findChild(QTabWidget, "all_tabWidget")
        self.tab_widget.setTabBar(PanelTabs(self.tab_widget))
        self.manual_tab   = ManualTab()
        self.ai_tab       = TrainingAiTab()
        self.A_Eye_Tab    = A_Eye_Tab(self.image_frame_manager)
        self.autoscan_tab = AutoScan(self.manual_tab, self.image_frame_manager, self.A_Eye_Tab)
        self.tab_widget.addTab(self.manual_tab,    "Stage")
        self.tab_widget.addTab(self.A_Eye_Tab,     "Find")
        self.tab_widget.addTab(self.autoscan_tab,  "Scan")
        self.tab_widget.addTab(self.ai_tab,        "Train")
        self.agent = AgentTab(self)
        self.stop_shortcut = QShortcut(QKeySequence("Esc"), self)
        self.stop_shortcut.activated.connect(self.agent.stop_scan)
        self.tab_widget.addTab(self.agent, "Agent")
        from . import __version__
        self.setWindowTitle(f"Agentic Flake Searcher · v{__version__}")
        self.window_title_label.setText("Agentic")
        self.expert = QCheckBox("Expert")
        self.expert.setToolTip("Show manual training, detector settings and extra stage controls")
        self.window_header_layout.insertWidget(2, self.expert)
        self.hands_free = QCheckBox("Hands-free")
        self.hands_free.setChecked(True)
        self.hands_free.setToolTip("Offer hands-free controls in Agent. Start the microphone with the waveform.")
        self.window_header_layout.insertWidget(2, self.hands_free)
        self.window_title_label.setMinimumWidth(0)
        self.hands_free.setMinimumWidth(self.hands_free.sizeHint().width()+4)
        self.expert.setMinimumWidth(self.expert.sizeHint().width()+4)
        # Reuse the same header space on every tab. Ending a call doesn't
        # change the operator's Hands-free preference or move the capture area.
        self.end_call = QToolButton()
        self.end_call.setText("End voice")
        self.end_call.setStyleSheet("QToolButton {color:white;background:#96312c;border-radius:5px;padding:3px;}")
        self.end_call.setToolTip("End the call and microphone. This also stops voice-controlled travel. Use Esc for all motion.")
        self.end_call.setFixedWidth(self.end_call.fontMetrics().horizontalAdvance(self.end_call.text()) + 18)
        self.end_call.hide()
        self.window_header_layout.insertWidget(2, self.end_call)
        self.end_call.clicked.connect(lambda: self.agent.hands_free.setChecked(False))
        self.agent.hands_free.toggled.connect(self.sync_call_header)
        self.hands_free.toggled.connect(self.set_hands_free)
        self.expert.toggled.connect(self.set_expert)
        self.ai_tab.use_model.connect(self.use_model)
        self.tab_widget.currentChanged.connect(self.refresh_library)
        self.set_expert(False)
        self.tab_widget.setCurrentWidget(self.agent)

        self._normal_geometry = QRect()
        self._normal_capture_size = QSize(INITIAL_CAPTURE_FRAME_SIZE)
        self._external_handle_ready = False
        self._configure_panel()
        self._configure_window_controls()
        # On tabs without a local stop control, keep Stop outside scrolling content.
        self.other_stop = QPushButton("Stop motion")
        self.other_stop.setProperty("stopAction", True)
        self.other_stop.setToolTip("Stop stage motion and keep partial scan results. Voice stays on.")
        self.other_stop.clicked.connect(self.agent.stop_scan)
        self.other_stop.hide()
        self.control_panel_layout.addWidget(self.other_stop)
        self.stop_timer = QTimer(self)
        self.stop_timer.timeout.connect(self.sync_motion_stop)
        self.stop_timer.start(100)
        self.tab_widget.currentChanged.connect(self.sync_motion_stop)
        self._configure_external_move_handle()

        # Explicit handles avoid interpreting microscope-region clicks as resize drags.
        self.interaction_handler = WindowInteractionHandler(
            self,
            move_handles=(self.move_mark_2, self.window_title_label),
            resize_handle=self.resize_handle,
            drag_header=self.window_header,
        )

        self.resize_capture_frame(INITIAL_CAPTURE_FRAME_SIZE)

        self.show()
        self._show_external_move_handle()

    def sync_motion_stop(self):
        tab, scan = self.tab_widget.currentWidget(), self.autoscan_tab
        scanning = scan.worker is not None and not getattr(scan.worker, "rendering", False)
        moving = (self.manual_tab.has_active_motion() or scan.has_active_jogging()
                  or self.agent.travel.active is not None)
        if tab is scan and scan.worker is None:
            scan.stop_btn.setEnabled(moving)
            scan.stop_btn.setText("Stop motion" if moving else "Stop scan")
        if tab not in (self.agent, scan) and (scanning or moving):
            self.other_stop.setText("Stop scan" if scanning else "Stop motion")
            self.other_stop.show()
        else:
            self.other_stop.hide()

    def sync_call_header(self):
        active = self.agent.hands_free.isChecked()
        self.agent.voice_motion.update_caption()
        self.hands_free.setVisible(not active)
        self.end_call.setVisible(active)
        toggle = self.agent.hands_free
        toggle.setAccessibleName("End voice" if active else "Start voice")
        toggle.setToolTip(self.end_call.toolTip() if active else
                          "Start voice across tabs. Expert shows voice options first.")

    def set_hands_free(self, enabled):
        if not enabled:
            self.agent.voice_motion.end()
            self.agent.hands_free.setChecked(False)
        self.agent.hands_free.setVisible(enabled)
        self.agent.voice_motion.bar.setVisible(enabled)
        self.agent.voice_motion.refresh()

    def set_expert(self, enabled):
        self.agent.set_expert(enabled)
        self.autoscan_tab.expert = enabled
        self.autoscan_tab.update_mode()
        self.ai_tab.set_expert(enabled)
        self.A_Eye_Tab.set_expert(enabled)
        self.manual_tab.stage_rate.setVisible(enabled)
        self.manual_tab.move_to_group.setVisible(enabled)
        self.manual_tab.z_axis_group.setVisible(enabled or self.manual_tab._supports_axis("Z"))
        # Keep speed, step, count, scan pattern and all safety controls visible.
        for name in ("xm", "xp", "xmm", "xpp", "xmmm", "xppp",
                     "ym", "yp", "ymm", "ypp", "ymmm", "yppp"):
            getattr(self.autoscan_tab, name).setVisible(enabled)

    def refresh_library(self):
        current = self.tab_widget.currentWidget()
        if current is self.A_Eye_Tab:
            current.refresh_models()
        elif current is self.ai_tab:
            current.refresh_reviews()
        elif current is self.autoscan_tab:
            current.show_detector()

    def use_model(self, path):
        self.tab_widget.setCurrentWidget(self.A_Eye_Tab)
        self.A_Eye_Tab.select_model(path)

    def _configure_panel(self):
        self.setStyleSheet(ui_path("instrument.qss").read_text(encoding="utf-8"))
        self.setLayoutDirection(Qt.LeftToRight)
        self.tab_widget.setLayoutDirection(Qt.LeftToRight)
        self.tab_widget.tabBar().setExpanding(True)
        self.tab_widget.tabBar().setUsesScrollButtons(False)
        if sys.platform == "win32":
            # The Windows Qt style reports wider tab text metrics than Cocoa.
            # Keep every full label visible inside the bounded control panel.
            self.tab_widget.tabBar().setStyleSheet(
                "QTabBar::tab { min-width: 0; padding: 7px 2px; font-size: 13px; }"
            )
        requested = max(PANEL_PREFERRED_WIDTH, self.tab_widget.tabBar().sizeHint().width())
        self.panel_width = PANEL_MAX_WIDTH if sys.platform == "win32" else min(PANEL_MAX_WIDTH, requested)
        # Lock the session width after font-aware selection so tab contents cannot
        # negotiate a different capture-frame size later.
        self.main_layout.setDirection(QBoxLayout.RightToLeft)
        self.control_panel.setFixedWidth(self.panel_width)
        self.control_panel.setMinimumHeight(PANEL_MIN_HEIGHT)
        self.setMinimumSize(
            MIN_CAPTURE_FRAME_SIZE.width() + self.panel_width,
            MIN_CAPTURE_FRAME_SIZE.height(),
        )

    def _configure_window_controls(self):
        controls = (
            (self.minimize_btn, "Minimize", QStyle.SP_TitleBarMinButton),
            (self.maximize_restore_btn, "Maximize", QStyle.SP_TitleBarMaxButton),
            (self.close_btn, "Close", QStyle.SP_TitleBarCloseButton),
        )
        for button, name, standard_icon in controls:
            button.setIcon(self.style().standardIcon(standard_icon))
            button.setToolTip(name)
            button.setAccessibleName(name)
            button.setFocusPolicy(Qt.NoFocus)
        self.window_header_layout.setContentsMargins(6, 3, 3, 3)
        self.side_btn = QToolButton()
        self.side_btn.setFixedSize(24, 26)
        self.side_btn.setAutoRaise(True)
        self.side_btn.setFocusPolicy(Qt.NoFocus)
        self.side_btn.clicked.connect(self.switch_side)
        self.window_header_layout.insertWidget(self.window_header_layout.indexOf(self.expert) + 1, self.side_btn)
        self.minimize_btn.clicked.connect(self.showMinimized)
        self.maximize_restore_btn.clicked.connect(self.toggle_maximize_restore)
        self.close_btn.clicked.connect(self.close)
        self._update_maximize_control()

    def switch_side(self):
        if self.isMaximized():
            return
        origin = self.image_frame.mapToGlobal(QPoint())
        left = self.main_layout.direction() == QBoxLayout.RightToLeft
        self.main_layout.setDirection(QBoxLayout.LeftToRight if left else QBoxLayout.RightToLeft)
        self.main_layout.activate()
        self.move(self.pos() + (origin - self.image_frame.mapToGlobal(QPoint())))
        self._position_external_move_handle()
        self._update_maximize_control()

    def _configure_external_move_handle(self):
        self.move_mark_2.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        )
        self.move_mark_2.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self._external_handle_ready = True

    def _position_external_move_handle(self):
        if not self._external_handle_ready:
            return
        frame_top_left = self.image_frame.mapToGlobal(QPoint())
        self.move_mark_2.move(
            frame_top_left.x(),
            frame_top_left.y() - self.move_mark_2.height(),
        )

    def _show_external_move_handle(self):
        if not self._external_handle_ready or not self.isVisible() or self.isMinimized():
            return
        self._position_external_move_handle()
        self.move_mark_2.show()

    def resize_capture_frame(self, requested_size):
        width = max(MIN_CAPTURE_FRAME_SIZE.width(), requested_size.width())
        height = max(MIN_CAPTURE_FRAME_SIZE.height(), requested_size.height())
        frame_size = QSize(width, height)
        self.image_frame.setFixedSize(frame_size)
        if not self.isMaximized():
            shell_height = max(PANEL_MIN_HEIGHT, self.control_panel.minimumSizeHint().height())
            self.setMinimumSize(
                MIN_CAPTURE_FRAME_SIZE.width() + self.panel_width,
                MIN_CAPTURE_FRAME_SIZE.height(),
            )
            self.resize(width + self.panel_width, max(height, shell_height))
        return frame_size

    def toggle_maximize_restore(self):
        if self.isMaximized():
            self.restore_window()
            return
        self._normal_geometry = QRect(self.geometry())
        self._normal_capture_size = QSize(self.image_frame.size())
        self.showMaximized()
        QTimer.singleShot(0, self._fit_capture_to_maximized_window)
        self._update_maximize_control()

    def restore_window(self):
        geometry = QRect(self._normal_geometry)
        frame_size = QSize(self._normal_capture_size)
        self.showNormal()
        if geometry.isValid():
            self.setGeometry(geometry)
        if frame_size.isValid():
            self.image_frame.setFixedSize(frame_size)
        self._update_maximize_control()

    def restore_for_drag(self, global_pos):
        maximized_width = max(1, self.width())
        horizontal_ratio = min(1.0, max(0.0, global_pos.x() / maximized_width))
        self.restore_window()
        target_x = global_pos.x() - round(self.width() * horizontal_ratio)
        target_y = global_pos.y() - self.window_header.height() // 2
        self.move(target_x, target_y)

    def _fit_capture_to_maximized_window(self):
        if not self.isMaximized():
            return
        central_size = self.centralWidget().size()
        width = max(MIN_CAPTURE_FRAME_SIZE.width(), central_size.width() - self.panel_width)
        height = max(MIN_CAPTURE_FRAME_SIZE.height(), central_size.height())
        self.image_frame.setFixedSize(width, height)

    def _update_maximize_control(self):
        restored = self.isMaximized()
        left = self.main_layout.direction() == QBoxLayout.RightToLeft
        self.side_btn.setArrowType(Qt.RightArrow if left else Qt.LeftArrow)
        side = "right" if left else "left"
        label = f"Move controls to the {side}"
        self.side_btn.setAccessibleName(label)
        self.side_btn.setEnabled(not restored)
        self.side_btn.setToolTip("Restore the window to switch sides" if restored else label)
        name = "Restore" if restored else "Maximize"
        icon = QStyle.SP_TitleBarNormalButton if restored else QStyle.SP_TitleBarMaxButton
        self.maximize_restore_btn.setIcon(self.style().standardIcon(icon))
        self.maximize_restore_btn.setToolTip(name)
        self.maximize_restore_btn.setAccessibleName(name)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._external_handle_ready:
            QTimer.singleShot(0, self._position_external_move_handle)
        if self.isMaximized():
            QTimer.singleShot(0, self._fit_capture_to_maximized_window)

    def moveEvent(self, event):
        super().moveEvent(event)
        if self._external_handle_ready:
            QTimer.singleShot(0, self._position_external_move_handle)

    def showEvent(self, event):
        super().showEvent(event)
        if self._external_handle_ready:
            QTimer.singleShot(0, self._show_external_move_handle)

    def hideEvent(self, event):
        self.agent.hands_free.setChecked(False)
        if self._external_handle_ready:
            self.move_mark_2.hide()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.manual_tab.stop_jogs()
        self.autoscan_tab.stop_jogs()
        self.agent.hands_free.setChecked(False)
        self.agent.travel.stop()
        if self.autoscan_tab.worker:
            self.autoscan_tab.stop_scan()
            self.tab_widget.setCurrentWidget(self.autoscan_tab)
            event.ignore()
            return
        if self.manual_tab.has_active_motion() or self.autoscan_tab.has_active_jogging():
            event.ignore()
            return
        if any(tab.worker and tab.worker.isRunning() for tab in (self.A_Eye_Tab, self.ai_tab)):
            event.ignore()
            return
        self.agent.shutdown()
        if self._external_handle_ready:
            self.move_mark_2.close()
        super().closeEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self._update_maximize_control()
            if self.isMinimized():
                self.manual_tab.stop_jogs()
                self.autoscan_tab.stop_jogs()
                self.agent.travel.stop()
                self.agent.hands_free.setChecked(False)
                self.agent.voice.stop()
                self.agent.reset_mic()
                self.move_mark_2.hide()
            else:
                QTimer.singleShot(0, self._show_external_move_handle)

def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    from .library import library_root
    window.autoscan_tab.journal.path = library_root() / "scan-history.jsonl"
    # Release native windows while Qt can still process deferred deletes.
    app.aboutToQuit.connect(window.deleteLater)
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
