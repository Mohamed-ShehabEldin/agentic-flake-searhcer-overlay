"""Conversation quality checks require no provider or serial device."""
import unittest

from tools.live_voice_dialogue import StageDialogueAudit, STAGE_TURNS


class DialogueTests(unittest.TestCase):
    def test_closed_prompt_and_repeated_questions_fail_even_without_motion(self):
        trial = StageDialogueAudit()
        for n in range(1, len(STAGE_TURNS) + 1):
            pending = 2 <= n <= 5
            events = [("App", "Status received.", pending)]
            if n == 1:
                events.append(("Assistant", "Got it, adjusting the stage.", False))
            if n == 6:
                events.extend([("App", "Clearance expired.", False),
                               ("Assistant", "Please check the yellow clearance strip above the field.", False)])
            if n in (8, 9):
                events.append(("Assistant", "Which move?" if n == 8 else "Which direction?", False))
            trial.record(n, events, local=False, pending=pending)
        with self.assertRaisesRegex(RuntimeError, "announced movement.*model delegation.*closed review.*repeated clarification"):
            trial.check()

    def test_duplicate_guidance_with_different_narration(self):
        audit = StageDialogueAudit()
        for n in (8, 9):
            audit.record(n, [("App", "Awaiting clearance.", True), ("Assistant", f"Reply {n}", True)],
                         local=True, pending=True)
        self.assertIn("repeated clarification", audit.issues[-1])

    def test_review_state_at_reply_time(self):
        audit = StageDialogueAudit()
        for n in range(1, len(STAGE_TURNS) + 1):
            events = [("App", "Connected." if n == 1 else f"Update {n}.", n != 1)]
            if n == 3:
                events.extend([("Assistant", "See the yellow strip.", True),
                               ("App", "Clearance expired.", False)])
            audit.record(n, events, local=True, pending=n == 2)
        audit.check()

    def test_silent_or_unfinished_dialogue(self):
        audit = StageDialogueAudit()
        audit.record(1, [("You", "Move up", False)], local=True, pending=False)
        with self.assertRaisesRegex(RuntimeError, "no completed response.*Incomplete dialogue"):
            audit.check()
