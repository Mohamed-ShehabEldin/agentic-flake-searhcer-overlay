"""Smoke tests of the developer-only comparison runner. No provider or serial connection."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.compare_agent import fixture, grade_preview, replay, TRANSCRIPT


class ComparisonTests(unittest.TestCase):
    def test_simulated_pair(self):
        with tempfile.TemporaryDirectory() as root, ExitStack() as stack:
            folder = Path(root)
            t = fixture(stack, folder)
            picture = (folder / "stage.png").read_bytes()
            self.assertTrue(picture.startswith(b"\x89PNG"))
            panel = t.p
            def catalog():
                panel.catalog_ready([dict(id="fixture", effort=["on"], vision=True, tools=True,
                                          checked=True, can_disable_thinking=True)])
            stack.enter_context(patch.object(panel.transport, "ollama", side_effect=catalog))
            answers = iter([
                dict(role="assistant", content="Read only."),
                dict(role="assistant", tool_calls=[dict(function=dict(name="calibrate_axes",
                     arguments=dict(x_steps=800, y_steps=610, x_speed=.04, y_speed=.06)))]),
                dict(role="assistant", content="Awaiting approval.")])
            def send(investigation):
                self.assertTrue(investigation["think"])
                panel.other_lab.receive(dict(message=next(answers)))
            stack.enter_context(patch.object(panel.other_lab.transport, "ollama", side_effect=send))
            results = list(replay(t, "fixture", picture, True, 2))
            self.assertTrue(all(row["preview_matches"] for row in results))
            self.assertEqual(results[1]["question"], TRANSCRIPT)
            self.assertEqual(results[1]["position"], (0, 0))
            self.assertFalse(grade_preview(3, results[1]["draft"], "axis_setup"))
            self.assertFalse(grade_preview(2, None, "axis_setup"))
            self.assertFalse(grade_preview(1, None, None))
