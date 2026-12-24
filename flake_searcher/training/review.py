"""Build and update one review per target, microscope and objective."""

from collections import Counter
import hashlib
from time import perf_counter
import json
import os
from pathlib import Path
import re
import tempfile

import cv2
import numpy as np

from ..local_detector import LocalDetector, largest_region, read_image, reference_rgb, version_name
from ..paths import PROJECT_ROOT
from ..library import library_root
from ..starter_features import REFERENCES, substrate


COLOUR_METHODS = {"rgb": "RGB colour", "contrast": "Border contrast",
                  "contour": "Calibrated contours", "auto": "Auto · substrate + contours"}


def short_name(target):
    return re.sub(r'[^\w-]+', '-', target).strip('-')[:50] or 'target'


def check_destination(directory, source):
    directory = Path(directory).resolve()
    protected = [Path(source).resolve(), library_root() / "flakes", PROJECT_ROOT / "flakes", PROJECT_ROOT / "datapoints",
                 PROJECT_ROOT / "deploy example_zmeter-deploy-main"]
    if any(directory.is_relative_to(path.resolve()) for path in protected):
        raise ValueError(f"Cannot save in {directory}. Choose a separate folder for your work, "
                         "such as a new folder on your desktop. Your photos will stay in place.")


def propose(bgr):
    # Curated microscope photos often put the desired flake near the centre.
    # Rank coherent contrast patches there only for annotation, never in inference.
    h, w = bgr.shape[:2]
    small = cv2.resize(bgr, (640, 440), interpolation=cv2.INTER_AREA)
    smooth = cv2.GaussianBlur(small, (5, 5), 1.0)
    crop = smooth[140:300, 240:400].astype(np.float32)
    surround = np.median(crop, axis=(0, 1))
    difference = np.max(np.abs(crop - surround), axis=2)
    y, x = np.ogrid[-80:80, -80:80]
    score = np.exp(-(x*x+y*y)/(2*19**2))
    # Include the centre itself for large uniform regions filling the crop.
    best = (2.0, 80, 80)
    for threshold in (5, 12, 26):
        if np.mean(difference > threshold) > .32:
            continue
        distance = cv2.distanceTransform((difference > threshold).astype(np.uint8), cv2.DIST_L2, 5)
        values = np.minimum(distance, 12) * score
        _, value, _, (cx, cy) = cv2.minMaxLoc(values)
        if value > best[0]:
            best = value, cx, cy
    return [int((240+best[1]+.5)*w/640), int((140+best[2]+.5)*h/440)]


def sample_area(bgr, xy):
    x, y = xy
    h, w = bgr.shape[:2]
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError("Sample lies outside the source image")
    radius = max(1, min(h, w)//600)
    return bgr[max(0, y-radius):y+radius+1, max(0, x-radius):x+radius+1]


def sample(bgr, xy):
    patch = sample_area(bgr, xy)
    return np.median(patch, axis=(0, 1))[::-1].astype(int).tolist()


def outline(bgr, xy, bg):
    # Fit a connected preview around the selected interior. No boundary is a label.
    h, w = bgr.shape[:2]
    step = max(1, w // 1360)
    frame = cv2.GaussianBlur(bgr[::step, ::step], (5, 5), 1.1)
    rgb = sample(bgr, xy)
    t = int(np.clip(np.max(np.abs(np.subtract(rgb, bg))) * .42, 4, 36))
    lo = tuple(v-t for v in rgb[::-1])
    hi = tuple(v+t for v in rgb[::-1])
    mask = cv2.inRange(frame, lo, hi)
    x, y = [v // step for v in xy]
    if not mask[y, x]:
        return []
    cv2.floodFill(mask, None, (x, y), 128)
    contours, _ = cv2.findContours((mask == 128).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contour = cv2.approxPolyDP(max(contours, key=cv2.contourArea), 1.2, True)
    return (contour.reshape(-1, 2) * step).tolist()


PHOTO_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")


class NoTrainingPhotos(ValueError):
    """The directory was readable, but had no supported photos directly inside."""


def review_photos(source):
    source = Path(source).resolve()
    photos = []
    other = Counter()
    folders = 0
    with os.scandir(source) as entries:
        for entry in entries:
            if entry.is_dir():
                folders += 1
            else:
                suffix = Path(entry.name).suffix.lower()
                # A Windows storage provider can report an unknown file type.
                # Let opening a named photo report the actual access error.
                if suffix in PHOTO_EXTENSIONS and (os.name == "nt" or entry.is_file()):
                    photos.append(source / entry.name)
                else:
                    other[suffix or "(no extension)"] += 1
    if photos:
        return sorted(photos)
    count = sum(other.values())
    details = (f"Found {count} other file{'s' if count != 1 else ''} "
               f"and {folders} subfolder{'s' if folders != 1 else ''}.")
    if other:
        details += " File types include " + ", ".join(ext for ext, _ in other.most_common(5)) + "."
    raise NoTrainingPhotos(
        f"No training photos found directly in\n{source}\n\n{details}\n"
        "Choose the folder containing PNG, JPEG, BMP or TIFF photos. "
        "Subfolders are kept separate so different magnifications stay apart."
    )


def make_review(source, target, previous=None, progress=None, *, files=None, selected_only=False):
    source = Path(source).resolve()
    if not target.strip():
        raise ValueError("Enter a target and magnification")
    if previous and previous.get("selected_only"):
        # Locating a moved review must never include neighbouring photos.
        files = [source / row["name"] for row in previous["images"]]
        selected_only = True
    if files is None:
        files = review_photos(source)
    if not files:
        raise NoTrainingPhotos("Choose at least one photo.")
    old = {r["sha256"]: r for r in previous["images"]} if previous else {}
    previous_hashes = {r["name"]: r["sha256"] for r in old.values()}
    records = []
    seen = set()
    for i, path in enumerate(files):
        if progress:
            progress(i, len(files))
        if path.resolve().parent != source or path.suffix.lower() not in PHOTO_EXTENSIONS:
            raise ValueError(f"Choose PNG, JPEG, TIFF or BMP photos in one folder. Check {path.name}.")
        try:
            bgr, raw = read_image(path)
        except (OSError, cv2.error, ValueError) as exc:
            raise ValueError(f"Could not read {path}. Check that the photo opens locally.\n{exc}") from exc
        sha = hashlib.sha256(raw).hexdigest()
        if path.name in previous_hashes and sha != previous_hashes[path.name]:
            raise ValueError(f"{path.name} has changed. Start a separate review.")
        if sha in seen:
            continue
        seen.add(sha)
        if sha in old:
            record = dict(old[sha], name=path.name)
        else:
            xy = propose(bgr)
            record = dict(name=path.name, sha256=sha, xy=xy, rgb=sample(bgr, xy),
                          bg=reference_rgb(bgr), decision="pending", rejected=[])
        records.append(record)
    if set(old) - seen:
        raise ValueError("Existing images are missing or have changed. Start a separate review.")
    project = dict(format=(previous or {}).get("format", "flake-review-v1"),
                   source=str(source), target=target.strip(), images=records)
    if selected_only:
        project["selected_only"] = True
    return project


def read_record(project, record):
    source = Path(project["source"]).resolve()
    path = (source / record["name"]).resolve()
    if path.parent != source:
        raise ValueError("Expected a photo inside the review folder")
    bgr, raw = read_image(path)
    if hashlib.sha256(raw).hexdigest() != record["sha256"]:
        raise ValueError("Photo has changed since review. Start a new review.")
    return bgr


def verify_samples(project, progress):
    source = Path(project["source"]).resolve()
    rows = [r for r in project["images"] if r["decision"] == "yes" or r["rejected"]]
    for i, row in enumerate(rows):
        progress(i, len(rows))
        path = (source / row["name"]).resolve()
        if path.parent != source or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError(f"{row['name']} has changed. Start a separate review.")


def suggest_pending(project, model, progress):
    rows = []
    found = 0
    for i, row in enumerate(project["images"]):
        progress(i, len(project["images"]))
        if row["decision"] == "pending":
            image = read_record(project, row)
            mask, _, _, _ = model.regions(image, 5)
            region, _ = largest_region(mask)
            if region is not None:
                # A centroid can land in a hole. Use a point far from the edge.
                depth = cv2.distanceTransform(np.pad(region, 1), cv2.DIST_L2, 5)
                _, _, _, (x, y) = cv2.minMaxLoc(depth)
                xy = [(x-1)*5 + 2, (y-1)*5 + 2]
                row = dict(row, xy=xy, rgb=sample(image, xy))
                found += 1
        rows.append(row)
    return dict(project, images=rows), found


def save_review(path, project):
    from .regions import FORMAT
    path = Path(path)
    check_destination(path.parent, project["source"])
    if not path.name.endswith(".review.json") or project["format"] not in ("flake-review-v1", FORMAT):
        raise ValueError("Expected a .review.json file")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as tmp:
        json.dump(project, tmp, indent=2)
    os.replace(tmp.name, path)


def positives(row):
    """Keep the first target in the original review fields for older reviews."""
    if row["decision"] != "yes":
        return []
    return [row, *row.get("additional", [])]


PATCH_RADIUS = 2


def patches_overlap(a, b):
    """Two 5 × 5 training patches must not teach opposing labels on the same pixels."""
    return max(abs(a[0]-b[0]), abs(a[1]-b[1])) <= 2 * PATCH_RADIUS


def point_features(frame, points):
    """Measure the same signed, smoothed RGB differences used by inference."""
    grid = cv2.blur(frame, (5, 5))
    result = {tuple(xy): {} for xy in points}
    for method in REFERENCES:
        bg = substrate(grid, method)
        for (x, y), values in result.items():
            if not (0 <= x < grid.shape[1] and 0 <= y < grid.shape[0]):
                raise ValueError("A marked point is outside the photo.")
            values[method] = (grid[y, x].astype(int) - bg[y, x])[::-1].tolist()
    return result


def measured_points(project, progress=None, cache=None):
    # Cache measurements only, never the choice of estimator or class labels.
    cache = {} if cache is None else cache
    samples = []
    for i, row in enumerate(project["images"]):
        if progress:
            progress(i, len(project["images"]))
        targets = positives(row)
        points = targets + row["rejected"]
        if not points:
            continue
        values = cache.setdefault(row["sha256"], {})
        missing = [p["xy"] for p in points if tuple(p["xy"]) not in values]
        if missing:
            values.update(point_features(read_record(project, row), missing))
        for j, point in enumerate(points):
            samples.append((row, j < len(targets), values[tuple(point["xy"])]))
    return samples


def choose_reference(samples):
    # Prefer nearby substrate. If a broad flake absorbs its own local
    # reference, use one consistent field estimator for the entire model.
    # Prefer a four-level signal. A three-level difference is usable only
    # with a narrower tolerance, so even a one-level fluctuation stays out.
    for threshold in (4, 3):
        for method in REFERENCES:
            if all(max(map(abs, values[method])) >= threshold for _, good, values in samples if good):
                return method
    raise ValueError("No shared substrate estimate separates every marked flake. "
                     "Check faint points or split photos by objective and lighting.")


def fit(project, mode="auto", um_per_pixel=0, min_width_um=0, min_height_um=0,
        min_area_px=1000, max_aspect=10, *, progress=None, cache=None):
    include, exclude = [], []
    hashes = set()
    if mode == "auto":
        samples = measured_points(project, progress, cache)
        mode = choose_reference(samples)
        colours = [(row, good, v[mode], max(map(abs, v[mode]))) for row, good, v in samples]
    elif mode in COLOUR_METHODS:
        colours = []
        for row in project["images"]:
            for good, points in ((False, row["rejected"]), (True, positives(row))):
                for point in points:
                    rgb = point["rgb"]
                    delta = [int(a)-int(b) for a, b in zip(rgb, row["bg"])]
                    colours.append((row, good, list(rgb) if mode == "rgb" else delta, max(map(abs, delta))))
    else:
        raise ValueError("Unknown training method.")
    for row, positive, value, magnitude in colours:
        if positive:
            hashes.add(row["sha256"])
            if mode not in REFERENCES and magnitude < 4:
                raise ValueError(f"{row['name']} has very low contrast. Check the flake and background.")
            tolerance = max(3, min(42, round(.45*magnitude)))
            if mode in REFERENCES:
                tolerance = min(tolerance, magnitude - 2)
            include.append(value + [tolerance])
        else:
            exclude.append(value + [4])
    if not hashes:
        raise ValueError("Confirm at least one target to train a model.")
    extra = dict(min_area_px=min_area_px, max_aspect=max_aspect) if mode == "contour" or mode in REFERENCES else {}
    fmt = "flake-contour-v1" if extra else "flake-color-v1"
    return LocalDetector(dict(format=fmt, target=project["target"], mode=mode, **extra,
                              examples=len(hashes), include=include, exclude=exclude,
                              um_per_pixel=um_per_pixel, min_width_um=min_width_um,
                              min_height_um=min_height_um))


def save_model(directory, project, model):
    check_destination(directory, project["source"])
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = short_name(project["target"].replace("×", "x"))
    name = f"{target}-Colour-{model.data['mode']}-{version_name()}.flake.json"
    path = directory / name
    with path.open('x', encoding="utf-8") as handle:
        json.dump(model.data, handle, indent=2)
    return path


def compare(project, progress=None):
    # This measures localization of selected points only. The remaining field
    # is unlabelled, so extra regions cannot be counted as false positives.
    accepted = [r for r in project["images"] if r["decision"] == "yes"]
    if len({r["sha256"] for r in accepted}) < 2:
        raise ValueError("Confirm flakes in at least two different photos first.")
    results = []
    cache = {}
    for i, row in enumerate(accepted):
        if progress:
            progress(i, len(accepted))
        image = read_record(project, row)
        others = [r for r in project["images"] if r["sha256"] != row["sha256"]]
        result = {"name": row["name"], "sha256": row["sha256"]}
        for mode in COLOUR_METHODS:
            model = fit(dict(project, images=others), mode, cache=cache)
            started = perf_counter()
            mask, _, _, count = model.regions(image, 5)
            region_ms = (perf_counter() - started)*1000
            largest, _ = largest_region(mask)
            points = [(min(y//5, mask.shape[0]-1), min(x//5, mask.shape[1]-1))
                      for x, y in (p["xy"] for p in positives(row))]
            point = points[0]
            first = largest is not None and bool(largest[point])
            result[mode] = dict(reference=model.data["mode"], regions=count, region_ms=region_ms, hit=bool(mask[point]), largest_hit=first,
                                hits=sum(bool(mask[pt]) for pt in points), targets=len(points),
                                coverage=float(mask.mean()))
        results.append(result)
    return results
