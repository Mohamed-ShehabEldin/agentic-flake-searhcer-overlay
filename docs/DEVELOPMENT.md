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

The agent keeps the last 12 conversation entries in memory for the next
request. Switching providers clears the conversation. A temporary Codex
home keeps lab sign-in separate from the normal CLI profile. Login uses
the official CLI browser flow. The app removes this directory on normal
exit or sign-out. A crash can leave temporary files behind. Use individual
OS accounts and sign out of the browser on shared systems.

The assistant proposes one named action per turn. Local code owns the
parameters, review dialogs and stage operations. An answer to a shared image
is advisory only. The port checker listens for the exact firmware greeting
at 2,000,000 baud, ignoring up to 31 startup lines. This is a compatibility
check. It cannot authenticate a board or measure its physical travel.
