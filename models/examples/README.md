# Experimental detectors

In **Find**, open **Starters & saved models** and choose an **Examples** method.
Select a target and objective, then **Test photo**. Keep A loaded and
change the list to try a second method in B at the same magnification.

Each row has seven detectors. Four use `.flake.json` and three use `.h5`.
The neural variants share the same network and differ in training samples.

| Source group | Photos available | Photos used | CNN crops kept / rejected |
|---|---:|---:|---:|
| hBN gate 5× | 7 | 7 | 7 / 11 |
| hBN gate 100× | 5 | 4 | 4 / 9 |
| Thin hBN 5× | 25 | 25 | 18 / 36 |
| Thin hBN 100× | 22 | 18 | 18 / 29 |
| Graphene gate 5× | 22 | 22 | 18 / 43 |
| Graphene gate 100× | 18 | 18 | 18 / 36 |
| Graphene monolayer 5× | 7 | 7 | 7 / 20 |
| Graphene monolayer 100× | 6 | 6 | 6 / 14 |

The source is the [example library](../../flakes/README.md). Each group uses
one provisional target per retained frame, based on earlier starter points,
automated suggestions and visual adjustments. Five frames were left out
because the target or a clean background was uncertain. The empty WSe₂
folder had no examples.

| Filename ending | What was fitted |
|---|---|
| `-rgb.flake.json` | Absolute RGB patch medians. To reduce substrate hits, each per-channel tolerance is capped at four levels and tightened near training background colours, with a floor of two. |
| `-contrast.flake.json` | Patch colours relative to estimated substrate RGB. |
| `-contour.flake.json` | Contrast plus area and shape filters. |
| `-cnn.flake.json` | The same contour stage plus a CNN trained on visually selected crops, following the app's Flinder-style method. |
| `-pixel.h5` | One target pixel and one suggested substrate pixel per photo. |
| `-patch.h5` | Similar pixels in small patches around the same points. |
| `-region.h5` | Sampled flood-filled regions. Large target fills were tightened or reduced to patches to limit leakage. |

**Use these as starting points.** The labels and crops are provisional.
A positive response on training photos checks that the pipeline works.
It cannot establish accuracy on new photos, layer count or gate suitability.
Thin hBN at 5× can pick up a lot of substrate in RGB. Try the existing
[starters](../starters/README.md) and compare on separate known targets
and blank fields under your own illumination. Keep duplicate views of the
same flake together when evaluating. The CNN has few examples and can miss
real flakes. [Training guide](../../docs/TRAINING.md)
