# Agentic launcher

For this preview, extract the entire repository and use **Start Agentic
Flake Searcher.cmd** or **Start Agentic Flake Searcher.command** one folder
above this one. These files pass `--source` to the launcher to install and run
the extracted code. The standalone version picker is reserved for future
packaged releases of the agentic project.

## Check a Windows installation

After the first launch, close Flake Searcher and double-click **Check Agentic Windows.cmd**.
It uses the selected version offline, opens all five tabs, loads all 14 included
models and checks dual detection on a synthetic image. Look for **PASS** in the
console. It does not operate the stage, take screenshots of the microscope,
train a model or change the selected version. If a check fails, save the console
message along with the app version.

For a lab check, open **Find**, test a known photo and a blank field, and
compare **Check microscope view** with the same field on screen. Confirm the
capture area and objective before filtering scans. Check serial drivers,
stage directions and motion on the actual hardware following your lab procedure.

## Packaged releases only

On Windows double-click **Choose version.cmd**. For other systems, run `python launcher.py --choose` from this folder using your Conda base Python. Pick a number to install or switch. The list requires packaged stable releases on this repository. If offline, previously downloaded versions are available. You can always reopen one by tag. Earlier GitHub versions use their original setup instructions.

| Command in a Conda prompt | Action |
| --- | --- |
| `python launcher.py --version v0.4.0` | Open that exact version |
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
