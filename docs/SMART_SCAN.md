# Scan a chip by appearance

Try a photo and a disconnected stage first. Check the live view, motor orientation,
camera refresh, physical limits and clearance before any movement. Keep the
physical disconnect accessible. Stop requests can leave a command in flight.

The boundary check compares colours against a bare-chip sample. Large
white highlights or broad changes in brightness with nearly unchanged
colour balance can now halt a run. Check exposure and resample the chip.
A change affecting less of the image can still cause a false turn.
Three exactly matching frames halt further smart travel. Small changes
such as compression noise can hide a stalled camera.

## Choose a scan

- **Regular** uses your speed, signed steps and field count for each axis.
  Choose the output folder and how to save fields before starting.
- **Smart** starts at the current field and defaults to multiple chips,
  horizontal zigzag and Smart Framing. A current corner found in Agent sets
  the starting directions inward. Verify signs and clearance on both axes.
  Try the example without a stage to practise picking a chip colour.

## What gets saved

Both modes default to **Full hits + small previews** with a detector. Hits
are original PNGs in the output folder. Other fields go in `previews/` as
low-quality JPEGs at most a quarter of the original dimensions and at most
256 pixels on the long side. Use these for context only. Smart Go compares
against full images.

Choose **All frames at full quality** to check for missed flakes. Photos-only
runs and trials keep all fields at full quality. **Only hits at full quality**
omits other photos and the colour mosaic.

After travel, open `meta/` in the output folder. If a folder already exists,
a numbered folder keeps previous scans separate.

- `outline.png` shows black outlines of the imaged chip areas on white.
- `candidates.png` numbers candidate regions in scan order. When a detector
  provides only counts, the marker goes at the field centre.
- `colour.jpg` places the photographed fields inside the outlines. Full hit
  images take precedence over previews where they overlap.
- `fields.json` lists field origins, step readings, filenames, candidate
  locations, placement method and whether the run was partial.

These maps estimate coverage. Regular scans estimate substrate colour from
the first field, so start on the chip. Smart scans use the sampled colour.
Placement uses measured overlap, matched landmarks or nominal pitch.
Revisited areas can show the same flake twice. Lighting changes and partial
coverage can distort the outlines. The map never directs motor travel.

**Stop** ends travel and keeps the partial scan. **Skip maps** keeps photos
and skips or cancels rendering without stopping acquisition. **Abort…**
requests Stop immediately. Confirm **Discard** to remove only the current
scan's unchanged files and omit its history entry. **Cancel** keeps the
stopped scan. The stage stays where it stopped.

## Before starting

1. Place the unobstructed overlay at the starting corner with at least 8%
   visible substrate. Verify the actual objective, live refresh, exposure,
   motor directions and limits. Choose Preview chip and click bare substrate.
   Green should cover the chip and leave the base clear. Adjust tolerance
   or try another patch if needed. The sample is temporary.
2. **Multiple chips** turns after one whole base frame (under 2% chip).
   A partial gap in one frame can show two chips. Increase the empty-frame
   count to bridge short gaps along a pass. A wider gap can end it early.
   A whole base view between passes ends the scan.
   **One chip** turns at the entering edge and finishes the final pass
   when the opposite edge in the other direction enters the view.
3. Choose **Review travel and saving**. Check each signed increment, speed,
   output folder, detector and maximum travel from the starting position.
   Vertical first exchanges rows and columns. A zero Y limit gives one
   horizontal pass. The stage can reverse back to the last chip field
   after leaving a chip. Travel limits alone cannot sense a physical stop.
4. **Smart Framing** compares landmarks after each motor increment.
   It targets about 85% movement for 15% overlap. Expert allows 5–50%
   overlap. The last increment may shrink. At turns and limits you can
   get more overlap. Partial backlash can require extra increments.
   Clear Smart Framing for fixed steps between fields.
5. Smart saves each selected field including the starting field. Intermediate
   tracking images stay in memory. Check that landmarks move consistently.
   Insufficient detail, unexpected motion, camera problems, travel limits,
   10,000 image checks or one hour can end the run before the far corner.
   Check the final message before assuming complete coverage.

## Compare detectors

Choose **Train → Colour model → Calibrated contours → Choose photos…**.
Use one target and magnification. You can switch the colour method in the
review before saving. There is no need to train RGB first.

For two targets in one photo, click the first, choose **+ Add another**, click
the second and choose **Confirm flake**. Repeat **+ Add another** for more.
Green markers show saved points. **Clear photo labels** resets this photo.
When training a neural network, also confirm a separate non-target patch.

Confirm at least two different photos for adaptive suggestions and **Compare
methods**. Comparison holds out entire photos and scores every selected point.
Inspect extra regions on blank fields. Choose **Train and save**. New versions are separate .flake.json files.
Use **Use in Find** when ready. The original .h5 network is still available
for training with confirmed positive and negative patches.

The contour method segments the whole image relative to its border colour before grid
sampling. It filters by shape (default area ≥ 1,000 px², longest-to-shortest
side ≤ 10). Expert mode offers area, aspect and calibrated width/height
controls. A partly visible chip can distort the border reference. Train and
test with representative edge views. No method certifies thickness or quality.

[Flinder2](https://github.com/ClementCollignon/Flinder2) inspired the separation
of chip finding and flake classification. Its public quick scan uses brightness
and contours to identify wafers. Its AI and calibration panels do not provide
a trained detector to import. The colour sampling, boundary and shape filters
here are independent implementations. No Flinder2 model or code is bundled.
The original Flinder includes trained crop classifiers. See the
[measured comparison and transfer test](DETECTORS.md#what-flinder-actually-does).
