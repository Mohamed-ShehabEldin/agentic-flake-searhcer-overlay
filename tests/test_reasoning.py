import unittest

from flake_searcher.agent import prompt
from flake_searcher.reasoning import effort_for, local_capabilities, local_request


class ReasoningTests(unittest.TestCase):
    def test_effort_tracks_activity_without_switching_to_low_or_disabled(self):
        levels = ["none", "low", "medium", "high", "max"]
        self.assertEqual(effort_for("auto", levels, False), "high")
        self.assertEqual(effort_for("auto", levels, True), "medium")
        self.assertEqual(effort_for("review", levels, True), "max")
        self.assertEqual(effort_for("high", levels, True), "high")
        self.assertEqual(effort_for("auto", ["none", "high"], True), "high")
        self.assertEqual(effort_for("default", levels, False), "")
        self.assertEqual(effort_for("auto", ["on"], True), "on")
        self.assertEqual(effort_for("auto", [], False), "")

    def test_local_data_drives_controls_without_guessing_from_model_names(self):
        for values, expected in (([True, False], ["on"]), ([False], []),
                                 (["medium", "high"], ["medium", "high"])):
            info = local_capabilities(dict(thinking=dict(values=values), capabilities=["vision"]))
            self.assertTrue(info["vision"])
            self.assertEqual(info["effort"], expected)
        self.assertEqual(local_capabilities({"capabilities": ["thinking"]}),
                         dict(effort=["on"], vision=False, tools=False))

    def test_local_role_boundaries_and_no_implicit_disable(self):
        text = prompt([{"user": "Check"}, {"assistant": "Which?"}, {"user": "A"}], {"motors": 2})
        for level in ("on", "", "medium"):
            packet = local_request("test", text, level)
            self.assertEqual([m["role"] for m in packet["messages"]], ["system", "user", "assistant", "user"])
            self.assertNotIn("motors\":2", packet["messages"][0]["content"])
            self.assertIn("motors\":2", packet["messages"][-1]["content"])
            self.assertEqual(packet.get("think"), {"on": True, "": None, "medium": "medium"}[level])


    def test_tool_options_follow_live_instrument_capabilities(self):
        from flake_searcher.local_tools import available_tools
        def props(data, name):
            fn = next(t["function"] for t in available_tools(data) if t["function"]["name"] == name)
            return fn["parameters"]["properties"]
        live = dict(motion_draft={"moves": [1]}, models=["custom"], awaiting_new_material_side="X")
        for name, key in (("move_stage", "source"), ("calibrate_axes", "observation"),
                          ("calibrate_axes", "source")):
            self.assertNotIn(key, props({}, name))
            self.assertIn(key, props(live, name))

    def test_native_requests_use_distinct_tools_and_readonly_chat(self):
        from flake_searcher.local_tools import decode_message
        for state in ({}, {"motion_active": True}, {"active_plan": {"steps": 12}}):
            request = local_request("test", prompt([{"user": "Hello"}], state), "on", True)
            self.assertNotIn("format", request)
            operation = next(t["function"] for t in request["tools"] if t["function"]["name"] == "instrument")
            self.assertEqual("stop" in operation["parameters"]["properties"]["action"]["enum"], bool(state))
        # A model saying it has prepared an action never creates an executable command.
        self.assertEqual(decode_message({"content": "I prepared a motion."}).action, "none")
        valid = {"name": "move_stage", "arguments": {"direction": "+X", "steps": 543,
                 "speed": 0.065, "explanation": "This is a preview."}}
        reply = decode_message({"tool_calls": [{"function": valid}]})
        self.assertEqual(reply.action, "move_stage")
        self.assertEqual(reply.explanation, "This is a preview.")
        self.assertEqual(dict(reply.edits), {"steps": "543", "direction": "+X", "speed": "0.065"})
        for calls in ([valid, valid], [{"name": "shell", "arguments": {}}],
                      [{"name": "instrument", "arguments": {"action": "move_stage"}}],
                      [dict(valid, arguments=dict(valid["arguments"], steps=1001))],
                      [dict(valid, arguments=dict(valid["arguments"], steps=-37))],
                      [dict(valid, arguments=dict(valid["arguments"], direction=""))]):
            with self.assertRaises(ValueError):
                decode_message({"tool_calls": [{"function": c} for c in calls]})
