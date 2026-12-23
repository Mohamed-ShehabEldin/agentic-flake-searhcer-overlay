"""Shared, version-independent example library. Never replace an operator's files."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.request
from zipfile import ZipFile

from .library import library_root
from .paths import PROJECT_ROOT

BASE = "https://github.com/Mohamed-ShehabEldin/agentic-flake-searhcer-overlay/releases/download"
MANIFEST = PROJECT_ROOT / "flakes/manifest.json"


def photo_root():
    return library_root() / "flakes"


def _verify(stream, item, output=None, progress=None):
    digest = hashlib.sha256()
    size = 0
    while block := stream.read(1024 * 1024):
        size += len(block)
        if size > item["size"]:
            break
        digest.update(block)
        if output is not None:
            output.write(block)
        if progress:
            progress(size)
    if size != item["size"] or digest.hexdigest() != item["sha256"]:
        raise ValueError("Checksum mismatch for " + (item.get("path") or item["name"]))


def _destination(root, name):
    if not re.fullmatch(r"(bn|gr)/(good_for_gate|monolayer|thin)/(5|100)x/[0-9]+\.jpg", name):
        raise ValueError("Unexpected example filename.")
    path = root / name
    if path.is_symlink() or path.resolve() != path:
        raise ValueError(f"Cannot install through a link at {path}.")
    return path


def _missing(root, pack):
    pending = []
    for item in pack["files"]:
        path = _destination(root, item["path"])
        if not path.exists():
            pending.append(item)
            continue
        try:
            with path.open("rb") as src:
                _verify(src, item)
        except ValueError as exc:
            raise ValueError(f"Kept your different file at {path}. Move it elsewhere to install the example.") from exc
    return pending


def _unpack(archive, root, pack, pending):
    with ZipFile(archive) as z:
        if sorted(z.namelist()) != sorted(item["path"] for item in pack["files"]):
            raise ValueError("Unexpected contents in " + pack["name"])
        for item in pending:
            path = _destination(root, item["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as work:
                temp = Path(work) / "photo"
                with z.open(item["path"]) as src, temp.open("xb") as out:
                    _verify(src, item, out)
                # Both operations fail if a file appeared during the download.
                if os.name == "nt":
                    temp.rename(path)
                else:
                    os.link(temp, path)


def install(progress=None, *, only=None, root=None, manifest=MANIFEST, opener=urllib.request.urlopen):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    root = root or photo_root()
    if root.is_symlink() or getattr(root, "is_junction", lambda: False)():
        raise ValueError(f"Cannot install through a link at {root}.")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    packs = [p for p in data["packs"] if only is None or p["name"] == only]
    if not packs:
        raise ValueError("No matching photo pack.")
    total = sum(p["size"] for p in packs)
    done = 0
    for pack in packs:
        if progress:
            progress(done, total + 1)
        missing = _missing(root, pack)
        if missing:
            name = pack["name"]
            print(f"Downloading {name} ({pack['size'] / 1e6:.1f} MB)…", flush=True)
            url = f"{BASE}/{data['tag']}/{name}"
            with tempfile.TemporaryFile(dir=root) as archive:
                with opener(url, timeout=60) as src:
                    _verify(src, pack, archive, lambda n: progress(done + n, total + 1) if progress else None)
                archive.seek(0)
                _unpack(archive, root, pack, missing)
        done += pack["size"]
    return root


if __name__ == "__main__":
    print("Verified example photos in", install())
