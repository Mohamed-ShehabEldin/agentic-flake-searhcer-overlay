import hashlib
import io
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from deploy import launcher
import deploy_flake_searcher as setup
from flake_searcher import __version__


TAG = "v" + __version__
COMMIT = "b" * 40


def archive(extra=None):
    data = io.BytesIO()
    with ZipFile(data, "w") as z:
        z.comment = COMMIT.encode()
        for name in ("deploy_flake_searcher.py", "environment.yml", "flake_searcher/__init__.py",
                     "requirements/full.lock.txt", "requirements/runtime.lock.txt"):
            z.writestr(name, "")
        if extra:
            # Bypass the writer's OS-specific slash conversion to test the
            # exact same archive bytes on Windows, macOS and Linux.
            entry = ZipInfo()
            entry.filename = extra
            z.writestr(entry, "")
    return data.getvalue()


def release(data):
    asset = dict(name=f"Agentic-Flake-Searcher-{TAG}.zip", size=len(data), state="uploaded",
                 digest="sha256:" + hashlib.sha256(data).hexdigest())
    return dict(tag_name=TAG, assets=[asset], draft=False, prerelease=False)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "app"
        root = patch.object(launcher, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def test_first_install_then_offline_launch(self):
        data = archive()
        folder = self.root / TAG
        commands = []

        def run(cmd, cwd, check):
            self.assertEqual(cwd, folder)
            self.assertTrue(check)
            commands.append(cmd)
            if "--setup" in cmd:
                prefix = self.root / "envs" / ("agentic-flake-searcher-" + TAG)
                python = setup.environment_python(prefix)
                python.parent.mkdir(parents=True, exist_ok=True)
                python.touch()
                state = dict(environment=prefix.name, environment_prefix=str(prefix), profile=cmd[-1])
                (folder / ".flake-searcher").mkdir(exist_ok=True)
                (folder / ".flake-searcher/install-state.json").write_text(json.dumps(state))

        with patch.object(launcher.subprocess, "run", run):
            with patch.object(launcher, "api", side_effect=[release(data), {"sha": COMMIT}]), \
                    patch.object(launcher, "fetch", return_value=data):
                self.assertEqual(launcher.main([]), 0)
            self.assertEqual(commands[0][-4:], ["--release", TAG, "--setup", "runtime"])
            self.assertEqual(commands[1][-1], "--launch")
            with patch.object(launcher, "fetch", side_effect=AssertionError("offline")):
                self.assertEqual(launcher.main([]), 0)
                self.assertEqual(len(commands), 3)
                self.assertEqual(launcher.main(["--full", "--install-only"]), 0)
                self.assertEqual(commands[-1][-2:], ["--setup", "full"])
                self.assertEqual(launcher.main([]), 0)
                self.assertEqual(len(commands), 5)

    def test_check_runs_installed_python_without_download_or_setup(self):
        folder = self.root / TAG
        state = folder / ".flake-searcher"
        state.mkdir(parents=True)
        (self.root / "current.txt").write_text(TAG)
        prefix = self.root / "envs" / ("agentic-flake-searcher-" + TAG)
        (state / "install-state.json").write_text(json.dumps({"environment_prefix": str(prefix)}))
        with patch.object(launcher, "fetch", side_effect=AssertionError("no network")), \
                patch.object(launcher.subprocess, "run") as run:
            self.assertEqual(launcher.main(["--check"]), 0)
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertEqual(command[0], str(prefix / "python.exe"))
        self.assertEqual(Path(command[-2]).name, "windows_check.py")
        self.assertEqual(command[-1], str(folder))

    def test_invalid_packages_do_not_install(self):
        for name in ("../bad", "/absolute", "C:/other", "file:stream", "aux.txt", "a\\b", "Environment.yml"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                data = archive(name)
                launcher.extract(data, launcher.package(release(data)), COMMIT, self.root)
        data = archive()
        item = launcher.package(release(data))
        for payload, commit in ((data[:-1] + b"x", COMMIT), (data, "a"*40)):
            with self.assertRaises(ValueError):
                launcher.extract(payload, item, commit, self.root)
        self.assertFalse(self.root.exists())

    def test_no_file_changes_on_preview(self):
        with patch.object(launcher, "api", return_value=release(archive())):
            self.assertEqual(launcher.main(["--preview", "--latest"]), 0)
        self.assertFalse(self.root.exists())

    def test_failed_install_keeps_previous_selection(self):
        self.root.mkdir()
        current = self.root / "current.txt"
        current.write_text("v0.2.0")
        folder = self.root / TAG
        folder.mkdir()
        (folder / "deploy_flake_searcher.py").touch()
        with patch.object(launcher.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "setup")):
            self.assertEqual(launcher.main(["--version", TAG]), 1)
        self.assertEqual(current.read_text(), "v0.2.0")

    def test_only_packaged_stable_releases(self):
        valid = release(archive())
        for change in ({"prerelease": True}, {"draft": True}, {"assets": []}, {"tag_name": "../tmp"}):
            with self.assertRaises(ValueError):
                launcher.package({**valid, **change})
        with patch.object(launcher, "api", return_value=[dict(valid, assets=[]), valid]), \
                patch("builtins.input", return_value="1"):
            self.assertEqual(launcher.choose_version(), TAG)
        for url in ("http://github.com/asset", "https://github.com.example.org/a"):
            with self.assertRaises(ValueError):
                launcher.check_url(url)

    def test_first_agentic_release_keeps_its_historical_asset_name(self):
        legacy = release(archive())
        legacy["tag_name"] = "v0.4.0"
        legacy["assets"][0]["name"] = "Flake-Searcher-v0.4.0.zip"
        self.assertEqual(launcher.package(legacy)["name"], "Flake-Searcher-v0.4.0.zip")
        legacy["tag_name"] = "v0.4.1"
        legacy["assets"][0]["name"] = "Flake-Searcher-v0.4.1.zip"
        with self.assertRaises(ValueError):
            launcher.package(legacy)

    def test_setup_scoped_to_release(self):
        with patch.object(setup, "CONDA_ENVIRONMENT", "agentic-flake-searcher"), patch.object(setup, "setup") as install:
            self.assertEqual(setup.main(["--release", "v0.0.0", "--setup", "runtime"]), 1)
            install.assert_not_called()
            self.assertEqual(setup.main(["--release", TAG, "--setup", "runtime"]), 0)
            self.assertIn("agentic-flake-searcher-" + TAG, setup.conda_environment_command(Path("conda"), False))
