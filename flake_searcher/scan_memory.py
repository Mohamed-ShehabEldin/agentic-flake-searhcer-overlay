"""Resolve references into fields of the most recent scan, on this connection only."""
import re
from time import monotonic

from .agent import Reply

ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split()
NUMBERS = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()


def normalize(text):
    return " ".join(re.findall(r"[\w']+", text.casefold()))


def number_of(word):
    for names in (ORDINALS, NUMBERS):
        if word in names:
            return names.index(word)+1
    match = re.fullmatch(r"(\d{1,7})(?:st|nd|rd|th)?", word)
    return int(match[1]) if match else None


def navigation(text, known):
    text = normalize(text)
    if re.search(r"\b(?:not|never|don't|dont|unless|if|instead)\b", text):
        return None
    if re.search(r"\b(?:how many|count|number of)\b.*\b(?:flakes?|detections?|candidates?|found|hits?)\b", text):
        return Reply("", "status")
    text = re.sub(r"^(?:can you |please |could you |now |and |take me |go |move |return |back |jump |show me |to |the )+", "", text)
    if re.fullmatch(r"(?:where (?:the )?(?:scan|we) (?:began|started)|(?:scan )?(?:start|origin|starting (?:position|point))|beginning of (?:the )?scan)", text):
        return Reply("Return to the start of the latest scan?", "origin")
    cleaned = re.sub(r"\b(?:candidate|flake|found|detection|number|one of the flakes|position|please)\b", "", text).split()
    if len(cleaned) == 2 and cleaned[-1] == "one":
        cleaned.pop()
    if len(cleaned) == 1 and (known or re.search(r"\b(?:flake|candidate|detection)\b", text)):
        n = number_of(cleaned[0])
        if n is not None and n > 0:
            return Reply(f"Return to the field for candidate {n}?", "visit", number=n)
    return None


def smart_request(text):
    text = normalize(text)
    if re.search(r"\b(?:not|never|don't|dont|unless|if)\b", text):
        return None
    if not re.search(r"\b(?:edge|boundary|smart scan|full frame|whole frame|entire frame|base frame)\b", text):
        return None
    if not re.search(r"\b(?:scan|find|until|move|moving|seek|search)\b", text):
        return None
    single = "scan" not in text and "search" not in text
    base = bool(re.search(r"\b(?:full|whole|entire|base|gap|chips)\b", text))
    if not single and not re.search(r"\b(?:edge|boundary)\b", text):
        base = True
    action = ("seek_" if single else "smart_") + ("base" if base else "edge")
    return Reply("Pick the chip colour and verify direction and travel limits.", action)


def candidate_record(scan, number):
    """Resolve a region to its field and inclusive range of region numbers."""
    if scan.scan_start is None:
        raise ValueError("No scan recorded yet.")
    if number == 0:
        return scan.scan_start, 0, 0, 0
    first = 1
    for index, (x, y, z, regions) in enumerate(scan.candidates, 1):
        if first <= number < first + regions:
            return (x, y, z), index, first, first + regions - 1
        first += regions
    raise ValueError(f"Only {scan.scan_counts.get('candidate_regions', 0)} candidate regions in this scan.")


def field_at(scan, number):
    return candidate_record(scan, number)[0]


def check_reference(scan, z):
    mc = scan.mc()
    if (mc is None or mc is not scan.scan_controller or not scan._controller_ready()
            or mc.connection_id is not scan.scan_connection):
        raise ValueError("The stage connection changed. These coordinates are stale.")
    if z != mc.get_z():
        raise ValueError("Z changed since this scan. Verify focus and clearance before returning.")
    return mc


def candidate_reading(scan, number):
    """Only the latest scan in the current coordinate system."""
    if type(number) is not int or number < 0:
        raise ValueError("Use 0 for scan start or a positive candidate number.")
    (x, y, z), index, first, last = candidate_record(scan, number)
    check_reference(scan, z)
    reading = dict(scan=scan.scan_number, candidate_number=number, field_xy_steps=[x, y],
                   scan_start_xy_steps=list(scan.scan_start[:2]),
                   meaning="Acknowledged motor steps for the field. No physical position or unique flake verified.")
    if number:
        reading.update(positive_field_number=index, first_candidate=first, last_candidate=last)
    return reading


def return_target(scan, number):
    if scan.worker:
        raise ValueError("Stop the scan and wait for it to finish first.")
    x, y, z = field_at(scan, number)
    mc = check_reference(scan, z)
    return (x, y), (x-mc.get_x(), y-mc.get_y())


class VoiceReturns:
    """Only an explicit, time-limited local arming can enable spoken confirmations."""
    def __init__(self):
        self.clear()

    def clear(self):
        self.binding = None
        self.expiry = 0

    def arm(self, scan):
        return_target(scan, 0)
        self.binding = (scan.scan_number, scan.mc().connection_id, scan.mc().revision)
        self.expiry = monotonic()+600

    def allowed(self, scan):
        if self.binding is None or monotonic() >= self.expiry or scan.worker or not scan._controller_ready():
            return False
        return self.binding == (scan.scan_number, scan.mc().connection_id, scan.mc().revision)
