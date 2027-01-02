"""In-window, final-speech-only alternative to the XY setup dialog."""
from dataclasses import dataclass
import re
from time import monotonic

from .auto_axes import AxisCheck
from .motion_draft import stage_settings
from .port_check import request_body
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


# The on-screen and spoken connection prompts must work verbatim. These
# expressions only open a review. Never use them to interpret clearance.
_DIRECTION = r"(?:(?:the )?(?:(?:stage|motor|axis|xy) )?directions?|(?:the )?axes|(?:the )?directions? of (?:the )?motors?)"
_SETUP = re.compile(
    rf"(?P<setup>set ?up (?:the )?(?:motion|xy)|enable xy|retest motors|calibrate (?:the )?axes|"
    rf"(?:check|test|verify) (?:{_DIRECTION}|(?:the )?(?:stage )?orientation(?: with (?:the )?camera)?))"
    rf"(?: (?:to|and) (?:check|test|verify|review) (?:(?P<measure>{_DIRECTION})(?: and travel)?|travel)"
    rf"(?: before moving (?:up|down|left|right))?)?"
    r"(?: (?:with|to) (?P<limit>\d{1,10}) steps(?: each way)?)?(?: for (?P<minutes>\d{1,3}) minutes?)?"
)
_CLEAR = "After checking, say “The path is clear” or “cancel”."


# Speech services can return a bare number as text. Never use this match to
# set a distance. Read the actual panel settings instead.
_NUMBER = (r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
           r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
           r"sixty|seventy|eighty|ninety|hundred|thousand|million)")
_DISTANCE = re.compile(rf"(?:[0-9]+|{_NUMBER}(?:[ -](?:and )?{_NUMBER})*)(?: steps)?")


class SpokenSetup:
    def __init__(self, motion):
        self.voice = motion
        self.p = motion.p
        self.pending = None
        self.status = "No setup requested."
        self.expired_context = None
        self.affirmations = 0

    def reading(self):
        r = self.pending
        if not r or not self.current():
            return dict(pending=False, status=self.status if not r else "Review expired or setup changed.")
        return dict(pending=True, seconds_left=max(0, int(r.expires-monotonic())),
                    location="Yellow strip above the message field in Agent and in the voice tab",
                    camera_check=(r.check.description() if r.check else None),
                    instruction=(_CLEAR + " A plain yes cannot start motion."
                                 if r.direct else "Say confirm clearance followed by the four displayed digits, or cancel."),
                    measuring_after_confirmation=bool(r.check), distances=r.distances, minutes=r.minutes)

    def clear(self):
        self.expired_context = None
        self.affirmations = 0
        if self.pending:
            self.pending = None
            self.voice.show("")

    def expire(self):
        review = self.pending
        self.clear()
        self.status = "Clearance expired."
        # Conversation only. Do not keep the challenge or renew the review.
        if review.direct:
            self.expired_context = (review.identity, review.view, review.expires + 120)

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
        self.expired_context = None
        self.affirmations = 0
        self.pending = Review(code, monotonic()+120, identity, p.view_key(), direct,
                              (x,x,y,y), minutes, check, saved)
        v.workflow.reset()
        if direct:
            v.show(summary + "\nSay “The path is clear” or “cancel”.")
            return summary + " No motion yet. " + _CLEAR
        v.show(summary + "\nSay “confirm clearance " + " ".join(code) + "” or “cancel”.")
        return summary + " If verified, say confirm clearance and the displayed digits, or cancel."

    def confirm(self, code):
        v, p, r = self.voice, self.p, self.pending
        if self.current() and code is None:
            if r.direct:
                return "Setup still pending. " + _CLEAR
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

    def reminder(self):
        r = self.pending
        if not self.current():
            return "Setup expired or changed. No move queued. Say “set up motion” for a new review."
        remaining = int(r.expires - monotonic())
        if remaining < 15:
            return f"Only {remaining} seconds left on this review. No move queued. Let it expire if you need more time."
        check = ("Camera check uses " + r.check.description() + ". ") if r.check else ""
        return (f"Waiting for clearance. No move queued. {check}"
                + (_CLEAR if r.direct else "Say confirm clearance and the displayed digits, or cancel."))

    def handle(self, words):
        v, p = self.voice, self.p
        text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", " ".join(words.casefold().split()).rstrip(".!?"))
        if self.pending and monotonic() >= self.pending.expires:
            v.refresh()
        if (self.pending and self.pending.direct and "?" not in words and re.fullmatch(
                r"(?:yes[, ]+)?(?:(?:the )?path is clear|(?:i )?confirm clearance)", text)):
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
        request = request_body(text)
        affirmative = re.fullmatch(r"(?:i (?:already )?said )?(?:yes|yeah|ok|okay|go ahead|sure)", request)
        distance = _DISTANCE.fullmatch(request)
        defaults = re.fullmatch(r"(?:use )?(?:the )?defaults?(?: test(?:ing)?| settings)?", request)
        if self.expired_context and not request.strip():
            return None
        if self.expired_context:
            identity, view, until = self.expired_context
            if (monotonic() < until and identity == v.session() and view == p.view_key()
                    and v.level.currentIndex() and not p.pending and not v.scope and v.idle(review=True)):
                # Retain only the subject of consecutive setup follow-ups.
                self.expired_context = (identity, view, monotonic() + 120)
                if affirmative or request in ("path is clear", "the path is clear"):
                    self.affirmations += 1
                    if self.affirmations == 1:
                        return "That check expired. Say “check directions” to start a new review."
                    if self.affirmations == 2:
                        return "I heard you. The two-minute window closed before that reply."
                    return "No active test. Say “check directions” for a fresh review."
                if distance or defaults:
                    return settings(p) + ". No settings changed. The review expired. Say “check directions” to start again."
                if request in ("why", "why not", "setup status", "motion status", "why is it waiting"):
                    return "The two-minute review expired. Nothing is queued. Say “check directions” for a fresh review."
            self.expired_context = None
        if self.pending:
            if affirmative:
                if self.current() and self.pending.direct:
                    self.affirmations += 1
                    if self.affirmations > 2:
                        return "No movement is queued. Say “The path is clear” after checking, or “cancel”."
                    if self.affirmations == 2:
                        return self.reminder()
                    return "I need an explicit path check before starting. " + _CLEAR
                return self.reminder()
            if request.rstrip("?") in ("why", "why not", "why is it waiting"):
                return "Setup needs explicit clearance before either motor can move. " + self.reminder()
            if (re.fullmatch(r"(?:go|move|jog) (?:(?:the )?stage )?(?:up|down|left|right)", request)
                    or re.search(r"\b(?:nothing happened|i see nothing|still waiting|nothing moved)\b", request)
                    or request.rstrip("?") in ("motion status", "setup status", "the stage", "the motors")):
                return self.reminder()
            if defaults or distance:
                return settings(p) + ". Settings unchanged. " + self.reminder()
        setup = _SETUP.fullmatch(request)
        if setup:
            if v.scope and v.idle() and not p.pending:
                v.end()
            retest = setup["measure"] or setup["setup"].startswith(("check", "test", "retest", "calibrate", "verify"))
            return self.prepare(int(setup["limit"]) if setup["limit"] else None,
                                int(setup["minutes"] or 10), retest=bool(retest))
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
