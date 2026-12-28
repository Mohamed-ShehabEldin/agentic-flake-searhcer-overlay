"""One explicitly requested microphone or speech operation. No files or redirects."""
import http.client
import io
import json
import secrets
import sys
import time
import wave

HOSTS = {"openai": "api.openai.com", "deepseek": "api.deepseek.com"}
LIMIT = 16 * 1024 * 1024


VOICES = ("marin", "cedar", "coral", "alloy", "ash", "ballad", "echo", "fable", "nova",
          "onyx", "sage", "shimmer", "verse")


class AudioError(ValueError):
    """Expose a category only. Remote bodies can contain secrets and account details."""


def request(provider, audio=None, text="", model="", voice="coral"):
    if provider not in (*HOSTS, "ollama"):
        raise ValueError()
    deep = provider == "deepseek"
    if audio is not None:
        boundary = secrets.token_hex(18)
        fields = []
        if not deep:
            ident = model if provider == "ollama" else "gpt-4o-mini-transcribe"
            fields.append('Content-Disposition: form-data; name="model"\r\n\r\n' + ident)
        fields.append('Content-Disposition: form-data; name="file"; filename="speech.wav"\r\n'
                      'Content-Type: audio/wav\r\n\r\n')
        prefix = "".join("--" + boundary + "\r\n" + f + ("\r\n" if i < len(fields)-1 else "")
                         for i, f in enumerate(fields))
        body = prefix.encode() + audio + ("\r\n--" + boundary + "--\r\n").encode()
        return ("/v1/tools/asr" if deep else "/v1/audio/transcriptions",
                "multipart/form-data; boundary=" + boundary, body)
    if deep:
        return "/v1/tools/tts", "application/json", json.dumps(dict(text=text, format="wav")).encode()
    body = dict(input=text, response_format="wav")
    if provider == "openai":
        if voice not in VOICES:
            raise ValueError()
        body.update(model="gpt-4o-mini-tts", voice=voice)
    else:
        body["model"] = model
    return "/v1/audio/speech", "application/json", json.dumps(body).encode()


def exchange(config, **data):
    provider = config["provider"]
    path, mime, body = request(provider, **data)
    headers = {"Content-Type": mime}
    if provider == "ollama":
        conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=60)
    else:
        conn = http.client.HTTPSConnection(HOSTS[provider], timeout=45)
        headers["Authorization"] = "Bearer " + config["key"]
    try:
        if provider == "ollama":
            conn.request("GET", "/api/tags")
            response = conn.getresponse()
            models = json.loads(response.read(1000000))["models"]
            if not any(m.get("name") == data["model"] and not m.get("remote_host")
                       and "cloud" not in m["name"].lower() for m in models):
                raise ValueError()
        conn.request("POST", path, body, headers)
        response = conn.getresponse()
        result = response.read(LIMIT+1)
        if response.status != 200:
            limited = response.status == 429 and b"insufficient_quota" in result
            reason = "quota" if limited else {401:"auth",403:"access",402:"billing",404:"model",
                                              429:"limit"}.get(response.status, "service")
            raise AudioError(reason)
        if len(result) > LIMIT:
            raise ValueError()
        return result
    finally:
        conn.close()


def pcm_format(rate):
    from PyQt5.QtMultimedia import QAudioFormat
    fmt = QAudioFormat()
    fmt.setSampleRate(rate)
    fmt.setChannelCount(1)
    fmt.setSampleSize(16)
    fmt.setCodec("audio/pcm")
    fmt.setByteOrder(QAudioFormat.LittleEndian)
    fmt.setSampleType(QAudioFormat.SignedInt)
    return fmt


def record(app):
    from PyQt5.QtMultimedia import QAudioInput, QAudioDeviceInfo
    from collections import deque
    import numpy as np
    device = QAudioDeviceInfo.defaultInputDevice()
    rate = next(r for r in (16000, 48000, 44100) if device.isFormatSupported(pcm_format(r)))
    mic = QAudioInput(device, pcm_format(rate))
    source = mic.start()
    if not source:
        raise RuntimeError()
    print("ready", file=sys.stderr, flush=True)
    frames, lead = [], deque(maxlen=6)
    peak = 0
    quiet = 0
    start = time.monotonic()
    try:
        while time.monotonic()-start < 22:
            app.processEvents()
            if mic.error():
                raise RuntimeError()
            if source.bytesAvailable() < rate//10:
                time.sleep(.01)
                continue
            piece = bytes(source.read(rate//10))
            level = np.sqrt(np.mean(np.frombuffer(piece, "<i2").astype(float)**2)) / 32768
            peak = max(peak, level)
            if frames:
                frames.append(piece)
                quiet = quiet+1 if level < .008 else 0
                if quiet >= 16:
                    break
            else:
                lead.append(piece)
                if level > .012:
                    frames.extend(lead)
                    print("sound", file=sys.stderr, flush=True)
                elif time.monotonic()-start > 8:
                    break
    finally:
        mic.stop()
    if not frames:
        print("noise" if peak > .001 else "quiet", file=sys.stderr, flush=True)
        return None
    stream = io.BytesIO()
    with wave.open(stream, "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", ""))
        f.writeframes(b"".join(frames))
    return stream.getvalue()


def play(app, raw):
    from PyQt5.QtCore import QBuffer, QIODevice
    from PyQt5.QtMultimedia import QAudioOutput, QAudio, QAudioDeviceInfo
    import numpy as np
    with wave.open(io.BytesIO(raw)) as f:
        if f.getnchannels() != 1 or f.getsampwidth() != 2:
            raise ValueError()
        rate = f.getframerate()
        frames = f.readframes(LIMIT//2)
    device = QAudioDeviceInfo.defaultOutputDevice()
    fmt = device.nearestFormat(pcm_format(rate))
    if (fmt.sampleSize() != 16 or fmt.sampleType() != fmt.SignedInt
            or fmt.channelCount() not in (1, 2) or not frames or not 8000 <= rate <= 96000):
        raise ValueError()
    x = np.frombuffer(frames, "<i2")
    if len(x) > rate * 120:
        raise ValueError()
    if rate != fmt.sampleRate():
        x = np.interp(np.arange(0, len(x), rate/fmt.sampleRate()), np.arange(len(x)), x).astype("<i2")
    buf = QBuffer()
    buf.setData(np.repeat(x, fmt.channelCount()).tobytes())
    buf.open(QIODevice.ReadOnly)
    player = QAudioOutput(device, fmt)
    player.start(buf)
    end = time.monotonic()+125
    while player.state() != QAudio.IdleState:
        if player.error() or time.monotonic() > end or player.state() == QAudio.StoppedState:
            raise RuntimeError()
        app.processEvents()
        time.sleep(.02)
    player.stop()


if __name__ == "__main__":
    try:
        from PyQt5.QtCore import QCoreApplication
        app = QCoreApplication([])
        config = json.load(sys.stdin.buffer)
        if config.get("text"):
            play(app, exchange(config, text=config["text"], model=config.get("tts"),
                               voice=config.get("voice", "coral")))
        else:
            audio = record(app)
            if audio:
                print("transcribing", file=sys.stderr, flush=True)
                out = exchange(config, audio=audio, model=config.get("asr"))
                sys.stdout.buffer.write(json.loads(out)["text"].encode("utf8"))
    except AudioError as error:
        sys.exit(dict(auth=11, access=12, billing=13, model=14, limit=15, quota=16).get(str(error), 17))
    except Exception:
        sys.exit(1)
