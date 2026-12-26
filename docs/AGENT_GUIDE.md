# A supervised search

Agent opens first in beginner mode. Choose **List models**, **Check view** or
**Start scan**, or type a question. The status shows whether the stage axes
have been checked. Choose **Check axes** before the first movement. Once you
find a corner, the travel preview rejects a pitch that points out of the chip.

Connecting a model starts the in-app agent automatically in v0.5.2.
The shortcuts below describe the Offline guide and classic chat.
See the [in-app runtime guide](IN_APP_AGENT.md)
for provider requirements, approvals and experimental live voice.

To keep your conversation inside a separate agent application, see
[Link an external agent](EXTERNAL_AGENT.md). It includes a simulator.

## Try the supervised agent

In **Agent**, connect a provider, enable **Expert** and choose **Shortcuts → Supervised agent**.
This starts a fresh conversation. The same menu lets you end it.

Ask a question in your own words. This mode uses a continuing, isolated Codex App Server
thread for ChatGPT and a conversation with native tools for Claude API, OpenAI API,
DeepSeek API and tool-capable local Ollama models. There is no provider fallback.
Each model may make several requests for one answer. Provider billing can apply.
The assistant gets current Stage values separately from test and scan proposals.
It can look up available starters and smart scan rules on demand. A model in the
catalogue says nothing about which objective is on the microscope.

- The assistant can inspect measurements, plan a scan, review detector or training choices,
  and request a motion preview. The app checks each proposal before displaying it.
  An axis test uses its own positive X and Y settings. Manual Stage jogs and scan pitches
  are different settings. The app tracks them separately.
- Ask for **Review** in the effort selector for a second pass before accepting a proposal.
  This is a second answer from the same model. It can make the same mistake twice.
  Check the signed distances, speed, physical clearance and purpose in the local preview.
  If wrong, type the correction. New requests discard the prior approval button.
  A controller, setting or detector change can invalidate the preview.
- To share a microscope frame, ask for a visual inspection and approve the preview.
  Only the approved capture is attached. Responses to that frame cannot move anything.
  The provider may retain conversation context. End the thread before switching users.
- Open **Supervised agent → Session notes and reports** to review a text file, summarize
  numeric CSV columns locally or save edited notes for a later session. **Use in chat**
  shares that text with the selected provider on subsequent turns. Check names, paths
  and contents before sharing. Saved notes never restore physical approval or coordinates.
  There is no background desktop access, remote shell or automatic code modification.
- After an interrupted provider exchange, the next answer is read-only. The assistant
  receives the failed question and the current drafts so you can check the intended changes
  together. A failed image analysis sends no image again. Ask for the proposal once the
  summary looks right. **Clear** drops the recovery context.
- If the provider is confused, ask it to compare the current Stage values with the proposed
  test and scan plan. Withhold approval and use **Clear** to start over if needed. Reopen
  only the notes you want to share. Stop remains local even during inference.

## Investigate measurements with a selected model

1. In **Agent**, connect ChatGPT, Ollama, Claude API, OpenAI API or DeepSeek API.
   Select a model with tool support. For this mode use Auto, Default or a single effort level.
2. Enable **Expert** and choose **Shortcuts → Investigate · read only**. This opens a fresh text conversation
   in the same panel, clears pending proposals and leaves an active scan running.
3. Ask a scientific question. For example, “Which completed scan covered more fields
   per minute? Did it also find more candidate regions per field?” Each **Reading**
   shows what the selected model requested. Try a follow-up after changing a setting.
4. **Clear** starts a fresh thread. To return to the usual controls choose
   **Investigation · read only → End investigation**. Changing provider or model,
   disconnecting and cancelling also end the thread. Conversation memory stays
   within the current session and model context limits.

The model can request Stage settings and acknowledged steps, detector settings,
scan counts and plan, up to 100 recent passes, trial measurements and up to 12
concluded runs from this session. These readings and your text go to your selected
provider. A question can use several calls, which may incur costs. The app attaches
no image files, personal detector names, saved journal files or output paths.
Use a local Ollama model for local processing. The Offline guide keeps its existing controls.

Investigation replies are displayed as text. There is no computer, hardware or
camera control in this mode. Stop remains local. Check the measured values and
the assumptions before acting on any advice. A connected controller can acknowledge
steps without proving how far the sample moved.

## Check and move from Agent

Motor-only tests need no detector. For a flake check, first ask “list models”
and choose a detector. The Offline guide recognizes example commands.
A connected model may phrase or interpret them differently.

- “Can you check the current window?” Choose **Check view locally**. Agent
  posts the marked microscope image and region count in chat. Click the
  picture to enlarge it. “Does it have any flakes?” uses that last check.
- “Move and check.” Answer “right”, for example. Review the proposed
  distance, direction and clearance. The Offline guide proposes 10 steps.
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

When a model is connected, it receives free-form typed or transcribed text.
Use **Shortcuts → Voice and dictation** to see speech choices for the selected
provider. Audio sharing requires a separate opt-in. A ChatGPT sign-in uses
Codex in a separate app session. API connections use your own provider key.

Choose an effort next to the selected model. A selected provider that fails
does not silently switch to the Offline guide.

- **Auto** prefers High when idle and Medium during a scan or supervised move,
  if supported. It keeps the chosen model and never explicitly requests low
  effort or disabled reasoning. Some models only expose one setting.
- **Review** requests the highest available effort. A second call to the same
  model checks the draft answer or proposal. Disagreement on an action
  blocks it. Review can take much longer and increase usage. The model may
  repeat a mistake. Check the actual preview before authorizing motion.
  Stop, approved images, training advice and result interpretation do not
  wait for a second opinion.
- **Default** leaves thinking to the provider. Choose an explicit level
  to keep it fixed. The waiting status shows the requested level.

If an operation ends while an answer is pending, the app can request
one read-only update. Counts in an ongoing scan are snapshots.
Only a visible, verified proposal can be approved. A text reply alone
cannot move the stage. The controller's counts cannot prove travel.
The application still handles Stop, explicit local controls and confirmations.
The model can request up to three additional instrument readings in a turn.
After a reviewed move or detector check, it can interpret the result in a
separate read-only response. Each provider call may incur charges or usage.
Try asking what to change based on the last trial. The model can propose
several settings at once.
Check the plan and ask for changes or undo before starting.

The model receives up to 12 recent conversation entries, up to ten structured
operation events and a snapshot of
the app. This can include the loaded detectors, requested target, overlay
size, sampling settings, stage position and orientation, trial results,
active travel limits, progress, elapsed time and latest pass counts.
Magnification on a detector label does not verify the physical objective.
Candidate regions can repeat across fields.

For visual advice, choose a vision model and ask **“Ask AI about this view,
what might explain the dark strip?”** Click **Preview image for AI** and
check the exact capture. Only approval attaches that frame. The picture
appears in chat and the reply can only give advice. Later questions use
text and current readings. Share a new image to discuss a new view.
For local detection without a model call, use **Shortcuts → Find and focus → Check view locally**.

Select **ChatGPT**, click **Sign in** and wait for the browser
to open. If Codex is missing on a new Windows x64 or Apple Silicon computer,
Agent downloads and verifies the pinned official Codex package automatically
under your personal Agentic tools folder. After signing in, return to Agent
to choose an available chat model. Use **Open login** to reopen the browser
while waiting. Click Cancel to stop setup or login, and Sign out when finished.
ChatGPT sign-in uses an isolated Codex session with shell execution disabled.
API and local chat models use the same app actions. They can propose a
scan, a motor test or a detector change. The app checks and executes each
approved operation. The assistant has no continuous camera feed, access
to unrelated desktop apps or permission to rewrite the control software.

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
Practise first with the stage disconnected. Check clearance in both
directions and keep the hardware disconnect accessible. A motor command
already in progress may finish after Stop.

1. Connect the XY stage. Check the distances in **Stage** first. Say
   **“Check motor directions”** or specify a small distance with a connected
   assistant. Review the actual signed step count before approving each motor.
   **Stage settings** reads the current distances and speeds. The supervised
   limit is 1,000 steps and 0.1 rev/s. A limit cannot establish safe clearance.
   **Compare views** estimates a local image shift with no flake detector.
   A motion acknowledgement records controller steps. Verify the physical
   result yourself. Approve +X first. Watch where new material
   enters. If a fixed speck moves left, **right** is the side to report.
   Say it or tap the button. Repeat for +Y. The two tests leave the
   stage at its new position. If the movement is unclear, say “cancel”.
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
   a new frame before each 5-step move. Limits are 100 steps per axis
   and 60 seconds. Loss of chip, ambiguous edges, identical successive
   frames or changed capture area can stop the search. Start closer
   if a limit is reached. Check the returned image in chat. This finds
   a view containing the requested edges. It cannot pinpoint a coordinate.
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
trials and smart plans. Manual Stage, custom paths and the standalone Scan
tab keep their original motor coordinates. Use the
Agent plan when scanning with a swapped or reversed motor pair.

### Enhanced smart scan

After finding a corner say **“Enhanced smart scan”** or enable the
experimental checkbox in **Review travel and saving**. It starts off.
Use it only with a clear, slightly tilted edge. During the first pass
the app measures the top or bottom border for horizontal scans, or the
left or right border for vertical scans. It can nudge the next field
by one step across the pass. Later passes reuse these offsets.
The correction is limited to half the pitch between passes or five steps,
whichever is smaller. Review the extra clearance behind the starting edge.
The forward travel limit still applies.

Enhanced mode skips detector inference on fields classified as base
(less than 2% chip). It still visits and saves them. Colour changes or
irregular edges can hide material. Use ordinary smart scan to check
uncertain results. There is no automatic jump across unobserved gaps.

## Try four fields first

1. Say **“Start a scan.”** Agent uses the detector or pair already loaded in
   Find. If none is loaded it asks what to look for. Say “graphene gate”,
   “thin hBN” or “photos only”. A named target uses the lowest matching
   bundled starter for that scan. Find keeps its original selection.
   Check the actual objective yourself. Say “100x” to change the suggestion.
   If a detector is missing, choose a trusted file or train one.
2. Check the plan in chat. Smart zigzag starts at the current position
   with X +10 and Y −10 steps at 0.1 rev/s. Say “15 steps” or “slower”,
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

Teach an extra local stop command with “when I say oh shit you stop”.
Say the exact phrase on its own while listening. Use “list stop phrases” or
“clear stop phrases”. These shortcuts last until app exit. They never remove
the default stop commands. During a scan, the hands-free listener can still
receive a stop while a provider is busy. Recognition, microphone and speaking
delays make voice unsuitable as a physical emergency stop.

## Voice and dictation

Choose **Agent → Shortcuts → Voice and dictation**. Audio and chat use separate models.
The provider choice follows the selected account. Switching providers disconnects its
audio route. Only enable cloud audio on a PC where you have permission to share it.

| Chat connection | Available voice and dictation |
| --- | --- |
| ChatGPT sign-in | System or local neural speech. No OpenAI API billing key is inferred. |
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

The mic fills a draft. The waveform sends recognized text and listens again
when the reply ends by default. Choose **Allow voice interruptions · headphones**
to listen during playback. Recognition can take time and speaker echo can trigger it.
In [in-app mode with OpenAI API](IN_APP_AGENT.md#voice) the waveform can instead
start an experimental realtime conversation with separate audio consent.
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
