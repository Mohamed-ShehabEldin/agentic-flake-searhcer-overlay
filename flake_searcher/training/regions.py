"""Full-resolution neural labels. One class per source pixel, including exclusions."""
import base64
import zlib

import cv2
import numpy as np

from .review import PATCH_RADIUS, positives

FORMAT = "flake-regions-v2"
EMPTY, GOOD, NEGATIVE, EXCLUDED = range(4)


def encode(mask):
    return base64.b64encode(zlib.compress(mask.tobytes(), level=3)).decode("ascii")


def decode(data, shape):
    size = int(shape[0]) * int(shape[1])
    stream = zlib.decompressobj()
    try:
        raw = stream.decompress(base64.b64decode(data, validate=True), size + 1)
    except (TypeError, ValueError, zlib.error) as exc:
        raise ValueError("Cannot read the saved regions.") from exc
    if not stream.eof or stream.unused_data or len(raw) != size:
        raise ValueError("Saved regions do not match the photo.")
    mask = np.frombuffer(raw, dtype=np.uint8).reshape(shape)
    if mask.max() > EXCLUDED:
        raise ValueError("Unknown region label.")
    return mask.copy()


def labels_for(row, frame):
    shape = frame.shape[:2]
    if "regions" in row:
        if row.get("region_shape") != list(shape):
            raise ValueError("Region size differs from the original photo.")
        mask = decode(row["regions"], shape)
        for x, y, label in row.get("pins", []):
            if (any(type(n) is not int for n in (x, y, label)) or
                    not (0 <= x < shape[1] and 0 <= y < shape[0]) or
                    label not in (GOOD, NEGATIVE, EXCLUDED) or mask[y, x] != label):
                raise ValueError("Saved single pixels do not match the labelled photo.")
        return mask
    # Bring old points into the editor at their original sampling footprint.
    mask = np.zeros(shape, np.uint8)
    for label, points in ((NEGATIVE, row["rejected"]), (GOOD, positives(row))):
        for point in points:
            x, y = point["xy"]
            if not (0 <= x < shape[1] and 0 <= y < shape[0]):
                raise ValueError("A labelled point lies outside its photo.")
            r = PATCH_RADIUS
            area = np.s_[max(0,y-r):y+r+1, max(0,x-r):x+r+1]
            if label == GOOD:
                patch = mask[area]
                patch[patch == NEGATIVE] = EMPTY
            keep = np.max(np.abs(frame[area].astype(int) - frame[y, x]), axis=2) <= 5
            mask[area][keep] = label
    return mask


def blocked(mask, label):
    if label == NEGATIVE:
        return (mask == GOOD) | (mask == EXCLUDED)
    if label == EXCLUDED:
        return mask == GOOD
    return np.zeros_like(mask, dtype=bool)


def select_region(frame, mask, xy, label, tolerance, point=False):
    """Grow from the seed using its colour rather than drifting along gradients."""
    x, y = xy
    barriers = blocked(mask, label)
    if barriers[y, x]:
        return
    if point:
        r = PATCH_RADIUS
        area = np.s_[max(0,y-r):y+r+1, max(0,x-r):x+r+1]
        keep = np.max(np.abs(frame[area].astype(int)-frame[y, x]), axis=2) <= 5
        mask[area][keep & ~barriers[area]] = label
        return
    work = np.pad(barriers.astype(np.uint8), 1)
    flags = 4 | cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE | (2 << 8)
    delta = (int(tolerance),) * 3
    cv2.floodFill(frame, work, (x, y), 0, delta, delta, flags)
    mask[work[1:-1, 1:-1] == 2] = label


def paint(mask, start, end, radius, label):
    x0, y0 = [max(0, min(a,b)-radius-1) for a,b in zip(start, end)]
    x1, y1 = [max(a,b)+radius+2 for a,b in zip(start, end)]
    patch = mask[y0:y1, x0:x1]
    stroke = np.zeros_like(patch)
    a = (start[0]-x0, start[1]-y0)
    b = (end[0]-x0, end[1]-y0)
    cv2.line(stroke, a, b, 1, max(1, 2*radius))
    patch[(stroke != 0) & ~blocked(patch, label)] = label


def lasso(mask, vertices, label):
    """Close a hand-drawn outline at full image resolution."""
    polygon = np.asarray(vertices, dtype=np.int32)
    if len(vertices) < 3 or cv2.contourArea(polygon) < 1:
        return
    x, y, w, h = cv2.boundingRect(polygon)
    patch = mask[y:y+h, x:x+w]
    area = np.zeros_like(patch)
    cv2.fillPoly(area, [polygon], 1, offset=(-x, -y))
    patch[(area != 0) & ~blocked(patch, label)] = label


def representatives(frame, mask, label):
    """Interior points for adaptive suggestions only. Training reads the mask."""
    binary = (mask == label).astype(np.uint8)
    if not binary.any():
        return []
    n, ids, boxes, _ = cv2.connectedComponentsWithStats(binary)
    points = []
    for i in sorted(range(1, n), key=lambda k: -int(boxes[k, 4]))[:32]:
        x, y, w, h = map(int, boxes[i, :4])
        part = (ids[y:y+h, x:x+w] == i).astype(np.uint8)
        distance = cv2.distanceTransform(np.pad(part, 1), cv2.DIST_L2, 3)
        _, _, _, (dx, dy) = cv2.minMaxLoc(distance)
        x, y = x+dx-1, y+dy-1
        points.append(dict(xy=[x,y], rgb=frame[y,x,::-1].tolist()))
    return points


def region_record(row, frame, mask, data):
    good = representatives(frame, mask, GOOD)
    negative = representatives(frame, mask, NEGATIVE)
    new = dict(row, regions=data, region_shape=list(mask.shape),
               additional=good[1:], rejected=negative,
               decision="yes" if good else "no" if negative else "pending")
    if good:
        new.update(good[0])
    return new
