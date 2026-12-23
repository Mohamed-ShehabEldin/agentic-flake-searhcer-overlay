# Microscope photos

Agentic setup downloads these 112 full-resolution JPEGs once into
`%USERPROFILE%\Agentic Flake Searcher\flakes` on Windows or
`~/Agentic Flake Searcher/flakes` on macOS. Every version can use that copy.
The original camera metadata was removed and all decoded pixels were
compared with the originals. The eight ZIP files live on the v0.5.5 release.
The Git checkout contains this index and the [checksums](manifest.json).

| Material and target | 5× | 100× |
|---|---|---|
| hBN gate | [7 photos](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/download/v0.5.5/flakes-bn-good_for_gate-5x.zip) | [5 photos](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/download/v0.5.5/flakes-bn-good_for_gate-100x.zip) |
| Thin hBN | [25 photos](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/download/v0.5.5/flakes-bn-thin-5x.zip) | [22 photos](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/download/v0.5.5/flakes-bn-thin-100x.zip) |
| Graphene gate | [22 photos](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/download/v0.5.5/flakes-gr-good_for_gate-5x.zip) | [18 photos](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/download/v0.5.5/flakes-gr-good_for_gate-100x.zip) |
| Graphene monolayer | [7 photos](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/download/v0.5.5/flakes-gr-monolayer-5x.zip) | [6 photos](https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/download/v0.5.5/flakes-gr-monolayer-100x.zip) |

In **Find**, pick a model from the dropdown and choose **Test photo**. For a fresh
review use **Train → Example photos**. Only the listed images enter that
review. Folder names describe intended targets. Confirm each label.

Setup checks SHA-256 before installing each pack and photo. A different file
at the same path is preserved. Move it to another name and use **Train →
Example photos** to retry that group. If the network fails, other app features
remain available. The full download is 875 MB. Allow about 1.1 GB for
photos and temporary storage during setup.

For a metered connection, set `FLAKE_SKIP_EXAMPLES=1` before setup to
download groups on demand from Train. To check or complete all groups later,
run `python -m flake_searcher.example_photos` in the installed environment.

[How the 56 example models were trained](../models/examples/README.md)
