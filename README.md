# Agentic Flake Searcher · Experimental preview

A microscope overlay with an optional conversational assistant. This is a
separate project based on [Flake Searcher v0.4.0](https://github.com/Mohamed-ShehabEldin/flake-sreacher-overlay/releases/tag/v0.4.0).
Stage, Find, Scan and Train still run without an AI service.

> Test first with saved images and a disconnected stage. Confirm the axes,
> speed and clearances on your instrument before motion. Keep the physical
> disconnect accessible. **Stop scan** lets a command already in progress finish.

## Open the preview

1. Install [Miniconda](https://www.anaconda.com/docs/getting-started/miniconda/install)
   if needed. Python comes with it. Allow internet and about 5 GB for setup.
2. [Download the preview ZIP](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/archive/refs/heads/main.zip)
   and extract the **whole folder**.
3. Double-click **Start Agentic Flake Searcher.cmd** on Windows x64 or
   **Start Agentic Flake Searcher.command** on Apple Silicon. Use the file in
   the top folder. Keep the console open. The first run creates a separate
   `agentic-flake-searcher` environment. Later launches reuse it.
4. On Windows, close the app and run **Check Agentic Windows.cmd** to test
   the five tabs and bundled models on a synthetic image. No hardware moves.

## Try Agent

Start with **Agent → Offline guide**. Type “I want boron nitride”, then “thin”,
then “5×”. Click the proposed model to load it. Try **Actions** for shortcuts.
You can also select a provider for open-ended conversation.

| Choice | Getting started |
| --- | --- |
| Offline guide | Built-in commands and follow-up questions. No account or language model. |
| ChatGPT · Codex | Install the [official Codex CLI](https://developers.openai.com/codex/cli/) once. Click **Sign in** and finish in the browser with a Codex-enabled account. No API key to paste. |
| Ollama | Start [Ollama](https://ollama.com/) with a downloaded chat model. Click **Reload** and select it. A vision model is needed to discuss pictures. |

**Privacy** — Online chat sends your messages, recent turns and a short
instrument summary to the selected provider. Only **Preview image for AI**
can attach a microscope image, after you approve it. The scan loop never calls
an AI service. Never put credentials in chat. On a shared PC, **Sign out** in
Agent and in your browser. Use a separate OS account per operator.

### Speak with the assistant

On Windows, choose your provider and enable **Hands-free** in Agent. Wait
for **Listening** and speak. Windows speech recognition sends the transcript
to the selected assistant. After each reply the mic reopens. Say **stop
listening** to finish. Leaving Agent ends the conversation mode. Try “hBN”,
“thin”, “5x”, then “load that model”. Only a proposed bundled detector can
be accepted this way. Confirm hardware actions and image sharing on screen.

**Talk** sends a single utterance. For editable dictation use Win + H or
macOS Dictation. **Speak replies** uses system speech. Mac users can use
[Voice Control](https://support.apple.com/guide/mac-help/mh40719/mac)
to dictate and press Return. Check the OS language, microphone permissions
and dictation privacy settings. Use a headset to reduce feedback.

Speech is turn-based. During a reply the mic is off. Background speech can
be transcribed. Never rely on voice for an emergency stop.

### Things to try

| Try saying | What happens |
| --- | --- |
| “Connect”, “move a little right” | Refresh ports and select one to check the firmware greeting, or review a 10-step jog. |
| “Load a model”, “add a second model” | Choose a trusted detector from the library or another folder. |
| “Check the current window” | Run the selected detector locally and see the marked view. |
| “You missed a flake” | Retry the last local view with finer sampling and discuss the two results. |
| “Take a look” | Preview one capture before asking the selected AI about it. |
| “Start a scan” | Review the grid, travel, speeds and folder. Only **Start scan** authorizes motion. |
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

**Stop scan** works locally even while the AI is busy. The software reports
candidate frames. It cannot verify flake quality, diagnose a motor from its
connection or guarantee that model advice is correct. Check the live status
and action labels. The assistant cannot run arbitrary code or serial commands.

## Try a photo

Skip **Stage** and use your own microscope photos. The private `flakes`
collection is excluded from the download.

1. In **Find**, choose a model matching your objective, such as
   **Graphene monolayer · 5×** for a 5× photo.
2. For two targets, choose **Add second model (optional) → Graphene gate · 5×**.
3. Select **Test photo**. Try a known flake and a blank field. Green marks
   the first model, magenta the second and yellow their overlap.

The [starter models](models/starters/README.md) flag candidates. Colour alone
cannot confirm layer count or gate suitability.

## Where are my files?

The extracted folder contains `main.py`, `flake_searcher/`, `docs/` and
`models/` with 8 colour starters and 6 neural networks. Your reviews and
personal models go in `Agentic Flake Searcher` in your home folder. On Windows,
press Win + R and enter `%USERPROFILE%\Agentic Flake Searcher` after saving
your first review. To use an original model, open its file in Find or Agent.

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
- The firmware supports X/Y only. Z controls are disabled.

[Arduino Nano firmware](firmware/stage_controller/stage_controller.ino) ·
2,000,000 baud · Two TB6600 drivers and two NEMA 17 motors

| Axis | ENA+ | DIR+ | PUL+ |
| --- | --- | --- | --- |
| X | D13 | D11 | D12 |
| Y | D5 | D4 | D3 |

</details>

## Run from a source checkout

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
