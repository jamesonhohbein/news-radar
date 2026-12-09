"""News broadcast (specs/001-broadcast.md): a rolling, claim-checked, voiced
bulletin built every 15 minutes from top_stories(), played out as one
continuous HLS stream for a Jellyfin M3U tuner.

pick -> fetch -> write -> check -> voice + card -> segment, then playout.
Paths come from NEWSRADAR_BROADCAST_DIR (bulletins/ and hls/ under it), so
nothing host-specific lives here.
"""
from __future__ import annotations

import os
from pathlib import Path

from newsradar.db import ROOT, load_env


def base_dir(env: dict[str, str] | None = None) -> Path:
    env = env if env is not None else load_env()
    return Path(env.get("NEWSRADAR_BROADCAST_DIR") or os.environ.get("NEWSRADAR_BROADCAST_DIR")
                or ROOT / "data" / "broadcast")
