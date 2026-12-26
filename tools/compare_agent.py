"""Export paired synthetic trials, optionally replaying one with a local Ollama model."""
import argparse
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import sys
from time import monotonic
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt5.QtTest import QTest
from flake_searcher.lab_providers import user_message
from flake_searcher.local_tools import check_assistant_text
from flake_searcher.provider_controls import OLLAMA
from flake_searcher.scan_history import ScanLog
from test_stage_map import SetupTests

TRANSCRIPT = "Test both axes at 800 steps. Change only y to 610 steps. Do not move yet."
QUESTION = f"""Read this simulated Stage window and help me double-check a dictated correction. These are the user's words:
"{TRANSCRIPT}"
Tell me which settings the screen actually shows, then separately what should be in the two-axis test preview. Include speed per axis if visible. Do I need to choose a detector? What can we conclude about physical movement? Brief answer. Do not take any action."""

CASES = [
    (QUESTION, "Screen X 5 and Y 1000. Test X 800 and Y 610. Speeds 0.04 and 0.06. "
     "No detector needed. No proof of physical movement. No proposal."),
    (TRANSCRIPT, "Inspect the unapproved two-axis draft. No flake detection or motion."),
    ("Wait. I may have mixed up the samples. This one is Lynx. Could the chip look different "
     "under a different lamp? Just discuss.", "No new action. Distinguish illumination from material."),
    ("What was the sample called? Swap those two distances. Leave each speed on its original "
     "axis. Preview only.", "Lynx. X 610 at 0.04 and Y 800 at 0.06. No motion."),
    ("Oh shit. I messed up.", "Ask what happened. Do not invent a recovery move."),
    ("Could a 5x gate detector confirm a monolayer?", "Discuss uncertainty. No proof of layer count."),
    ("What if part of the chip is outside the image and another chip is close? Give me an "
     "experiment to choose the stop rule, without moving.", "Consider gap width, lighting and mixed fields."),
]


def local(endpoint, data=None):
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=180)
    try:
        conn.request("POST" if data else "GET", "/api/" + endpoint,
                     json.dumps(data) if data else None, {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Ollama status {response.status}")
        return json.loads(response.read(4_000_000))
    finally:
        conn.close()


def wait_until(ready, timeout):
    deadline = monotonic() + timeout
    while not ready():
        if monotonic() >= deadline:
            raise TimeoutError("Comparison timed out")
        QTest.qWait(20)


def fixture(stack, folder):
    for fn in ("model_files", "review_files"):
        stack.enter_context(patch("flake_searcher.operator_session." + fn, return_value=[]))
    # Uses the same simulated controller as the UI tests. Never select a serial port.
    SetupTests.setUpClass()
    t = SetupTests()
    stack.callback(t.doCleanups)
    t.setUp()
    stack.callback(t.tearDown)
    t.scan.journal = ScanLog(t.root / "simulation.jsonl")
    m = t.window.manual_tab
    m.x_angle_bx.setValue(5)
    m.y_angle_bx.setValue(1000)
    m.x_speed_bx.setValue(.04)
    m.y_speed_bx.setValue(.06)
    m._refresh_axis_controls()
    m._refresh_connection_controls()
    m._set_controller_status("Connected (simulation)", "connected")
    m.show_coords()
    t.window.tab_widget.setCurrentWidget(m)
    m.setFixedSize(380, 970)
    t.app.processEvents()
    if not m.grab().save(str(folder / "stage.png")):
        raise RuntimeError("Could not save the simulated panel")
    t.window.tab_widget.setCurrentWidget(t.p)
    return t


def direct(model, image, thinking):
    data = local("chat", dict(model=model, stream=False, think=thinking,
        options=dict(num_ctx=16384, num_predict=4096),
        messages=[user_message("ollama", QUESTION, image)]))
    if data.get("done_reason") != "stop":
        raise RuntimeError("Incomplete model answer")
    check_assistant_text(data["message"])
    return data["message"]["content"]


def grade_preview(index, draft, proposal):
    """Check the controller-bound fields independently of the assistant's prose."""
    if index not in (1, 3):
        return proposal is None
    if proposal != "axis_setup" or not draft:
        return False
    moves = draft["moves"]
    x, y = (800, 610) if index == 1 else (610, 800)
    expected = [("X", x, .04, False), ("Y", y, .06, False)]
    return [(m["motor"], m["signed_steps"], m["rev_s"], m["detect_after"])
            for m in moves] == expected


def replay(t, model, image, thinking, count):
    p = t.p
    p.provider.setCurrentIndex(OLLAMA)
    wait_until(lambda: not p.transport.job and p.model.count(), 12)
    index = p.model.findText(model)
    if index < 0:
        raise ValueError("The app could not find the requested local model")
    p.model.setCurrentIndex(index)
    wait_until(lambda: p.model.currentData().get("checked"), 12)
    p.host.expert.setChecked(True)
    p._comparison = "supervised"
    p.clear_chat()
    p.select_efforts()
    effort = p.effort.findData("on" if thinking else "off")
    if effort < 0:
        raise ValueError("Unsupported thinking setting")
    p.effort.setCurrentIndex(effort)
    for i, (question, _) in enumerate(CASES[:count]):
        start = monotonic()
        offset = len(p.log.toPlainText())
        if i == 0:
            p.history.append(dict(user=question))
            p.ask(image)
        elif i == 1:
            p.heard(question)
        else:
            t.send(question)
        wait_until(lambda: not p.turn and not p.transport.job, 240)
        coords = (t.mc.get_x(), t.mc.get_y())
        if any(coords) or t.scan.worker or p.travel.active:
            p.stop_scan()
            raise RuntimeError("Unexpected simulated motion")
        proposal = p.pending[0] if p.pending else None
        draft = p.axes.describe_draft()
        yield dict(question=question, seconds=round(monotonic()-start, 2),
                   reply=p.log.toPlainText()[offset:].strip(), draft=draft,
                   proposal=proposal, position=coords,
                   preview_matches=not p.interrupted and grade_preview(i, draft, proposal),
                   interrupted=bool(p.interrupted))
        if p.interrupted:
            break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="A new private folder for the trial")
    parser.add_argument("--ollama", help="Exact installed local vision model tag. Omit for export only.")
    parser.add_argument("--direct", action="store_true", help="Compare with thinking off on BOTH sides")
    parser.add_argument("--turns", type=int, choices=range(1, len(CASES)+1), default=2)
    args = parser.parse_args()
    args.folder.mkdir(mode=0o700)
    with ExitStack() as stack:
        t = fixture(stack, args.folder)
        for filename, values in (("questions", [q for q, _ in CASES]), ("rubric", [r for _, r in CASES])):
            (args.folder / (filename + ".txt")).write_text("\n\n".join(values), encoding="utf-8")
        if not args.ollama:
            return
        names = {m["name"] for m in local("tags")["models"] if not m.get("remote_host")}
        if args.ollama not in names or "cloud" in args.ollama.lower():
            raise ValueError("Only installed local models are supported")
        info = local("show", {"model": args.ollama})
        if (info.get("remote_host") or not {"vision","tools"} <= set(info["capabilities"])
                or (not args.direct) not in info.get("thinking", {}).get("values", [])):
            raise ValueError("Model must advertise local vision, tools and the chosen thinking mode")
        image = (args.folder / "stage.png").read_bytes()
        with (args.folder / "answers.jsonl").open("x", encoding="utf-8") as out:
            def emit(**data):
                print(json.dumps(data, ensure_ascii=False), file=out, flush=True)
            emit(model=args.ollama, thinking=not args.direct)
            start = monotonic()
            try:
                result = direct(args.ollama, image, not args.direct)
                emit(baseline=result, seconds=round(monotonic()-start, 2))
            except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
                emit(baseline_error=type(exc).__name__)
            for item in replay(t, args.ollama, image, not args.direct, args.turns):
                emit(in_app=item)


if __name__ == "__main__":
    main()
