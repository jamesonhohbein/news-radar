"""Anchor script writer (specs/001). One call per story to the local model
through the llm-gateway, never ollama directly, so every call is ledgered
under this unit (registered caller `news-broadcast`)."""
from __future__ import annotations

import json
import os
import re
import urllib.request

GATEWAY = os.environ.get("NEWSRADAR_LLM_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("NEWSRADAR_BROADCAST_MODEL", "qwen3:14b")
TIMEOUT = 600   # a cold load of a 14B model behind another caller can take minutes

SYSTEM = """You are a calm, neutral TV news anchor writing a short spoken story.
Use ONLY facts stated in the numbered SOURCE texts. Never add background, context,
numbers, names, dates or places that are not written in the source you cite.
No opinion or emotive words (shocking, tragic, slams, chilling, explosive, sadly).
No speculation. Write 4 to 8 short spoken sentences, each one self-contained.
Spell names exactly as the source does. Write numbers as digits, exactly as the source has them.
Return JSON only, in this shape:
{"headline": "short neutral headline, at most 12 words",
 "country": "the main country the story is about, or empty",
 "sentences": [{"text": "one sentence", "src": 0}]}
src is the number of the SOURCE the sentence comes from."""


def prompt(sources: list[dict]) -> str:
    parts = []
    for i, s in enumerate(sources):
        parts.append(f"SOURCE {i} ({s['site']}): {s.get('title') or ''}\n{s['text']}")
    return "\n\n".join(parts) + "\n\nWrite the story as JSON."


def parse(content: str) -> dict:
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
    m = re.search(r"\{.*\}", content, flags=re.S)
    data = json.loads(m.group(0) if m else content)
    sents = []
    for s in data.get("sentences") or []:
        if isinstance(s, dict) and s.get("text"):
            src = s.get("src")
            if isinstance(src, str) and src.strip().isdigit():
                src = int(src.strip())
            sents.append({"text": str(s["text"]).strip(), "src": src})
    return {"headline": str(data.get("headline") or "").strip(),
            "country": str(data.get("country") or "").strip(), "sentences": sents}


def write(sources: list[dict], model: str = MODEL, url: str = GATEWAY) -> dict:
    body = {
        "model": model, "stream": False, "format": "json", "think": False,
        "options": {"temperature": 0.3, "num_ctx": 8192},
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt(sources)}],
    }
    req = urllib.request.Request(f"{url}/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    last = None
    for _ in range(2):   # one retry on unparseable output
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            content = json.load(r)["message"]["content"]
        try:
            return parse(content)
        except (ValueError, AttributeError) as exc:
            last = exc
    raise ValueError(f"writer returned no JSON: {last}")
