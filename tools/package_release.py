"""Build both GitHub assets from committed files only, without personal data."""

from pathlib import Path
import re
import subprocess
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
APP = ("README.md", "AGENTS.md", "tools/compare_methods.py", "LICENSE", "assets", "docs", "deploy", "deploy_flake_searcher.py", "environment.yml",
       "requirements", "main.py", "pyproject.toml", "flake_searcher", "models", "firmware",
       "flakes/manifest.json", "flakes/README.md")


def build():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    commit = git("rev-parse", "HEAD").decode().strip()
    version = re.search(r'__version__ = "(\d+\.\d+\.\d+)"',
                        git("show", f"{commit}:flake_searcher/__init__.py").decode())[1]
    if f'version = "{version}"' not in git("show", f"{commit}:pyproject.toml").decode():
        raise ValueError("The application and package versions disagree.")
    dest = ROOT / "dist" / f"v{version}"
    dest.mkdir(parents=True, exist_ok=True)
    app = dest / f"Agentic-Flake-Searcher-v{version}.zip"
    launcher = dest / "Agentic-Flake-Searcher-Deploy.zip"
    git("archive", "--format=zip", "-o", str(app), commit, *APP)
    git("archive", "--format=zip", "--prefix=Agentic-Flake-Searcher-Deploy/",
        "-o", str(launcher), f"{commit}:deploy")
    # A tree archive has no commit comment. Record its source commit explicitly.
    with ZipFile(launcher, "a") as z:
        z.comment = commit.encode()
    for artifact in (app, launcher):
        with ZipFile(artifact) as z:
            if z.testzip() or z.comment != commit.encode():
                raise ValueError("Invalid archive or Git commit stamp.")
            for path in z.namelist():
                if path.lower().endswith((".review.json", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".pt")):
                    raise ValueError(f"Unexpected release file {path}")
        print(artifact)


if __name__ == "__main__":
    build()
