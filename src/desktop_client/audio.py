import queue
import sys
from collections.abc import Callable

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16_000


def record_until_silence(
    silence_seconds: float,
    threshold: float,
    max_seconds: float,
    on_started: Callable[[], None] | None = None,
) -> np.ndarray:
    """Record mono 16 kHz audio, ending after speech followed by silence."""
    chunks: queue.Queue[np.ndarray] = queue.Queue()
    block_seconds = 0.1
    block_size = int(SAMPLE_RATE * block_seconds)

    def callback(indata: np.ndarray, frames: int, time: object, status: sd.CallbackFlags) -> None:
        del frames, time
        if status:
            print(status, file=sys.stderr)
        chunks.put(indata[:, 0].copy())

    audio: list[np.ndarray] = []
    speech_started = False
    silent_blocks = 0
    required_silent = max(1, int(silence_seconds / block_seconds))
    maximum_blocks = max(1, int(max_seconds / block_seconds))
    pre_roll_blocks = 5

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=block_size,
        callback=callback,
    ):
        for _ in range(maximum_blocks):
            chunk = chunks.get(timeout=2)
            audio.append(chunk)
            level = float(np.sqrt(np.mean(np.square(chunk))))
            if level >= threshold:
                if not speech_started and on_started:
                    on_started()
                speech_started = True
                silent_blocks = 0
            elif speech_started:
                silent_blocks += 1
                if silent_blocks >= required_silent:
                    break
            if not speech_started and len(audio) > pre_roll_blocks:
                audio.pop(0)
    return np.concatenate(audio) if audio else np.zeros(0, dtype=np.float32)
