# Working with the microscope in one chat

Connect a provider and select a model in **Agent**. Use the same chat for
questions, planning, corrections and scan updates. **Shortcuts** offers
optional controls. Hardware operations require local review. A proposed
operation may expire. Check the stage before requesting another review.
Use **Stop** or **Esc** to interrupt motion without waiting for a provider.

See [the in-app agent guide](IN_APP_AGENT.md) for sharing permissions,
provider differences and saved sessions. Some examples below give exact
phrases for the rule-based **Offline guide**. Connected models can use
their own wording and may need clarification.

## What each control stops

| When you want to… | Use | What happens |
|---|---|---|
| Halt motion | **Stop motion**, **Stop scan**, **Esc** in Agentic or say “stop” | Cancels queued steps, holds, arrow motion and pending movement reviews. The current motor command may finish. Partial results are kept. The call stays open. |
| End a conversation | **End voice**, the handset or say “stop listening” | Turns off the microphone and ends voice-controlled travel. Use Esc to stop independent motion. |
| Read silently | Uncheck **Speak replies** or say “mute replies” | Keeps listening and showing text. |
| Cancel the current text answer | **Cancel reply** | Withdraws pending proposals and preserves the unsent draft. Use Esc to stop the stage. |
| Skip map generation | **Skip maps** | Keeps photos and allows an active scan to continue. |
| Discard a bad scan | **Abort…** | Stops first, then asks whether to discard this run. Cancelling that question keeps the stopped run. |

After Stop, ask to set up motion again before requesting another move.
A stop also cancels pending work and can interrupt a text reply. A live call
remains connected unless you explicitly end it or the session is lost.
For urgent interruptions keep the independent physical stop accessible.
Speech recognition can be delayed or unavailable.

## Check and move from Agent

Motor-only tests need no detector. For a flake check, first ask “list models”
and choose a detector. The Offline guide recognizes example commands.
A connected model may phrase or interpret them differently.

- “Can you check the current window?” Choose **Check view locally**. Agent
  posts the marked microscope image and region count in chat. Click the
  picture to enlarge it. “Does it have any flakes?” uses that last check.
- “Move and check.” Answer “right”, for example. Review the proposed
  distance, direction and clearance. The Offline guide uses Stage settings for a plain direction.
  A connected model can propose a different signed distance and speed.
  A flake check must be explicit. After the controller
  acknowledges the move the app waits half a second, then checks the new view.
  **Stop** also cancels a pending check. Verify that the camera refreshes
  quickly enough. Stage motion can look reversed in the image.
- “Check for the end of the row.” Sample bare chip in the preview and
  review the signed X pitch, travel limit and folder. This starts one X pass
  from here. “Did you find flakes in this row?” counts just that pass.
- “Can you do a scan?” proposes smart zigzag. Say “8 by 6” for a fixed
  grid instead. During a scan ask about this row,
  the previous row or the latest view. The app reuses scan images.
- “Any extra flakes?” gives the change since your last scan-wide count,
  or from the start of this scan on the first request. Counts refer to
  candidate regions. The same flake can appear in overlapping views.
- “Show folders” or **Shortcuts → Show local folders** gives clickable folders
  on this computer. Scan replies link to the actual output folder even if
  the next scan destination has changed. Keep other windows clear of the
  microscope capture area.

Chat previews stay in memory. The latest 12 can be enlarged. Clear chat
removes these links and previews. Detector images and folder paths stay
local unless you separately share an image or type a path into a message.

## Ask the selected model

Keep the conversation open while inspecting a field or watching a scan.
Check the actual readings, proposed distances and direction before accepting
a plan. Speak or type a correction if the proposal is wrong.

Select **ChatGPT**, click **Sign in** and wait for the browser
to open. If Codex is missing on a new Windows x64 or Apple Silicon computer,
Agent downloads and verifies the pinned official Codex package automatically
under your personal Agentic tools folder. After signing in, return to Agent
to choose an available chat model. Use **Open login** to reopen the browser
while waiting. Click Cancel to stop setup or login, and Sign out when finished.
ChatGPT sign-in uses an isolated Codex session with shell execution disabled.
API and local chat models use the same app actions. They can propose a
scan, a motor test or a detector change. The app checks and executes each
approved operation. Desktop assistance has separate permissions. See the [runtime guide](IN_APP_AGENT.md).

## Look up a previous scan

Choose **Agent → Shortcuts → Scan history** or ask in chat. This works offline.

- “What time is it now?” uses the local computer clock and time zone.
- “How long has this scan been running?” gives elapsed time. The final
  duration of an active smart scan depends on boundaries it has yet to see.
- “Where were the images from my last hBN scan saved?” shows the original
  output folder and a clickable link when the folder still exists. Material
  filters use the detector labels. A photos-only run has no material label.
- “What time was it?” and “How long did it take?” refer to the selected run.
  “The one before that” steps back through the same matches.
- “Show yesterday’s scans” and “scan number two” select from recent history.
  Where runs share a folder, that folder can contain images from several runs.

The app records completed and stopped runs, including trials, under the
current OS account in `~/Agentic Flake Searcher/scan-history.jsonl`. Each entry
contains local timestamps, measured duration, stop-request timing if applicable,
scan mode, detector labels, destination, field and candidate counts, and
outcome. A stop request can precede the final acknowledgement. Scan history
contains neither images nor chat. Clearing chat removes the current selection.
The file stays on this computer. Use separate OS accounts for private lab work.
Runs from older builds or interrupted by power loss are unavailable. History
lookup does not move the stage.

## Edit a plan by chat

Type, dictate or use the waveform. Choices below the conversation also
accept their label or “option two”. “List models” gives a numbered list
of up to 20 local detectors. Say “use number two” to review the second.
You can approve a proposed bundled starter, a local detector check, a
focus measurement or an alert with “yes”. Use the screen for other files,
camera sharing, stage connections and starting scans. An ordinary “yes”
cannot start a motor.

Say “Start a scan for graphene gate”, then try these edits.

- “X twelve steps, Y eight steps and half speed”
- “Wait for two empty frames and X limit 180”
- “Turn at the edge” or “full frame”
- “Eight by six” for fixed grid, then “X speed 0.05 and Y speed 0.08”
- “Undo”, “redo”, “review plan” or “new plan”

Side questions like “scan status” and “show folders” keep the draft.
The last 20 revisions are available during setup. A start button lasts
one minute. The draft expires after three minutes without an edit or
review. Leaving Agent or clearing chat cancels setup. Undo edits the
draft only. Actual stage moves are separate.

The offline guide handles common phrases locally. A connected model or
Ollama can interpret more wording and propose several changes together.
It receives a summary of the draft and previous values, plus the current
instrument state and recent conversation. Folder paths, local filenames
and photos are excluded from the draft summary. The app validates all
fields together. Verify the resulting plan before a run.

## Find a chip corner

Use **Agent → Shortcuts → Motor directions and chip boundaries**, or ask in chat.
The in-app agent can prepare a specific edge or corner. The app keeps that
destination through direction checks, then offers the chip preview.
The stage reports verified directions only after you accept the pair.
The search stops automatically when both edges are visible together.
You do not need to time the stop. For a single edge, only that edge is required.
Tracking failures, travel limits and timeouts also stop the search.
**Stop motion** or **Esc** in Agentic prevents further commands. The Nano can
finish its current command (at most 50 steps during this search).
The supplied firmware does not sense mechanical end stops. Before moving,
check clearance and identify a verified way to stop the stage independently
of the PC. The app cannot tell what emergency controls are installed.
Disconnecting USB may leave the motor drivers powered. Practise with the
stage disconnected until you know how to stop the equipment safely.

1. Connect the XY stage. Check the distances in **Stage** first. Say
   **“Check motor directions”** or specify a small distance with a connected
   assistant. Review the actual signed step count before approving each motor.
   Fresh direction checks use each **Stage** distance, initially 6,000 steps.
   Set a smaller value for limited travel. **Stage settings** reads both values
   again when editing a proposal. The supervised
   limit per jog is 6,000 steps and 0.4 rev/s. A limit cannot establish safe clearance.
   **Compare views** estimates a local image shift with no flake detector.
   A motion acknowledgement records controller steps. Verify the physical
   result yourself. Approve +X first. Watch where new material
   enters. If a fixed speck moves left, **right** is the side to report.
   Say it or tap the button. Repeat for +Y. The two tests leave the
   stage at its new position. If the movement is unclear, say “Not sure” or
   “I didn’t see movement”. The direction stays unverified. There is no
   automatic retry. Small shifts can be missed, especially with fixed
   on-screen markings. Check live refresh and clearance before retesting.
2. Confirm the two perpendicular directions with **“Save directions”**.
   The file is `~/Agentic Flake Searcher/stage-directions.json`. On
   reconnection the app offers the matching profile for confirmation.
   It uses USB vendor, product and serial when available, or the port
   name as a fallback. A port name alone cannot identify a stage.
   Say **“Update motor directions”** or **“Retest motors”** after
   rewiring, replacing hardware, rotating the camera or flipping the
   image. This disables the current mapping and repeats both tests.
   Only confirming the new pair replaces the entry. A different USB
   identity gets its own entry. No coordinates are saved.
3. Start inside a single chip with the live view unobstructed. Say
   **“Find a corner”** for all four choices, or **“Find an edge”** to
   seek only top, bottom, left or right. **“Find a horizontal edge”**
   offers top and bottom. **“Find a vertical edge”** offers left and
   right. Say **“Go to the right edge”** for a boundary search. Outside
   an edge question, **“right”** proposes a small jog. Open the preview, click bare substrate and check
   that green covers the chip. Verify the signed motor limits and
   approve. Agent seeks the top or bottom first, then the side, reading
   a fresh frame after each increment. Edge and corner previews default to
   a maximum of 6,000 steps per camera check. Editing an axis step size in Stage overrides
   that default for the axis. The first measurement uses up to 1,000 steps on each axis. Further
   increments adapt to keep overlapping texture visible and shorten near an edge.
   If the first image looks stationary or lacks landmarks, the stage pauses
   while two fresh views are checked against the original field. Unclear or
   inconsistent results end the search. Reversed motion stops it immediately.
   Each motor's Limit box starts at 1,000,000 steps. Enter any whole
   number from 1 to 2,147,483,647 for the distance checked clear from here.
   The limit is a ceiling. It does not measure remaining physical travel.
   The time and camera-check limits still stop the search earlier. Check the signed totals and tick
   the clearance box to enable **Find**. Editing a value clears the box.
   The supplied XY stage checks the speed at the start of each increment
   and acknowledges movement in chunks of up to 50 steps. Stop blocks the
   next chunk. A search allows at most 200 increments per motor and
   a 180-second deadline. The camera must show movement in the expected
   direction. If the fast matcher cannot estimate a shift, the app checks
   the same pair with the Smart Go matcher. It sends no extra motion to
   obtain a match. Loss of chip, ambiguous edges, identical successive
   frames or changed capture area can stop the search. Start closer
   if a limit is reached. Check the returned image in chat. This finds
   a view containing the requested edges. It cannot pinpoint a coordinate.

   For a left or right edge, the app measures where chip material starts
   on each usable row. If the middle half of these positions spans more
   than 20% of the image width, the side is unclear. For top and bottom
   the same rule uses columns and image height. During a corner search,
   a tilted top or bottom can interfere with the side check. In that
   case the app checks a strip away from the slope. Only continuous
   chip contact at the requested side can support another increment.
   This check alone cannot mark the corner found.
4. Ask **“Which way will the zigzag start?”** and **“Start a scan from
   there.”** Horizontal first is the default. Say **“Vertical first”**
   to scan columns. At the top right, horizontal starts left and steps
   down. Vertical starts down and steps left. All four corners start
   inward. At a single edge the other axis defaults to right or down,
   which can leave part of the chip uncovered. Use a corner to cover
   both directions from the start. Ask about “this column” or “this pass”
   during a vertical scan. The preview lists actual motor commands. Check orientation and the
   new travel limits before starting. After a trial, return to the scan
   start and check the corner again before the full scan.

Mapping applies to Agent directional jogs, edge and corner searches, fixed grids,
trials and smart plans. Manual Stage, custom paths and Regular scans launched
from Scan use raw motor coordinates. Smart scans use the current confirmed
mapping and corner when available. Review the signed motor limits.

### Smart Framing

[Smart scan](SMART_SCAN.md) checks the camera during travel. It groups
increments into fields by measured motion. Select Expert to change the
15% overlap target. Clear Smart Framing to use fixed steps per field.
Boundary checks and travel limits still apply.

## Try four fields first

1. Say **“Start a scan.”** Agent uses the detector or pair already loaded in
   Find. If none is loaded it asks what to look for. Say “graphene gate”,
   “thin hBN” or “photos only”. A named target uses the lowest matching
   bundled starter for that scan. Find keeps its original selection.
   Check the actual objective yourself. Say “100x” to change the suggestion.
   If a detector is missing, choose a trusted file or train one.
2. Check the plan in chat. Smart zigzag starts at the current position
   with the Stage increments (up to 6,000 steps) and the slower of the two Stage speeds (up to 0.4 rev/s). Say “15 steps” or “slower”,
   or use **Edit** for different X and Y spacing or a different folder.
   **Connect stage** appears if needed. Check axis directions and clearance.
3. **Try 2 × 2** previews four fixed fields using the proposed pitch and
   detector. Check the travel, then click **Confirm and start scan**.
   This trial moves the stage and saves images. It does not test boundary
   recognition. A one-row or one-column plan stays that narrow.
4. Read **Trial review**. The app matches landmarks locally. A shift below
   15% of the view can suggest a roughly 20% larger step interval, and
   above 75% a smaller interval. Say **“try suggestion”** to preview a
   second trial, **“more overlap”** for smaller steps or **“retry”**.
   A frozen or low-detail view can prevent an estimate. Check the camera,
   stage and images before proceeding. These are estimates of image shift,
   never a calibration or proof of flake identity.
5. Say **“full scan”**. The app restores smart zigzag or your original grid
   from the **current position**. Check the displayed coordinates. To return
   first, ask “to where the scan began” and review that move separately.
   For smart zigzag, choose **Preview chip**, sample bare substrate, then
   review the signed pitch, folder and travel limits (initially 200 X and
   100 Y steps). Click **Start smart scan** after confirming. One full
   non-chip frame (less than 2% chip) ends a pass by default. Increase the
   empty-frame count for a gap. The return pass respects the start line.
   [Read how the boundary and travel limits work](SMART_SCAN.md).

The trial and proposals run locally with every provider. Connected assistants
can discuss the numeric trial report. The report contains no pixels or
folder paths. Each new run defaults to its own folder under
`~/Agentic Flake Searcher/scans`. Use the link in chat to inspect all frames.
With a detector the default keeps full hits and small previews. Say “save
all frames”, “save hits only” or “save hits and previews” to edit the plan.
See [scan files and maps](SMART_SCAN.md#what-gets-saved). During a scan,
“skip maps” keeps the photos. Stop keeps a partial run. Use **Abort…** and
confirm **Discard** on screen to remove just this run.
If a start button expires, say “review plan” while the draft is still open.
A spoken “yes” never starts the scan.

## Get flake alerts

Load a detector and say “Tell me out loud when you find a flake” or
“Notify me in chat whenever you find a flake”. You can also use
**Agent → Shortcuts → Flake alerts**. Voice and chat gives a short spoken
test, then reads out detections even if you switch to the Scan tab. It
doesn't turn on the microphone. Choose **Chat only** for silent alerts.

Alerts cover the current scan from now on, or the next scan if idle. They
end with that scan. The app groups rapid matches over four seconds, posts
the latest marked view and links the scan folder. Speech waits for the
microphone or current utterance to finish. For listening only, leave
hands-free conversation off. A missing voice engine falls back to chat.

Say “Stop alerts” or click the alerts button to silence updates while
scanning continues. **Stop** alone requests a motion stop. Keep the scan
supervised and the microscope view clear. Keep the physical disconnect
accessible. Speech and visual detection can miss events.

The Shortcuts menu operates locally. A connected assistant can
propose the same actions by chat. Review proposals on screen.
Alert images stay local and generating alerts needs no provider request.

## Return to a detection

1. After a scan finishes or stops, ask “How many flakes were found?”
   Candidate regions are numbered in scan order. Multiple regions can share
   a view and overlap can count a flake twice. The stage returns to that
   field, without recentering the individual flake.
2. Say “go to the second found flake”, “now the third”, “next one” or
   “to where the scan began”. Check the X-then-Y route before starting.
   Only the latest scan in this session is retained. A reconnect or Z change
   blocks a return. Each return has a 20,000-step budget and a 60-second
   deadline, subject to completion of a command in flight.
3. For supervised hands-free use, enable **Shortcuts → Voice returns for this
   scan** after verifying the whole travel rectangle. Enable the waveform
   and say **confirm return** after each readback. Anyone audible can confirm.
   This permission expires after 10 minutes, a new scan, manual movement,
   leaving Agent or clearing chat. Choose the same action to turn it off.

### Smart Go

To check a return, type **Smart Go to flake 3** in Agent or select **Smart Go**
in the candidate return dialog. Use the number from the most recent scan.
Keep the original objective, zoom, camera orientation and overlay. Check the
live video, clearance and physical stop before approving travel. If the step
counts already match, the first button only compares views. Ordinary voice
returns keep their original behavior.

The app compares the original unmarked scan photo with two settled live images
on this PC. The offset describes where features appear relative to the saved
photo. A shift to the left does not tell you which motor to drive. Several
candidates can share a field. Check the flake itself before using it.

For a correction, check both motor directions on this connection and save all
frames with enough overlap for the same landmarks to be visible in adjacent
fields. Smart Go needs at least two reliable pairs per axis. If the view looks
different or the calibration is weak, it stops after displaying what it could
measure. A reconnect invalidates the return.

Each correction gets its own review showing X then Y steps. The app measures
again before moving and checks the result afterwards. It can offer another
correction if the error dropped by more than half a pixel. It stops within
one pixel, after three corrections or 200 cumulative correction steps,
or when the remaining return budget runs out. Changed measurements before
dispatch, weak matches or missing progress stop adjustment. Stop or Esc
cancels a pending recheck. No motion is retried automatically.
The physical correction is experimental. A frozen camera with compression
noise or repeating patterns can mislead the check. Never rely on it for
clearance, absolute position or unattended movement.

Teach an extra local stop command with “when I say oh shit you stop”.
In the development build, put the phrase first while listening or submit
it at the start of a message. Anything after it is ignored. Use “list stop phrases” or
“clear stop phrases”. These shortcuts last until app exit. They never remove
the default stop commands. During a scan, the hands-free listener can still
receive a stop while a provider is busy. Recognition, microphone and speaking
delays make voice unsuitable as a physical emergency stop.

## Hands-free Agent

At the top of Agent, **Hands-free · Direct** is selected by default. Start
the waveform. Keep the browser tab open. You can talk while working in other
tabs. Keep Agent visible for local actions and motion reviews. The white mic only fills a draft. No stage setup or prefix is
needed for these requests in strategies B through D.

- Say “list detectors”, then “load detector 3”, or “load thin hBN at 5x”.
  You can add “in slot B”, ask “which detector is active?” or “clear detector B”.
  Check the actual objective before interpreting results. The list expires after three minutes.
- Say “check focus”, “check this view” and “read the last check”. Local
  checks show the result in Agent and keep the image on this computer.
- Try “show scan plan”, “undo last scan edit” or “preview two by two”
  while editing a scan. Ask “scan status”, “turn on alerts”, “show scan
  results” or “where is flake two?” during the current session. A field
  position is a controller reading. It does not verify a flake's identity.
- Use “scroll up”, “bottom of chat” or “show scan folders”. Folder links
  remain local. Sign-in and file selection still use on-screen controls.
- During a Direct call in Agent with ChatGPT Live Audio or Browser speech
  and a vision model, the model can request one screenshot per spoken question
  without a click. This can include other windows on that display. Hide private
  content before starting. Say “stop sharing” or use **Shortcuts → Stop sharing images**.
  “Allow screenshots” restores automatic sharing. Leaving Agent or ending
  the call revokes it. Review mode keeps the image dialog.

- Say “mute replies” to read while the mic stays on, or “speak replies”.
  Try “switch to the Stage tab” and “show Agent tab”. Return to Agent
  for local controls. Switching away ends motion permission.
- Place a personal detector such as `Mohamed thin hBN 5x.flake.json` directly
  in `%USERPROFILE%\Agentic Flake Searcher\models` on Windows. Say “list
  my models” or “load Mohamed’s thin hBN model”. Matching uses the filename,
  display name, material synonyms, method and objective. Ask for “the CNN
  model for thin boron nitride at 5x” to search the bundled models too.
  When several match, select by spoken number. Custom neural archives still
  require a trusted file selection in Find.

Direct applies a clear detector choice, including a delegated request in the
current voice turn. Try “Can we look for graphene today?” then “Monolayer at
100×, use the CNN.” The primary detector is A. B is an optional second one.
Ask which detector is active to check. An active scan keeps its own detector.
**Hands-free · Review** asks first. You can ask about the choice before
saying “use that detector” or “cancel” within one minute.

Ask “Which port are we on?” to read the current verified connection without
reopening it. Live instrument readings can include its Windows COM number.
Connection alone does not move the stage or verify axes. Tab switches and
listening gaps can revoke motion and screen sharing. Return to Agent and speak
again. Spoken input may go to the browser recognition service.

## Hands-free XY

**Hands-free** beside **Expert** starts checked. The microphone stays off until
you start voice. The duration applies to XY access only, from 1 to 60 minutes
with 10 minutes selected initially. Conversation can continue after it ends.

1. Confirm live video, objective, clearance and an independent stop. Keep Agent
   visible and stay at the microscope. Anyone audible could issue a command.
   Browser recognition may send audio, including spoken codes, to its service.
2. Click the waveform. With the stage idle and a reset safe, say “connect stage”
   in a Direct voice call or type it in Agent. The app checks known stages first,
   then Arduino and common CH340/CH341 adapters until the exact greeting
   arrives. Each check can reset the device, so only use Direct with
   reset-safe devices attached. Built-in COM ports are skipped.
   Direct also tries that connection on a first “move up”, “move down”,
   “move left” or “move right” request. No movement is queued across a reset.
   If the port is busy, check for a minimized copy of Agentic holding it.
   If prompted for a port, answer “COM three” within 45 seconds. You can also say “connect COM three” or
   use **Connect stage** to start discovery. **Cancel check** ends discovery.
   For a manual port selection use Stage. Both launch paths read
   `stage-baud.txt` in the user's Agentic Flake Searcher folder if present.
   Use plain text `250000` for a Nano configured for 250,000 baud.
   An explicit launcher rate or Expert selection takes precedence. Agentic listens
   for the exact firmware greeting. It sends no motor commands.

   If COM3 is dedicated to this stage, “connect and remember COM three” saves
   that selection locally after verification. Later say “connect stage”.
   Agentic checks the port and USB details again. Identical adapters without
   serial numbers can look alike. Say “forget stage port” before reusing the
   port or changing hardware. A missing or changed reservation blocks automatic
   selection. The reservation grants no travel permission.
3. Say “read stage settings” or “set both axes to 3000 steps at 0.2
   revolutions per second”. “Set up motion” uses those panel values.
   To remeasure even a known mapping say “check motor directions”.
   Add “with 12000 steps each way for 10 minutes” only if that entire
   area is clear. Check the displayed summary. In Direct, say “The path
   is clear” or “cancel”. In Review, say “confirm clearance” with the four
   displayed digits, or “cancel”. Connection alone needs neither. The yellow strip above the message field
   stays available for two minutes during questions. Changes to the stage,
   view or connection cancel it. A dialog must close before movement can start.
   The default proposal is ±1,000,000 steps on each axis. This is a software
   limit, not a measurement of the available space. Request a smaller area
   whenever necessary. The direction check counts against that limit.
   For a corner or smart scan, say “sample bare chip at center” or name a
   bare quarter such as “top right”. Try “find top left corner” and revise
   with “change to the right edge” before approving the route.

   Alternatively, in **Set up motion…** verify the four distances in raw motor steps
   from here. Direct proposes 1,000,000 steps in each direction. You can
   link all four values and enter a distance once. Zero blocks that direction.
   Check the entire rectangle, allowing for backlash. For edges or smart scans,
   click bare chip and verify the green mask. If directions are unknown, use a
   textured field. **Start direction check** moves positive X then positive Y
   once each at the Stage speed for that axis. Each measurement uses
   the smaller of its Stage step and 1,000 steps. Two settled frames must
   agree with the baseline comparison before the next axis can start. The stage stays at its new counts. The mapping
   lasts for this connection. Failed checks end access without a retry.
4. Choose **Review each route** or **Direct commands**. With known directions,
   **Enable XY** starts the session without moving. Say **stop** to end travel.

**Review** asks for each route. Ask in your own words. Read the signed steps and
speed in Agent or the browser. Say **approve** and the four displayed digits,
or **cancel**. Changing the request invalidates the code. The app handles codes
locally. It does not insert them into tool results or read them aloud.
In Live Audio the spoken words already travel to OpenAI. Browser speech
may send them to the browser’s recognition service.

**Direct** also accepts short commands with the prefix shown on the XY button.
For example, if it shows “Stage 47”, say “Stage 47 right” for one Stage increment,
“Stage 47 keep going”, “Stage 47 move by frame right” or “Stage 47 scan right to
the end of the line”. Use the current number. It helps prevent accidental commands
but cannot verify who is speaking. These requests start immediately when idle.
A jog uses up to 6,000 steps. A leg, frame or line uses at most 20,000 within the
cleared area. A missing direction requires a previous straight move. Camera-guided
frames and lines shorten the increment based on measured image motion and can
slow to half speed near the target overlap. Model-generated routes still need
spoken review. Use **End XY** to disarm without ending conversation.

| Example request | What to check |
| --- | --- |
| “Move left by 6,000 steps” | The mapped raw motor and signed distance |
| “Keep going” | Preview a leg in the last completed straight direction. Without one, say a direction. |
| “Keep going right” | One leg up to remaining clearance, 20,000 steps or the worker timeout |
| “Slower” or “Faster” | Adjust a line preview or the speed of a running voice job within its approved maximum |
| “Move by frame” | Move one field using measured image shifts and the overlap target, normally 15% |
| “Activate flake finding and save the found flakes on the way” | Use the detector in Find for the next reviewed leg or frame and save candidate fields locally |
| “Scan to the end of the line” | Follow the previous direction or start horizontally. Use the current smart turn rule, normally a whole off-chip frame. |
| “Find the upper left corner” | The sampled chip and signed limits for each leg |
| “Just one row of eight pictures” | A regular 8 × 1 grid, pitch and detector |
| “One line until the edge” | One horizontal pass, stop at the first edge |
| “Cover just this chip” | Smart scan turning at the first edge |
| “Scan across multiple chips” | Smart scan turning after a full off-chip field by default |
| “Smart Go to the second flake” | Candidate 2 in this scan, original image and separate approval for each correction |
| “Back to the scan start” | The start of this scan on this connection |
| “Go to controller zero, zero” | Current connection counts only. This does not home the stage. |

A direction alone after a question only creates a preview. An active move never
extends on its own. “Keep going” during motion leaves the current endpoint in
place. When the stage is idle, request another leg. “Slower” reduces the running
rate by 20%. “Faster” restores speed up to the approved maximum. A speed change
to a pending line replaces its code. Verify the new signed route before moving.

For line scans, select a detector in Find first. Without one, a line to a
boundary offers photos only. Asking to save hits explicitly requires a detector.
The starting field and successive settled fields are analyzed. The app saves
the full unmarked field for each hit. Intermediate tracking views are skipped.
A line with detection starts a new scan and replaces the active candidate list.
Earlier folders remain on disk. Existing scans keep their original detector.
If you enable detection during motion it applies to the next reviewed leg.
Say “turn off flake finding” to stop using it for ordinary frame moves.
Tracking stops on unreliable motion. No automatic retry follows a failed check.

Speak **stop** to request a local stop. Use **Stop stage** in the browser,
**Stop** in Agent or **Esc** without waiting for recognition. A command already sent
can finish. Never rely on speech for emergency stopping. Ending the call, leaving
Agent, changing the view or losing the controller ends hands-free XY. Recheck
the physical position after a fault. Z, file selection
and sharing still use their own controls. The white mic only fills a draft.
When a Live Audio session cannot identify a unique completed user turn,
use the on-screen review. Partial captions cannot authorize a move.

## Voice and dictation

Click the **dark waveform** once in normal mode. Get everyone's consent
first. Automatic selects ChatGPT Live Audio for signed-in ChatGPT, local
speech for Ollama and Offline guide, and Browser speech for other online
providers. Live Audio sends continuous microphone audio to OpenAI,
including any spoken setup or approval. The separately billed OpenAI API
live mode always requires an explicit choice.

In **Expert**, the first selector chooses control behavior. The second
chooses audio. Finish the call to change either. Recent completed text
may be available to the same model. Permissions never transfer.

| Control | How a request is handled |
|---|---|
| A · Conversation | Original conversation and model tools with on-screen reviews. Local stop and mute remain available. |
| B · AI tools (default) | Ask normally for a tool proposal. Setup, spoken reviews, Direct commands and common workflows also have local handling. |
| C · Hybrid | Adds immediate local jog previews for phrases like “move right” after motion setup. |
| D · Adaptive | Adds scoped follow-ups. Say “start manual search”, then “right” for a preview within 25 seconds. “The second one” after a detector list refers to that list. |

A short direction on its own never authorizes travel. Every mode uses
the same Stage settings. The Expert baud selector on Stage applies to
both Stage and Agent. Choose the rate matching the installed sketch.
A busy port, no greeting and a mismatched greeting are different failures.
The app waits for the exact startup line on one open without sending commands.

For language switching and hands-free controls together, use ChatGPT Live
Audio and leave Hands-free Direct selected. The same ChatGPT voice handles
conversation and reads app updates. This uses two Live connections on
your account, which may increase usage. Only the first receives your
microphone. The second reads replies. Check the Agent panel for the verified
result and any pending review. Browser speech uses
one recognition locale at a time. Expert adds language, reply voice and
a local speaker test for Browser speech. Speak replies starts on. Uncheck
it or say “mute replies” to read while continuing to talk.
Use **Enable sound** if the browser blocks playback. Silence can restart
listening during the call. A listening gap cancels pending speech and ends
hands-free motion access. Network errors retry within an active call, with
delays up to 30 seconds. If listening pauses after other errors, type in Agent or click
**Resume microphone** in the browser. Ending the call stops retries.

For Browser speech, select a local reply voice on the Expert page. Agentic remembers it across
model changes in this window. Switching providers ends the call and clears the
previous provider's audio connection.

Choose **Agent → Shortcuts → Voice and dictation** to change the waveform mode.
The **white mic** and **Speak replies** have separate settings. The table lists
additional options for each connection.

| Chat connection | Available voice and dictation |
| --- | --- |
| ChatGPT sign-in | Experimental live voice in your browser. System or local neural speech for drafts. |
| Claude API | System or local neural speech. This app has no native Claude speech endpoint. |
| OpenAI API | Optional gpt-4o-mini-transcribe and gpt-4o-mini-tts through your API key |
| DeepSeek API | Optional DeepSeek ASR and TTS through your API key |
| Ollama | Choose installed local transcription and speech models on a compatible server. A chat model alone is insufficient. |
| Offline guide | System or local neural speech |

Provider speech sends microphone clips for transcription and text for synthesis.
Voice output is AI generated. Cloud audio can cost extra. A failed audio request leaves
text chat available. The selected voice does not change the chat model. Ollama users
can explicitly choose Direct where available to disable the model's thinking pass.
Auto never selects Direct. Test small local models on simulated data before relying on them.

For offline English, choose one of the two local voices.
The first selection downloads about 550 MB of optional runtime and model files.
The app checks the Kokoro and Whisper model archives and runs a local audio test.
It uses a separate folder under `~/Agentic Flake Searcher/tools/speech`.
You can return to system speech from the same menu. Reopening with the
download installed selects Voice 1.

With **System voice and dictation** on Windows or Mac, tentative words appear
above the message box as the recognizer supplies them. Local English refreshes
this preview in short intervals when the decoder can keep up. These words can
change. During mic dictation, **Use draft** stops listening and copies the
preview for editing. If the recognizer times out or rejects the phrase, this
button can still recover the tentative words. Tap the mic again to retry.
Hands-free never sends tentative words. Cancellation clears them. Clip-based
providers transcribe after recording. Realtime shows incoming user transcript
updates when available.

For a material search, try “Find monolayer tungsten diselenide” or
“Find monolayer W S E two”. The offline guide accepts both as WSe2.
Dictation keeps the words the recognizer returned. For open conversation,
select a chat provider. The model receives your message without a material
substitution and can ask what you meant. In Offline guide, if a layer search
is unclear, reply with the material name or formula. A WSe2 detector without
a monolayer label does not confirm thickness or satisfy a monolayer search.

On Windows, System voice uses the default recording device. If the browser
works but the app misses you, check **Settings → System → Sound → Input**
and the desktop app switch under **Microphone** in Windows privacy settings.
Watch the status line below Shortcuts. If speech is detected but unclear,
check the installed speech language. Windows results below 55% confidence
are discarded. A missing level reading is inconclusive.

The white mic fills an editable draft. For hands-free speech, choose a model in
a temporary conversation. Click the **dark waveform** to start the selected
voice mode. In Expert, choose settings and press Start. Browser speech may send
audio to its speech service, such as Google, even with Ollama. Start only with
everyone's consent. Grant microphone access and keep the tab open. Tentative
words appear as you speak. In Browser speech the selected text model receives conversational turns. Agentic checks spoken review codes locally.
Replies appear in Agent as the provider generates text. A provider may buffer
part or all of an answer. The browser reads replies aloud using a local voice
when available. Headphones reduce echo when interrupting.

Use **End voice** in the header, **End** in the browser or the waveform to finish.
Changing tabs keeps the conversation but ends travel permission, pending reviews
and microscope sharing. Hiding, minimizing or closing the app ends voice. Use the separate
stage Stop control for motion. If recognition ends, start a new call to resume.
For saved conversations or offline speech, choose **Use dictation and spoken
replies** and select a suitable local engine. Offline guide uses this mode.
To try direct audio, choose **ChatGPT live audio** or the separately billed
**OpenAI realtime API** where available. These use separate audio consent and
depend on account access. See [voice options](IN_APP_AGENT.md#voice).

English recognition can mishear scientific names, negations and numbers.
Review the exact action on screen. Use Stop or Esc directly if something
looks wrong. Keep a physical disconnect within reach.

## Work offline

The **Offline guide** knows stage controls, numbered candidates, inventory
and training help. Say “list models”, “diagnostics”, “find the edge of the
chip” or “smart scan by full frame”. No download or account is needed for
these rules. For open-ended conversation use **Agent → Offline models** while online. Install and start [Ollama](https://ollama.com/download),
then download one model. Try [Qwen3-VL 4B](https://ollama.com/library/qwen3-vl:4b)
for text and approved photos. A smaller text-only option and larger vision
option are also available. Select Ollama in Agent and click Reload. Test
with Wi-Fi off before leaving the network. These downloads stay in Ollama.
The app asks Ollama which models support tools, thinking and vision.
Models with tool support can send native function calls. Other local models
use a structured answer. Both go through the same local validators.
Local model speed and accuracy depend on the computer. Test scan speed
again with your local model loaded. Cloud-tagged models are excluded.

On Mac, use **Shortcuts → Require on-device speech** to disable the Apple
server fallback for this session. Install the OS speech language first.
If the language cannot run locally, typing still works. Check your Windows
speech language and microphone access on the lab PC.

## Help with training

The app checks local detector names and objectives. If none match, say
“yes” to browse for a trusted model or “no” for guided training. Prepare
one folder for each target and objective. Confirm labels before training.
Open **Training help** in the review for advice about your current labels
and held-out comparisons. It uses the same assistant. Its answers cannot
move hardware or change labels. Online providers receive the question,
recent chat, instrument and training summaries. No training photos or
file names are attached. “Diagnostics” describes local state. Live
application code and motor firmware cannot be rewritten by chat.
