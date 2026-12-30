"""Approximate field atlas. These coordinates must never drive the motors."""
from dataclasses import dataclass
import json
import math
import cv2
import numpy as np

from .scan_files import HITS, encode, identity
from .trial import displacement, thumbnail

MAX_PIXELS = 16_000_000
MAX_SIDE = 16_000
PAD = 18


@dataclass
class Tile:
    xyz: tuple
    xy: tuple
    path: object
    mask: bytes
    centres: list
    count: int


def centres(mask):
    if mask is None:
        return []
    _, _, _, points = cv2.connectedComponentsWithStats((mask != 0).astype(np.uint8))
    return ((points[1:] + .5) / mask.shape[::-1]).tolist()


class Atlas:
    def __init__(self, job):
        self.files = job.files
        self.axes = job.axes
        self.route = job.route
        self.chip = getattr(job.route, "original", None) or getattr(getattr(job.route, "line", None), "chip", None)
        self.ref = self.chip.rgb if self.chip else None
        self.pitch = (abs(job.fast_angle), abs(job.slow_angle))
        if job.fast_axis == "y":
            self.pitch = self.pitch[::-1]
        self.tiles = []
        self.samples = [[], []]
        self.pairs = [[], []]
        self.previous = None
        self.colour = job.mode != HITS

    def add(self, rgb, bgr, xyz, path, detection, count, overlap):
        h, w = rgb.shape[:2]
        if not self.tiles:
            self.size = w, h
        x, y = self.axes.logical(*xyz[:2]) if self.axes else xyz[:2]
        if self.chip and self.chip.mirrored:
            x, y = (x, -y) if self.chip.vertical else (-x, y)
        xy = (int(x), int(-y))
        if self.chip:
            mask = self.chip.mask(rgb)
        else:
            small = cv2.resize(rgb, (160, 100), interpolation=cv2.INTER_AREA)
            if self.ref is None:
                # Regular scans have no manual sample. Estimate from the first field.
                bins = (small.astype(np.int32) // 16) @ np.array([256, 16, 1])
                self.ref = tuple(map(int, np.median(small[bins == np.bincount(bins.ravel()).argmax()], axis=0)))
            delta = small.astype(np.int16) - self.ref
            mask = ((np.abs(delta).max(axis=2) <= 40) & (np.ptp(delta, axis=2) <= 40)).astype(np.uint8)
            mask = cv2.medianBlur(mask, 5)
        # Close small breaks and fill enclosed flakes without joining separate chips.
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        outlines = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        mask.fill(0)
        for c in outlines:
            if cv2.contourArea(c) >= 18:
                cv2.drawContours(mask, [c], -1, 1, cv2.FILLED)
        if self.tiles:
            a, b = self.tiles[-1].xy
            diff = xy[0] - a, xy[1] - b
            if bool(diff[0]) != bool(diff[1]):
                axis = int(diff[0] == 0)
                delta = diff[axis]
                if overlap is not None and 0 <= overlap < 1:
                    self.samples[axis].append((1 - overlap) / abs(delta))
                elif self.previous is not None and len(self.pairs[axis]) < 6:
                    self.pairs[axis].append((self.previous, thumbnail(bgr), delta))
        need = any(not self.samples[i] and len(self.pairs[i]) < 6 and self.pitch[i] for i in (0, 1))
        self.previous = thumbnail(bgr) if need else None
        self.tiles.append(Tile(tuple(map(int, xyz)), xy, path, np.packbits(mask).tobytes(), centres(detection), count))

    def scale(self, axis, cancel):
        samples = self.samples[axis]
        if samples:
            return float(np.median(samples)), "measured overlap"
        rates = []
        for before, after, steps in self.pairs[axis]:
            if cancel.is_set():
                break
            shift = displacement(before, after)
            if (shift is not None and .01 < abs(shift[axis]) < 1
                    and abs(shift[1-axis]) < .2 * abs(shift[axis])):
                rates.append(-shift[axis]/steps)
        if rates and np.ptp(rates) < .15 * abs(np.median(rates)):
            return float(np.median(rates)), "matched landmarks"
        overlap = getattr(self.chip, "overlap", None) or getattr(getattr(self.route, "line", None), "overlap", 0)
        return (1 - overlap/100) / max(1, self.pitch[axis]), "nominal pitch"

    def render(self, cancel, partial):
        scales, sources = zip(*(self.scale(i, cancel) for i in (0, 1)))
        if cancel.is_set():
            return
        # Absolute controller coordinates prevent cumulative drift between zigzag rows.
        positions = np.array([t.xy for t in self.tiles], dtype=float) * scales
        positions -= positions.min(axis=0)
        extent = (positions.max(axis=0) + 1) * self.size
        factor = min(1., 1024/max(self.size), MAX_SIDE/max(extent), math.sqrt(MAX_PIXELS/np.prod(extent)))
        width, height = np.ceil(extent*factor).astype(int) + 2*PAD
        tw, th = np.maximum(1, np.floor(np.asarray(self.size)*factor).astype(int))
        substrate = np.zeros((height, width), np.uint8)
        colour = np.full((height, width, 3), 255, np.uint8) if self.colour else None
        locations = np.rint(positions*self.size*factor).astype(int) + PAD
        index, points = [], []
        # Draw full-quality fields last so a preview cannot obscure a hit.
        for i in sorted(range(len(self.tiles)), key=lambda k: bool(self.tiles[k].count)):
            if cancel.is_set():
                return
            tile = self.tiles[i]
            x, y = map(int, locations[i])
            area = np.s_[y:y+th, x:x+tw]
            mask = np.unpackbits(np.frombuffer(tile.mask, np.uint8)).reshape(100, 160)
            mask = cv2.resize(mask, (tw, th), interpolation=cv2.INTER_NEAREST)
            substrate[area] |= mask
            if colour is not None and mask.any() and tile.path:
                if identity(tile.path.lstat()) != self.files.files.get(tile.path):
                    raise OSError("Scan field changed while making maps.")
                data = np.frombuffer(tile.path.read_bytes(), np.uint8)
                image = cv2.imdecode(data, cv2.IMREAD_COLOR)
                if image is None:
                    raise ValueError("Cannot read field")
                cv2.copyTo(cv2.resize(image, (tw, th), interpolation=cv2.INTER_AREA), mask, colour[area])
        for tile, (x, y) in zip(self.tiles, locations.tolist()):
            marks = []
            for i in range(tile.count):
                u, v = tile.centres[i] if i < len(tile.centres) else (.5, .5)
                px, py = x + int(tw*u), y + int(th*v)
                points.append((px, py))
                marks.append(dict(candidate=len(points), pixel=[px, py], field_only=i >= len(tile.centres)))
            index.append(dict(steps=tile.xyz, origin=[x, y], candidates=marks,
                              photo=tile.path.relative_to(self.files.root).as_posix() if tile.path else None))
        if cancel.is_set():
            return
        contours = cv2.findContours(substrate, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        outline = np.full_like(substrate, 255)
        cv2.drawContours(outline, contours, -1, 0, 2, cv2.LINE_AA)
        self.files.meta = folder = self.files.subfolder("meta")
        self.files.write(folder / "outline.png", encode(".png", outline))
        if cancel.is_set():
            return
        marked = cv2.cvtColor(outline, cv2.COLOR_GRAY2BGR)
        del outline
        red = (35, 35, 210)
        for n, pt in enumerate(points, 1):
            if cancel.is_set():
                return
            cv2.circle(marked, pt, 5, (255, 255, 255), 4, cv2.LINE_AA)
            cv2.circle(marked, pt, 5, red, 2, cv2.LINE_AA)
            tx = min(pt[0]+7, width - 12*len(str(n))-2)
            for ink, thickness in [((255, 255, 255), 4), (red, 1)]:
                cv2.putText(marked, str(n), (tx, pt[1]-4), cv2.FONT_HERSHEY_SIMPLEX, .48, ink, thickness, cv2.LINE_AA)
        self.files.write(folder / "candidates.png", encode(".png", marked))
        del marked
        if cancel.is_set():
            return
        if colour is not None:
            cv2.drawContours(colour, contours, -1, (0, 0, 0), 2, cv2.LINE_AA)
            self.files.write(folder / "colour.jpg", encode(".jpg", colour, (cv2.IMWRITE_JPEG_QUALITY, 92)))
        info = dict(approximate=True, partial=partial, reference="sample" if self.chip else "first field estimate",
                    rgb=list(map(int, self.ref)), placement=sources, field_size=[int(tw), int(th)], fields=index)
        self.files.write(folder / "fields.json", json.dumps(info, indent=2).encode("utf-8"))
