# Development

## Layout

Runtime imports belong under `flake_searcher/`. UI files are resolved through
`flake_searcher.paths` and must not depend on the shell working directory.
Current detector code lives in `flake_searcher/detector.py`; training-only code
lives under `flake_searcher/training/`. Historical and experimental scripts are
preserved under `research/` and are not runtime dependencies.

Do not commit generated `.flake-searcher/`, checkpoints, Python caches, local
image collections, or microscope captures.

## Tests

With the full Conda environment:

```text
conda run --name agentic-flake-searcher python -m unittest discover -s tests -v
```

Tests use fake serial and stage objects and do not require microscope hardware.
The model asset test is skipped only when TensorFlow is absent.

Before committing a dependency update:

```text
regenerate and review requirements/runtime.lock.txt and requirements/full.lock.txt
python deploy_flake_searcher.py --setup full --preview
```

The requirements locks contain hashes for all resolved packages. Update the
embedded SAM2 source checksum only when intentionally changing its pinned
commit. Update `assets/manifest.json` whenever a tracked model or checkpoint
identity intentionally changes.

## Protected local material

`flakes/`, ignored AI image collections, local SAM2 source checkouts,
checkpoints, root `datapoints/`, and local deployment examples are user material.
Repository maintenance must not move, delete, or rewrite them without explicit
backup and review.


## Check scan timing

Run this from the preview, using a separate trusted v0.4.0 checkout as the argument.

```text
python tools/benchmark_agent_scan.py ../flake-sreacher-overlay --runs 3 --settle 0.5
```

The script runs each version in a fresh offscreen Qt process. It uses a
simulated serial controller, 20 synthetic 640 × 480 images per scan, two
5× graphene detectors and PNG saving. It checks the order of serial commands,
filenames and image bytes across all runs. The third run mode also submits
offline status questions every 100 ms. It discards the first timing in each
mode. Omit `--settle` to remove the half-second delay for a stress test.

These timings cover local scan processing. They exclude real motion,
live screen capture, speech recognition, cloud latency and GPU contention
from running a local language model. Test those separately on the lab PC.

## Provider boundaries

See [in-app sessions](IN_APP_AGENT.md) for native context, recovery and approvals.
Use the [paired evaluation procedure](AGENT_EVALUATION.md) to evaluate unfamiliar
objectives. The following describes the earlier assistant.

The basic agent keeps the last 12 conversation entries in memory for the next
request. Switching providers clears the conversation. A temporary Codex
home keeps lab sign-in separate from the normal CLI profile. Login uses
the official CLI browser flow. The app removes this directory on normal
exit or sign-out. A crash can leave temporary files behind. Use individual
OS accounts and sign out of the browser on shared systems.

The assistant may propose one action per turn, including a list of X/Y
waypoints. Local code validates parameters, renders a preview and owns
all stage operations. An answer to a shared image
is advisory only. The port checker listens for the exact firmware greeting
at 2,000,000 baud by default, ignoring up to 31 startup lines. This is a compatibility
check. It cannot authenticate a board or measure its physical travel.


Browser sign-in uses the Codex app server model list. Session API keys
for OpenAI, Anthropic and DeepSeek are sent to a one-shot Python worker
over standard input. The worker uses fixed provider hosts and does not
follow redirects. No provider keys are saved in project settings. Avoid
debug logs or memory dumps on a shared PC. Catalog metadata varies.
OpenAI API effort presets are conservative guesses for reasoning families.
Codex, Claude and DeepSeek use capability information when available.

## Bench serial settings

Both Stage and Agent require the exact firmware greeting. The default
remains 2,000,000 baud. A bench build compiled with STAGE_BAUD=250000
takes the matching rate from Expert, FLAKE_STAGE_BAUD, or a plain ASCII
stage-baud.txt inside the home Agentic Flake Searcher folder, in that order. Never try a second
rate automatically. Keep the first reply error and invalidate the
coordinate reference on failure. Tests use simulated ports.

## Stage and focus contract

The shipped Nano firmware and manual connections remain X/Y. To opt into Z,
use Agent → Connect with a separately implemented, commissioned controller.
It must announce exactly `Flake Searcher v1 XYZ 6400` on a line at boot,
support 6400 steps/rev on each axis and use the same 2,000,000 baud speed
and signed axis command protocol as the XY sketch. For example, `Z -2`
must complete before replying `Z moved -2 steps.` Never add this greeting
to a board lacking working Z motion and its own travel protection. No Z pin
assignments or physical calibration are assumed. Software position counts
acknowledged commands and cannot detect missed steps or backlash.

Paths accept 2–128 integer step pairs, starting at (0,0), with a relative
extent of ±1000 per axis and 5000 total steps after scaling. These are
software budgets. The operator must check physical clearance. Segments
are planned in increments of at most 10 steps. A voice permit allows
combining adjacent steps on the same axis in the same direction up to
100 steps (about 39 ms of pulses at 0.4 rev/s). Slower rates target
40 ms with a floor of 10 steps. Never combine across camera samples.
Stop is checked before
each movement and again after the speed acknowledgement. A 1.5 s GUI
heartbeat, a deadline and exclusive stage ownership bound the worker.
Only an independent hardware stop can interrupt a blocking firmware move.

Set serial timeouts before writing and only when they change. Reassigning
the timeout reconfigures the Windows port. Short speed and move transactions
share a 2.5 s timeout. Larger moves retain a duration-based allowance.
Require complete newline-terminated replies, never repeat an uncertain
command, and show only the command phase, failure category and acknowledged
counts to the agent. Keep driver text and raw responses local.

The supplied XY sketch keeps its pulse delay until another speed command
or a reset. During exclusive corner and edge searches, send and verify
speed at the start of every camera increment. Consecutive chunks of up
to 50 steps on that same signed axis may reuse it for less than 100 ms
after the last acknowledgement. Recheck on a speed change, pause, new
increment or ownership change. Check for unsolicited bytes before dispatch
and halt on a queued startup greeting. A silent reset with a lost greeting
cannot be ruled out. Check cancellation and require the full move reply
for every chunk. XYZ controllers and other operations retain per-move
speed commands.

A speed reply in the supplied XY sketch reports whole revolutions per second
using integer division. At 0.4 rev/s the delay is 195 microseconds and the
text includes ~0 rev/s. Check the complete payload and LF or CRLF before
issuing a move. A missing LF is a framing failure even when the visible text
looks right. Read the fixed payload in bulk, allow a split CRLF only within
the original deadline and reject queued extra bytes. Keep the first failure
visible after closing the port. A failed speed acknowledgement precedes that
move. A failed motion acknowledgement leaves travel uncertain. Never restore
a prior coordinate by reconnecting or treating a new zero as home.

The Agent stage reading includes coordinate_reference. A new app connection
invalidates the old reference even when the port and counts match. Unchanged
since last Agent travel requires the same connection and command revision.
Null means unavailable. These readings do not grant approval or measure
displacement. To validate a return, compare features in the original and
returned views under unchanged optics and record any residual offset.
Keep port names and connection tokens local.

Smart Go indexes saved PNGs by field, coordinates, capture rectangle and
content digest for one scan. Register the original RGB field directly to two
settled frames. Require reciprocal SIFT matches, distributed inliers and
agreement within half a pixel. Use raw signed XY differences from overlapping
fields and verify both columns against the current direction map. A correction
targets 80% of the offset with a 1 px deadband, an 8% field limit and a
200-step combined cap inside the original return budget. Expire stale
reviews and cancel on a changed preflight. The final measurement is read-only.
Validate with test_smart_go.py and separately measure a supervised physical
return against the original photo before making claims about repeatability.

For Z, test with a safe dummy target first. Verify both directions,
mechanical limits, magnification, live refresh and working distance before
any sweep. The local worker samples 2–6 planes per side and the centre,
with 1–10 motor steps between samples and 400 ms settling time. It measures
Laplacian variance after smoothing the centre of each frame. Flat or heavily
clipped frames abort the sweep. An endpoint maximum or at most 5% contrast
between scores returns to the original plane. A hardware or capture fault
halts further motion. Test these assumptions against the actual camera
and stage before using the feature on a sample.

## Browser continuity check

Run `python tools/voice_soak.py --turns 300 --period 3000` in the test
environment with Chrome or Edge installed. This exercises a real local browser
socket, a tab switch, scripted recognition gaps, transient network errors and
mute changes. It substitutes synthetic input, output and model replies.
It then connects two pairs of local WebRTC peers using generated tones in
a muted browser. The test checks for silence before the first approved
reply, measures inbound energy during five mute cycles and checks that
the outgoing reply track is distinct from microphone input and carries
digital silence. It fails if the Live page synthesizes captions locally.
The live trial must exercise every turn. An acknowledged reply request
can still yield silence, especially after repeated instructions. Require
the native transcript and audio for each turn, including repetitions.
Check the actual microphone, provider, speakers and stage separately.

## Operator regression checks for every release

Before promoting a candidate, run Windows compatibility on the exact commit.
Require both the full checkout and the packaged installation to pass. After
publication check the published job and repeat on the installed lab copy.
Keep a failed run and its first failure visible. Fix the cause and rerun
the gate before calling the change verified.

From the matching test checkout in PowerShell, set $app to the installed
application root, $reference to a separate reference root and $tag to the
expected vX.Y.Z. Keep the report outside the install and repository.

~~~powershell
$state = Get-Content "$app\.flake-searcher\install-state.json" -Raw | ConvertFrom-Json
$py = Join-Path $state.environment_prefix 'python.exe'
& $py -I -B tools/operator_regression.py --app $app --expect $tag --baseline $reference --report "$env:TEMP\operator.json"
if ($LASTEXITCODE) { throw 'Operator regression failed' }
& $py -I -B tools/voice_soak.py --app $app --turns 150 --period 850
if ($LASTEXITCODE) { throw 'Browser soak failed' }
~~~

The operator runner checks imported module locations, rejects missing or skipped
cases and uses a temporary profile. The launcher test runs both Windows command
files offline with a recording stand-in for the installer. Independently trace
the lab desktop shortcut, any wrapper and environment overrides, current.txt,
saved stage baud and installed archive. Never infer the actual shortcut from a
clean test profile.

The continuous Qt scenario feeds synthetic final transcript events through the
live session. It covers unrelated and multilingual text, automatic discovery
without motor writes, a separate direction check, changed speed, a jog, a
search, spoken Stop, a return to a recorded field and a fresh window. The
runner fails if Stop requires reopening the call. It exercises all ordered
triples of Stop, listening gaps, tab changes and manual speed edits in one
session. Each intermediate step must reject stale approvals. Fresh setup must
still work after recovery. Check the motion and voice controls on all tabs at
small and desktop capture sizes. Delay the speed acknowledgement and interrupt
queued steps, holds and arrow motion before dispatch. Simulated camera
frames follow acknowledged steps. Detection results are supplied by the test.
Separate checks cover an existing connection, edited Stage settings, identical
short jog commands, stale permissions, controller faults, provider changes,
typed drafts, interruptions, reversed axes, detector selection and smart scans.
Add a failing regression for every newly reported operator failure.

The Windows workflow archives an aggregate JSON report per build. It compares
seven warmed samples against fixed v0.5.25 inputs for local jog dispatch through
simulated completion and image registration. A median above twice the reference
plus 20 ms fails the run. This is a stall detector. Review smaller changes and
also compare with the previous installed release on the same PC. The browser
log covers injected network errors, pauses, mute and resume and tab changes.
Extend the duration for long-session investigations.

Report synthetic, installed Windows, live provider and physical bench evidence
separately. A scripted transcript cannot measure recognition, language choice,
voice quality or model behavior. With permission and a signed-in operator,
repeat the conversation through the actual microphone and speakers, including
an unrelated turn, a language change, a spoken interruption, a typed correction
and a tab switch. Compare first caption and audible reply timing, accuracy and
continuity against the known good voice setup. Check the same detector on a
known target and blank field. Follow the supervised bench procedure in AGENTS.md
for motor feel, measured travel, frame overlap, interruption and candidate return.
Record untested items explicitly. Keep raw audio, personal paths, images, keys,
settings and individual lab data out of CI artifacts.

### Windows conversation check

Before release, include the spoken detector choice in the uninterrupted
operator test. Exercise verification after a tab change, a listening gap,
a manual setting change, questions during Review and a return from unrelated
conversation. Assert the instrument state separately from the dialogue.

Run `python -I -B tools/live_voice_dialogue.py --app . --expect 0.5.29` from the
matching Windows checkout to prepare a synthetic audio trial. Substitute the
current version. Add `--model MODEL_ID` to require the operator's exact selection.
Use the same browser profile as the operator. If that model is missing, stop
before live audio and resolve the account mismatch.
With the operator available to sign in and authorizing
ChatGPT service use, add `--live`. This uses a fresh browser sign-in, sends
generated speech to ChatGPT Live and uses a simulated stage. No room microphone
or real microscope images are needed. Keep the trial output local. Inspect
the answers as well as the final detector and port. Use the separate
`--scenario stage` trial for motion setup. It leaves a minute after the
second turn. Check the review immediately and again after the pause,
and use `--scenario stage --continue-detector` for a single signed-in
call covering expiry, port, detector and ordinary conversation. The
generated trial uses a muted, isolated Edge process and a generated audio
source. Keep the playback element enabled so the decoder runs. Check
inbound RTP energy on the playing track for every turn and fail on
any local speech call. Compare the NATIVE lines from the realtime
transcript with the panel results and inspect the full conversation,
including the actual port, search criteria, active detector, empty
second slot and acknowledged movement history after the topic change.
The detector audit rejects missing readings and failed detector calls
even if the final selection is correct. A spoken promise to check is
insufficient. Inspect the response to the unrelated conversation prompt,
then verify the replies to a default distance request and ambiguous
affirmations. These must produce zero motor writes. The stage trial flags missing
responses, a missed local setup request, movement announcements, references
to closed prompts, claims that a review opened when none was active at
reply time, and repeated questions. These English checks cover known failures. Inspect the
actual transcript alongside the review state even when the script exits zero.
Record failed turns, late
answers and unavailable services separately from automated regression counts.
