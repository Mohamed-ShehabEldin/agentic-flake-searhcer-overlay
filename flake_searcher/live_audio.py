"""Duplex audio for the Codex app-server realtime transport. No recordings on disk."""
import base64
import numpy as np
from PyQt5.QtCore import QObject, QTimer


def convert(pcm, source, target, channels=1):
    """Resample signed 16-bit mono blocks. Negotiate 24/48 kHz when available."""
    if source <= 0 or target <= 0 or channels not in (1, 2) or len(pcm) % (2*channels):
        raise ValueError("Bad audio format")
    if not pcm:
        return b""
    samples = np.frombuffer(pcm, dtype="<i2")
    if channels == 2:
        samples = samples.reshape(-1, 2).mean(axis=1)
    if source != target:
        size = round(len(samples)*target/source)
        samples = np.interp(np.arange(size)*source/target, np.arange(len(samples)), samples)
    return samples.astype("<i2").tobytes()


def device_format(device):
    from PyQt5.QtMultimedia import QAudioFormat
    fmt = QAudioFormat()
    fmt.setCodec("audio/pcm")
    fmt.setSampleSize(16)
    fmt.setSampleType(QAudioFormat.SignedInt)
    fmt.setByteOrder(QAudioFormat.LittleEndian)
    for channels in (1, 2):
        fmt.setChannelCount(channels)
        for rate in (24000, 48000, 44100, 16000):
            fmt.setSampleRate(rate)
            if device.isFormatSupported(fmt):
                return fmt
    raise ValueError("No supported audio format")


class LiveAudio(QObject):
    def __init__(self, runtime):
        super().__init__(runtime)
        self.runtime = runtime
        self.mic = self.speaker = None
        self.queue = bytearray()
        self.partial = b""
        self.tick = QTimer(self)
        self.tick.timeout.connect(self.pump)
        self.seq = 100

    def start(self):
        from PyQt5.QtMultimedia import QAudioDeviceInfo, QAudioInput, QAudioOutput
        mic = QAudioDeviceInfo.defaultInputDevice()
        speaker = QAudioDeviceInfo.defaultOutputDevice()
        self.in_format = device_format(mic)
        self.out_format = device_format(speaker)
        self.speaker = QAudioOutput(speaker, self.out_format, self)
        self.speaker.setBufferSize(8192)
        self.output = self.speaker.start()
        self.mic = QAudioInput(mic, self.in_format, self)
        self.input = self.mic.start()
        if not self.input or not self.output:
            raise RuntimeError("Audio unavailable")
        self.tick.start(40)

    def stop(self):
        self.tick.stop()
        self.partial = b""
        self.queue.clear()
        for device in (self.mic, self.speaker):
            if device:
                device.stop()
                device.deleteLater()
        self.mic = self.speaker = self.input = self.output = None

    def interrupt(self):
        self.queue.clear()
        if self.speaker:
            self.speaker.reset()
            self.output = self.speaker.start()

    def playback(self, data):
        if not self.speaker:
            return
        rate = data["sampleRate"]
        if not 8000 <= rate <= 96000 or len(data["data"]) > 1_000_000:
            raise ValueError()
        samples = convert(base64.b64decode(data["data"], validate=True), rate,
                          self.out_format.sampleRate(), data["numChannels"])
        if self.out_format.channelCount() == 2:
            samples = np.repeat(np.frombuffer(samples, dtype="<i2"), 2).tobytes()
        self.queue.extend(samples)
        if len(self.queue) > self.out_format.bytesForDuration(30_000_000):
            raise ValueError("Playback stalled")

    def pump(self):
        try:
            self.transfer()
        except (RuntimeError, ValueError, TypeError, OSError, AttributeError):
            self.runtime.fail("Audio device disconnected or returned an invalid format.")

    def transfer(self):
        from PyQt5.QtMultimedia import QAudio
        runtime = self.runtime
        if not runtime.realtime or not self.mic:
            self.stop()
            return
        if (self.mic.state() == QAudio.StoppedState or self.speaker.state() == QAudio.StoppedState
                or not self.output or not runtime.proc or runtime.proc.bytesToWrite() > 240000):
            runtime.fail("Audio stopped. Check microphone permission and the connection.")
            return
        raw = self.partial + bytes(self.input.readAll())
        frame = 2 * self.in_format.channelCount()
        count = len(raw) // frame * frame
        raw, self.partial = raw[:count], raw[count:]
        if raw:
            self.seq += 1
            chunk = convert(raw, self.in_format.sampleRate(), 24000, self.in_format.channelCount())
            runtime.rpc(self.seq, "thread/realtime/appendAudio", threadId=runtime.thread,
                        audio=dict(data=base64.b64encode(chunk).decode(), numChannels=1, sampleRate=24000))
        if self.queue:
            n = self.output.write(bytes(self.queue[:max(0, self.speaker.bytesFree())]))
            if n < 0:
                runtime.fail("Audio output failed.")
            else:
                del self.queue[:n]
