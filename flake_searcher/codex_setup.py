"""Install the official Codex runtime for Agentic without a terminal or Node.js."""
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from urllib.parse import urlsplit

# Tested standalone packages from https://github.com/openai/codex/releases/tag/rust-v0.179.0.
# Pin both version and the release asset digest. Updating Agentic can update this pin.
VERSION = "0.179.0"
PACKAGES = {
    ("Windows", "amd64"): ("x86_64-pc-windows-msvc", 207424517,
                          "8de841b1c6a3615a95f573ea20825d8b1f7f3c545a8dc6ebc5c1e0fcb0c1cf16"),
    ("Darwin", "arm64"): ("aarch64-apple-darwin", 175895402,
                         "f5ddaf7d46079c0129c96a7f338aaa45720dc01ff0c27354c211e7beeecc9333"),
}
HOSTS = {"github.com", "release-assets.githubusercontent.com",
         "objects.githubusercontent.com", "github-releases.githubusercontent.com"}


def runtime_root():
    return Path.home() / "Agentic Flake Searcher" / "tools" / "codex"


def package_spec():
    machine = platform.machine().lower()
    if platform.system() == "Windows" and machine == "x86_64":
        machine = "amd64"
    return PACKAGES.get((platform.system(), machine))


def runtime_directory():
    spec = package_spec()
    return runtime_root() / (VERSION + "-" + spec[0]) if spec else None


def managed_program():
    folder = runtime_directory()
    if folder is not None:
        exe = folder / "bin" / ("codex.exe" if os.name == "nt" else "codex")
        stamp = folder / ".agentic-verified"
        try:
            if exe.is_file() and stamp.read_text(encoding="ascii").strip() == package_spec()[2]:
                return str(exe)
        except (OSError, UnicodeError):
            pass
    return None


def check_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in HOSTS:
        raise ValueError("Unexpected Codex download address.")


class DownloadRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, path, size, expected_digest):
    check_url(url)
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "Agentic-Flake-Searcher"})
    opener = urllib.request.build_opener(DownloadRedirect())
    count = 0
    with opener.open(request, timeout=60) as source, path.open("wb") as output:
        while block := source.read(1024 * 1024):
            count += len(block)
            if count > size:
                raise ValueError("Codex download exceeded its expected size.")
            digest.update(block)
            output.write(block)
    if count != size or digest.hexdigest() != expected_digest:
        raise ValueError("Codex package did not match the expected checksum.")


def install(scratch):
    if managed_program():
        return managed_program()
    spec = package_spec()
    if not spec:
        raise ValueError("Automatic sign-in setup supports Windows x64 and Apple Silicon.")
    target, size, digest = spec
    destination = runtime_directory()
    archive = scratch / "package.tar.gz"
    staged = scratch / "runtime"
    url = f"https://github.com/openai/codex/releases/download/rust-v{VERSION}/codex-package-{target}.tar.gz"
    download(url, archive, size, digest)
    staged.mkdir()
    with tarfile.open(archive, "r:gz") as package:
        package.extractall(staged, filter="data")
    suffix = ".exe" if os.name == "nt" else ""
    executable = staged / "bin" / ("codex" + suffix)
    required = [executable, staged / "codex-package.json",
                staged / "bin" / ("codex-code-mode-host" + suffix),
                staged / "codex-path" / ("rg" + suffix)]
    if os.name == "nt":
        required += [staged / "codex-resources" / tool for tool in
                     ("codex-command-runner.exe", "codex-windows-sandbox-setup.exe")]
    if not all(p.is_file() for p in required):
        raise ValueError("The official Codex archive was incomplete.")
    verified = subprocess.run([str(executable), "--version"], check=True, capture_output=True,
                              text=True, timeout=30, cwd=staged)
    if verified.stdout.strip() != f"codex-cli {VERSION}":
        raise ValueError("The installed Codex version did not match the selected package.")
    (staged / ".agentic-verified").write_text(digest + "\n", encoding="ascii")
    try:
        staged.rename(destination)
    except OSError:
        # An overlapping installation may have finished while this one downloaded.
        if not managed_program():
            raise
    return managed_program()


def main():
    try:
        root = runtime_root()
        root.mkdir(parents=True, exist_ok=True)
        if len(sys.argv) == 2:
            scratch = Path(sys.argv[1]).resolve()
            if scratch.parent != root.resolve() or not scratch.is_dir():
                raise ValueError("Invalid Codex setup folder.")
            if not install(scratch):
                raise ValueError("Codex installation is incomplete.")
        else:
            with tempfile.TemporaryDirectory(prefix="setup-", dir=root) as temp:
                if not install(Path(temp)):
                    raise ValueError("Codex installation is incomplete.")
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        print(f"ChatGPT setup failed: {exc}", file=sys.stderr, flush=True)
        return 1
    print("ChatGPT setup complete.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
