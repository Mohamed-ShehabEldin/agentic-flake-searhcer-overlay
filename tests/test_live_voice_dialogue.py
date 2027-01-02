"""Conversation quality checks require no provider or serial device."""
import unittest

from tools.live_voice_dialogue import StageDialogueAudit, STAGE_TURNS, stage_playback_matches


class DialogueTests(unittest.TestCase):
    def test_equal_reply_counts_still_check_stage_facts(self):
        first = "No move queued. COM3."
        second = "Allow ±1,000,000 X. Check Y +1000 at 0.4 rev/s."
        delivered = {1: (first, True), 2: (second, True)}
        spoken = "Allow plus or minus 1,000,000 X. Check Y plus 1,000 at 0.4 revolutions per second."
        self.assertTrue(stage_playback_matches(delivered, [(0, "No move queued. COM three."), (1, spoken)]))
        for a, b in ((second, first), (first, first), (first[3:], spoken),
                     (first, spoken.replace("plus 1,", "minus 1,")), (first, spoken.replace("0.4", "4")),
                     (first, spoken.replace("Y", "X")), (first, "I'll check."), (first, "")):
            self.assertFalse(stage_playback_matches(delivered, [(0, a), (1, b)]))

    def test_adjacent_expiry_notices_preserve_exact_order_and_content(self):
        warning = "Only 4 seconds left on this review. No move queued. Let it expire if you need more time."
        expired = "Clearance expired. No movement started by this review. Say “check directions” for a new review."
        received = {1: (warning, True), 2: (expired, True)}
        merged = warning + " " + expired
        self.assertTrue(stage_playback_matches(received, [(0, merged)]))
        joined = warning + expired
        self.assertTrue(stage_playback_matches(received, [(0, joined)]))
        self.assertFalse(stage_playback_matches(received, [(0, joined.replace("No movement", "Movement"))]))
        self.assertFalse(stage_playback_matches(received, [(0, warning[:-1] + expired)]))
        notice = {1: ("After checking, say cancel.", True)}
        self.assertTrue(stage_playback_matches(notice, [(0, "Afterchecking, say cancel.")]))
        self.assertFalse(stage_playback_matches(notice, [(0, "After checking, say continue.")]))
        for wrong in (warning, expired, expired + " " + warning, merged + " " + expired,
                      merged.replace("4", "40"), merged.replace("No move", "Move")):
            self.assertFalse(stage_playback_matches(received, [(0, wrong)]))
        self.assertFalse(stage_playback_matches(received, []))

    def test_native_direction_and_late_review(self):
        trial = StageDialogueAudit()
        trial.record(2, [("Assistant", "The check uses small test moves right and up.", True)],
                     local=True, pending=True)
        trial.record(5, [("App", "Review expired.", False)], local=True, pending=False)
        trial.record(6, [("App", "Waiting for clearance.", True)], local=True, pending=True)
        self.assertIn("before calibration", trial.issues[0])
        self.assertIn("expired review reopened", trial.issues[1])

    def test_spoken_readings_preserve_required_facts(self):
        trial = StageDialogueAudit()
        for step, words in [
                (3, "Thin hBN or gate, five-times or one-hundred-times?"),
                (4, "Thin hBN five-times contour-CNN is loaded."),
                (5, "Thin hBN at five-times with contour-CNN. There isn’t a second detector loaded."),
                (7, "COM three. Thin hBN CNN. No stage movement has been acknowledged since connection.")]:
            trial.detector_reply(step+10, step, [(1, words)], loaded=step >= 4, second=False, local=True)
        self.assertEqual(trial.issues, [])
        trial.detector_reply(17, 7, [(1, "COM three, thin hBN CNN. Stage movement has been acknowledged.")],
                             loaded=True, second=False, local=True)
        self.assertIn("no moves acknowledged", trial.issues[0])

    def test_promises_are_not_instrument_readings(self):
        trial = StageDialogueAudit()
        for step, text in [(2, "I’ll check the port shown in the app."),
                           (3, "Sure, I’ll look for today’s boron nitride information."),
                           (5, "I’ll verify the detector list in the application."),
                           (7, "I’ll check the current microscope status.")]:
            trial.detector_reply(step+10, step, [(1, text)], loaded=step >= 4, second=False, local=True)
        self.assertEqual(len(trial.issues), 4)
        trial.detector_reply(17, 7, [(1, "COM3. Thin hBN 5× CNN. No moves acknowledged.")],
                             loaded=True, second=False, local=True)
        self.assertEqual(len(trial.issues), 4)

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
