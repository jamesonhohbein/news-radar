#!/usr/bin/env python3
"""News broadcast (specs/001-broadcast.md).

    broadcast.py build      # one bulletin: pick, fetch, write, check, voice, segment
    broadcast.py playout    # continuous HLS from the newest bulletin

Paths: NEWSRADAR_BROADCAST_DIR (default data/broadcast). playout writes
hls/news.m3u pointing at NEWSRADAR_HLS_URL (default the compose `hls`
service, http://news-radar-hls:3088/live.m3u8), which serves hls/.
"""
from __future__ import annotations

import argparse
import logging
import sys

from newsradar.broadcast import base_dir
from newsradar.db import connect, load_env


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "playout"])
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(name)s %(levelname)s %(message)s", stream=sys.stdout)
    env = load_env()
    base = base_dir(env)
    if args.cmd == "build":
        from newsradar.broadcast import build
        from newsradar.broadcast.voice import Voice
        voice = Voice()
        with connect(env) as conn:
            r = build.build(conn, base, voice)
        print(f"bulletin {r['dir'].name}: {r['new']} new, {r['refill']} refilled, {r['tried']} tried")
    else:
        from newsradar.broadcast.playout import Playout, write_m3u
        url = env.get("NEWSRADAR_HLS_URL") or "http://news-radar-hls:3088/live.m3u8"
        po = Playout(base, conn_factory=lambda: connect(env))
        write_m3u(po.hls, url)
        po.run()


if __name__ == "__main__":
    main()
