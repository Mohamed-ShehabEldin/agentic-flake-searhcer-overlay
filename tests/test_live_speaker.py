"""The receive-only Live connection cannot originate instrument requests."""
import unittest
from unittest.mock import Mock

from flake_searcher.live_speaker import LiveSpeaker, READ


class SpeakerTests(unittest.TestCase):
    def setUp(self):
        b = self.bridge = Mock(live=True, closed=False, reconnecting=False)
        r = self.runtime = b.runtime
        r.identity = (0, "selected", None)
        r.thread = "microphone"
        r.panel.call_speak.isChecked.return_value = True
        self.speaker = LiveSpeaker(b, "offer")
        self.speaker.start()

    def opened(self, name="reply", model="selected"):
        self.assertTrue(self.speaker.event(dict(id="speaker-open",
                                               result=dict(thread=dict(id=name), model=model))))

    def notify(self, kind, **params):
        return self.speaker.event(dict(method="thread/realtime/"+kind, params=dict(threadId="reply", **params)))

    def test_output_has_no_tools_or_command_input(self):
        self.assertEqual(self.runtime.rpc.call_args.kwargs["dynamicTools"], [])
        self.opened()
        self.assertTrue(self.speaker.event(dict(method="item/tool/call", id=104,
                                                params=dict(threadId="reply", tool="preview_voice_setup"))))
        self.assertIn("error", self.runtime.write.call_args.args[0])
        self.assertTrue(self.notify("transcript/done", role="user", text="the path is clear"))
        self.assertFalse(self.speaker.event(dict(method="thread/realtime/transcript/done",
                                                 params=dict(threadId="microphone", role="user", text="Stop"))))
        self.runtime.panel.line.assert_not_called()
        self.runtime.tools.call.assert_not_called()

    def test_muted_disconnected_and_closed_calls_do_not_send(self):
        self.opened()
        self.notify("started", realtimeSessionId="out")
        self.runtime.rpc.reset_mock()
        self.speaker.say("No answer SDP", "one")
        self.notify("sdp", sdp="reply-sdp")
        self.runtime.panel.call_speak.isChecked.return_value = False
        self.speaker.say("Muted", "two")
        self.runtime.panel.call_speak.isChecked.return_value = True
        self.bridge.reconnecting = True
        self.speaker.say("Stale", "three")
        self.runtime.rpc.assert_not_called()
        self.bridge.reconnecting = False
        self.speaker.say("Ready", "four")
        self.runtime.rpc.assert_called_once_with("four", "thread/realtime/appendText",
                                                 threadId="reply", role="user", text=READ + '"Ready"')
        self.speaker.close()
        self.speaker.close()
        self.speaker.say("Too late", "five")
        self.assertEqual(self.runtime.rpc.call_count, 2)
        self.runtime.rpc.assert_called_with("speaker-stop", "thread/realtime/stop", threadId="reply")

    def test_wrong_session_and_duplicate_caption(self):
        self.opened()
        self.notify("started", realtimeSessionId="out")
        item = dict(type="transcriptSegment", id="1", role="assistant", text="Read only.")
        for session in ("old", "out", "out"):
            self.notify("item/completed", item=dict(item, realtimeSessionId=session))
        self.notify("transcript/done", role="assistant", text="Read only.")
        self.runtime.panel.line.assert_called_once_with("Voice", "Read only.")

    def test_cannot_reuse_input_or_switch_models(self):
        self.opened(name="microphone")
        self.opened(model="unexpected")
        self.assertIsNone(self.speaker.thread)
        self.assertEqual(self.runtime.fail.call_count, 2)
        self.assertEqual(self.runtime.rpc.call_count, 1)
