"""Reconcile final user speech on a single authenticated WebRTC call."""
from time import monotonic


def transcript(item):
    if item.get("type") == "frame":
        channels = item.get("channels")
        if isinstance(channels, dict):
            return channels.get("voice_transcript")
    if item.get("type") == "transcriptSegment":
        return item


class LiveTranscript:
    def __init__(self):
        self.session = None
        self.last = {}
        self.interrupted = False
        self.flat_started = False

    def gap(self):
        self.interrupted = True
        self.flat_started = False

    def matches(self, item):
        session = item.get("realtimeSessionId")
        if session is None:
            return True
        if not isinstance(session, str) or not session:
            return False
        if self.session is None:
            self.session = session
        return session == self.session

    def accept(self, role, text, route):
        # Compatibility notifications can mirror the same canonical item.
        # Distinct item IDs on the same stream may be intentional repetitions.
        now = monotonic()
        value = " ".join(text.casefold().split()).strip(" .!?")
        previous = self.last.get(role)
        if previous and previous[0] == value and now - previous[2] < 5:
            if route != previous[1] or route == "flat" and not self.flat_started:
                return False
        self.last[role] = value, route, now
        if role == "user":
            self.flat_started = False
        return True
