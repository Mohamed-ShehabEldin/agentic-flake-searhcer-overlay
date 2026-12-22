"""Optional offline English speech worker. No provider secrets, recordings or transcript files."""
from hashlib import sha256
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen

ROOT = Path.home() / "Agentic Flake Searcher" / "tools" / "speech" / (
    f"en-1-{platform.machine()}-{sys.version_info.major}{sys.version_info.minor}")
PACKS = (
    ("asr-models", "sherpa-onnx-whisper-base.en", 208576005,
     "475bc7052ce299c007f6d5d5407ba8601f819a2867f6eecee510ed17df581542"),
    ("tts-models", "kokoro-en-v0_19", 319625534,
     "912804855a04745fa77a30be545b3f9a5d15c4d66db00b88cbcd4921df605ac7"),
)


def extract(path, dest, size, digest):
    with path.open("rb") as src:
        h = sha256()
        for chunk in iter(lambda: src.read(1024*1024), b""):
            h.update(chunk)
        if src.tell() != size or h.hexdigest() != digest:
            raise ValueError("Speech download did not match the expected file")
    with tarfile.open(path, "r|bz2") as archive:
        for entry in archive:
            if not entry.isfile() and not entry.isdir():
                raise ValueError("Unexpected link in model archive")
            archive.extract(entry, dest, filter="data")


def install():
    if ready():
        return
    ROOT.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=ROOT.parent) as work:
        dest = Path(work) / "bundle"
        dest.mkdir()
        print("Installing the local speech engine…", flush=True)
        subprocess.run([sys.executable, "-I", "-m", "pip", "--isolated", "install", "--only-binary=:all:",
                        "--disable-pip-version-check", "--target", str(dest/"lib"),
                        "sherpa-onnx==1.12.31", "sounddevice==0.5.6", "cffi==2.1.1", "pycparser==3.12"],
                       check=True, stdout=subprocess.DEVNULL, timeout=300)
        for tag, name, size, digest in PACKS:
            file = Path(work) / (name+".tar.bz2")
            url = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/{tag}/{file.name}"
            with urlopen(url, timeout=60) as response, file.open("wb") as out:
                progress = -1
                while chunk := response.read(1024*1024):
                    out.write(chunk)
                    if out.tell() > size:
                        raise ValueError("Oversized file")
                    percent = 10*out.tell()//size
                    if progress != percent:
                        progress = percent
                        print(f"Downloading {name} · {10*percent}%", flush=True)
            print("Verifying and unpacking…", flush=True)
            extract(file, dest, size, digest)
        # A separate process releases DLL locks before renaming on Windows.
        subprocess.run([sys.executable, "-I", __file__, "check", str(dest)], timeout=75, check=True)
        (dest/"ready").touch()
        dest.rename(ROOT)


def ready():
    return (ROOT/"ready").is_file()


def voice_model():
    import sherpa_onnx as so
    base = ROOT / PACKS[1][1]
    config = so.OfflineTtsKokoroModelConfig(
        model=str(base/"model.onnx"), voices=str(base/"voices.bin"),
        tokens=str(base/"tokens.txt"), data_dir=str(base/"espeak-ng-data"))
    return so.OfflineTts(so.OfflineTtsConfig(
        model=so.OfflineTtsModelConfig(kokoro=config, num_threads=2), max_num_sentences=1))


def synthesize(text, speaker):
    return voice_model().generate(text, sid=speaker, speed=1.0)


def play(text, speaker, output):
    """Start output when the first sentence arrives and prepare the rest concurrently."""
    from concurrent.futures import ThreadPoolExecutor
    model = voice_model()
    with output(samplerate=model.sample_rate, dtype="float32", channels=1) as stream:
        with ThreadPoolExecutor(max_workers=1) as player:
            writes = []
            def sentence(samples, progress):
                writes.append(player.submit(stream.write, samples.copy()))
                return 1
            audio = model.generate(text, sid=speaker, callback=sentence)
            if not writes:
                if not len(audio.samples):
                    raise ValueError("No speech produced")
                stream.write(audio.samples)
            for future in writes:
                future.result()


def transcribe(samples, rate):
    import sherpa_onnx as so
    base = ROOT / PACKS[0][1]
    model = so.OfflineRecognizer.from_whisper(
        encoder=str(base/"base.en-encoder.int8.onnx"), decoder=str(base/"base.en-decoder.int8.onnx"),
        tokens=str(base/"base.en-tokens.txt"), num_threads=2)
    stream = model.create_stream()
    stream.accept_waveform(rate, samples)
    model.decode_stream(stream)
    return stream.result.text.strip()


def record():
    import sounddevice as sd
    import numpy as np
    from collections import deque
    rate = int(sd.query_devices(kind="input")["default_samplerate"])
    leading = deque(maxlen=6)
    frames = []
    silence = 0
    with sd.InputStream(samplerate=rate, channels=1, dtype="float32") as mic:
        print("ready", file=sys.stderr, flush=True)
        for index in range(460):
            data, overflow = mic.read(rate//20)
            if overflow:
                raise RuntimeError("Audio overrun")
            chunk = data[:, 0].copy()
            level = float(np.sqrt(np.mean(chunk*chunk)))
            if not frames:
                leading.append(chunk)
                if level > .012:
                    frames.extend(leading)
                elif index > 160:
                    return ""
            else:
                frames.append(chunk)
                silence = silence+1 if level < .008 else 0
                if silence >= 16:
                    break
    return transcribe(np.concatenate(frames), rate) if frames else ""


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "install":
        install()
    elif mode == "check":
        ROOT = Path(sys.argv[2])
        sys.path.insert(0, str(ROOT/"lib"))
        import sounddevice
        audio = synthesize("Test the motor.", 0)
        if not audio.sample_rate or not transcribe(audio.samples, audio.sample_rate):
            raise ValueError("Speech test failed")
    elif ready():
        sys.path.insert(0, str(ROOT/"lib"))
        if mode == "listen":
            sys.stdout.buffer.write(record().encode("utf-8"))
        elif mode == "speak":
            import sounddevice as sd
            play(sys.stdin.buffer.read(5000).decode("utf-8"), int(sys.argv[2]), sd.OutputStream)
        else:
            raise ValueError("Unknown speech mode")
    else:
        raise RuntimeError("Download local speech first")
