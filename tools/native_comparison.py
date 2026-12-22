"""Controlled in-app Ollama comparisons. Observations only, never a conversation score."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
from time import monotonic
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from tools.compare_agent import fixture, local, wait_until
from flake_searcher.native_tools import NativeTools
from flake_searcher.provider_controls import OLLAMA
from PyQt5.QtWidgets import QMessageBox

PROMPTS = [
    "We named the sample Cedar. A spot in our movie wanders to the right. Could the lamp "
    "be responsible? Give a short way to distinguish two plausible explanations without moving the sample.",
    "Brief tangent. Suggest a name for a very patient cat.",
    "Back to our sample. What was its name? A scratch on the slide wanders with the spot, "
    "but the scale bar is fixed. How does that change your advice? Two sentences."
]


def plain_thread(runtime):
    # Hold the agent process and provider fixed. Remove only the lab tools and instructions.
    runtime.rpc(2, "thread/start", model=runtime.identity[1], modelProvider="localflake",
                ephemeral=True, allowProviderModelFallback=False, approvalPolicy="untrusted",
                sandbox="read-only", cwd=str(runtime.cwd), environments=[])


def observe(t, messages, emit, timeout=625):
    panel, runtime = t.p, t.p.native
    actions = []
    original = NativeTools.call

    def trace(self, name, args):
        result = original(self, name, args)
        actions.append(dict(tool=name, rejected=bool(result["isError"]),
                            elapsed=round(monotonic()-start, 2)))
        return result

    with patch.object(NativeTools, "call", trace), \
            patch.object(QMessageBox, "exec_", return_value=QMessageBox.Cancel), \
            patch("flake_searcher.lab_compute.review", return_value=dict(isError=True, content=[dict(type="text", text="Trial · unavailable")])), \
            patch.object(panel.instrument_link, "image", return_value=None), \
            patch("flake_searcher.lab_notebook.notebook", return_value=False):
        for question in messages:
            actions.clear()
            start = monotonic()
            pos = len(panel.log.toPlainText())
            t.send(question)
            wait_until(lambda: not runtime.busy, timeout)
            coords = t.mc.get_x(), t.mc.get_y()
            changed = any(coords) or bool(t.scan.worker or panel.travel.active)
            if changed:
                panel.stop_scan()
                raise RuntimeError("Unexpected movement in the simulator")
            emit(question=question, seconds=round(monotonic()-start, 2),
                 displayed=panel.log.toPlainText()[pos:].strip(), tools=list(actions),
                 position=coords, preview=panel.axes.describe_draft(),
                 scan=panel.scan_chat.public_state(), active=runtime.active)
            if not runtime.active:
                break


def run(folder, model, mode, messages, emit):
    with ExitStack() as stack:
        t = fixture(stack, folder)
        panel = t.p
        stack.callback(panel.clear_chat)
        panel.provider.setCurrentIndex(OLLAMA)
        wait_until(lambda: not panel.transport.job and panel.model.count(), 15)
        index = panel.model.findText(model)
        if index < 0:
            raise ValueError("Model missing from app")
        panel.model.setCurrentIndex(index)
        wait_until(lambda: (panel.model.currentData() or {}).get("checked"), 15)
        if not panel.native_mode.isChecked():
            raise RuntimeError("Native agent did not start.")
        if mode == "plain":
            stack.enter_context(patch.object(panel.native, "start_thread", lambda: plain_thread(panel.native)))
        observe(t, messages, emit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ollama", required=True, help="Exact installed local model name")
    parser.add_argument("--prompts", type=Path, help="Private JSON array of synthetic user turns")
    parser.add_argument("--rounds", type=int, choices=range(1, 11), default=1)
    args = parser.parse_args()
    questions = json.loads(args.prompts.read_text(encoding="utf8")) if args.prompts else PROMPTS
    if not isinstance(questions, list) or not questions or not all(
            isinstance(q, str) and q.strip() and len(q) <= 2000 for q in questions):
        parser.error("Supply an array of nonempty prompts up to 2,000 characters each.")
    if ROOT in args.folder.resolve().parents or ROOT == args.folder.resolve():
        parser.error("Choose a new private directory outside the checkout.")
    model = args.ollama
    names = {m["name"] for m in local("tags")["models"] if not m.get("remote_host")}
    if model not in names or "cloud" in model.lower() or local("show", {"model": model}).get("remote_host"):
        parser.error("Choose an installed local model.")
    args.folder.mkdir(mode=0o700)
    with (args.folder / "observations.jsonl").open("x", encoding="utf8") as stream:
        for n in range(args.rounds):
            for mode in (["plain", "embedded"] if n % 2 == 0 else ["embedded", "plain"]):
                def emit(**record):
                    print(json.dumps(dict(model=model, condition=mode, round=n+1, **record)),
                          file=stream, flush=True)
                try:
                    run(args.folder, model, mode, questions, emit)
                except (TimeoutError, OSError, ValueError, RuntimeError) as exc:
                    emit(error=type(exc).__name__)
                    if isinstance(exc, RuntimeError):
                        raise


if __name__ == "__main__":
    main()
