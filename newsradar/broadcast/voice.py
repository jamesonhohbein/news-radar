"""Kokoro-82M text to speech on CPU (specs/001). The pipeline is loaded once
per build; CUDA is hidden so it never competes with ollama for the GPU."""
from __future__ import annotations

import os

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")

from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

RATE = 24000
VOICE = os.environ.get("NEWSRADAR_BROADCAST_VOICE", "af_heart")


class Voice:
    def __init__(self, voice: str = VOICE):
        from kokoro import KPipeline
        self.voice = voice
        self.pipe = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M", device="cpu")

    def say(self, text: str, path: Path, speed: float = 1.0) -> float:
        """Write a 24 kHz mono wav; returns its duration in seconds."""
        chunks = [np.asarray(audio) for _, _, audio in self.pipe(text, voice=self.voice, speed=speed)
                  if audio is not None]
        gap = np.zeros(int(RATE * 0.25), dtype=np.float32)
        parts = []
        for c in chunks:
            parts += [c.astype(np.float32), gap]
        audio = np.concatenate(parts) if parts else np.zeros(RATE, dtype=np.float32)
        sf.write(str(path), audio, RATE)
        return len(audio) / RATE


def duration(path: Path) -> float:
    info = sf.info(str(path))
    return info.frames / info.samplerate
