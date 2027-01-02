# Agentic Flake Searcher • handoff for the next developer

Start here if the original chat is gone. Read the [operator guide](docs/AGENT_GUIDE.md)
and [smart scan guide](docs/SMART_SCAN.md) with this file. This repository is
the experimental assistant. The [standard application](https://github.com/Mohamed-ShehabEldin/flake-sreacher-overlay)
is a separately deployable baseline. Share validated detector improvements
deliberately. Preserve the standard app's independence from chat providers.

## What we are building

A lab operator should be able to place a transparent overlay on an optical
microscope window, identify promising exfoliated flakes and return to them
with an XY stage. The operator cares about material, thickness, size and
intended use, such as a graphene gate or thin hBN. A colour match is a
candidate. It cannot establish layer count or device suitability. Preserve
the raw photos so a scientist can check both hits and misses.

**Design for someone new to the microscope.** Keep the ordinary workflow
short, in task order, with plain names, units, suggested defaults and an
obvious next step. Show choices when needed. Keep advanced parameters,
manual collection and checkpoints in Expert. Never hide Stop, travel limits,
the active detector, output location or a failed check. Check small capture
frames and Windows font metrics. A UI improvement must preserve overlay
origin and pixel dimensions. Keep double-click launchers and first-run
environment setup usable without a Python editor.

## Project map and invariants

- `main.py` launches `flake_searcher/main_window.py`. The overlay captures
  a trimmed screen rectangle via `image_frame_manager.py`. It is sensitive
  to monitor scale, occlusion, camera lag, exposure and white balance.
  The control panel starts on the left. Switching sides must preserve the
  global capture rectangle, including the trim and external move handle.
- **Stage** uses `manual_tab.py`, `motion_controller.py` and the stage firmware
  under `firmware/`. A port name or USB vendor is insufficient evidence of a
  compatible controller. Arduino and ESP hardware still need a compatible
  protocol. Coordinates count acknowledged steps, with no inherent conversion
  to microns, homing guarantee or obstacle sensing. Do not guess position
  after a disconnect or failed command. Preserve the first failure and
  require complete LF or CRLF replies before dispatch. During XY edge and
  corner searches, share the acknowledged delay only within one camera
  increment. Retain Stop and acknowledgement checks for each chunk of
  up to 50 steps. See the serial
  protocol checks in [development](docs/DEVELOPMENT.md). Stage readings compare
  connection tokens locally against the most recent Agent travel and scan.
  Expose only the comparisons. A matching reference cannot prove physical
  position, backlash, successful return or an unbroken electrical connection.
  Optional Smart Go uses original scan photos and two local live frames.
  Keep photo hashes, paths and descriptors local. Never infer a motor correction
  from a single return. Require separate review and fresh recheck per adjustment.
  Stop within one pixel, after three adjustments or 200 cumulative steps, on
  a stale review or without measured improvement. Never replay a failed move.
  See field_registration.py, return_map.py and smart_go.py.
- **Find** uses `a_eye_tab.py`, `library.py` and `pipeline.py`. Keep both
  detector slots pinned. A running worker retains the detector selection it
  started with. Check objective compatibility and preserve A/B overlap.
  `local_detector.py` handles JSON colour/contrast/contour formats.
  `detector.py` preserves the historical neural grid and class handling.
  Contours + CNN validates its fixed weight schema at selection. Keep the
  first TensorFlow build on the Find or Scan worker. Scan must prepare both
  pinned CNNs before travel, including on a blank starting field.
  Read [detector evidence](docs/DETECTORS.md) before claiming a winner.
  [Evaluation](docs/EVALUATION.md) explains the legacy nonzero-class caveat.
- **Scan** uses `autoscan_tab.py`, `chip_dialog.py` and `chip_scan.py`.
  Capture the starting field before motion. Smart zigzag defaults to one
  full base frame (under 2% chip). Edge mode turns earlier. Use independent
  X/Y travel caps. Clicking bare substrate sets a temporary colour reference.
  It never trains a detector. A frozen feed can defeat any vision loop.
  Three identical smart frames stop further travel, but compression noise
  can defeat this guard. Hardware disconnect must stay accessible.
- **Train** uses `training_tab.py`, `review_dialog.py` and `training/`.
  A review is per target and objective. Keep explicit photo selections separate
  from whole-folder imports, including on relocation. Multiple positives on one photo
  remain together in validation. Adaptive suggestions use confirmed examples.
  No automatic relabelling, overwriting, retraining or detector switching.
  Guided neural training needs both classes. SAM 2 is optional for expert
  sample collection. Preserve [the training workflow](docs/TRAINING.md).
  For guided neural regions, keep the full-resolution labels in the review.
  See region_editor.py and training/regions.py. Only green and orange pixels
  can supply examples. Keep protected blue pixels and flakes out of negative
  samples, including brush strokes and bulk fills. Preserve original v1
  reviews on import. Representative points guide suggestions only.
  Exact pixel selections take priority during subsampling. In the separate
  Contours + CNN workflow, candidate_dialog.py records explicit box choices.
  Keep training and detection crops identical in candidate_cnn.py. Never
  infer crop labels from a clicked point or silently accept unreviewed boxes.
- Preserve private reviews, capture folders and model versions across upgrades.
  Never commit personal photos, local labels, trained experiments, checkpoints,
  API keys, auth sessions or hardware profiles. Keep benchmark output aggregate.
  All 70 bundled detectors share models/examples. Keep their weights intact.
  Open file precedes the folder dropdown in Find. Both slots list exact
  filenames including extensions, with the validated detector type below.
  Each slot follows its successfully loaded model. The shared library includes
  112 metadata-stripped JPEGs distributed only as eight release assets.
  Keep the manifest pinned to their original release across app upgrades.
  Test downloads with temporary folders and synthetic ZIPs. Keep the shared
  flakes directory separate from app versions and preserve conflicting files.
  For third-party assets check provenance, compatibility and reuse terms.
  The public Flinder classifier is a separate experiment in
  `tools/compare_methods.py`. No external weights ship with this app.

On Windows, honor an explicit Conda selection first. Prefer the Miniconda
base interpreter's sibling `Scripts/conda.exe` before a PATH batch wrapper
for environment discovery. Keep the PATH fallback for other installations.

## How to finish a change

1. Read `git status`, recent commits, the relevant guide and tests before
   editing. Preserve unrelated work. Keep the other project independent.
   Update this handoff if behavior or assumptions change.
2. Reproduce failures with synthetic images and simulated serial responses.
   Include reversed axes, stop, disconnected or uncertain position, stale
   approvals, missing capture and unwritable output when applicable.
   Run `python -m unittest discover -s tests -v` in the project environment
   with `QT_QPA_PLATFORM=offscreen`. See [development](docs/DEVELOPMENT.md).
3. Inspect the actual Qt workflow at desktop and small overlay sizes. Follow
   the operator from first launch through review, cancellation and retry.
   Validate packaged assets with the native Windows workflow. The established
   test branch is `codex/windows-compatibility`. Compare the tested commit
   with the intended main commit. A source preview, a release tag and the
   installed launcher version are distinct.
   For every release require the [operator regression checks](docs/DEVELOPMENT.md#operator-regression-checks-for-every-release)
   on the Windows candidate and recheck the published installation. Keep the
   installed-module audit, both launchers, continuous scenario, browser soak
   and reference comparison. Add a regression for each operator failure.
   Fail the operator gate on any waveform restart caused by Motion Stop.
   Distinguish transcript replay from real conversation and bench evidence.
   Test delayed speed ACKs, held keys, queued jogs, repeat Stop, interrupted
   speech and post-recovery commands. Keep End voice separate from stopping
   motion. Never silently replay a draft, review or old movement after Stop.
4. Keep bench validation separate from simulation. First use an unseen known
   target and blank field. Check exposure, actual objective, overlay alignment
   and live refresh. Then verify tiny signed moves with clearance and a
   physical stop. Try a 2 × 2 scan, check overlap, model, output and stop
   response. Only then try a short bounded smart run on one chip. Record
   stage, OS, camera, objective, pitch, detector version and observed failures
   locally. Never claim hardware validation based on CI alone.

## The assistant's role

The long-term goal is an operator who can describe a scientific objective
conversationally, ask questions during a scan, inspect the evidence, and
revise a plan without navigating several panels. Treat example phrases as
tests of a more general capability. Prefer one state model, structured
actions, local validation and contextual choices over individual phrase
exceptions. Keep the original tabs useful for manual work.

- **Default in-app runtime.** Read [the runtime guide](docs/IN_APP_AGENT.md).
  Stay offline until the user connects. Use the native runtime once a model
  is available. Keep one connected chat. Expert and Shortcuts preserve the thread.
  Older transports are for regression comparisons only. Keep smart scan edits
  consistent across previews and the dialog. Tilt following needs a current corner.
  Shortcuts are optional. Find counts are instrument readings. Keep one
  microscope capture per turn and stationary field. Sharing pixels requires
  review or an explicit same-chat grant for that area. Never extend that area grant to the
  desktop, scan observer or saved sessions. Direct voice has a distinct
  revocable grant for one requested image per spoken turn on the current
  display during a live call. Keep motion codes masked in the Agent panel. Send only public detector labels.
  Direct voice treats an explicit current detector choice as confirmation.
  Review mode, stale requests and suggestions must never auto-apply. Preserve
  pinned scans. Live state may report a verified Windows COM number only,
  never a port list, path, hardware identifier or unverified selection.
  Exercise detector loading through the conversation before starting a scan.
  Answer combined instrument questions from current readings, including
  after a topic change. Never infer movement history from net coordinates.
  Audit spoken answers for content even when tool calls succeeded.
  Exercise both single and split transcript segments. Combine only
  read-only instrument answers for playback. Never join user commands
  across segments or delay Stop to wait for the next phrase. A delayed
  verification can reuse the last read-only question after playback expires.
  Read state again and forget the subject on unrelated input, Stop, mute,
  a listening gap or call end.
  In this mode the selected process owns the conversation. Pass ordinary messages
  unchanged. Keep native tool requests separate from generated prose. Use
  `native_runtime.py` for session transports, `native_tools.py` for app operations
  and `live_audio.py` for consented realtime audio. Preserve local state checks,
  step and rate separation, single-use approval, and local Stop. Return the
  actual connection result. Keep run reviews inline, tied to their
  exact proposal. Interruptions for corrections may retain editable drafts,
  never their approvals. The stage reading distinguishes active directions
  from a pending observation. Keep serial settings stable during replies
  and fail closed on incomplete lines. Test the same constraints on both
  native protocols. Recheck model behavior using new goals, interruptions,
  changed evidence and declines.
  Compare the actual GUI state and simulated controller log with each answer.
  Keep generated test conversations and account artifacts out of Git.
  Keep personal stop registration and dispatch local. A fresh direction check
  without explicit edits uses Stage steps and speeds (6,000 at 0.4 rev/s initially).
  Boundary previews default to a 6,000-step ceiling per axis, overridden by
  explicit Stage edits. Start with up to 1,000 steps and adapt to measured
  shift. No movement during the two-frame settling recheck. Preserve the
  finite reviewed bounds, 200-check cap per axis and 180-second deadline.
  Shorten the final increment to respect limits. Smart scans use one shared speed. Preserve
  explicit corrections, separate speeds and untouched manual settings.
  Acknowledged steps are not proof of travel. An unclear observation ends
  the check without guessing a side, advancing to Y or retrying. Explain
  expired inline reviews without rearming them.
- **Supervised agent test branch.** `supervised.py` shares the provider-specific threads
  with the read-only investigation, resetting them when changing modes. Only a structured
  proposal can reach the existing validators and confirmation UI. Keep model responses,
  local approvals, commanded deltas and observed image shifts distinct. Local notebook
  files are explicit imports and exports. `provider_audio.py` is a cancellable process
  receiving session credentials only on stdin. Never automatically send microphone clips
  to a chat provider. Replay multi-turn corrections, stale proposals, review disagreements
  and a stalled provider on a simulated controller for every change.
- **Read-only investigation preview.** The operator chooses the provider and model.
  Keep reasoning in the selected model. Expose measurements as tools with units,
  provenance and missing information. In `lab_thread.py` the pinned Codex App Server
  maintains one ephemeral isolated thread with dynamic tools. Verify isolation
  and model identity before sending text. `lab_providers.py` preserves native tool
  messages for the other providers. Keep threads private to one provider, model
  and session. Never send generated prose to the control parser. Validate unfamiliar
  scientific questions, changes of evidence and ambiguous conclusions on simulated
  instruments before adding capabilities. Do not infer parity from protocol tests.
- **Preserve the conversation.** In this experimental branch a connected model
  handles free-form turns. `operator_session.py` coordinates read requests,
  state changes, and read-only follow-ups. `motion_draft.py` resolves the
  signed movement and limits once for preview and execution. Only the local
  supervisor talks to the controller. Keep raw position distinct from jog
  settings, reviewed proposals, and measured shifts. Never infer orientation
  from step counts. Test corrections, interruptions and recovery using
  simulated stages and compare each live model response to the rendered
  proposal, physical command log and next model input. Passing scripted
  tests alone cannot establish conversational quality or lab readiness.
- **Keep the chosen provider.** `reasoning.py` selects effort by workload.
  Review checks the draft with the same model. Disagreements fail closed.
  Ollama capabilities come from /api/show. `local_tools.py` translates
  native calls through the same validators. Speech is a separate layer.
  Keep the approved motion, preview, spoken readback and controller in sync.
  Test replies arriving after scan completion and provider failures.
- **Reasoning and action are separate.** `agent_tab.py` handles typed,
  dictated and hands-free messages. `agent.py` defines allowed proposals
  and their schema. `agent_actions.py` builds instrument context, checks
  state and dispatches operations. `agent_transport.py`, `agent_api.py` and
  `provider_controls.py` support isolated ChatGPT/Codex login, OpenAI,
  Claude, DeepSeek and local Ollama. ChatGPT first-use setup is in
  `codex_setup.py`, with pinned official per-platform package digests.
  Agent opens the browser URL returned by Codex app-server account/login/start.
  Avoid requiring manual CLI installation or API keys for ChatGPT account login.
  The offline guide is deterministic.
  No AI account is needed for detection, scanning or training. Never put
  a provider call on the detector or motor loop. Local Stop must work
  during a stalled request. A command already sent can still complete.
- **Context has limits.** For the basic chat payload send only the recent 12 entries, necessary
  instrument readings, ten structured session events and a redacted draft. Keep paths and personal names
  out of generated context. The actual objective is operator-verified.
  A vision-capable model receives one previewed, approved frame at a time.
  An image alone never authorizes action. The training coach gives advice. No unrestricted PC
  control, continuous provider video, shell execution or self-modification.
  Local image checks, candidates and folder links appear in chat.
- **Plan once, review before moving.** `quick_scan.py` and `scan_edits.py`
  hold the draft, proposals and undo/redo. A plan can use a temporary
  starter without replacing Find's detector. Ask for missing targets.
  Match the lowest available objective only as a suggestion. Never invent
  a missing detector. Offer a trusted user file or guided training instead.
  `trial.py` estimates overlap from 2 × 2 images. Suggestions need review.
  Do not silently promote a trial into a full scan.
- **View axes differ from motor axes.** `axis_guide.py` and `stage_map.py`
  probe each positive motor independently. Ask where NEW material enters.
  Save only a reviewed pair of perpendicular directions. Confirm reuse,
  allow retesting after changes and invalidate stale approvals. Agent
  jogs and reviewed grids, trials and smart plans respect this mapping.
  Manual Stage, Regular from Scan and custom paths keep raw coordinates.
  Smart from Scan uses a current confirmed mapping when available. A found
  corner determines inward signs. Vertical-first exchanges pass order,
  never X/Y meaning. Review corner increments and limits per raw motor.
  Edge and corner reviews default to 1,000,000 steps per axis. Accept 1 to
  2,147,483,647 whole steps. Never infer clearance from that value. Require a
  review from the current position. Use up to 1,000 steps on the first check
  per axis and adapt up to the reviewed increment (at most 6,000).
  For ambiguous side measurements only, a confirmed tilted top or bottom
  may be excluded to test continuous substrate at the side of the image.
  This fallback cannot confirm a corner. Preserve the independent limits of
  200 increments per motor and 180 s, and separate scan/return limits.
  Stop on unreliable motion or loss of a single connected surface.
  Smart Framing uses framing.py for measured overlap. Keep intermediate
  captures in memory. Regular and Smart scans with detectors default to
  lossless hits plus small JPEG previews of misses. Preserve **All frames at
  full quality** for validation and trials. Only lossless files can serve
  as Smart Go references. In scan_maps.py a background task builds one tile
  at a time, then renders approximate maps after travel. Maps never control
  motion or detector choices. Skip drops map outputs, Stop keeps a partial
  run and confirmed Abort removes only unchanged files owned by this run
  through scan_files.py. Never recursively delete an output folder.
  Keep signed limits visible and test both pass orders on all eight mappings.
- **Dialogue and safety.** `stage_plans.py` and `travel_controls.py`
  supervise bounded travel, return, focus and supported Z sweeps.
  `scan_memory.py`, `scan_history.py`, `field_dialogue.py` and
  `scan_alerts.py` separate current-run positions from historical metadata.
  Never navigate to an old session's coordinates. The legacy voice return
  switch applies only to that scan. Hands-free XY uses voice_setup.py,
  voice_motion.py and voice_routes.py. Bind a local 1–60 minute rectangle to
  one session, view, controller, Z and axis map. Require one fresh final spoken
  code per reviewed action. Never narrate codes or include them in model input.
  Check each endpoint before starting and every command under the controller
  transaction lock, including after speed ACK. Revoke on Stop or session loss.
  Keep Z outside the voice grant. port_check.py checks a dedicated reservation exclusively
  or iterates known stages and eligible Arduino and Nano USB adapters on a
  Direct request. Recheck identity before and after, skip built-in ports,
  and stop on the first firmware match. Stage and Agent share one receive-only check and baud
  override. Direct uses an inline cancellable check. Preserve the per-machine
  stage-baud.txt fallback across both launchers. Keep fragmented reads within one open and a four-second
  deadline. Never queue movement across connection or retry a fault.
  Direct accepts typed or final voice requests locally. Bind Live Audio control
  to the active signed-in bridge, current thread and valid local state.
  Handle committed transcript segments, voice frames and flat user finals.
  Suppress mirrored notifications and require fresh evidence after a gap. Never dispatch deltas, model replies or duplicate IDs.
  Never insert local challenge digits into a prompt. The user’s spoken audio,
  including codes, goes to the selected recognition service. Disclose this.
  Store dedicated-stage-port.json outside the repository only on explicit
  selection after greeting verification. Reject stale bindings and never
  infer identity from a COM name. Never let a model select or remember a port.
  Direct is preselected at the top of Agent, with the mic and motors off.
  spoken_setup.py binds a spoken clearance review to the active voice,
  settings, view, controller and position. Keep it for up to 120 seconds during
  ordinary dialogue. Revalidate before execution. Default reviewed travel is
  independent of pitch and uses DEFAULT_SEARCH_STEPS. Keep digits out of synthesized
  speech. Direct motion setup alone accepts an explicit clearance sentence
  in the live pending review. A connection request never starts setup.
  Test both connection prompts verbatim as the next spoken turn. A bare
  yes must explain the missing path check without approving or resetting it.
  On expiry discard the review and challenge. Direct may retain read-only
  follow-up context until a topic change or two minutes of inactivity in the same session and view.
  Test the actual time between turns, including a review expiring mid-dialogue.
  A model call can arrive before the final input transcript. Keep
  preview_voice_setup read-only. Only a verified operator request can
  open a live review. Ignore blank transcripts and test late tool calls.
  Keep command policy independent of audio output. Signed-in ChatGPT
  Live supplies WebRTC audio in A–D. In B–D the microphone peer must
  never play its own automatic replies. live_speaker.py opens a separate
  ephemeral thread with no tools. Its browser sender is a separate graph
  producing only digital silence. Never attach a microphone to that peer.
  Route its events before the input handler. Only the input thread can
  authorize commands. Quote readings and completed replies as data in
  appendText on the tool-free speaker thread only. Never inject them as
  user input on the microphone thread or synthesize the captions. Keep Browser
  speech separate. Exercise interruptions, approval expiry, gaps, mute,
  late and duplicate tool answers and ordinary conversation. Test generated
  stage and detector dialogue on Windows. Inspect every provider transcript
  alongside the panel and actual inbound energy before a voice release.
  auto_axes.py measures X then Y once each using the Stage speed and
  at most 1,000 steps. Require both settled comparisons on each axis.
  Keep status speech separate from user input. Voice moves may group
  same-direction XY packets up to 100 steps, with a fresh permit check
  before and after every speed acknowledgment.
  voice_workflow.py handles local final speech for detectors, focus, results,
  scan edits, alerts and chat controls without a stage. Keep model tools
  limited to bundled detectors. voice_detectors.py also accepts direct
  local requests for regular .flake.json files in the library models folder. Bind detector reviews to voice source, view and expiry.
  Direct motion accepts only final local commands with a session prefix and
  unchanged settings. Model proposals always require review. voice_line.py
  handles short final follow-ups, measured one-field travel and straight passes
  using the existing scan worker and local detector. Do not extend a moving
  job or exceed its reviewed speed when processing a follow-up. Test with
  tests/test_voice_motion.py and simulated serial. Dictation fills a draft. Use voice_policy.py for independent
  strategy and engine selection. Automatic uses signed-in ChatGPT WebRTC,
  local speech for Offline guide and Ollama, and Browser speech for other
  compatible providers. B is the default. A retains conversational tools.
  C and D can accelerate proposals, never bypassing clearance. Keep the
  waveform and local voice preferences independent of the model. Clear the
  old account's audio route on provider changes. The waveform explicitly
  starts the selected mode after page authentication. Expert adds browser
  setup and a local speaker test before Start. The call belongs to the window.
  Preserve it across tabs, while dropping motion grants, sharing and pending
  reviews. End on window hide, minimize or close. Test transitions and
  connection changes in test_browser_voice.py and test_voice_motion.py. Browser
  recognition defaults to the browser locale. Its language and the local
  speaker selection are independent. The signed-in page can also offer
  explicit ChatGPT live audio. A brief recognition gap within an active call
  drops pending speech, revokes stage access and may resume listening only.
  Recover temporary network errors with capped backoff. Pause on
  repeated unexplained interruptions while retaining typed input and spoken output. Never
  resume automatically after End, permission denial or socket loss. Report local
  playback errors without switching routes. Recognition may use the browser
  vendor's service. Send
  only final utterances to the selected model and synthesize locally.
  Direct ChatGPT WebRTC and OpenAI realtime require distinct opt-ins.
  Keep credentials in the isolated runtime and never change audio paths
  on failure. Stream only assistant text into a temporary ResultChat block.
  Discard it before final rendering, interruption, reset and export. Keep
  diagnostics to allowlisted error classes. Legacy hands-free sends final speech. System and Local English worker previews arrive on
  stderr. Only an explicit Use draft click may copy tentative dictation
  into the editor. Keep previews out of history and action handling. Only a
  successful current worker's stdout supplies final text. Material names
  live in `material_words.py`. Preserve transcripts in the editor and model
  conversation. Resolve names only in the detector lookup or other explicit
  tool context. Ask before acting on an ambiguous target. Stop, cancel,
  disconnect and changed setup must invalidate stale requests.
  `training_guide.py` advises from review counts.
- **Local state.** The home folder `Agentic Flake Searcher` contains personal
  reviews, `models/`, scan outputs by default, `stage-directions.json` and
  `scan-history.jsonl`. Clearing chat leaves saved runs and calibration
  intact. Custom outputs can live elsewhere. For deployment distribute
  the Agentic release's `Agentic-Flake-Searcher-Deploy.zip`. Its `Start Agentic Flake Searcher.cmd`
  installs to `app/<tag>` under this home folder. Run `Check Agentic Windows.cmd`.
  The source ZIP's top-level `Start Agentic Flake Searcher.cmd` and
  `Check Agentic Windows.cmd` run in place. Never present source as Deploy.

## Current evidence and next work

The last pre-lab audit used simulated motion, mocked chat transports and
native application tests. In `tools/benchmark_agent_scan.py` a 20-field
dual-detector simulation with 0.5 s settling, one warm-up and two timed runs
gave medians of 10.69 s for standard, 10.55 s for Agentic idle and 10.66 s
with frequent local status queries. Serial commands, filenames and image
bytes matched. This small timing check cannot establish equivalence on a
real microscope or a live paid account.

Next collect real Windows lab evidence using step 4 above. Check microphone,
speech language, provider authentication, signed XY motion, reversal backlash,
focus, camera delay and edge masks. Record missed flakes and distractors with
reviewed labels before changing thresholds. Experimental needs include tilt
tracking on irregular chips, a locally trained crop classifier with matched
optics, and richer user-approved visual reasoning. Keep them separate from
features already validated.

## Let an existing agent run the experiment

Start with the [external agent simulator](docs/EXTERNAL_AGENT.md). The host agent
owns its planning and history. Expose measurements and validated previews through
`instrument_tools.py`. Keep provider-specific chat logic out of the MCP transport.
Test the actual app link separately from the simulator. Verify tool results against
Qt state and reject unapproved motion. Keep raw images and credentials out of Git.
Expect ordinary variation in plans, language and tools. Assess intent, scientific
reasoning, uncertainty and actual outcomes. Repeat matched trials with fresh goals
before attributing performance differences to the integration. Investigate individual
safety failures immediately. Check model identity, context, tool visibility, permissions,
history and timing. Never infer parity from unit tests. See the [native evaluation
procedure](docs/AGENT_EVALUATION.md). Keep physical checks distinct from judgments
about reasoning. No conversation-specific response rules or prescribed tool sequences.

## Earlier supervised assistant comparison

Run `python tools/compare_agent.py ../new-trial` from a source checkout with the test
dependencies. Choose a new directory outside the repository. Export is offline. The
fixture renders a real Stage panel with simulated hardware and saves a PNG, questions
and a separate rubric. Keep the rubric away from the model.

- Start fresh in the provider's own app. Match the exact model and effort. Attach
  the PNG with the first question. Ask the follow-ups in order. Log what the model
  saw, said and requested. Record guesses and missing evidence as well as successes.
- For an installed local model, add `--ollama qwen3.5:9b-q4_K_M --turns 7` to the
  export command. It compares the first question through the local API and the
  supervised app, then continues in the simulated app. The optional `--direct` flag
  disables thinking on both sides when supported. Keep those results separate.
  No cloud models, serial ports, microphone, real images or movement approvals are
  needed. The spoken turn replays a transcript at the speech handler. Evaluate the
  recognizer separately with the same synthetic audio in each route.
- Inspect `answers.jsonl`. The preview score checks the pending action, signed
  distances, per-axis speeds and detector flags. A correct preview alone says
  nothing about the quality of an explanation. Review it against the rubric.
  Compare image interpretation, follow-up continuity, tool arguments, actual
  state and response time separately. Repeat trials before drawing conclusions.
- Add new scientific questions and vary settings. If direct answers are clearer,
  inspect what context or tools the app added, omitted or replayed. Avoid fixes
  that recognize a particular sentence. Keep raw conversations out of Git.

## Native lab sessions preview

Read [the native operator guide](docs/IN_APP_AGENT.md) before changing the Agent menu.
Ordinary chats stay temporary. Opt-in checkpoints preserve the native runtime log.
Never archive runtime homes, credentials or approval objects. Treat recovered history
as stale. The scan observer consumes existing overlays only under bounded consent.
Enforce read-only turns for observations and training in the tool dispatcher.
Handle delayed results identically across the two runtime protocols. Keep Stop local.
Use the simulated controller for routine testing. Desktop navigation requires a
disconnected stage, fresh reviewed target and one local approval per event.

## Display scale

Keep ViewSettings immutable and session-local. Only screen capture workers
(including Agent rechecks) and scan workers opt into live adjustments. Folder
checks pass decoded arrays too. Keep file checks and chip navigation independent.
Test zoom, reference colour, fixed physical dimensions and dual-model overlap
with tests/test_view_settings.py. A crop alone does not indicate zoom.
An explicit minimum area uses captured px². Find defaults to no live area
cutoff on every detector. Keep detector.py frozen for file evaluation and use
neural_view.py for live neural area changes. Only the
matched examples use the paired local override. Auto saves an explicit
reference mode and re-estimates it from every field. Keep local and border colour
prototypes separate. Preserve CNN verification and the full-frame file path.
