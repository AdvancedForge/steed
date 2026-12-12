"""A stand-in dictation worker and recorder; no microphone or model."""

import repo
from PyQt6.QtCore import QObject, pyqtSignal

FAKE_WORKER = repo.FIXTURES / "fake_dictation_worker.py"


def spoken(text, seconds=1.0):
    """Fake audio: the words, padded with silence (16 kHz, 16-bit, mono)."""
    data = text.encode()
    return data + b"\0" * max(0, int(32000 * seconds) - len(data))


class FakeRecorder(QObject):
    level = pyqtSignal(float)
    failed = pyqtSignal(str)
    audio = b""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.source = None
        self.rate, self.format, self.channels = 16000, "int16", 1

    def start(self):
        self.source = object()
        self.level.emit(0.5)
        return True

    def bytes_per_second(self):
        return 32000

    def snapshot(self):
        return FakeRecorder.audio

    def stop(self):
        self.source = None
        return FakeRecorder.audio
