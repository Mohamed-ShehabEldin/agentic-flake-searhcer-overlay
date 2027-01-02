# Agentic Flake Searcher

A microscope overlay with an optional conversational assistant. This is a
separate project based on [Flake Searcher v0.4.0](https://github.com/Mohamed-ShehabEldin/flake-sreacher-overlay/releases/tag/v0.4.0).
Stage, Find, Scan and Train still run without an AI service.

> Test first with saved images and a disconnected stage. Confirm the axes,
> speed and clearances on your instrument before motion. Keep the physical
> disconnect accessible. **Stop scan** lets a command already in progress finish.

[Compare detectors, measured speeds and training effort](docs/DETECTORS.md)
 · [AI developer handoff](AGENTS.md)

**New in v0.5.29** · Choose ChatGPT, leave the waveform on
Automatic and start Hands-free Direct. ChatGPT Live plays replies and
instrument updates in the same call. Hands-free opens two Live connections
under one sign-in. Only the first receives microphone audio. The second
reads replies aloud. Both may count toward account usage. The app checks
commands and keeps travel approval local. Browser speech remains optional.

**New in v0.5.28** · Say “set up motion to check direction” after connecting.
Direct voice opens the review with the current Stage settings. The camera
check uses up to 1,000 steps per axis. If the two-minute review expires,
late replies cannot restart it. Say “check directions” for a fresh review.

**New in v0.5.27** · Direct voice reads the current verified stage port and carries detector choices across turns. Ask for a material, then specify the objective and method. A clear detector request loads it without a second confirmation.

**Stop motion**, **Stop scan** and **Esc** leave voice
connected, cancel queued jogs and require fresh motion setup. **End voice**
hangs up. **Cancel reply** withdraws the assistant's reply without sending
your draft. See [what each control stops](docs/AGENT_GUIDE.md#what-each-control-stops).

**New in v0.5.25** · Direct connects in the background with a visible
cancel control. A connection request ends at firmware verification. Ask
“Why isn't it connected?” to hear the result. Direction checks report each
axis and use up to 1,000 steps each. Direct motion setup accepts “The path
is clear” after you check the proposed area. See [hands-free setup](docs/AGENT_GUIDE.md#hands-free-xy).

**New in v0.5.24** · In [Hands-free Direct](docs/AGENT_GUIDE.md#hands-free-xy),
“connect stage” checks eligible USB adapters in sequence for the stage firmware.
Opening a port can reset it. Check that the adapters are idle and safe to reset.
Ask about a pending camera check without closing it. The proposed travel area
is independent of the Stage pitch. Verify the full area before confirming.
Direct voice lets the selected model request a screenshot of the app's display,
including other windows, without a second click. Say “stop sharing” to disable
automatic screenshots.

**New in v0.5.23** · In a signed-in ChatGPT conversation the waveform starts
Live Audio. Microphone audio, including spoken stage commands, goes to OpenAI.
Get permission from everyone in earshot before starting. Choose **Expert**
to change [audio and control strategy](docs/AGENT_GUIDE.md#voice-and-dictation)
independently. The defaults are Automatic audio and B · AI tools.
Stage and Agent share a firmware check and Expert baud setting. A split
startup greeting can now arrive over several reads of the same port.

**New in v0.5.22** · [Hands-free setup](docs/AGENT_GUIDE.md#hands-free-agent)
can read and edit Stage settings, measure motor directions from camera frames,
select library detectors and revise a scan by voice. Say “mute replies” to
keep listening and read answers. Say “speak replies” to restore audio.

**Stage connection** · A saved stage without a USB serial number can be checked
automatically if it is the only recognized USB adapter and its port has saved
directions. Direct can open the port on a first directional jog request.
Opening a port may reset the board. No motion is queued across connection.
Use Review to choose the port manually. If listening pauses, typed conversation
and spoken replies remain available. Select **Enable sound** if prompted.

The waveform starts the selected voice mode.
Use any tab while talking and **End voice** in the header to finish. Enable
**Expert** before starting to set up browser speech. In Direct, “connect stage”
checks a saved USB identity or a port you explicitly reserved for the stage.

**Controls and scan maps** · Controls start on the left. Use the arrow in the header
to switch sides without moving the capture area. Restore a maximized window first.
The waveform offers a speaker test before microphone access and reports playback
failures in Agent. Brief browser recognition gaps can resume listening during
the same call. A gap ends hands-free motion access and drops pending speech.

Scans with detectors now keep full hit photos and tiny previews of other fields
by default. [Read about maps, saving and cancellation](docs/SMART_SCAN.md#what-gets-saved).
Stop keeps a partial scan. Skip maps keeps the photos. Abort asks before
discarding this run.

**New in v0.5.18** · [Hands-free Agent](docs/AGENT_GUIDE.md#hands-free-agent) handles detector selection,
focus, local checks and scan results by voice even with the stage disconnected.
Review moves, corners, scan lines, smart scans and candidate returns by voice.
Hands-free is checked beside Expert. Agent starts on **Hands-free · Direct**. Set clearance once per supervised session.
Choose Direct for short spoken commands or Review for single-use route codes. Try “move by frame”, “slower” or “scan to the end of the line”.
Starting a conversation alone never arms the motors.

**New in v0.5.17** · Browser speech became available across temporary model chats.
Choose your reply voice independently. Follow answers as they arrive in Agent.
[Voice and privacy](docs/AGENT_GUIDE.md#voice-and-dictation).

Find an edge or corner with adjustable increments and independent travel limits.
Check the signed limits carefully before starting. Smart Framing targets 15%
overlap using measured image shifts. [Compare Smart and Regular scans](docs/SMART_SCAN.md).

**New in v0.5.16** · After a scan, ask “Smart Go to flake 3” to compare
the returned view with the original photo locally. An optional fine adjustment
requires checked axes, reliable overlap and separate approval. Physical correction
is experimental. [How to use Smart Go](docs/AGENT_GUIDE.md#smart-go).

Direction checks use the distances set in **Stage**.
If you cannot see a shift, say “I didn’t see movement” or “Not sure”.
The app leaves the direction unverified without repeating the move.
Expired connection reviews explain how to request a fresh one.

Use one [in-app conversation](docs/IN_APP_AGENT.md)
to inspect the view, find an edge, draft a smart scan, adjust overlap
and ask questions during a run. Shortcuts and Expert keep the conversation.
Fresh jogs, direction checks and corner searches use the X and Y settings
in **Stage**, initially 6,000 steps at 0.4 rev/s. Choose smaller distances when needed.
Check clearance before approving each axis. This does not change scan pitch
or boundary travel limits. In v0.5.14 use **Stage settings** on the preview
to request the current values.

Both **Find** lists show the exact filenames on disk,
including the extension. Hover over a model to see its full path.

All live detectors start with **No minimum area**.
The in-app agent reads bundled detector labels, can offer a switch and runs
Find without a counts popup. Review images before sharing. Use **Shortcuts**
for optional controls or to stop sharing the microscope area.

For a new chip, choose a file matching the target and objective in **Find**.
Check the microscope view directly.
**Train** defaults to [Auto · substrate + contours](docs/TRAINING.md#automatic-substrate-estimation)
for colour and CNN proposals. No separate substrate photo is needed.

**Find** opens one list of [70 example models](models/examples/README.md).
Choose from the dropdown or use **Open file** above it. Opening your own
model switches the list to that folder. The line below shows the loaded
detector type. Use **Examples…** to pick a bundled detector again.

Open **Agent**, connect your provider and choose a model.
**In-app agent** starts automatically. Keep that conversation open during
scans. Start with the stage disconnected
and ask the agent to inspect settings without moving anything.

[In-app agent, saved chats and scan updates](docs/IN_APP_AGENT.md) ·
[Scan and voice guide](docs/AGENT_GUIDE.md) ·
[External agent link](docs/EXTERNAL_AGENT.md)

Already installed? [Open Agentic again](#open-agentic-again-on-windows) · [Update or go back](#update-or-go-back-to-an-older-version)

## Install on a lab PC

1. Install [Miniconda](https://www.anaconda.com/docs/getting-started/miniconda/install)
   if needed. It includes Python. Allow internet and about 6 GB for setup.
2. [Download the Agentic launcher ZIP](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/latest/download/Agentic-Flake-Searcher-Deploy.zip)
   and extract it. Keep the **Agentic-Flake-Searcher-Deploy** folder together.
3. Open that folder. Double-click **Start Agentic Flake Searcher.cmd** on Windows x64
   or **Start Agentic Flake Searcher.command** on Apple Silicon. Leave the console open.
   The first run installs Agentic in your user folder and creates its own
   Conda environment. It also downloads about 875 MB of examples once per
   user. If interrupted, use **Train → Example photos** to retrieve a missing
   group. Use the same shortcut each time. It reopens the selected
   version offline. **Choose Agentic version.cmd** lets you change versions.
4. On Windows, close the app and run **Check Agentic Windows.cmd** from that folder.
   Look for **PASS**. This checks the tabs and detectors without moving hardware.

## Open Agentic again on Windows

Double-click **Start Agentic Flake Searcher.cmd** in the extracted
**Agentic-Flake-Searcher-Deploy** folder. Start reopens your selected version
offline using its existing environment. For a desktop shortcut, right-click
the file, choose **Show more options** if needed, then **Send to → Desktop
(create shortcut)**. Keep the launcher files together.

**Lost the extracted folder?** Press **Win + R**, enter
`%USERPROFILE%\Agentic Flake Searcher\app` and press Enter. Open a version
folder, then **deploy**, and run **Start Agentic Flake Searcher.cmd**.
Start follows the selection in `app\current.txt` even when you run it from
a different version's folder.

## Update or go back to an older version

1. Finish your scan, save your work and close Agentic. Keep the entire
   `%USERPROFILE%\Agentic Flake Searcher` folder.
2. Open **Choose Agentic version.cmd** in your launcher folder. Connect to
   the internet to see new releases. Choose **v0.5.29**. To go back,
   pick a previous version. Type the **list number** beside it and press Enter.
3. Leave the console open until setup finishes and the app opens. Check the
   version in the console. Close the app normally to save the selection.
   Next time, use **Start Agentic Flake Searcher.cmd**.

Older copies of **Check Agentic Windows.cmd** look for the old model folders.
Use the check inside `%USERPROFILE%\Agentic Flake Searcher\app\v0.5.29\deploy`
or extract the latest small launcher ZIP. The existing Start and Choose
shortcuts still work.

**How long will it take?** Each new version sets up its own Conda environment
once, so the first launch can take as long as the original installation.
Switching back to a working installation reuses its environment. **(downloaded)**
means the app files are present. An interrupted setup may still need to finish.

**Only see “Choose version.cmd”, or missing a release?** Extract the
[latest small Agentic launcher ZIP](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/latest/download/Agentic-Flake-Searcher-Deploy.zip)
into a separate folder. Run **Choose Agentic version.cmd** there. It finds
the releases already installed for your Windows account.

**What carries over?** The same Windows account keeps its personal detectors,
reviews, saved scan images, scan history and saved motor directions. Keep
original photos and custom output folders in place. Ollama keeps its own
downloaded models. Start Ollama and choose **Agent → Ollama → Reload** to
see them. Custom stop phrases and chat sign-in last for one session.
[See where files live](#where-are-my-files) · [Launcher help](deploy/README.md)

**Already tried the source ZIP?** Close the preview and follow the [lab installation steps](#install-on-a-lab-pc).
The shortcut in the source ZIP’s top folder runs the extracted source in place.
Both modes use the same personal Agentic library for this Windows account.
Keep any original photos, custom models or scan folders in their current locations.

## Start a search

**Scan** and “Start a scan” in **Agent** default to **smart zigzag**. A row
turns after one full non-chip frame (less than 2% chip), subject to travel
limits. Try “Start a scan for graphene gate” and choose **Try 2 × 2** to
[check the pitch before scanning](docs/AGENT_GUIDE.md#try-four-fields-first).
For fixed counts say “8 by 6” or choose **Regular**. See
[chip preview and calibrated contours](docs/SMART_SCAN.md) for details.

For [returning to scan results, stop phrases, offline downloads and training help](docs/AGENT_GUIDE.md),
open **Agent → Offline models** for local chat setup or **Actions** for shortcuts.
Hover over the microphone or waveform to see what each does.
[Check a view, move and check, or ask about a row](docs/AGENT_GUIDE.md#check-and-move-from-agent)
to see marked images and local folder links directly in Agent.
For [spoken or silent flake alerts](docs/AGENT_GUIDE.md#get-flake-alerts), say
“Tell me when you find a flake” or use **Actions → Flake alerts**.

**Looking for a previous run?** Ask “Where are the images from my last hBN
scan?” or “How long did it take?” in Agent. [Local scan history](docs/AGENT_GUIDE.md#look-up-a-previous-scan)
starts with this build and survives restarting the app. Ask “What time is
it now?” for the lab computer’s clock.

## Before your first motor scan

The app opens on **Agent** with Expert off. Choose **List models**, **Check
view** or **Start scan**. **Check view** always uses the local detector.
Smart scans use the current confirmed direction mapping when available.
Regular scans from Scan use raw motor axes.

In **Agent**, say **“Check motor directions”**. Review the step count, speed and clearance for each motor separately. Report which side shows **new material**, then say “save directions”.
After changing hardware, say **“Retest motors”**. The previous profile stays
on disk until you confirm the new one.

Ask **“Find a corner”** or **“Find an edge”** and choose a side. Review the
chip preview. Try **“Start a vertical scan from there”** and **“Which way
will the zigzag start?”** For example, from bottom right the stage goes
up, steps left, then comes down. Say **“Horizontal first”** to switch.
[See boundary setup and Smart Framing](docs/AGENT_GUIDE.md#find-a-chip-corner).

## Try Agent

Start with **Agent → Offline guide**. Type “I want boron nitride”, then “thin”,
then “5×”. Click the proposed model to load it. Try **Actions** for shortcuts.
You can also select a provider for open-ended conversation. Try **“What do
you know about my setup?”** or **“Ask AI about this view, why might the
detector miss the flake near the bottom?”** Review the capture before sharing.
[Learn what the selected model can see and control](docs/AGENT_GUIDE.md#ask-the-selected-model).

Click the choices under chat or say them. Try “list models”, “use number two”
or “start a scan for graphene gate”. In the scan draft say “X 12 steps, Y 8
steps and half speed”, “undo”, “redo” or “review plan”.
[See what can be changed by chat](docs/AGENT_GUIDE.md#edit-a-plan-by-chat).

| Choice | Getting started |
| --- | --- |
| Offline guide | Built-in commands and follow-up questions. No account or language model. |
| ChatGPT | Click **Sign in** and use your ChatGPT account in the browser. The first connection automatically installs the [official Codex software](https://developers.openai.com/codex/cli/) (about 200 MB) if needed. |
| OpenAI API, Claude API, DeepSeek API | Click **Connect**, open the provider’s key page if needed, paste your API key into the password field, then **Load models**. API billing is separate. Disconnect to clear the session key. |
| Ollama | Start [Ollama](https://ollama.com/) with a downloaded chat model. Click **Reload** and select it. A vision model is needed to discuss pictures. |

**Seeing Get CLI on an earlier release?** The app could not find Codex,
the program it uses for browser sign-in. To keep that release, install
[Codex for Windows](https://developers.openai.com/codex/cli/), then reopen
Agentic and click **Sign in**. Your default browser opens. Automatic
Codex setup is available from Agentic v0.4.2 onward.

The second row chooses the **chat model** for the selected provider. With
browser sign-in, Codex recommends the first choice. **Auto** prefers high effort when idle and medium during a scan when available. Available effort levels vary by model.
If an API rejects a setting, try Auto or another model. Changing the chat
model clears the conversation. Your flake detectors stay loaded.

**Privacy** — Online chat sends messages and instrument context to your
selected provider. Review images before sharing. **Watch this scan** can
share multiple sampled detector overlays if you explicitly allow them.
The scan worker runs independently of the agent. Use temporary chats on a
shared PC. Saved chats can include images and tool results and are unencrypted.
Sign out in Agent and in your browser. Use a separate OS account per operator.

### Speak with the assistant

1. **Microphone** puts one phrase in the message box. Check the text and click
   **Send**. Even a dictated “stop” stays in the draft until sent.
2. **Waveform** starts the selected audio mode. Automatic uses Live Audio
   for signed-in ChatGPT, local speech for Offline guide and Ollama, and
   Browser speech for other compatible providers. Allow microphone access
   if asked. Leave the voice tab open when using browser audio. Browser speech
   may send audio to a recognition service even with a local model. Say
   “mute replies” to keep listening and read responses instead.
3. When a reset is safe, say “connect stage” in Direct or choose **Connect · reset…**.
   [Stage connection and setup](docs/AGENT_GUIDE.md#hands-free-xy) explains dedicated ports.
   Review clearance before starting a camera direction check.
4. **End voice** works from any tab. Switching tabs ends movement permission and
   image sharing while the conversation continues. **Speak replies** alone reads answers.

On Mac, allow Microphone and Speech Recognition when prompted. The first
use builds a small helper with Apple Command Line Tools. If needed run
`xcode-select --install` once. Recognition runs on device where supported.
Apple may process audio otherwise, even with Offline guide. Choose
**Actions → Require on-device speech** to refuse that fallback. On Windows,
enable desktop microphone access and install a compatible Windows speech
language. Choose **Voice and dictation** in the Agent menu to review audio settings.
Provider speech services send audio or reply text to the selected service and
may cost extra. Standard speech is turn-based. Use headphones for optional
interruptions. Background speech can be transcribed.
[Voice and dictation options](docs/IN_APP_AGENT.md#voice)
**Never rely on voice for an emergency stop.**

### Things to try

| Try saying | What happens |
| --- | --- |
| “Connect”, “move right” | Refresh ports and select one to check the firmware greeting, or review a jog using the Stage distance and speed. |
| “More”, “again”, “go back” | Review another movement or retrace the last acknowledged X/Y steps in reverse order. “More” after a scan slowdown proposes another reduction. |
| “Keep moving” | Continue the last single direction for up to 5 seconds or the selected step count, whichever comes first. |
| “Draw an N”, “trace a circle” | Preview the actual X/Y steps, even if disconnected. Change size and speed before approval. |
| “Check focus”, “refocus” | Compare local sharpness or review an autofocus sweep with compatible Z hardware. |
| “Load a model”, “add a second model” | Choose a trusted detector from the library or another folder. |
| “Check the current window” | Run the selected detector locally and see the marked view. |
| “You missed a flake” | Retry the last local view with finer sampling and discuss the two results. |
| “Take a look” | Preview one capture before asking the selected AI about it. |
| “Start a scan” | Review detector, steps, speed and folder. Choose **Preview chip** and confirm the limits before starting smart zigzag. |
| “Try a small scan”, “try suggestion”, “full scan” | Preview a fixed trial, review a measured step change, then reopen the larger plan from the current position. |
| “Scan status”, “slow down” | Get counts, or approve a 20% reduction on both axes for future moves of this scan. |
| “Train a model”, “train a neural network”, “resume review” | Open guided training. You choose the photos, verify labels, save and activate models. |

**Connect** lists likely Arduino and ESP boards first, then common USB
adapters such as CP210x, CH340 and FTDI. Enumeration opens no ports.
A board name alone cannot establish that this device controls the stage. Opening a port can reset
a board. Only select the stage port. The check waits up to four seconds for
the supplied firmware greeting and sends no commands. Boards that do not
greet on open may need manual setup in Stage. Software zero is relative to
connection. Verify actual position and travel in the lab. The supplied
sketch targets the Arduino Nano. An ESP requires its own compatible stage
firmware, serial settings and wiring. Keep the Nano sketch off ESP boards.

### Movement and focus

Ask a connected language model for any shape. It proposes X/Y points. Check
the preview carefully because models can misinterpret a shape or scale.
Offline guide knows N, square and circle. You can also enter your own
coordinates like `path 0,0 0,100 100,0 100,100`. Points are in motor steps
relative to the start. The controller moves one axis at a time, so diagonals
use small alternating steps. Travel memory expires after two minutes, a
connection or position change, a new scan, a detector change or clearing chat.

**Stop motion**, **Stop scan** and **Esc** in the main window work locally
while the AI is busy. Sending “stop” or saying it while **Listening** also
requests a stop. A command in flight can finish. “Slow down a bit” lowers the
speed of remaining path moves. During a scan, review the suggested reduction.
A path ends after 60 seconds at most, subject to in-flight commands. Hiding
Agent requests a stop for paths, continuations and focus sweeps. Ordinary
scans continue when you change tabs.

**Check focus** compares the centre of the overlay locally. A higher score
indicates sharper edges for the same field, lighting and objective. Keep the
overlay on a textured, live microscope image. A frozen image, camera delay
or noise can give a misleading result. The included Nano sketch is X/Y only.
**Refocus** requires [compatible Z firmware](docs/DEVELOPMENT.md#stage-and-focus-contract)
and verified clearance. It samples above and below the starting plane.
An unclear or edge peak returns to the start. A stop or error ends the
sweep without another automatic move. Verify the final view yourself.

The software reports
candidate frames. It cannot verify flake quality, diagnose a motor from its
connection or guarantee that model advice is correct. Check the live status
and action labels. The assistant cannot run arbitrary code or serial commands.

## Try a photo

Use your own photos or the [112 examples](flakes/README.md). You can
leave the stage disconnected.

1. In **Find**, choose a model matching your objective, such as
   `Graphene-monolayer-5x-Colour-local.flake.json` for a 5× photo.
2. For two targets, choose **Add second model (optional)** and select `Graphene-gate-5x-Colour-local.flake.json`.
3. Select **Test photo**. Try a known flake and a blank field. Green marks
   the first model, magenta the second and yellow their overlap.

The [starter models](models/examples/COLOUR.md) flag candidates. Colour alone
cannot confirm layer count or gate suitability.

## Match the microscope view to a photo

1. In **Find**, choose a detector. Place the overlay inside
   the image, clear of toolbars and black margins. Open **View setup**
   or the button showing the current view settings.
2. Bundled **5× Colour contours** and **5× Contours CNN** start with
   **Local contrast · nearby substrate** and **No minimum area**. This uses
   the matching Colour local calibration on the current window. New Auto models
   use their trained reference. All detectors start with the area filter off.
   Use **Model default** to restore the original cutoff.
3. Check a known flake and a blank field. To reject small specks, choose
   **Set area in screen pixels** and try **200 px²**. **No minimum area**
   retains the other filters and may slow down the CNN. Zoom is optional.
4. Choose **OK → Check microscope view**. Double-click the result to inspect it.
   **Reset → OK** restores the live defaults. For the original contour
   behaviour choose **Model default** and **Estimate from view edges**.

**Estimate from view edges** uses the outer 15% of the current crop. A
smaller crop can have brighter edges than a full frame. To use a fixed
reference instead, run **Test photo** and choose **Last test photo RGB**
under the same lighting and exposure. Viewer zoom remains available for
scaling the model default and calibrated dimensions.

Area settings apply to all current detectors for microscope checks
and new scans using the loaded models. A new primary selection or restart clears
them. File tests, training, running scans and chip boundary rules
stay unchanged. [What scaling can and cannot correct](docs/DETECTORS.md#screen-captures).

## Where are my files?

In **Agent → Actions → Show local folders**, click **Project** to open
the running installation or **Bundled detectors** to view the included models.
On Windows, press **Win + R**, enter `%USERPROFILE%\Agentic Flake Searcher`
and press Enter. On macOS use `~/Agentic Flake Searcher`.

| Inside that folder | Contents |
|---|---|
| `app/v0.5.29/` | Installed release, code, README, docs and firmware |
| `app/v0.5.29/models/examples/` | All 70 bundled detectors |
| `flakes/` | 112 shared example photos grouped by material, target and magnification |
| `conversations/` | Optional, unencrypted saved agent sessions. Use only on a private OS account |
| `app/current.txt` | Selected release after the launcher completes |
| `models/` | Personal detectors shared across Agentic versions |
| `*.review.json` | Guided reviews with references to original photos |
| `scans/` | Default Agent scan folders. Custom destinations remain where selected |
| `scan-history.jsonl` and `stage-directions.json` | Local run history and saved calibration |

Personal files appear as you use each feature. Conda manages the separate
`agentic-flake-searcher-v0.5.29` environment. Its exact location appears as
`environment_prefix` in `app/v0.5.29/.flake-searcher/install-state.json`.
The standard app uses a separate **Flake Searcher** folder. Use **Find → Open
file** to load a trusted model from there or another folder.

## Use or train a model

- **Find** lists bundled and personal models. Use **Open file (.flake.json or .h5)**
  to try a trusted model from another folder.
- **Train** supports both formats in the standard installation. Confirm flakes
  in two different photos to help guide later suggestions. For a neural
  network, confirm non-targets too. **Train and save** creates a new file.
  Choose **Use in Find** to activate it. The app never retrains or switches
  models automatically.
- **Scan** keeps your selected model or pair throughout the scan. Either
  target can trigger a save. Start with **Save all frames** to check for misses.

Only **Expert → Train → Manual samples + SAM2 (.h5)** needs the full
installation. [Train a few-layer graphene model or share one](docs/TRAINING.md).

## Stage and hardware

Connect in **Stage** before moving. [Check the live view and motion](deploy/README.md#check-a-windows-installation) separately.

<details>
<summary>Stage behaviour, wiring and firmware</summary>

- X/Y speed and motion commands run as one transaction. Coordinates update
  only after the firmware acknowledges the command.
- A timeout, malformed reply, disconnect or serial error marks the position
  unknown and stops an active scan.
- Auto Scan disables jogging. Stop and the safety disconnect remain available.
- The bundled firmware supports X/Y only. Z requires a separate compatible controller.

[Arduino Nano firmware](firmware/stage_controller/stage_controller.ino) ·
2,000,000 baud · Two TB6600 drivers and two NEMA 17 motors

| Axis | ENA+ | DIR+ | PUL+ |
| --- | --- | --- | --- |
| X | D13 | D11 | D12 |
| Y | D5 | D4 | D3 |

</details>

## Run from a source checkout

For development, extract the [whole source ZIP](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/archive/refs/heads/main.zip)
and use the top-level **Start Agentic Flake Searcher.cmd** or **.command**.
This runs in place and leaves the installed release selected. Use the
top-level **Check Agentic Windows.cmd** for this source mode.

<details>
<summary>Developer setup and commands</summary>

Run `python deploy_flake_searcher.py` from the repository in a Conda base
prompt. This creates the separate `agentic-flake-searcher` environment. Alternatively,
choose a command below.

```text
python deploy_flake_searcher.py --setup runtime
python deploy_flake_searcher.py --setup full --preview
python deploy_flake_searcher.py --setup full
python deploy_flake_searcher.py --verify
python deploy_flake_searcher.py --launch
```

[Installation and troubleshooting](docs/INSTALLATION.md) ·
[Development and tests](docs/DEVELOPMENT.md) ·
[Detector evaluation](docs/EVALUATION.md)

</details>
