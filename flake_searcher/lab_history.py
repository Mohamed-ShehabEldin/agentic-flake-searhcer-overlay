"""Session-approved access to prior scan summaries. Never expose paths or old coordinates."""
from .agent import STARTERS
from .scan_history import now
from .instrument_tools import text


def lookup(tools, offset, link):
    from .desktop_review import available, confirm
    if type(offset) is not int or not 0 <= offset <= 10000 or type(link) is not bool:
        raise ValueError()
    p = tools.panel
    if not tools.history_allowed:
        if not available(tools) or not confirm(p, "Share prior scan summaries?",
                "Allow this conversation to read saved scan times, modes, counts, durations and "
                "starter detector labels? Custom names, paths, images and coordinates stay local.",
                "Share summaries") or not available(tools):
            return text("No historical data authorized.", True)
        tools.history_allowed = True
    rows = p.host.autoscan_tab.journal.past()
    known = {label + suffix for label in STARTERS.values()
             for suffix in ("", " · RGB", " · Contrast", " · Contours")}
    result = []
    for index, record in enumerate(rows[offset:offset+(1 if link else 12)], offset):
        result.append(dict(offset=index, started=record.started, ended=record.ended,
            duration_s=round(record.seconds, 2), stopped_after_s=record.stop_at,
            mode=record.mode, state=record.state, fields=record.fields, regions=record.regions,
            detectors=[d if d in known else "custom" for d in record.detectors]))
    linked = False
    if link and result:
        row = rows[offset]
        p.line("Local history", "Scan started " + row.started)
        linked = p.log.folder(row.folder, "Open scan folder")
    return text(dict(current_time=now().isoformat(), newest_first=result, total=len(rows),
                     folder_link_shown=bool(linked)))
