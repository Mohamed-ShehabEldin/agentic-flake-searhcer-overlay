"""Per-run file ownership, including scans sharing an existing output folder."""
import os
from pathlib import Path
import cv2

MIXED = "mixed"
ALL = "all"
HITS = "hits"
LABELS = {MIXED: "Full hits + small previews", ALL: "All frames at full quality", HITS: "Only hits at full quality"}


def mode_for(save_all):
    return {True: ALL, False: HITS, None: MIXED}[save_all]


def preference(mode):
    return {ALL: True, HITS: False, MIXED: None}[mode]


def prepare_folder(folder):
    """Return the identity only when this scan created the final directory."""
    path = Path(folder)
    try:
        path.mkdir(parents=True)
    except FileExistsError:
        if not path.is_dir():
            raise
        return None
    return identity(path.lstat())[:2]


def encode(ext, image, options=()):
    ok, data = cv2.imencode(ext, image, list(options))
    if not ok:
        raise OSError(f"Could not encode {ext}")
    return data


def identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


class ScanFiles:
    def __init__(self, folder):
        self.root = Path(folder).absolute()
        self.files = {}
        self.directories = {}
        self.meta = self.previews = self.created_root = None

    def subfolder(self, name):
        # Reserve a fresh directory, never follow a pre-existing link.
        counter = 1
        while True:
            path = self.root / (name if counter == 1 else f"{name}_{counter}")
            try:
                path.mkdir()
            except FileExistsError:
                counter += 1
            else:
                self.directories[path] = identity(path.lstat())[:2]
                return path

    def write(self, path, data):
        owner = None
        stream = open(path, "xb")
        try:
            with stream:
                # Use the same Windows file ID representation before and after close.
                owner = identity(path.lstat() if os.name == "nt" else os.fstat(stream.fileno()))[:2]
                stream.write(data)
        finally:
            # Windows can update the modification time when the handle closes.
            stamp = identity(path.lstat())
            if owner == stamp[:2]:
                self.files[path] = stamp
            else:
                raise OSError("Output was replaced during the scan.")

    def photo(self, bgr, stem, preview=False):
        if preview:
            if not self.previews:
                self.previews = self.subfolder("previews")
            h, w = bgr.shape[:2]
            scale = min(.25, 256 / max(h, w))
            small = cv2.resize(bgr, (max(1, round(w*scale)), max(1, round(h*scale))),
                               interpolation=cv2.INTER_AREA)
            data = encode(".jpg", small, (cv2.IMWRITE_JPEG_QUALITY, 35))
            folder, ext = self.previews, ".jpg"
        else:
            data = encode(".png", bgr)
            folder, ext = self.root, ".png"
        i = 0
        while True:
            path = folder / (stem + (f"_{i}" if i else "") + ext)
            try:
                self.write(path, data)
                return path, data
            except FileExistsError:
                i += 1

    def discard(self, *, maps_only=False):
        """Delete only unchanged files we created. Never recursively remove a directory."""
        failures = 0
        for path, stamp in list(self.files.items()):
            if maps_only and path.parent != self.meta:
                continue
            try:
                if identity(path.lstat()) != stamp:
                    failures += 1
                    continue
                path.unlink()
                del self.files[path]
            except FileNotFoundError:
                continue
            except OSError:
                failures += 1
        for folder, stamp in self.directories.items():
            if maps_only and folder != self.meta:
                continue
            try:
                if identity(folder.lstat())[:2] == stamp:
                    folder.rmdir()
            except OSError:
                pass  # Keep any unrelated content in place.
        if self.created_root and not maps_only:
            try:
                if identity(self.root.lstat())[:2] == self.created_root:
                    self.root.rmdir()
            except OSError:
                pass
        return failures
