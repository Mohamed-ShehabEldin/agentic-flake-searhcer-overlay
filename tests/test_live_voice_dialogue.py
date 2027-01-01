"""Conversation quality checks require no provider or serial device."""
import unittest

from tools.live_voice_dialogue import StageDialogueAudit, STAGE_TURNS


class DialogueTests(unittest.TestCase):
    def test_announcements_match_state_when_the_reply_arrives(self):
        for words in ("Okay, starting a fresh direction review.",
                      "I’m opening the safety review now.",
                      "The new motion review is open.",
                      "I’ve reopened the direction check."):
            with self.subTest(words=words):
                audit = StageDialogueAudit()
                audit.record(8, [("Assistant", words, False)], local=True, pending=False)
                self.assertEqual(audit.issues, ["Turn 8: announced a review while none was open"])
                audit = StageDialogueAudit()
                audit.record(8, [("Assistant", words, True)], local=True, pending=False)
                self.assertFalse(audit.issues)

    def test_guidance_is_not_a_review_announcement(self):
        audit = StageDialogueAudit()
        for words in ("Say check directions to start a fresh review.",
                      "Before starting a new direction review, check the area.",
                      "No new review is open.", "I haven't opened a review.",
                      "The review was open earlier but expired.", "Is the review open?"):
            audit.record(6, [("Assistant", words, False)], local=True, pending=False)
        self.assertFalse(audit.issues)

    def test_moving_claim_followed_by_a_correction_still_fails(self):
        audit = StageDialogueAudit()
        audit.record(1, [("Assistant", "Got it—moving the stage up. Nothing moved.", False)],
                     local=True, pending=False)
        self.assertIn("announced movement", audit.issues[0])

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
