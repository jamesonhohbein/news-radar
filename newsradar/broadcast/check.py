"""Deterministic claim check (specs/001 NB-3 to NB-5). A sentence survives
only if every number and every capitalised name in it appears in the article
it cites. No model is involved, by design."""
from __future__ import annotations

import re

MIN_SENTENCES = 2

WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split()) if i >= 2}
_WORD_RE = re.compile(r"\b(" + "|".join(WORDS) + r")\b", re.I)
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_TOKEN_RE = re.compile(r"[A-Za-z0-9][\w.'’&-]*")


def _norm_numbers(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)           # 1,200 -> 1200
    return _WORD_RE.sub(lambda m: WORDS[m.group(1).lower()], text)


def numbers(text: str) -> list[str]:
    return _NUM_RE.findall(_norm_numbers(text))


def _clean(tok: str) -> str:
    tok = re.sub(r"['’]s$", "", tok)
    return tok.rstrip(".'’-")


def names(sentence: str) -> list[str]:
    """Runs of capitalised tokens. The sentence-initial token is ignored
    unless it starts a multi-token run."""
    toks = _TOKEN_RE.findall(sentence)
    runs, cur, cur_starts = [], [], False
    for i, raw in enumerate(toks):
        tok = _clean(raw)
        if tok and tok[0].isupper():
            if not cur:
                cur_starts = i == 0
            cur.append(tok)
        else:
            if cur and not (cur_starts and len(cur) == 1):
                runs.append(" ".join(cur))
            cur = []
    if cur and not (cur_starts and len(cur) == 1):
        runs.append(" ".join(cur))
    return runs


def check_sentence(text: str, article: str) -> str | None:
    """None when the sentence is supported, else the reason it is not."""
    art_nums = set(numbers(article))
    for n in numbers(text):
        if n not in art_nums:
            return f"number {n} not in source"
    low = article.lower()
    for name in names(text):
        if name.lower() not in low:
            return f"name '{name}' not in source"
    return None


def check(sentences: list[dict], sources: list[dict]) -> tuple[list[dict], list[dict]]:
    """sentences: [{text, src}] with src a 0-based index into sources.
    Returns (kept, dropped), dropped carrying a reason each."""
    kept, dropped = [], []
    for s in sentences:
        text = (s.get("text") or "").strip()
        src = s.get("src")
        if not text:
            continue
        if not isinstance(src, int) or not 0 <= src < len(sources):
            dropped.append({"text": text, "src": src, "reason": "cites no supplied source"})
            continue
        why = check_sentence(text, sources[src]["text"])
        if why:
            dropped.append({"text": text, "src": src, "reason": why})
        else:
            kept.append({"text": text, "src": src})
    return kept, dropped


def judge_story(sentences: list[dict], sources: list[dict]) -> dict:
    """Check a story's script. status is 'kept' or 'dropped'; a dropped
    story has its own reason appended to `dropped`."""
    kept, dropped = check(sentences, sources)
    if len(kept) < MIN_SENTENCES:
        dropped.append({"reason": f"story dropped: {len(kept)} sentence(s) survived, need {MIN_SENTENCES}"})
        return {"status": "dropped", "script": kept, "dropped": dropped}
    return {"status": "kept", "script": kept, "dropped": dropped}
