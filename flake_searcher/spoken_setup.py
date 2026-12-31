"""In-window, final-speech-only alternative to the XY setup dialog."""
from dataclasses import dataclass
import re
from time import monotonic

from .auto_axes import AxisCheck
from .motion_draft import stage_settings
from .stage_map import DEFAULT_SEARCH_STEPS, CORNERS, EDGES, device_key, saved_mapping
from .voice_setup import sample_patch


@dataclass(frozen=True)
class Review:
    code: str
    expires: float
    identity: tuple
    view: tuple
    direct: bool
    distances: tuple
    minutes: int
    check: AxisCheck | None
    saved: object


def settings(panel):
    return "Stage · " + " · ".join(f"{axis} {v['steps']:g} steps at {v['rev_s']:g} rev/s"
                                 for axis, v in stage_settings(panel.host).items())


class SpokenSetup:
    def __init__(self, motion):
        self.voice = motion
        self.p = motion.p
        self.pending = None
        self.status = "No setup requested."

    def reading(self):
        r = self.pending
        if not r or not self.current():
            return dict(pending=False, status=self.status if not r else "Review expired or setup changed.")
        return dict(pending=True, seconds_left=max(0, int(r.expires-monotonic())),
                    location="Yellow strip above the message field in Agent and in the voice tab",
                    instruction=("Ask whether the path is clear. Wait for the operator's own clearance statement."
                                 if r.direct else "Say confirm clearance followed by the four displayed digits, or cancel."),
                    measuring_after_confirmation=bool(r.check), distances=r.distances, minutes=r.minutes)

    def clear(self):
        if self.pending:
            self.pending = None
            self.voice.show("")

    def current(self):
        r, v = self.pending, self.voice
        return (r and monotonic() < r.expires and not self.p.pending and not v.scope
                and r.identity == v.session() and r.view == self.p.view_key()
                and r.direct == bool(v.level.currentIndex()) and v.idle(review=True))

    def prepare(self, limit, minutes, *, retest=False):
        v, p = self.voice, self.p
        identity = v.session()
        if not identity:
            return "Say connect stage, then set up motion."
        if not v.idle() or p.pending or v.scope:
            return "Finish or cancel the current task and end XY before starting a new setup."
        if not 1 <= minutes <= 60 or (limit is not None and not 1 <= limit <= 2147483647):
            return "Use 1–60 minutes and a positive whole distance within the stage limits."
        mc = identity[2]
        values = AxisCheck.for_stage(p.host)
        # A pitch describes one jog. Only the reviewed rectangle grants travel.
        x = y = DEFAULT_SEARCH_STEPS if limit is None else limit
        # A measured pair supersedes the old map only after a reviewed retest.
        saved = None if retest or identity[5] else saved_mapping(device_key(mc))
        axes = None if retest else identity[5] or saved
        check = None if axes else values
        if check and (x < check.steps[0] or y < check.steps[1]):
            return "The direction check exceeds the proposed travel. Check Stage increments and clearance."
        detail = ("Camera check will move " + check.description() + ". Use a textured field."
                  if check else ("Verify saved wiring and orientation. " if saved else "") + axes.describe())
        direct = bool(v.level.currentIndex())
        mode = "Direct with session prefix" if direct else "Review each route"
        summary = (f"{settings(p)}. {mode} for {minutes} minutes. "
                   f"From X {mc.get_x()}, Y {mc.get_y()}, allow ±{x:,} X and ±{y:,} Y steps. {detail} "
                   "Check the full area, live feed and independent stop. Anyone audible could issue commands.")
        code = v.new_code()
        self.pending = Review(code, monotonic()+120, identity, p.view_key(), direct,
                              (x,x,y,y), minutes, check, saved)
        v.workflow.reset()
        if direct:
            v.show(summary + "\nSay “The path is clear” or “cancel”.")
            return summary + " Is the path clear? State it clearly or cancel."
        v.show(summary + "\nSay “confirm clearance " + " ".join(code) + "” or “cancel”.")
        return summary + " If verified, say confirm clearance and the displayed digits, or cancel."

    def confirm(self, code):
        v, p, r = self.voice, self.p, self.pending
        if self.current() and code is None:
            if r.direct:
                return "Setup still pending. Is the path clear? State it clearly or cancel."
            return "Still waiting. Say confirm clearance and all four digits in the yellow strip above the message field."
        if self.current() and not v.idle():
            return "Setup still pending. Finish the open task before confirming. No movement queued."
        valid = self.current() and code == r.code
        self.clear()
        if not valid:
            return "No motion. Check the setup and request a fresh review."
        if r.saved:
            if saved_mapping(device_key(r.identity[2])) != r.saved:
                return "Saved directions changed. Request a fresh review."
            p.axes.cancel()
            p.axes.anchor = None
            p.axes.binding, p.axes.mapping = r.identity[3], r.saved
        if r.check and r.identity[5]:
            p.axes.cancel()
            p.axes.binding = p.axes.mapping = p.axes.anchor = None
        v.arm(list(r.distances), None, minutes=r.minutes, direct=r.direct, check=r.check)
        if not v.scope:
            return "XY access stayed off. Check the stage and camera."
        return ("Measuring directions from camera frames." if r.check else
                "XY ready. Use the displayed stage prefix." if r.direct else "XY ready for reviewed routes.")

    def handle(self, words):
        v, p = self.voice, self.p
        text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", " ".join(words.casefold().split()).rstrip(".!?"))
        if (self.pending and self.pending.direct and "?" not in words and text in
                ("the path is clear", "path is clear", "i confirm clearance", "confirm clearance")):
            self.status = self.confirm(self.pending.code)
            return self.status
        text = re.sub(r"^(?:(?:please|can you|could you|would you) )+", "", text).removesuffix(" please")
        text = re.sub(r"^confirm clearance[:,]?\s*", "confirm clearance ", text).rstrip()
        if text.startswith("confirm clearance "):
            text = re.sub(r",\s*", " ", text)
        if re.match(r"^confirm clearance\b", text):
            from .voice_motion import approval
            self.status = self.confirm(approval("approve" + text[len("confirm clearance"):]))
            return self.status
        if self.pending and text in ("cancel", "cancel setup", "no", "cancel that", "cancel clearance"):
            self.clear()
            self.status = "Setup cancelled."
            return self.status
        if not v.source():
            return None
        setup = re.fullmatch(r"(set up motion|setup motion|set up xy|enable xy|check (?:the )?(?:motor )?directions|"
                             r"check axes|retest motors|test (?:the )?(?:motor )?directions|calibrate axes|"
                             r"(?:check|test) (?:the )?direction of (?:the )?motors)"
                             r"(?: (?:with|to) (\d{1,10}) steps(?: each way)?)?(?: for (\d{1,3}) minutes?)?", text)
        if setup:
            if v.scope and v.idle() and not p.pending:
                v.end()
            return self.prepare(int(setup[2]) if setup[2] else None, int(setup[3] or 10),
                                retest=setup[1].startswith(("check", "test", "retest", "calibrate")))
        if text in ("end xy", "end motion access", "disable xy"):
            v.end()
            return "Motion access off. Still listening."
        if text in ("stage settings", "read stage settings", "what are the stage settings"):
            return settings(p)
        edit = re.fullmatch(r"(?:set|change) (?:the )?(?:stage )?(x|y|both axes|both|x and y)"
                            r"(?: (?:axis|increment|speed|steps))? to (?:(\d{1,6}) steps?(?: at )?)?"
                            r"(?:(\d?(?:\.\d{1,3})?) (?:rev/s|revs? per second|revolutions? per second))?", text)
        if edit and (edit[2] or edit[3]):
            if not v.idle() or p.pending:
                return "Finish the current task before editing Stage."
            axes = edit[1] if len(edit[1]) == 1 else "xy"
            changes = []
            for a in axes:
                for field, value, low, high in (("angle",edit[2],1,6000), ("speed",edit[3],.008,.4)):
                    if not value:
                        continue
                    box = getattr(p.host.manual_tab, a+"_"+field+"_bx")
                    n = float(value)
                    if not max(low, box.minimum()) <= n <= min(high, box.maximum()) or round(n, box.decimals()) != n:
                        return "Use 1–6,000 whole steps and 0.008–0.4 rev/s."
                    changes.append((box,n))
            if v.scope:
                v.end()
            for box,n in changes:
                box.setValue(n)
            return settings(p) + ". Say set up motion to review travel."
        sample = re.fullmatch(r"sample (?:the )?(?:bare )?chip(?: (?:at|in) (?:the )?(.+))?", text)
        if sample:
            point = (sample[1] or "center").replace("centre","center")
            if not v.valid() or not v.idle() or p.pending:
                return "Set up motion and finish pending tasks before sampling."
            if point not in (*CORNERS,*EDGES,"center"):
                return "Say sample bare chip at center, top left, top right, bottom left or bottom right."
            v.rgb = None
            try:
                frame = p.host.image_frame_manager.get_screenshot()
                h,w = frame.shape[:2]
                x = w//4 if "left" in point else 3*w//4 if "right" in point else w//2
                y = h//4 if "top" in point else 3*h//4 if "bottom" in point else h//2
                rgb, mask = sample_patch(frame, x, y)
            except Exception:
                return "No reliable chip sample. Check the view and choose a bare point."
            v.rgb = rgb
            return f"Sampled {point}. {mask.mean():.0%} of the field matches the chip. Check the field before travel."
        target = re.fullmatch(r"(?:find|go to|change to|switch to) (?:the )?([a-z ]+) (corner|edge)", text)
        if target and target[1] in (CORNERS if target[2]=="corner" else EDGES):
            if not v.valid() or not v.idle():
                return "Say set up motion, then sample bare chip."
            if p.pending and not (p.pending[0]=="axis_setup" and p.axes.proposal and p.axes.proposal[0]=="corner"):
                return "Cancel the existing review first."
            if v.rgb is None:
                return "Say sample bare chip at center or name a bare region, then ask again."
            p.dismiss()
            v.clear()
            p.axes.begin(corner=target[1])
            v.refresh()
            return ("Review the new route and say its displayed code or cancel." if v.code
                    else "Route unavailable. Check the signed limits and chip sample.")
        return None
