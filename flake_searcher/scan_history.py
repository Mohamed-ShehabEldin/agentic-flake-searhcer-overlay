"""Per-user scan history. No images, coordinates, conversation or credentials."""
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
import json
from math import isfinite
from pathlib import Path
import re
from time import monotonic

from .library import display_name
from .lab_guide import MATERIALS, KINDS, find_term
from .scan_memory import normalize, number_of


def now():
    return datetime.now().astimezone()


def duration(seconds):
    if seconds < 1:
        return "under 1 second"
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return " ".join(f"{n} {unit}{'s' if n != 1 else ''}" for n, unit in
                    ((hours, "hour"), (minutes, "minute"), (seconds, "second")) if n)


def tag(text):
    text = normalize(text.replace("×", "x").replace("_", " "))
    text = re.sub(r"\bh b n\b|\bhexagonal boron nitride\b|\bbn\b", "hbn", text)
    return text


def terms(text):
    material = find_term(text, MATERIALS)
    kind = find_term(text, KINDS)
    objective = re.search(r"\b(\d{1,3})\s*x\b", text)
    return tuple(v for v in (material, kind, objective[1]+"x" if objective else "") if v)


@dataclass(frozen=True)
class Record:
    started: str
    mode: str
    detectors: list
    folder: str
    ended: str = ""
    state: str = "running"
    seconds: float = 0
    stop_at: float | None = None
    fields: int = 0
    regions: int = 0
    reason: str = ""

    def matches(self, filters, day=None, mode="", state=""):
        if (day and self.started[:10] != day) or (mode and self.mode != mode) or (state and self.state != state):
            return False
        # Both terms must describe the same detector in a dual-detector run.
        return not filters or any(all(re.search(r"\b" + re.escape(tag(t)) + r"\b", tag(name))
                                      for t in filters) for name in self.detectors)

    def summary(self):
        when = datetime.fromisoformat(self.started)
        labels = " + ".join(self.detectors) or "Photos only"
        text = f"{labels} · {self.mode} · {self.state}\nStarted {when:%Y-%m-%d %H:%M:%S %Z}"
        if self.ended:
            end = datetime.fromisoformat(self.ended)
            fmt = "%H:%M:%S %Z" if end.date() == when.date() else "%Y-%m-%d %H:%M:%S %Z"
            text += f"\nEnded {end.strftime(fmt)}"
        text += f"\n{'Duration' if self.ended else 'Elapsed'} {duration(self.seconds)}"
        if self.stop_at is not None:
            text += (" · Stop requested in the first second" if self.stop_at < 1
                     else f" · Stop requested after {duration(self.stop_at)}")
        text += f"\n{self.fields} field{'s' if self.fields != 1 else ''}"
        if self.detectors:
            text += f" · {self.regions} candidate region{'s' if self.regions != 1 else ''}"
        if self.reason:
            text += f"\n{self.reason}"
        return text


class ScanLog:
    """The GUI records at start and completion only. A failed write never blocks motion."""
    def __init__(self, path=None):
        self.path = path
        self.current = None
        self.session = []
        self.warning = ""

    def start(self, job, folder):
        labels = []
        for path in (job.pipeline.active_path, job.pipeline.second_path):
            if path:
                try:
                    labels.append(display_name(path)[:180])
                except (TypeError, ValueError, OSError):
                    labels.append("Unknown detector")
        mode = ("trial" if job.trial_frames is not None else "regular" if not job.route else
                "enhanced" if job.route.plan.enhanced else "smart")
        self.current = Record(now().isoformat(), mode, labels, str(folder))
        self.clock = monotonic()

    def stop(self):
        if self.current and self.current.stop_at is None:
            self.current = replace(self.current, stop_at=max(0, monotonic()-self.clock))

    def read(self, counts):
        if self.current:
            return replace(self.current, seconds=max(0, monotonic()-self.clock),
                           fields=int(counts.get("positions", 0)), regions=int(counts.get("candidate_regions", 0)),
                           state=counts.get("state", "running"), reason=counts.get("reason", ""))

    def finish(self, counts):
        record = self.read(counts)
        if not record:
            return
        self.current = None
        record = replace(record, ended=now().isoformat())
        self.session.append(record)
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
            except (OSError, UnicodeError):
                self.warning = "Could not save scan history. This session is still available."

    def past(self):
        rows = {r.started: r for r in self.session}
        if self.path and self.path.is_file():
            try:
                with self.path.open("r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        try:
                            r = Record(**json.loads(line))
                            datetime.fromisoformat(r.started)
                            datetime.fromisoformat(r.ended)
                            if (not isinstance(r.detectors, list) or not all(isinstance(n, str) for n in r.detectors)
                                    or not isinstance(r.folder, str) or "\x00" in r.folder or not Path(r.folder).is_absolute()
                                    or not isfinite(r.seconds) or r.seconds < 0 or
                                    (r.stop_at is not None and (not isfinite(r.stop_at) or r.stop_at < 0))):
                                continue
                            rows.setdefault(r.started, r)
                        except (ValueError, TypeError, OverflowError, RecursionError):
                            self.warning = "Some scan history entries could not be read."
            except OSError:
                self.warning = "Only this session's history is available."
        return sorted(rows.values(), key=lambda r: datetime.fromisoformat(r.started).timestamp(), reverse=True)


class HistoryChat:
    """Read-only local queries with references scoped to the current chat."""
    def __init__(self, panel):
        self.panel = panel
        self.scan = panel.host.autoscan_tab
        self.reset()

    def reset(self):
        self.matches = []
        self.index = 0
        self.until = 0

    def clock(self):
        self.panel.say(now().strftime("Local time · %A, %Y-%m-%d at %H:%M:%S %Z"))

    def show(self, record):
        self.panel.say(record.summary())
        self.panel.line("Images", record.folder)
        if not self.panel.log.folder(record.folder, "Open scan folder"):
            self.panel.line("App", "Folder unavailable. Check the drive or whether it moved.")
        self.until = monotonic()+300
        if record.ended and self.matches and self.index+1 < len(self.matches) and not self.panel.pending:
            self.panel.suggest("Earlier scan", "Scan history")

    def lookup(self, filters=(), *, day=None, mode="", state="", index=0, listing=False):
        self.reset()
        journal = self.scan.journal
        self.matches = [r for r in journal.past() if r.matches(filters, day, mode, state)]
        if journal.warning:
            self.panel.line("App", journal.warning)
        if index >= len(self.matches):
            self.panel.say("No matching past scan recorded. History starts with scans run in this version.")
            return
        self.index = index
        if listing:
            rows = []
            for i, r in enumerate(self.matches[:10], 1):
                stamp = datetime.fromisoformat(r.started)
                name = " + ".join(r.detectors) or "Photos only"
                rows.append(f"{i}. {stamp:%Y-%m-%d %H:%M} · {name} · {r.mode} · {r.state}")
            self.panel.line("Scan history", "\n".join(rows))
            self.panel.say("Say “scan number two” for a run and its image folder.")
            self.until = monotonic()+300
        else:
            self.show(self.matches[index])

    def handle(self, message):
        text = tag(message)
        if re.search(r"\b(?:what(?:'s| is)? (?:the )?(?:current |local )?(?:time|date)(?: is it)?|"
                     r"what day is it|tell me the time|time now|current time)\b", text) and not re.search(
                         r"\b(?:scan|search|was|did|took|duration|elapsed)\b", text):
            self.clock()
            return True
        if text in ("time", "date", "clock", "what s the time", "what's today s date", "what's today's date"):
            self.clock()
            return True
        historical = bool(self.matches and monotonic() < self.until)
        pick = re.fullmatch(r"(?:show |open )?scan (?:number )?(\w+)", text)
        if historical and pick:
            n = number_of(pick[1])
            if n is not None:
                if 1 <= n <= len(self.matches):
                    self.index = n - 1
                    self.show(self.matches[self.index])
                else:
                    self.panel.say("Choose one of the displayed scan numbers.")
                return True
        if historical and text in ("earlier scan", "the one before that", "one before that",
                                   "the previous one", "what about the one before that"):
            if self.index+1 < len(self.matches):
                self.index += 1
                self.show(self.matches[self.index])
            else:
                self.panel.say("No earlier matching run.")
            return True
        filters = terms(text)
        run = re.search(r"\b(?:scans?|search(?:es|ing)?|runs?|trials?)\b", text)
        past = re.search(r"\b(?:last|previous|latest|recent|yesterday|earlier|history|past)\b", text)
        time_query = re.search(r"\b(?:how long|what time|when did|when was|duration|elapsed|"
                               r"start time|end time|how much time|time taken)\b", text)
        question = re.search(r"\b(?:where|show|list|which|saved|time|date|how|when|results|images|"
                             r"folders?|pictures|photos|history|duration|elapsed|did|was|what)\b", text)
        if re.search(r"\b(?:row|motion|motor|stage|calibrate|zigzag|train|training|corner)\b", text):
            return False
        if re.match(r"^(?:start|run|do|begin|prepare|set up|cancel|stop|try|repeat|retry|resume)\b", text):
            return False
        if time_query and re.search(r"\b(?:will|remaining|left|until it finishes|estimate|would)\b", text):
            return False
        listing = ("scan history" in text or "search history" in text or
                   bool(re.search(r"\b(?:scans|searches|runs|trials)\b", text) and question and
                        (past or re.search(r"\b(?:today|show|list)\b", text))))
        if not (listing or (past and (run or filters) and (question or text.startswith(("last ", "previous "))))
                or (time_query and (run or filters or re.search(r"\b(?:it|that|this)\b", text)))
                or (filters and run and question and re.search(r"\b(?:saved|images|folders?|results|pictures)\b", text))
                or (historical and re.search(r"\b(?:where was it|what model did|which detector did|that run|that scan|"
                                             r"that one|how many did it find|was it stopped)\b", text))):
            return False
        current = bool(re.search(r"\b(?:current|running|now|this scan)\b", text))
        live = self.scan.journal.read(self.scan.scan_counts)
        if (historical and not filters and not listing and not past and not current
                and not (live and re.search(r"\b(?:the scan|the search|the run)\b", text))):
            self.show(self.matches[self.index])
            return True
        if current and time_query and not past and (live is None or not live.matches(filters)):
            self.panel.say("There is no matching active scan. Ask for the last scan to see its duration.")
            return True
        if live and not past and not listing and live.matches(filters):
            self.reset()
            self.show(live)
            return True
        day = None
        if "today" in text or "yesterday" in text:
            day = (now().date() - timedelta(days=int("yesterday" in text))).isoformat()
        mode = next((k for k in ("trial", "enhanced", "smart", "regular") if k in text), "")
        state = "stopped" if "stopped" in text and past else ""
        self.lookup(filters, day=day, mode=mode, state=state, listing=listing)
        return True
