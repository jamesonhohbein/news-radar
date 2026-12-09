"""Story pick (specs/001 NB-1). Candidates are top_stories over the last 2 h;
a story aired (kept in a bulletin) in the last 6 h is skipped unless its
outlet count has at least doubled since. Source URLs are the event URLs of
the events sharing the story key (the mention buffer has no URLs), distinct
sites first, capped at 3."""
from __future__ import annotations

from newsradar.headlines import site_of

WINDOW_HOURS = 2
POOL = 40
STORIES = 6
REAIR_HOURS = 6
MAX_SOURCES = 3

CANDIDATES_SQL = """
SELECT t.skey, t.rep, t.outlets, e.country, cc.name AS country_name
FROM top_stories(%(hours)s, %(pool)s) t
JOIN event e ON e.id = t.rep
LEFT JOIN country_code cc ON cc.fips = e.country
ORDER BY t.outlets DESC, t.outlets_1h DESC, t.skey
"""

RECENT_SQL = """
SELECT skey, max(outlets) FROM broadcast_story
WHERE segment IS NOT NULL AND bulletin_at > now() - make_interval(hours => %(hours)s)
GROUP BY skey
"""

URLS_SQL = """
WITH ev AS (
    SELECT DISTINCT m.event_id FROM mention m
    WHERE m.mentioned_at > now() - make_interval(hours => %(hours)s)
)
SELECT e.url, count(*) AS n
FROM ev JOIN event e ON e.id = ev.event_id
LEFT JOIN story s ON s.url = e.url AND s.status = 'ok'
WHERE e.url IS NOT NULL
  AND coalesce(norm_title(s.title), e.url, e.id::text) = %(skey)s
GROUP BY e.url
ORDER BY n DESC, e.url
"""


def admit(candidates: list[dict], recent: dict[str, int], limit: int = STORIES) -> list[dict]:
    """Candidates in rank order; recent maps skey to the outlet count it
    aired with. A recent story comes back only once its outlets doubled."""
    out = []
    for c in candidates:
        prev = recent.get(c["skey"])
        if prev is not None and c["outlets"] < 2 * prev:
            continue
        out.append(c)
        if len(out) >= limit:
            break
    return out


def candidates(conn, hours: int = WINDOW_HOURS, pool: int = POOL) -> list[dict]:
    rows = conn.execute(CANDIDATES_SQL, {"hours": hours, "pool": pool}).fetchall()
    return [{"skey": r[0], "rep": r[1], "outlets": r[2], "fips": r[3], "country": r[4] or r[3]} for r in rows]


def recent(conn, hours: int = REAIR_HOURS) -> dict[str, int]:
    return dict(conn.execute(RECENT_SQL, {"hours": hours}).fetchall())


def pick(conn, limit: int = POOL) -> list[dict]:
    """Every admissible candidate in rank order; the builder stops once it
    has kept STORIES, so a story that fails fetch or check is replaced."""
    return admit(candidates(conn), recent(conn), limit=limit)


def source_urls(conn, skey: str, hours: int = WINDOW_HOURS, cap: int = MAX_SOURCES) -> list[str]:
    urls = [r[0] for r in conn.execute(URLS_SQL, {"hours": hours, "skey": skey}).fetchall()]
    chosen, seen = [], set()
    for u in urls:  # one per site first
        if site_of(u) not in seen:
            seen.add(site_of(u))
            chosen.append(u)
    for u in urls:  # then fill
        if u not in chosen:
            chosen.append(u)
    return chosen[:cap]
