# Local review and training

[Compare measured detector speed, marked targets, training effort and Flinder compatibility](DETECTORS.md).
**Compare methods** reports median region detection time on your machine,
excluding display. The guided neural network needs separately labelled non-targets.

The **runtime** installation supports both guided training methods.
After setup, review, training and inference work offline without any provider,
account or API key. Training stays local. Agent chat has separate [sharing controls](../README.md#try-agent).

## Find flakes with an existing model

For a new chip, open **Find** and choose a file matching the target and
objective. Both lists show the actual filenames, including extensions.
In the examples, `Colour-local` estimates the substrate near each point
at 5×. `Colour-radial` estimates how the background changes from the centre
to the edges at 100×. Both use saved colour samples.
**Check microscope view** works without a reference photo.
Keep toolbars and margins outside the frame. Use **Save all frames** on
an unfamiliar setup so you can review misses. You can skip the Stage tab
entirely when working with image files.

- `.flake.json` stores a Flake Searcher colour, contour or Contours + CNN detector.
- `.h5` is a compatible Keras neural network. Load trusted files only.
- `.review.json` saves decisions for **Train**. It is not a detector.

The dropdown starts in `models/examples`. **Open file** above it loads a
trusted detector from another folder and switches the list to that folder.
Use **Examples…** to pick a bundled model again. Hover over a selection for
the full path. Cancelling or failing to open a file leaves the previous
selection in place. Each of the two detector slots tracks its own folder.

The line below each model reports its type after validation. For example,
`gra.h5` can be identified as a neural network even if its name gives no
clue. Sampling details such as patch versus pixel cannot be recovered from
the weights alone. A `.flake.json` can contain a colour detector or a
two-stage contour detector with a CNN. Use **Test photo** for a saved image
or **Train → Example photos** for a new review. Your trained models stay in
your personal library by default. Saving a new model leaves your current
model loaded until you choose to use the new one.

A shared `.flake.json` must use a supported Flake Searcher format. A shared
`.h5` must be a compatible Keras detector. The original models take six
values (background RGB and pixel RGB divided by 255) and return three class
scores per point. Confirm the feature order and label meanings with the
sender before using a third-party model.

## Search for either of two targets

1. In **Find**, select `Graphene-monolayer-5x-Colour-local.flake.json`. This is model A.
2. Choose **Add second model (optional)** and select `Graphene-gate-5x-Colour-local.flake.json` for model B.
   The second list also lets you open a file. Use matching objectives. Known
   mismatches are blocked. Check the objective yourself for unlabelled files.
3. Choose **Test photo**. Green indicates A alone, magenta B alone and
   yellow both at the same grid point. Each point counts once in the total.
   Two detectors can also match different parts of a frame.
4. **Scan → Save detected frames** saves a frame when either model finds
   a match. Start with **Save all frames** during validation. In dual mode
   scan and folder results include `_A`, `_B` or `_AB` for the models that
   fired anywhere in that frame. Saved images retain their original pixels.
5. Choose **Remove model B** from the second list to return to one detector
   or change objectives. A scan already in progress keeps both original models.

See the [starter model notes and checks](../models/examples/COLOUR.md) for
sample counts, calibration limits and possible overlap between targets.

## How the suggestions adapt

Start **Train** with photos of one target at one objective.

- **Choose photos…** opens the files you select directly. On Windows use Ctrl
  or Shift to select several images from one folder. Use this option if folder
  import reports no photos or the folder includes multiple objectives.
- **Whole folder…** uses all PNG, JPEG, TIFF and BMP photos directly inside
  one folder. The Windows folder picker hides files. Click **Select Folder**
  even if the list looks blank. If the app finds no photos, check the folder
  path and file types in its message and try **Choose photos…**.

Check the folder name and photo count when naming your model. Byte-identical
photos count once in the review. Keep the originals in place.
The first points favour coherent contrast patches near the centre.
In colour reviews, move the white point in either view before confirming.
The outline is approximate. In neural reviews, a dashed white ring is only a
suggestion. Click to label a region and inspect the coloured overlay.

After two confirmed flakes on different photos with enough contrast, the
app looks across each pending photo as you open it. It compares the signed
RGB difference between the flake and the surrounding substrate with the
confirmed examples in this review. It favours points inside a coherent region
and uses the original position to choose between similar candidates. Rejected
colours veto matches. If there is no match, check the original suggestion
or skip the photo. The target name does not tell the app what a material looks
like. Contrast alone cannot verify thickness, shape, size or suitability.

**Adapt suggestions** is on by default. Turn it off to hide neural suggestions or see the original colour suggestion.
Moving a point manually takes priority. Confirming a correction or clearing a
label changes future suggestions. Earlier decisions remain as you saved them.
Reopening a review rebuilds the suggestions from its stored decisions.
Unconfirmed points and skipped targets never become positive examples.
No suggestions train, save or replace an active detector automatically.

## Automatic substrate estimation

**Auto · substrate + contours** is the default for colour training and
Contours + CNN. Use labelled photos you already have for one target at
one objective. An older colour review works if its original files are
available. The app verifies the photos and remeasures contrast at each
confirmed point. It stores one reference method with the new model.
Every file, folder, live check and new scan recomputes that reference
from its own pixels. No RGB value is carried over from the training field.

Auto compares each 5 × 5 smoothed point with nearby substrate. If a
large flake occupies the neighbourhood, the difference can be too small.
Auto then checks whole-field estimates. The selected method appears in Find.
The outline in the review is a preview. **Compare methods** chooses the
reference again using only the training photos in each fold.

For older workflows, **Calibrated contours** keeps the border calculation.
Existing models, the guided .h5 networks and the scan boundary detector keep
their own methods. Auto models require v0.5.9 or later.

## What the colour dot saves

A white ring shows the proposed point. The outline is a visual estimate.
For RGB and border methods each confirmed green ring supplies **one RGB triplet**, the separate medians
of red, green and blue in a square centred on the point. The radius is the
shorter image dimension divided by 600, rounded down, with a minimum of one
pixel. For a 5,440 × 3,648 photo this gives 13 × 13 pixels. At an image edge
the square clips to the photo. The review shows the actual patch size.
RGB matches the resulting colour within a tolerance. Border contrast and
calibrated contours use the difference from the border colour. Use **+ Add
another** for different shades and **Clear photo labels** to start over.

## Contours and CNN

1. Select **Train → Flinder-style · Contours + CNN**. Choose photos at one
   magnification or open an existing colour review. Confirm points inside
   representative flakes. Set aside independent test fields and blanks.
2. Select **2. Review candidates…**. The app looks for matching colour
   contrast and filters contours by size and shape across all review photos,
   including those without a confirmed point. It uses a minimum area of
   1,000 square pixels and a maximum aspect ratio of 10. Point rejections
   from colour reviews are ignored here so distractors remain available.
3. Check the object in each box. **Keep flake** and **Reject** teach the
   classifier. **Skip** leaves a crop out. Boxes covering confirmed points
   come first and still require your judgment. Choices save by photo and
   box coordinates. Reopen in the same mode to resume. Clearing the photo's
   labels clears its candidate decisions too.
4. **Train and save CNN** requires at least one kept and one rejected crop.
   Use many examples of both classes from several photos. The classifier
   sees 64 × 64 colour images with nearby context. It can learn from shape
   and texture. It only sees objects the contour stage found.
5. Choose **Use in Find** and test on the reserved photos. Compare with
   calibrated contours on the same fields. Both stages are saved in a single
   versioned `.flake.json` file for v0.5.4 or later. This independent
   implementation uses your local labels and requires no external weights.

## Guided neural network (.h5)

Choose **Train → Neural network (.h5) → Choose photos…**. Use images of
one target at one magnification and reserve separate photos for testing.
Click inside each region. Each click or completed brush stroke saves to the
review immediately. Use **Next** when you are ready for another photo.

| Tool | What the colour means |
| --- | --- |
| **Good flake** | Green pixels teach the target. This replaces orange or blue at the selected pixels. |
| **Non-target** | Orange pixels teach background or unwanted objects. Green and blue regions stay protected. |
| **Exclude** | Blue removes orange and protects pixels from future background selections. Green stays green. |
| **Erase** | Drag to clear any label. Erased pixels are unmarked and can be filled again. |

**Already marked a good flake orange?** Choose **Good flake** and click
inside it. If you only want to keep it out of training, choose **Exclude**.
For precise corrections, choose **Brush** and paint just the part you want
to change. To turn an existing green label into an exclusion, erase that part
first and mark it blue. **Undo** and **Redo** cover up to 30 edits on the current
photo. They reset when you change photos. **Reset photo** clears all labels
on just this image. **Undo** can restore them before you leave the photo.

**To pick exact pixels**, zoom in and choose **Good flake → Single pixel**.
Each ring marks one original pixel. Its RGB values enter the sample pool
individually, with priority over automatic samples from large regions.
If you plan to fill the background, first use **Exclude → Freehand outline**
around the entire flake, then click your green pixels inside the blue area.
Only the green points teach the flake. A fully green flake already has
protection, even if orange touches its edge. Add blue for uncertain edges.

**Connected area** selects neighbouring pixels similar to the one you click.
Lower **Tolerance** and retry after Undo if the selection leaks across a boundary.
For uneven lighting or faint edges, switch **Connected area** to **Freehand outline**.
Drag around the part you want, then release to close and fill the outline.
Use **Small patch** for a colour sample of up to 5 × 5 pixels. Use the mouse wheel
to zoom, right-drag to pan and adjust **Overlay** to compare with the original.
The counts below the photo show labelled pixels at source resolution.

**Preview remaining background** shows every unmarked pixel in orange.
Choose **Cancel** if it covers a flake you missed. Only choose **Apply background**
if all the remaining pixels really are non-targets. Otherwise mark representative
substrate and distractors individually. Leaving areas unmarked is fine.

**Train and save .h5** requires green and orange examples across the review.
The trainer draws balanced colour samples from those regions. It caps large
selections at 16,384 pixels per class per photo, with a shared budget of
262,144 per class for large reviews. Blue and unmarked pixels supply no labelled
examples. The full image still supplies the same lighting reference as in Find.
The network learns colour relative to lighting. Region geometry helps you
choose the examples and is not a shape input. Test on independent photos.

The app verifies the saved model before offering **Use in Find**. The default
destination is **Agentic Flake Searcher/models** in your home directory.
Guided training works offline without SAM 2. Opening an older point review
in neural mode makes a separate **Neural regions** copy alongside it and
keeps the existing patches small. The original review and photos stay intact.
Use v0.5.3 or later for region reviews. Colour reviews still use points.

## Example · Few-layer graphene

1. Collect independently verified examples at one magnification and under
   comparable lighting. A monolayer or gate label alone does not identify
   few-layer examples. Reserve images from different samples for testing.
2. In **Train → Colour model (.flake.json) → Choose photos…**, pick the
   images. Name the target, for example
   `Few-layer graphene 5×`. Include the microscope name if you use more than one.
3. Check the suggested flake in both views. Click inside a better flake if
   needed. **Confirm flake** accepts one interior sample and moves to the
   next pending photo. **Skip photo** withholds the positive sample.
   **Clear photo labels** resets that photo. The outline is approximate.
4. Select **Train and save**. Beginner mode creates an RGB model without
   physical size filters. The app saves reviews under `Agentic Flake Searcher` in
   your home folder and models in its `models` subfolder. No additional
   output folder is required. Every training run creates a separate file.
5. Choose **Use in Find** to load this exact version or close the review
   to keep your current detector. Check the reserved photos. Matches are
   candidates for inspection. A colour match cannot verify layer count.

**Resume a saved review** lists saved work. **Open review (.review.json)** resumes a review
from another folder. Each decision is saved immediately. Moving the marker
alone does not save a label. Changes require explicit retraining.

## Expert mode

Enable **Expert** and select **Colour model (.flake.json)**. You can choose
a separate output folder for new work. Expert versions are saved in
`models` beside their review. Keep outputs outside the source images.

- **Mark non-target** adds a negative colour example and stays on the
  photo for correction. Reject only known distractors. A different confirmed
  patch is retained. Skipping a photo retains its explicit rejections.
- **Refresh folder** adds new photos to whole-folder reviews only.
  Changed or missing originals require investigation.
- **Suggest for pending** searches unreviewed frames with a specific local
  model and proposes an interior point in the largest surviving region at
  grid 5. Without a match the existing suggestion remains. Using this command turns off adaptive
  suggestions for the current session so you can inspect the selected model.
- **Compare methods** holds out one confirmed image at a time. A largest-region
  hit means the largest region includes the grid cell at the chosen point.
  This uses grid ratio 5 and no size filter. A minimum of two confirmed
  images is required. Correlated photos, missing negatives and incomplete
  annotations limit the interpretation.
- **Train new version** offers RGB, relative contrast and optional size filters.

## Run or transfer a particular version

In **Find**, explicitly select the desired `.flake.json` or trusted
`.h5` file at each launch. A failed selection keeps the previous detector.
A running Auto Scan uses its initial selection and settings through the last frame.
With one local colour model, the green markers show accepted grid points and a
white box surrounds the largest region. The saved scan images stay unmarked.
Use **Test photo** first and compare **Check microscope view** under the same
conditions. Use **Save all frames** during validation so misses remain available.

To run an existing model on another PC with this app version, copy just the
chosen model. To continue a review, copy the review and original images too.
If the recorded source folder is unavailable, the app asks you to locate it
and verifies the photos by hash. Use a separate writable folder for reviews.
The deployment instructions are in [Installation](INSTALLATION.md).

## What a colour model learns

This section covers the version 1 models created by **Train**. The bundled
version 2 starters use [objective-specific contrast](../models/examples/COLOUR.md).

The portable model stores median RGB samples from small interior patches.
RGB uses those colours directly. Contrast subtracts the frame border median
from each colour. A flake covering much of the border, different substrate,
camera exposure, lighting or display colour management can change the result.
The model matches all three channels within a tolerance derived from the
strongest channel difference to the border (45%, clamped to 3–42 levels).
Explicit rejected colours veto matches within four levels per channel.

The detector groups neighbouring matches with 8-connectivity and removes
regions smaller than about 1,000 square pixels (at least two grid points).
At grid 5 that is 40 samples. The optional calibration is in µm per image
pixel. Width and height filters use approximate axis-aligned bounding boxes,
not guaranteed contiguous usable areas. Match calibration to the actual
capture resolution. Leave the filters at zero without a calibration.
Prediction batch size applies only to TensorFlow models.

These are optical candidate detectors. No layer number, material, usable
area or gate suitability is certified. A new material such as MoSe₂ requires
its own verified examples. The frozen v0.2.0 evaluation CLI remains specific
to the original TensorFlow detector.

## Manual neural network training

Use the full installation and select **Expert → Train → Manual samples + SAM2 (.h5)**.
This is a separate workflow. You do not need to complete the colour review first.

1. Choose a save directory. The application creates `datapoints/` there and
   writes a new `models/model-NN-<version>.h5` on each successful run.
2. **Collect valid** saves flake pixels you click as positive examples.
3. **Collect invalid** uses the default `assets/checkpoints/sam2.1_hiera_small.pt`
   or a compatible checkpoint to draw a mask. Mark all targets, press Space
   and check the mask before pressing S. Sampled points **outside** the
   mask become negative examples. A missed target can be mislabeled.
4. **Label and train** uses the two saved sample sets. This step and detection
   need no SAM2 checkpoint. Reuse existing samples if both files are ready.
5. Optionally use **Export copy** to save an additional copy under a new name.

Defaults remain unchanged: 1024 maximum display width, 128 SAM2 grid samples,
100 epochs, batch size 32, test split 0.20, and patience 10.

Training and SAM2 modules are imported only when their operations are invoked.
Opening the application or using stage/capture controls does not load
TensorFlow, PyTorch, scikit-learn, or SAM2. TensorFlow is loaded when an HDF5 detector
model is selected or neural training begins. PyTorch/SAM2 load only for invalid
data collection.

Training outputs and collected data remain in the user-selected directory. The
deployer and repository cleanup never prune them.
