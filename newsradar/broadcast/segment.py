"""Card + voice into one story segment (specs/001 NB-7): the card held for
the voice plus 1 s of silence each side. Every segment shares one encoding
(1080p25 H.264, keyframe every 2 s, AAC 48 kHz stereo) so playout can
stream them back to back without re-encoding."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

PAD = 1.0
FPS = 25


def make(card: Path, wav: Path | None, out: Path, seconds: float | None = None) -> Path:
    """With wav None, a silent segment of `seconds` (the stall card)."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(FPS), "-i", str(card)]
    if wav is not None:
        # -t, not -shortest: with a looped still, -shortest overshoots by
        # the encoder's buffered frames (about 2 s, measured).
        total = _wav_seconds(wav) + 2 * PAD
        cmd += ["-i", str(wav), "-af", f"adelay={int(PAD * 1000)}:all=1,apad", "-t", f"{total:.3f}"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", str(seconds or 10)]
    cmd += ["-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-tune", "stillimage", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-g", str(FPS * 2), "-keyint_min", str(FPS * 2), "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    return out


def _wav_seconds(wav: Path) -> float:
    import soundfile as sf
    info = sf.info(str(wav))
    return info.frames / info.samplerate


def duration(path: Path) -> float:
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    return float(json.loads(p.stdout)["format"]["duration"])
