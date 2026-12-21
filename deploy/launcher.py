"""Small standalone launcher. Only the Python standard library is needed."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import sys
import tempfile
import urllib.request
from urllib.parse import urlparse
from zipfile import BadZipFile, ZipFile

REPO = "Mohamed-ShehabEldin/agentic-flake-searhcer-overlay"
API = f"https://api.github.com/repos/{REPO}"
ROOT = Path.home() / "Agentic Flake Searcher" / "app"
TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
MAX_SIZE = 64 * 1024 * 1024
HOSTS = {"github.com", "api.github.com", "release-assets.githubusercontent.com",
         "objects.githubusercontent.com", "github-releases.githubusercontent.com"}


def check_url(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc not in HOSTS:
        raise ValueError("Unexpected download address. Check your GitHub connection.")


class GitHubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    check_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": "Agentic-Flake-Searcher-Deploy"})
    with urllib.request.build_opener(GitHubRedirect()).open(request, timeout=60) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("GitHub response exceeded the download limit.")
    return data


def api(path):
    return json.loads(fetch(API + path, 4 * 1024 * 1024))


def checked_tag(value):
    if not isinstance(value, str) or not TAG.fullmatch(value):
        raise ValueError("Expected a release version such as v0.4.1.")
    return value


def package(release):
    tag = checked_tag(release["tag_name"])
    if release["draft"] or release["prerelease"]:
        raise ValueError("Choose a published stable release.")
    name = f"Agentic-Flake-Searcher-{tag}.zip"
    # Keep the first Agentic release selectable using its historical asset name.
    names = {name, "Flake-Searcher-v0.4.0.zip"} if tag == "v0.4.0" else {name}
    for item in release["assets"]:
        if item["name"] in names and item["state"] == "uploaded":
            if not re.fullmatch("sha256:[0-9a-f]{64}", item.get("digest") or ""):
                raise ValueError(f"GitHub has no usable checksum for {item['name']}.")
            if not 0 < item["size"] <= MAX_SIZE:
                raise ValueError("Invalid release package size.")
            return item
    raise ValueError(f"{tag} has no launcher package. Choose an available Agentic release.")


def reserved(name):
    if hasattr(os.path, "isreserved"):
        return os.path.isreserved(name)
    return PureWindowsPath(name).is_reserved()


def extract(data, item, commit, folder):
    if len(data) != item["size"] or "sha256:" + hashlib.sha256(data).hexdigest() != item["digest"]:
        raise ValueError("Package checksum or size mismatch. No setup was run.")
    with ZipFile(io.BytesIO(data)) as archive:
        if not re.fullmatch("[a-f0-9]{40}", commit) or archive.comment != commit.encode():
            raise ValueError("The downloaded package does not match the selected Git tag.")
        if sum(entry.file_size for entry in archive.infolist()) > MAX_SIZE:
            raise ValueError("Unpacked release is too large.")
        seen = set()
        for entry in archive.infolist():
            # On Windows zipfile converts backslashes to slashes on read.
            # Check the stored name before accepting its normalized version.
            if entry.orig_filename != entry.filename:
                raise ValueError("Unexpected filename normalization in the release archive.")
            name = entry.filename.rstrip("/")
            parts = name.split("/")
            if (any(p in ("", ".", "..") or p.endswith((" ", ".")) or
                    reserved(p) for p in parts)
                    or re.search(r'[\\:<>"|?*\x00-\x1f]', name)
                    or stat.S_ISLNK(entry.external_attr >> 16) or name.casefold() in seen):
                raise ValueError(f"Unsafe archive entry: {name}")
            seen.add(name.casefold())
        for required in ("deploy_flake_searcher.py", "environment.yml", "flake_searcher/__init__.py",
                         "requirements/runtime.lock.txt", "requirements/full.lock.txt"):
            if required not in archive.namelist():
                raise ValueError(f"Incomplete package, missing {required}.")
        archive.extractall(folder)


def download(release):
    tag = checked_tag(release["tag_name"])
    item = package(release)
    commit = api("/commits/" + tag)["sha"]
    print(f"Downloading {tag} from GitHub and verifying the package...", flush=True)
    url = f"https://github.com/{REPO}/releases/download/{tag}/{item['name']}"
    data = fetch(url, item["size"])
    ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        folder = Path(temp) / "app"
        extract(data, item, commit, folder)
        folder.rename(ROOT / tag)


def choose_version():
    versions = {p.name for p in ROOT.glob("v*") if TAG.fullmatch(p.name) and p.is_dir()}
    installed = versions.copy()
    try:
        for release in api("/releases?per_page=100"):
            try:
                package(release)
            except ValueError:
                continue
            versions.add(release["tag_name"])
    except OSError:
        if not installed:
            raise
        print("GitHub unavailable. Showing downloaded versions.")
    choices = sorted(versions, key=lambda t: tuple(map(int, t[1:].split("."))), reverse=True)
    if not choices:
        raise ValueError("No packaged releases found.")
    for i, tag in enumerate(choices, 1):
        print(f"{i}. {tag}" + (" (downloaded)" if tag in installed else ""))
    choice = int(input("Choose a version number [1]: ").strip() or "1")
    if not 1 <= choice <= len(choices):
        raise ValueError("Invalid version number.")
    return choices[choice-1]


def check_installed():
    """Run a local diagnostic without installing, switching or downloading."""
    current = ROOT / "current.txt"
    if not current.is_file():
        raise ValueError("Run Start Agentic Flake Searcher once and close the app before checking it.")
    tag = checked_tag(current.read_text().strip())
    folder = ROOT / tag
    state = json.loads((folder / ".flake-searcher/install-state.json").read_text(encoding="utf-8"))
    prefix = Path(state["environment_prefix"])
    if not prefix.is_absolute() or prefix.name != "agentic-flake-searcher-" + tag:
        raise ValueError("The installation record does not match the selected release.")
    script = Path(__file__).with_name("windows_check.py")
    subprocess.run([str(prefix / "python.exe"), "-I", "-X", "utf8", str(script), str(folder)],
                   check=True, cwd=folder)


def run(args):
    current = ROOT / "current.txt"
    release = None
    if args.choose:
        tag = choose_version()
    elif args.version:
        tag = checked_tag(args.version)
    elif not args.latest and current.is_file():
        tag = checked_tag(current.read_text().strip())
    else:
        print("Checking the latest stable release on GitHub...", flush=True)
        release = api("/releases/latest")
        tag = checked_tag(release["tag_name"])
    folder = ROOT / tag
    print(f"Agentic Flake Searcher {tag}  |  Conda environment agentic-flake-searcher-{tag}\n{folder}", flush=True)
    if not folder.exists():
        release = release or api("/releases/tags/" + tag)
        if release["tag_name"] != tag:
            raise ValueError("GitHub returned a different version.")
        package(release)
        if not args.preview:
            download(release)
    if args.preview:
        return
    installer = folder / "deploy_flake_searcher.py"
    if not installer.is_file():
        raise ValueError(f"Incomplete installation at {folder}. Move it aside and try again.")
    command = [sys.executable, "-u", str(installer), "--release", tag]
    state_file = folder / ".flake-searcher/install-state.json"
    state = json.loads(state_file.read_text()) if state_file.is_file() else {}
    profile = "full" if args.full or state.get("profile") == "full" else "runtime"
    prefix = Path(state.get("environment_prefix", ""))
    python = prefix / ("python.exe" if os.name == "nt" else "bin/python")
    if (args.repair or state.get("environment") != "agentic-flake-searcher-" + tag
            or state.get("profile") != profile or not python.is_file()):
        print(f"Setting up {profile}. The first installation can take several minutes.", flush=True)
        subprocess.run(command + ["--setup", profile], cwd=folder, check=True)
    if not args.install_only:
        print("Starting Agentic Flake Searcher...", flush=True)
        subprocess.run(command + ["--launch"], cwd=folder, check=True)
    if not current.exists() or current.read_text().strip() != tag:
        with tempfile.NamedTemporaryFile(mode="w", dir=ROOT, delete=False) as tmp:
            tmp.write(tag + "\n")
        os.replace(tmp.name, current)


def source_start(folder, check=False):
    """Use only the extracted preview. Never fetch or activate a stable release."""
    installer = folder / "deploy_flake_searcher.py"
    if not installer.is_file():
        raise ValueError("Extract the entire Agentic preview ZIP first.")
    command = [sys.executable, "-u", str(installer)]
    state = folder / ".flake-searcher/install-state.json"
    config = json.loads(state.read_text()) if state.exists() else {}
    prefix = Path(config.get("environment_prefix", ""))
    interpreter = prefix / ("python.exe" if os.name == "nt" else "bin/python")
    ready = (config.get("environment") == "agentic-flake-searcher"
             and prefix.is_absolute() and prefix.name == "agentic-flake-searcher"
             and interpreter.is_file())
    if check:
        if not ready:
            raise ValueError("Start the Agentic preview first.")
        subprocess.run([str(interpreter), "-I", str(folder / "deploy/windows_check.py"),
                        str(folder)], cwd=folder, check=True)
        return
    if not ready:
        subprocess.run(command + ["--setup", "runtime"], cwd=folder, check=True)
    subprocess.run(command + ["--launch"], cwd=folder, check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="store_true", help="run this extracted preview")
    versions = parser.add_mutually_exclusive_group()
    versions.add_argument("--version", help="install or reopen an exact tag, e.g. v0.4.1")
    versions.add_argument("--latest", action="store_true", help="switch to the latest stable release")
    versions.add_argument("--check", action="store_true", help="check the installed Windows release offline")
    versions.add_argument("--choose", action="store_true", help="select from available versions")
    parser.add_argument("--preview", action="store_true", help="show selection without installing")
    parser.add_argument("--install-only", action="store_true", help="install without opening the app")
    parser.add_argument("--full", action="store_true", help="include SAM2 and neural training")
    parser.add_argument("--repair", action="store_true", help="repeat environment setup")
    args = parser.parse_args(argv)
    try:
        if sys.version_info < (3, 10):
            raise ValueError("Run this file using Miniconda with Python 3.10 or later.")
        if args.source:
            source_start(Path(__file__).resolve().parents[1], args.check)
        elif args.check:
            check_installed()
        else:
            run(args)
    except (OSError, ValueError, KeyError, BadZipFile, subprocess.CalledProcessError) as error:
        print(f"Could not start Agentic Flake Searcher. {error}", file=sys.stderr)
        print("Check your connection and Conda installation, then run the launcher again.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
