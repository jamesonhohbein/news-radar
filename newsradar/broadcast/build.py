"""One bulletin build (specs/001 NB-8): pick, fetch, write, check, voice,
card, segment, then manifest.json written last by atomic rename.

Refill rule (accepted at execution, recorded in the spec): the 6 h skip
would leave later bulletins nearly empty, so when fewer than MIN_NEW stories
are newly built the bulletin is topped up to STORIES with the newest kept
stories built in the last REFILL_HOURS. A refilled story reuses its original
segment (hardlinked), so its card still shows its original build time.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from psycopg.types.json import Jsonb

from . import card, check, fetch, pick, segment, write

log = logging.getLogger("broadcast")

STORIES = pick.STORIES
MIN_NEW = 3
REFILL_HOURS = 2
MAX_TRIES = 14
KEEP = 8

INSERT_SQL = """
INSERT INTO broadcast_story (bulletin_at, skey, headline, country, outlets, sources, script, dropped, segment)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
"""

REFILL_SQL = """
SELECT id, skey, headline, segment, bulletin_at FROM broadcast_story
WHERE segment IS NOT NULL AND bulletin_at > %s - make_interval(hours => %s) AND bulletin_at < %s
ORDER BY bulletin_at DESC, outlets DESC
"""


def local_time(ts: datetime) -> str:
    tz = os.environ.get("NEWSRADAR_TZ")
    if tz:
        from zoneinfo import ZoneInfo
        return ts.astimezone(ZoneInfo(tz)).strftime("%-I:%M %p %Z, %b %-d")
    return ts.astimezone().strftime("%-I:%M %p %Z, %b %-d")


def spoken_outlet(site: str) -> str:
    return site.replace(".", " dot ")


def anchor_text(script: list[dict], sites: list[str]) -> str:
    names = [spoken_outlet(s) for s in sites]
    close = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return " ".join(s["text"] for s in script) + f" Reporting from {close}."


def pick_country(written: str, fallback: str, sources: list[dict]) -> str:
    """The writer's country only when a source names it; else GDELT's."""
    if written and any(written.lower() in s["text"].lower() for s in sources):
        return written
    return fallback or ""


def _record(conn, at, c, *, headline=None, country=None, sources=(), script=(), dropped=(), seg=None) -> int:
    rid = conn.execute(INSERT_SQL, (at, c["skey"], headline, country, c["outlets"], Jsonb(list(sources)),
                                    Jsonb(list(script)), Jsonb(list(dropped)), seg)).fetchone()[0]
    conn.commit()
    return rid


def build_story(conn, at: datetime, c: dict, out_dir: Path, voice, *, writer=write.write,
                fetcher=fetch.fetch_html) -> dict | None:
    urls = pick.source_urls(conn, c["skey"])
    sources = fetch.fetch_sources(urls, fetcher=fetcher)
    if not sources:
        _record(conn, at, c, dropped=[{"reason": f"no readable article text ({len(urls)} url(s))"}])
        log.info("skip %s: no readable text", c["skey"][:60])
        return None
    try:
        w = writer(sources)
    except Exception as exc:  # noqa: BLE001
        _record(conn, at, c, sources=sources, dropped=[{"reason": f"writer failed: {str(exc)[:120]}"}])
        log.warning("writer failed on %s: %s", c["skey"][:60], exc)
        return None
    verdict = check.judge_story(w["sentences"], sources)
    # The written headline faces the same number and name check as the
    # script, against all sources; failing that, the first source's own title.
    headline = w["headline"]
    if not headline or check.check_sentence(headline, "\n".join(s["text"] for s in sources)):
        headline = sources[0].get("title") or c["skey"]
    country = pick_country(w["country"], c.get("country") or "", sources)
    log.info("story %s: kept %d dropped %d", headline[:60], len(verdict["script"]),
             sum(1 for d in verdict["dropped"] if "text" in d))
    if verdict["status"] != "kept":
        _record(conn, at, c, headline=headline, country=country, sources=sources,
                script=verdict["script"], dropped=verdict["dropped"])
        return None
    sites = list(dict.fromkeys(s["site"] for s in sources))
    n = len(list(out_dir.glob("*.mp4")))
    stem = out_dir / f"{n:02d}"
    card.render(stem.with_suffix(".png"), headline, country=country, outlets=sites,
                built=local_time(at), n_sources=len(sources))
    voice.say(anchor_text(verdict["script"], sites), stem.with_suffix(".wav"))
    seg = segment.make(stem.with_suffix(".png"), stem.with_suffix(".wav"), stem.with_suffix(".mp4"))
    stem.with_suffix(".wav").unlink()
    rid = _record(conn, at, c, headline=headline, country=country, sources=sources, script=verdict["script"],
                  dropped=verdict["dropped"], seg=str(seg))
    return {"id": rid, "file": seg.name, "skey": c["skey"], "headline": headline,
            "built_at": at.isoformat(), "refill": False, "duration": segment.duration(seg)}


def refill(conn, at: datetime, have: list[dict], out_dir: Path) -> list[dict]:
    got, seen = [], {s["skey"] for s in have}
    for rid, skey, headline, seg, built in conn.execute(REFILL_SQL, (at, REFILL_HOURS, at)).fetchall():
        if len(have) + len(got) >= STORIES:
            break
        src = Path(seg)
        if skey in seen or not src.exists():
            continue
        seen.add(skey)
        dst = out_dir / f"r{len(got):02d}.mp4"
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
        got.append({"id": rid, "file": dst.name, "skey": skey, "headline": headline,
                    "built_at": built.isoformat(), "refill": True, "duration": segment.duration(dst)})
    return got


def write_manifest(out_dir: Path, at: datetime, stories: list[dict]) -> Path:
    tmp = out_dir / "manifest.json.tmp"
    tmp.write_text(json.dumps({"built_at": at.isoformat(), "stories": stories}, indent=1))
    final = out_dir / "manifest.json"
    os.replace(tmp, final)
    return final


def cleanup(bulletins: Path, keep: int = KEEP) -> None:
    dirs = sorted(p for p in bulletins.iterdir() if p.is_dir())
    for p in dirs[:-keep]:
        shutil.rmtree(p, ignore_errors=True)


def build(conn, base: Path, voice, *, now: datetime | None = None, writer=write.write,
          fetcher=fetch.fetch_html) -> dict:
    at = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    bulletins = base / "bulletins"
    out_dir = bulletins / at.strftime("%Y%m%dT%H%M%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)
    stories, tries = [], 0
    for c in pick.pick(conn):
        if len(stories) >= STORIES or tries >= MAX_TRIES:
            break
        tries += 1
        s = build_story(conn, at, c, out_dir, voice, writer=writer, fetcher=fetcher)
        if s:
            stories.append(s)
    new = len(stories)
    if new < MIN_NEW:
        stories += refill(conn, at, stories, out_dir)
    write_manifest(out_dir, at, stories)
    cleanup(bulletins)
    log.info("bulletin %s: %d new, %d refilled, %d tried", out_dir.name, new, len(stories) - new, tries)
    return {"dir": out_dir, "new": new, "refill": len(stories) - new, "tried": tries}


def newest_manifest(base: Path) -> tuple[Path, dict] | None:
    """Newest bulletin with at least one story."""
    bulletins = base / "bulletins"
    if not bulletins.exists():
        return None
    for d in sorted((p for p in bulletins.iterdir() if p.is_dir()), reverse=True):
        m = d / "manifest.json"
        if m.exists():
            try:
                data = json.loads(m.read_text())
            except ValueError:
                continue
            if data.get("stories"):
                return d, data
    return None


def age(manifest: dict, now: datetime | None = None) -> timedelta:
    return (now or datetime.now(timezone.utc)) - datetime.fromisoformat(manifest["built_at"])
