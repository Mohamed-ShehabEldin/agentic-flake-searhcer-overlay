# Choosing a detector

**First lab run** — load the starter matching your material, target and actual
objective in **Find**. Test a known flake and a blank field before connecting a
stage. For a new target start with **Train → Colour → RGB colour**, then try
**Compare methods**. Choose the fastest method that still catches the hard
examples and leaves a manageable number of regions to inspect. Save a new
version and keep your existing detector until the new one passes fresh tests.

## What to train

| Choice | Training effort | Where it helps | What to check |
|---|---|---|---|
| Bundled colour starter, `.flake.json` | None. Pick target and objective | A first check on graphene or hBN. Local contrast at 5×, radial illumination estimate at 100× | Same optical setup? Different targets often overlap. [Starter evidence](../models/examples/COLOUR.md) |
| RGB colour, `.flake.json` | Low. Confirm an interior point per flake | Stable illumination and consistent camera settings | White balance and brightness shifts |
| Border contrast, `.flake.json` | Low. Reuse the same review | Lighting changes with bare chip around the border | Base, dirt or large flakes at the edges can corrupt the reference |
| Calibrated contours, `.flake.json` | Low to moderate. Reuse the points. Optional size calibration in Expert | Reject very small or elongated regions by area and shape | Thin or irregular targets can be removed. Area in pixels changes with scale |
| Guided neural network, `.h5` | Moderate. Confirm flakes and non-targets, especially confusing distractors | Colour relationships that simple thresholds miss | Learns six colour features. It cannot see flake shape. Test on other fields |
| [Flinder-style · Contours + CNN](TRAINING.md#contours-and-cnn), `.flake.json` | Higher. Mark colours, then keep and reject crops | Similar colours but different appearance or texture | Extra time per candidate. Cannot recover missed contours. Local accuracy and speed need independent validation |
| Manual samples + SAM 2, `.h5` | High. Expert mode, full setup, checkpoint, collect valid and invalid samples | More control over sampling and labelling | SAM 2 helps prepare training data. Inference uses the six-input classifier. Speed depends on the saved network and grid |
| Two detectors in Find | Load two trusted models at one objective | Search for either target in one pass | Extra computation and overlapping detections. Yellow means both fired at a sampled point |

The first three trainable colour methods share labels. **+ Add another** marks
more targets in one photo. Adaptive suggestions start after two suitable
confirmed photos. The app saves each trained version separately. A
`.review.json` is a labelling project. It cannot run in Find.

## What the measurements show

On this **5× hBN gate** set I would try RGB first. All three colour methods
covered every marked point. RGB left the fewest regions to review and had
the lowest median latency. This is a small development check for one setup.
Do not use these timings or rankings as guarantees for graphene or another
microscope.

| Method | Median ms per photo | 90th percentile ms | Marked points covered | In largest region | Regions over 7 photos | Median fit, save and reload |
|---|---:|---:|---:|---:|---:|---:|
| RGB | 50.1 | 51.3 | 7/7 | 7/7 | 61 | 1.32 ms |
| Border contrast | 53.1 | 56.9 | 7/7 | 7/7 | 72 | 0.84 ms |
| Calibrated contours | 252.6 | 256.4 | 7/7 | 7/7 | 92 | 0.79 ms |
| Guided network with provisional negatives | 1,215.2 | 1,265.9 | 7/7 | 5/7 | 593 | 1.89 s |
| Experimental contours + external hBN CNN | 307.1 | 479.9 | 0/7 | 0/7 | 0 | Pretrained CNN |

**Interpret the counts carefully.** Each of the seven photos had one
operator-confirmed target. Each run omitted that entire photo from local
training, including duplicates by content hash. A hit means a surviving
region covered its marked grid cell. Regions include true targets, possible
distractors and fragments. There are no exhaustive negative labels or
independent test chips. Precision, false-positive rate and material or layer
accuracy remain unknown. The guided network used one automatically suggested
substrate point on each of the six training photos per fold. These proxies
were temporary, never entered the review and are weaker than labelled
distractors. No manual SAM 2 training comparison was run.

**Timing protocol.** Apple Silicon arm64, macOS 15.7.3, Python 3.12.16,
OpenCV 4.13, NumPy 2.4.3 and TensorFlow 2.21. Each 5,440 × 3,648 photo was
already decoded. Grid 5 px, batch size 23,000, marker radius 2. One warm-up
and three timed calls per held-out photo, 21 calls per method. Wall time
includes mask generation and detector overlay, excluding imports, file
decode, camera, motor, saving frames and GUI display. Training times use
six photos and exclude human work and proxy selection. Timings vary with
hardware, image size, candidate density and model version.

### How much does adding a second starter cost?

The same seven files were used for timing only. The gate starter has already
seen these images. The smaller size simulates the default overlay's pixel
workload by resizing each photo. Resizing changes scale and colour, so it
does not test detection quality.

| 5× starters | Full photo median | 591 × 581 median |
|---|---:|---:|
| hBN gate | 80.19 ms | 2.50 ms |
| hBN gate + thin hBN | 223.35 ms | 5.56 ms |

## What Flinder actually does

[Clement Collignon's original Flinder](https://github.com/ClementCollignon/Flinder)
uses calibrated colour bands and contours to generate candidate regions.
Its [hunter](https://github.com/ClementCollignon/Flinder/blob/59edf8edbd4bf1aff1deac4ed4fcb3d18e8302d3/Flinder/Hunter_parallele.py#L831-L849)
can then score candidate crops with a convolutional network. The
[trainer](https://github.com/ClementCollignon/Flinder/blob/59edf8edbd4bf1aff1deac4ed4fcb3d18e8302d3/Flinder/ThreadedTrainer.py)
and [six model directories](https://github.com/ClementCollignon/Flinder/tree/59edf8edbd4bf1aff1deac4ed4fcb3d18e8302d3/Flinder/Materials/Default)
are public. [Flinder2](https://github.com/ClementCollignon/Flinder2)
is a separate work in progress. Its public main tree did not contain
equivalent trained weights at the time of this check.

The `.h5` extension alone does not imply compatibility. Flinder stores
weights separately from the architecture. Its hBN CNN takes a 100 × 100 RGB
crop and returns two scores. Find expects a complete six-input, three-score
network for `.h5` files. Our calibrated contours are an independent implementation.

Since v0.5.4 the separate **Contours + CNN** option trains a local 64 × 64
classifier on your own examples. Its weights and first-stage calibration
travel together in one JSON file. The historical experiment below used
different weights, architecture and preprocessing. Its results do not apply
to this new detector.

Selecting a Contours + CNN file checks the calibration and weights immediately.
The first Find or Scan check builds the network in the background. This can
take a minute on a cold Windows installation. Scan waits for both selected
networks before travel and stops if initialization fails. Use Find on a
known field first to check the result.

The experimental row uses **our** contour proposals, clipped boxes padded by
100 pixels, nearest-neighbour RGB resizing, the original
[hBN weights](https://github.com/ClementCollignon/Flinder/tree/59edf8edbd4bf1aff1deac4ed4fcb3d18e8302d3/Flinder/Materials/Default/hBN)
and a class-1 softmax threshold above 0.5. The comparison uses raw fields
without Flinder's microscope calibration, colour correction or JPEG crop
round trip. All 92 proposals were rejected, including every marked target.
This tests transfer to these images only. It cannot measure accuracy of
the original Flinder system. The external weights are neither bundled nor
downloaded by the app. Keep that test out of production scanning.

## Repeat on your own lab PC

1. Keep optics, exposure, camera resolution and objective fixed. Collect
   independent chips, backgrounds, edge fields and hard negatives. Set aside
   unseen fields before starting.
2. In **Train**, confirm targets in at least two photos, then choose **Compare
   methods**. It reports held-out point hits and median region detection
   time at grid 5, excluding overlay rendering. The table above includes
   overlay rendering, so expect different timings.
3. Confirm both classes for guided training. In **Find**, test each version
   on the same unseen photos and blanks. Count misses, spurious regions and
   duplicates separately. Save all frames for the first short scan.

For a reproducible development run, use a source checkout and its runtime
Python. Provide a trusted review. The script verifies image hashes, uses
temporary training files and prints aggregate JSON. Keep reviews and results
private. Omit `--neural` for colour methods only.

```sh
python tools/compare_methods.py "my.review.json" --neural
python tools/compare_methods.py "my.review.json" --time-model "models/examples/hBN-gate-5x-Colour-local.flake.json"
```

Repeat `--time-model` for model B. To reproduce the exploratory table on a
positive-only review, use `--neural --proxy-background` and optionally
`--flinder-hbn "/path/to/hBN/trained_model.h5"`. Only the exact reference
weights are accepted, verified by SHA-256. The script constructs the inference
layers locally. It never downloads code or imports an external model definition.
See [evaluation limits](EVALUATION.md) for the historical neural class handling.

## Screen captures

**Test photo** decodes the source image. **Check microscope view** sees the
displayed pixels inside the overlay. The optional zoom correction uses the displayed width
of the entire image divided by its original width. A 5,440-pixel photo shown
1,360 pixels wide is at 25%, even when the overlay covers only part of it.
For a live preview with a different stream resolution, check the effective
scale against a saved full field at the same objective. Use 100% for models
trained from screenshots at the current display size.

When zoom correction is selected, a 1,000 px² area threshold becomes 62.5 screen px² at 25%. Calibrated length
filters also use the new scale. The grid still samples screen pixels. Zoom
cannot recover lost detail, undo viewer colour changes, or restore the context
outside a crop. Edge clipping, resampling, shape filters and CNN scores can
all change the result. Raw colour hits need to form eligible regions before
they reach the CNN.

For border-based models a tight crop can shift the estimated substrate RGB.
**Last test photo RGB** pins the median border colour from the whole tested
photo until reset or primary model selection. Later tests do not silently
replace a pinned reference. RGB and local/radial models use only the scale
adjustment. Scans that use a different temporary preset keep its own defaults.

### Direct screen area and local contrast

An explicit area overrides the model area in captured px². For contour models
this is OpenCV contour area before the CNN. Other JSON models use connected
grid samples multiplied by the squared stride. Turning area off preserves
colour, morphology, shape, calibrated dimensions and CNN checks. Check the
capture again after changes to the displayed scale. 200 px² is a starting
point, with no universal physical size.

Find starts with no minimum area for all live detectors. For neural networks,
the area of one sample is the frame area divided by the number of grid cells.
The live overlay leaves unmatched pixels visible. Model default restores
the historical five-sample filter. The nonzero-class convention is unchanged.
Find starts with local contrast when all active border-based models are
bundled 5× contours or cascades with matching local calibrations.
File tests keep their original settings. Local mode pairs each such detector
with the same target’s Colour local calibration. It smooths the image, estimates
the local background using a median on a reduced grid, then compares each
pixel with the local colour differences learned by that calibration. The
original contour filters and CNN weights still run. This changes which crops
reach the CNN. Large flakes covering most of the neighbourhood and chip edges
can distort the local estimate. Inspect known targets and blanks before use.
The paired calibration is unavailable for personal models and 100× models.

### What counts as background?

- **Auto · substrate + contours** remeasures reviewed points, including
  negatives, on the same 5 × 5 smoothed RGB signal used during detection.
  It picks the first estimate that separates every confirmed target by
  at least four levels in any channel. The order is local, whole-field
  median, then approximate whole-field mode. The field estimators use
  at most 560 × 380 cells. For mode, discard distant colours outside
  three median absolute deviations per channel (minimum four levels)
  before counting if a majority remains. Otherwise keep the field median.
  If no method passes, Auto tries three levels with tighter tolerance.
  If this also fails, training stops and explains why. A saved detector
  always uses its trained estimator, independent of magnification labels.
  This separation check cannot establish detection accuracy or determine
  the true substrate colour when little bare chip is visible.
- **Colour local** smooths the view with a 5 × 5 average, reduces the sampled
  field to 95 × 65 cells and takes the median of each channel over a 13 × 13
  neighbourhood on that grid. It interpolates these estimates back to the
  sampling positions and subtracts them from the smoothed RGB values. The
  reference varies across the field. A large uniform flake may itself dominate
  the neighbourhood. The bundled 100× starters use a radial estimate instead.
- **Border contrast and contour training** subtract one RGB reference per
  photo from the median colour around each click. The reference is the
  per-channel median of sampled pixels in the outer 15% along each edge.
  **RGB training** stores absolute colours but still uses the reference for
  the low-contrast check and tolerance. Live view choices never rewrite a review.
- **Guided NN** uses the most common value in each channel across the whole
  photo and the sampled pixel's RGB. Non-target marks supply negative examples.
  They do not set the reference. Even **NN patch** classifies one point at
  a time. The patch determines which training pixels are collected.
  If a single NN matches over half the sample grid, Find shows the coverage
  and suggests a blank-field check. This warning leaves detections unchanged.
