"""Build the local macOS speech helper once. No recording during installation."""
from pathlib import Path
import os
import plistlib
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1] / ".flake-searcher" / "Flake Voice.app"
BINARY = APP / "Contents/MacOS/FlakeVoice"


def build():
    if sys.platform != "darwin":
        raise RuntimeError("macOS only")
    APP.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=APP.parent) as tmp:
        bundle = Path(tmp) / APP.name
        binary = bundle / BINARY.relative_to(APP)
        binary.parent.mkdir(parents=True)
        info = dict(CFBundleExecutable="FlakeVoice", CFBundleName="Flake Voice",
                    CFBundleIdentifier="org.flakesearcher.agent.voice",
                    CFBundlePackageType="APPL", CFBundleVersion="1", LSUIElement=True,
                    NSMicrophoneUsageDescription="Listen for one phrase for dictation or hands-free chat.",
                    NSSpeechRecognitionUsageDescription="Transcribe microscope questions and commands. Apple may process audio when local recognition is unavailable.")
        (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run(["/usr/bin/xcrun", "clang", "-fobjc-arc", "-O2",
                        "-framework", "Speech", "-framework", "AVFoundation", "-framework", "Cocoa",
                        str(HERE / "listen.m"), "-o", str(binary)], check=True)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(bundle)], check=True)
        subprocess.run([str(binary), "--check"], check=True)
        if APP.exists():
            os.replace(APP, Path(tmp) / "previous.app")
        os.replace(bundle, APP)


if __name__ == "__main__":
    build()
