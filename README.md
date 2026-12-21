# Flake Searcher Overlay

Find candidate flakes in saved photos or a live microscope view. You can
also train a detector locally or scan with an Arduino-controlled X/Y stage.

> Before moving the stage, clear its path and keep the physical power
> disconnect within reach.

## Install on a lab PC

On **Windows 10/11 x64**, setup needs internet and about **5 GB** of free space.
**Miniconda includes Python.** No separate Python installation, Git, VS Code
or AI account is required.

1. Install [Miniconda](https://www.anaconda.com/docs/getting-started/miniconda/install)
   with the default settings. Skip this if you have Miniconda, Anaconda or
   Miniforge with Python 3.10 or newer.
2. [Download the launcher ZIP](https://github.com/Mohamed-ShehabEldin/flake-sreacher-overlay/releases/latest/download/Flake-Searcher-Deploy.zip)
   and extract it. Keep the **deploy** folder together.
3. Double-click **Start Flake Searcher.cmd**. Leave the window open while
   it downloads the latest stable release, sets up Python 3.12 and opens
   the app.

On an Apple Silicon Mac, open **Start Flake Searcher.command** instead.
See the [launcher guide](deploy/README.md) for setup help.

### Which file do I double-click?

| File in `deploy` | What it does |
| --- | --- |
| **Start Flake Searcher.cmd** | Opens the app. Works offline after setup. |
| **Choose version.cmd** | Switch releases. Type the number beside your choice and press Enter. |
| **Check Windows.cmd** | Close the app first. This loads all 14 models and tests two together on a synthetic image without moving the stage. Look for **PASS**. |

Each release gets its own Conda environment (e.g. `flake-searcher-v0.4.0`).
The launcher remembers your choice when the app closes normally. Switch between
installed versions offline. For versions before v0.3.0, see [older releases](https://github.com/Mohamed-ShehabEldin/flake-sreacher-overlay/releases).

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

On Windows, press **Win + R**, paste the path below and press **Enter**.

```text
%USERPROFILE%\Flake Searcher
```

Your saved work sits alongside the installed versions. Here’s an example with v0.4.0.

```text
Flake Searcher
├── models/                  Your trained models, shared across versions
├── *.review.json            Saved labels to resume in Train
└── app/
    ├── current.txt          Selected version
    └── v0.4.0/
        ├── README.md        Project overview
        ├── docs/            Installation and training guides
        ├── main.py          App entry point
        ├── flake_searcher/  Python source code
        └── models/
            ├── starters/    8 colour models (.flake.json)
            └── detector/    6 neural networks (.h5)
```

**To read the code**, use **File → Open Folder** in VS Code and select
`app\v0.4.0` or your version. Edits affect the installed app. For development,
use a [separate checkout](#run-from-a-source-checkout).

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
prompt. This creates the separate `flake-searcher` environment. Alternatively,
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
