"""Article fetch and body extraction (specs/001 NB-2). Same UA and 10 s
timeout as headlines.py, capped at 2 MB; trafilatura pulls the body."""
from __future__ import annotations

import urllib.request
from concurrent.futures import ThreadPoolExecutor

import trafilatura

from newsradar.headlines import site_of

UA = "news-radar/0.1 (+https://github.com/jamesonhohbein/news-radar)"
CAP = 2 * 1024 * 1024
MIN_CHARS = 300      # less than this is a paywall stub or a cookie wall
MAX_CHARS = 5000     # per source handed to the writer


def fetch_html(url: str) -> str | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.5"})
    with urllib.request.urlopen(req, timeout=10) as r:
        ctype = r.headers.get("Content-Type", "")
        if "html" not in ctype and "xml" not in ctype:
            return None
        raw = r.read(CAP)
    charset = "utf-8"
    if "charset=" in ctype:
        charset = ctype.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
    try:
        return raw.decode(charset, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def extract(page: str, url: str | None = None) -> dict | None:
    text = trafilatura.extract(page, url=url, include_comments=False, include_tables=False,
                               favor_precision=True)
    if not text or len(text) < MIN_CHARS:
        return None
    meta = trafilatura.extract_metadata(page)
    title = meta.title if meta else None
    return {"title": title, "text": text[:MAX_CHARS]}


def _one(url: str, fetcher) -> dict | None:
    try:
        page = fetcher(url)
        if not page:
            return None
        got = extract(page, url)
    except Exception:  # noqa: BLE001  a dead source is the norm, not an error
        return None
    if not got:
        return None
    return {"url": url, "site": site_of(url), **got}


def fetch_sources(urls: list[str], fetcher=fetch_html) -> list[dict]:
    """Readable sources in the order given; empty when none is readable,
    which tells the builder to skip the story."""
    with ThreadPoolExecutor(max_workers=4) as ex:
        got = list(ex.map(lambda u: _one(u, fetcher), urls))
    return [g for g in got if g]
