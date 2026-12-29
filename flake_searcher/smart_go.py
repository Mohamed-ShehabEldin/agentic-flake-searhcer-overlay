"""Optional image-guided return. Only the existing supervised worker can move."""
from dataclasses import dataclass
from time import monotonic

import numpy as np
from PyQt5.QtCore import QObject, QRunnable, QThreadPool, QTimer, pyqtSignal
from PyQt5.QtWidgets import QApplication

from .field_registration import measure
from .return_map import Field, nearby_pairs, calibration, correction
from .scan_memory import candidate_record, check_reference


def reference(scan, number):
    xyz, index, _, _ = candidate_record(scan, number)
    if index and index <= len(scan.candidate_fields):
        field = scan.candidate_fields[index - 1]
        if field and field.xyz == xyz:
            return field
    return None


@dataclass(frozen=True)
class Check:
    number: int
    field: Field
    remaining: int
    adjustments: int = 0
    prior_error: float = float("inf")

    def next_check(self, steps, error):
        cost = sum(map(abs, steps))
        budget = min(200, self.remaining)
        if not 0 < cost <= budget or self.adjustments >= 3:
            raise ValueError("Smart Go correction budget exhausted.")
        return Check(self.number, self.field, budget-cost, self.adjustments+1, error)

    def can_refine(self, error):
        return (self.adjustments < 3 and self.remaining > 0
                and np.isfinite(error) and 1 < error < self.prior_error - .5)


class Results(QObject):
    ready = pyqtSignal(object, object, object, object, str)


class Analysis(QRunnable):
    """Never access widgets, hardware or agents from the registration thread."""
    def __init__(self, ticket, frames, pairs, axes):
        super().__init__()
        self.ticket, self.frames, self.pairs, self.axes = ticket, frames, pairs, axes
        self.results = Results()

    def run(self):
        check = self.ticket[0]
        shift = steps = matrix = None
        reason = ""
        try:
            original = check.field.load()
            shift = measure(original, *self.frames)
            if check.can_refine(np.linalg.norm(shift.vector())):
                approved = self.ticket[-1]
                # Calibration uses immutable scan photos. Reuse the reviewed transform
                # so a pending motion need only wait for the fresh optical check.
                matrix = approved[-1] if approved else calibration(self.pairs, self.axes, original.shape)
                steps = correction(matrix, shift, original.shape, check.remaining)
        except ValueError as error:
            reason = str(error)
        except Exception:
            reason = "Could not read or compare these fields."
        self.results.ready.emit(self.ticket, shift, steps, matrix, reason)


class SmartGo(QObject):
    def __init__(self, travel):
        super().__init__(travel)
        self.travel = travel
        self.p = travel.panel
        self.ticket = self.voice_permit = None

    def cancel(self):
        self.ticket = self.voice_permit = None

    def valid(self, ticket):
        from .agent_actions import state_key
        p = self.p
        check, key, generation, expiry, _ = ticket
        scan = p.host.autoscan_tab
        if (ticket is not self.ticket or generation != p.chat_generation or p.pending
                or not p.isVisible() or p.host.isMinimized() or QApplication.activeModalWidget()
                or p.instrument_link.moving() or monotonic() >= expiry or p.native.busy
                or p.capture_context or p.check_timer.isActive() or key != state_key(p.host)
                or check.field.region != p.host.image_frame_manager.region()):
            return False
        try:
            check_reference(scan, check.field.xyz[2])
            return reference(scan, check.number) is check.field
        except ValueError:
            return False

    def guard(self, ticket):
        if self.valid(ticket):
            return True
        if ticket is self.ticket:
            self.cancel()
            self.p.announce("Smart Go stopped. Setup changed, busy or expired. Check the field.")
        return False

    def begin(self, check, approved=None, *, permit=None):
        self.voice_permit = permit
        from .agent_actions import state_key
        p = self.p
        self.ticket = ticket = (check, state_key(p.host), p.chat_generation, monotonic()+(10 if approved else 60), approved)
        p.returns.clear()
        QTimer.singleShot(500, lambda: self.capture(ticket))
        p.refresh()

    def capture(self, ticket, first=None):
        if not self.guard(ticket):
            return
        try:
            frame = self.p.host.image_frame_manager.get_screenshot().copy()
            if first is None:
                QTimer.singleShot(250, lambda: self.capture(ticket, frame))
                return
            pairs = nearby_pairs(self.p.host.autoscan_tab.scan_fields, ticket[0].field)
            task = Analysis(ticket, (first, frame), pairs, self.p.axes.active())
            task.results.ready.connect(self.report)
            QThreadPool.globalInstance().start(task)
        except Exception:
            self.cancel()
            self.p.announce("Smart Go could not capture the view. No correction.")

    def report(self, ticket, shift, steps, matrix, reason):
        if not self.guard(ticket):
            return
        permit = self.voice_permit
        self.cancel()
        check, key, _, _, approved = ticket
        p = self.p
        if shift is None:
            p.announce("Smart Go inconclusive. " + reason + " No correction.")
            p.session.record("smart_go", candidate=check.number, status="inconclusive")
            return
        p.session.record("smart_go", candidate=check.number, after_adjustment=bool(check.adjustments),
                         right_px=round(shift.dx, 2), down_px=round(shift.dy, 2), inliers=shift.inliers)
        detail = f"Smart Go · candidate {check.number}. Features shifted {shift.describe()}."
        if approved:
            old, expected, speed, _ = approved
            if steps != expected or np.linalg.norm(old.vector()-shift.vector()) > .5:
                p.announce(detail + " Measurement changed. Adjustment cancelled.")
                return
            from .agent_actions import state_key
            from .travel_controls import chunks
            result = self.travel.start(key, lambda: state_key(p.host), chunks(*steps), speed,
                                       permit=permit,
                                       smart=check.next_check(steps, np.linalg.norm(shift.vector())))
            p.announce(result)
        elif np.linalg.norm(shift.vector()) <= 1:
            p.announce(detail + " Within 1 image pixel. Check the flake. No adjustment.")
        elif not check.can_refine(np.linalg.norm(shift.vector())):
            stop = ("Correction limit reached." if check.adjustments >= 3 or check.remaining <= 0
                    else "No reliable improvement.")
            p.announce(detail + " Residual offset remains. " + stop + " No further adjustment.")
        elif steps is None:
            p.announce(detail + " " + reason + " No correction.")
        else:
            p.announce(detail + f" Review correction {check.adjustments+1} of 3, X first, then Y. "
                       f"{min(200, check.remaining)} total correction steps left.")
            p.pending = ("smart_adjust", key, monotonic()+60, (check, shift, steps, matrix), check.number)
            p.apply.setText(f"Review correction · X {steps[0]:+}, Y {steps[1]:+}…")
            p.apply.show()

    def review(self, proposal):
        from .agent_actions import state_key
        from .travel_controls import PlanDialog, chunks
        p = self.p
        _, key, expiry, (check, shift, steps, matrix), _ = proposal
        if state_key(p.host) != key or p.instrument_link.moving():
            p.say("Stage changed. Adjustment cancelled.")
            return
        plan = PlanDialog(p, moves=chunks(*steps), destination=(
            f"Smart Go · candidate {check.number}. X {steps[0]:+} then Y {steps[1]:+} steps. "
            f"Adjustment {check.adjustments+1} of 3. Check live video and unchanged optics. This approval covers only this adjustment. "
            "The view will be checked again before and after motion. "))
        generation, serial = p.chat_generation, self.travel.cancel_count
        if (not plan.exec_() or not plan.run.isEnabled() or expiry <= monotonic()
                or state_key(p.host) != key or generation != p.chat_generation
                or serial != self.travel.cancel_count):
            p.say("Adjustment cancelled.")
            return
        p.say("Rechecking the field before the approved adjustment. Stop or Esc to cancel.")
        self.begin(check, (shift, steps, plan.speed.value(), matrix))
