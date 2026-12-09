"""Continuous playout (specs/001 NB-9, NB-10). One long-running ffmpeg reads
MPEG-TS on stdin and writes a live HLS playlist; a feeder ffmpeg per story
segment pushes that segment in real time (-re) with its timestamps offset
to follow the previous one, so the stream is one unbroken timeline.

At every story boundary the newest bulletin is re-read: a new bulletin
starts from its first story, otherwise the current one loops. When the
newest bulletin is over STALL_MINUTES old the stall card plays instead.
"""
from __future__ import annotations

import logging
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from . import build, card, segment

log = logging.getLogger("playout")

STALL_MINUTES = 60
STALL_SECONDS = 20


def hls_cmd(hls: Path) -> list[str]:
    return ["ffmpeg", "-loglevel", "warning", "-fflags", "+genpts", "-f", "mpegts", "-i", "pipe:0",
            "-map", "0", "-c", "copy", "-f", "hls", "-hls_time", "4", "-hls_list_size", "15",
            "-hls_flags", "delete_segments+append_list+omit_endlist+program_date_time+independent_segments",
            "-hls_segment_filename", str(hls / "seg%07d.ts"), str(hls / "live.m3u8")]


def feed_cmd(seg: Path, offset: float) -> list[str]:
    return ["ffmpeg", "-loglevel", "error", "-re", "-i", str(seg), "-map", "0", "-c", "copy",
            "-output_ts_offset", f"{offset:.3f}", "-muxdelay", "0", "-muxpreload", "0",
            "-f", "mpegts", "pipe:1"]


GAP = 0.1  # seconds between stories on the timeline


class Playout:
    def __init__(self, base: Path, conn_factory=None, stall_minutes: float = STALL_MINUTES):
        self.base = base
        self.hls = base / "hls"
        self.hls.mkdir(parents=True, exist_ok=True)
        self.work = base / "playout"
        self.work.mkdir(parents=True, exist_ok=True)
        self.conn_factory = conn_factory
        self.stall_minutes = stall_minutes
        self.offset = 0.0
        self.current: Path | None = None
        self.index = 0
        self.sink: subprocess.Popen | None = None

    def _sink(self) -> subprocess.Popen:
        if self.sink is None or self.sink.poll() is not None:
            if self.sink is not None:
                log.warning("hls ffmpeg exited %s, restarting", self.sink.returncode)
            self.sink = subprocess.Popen(hls_cmd(self.hls), stdin=subprocess.PIPE)
            self.offset = 0.0
        return self.sink

    def play(self, seg: Path) -> None:
        dur = segment.duration(seg)
        sink = self._sink()
        rc = subprocess.run(feed_cmd(seg, self.offset), stdout=sink.stdin).returncode
        if rc != 0:
            log.warning("feed of %s exited %s", seg, rc)
            time.sleep(1)
        # A story's audio runs a few ms past its probed duration; the gap
        # keeps the next story's timestamps strictly after it.
        self.offset += dur + GAP

    def stall_segment(self, since: datetime | None) -> Path:
        stamp = build.local_time(since).split(",")[0] if since else "unknown"
        key = stamp.replace(" ", "").replace(":", "")
        seg = self.work / f"stall-{key}.mp4"
        if not seg.exists():
            for old in self.work.glob("stall-*"):
                old.unlink()
            png = self.work / f"stall-{key}.png"
            card.render(png, "", stall=f"News feed stalled since {stamp}")
            segment.make(png, None, seg, seconds=STALL_SECONDS)
        return seg

    def mark_aired(self, story_id: int) -> None:
        if not self.conn_factory:
            return
        try:
            with self.conn_factory() as conn:
                conn.execute("UPDATE broadcast_story SET aired_at = now() WHERE id = %s AND aired_at IS NULL",
                             (story_id,))
        except Exception as exc:  # noqa: BLE001  the stream matters more than the stamp
            log.warning("aired_at not recorded: %s", exc)

    def next_segment(self) -> tuple[Path, int | None]:
        got = build.newest_manifest(self.base)
        if got is None:
            return self.stall_segment(None), None
        d, m = got
        if build.age(m).total_seconds() > self.stall_minutes * 60:
            return self.stall_segment(datetime.fromisoformat(m["built_at"])), None
        if d != self.current:
            log.info("switching to bulletin %s (%d stories)", d.name, len(m["stories"]))
            self.current, self.index = d, 0
        stories = m["stories"]
        s = stories[self.index % len(stories)]
        self.index = (self.index + 1) % len(stories)
        return d / s["file"], s.get("id")

    def run(self) -> None:
        while True:
            seg, sid = self.next_segment()
            if not seg.exists():   # pruned under us; re-read next round
                self.current = None
                continue
            if sid:
                self.mark_aired(sid)
            self.play(seg)


def m3u(stream_url: str) -> str:
    return f'#EXTM3U\n#EXTINF:-1 tvg-id="news" tvg-name="News",News\n{stream_url}\n'


def write_m3u(hls: Path, stream_url: str) -> Path:
    """news.m3u next to the playlist, for the Jellyfin M3U tuner."""
    p = hls / "news.m3u"
    tmp = hls / "news.m3u.tmp"
    tmp.write_text(m3u(stream_url))
    os.replace(tmp, p)
    return p
