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

**Scan** opens in **Smart** mode with **After a full frame of base** selected.
The default is one such frame. The stage zigzags between rows.
**Regular** uses X and Y frame
counts. **Smart** ignores those counts and turns based on the camera image.
Try **Smart → Try an example without a stage** to practise on a simulated chip.
It cannot start a motor. Expert mode is optional.

1. For your own image, place the overlay on the microscope view near a chip
   corner. Keep at least 8% of the chip visible. Choose **Smart → Preview chip**.
   With no stage connected, you can still try the preview. For movement,
   connect and initialise the stage first, then reopen the preview.
2. Click bare substrate once, for example a pink or violet area away from
   flakes. This samples one colour for the scan. No training data is saved
   and no second click on the background is required.
   Green shading should cover the chip and leave the base clear. Adjust colour
   tolerance. Try another patch if the base also turns green.
3. Choose **Turn at chip edge** for one chip. The algorithm looks at the side
   entering the view, so a dark strip behind the scan does not cause a turn.
   Choose **Wait for full base frame** to continue across partial gaps. A frame
   with less than 2% chip counts as empty. Select 2 or more consecutive empty
   frames to bridge a narrow gap. A wider gap still ends that row.
4. Choose **Review travel and saving**. Enter signed X and Y pitch in steps. Start with a small movement
   and check which side comes into view for positive X. Tick the orientation
   option if it reveals the left side. Negative Y often means down. Verify
   this on your own instrument. Set Y travel to zero for a single X pass.
   For columns, select **Vertical first**, give Y a positive travel limit
   and check which side positive Y reveals. The orientation option now
   applies to Y. The X and Y limits and pitch keep their original axes.
5. Set maximum travel from the starting point, choose an output folder and
   review the limits. Smart scan saves all frames and uses the current Find
   detector(s) if selected. The regular fixed grid is still available.

The stage captures the start, follows X, steps along Y and reverses X.
Vertical first follows Y, steps along X and reverses Y. After reaching the
base the stage backs up to the last chip field before changing passes.
The start line bounds return passes. An empty pass, unresolved outward
boundary at the travel limit, capture failure, moved overlay, time limit
(one hour) or frame limit (10,000) ends the scan. Progress is relative to
the maximum. Camera lag, shadows, a frozen image, changes in white balance
or a base close in colour to the chip can make boundaries unreliable.
Smart scanning stops before another move if three consecutive captures are
pixel-identical after movement. Check the camera and stage. A changing timestamp
or camera noise can hide a frozen view. Software limits are relative to the start. They cannot sense a physical stop.

## Compare detectors

Choose **Train → Colour model → Calibrated contours → Choose training photos**.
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
