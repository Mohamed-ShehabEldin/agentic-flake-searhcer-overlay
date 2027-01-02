"""Exercise a specified Agentic installation without using a provider, microphone or stage."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
# Explicit names make accidental removal/renaming a failure, even during discovery.
CASES = {
    "test_live_speaker.SpeakerTests": """
        output_has_no_tools_or_command_input muted_disconnected_and_closed_calls_do_not_send
        wrong_session_and_duplicate_caption cannot_reuse_input_or_switch_models
    """,
    "test_dual_models.PairTests": """
        voice_cnn_selection_validates_without_waiting_for_tensorflow
        cnn_initialization_failure_or_stop_prevents_scan_travel
    """,
    "test_operator_workflow.OperatorWorkflow": """
        daily_then_chooser_then_reopen conversation_to_interrupted_search_and_return
        manual_and_voice_use_the_same_changed_settings
        interruptions_across_tabs_and_repeated_stops panel_stop_during_speed_ack_blocks_queue_hold_and_arrows
        visible_stop_and_end_voice_have_separate_effects cancel_reply_does_not_execute_draft
        reordered_interruptions_never_replay_a_review
        status_to_search_after_interruption delegated_choice_readback_and_manual_change
        review_questions_then_change_or_cancel goal_corrections_and_topic_changes
        noisy_detector_name_retains_filters_without_guessing
        direction_check_conversation connection_prompts_are_actionable timed_direction_followups_after_expiry
        native_speaker_and_local_controls_share_one_call native_setup_interruptions_in_each_control_strategy
        live_reply_ownership_across_turns live_instrument_questions_return_readings_not_promises
        split_instrument_readings_and_interruption
        delayed_status_followup_reads_current_state
    """,
    "test_live_voice_dialogue.DialogueTests": """
        equal_reply_counts_still_check_stage_facts
        adjacent_expiry_notices_preserve_exact_order_and_content
        native_direction_and_late_review spoken_readings_preserve_required_facts
        closed_prompt_and_repeated_questions_fail_even_without_motion
        duplicate_guidance_with_different_narration review_state_at_reply_time silent_or_unfinished_dialogue
        announcements_match_state_when_the_reply_arrives guidance_is_not_a_review_announcement
        moving_claim_followed_by_a_correction_still_fails promises_are_not_instrument_readings
    """,
    "test_agent.PolicyTests": """
        split_greeting_on_one_open_at_selected_rate port_busy_and_silent_and_wrong_device_are_distinct
    """,
    "test_motion_controller.StageBaudTest": "machine_setting_shared_across_launchers",
    "test_motion_controller.MotionControllerTests": """
        search_reset_banner_before_next_chunk_closes_port search_stop_between_chunks_prevents_dispatch
        search_missing_motion_ack_after_450_steps_no_retry incorrect_acknowledgement_invalidates_position
        delayed_lf_consumed_without_sending_again
    """,
    "test_browser_voice.LiveVoiceTest": """
        one_call_survives_stage_connection_and_tabs paused_recognizer_keeps_typed_replies_in_one_conversation
        call_output_toggle_leaves_input_and_provider_intact explicit_browser_for_every_connected_model_and_independent_voice
        typed_reply_streams_and_reconciles_once_without_losing_interleaved_lines
        live_assistant_captions_are_replaced_once spoken_tab_round_trip_keeps_voice
        blocked_sound_before_first_utterance no_downgrade_to_text_or_microphone
        auto_audio_and_expert_control_are_independent listening_recovers_only_within_the_active_call
        browser_reads_stream_then_final_only_suffix_once browser_synthesis_from_stream_with_interruptions_and_device_failures
    """,
    "test_native_runtime.NativeTests": """
        changing_provider_disposes_pending_tools_and_memory personal_stop_reaches_scan_worker_before_provider_cancels
        codex_cancel_drains_old_turn_without_losing_thread claude_cancel_ignores_late_text_and_preserves_completed_context
        personal_stop_before_provider_and_during_scan audio_requires_consent_and_only_starts_after_provider_ready
        numbered_region_readings_match_returns_and_reject_stale_positions
        spoken_stop_revokes_busy_review_without_losing_typed_draft
    """,
    "test_voice_motion.VoiceMotionTest": """
        live_final_once_only_gap_and_stop auto_axes_measures_swapped_and_reversed auto_axes_no_blind_y
        route_guard_even_during_speed_reply live_detector_corner_smart_overrides
        one_chip_and_multiple_chip_turns_in_simulated_camera wrong_stale_or_interrupted_setup_cannot_move
        finder_saves_hits_only_on_the_way smart_return_first_and_second frame_measured_with_synthetic_microscope
        live_connection_failure_is_read_only_and_explained cancel_inline_keeps_call_closes_port_and_stops_discovery
        late_setup_tool_cannot_reopen_review private_readings_stay_out_of_native_audio live_agent_and_stage_use_same_expert_rate live_direct_transcript_first_jog_only_connects
        live_direct_clearance_without_digits_only_on_current_motion_setup live_status_uses_audio_without_injecting_commands
        default_6000_camera_stops_after_one_clear_measurement_per_axis discovery_to_com3_on_live_final
        detector_library_synonyms_and_ambiguity same_live_utterances_in_all_strategies
        browser_status_during_scan_and_recovery_through_playback sustained_leg_swapped_axes_and_zero
        short_followups_and_speed_ceiling grid_row_and_scan_start live_scan_return
        short_clearance_for_one_line_and_missing_camera smart_scans_and_single_pass
        frozen_frame_no_further_motion connect_by_voice_and_typing_without_opening_unrelated_ports
        listening_gap_preserves_conversation_but_never_rearms direct_voice_images_single_use_and_revocation
    """,
    "test_scan_maps.ScanIntegrationTests": """
        real_mixed_files_and_reference stop_keeps_partial_and_journal skip_maps_keeps_all_photos_and_motion_plan
        failed_map_keeps_originals skip_from_agent_during_render
        abort_during_confirmation_preserves_previous_files abort_cancel_is_stop
    """,
    "test_visual_navigation.Navigation": """
        search_delayed_frame_requires_two_fresh_confirmations no_motion_after_low_confidence_or_stall
        corner_truncated_speed_after_completed_chunks serial_byte_loss_prevents_next_command_at_either_rate
        interior_to_top_left_with_partial_backlash multiple_chips_cross_gap_and_stop_at_full_base
    """,
    "test_travel.TravelTests": """
        approval_resets_when_resized_and_disconnected stop_between_speed_and_move
        partial_reply_preserves_only_confirmed_steps_and_no_retry slowing_continuation_keeps_step_budget_and_deadline
    """,
    "test_smart_go.WorkflowTests": """
        matching_counts_stop_or_stale_review change_after_review_cancels_correction
    """,
    "test_stage_map.SetupTests": """
        mapped_jog_label_and_changes_invalidate_approval corner_stop_during_first_command_blocks_next_chunk
        fresh_boundary_and_stage_share_6000_steps corner_review_uses_live_stage_speed_and_distance
    """,
}


def check_imports(app):
    modules = {k: m for k, m in sys.modules.copy().items()
               if k == "flake_searcher" or k.startswith("flake_searcher.")}
    bad = [k for k, m in modules.items()
           if not Path(m.__file__).resolve().is_relative_to(app / "flake_searcher")]
    if not modules or bad:
        raise RuntimeError(f"Unexpected application module origin: {bad}")
    return len(modules)


def measurements():
    """Fixed inputs shared by the reference and candidate. Excludes startup and hardware."""
    import numpy as np
    from flake_searcher.field_registration import features, match
    from test_voice_motion import VoiceMotionTest

    case = VoiceMotionTest()
    jog, vision = [], []
    try:
        case.setUp()
        case.mc.ser.delay = 0
        case.p.host.manual_tab.y_angle_bx.setValue(5)
        case.p.host.manual_tab.y_speed_bx.setValue(.2)
        case.v.arm([500]*4, None, direct=True)
        field = np.random.default_rng(84).integers(30, 225, (240, 320, 3), dtype=np.uint8)
        shifted = np.roll(field, (14, -27), axis=(0, 1))
        for i in range(8):
            before = len(case.mc.ser.writes)
            start = perf_counter()
            case.bridge.heard("Stage " + case.v.prefix + " up")
            case.t.wait()
            jog.append((perf_counter() - start)*1000)
            case.assertEqual(case.mc.ser.writes[before:], ["S 390", "Y 5"])
            case.assertEqual(case.mc.get_y(), 5*(i+1))
            start = perf_counter()
            shift = match(features(field), features(shifted), field.shape)
            vision.append((perf_counter() - start)*1000)
            np.testing.assert_allclose(shift.vector(), [-27, 14], atol=.5)
        return dict(samples=7, jog_ms=round(median(jog[1:]), 2), registration_ms=round(median(vision[1:]), 2),
                    packet=["S 390", "Y 5"], shift_px=shift.vector().tolist())
    finally:
        case.doCleanups()


def run(args, tmp, report):
    app = args.app.resolve(strict=True)
    if not (app / "flake_searcher/__init__.py").is_file():
        raise ValueError("Supply an application root containing flake_searcher")
    os.environ.update(QT_QPA_PLATFORM="offscreen", HOME=tmp, USERPROFILE=tmp)
    os.environ.pop("FLAKE_STAGE_BAUD", None)
    sys.path[:0] = [str(app), str(ROOT / "tests"), str(ROOT)]
    import flake_searcher
    check_imports(app)
    report["version"] = "v" + flake_searcher.__version__
    if args.expect and report["version"] != args.expect:
        raise RuntimeError("Application version differs from expected release")
    if args.baseline:
        path = Path(tmp) / "baseline.json"
        subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--app",
                        str(args.baseline.resolve()), "--measure-only", "--report", str(path)], check=True)
        report["baseline"] = json.loads(path.read_text(encoding="utf-8"))
    with ExitStack() as stack:
        stack.enter_context(patch("serial.tools.list_ports.comports", return_value=[]))
        serial = stack.enter_context(patch("serial.Serial", side_effect=AssertionError("Unexpected serial access")))
        stack.enter_context(patch("PyQt5.QtGui.QDesktopServices.openUrl", return_value=False))
        report["metrics"] = measurements()
        if not args.measure_only:
            names = [f"{cls}.test_{item}" for cls, cases in CASES.items() for item in cases.split()]
            suite = unittest.defaultTestLoader.loadTestsFromNames(names)
            class Result(unittest.TextTestResult):
                def addSuccess(self, test):
                    if hasattr(test, "completed_paths"):
                        report["interruption_paths"] = test.completed_paths
                    if hasattr(test, "restarted_after_stop"):
                        report["restarted_call_after_stop"] = test.restarted_after_stop
                    super().addSuccess(test)

            outcome = unittest.TextTestRunner(verbosity=2, resultclass=Result).run(suite)
            report.update(cases=names, ran=outcome.testsRun,
                          failed=[t.id() for t, _ in outcome.failures + outcome.errors],
                          skipped=[t.id() for t, _ in outcome.skipped + outcome.expectedFailures])
            if (not outcome.wasSuccessful() or report["skipped"] or outcome.testsRun != len(names)
                    or report.get("restarted_call_after_stop") is not False):
                raise SystemExit(1)
        serial.assert_not_called()
    report["verified_module_count"] = check_imports(app)
    if args.baseline:
        reference = report["baseline"]["metrics"]
        # Broad tripwire for repeatable stalls. Review smaller differences in the report.
        for key in ("jog_ms", "registration_ms"):
            if report["metrics"][key] > 2*reference[key] + 20:
                raise RuntimeError(f"Investigate synthetic timing regression in {key}")
    report["passed"] = True
    print(report["version"], report["verified_module_count"], "verified modules", report["metrics"])


def drain_test_objects():
    """Release test doubles and deferred Qt objects while QApplication still exists."""
    import gc
    from PyQt5.QtCore import QCoreApplication, QEvent
    app = QCoreApplication.instance()
    if app is not None:
        for _ in range(2):
            gc.collect()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            app.processEvents()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--expect", help="Expected vX.Y.Z")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--baseline", type=Path)
    group.add_argument("--measure-only", action="store_true")
    args = parser.parse_args()
    report = dict(passed=False, platform=sys.platform, scope="synthetic", live_audio=False, hardware=False)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            run(args, tmp, report)
    finally:
        drain_test_objects()
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
