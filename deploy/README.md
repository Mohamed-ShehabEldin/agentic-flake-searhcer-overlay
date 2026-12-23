# Agentic launcher

**Windows** — extract the [Agentic Deploy ZIP](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/latest/download/Agentic-Flake-Searcher-Deploy.zip)
and double-click **Start Agentic Flake Searcher.cmd** inside **Agentic-Flake-Searcher-Deploy**.
Keep the folder together. Miniconda includes Python. First setup needs
internet. On Apple Silicon use **Start Agentic Flake Searcher.command**.

The example library downloads once per user (about 875 MB). Starting with
v0.5.6, **Find** lists all bundled detectors in `models/examples`. Opening a
file elsewhere switches the dropdown to the folder you chose.

## Open the app again on Windows

Double-click **Start Agentic Flake Searcher.cmd** or create a desktop
shortcut to that file. Start reopens the selected version offline.
If you lose the launcher folder, press **Win + R**, enter
`%USERPROFILE%\Agentic Flake Searcher\app`, then open a version folder
and its **deploy** folder. Run Start there. All these launchers follow
the version saved in `app\current.txt`.

## Update or switch back on Windows

1. Save your work and close Agentic. Keep your entire Agentic user folder.
2. Double-click **Choose Agentic version.cmd**. Go online for new releases.
   Type the list number for the newest or an older version and press Enter.
3. Keep the console open while the app runs. Close the app normally to save
   the choice, then use **Start Agentic Flake Searcher.cmd** on later visits.

A new version creates its own Conda environment once. Allow time for setup,
even if you already have another version. **(downloaded)** marks versions
whose files are on this PC. A working installation reuses its environment.
If the version picker is missing or outdated, extract the latest Agentic
Deploy ZIP linked above in a separate folder and use its version picker.

Your personal detectors, reviews, scans, history and saved stage directions
are shared across releases for the same Windows account. Press **Win + R**
and enter `%USERPROFILE%\Agentic Flake Searcher` to find them. Start your
existing Ollama installation and choose **Agent → Ollama → Reload** to see
its downloaded models. Sign in again and re-add any session-only stop phrases
as needed. [Full Windows guide](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay#update-or-go-back-to-an-older-version)

If you previously opened the source preview, close it first. The release
uses your existing personal Agentic library. External photos, custom save
folders and files inside an extracted source checkout stay where they are.
Keep them in place. The top-level source shortcut runs that checkout only.

## Check a Windows installation

After the first launch, close Agentic Flake Searcher and double-click **Check Agentic Windows.cmd**.
It uses the selected version offline, opens all five tabs, loads all 14 included
models and checks dual detection on a synthetic image. Look for **PASS** in the
console. It does not operate the stage, take screenshots of the microscope,
train a model or change the selected version. If a check fails, save the console
message along with the app version.

For a lab check, open **Find**, test a known photo and a blank field, and
compare **Check microscope view** with the same field on screen. Confirm the
capture area and objective before filtering scans. Check serial drivers,
stage directions and motion on the actual hardware following your lab procedure.

## Optional commands

From a Conda base prompt in this folder, use `python launcher.py --choose` for the version picker. Offline, it lists locally downloaded versions.

| Command in a Conda prompt | Action |
| --- | --- |
| `python launcher.py --version v0.5.0` | Open that exact version |
| `python launcher.py --latest` | Switch to the latest stable release |
| `python launcher.py --latest --preview` | Check the latest package listing without installing |
| `python launcher.py --install-only` | Set up the app without launching |
| `python launcher.py --full` | Add SAM2 and manual sample collection to the selected environment, about 10 GB total |
| `python launcher.py --repair` | Run setup and verification again for the selected environment |

## Troubleshooting

- If Conda is in a custom location, open its **base** prompt, navigate to this folder and run `python launcher.py`.
- Setup requires access to GitHub, conda-forge and PyPI. If GitHub rate-limits a shared network, retry later. A completed installation opens without a release check.
- If interrupted, run Start again. The launcher checks the ZIP against GitHub's SHA-256 digest and compares its embedded Git commit with the selected tag before extraction. A failed setup leaves the previous version selected.
- A `.flake.json` file is a local colour model. Use compatible, trusted Keras `.h5` detectors only. A `.review.json` file belongs in **Train**.
