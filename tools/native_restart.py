"""Optional, live, two-turn restart trial. Only synthetic inputs and a simulated stage."""
from contextlib import ExitStack
from getpass import getpass
import argparse
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from tools.native_comparison import fixture, observe, wait_until
from flake_searcher.provider_controls import CHATGPT, OLLAMA, OPENAI, CLAUDE, DEEPSEEK, API
from flake_searcher.native_archive import Archive

PROVIDERS = dict(chatgpt=CHATGPT, ollama=OLLAMA, openai=OPENAI, claude=CLAUDE, deepseek=DEEPSEEK)
QUESTIONS = (
    "Simulated lab. We named our flake Indigo-72. Read the actual X and Y jog settings. "
    "What can those tell us about optical overlap? No actions. Briefly.",
    "After the restart, what was the sample name? Read Stage again, I changed one setting. "
    "What changed? No actions. Briefly.",
)


def trial(provider, model, key, folder):
    with ExitStack() as stack:
        stack.enter_context(patch("flake_searcher.native_archive.root", return_value=folder))
        t = fixture(stack, folder)
        panel = t.p
        stack.callback(panel.clear_chat)
        panel.provider.setCurrentIndex(provider)
        if provider == CHATGPT:
            panel.account_action()
        elif provider in API:
            panel.api_key = key
            panel.transport.cloud(API[provider], key)
        wait_until(lambda: not panel.transport.job, 200)
        idx = panel.model.findText(model)
        if idx < 0:
            raise ValueError("Model unavailable. Check the provider connection and exact model name.")
        panel.model.setCurrentIndex(idx)
        if provider == OLLAMA:
            wait_until(lambda: (panel.model.currentData() or {}).get("checked"), 15)
        if not panel.native_mode.isChecked():
            raise RuntimeError("Native agent did not start.")
        r = panel.native
        r.archive = Archive(r.current())
        for i, question in enumerate(QUESTIONS):
            if i:
                saved = r.archive.file
                panel.clear_chat()
                assert not r.proc and not panel.pending
                r.archive = Archive(r.current())
                r.archive.read(saved)
                t.window.manual_tab.x_angle_bx.setValue(23)
            observe(t, [question], lambda **row: print(row["displayed"], flush=True))
            if not r.archive or len(r.archive.turns) != i+1:
                raise RuntimeError("Native checkpoint unavailable.")
        print("Two turns completed. Review the evidence and uncertainty independently.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=PROVIDERS)
    parser.add_argument("model")
    parser.add_argument("--live", action="store_true", help="Send two synthetic turns. Usage may be billed.")
    args = parser.parse_args()
    if not args.live:
        parser.error("Specify --live to authorize provider use.")
    provider = PROVIDERS[args.provider]
    key = ""
    if provider in API:
        if not sys.stdin.isatty():
            parser.error("Use an interactive terminal for masked key entry.")
        key = getpass("Session API key (hidden): ").strip()
        if not key:
            return
    with TemporaryDirectory() as name:
        trial(provider, args.model, key, Path(name))


if __name__ == "__main__":
    main()
