# Experimental starter models

Choose a model in **Find** that matches your objective and sample. These
eight portable `.flake.json` files are ready to use with this version of the
app. They contain colour samples and settings. They require no account,
checkpoint, or training photos.

**Try graphene at 5×** by choosing `Graphene-monolayer-5x-Colour-local.flake.json` and then
**Add second model (optional)** and select `Graphene-gate-5x-Colour-local.flake.json`. Use **Test photo** on
known examples and blank substrate. Green marks A alone, magenta marks B
alone and yellow marks grid points shared by both. During validation use
**Scan → Save all frames** so that you can check missed flakes.

The names describe the source folders. The detectors suggest candidates by
appearance. They cannot establish layer count, material, usable area or gate
quality. There was no separate few-layer graphene set. For that target, see
[training with verified examples](../../docs/TRAINING.md#example--few-layer-graphene).

## Development checks

For each row, one image at a time was left out of the colour samples. At
grid spacing 5, the two right columns count how often the selected interior
point fell inside any surviving region or inside the largest one. The final
models include all the retained samples. These small sets were also used to
choose the processing and tolerances, so these are development checks only.

| Target | Objective | Used / available photos | Point covered | In largest region |
| --- | --- | ---: | ---: | ---: |
| Graphene monolayer | 5× | 7 / 7 | 5 / 7 | 4 / 7 |
| Graphene gate | 5× | 22 / 22 | 17 / 22 | 7 / 22 |
| Graphene monolayer | 100× | 6 / 6 | 5 / 6 | 5 / 6 |
| Graphene gate | 100× | 18 / 18 | 17 / 18 | 17 / 18 |
| hBN thin | 5× | 25 / 25 | 23 / 25 | 20 / 25 |
| hBN gate | 5× | 7 / 7 | 7 / 7 | 7 / 7 |
| hBN thin | 100× | 19 / 22 | 15 / 19 | 15 / 19 |
| hBN gate | 100× | 5 / 5 | 4 / 5 | 4 / 5 |

Only the seven 5× hBN gate targets had owner confirmation. Other points were
visually selected from the suggestions with corrections where needed. Three
100× thin hBN photos had ambiguous or reversed contrast and were omitted
from fitting. There was no independent test set or complete negative labelling.
Related views may show the same flake. False-positive rates are unknown.

In a separate check on the full collection, both graphene models at the
corresponding objective fired somewhere in every graphene photo. The two
models can mark different regions of the same field. The hBN models also
overlap considerably. Inspect the locations, especially at 5× where the
largest region may be a distractor. A frame flagged by both models gives
no confirmation of a flake's identity.

## How the models were built

These version 2 files store signed RGB differences. At 5× a local median
estimates the substrate. At 100× a radial fit estimates illumination falloff
using substrate-like pixels. See [the feature code](../../flake_searcher/starter_features.py).
After 5 × 5 pixel smoothing, each retained image supplies the median RGB
difference from a 3 × 3 neighbourhood of grid samples at its selected point.

The fourth number in each row is a per-channel tolerance. It starts at 35%
of the strongest absolute channel difference, rounded and limited to 3–26
levels at 5× or 2–26 at 100×. The 5× graphene gate model subtracts one level
and the 100× graphene monolayer model uses two levels to reduce background
matches. There are no negative samples or physical size thresholds. The
app filters small connected regions as for other local models. Camera settings,
substrate, field of view and image scaling may all change the results.
