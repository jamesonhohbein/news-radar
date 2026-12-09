# 001: News broadcast, a private AI news channel on the TV

Status: Landed 2026-12-08, taken off air 2026-12-09 (chat:38f57cde): it worked, but Jameson would not watch it. Code kept as a base for other live channels.
Tier: T1 (no trigger: LAN only, local models, no guard or chat-path change, lives in the existing news-radar repo, one additive table)
Work package: #1892

## Summary

A new channel called "News" appears in Jellyfin's Live TV on the living room TV and plays a rolling news bulletin around the clock. Every 15 minutes the system takes the most-covered stories from the GDELT data news-radar already collects, reads a few of the actual articles behind each one, and has a local model write a short anchor script from them. A checker then removes any sentence whose numbers or names do not appear in the articles, a local voice reads what is left, and each story plays over a simple title card naming its sources. This is wanted because news-radar sees what the world's press is covering but today you can only look at it on a map, and you asked for something you can watch like a news show. It stays inside the house and runs on models on hog, so a wrong sentence costs nothing beyond your attention.

## Review

- **Changes for you:** a "News" channel in Jellyfin Live TV (SHIELD and any Jellyfin client), refreshed every 15 min; each story is 45 to 90 s with an "AI-written" badge and a spoken and printed source list.
- **Why T1:** LAN only, ollama through the gateway, no new repo, additive table only.
- **Defaults taken:** see Open questions; the main ones are qwen3:14b as the writer, Kokoro as the voice, six stories per bulletin, and world news only (no local news yet).
- **Your tests:** NB-11, watch the channel on the living room TV for a few minutes.

## Behaviour

- Every 15 minutes, after GDELT ingest, a new bulletin is built: the six stories with the most distinct outlets in the last 2 h, skipping any story aired in the previous 6 h unless its outlet count has doubled since.
- For each story, up to three source articles are fetched and their text extracted. A story with no readable article text is skipped.
- The local model writes 4 to 8 sentences per story using only that text, each sentence tagged with the article it came from.
- A deterministic checker drops any sentence containing a number, or a capitalised name, that does not appear in its cited article. A story left with fewer than two sentences is dropped. Dropped sentences are logged with the reason.
- Each story is voiced and shown over a 1080p card: headline, country, the outlets it came from, the time it was built, and an "AI-written from N sources" badge. The anchor closes each story with "Reporting from" and the outlet names.
- Playback never stops: the channel keeps looping the newest complete bulletin and switches to a new one at a story boundary. When a build finds fewer than three stories it has not aired in the last 6 h, it tops the bulletin up to six with stories built in the last 2 h; those keep their original card, so the build time shown is when the story was written, never relabelled as fresh. If no bulletin has been built in the last hour, the card says so ("News feed stalled since HH:MM") instead of replaying stale news as if it were current.
- Nothing leaves hog except the article fetches news-radar already makes for headlines. The stream is served by a small container on the media server's private network with no published port, so only Jellyfin (and its neighbouring containers) can reach it, not the LAN at large and not the internet.

## Architecture

### Before

```mermaid
flowchart LR
  GDELT[GDELT 2.0 every 15 min] --> Ingest[ingest.py] --> DB[(event, mention, story)]
  DB --> Head[headlines.py] --> DB
  DB --> Web[map web :3087]
```

### After

```mermaid
flowchart LR
  GDELT[GDELT 2.0 every 15 min] --> Ingest[ingest.py] --> DB[(event, mention, story)]
  DB --> Head[headlines.py] --> DB
  DB --> Web[map web :3087]
  DB --> Pick[broadcast build: top_stories pick]
  Pick --> Fetch[fetch + extract article text]
  Fetch --> Write[writer: qwen3:14b via llm-gateway]
  Write --> Check[claim check, deterministic]
  Check --> TTS[Kokoro TTS on CPU]
  Check --> Card[title card render]
  TTS --> Seg[story segment mp4]
  Card --> Seg
  Seg --> BS[(broadcast_story)]
  Seg --> Play[playout: continuous HLS]
  Play --> HLSDir[(hls/ live.m3u8 + news.m3u)]
  HLSDir --> Nginx[news-radar-hls nginx container, media network, no published port]
  Nginx --> JF[Jellyfin Live TV M3U tuner] --> TV[SHIELD on the living room TV]
```

## One-way doors

Additive only: a new `broadcast_story` table in the news-radar database (what aired, when, its sources and its dropped sentences) and a new Jellyfin tuner entry. Nothing existing changes shape.

## Open questions

Defaults taken; the approval (or no veto) answers them.

1. Writer model. A) qwen3:14b through the gateway, one call per story, about 6 calls per 15 min on the 3060 (default). B) qwen3:8b, faster and lighter on the GPU, noticeably flatter copy.
2. Voice. A) Kokoro-82M on CPU, Apache 2.0, no GPU contention (default). B) Chatterbox on GPU, more expressive, competes with ollama for the 3060.
3. Scope of news. A) World top stories only, as news-radar ranks them (default). B) Add a Whatcom/Washington block each bulletin; needs a local source news-radar does not have yet, so a later spec.
4. Getting the channel into Jellyfin. A) Add the M3U tuner through Jellyfin's API with an existing keyed tool if one holds an admin key (default). B) If none exists, one "Your hands" step: Jellyfin Dashboard, Live TV, Tuner Devices, add M3U Tuner with the URL the executor gives.

## Not in scope

- Any public stream, upload or publishing; that is option C and needs its own T2 spec.
- Video beyond a static card per story (no avatars, maps, B-roll).
- Local or regional news sources.
- A browser player or a news.jameson.casa page.
- Model-based fact checking; the checker is deterministic by design.

## Implementation

What follows is for the executor.

## Details

- Story pick: `top_stories(2, 20)` in `schema.sql:261` returns `skey` (normalised title), `rep` (representative event id) and `outlets`. Source URLs for a story are the `mention` rows of the events sharing that `skey`; prefer distinct `site`s, cap 3.
- Article fetch: follow `headlines.py` conventions (UA string, 10 s timeout) but cap at 2 MB and extract body text with `trafilatura` (Apache 2.0, add to requirements.txt). Store extracted text in `broadcast_story.sources`; no separate cache table.
- Writer: POST `http://127.0.0.1:11434/api/chat` (llm-gateway, not ollama's :11437), `format: json`, `think: false`, temperature 0.3. Output `{headline, country, sentences: [{text, src}]}`. Prompt forbids any fact not in the supplied text and forbids opinion words. Register the caller in `~/dev/officers-workguard/registry/llm-callers.yaml` as `news-broadcast`, kind scheduled, channel ollama, unit `news-radar-broadcast.service`, no `class`.
- Claim check (`newsradar/broadcast/check.py`): numbers matched after normalising (`1,200` = `1200`, words "two".."twelve" to digits); names = runs of capitalised tokens not at sentence start, matched case-insensitively as substrings of the cited article. Sentence-initial capitalised words are ignored unless they are part of a multi-token run.
- TTS: `kokoro` pip package, voice `af_heart` or the clearest US news-style voice at test time, 24 kHz, CPU only (`CUDA_VISIBLE_DEVICES=`).
- Card: Pillow, 1920x1080, dark background, headline wrapped to at most 3 lines with font shrink, sources line, country, build time in Pacific, badge bottom right. Segment: `ffmpeg -loop 1 -i card.png -i voice.wav -c:v libx264 -tune stillimage -c:a aac -shortest`, 1 s pad each side.
- Playout: `news-radar-playout.service`, a Python loop feeding segment files in order into one long-running ffmpeg over a pipe as MPEG-TS, ffmpeg writing HLS (`-hls_time 4 -hls_list_size 15 -hls_flags delete_segments`) to `/mnt/fast/appdata/news-radar/hls/`. An nginx container `news-radar-hls` (compose profile `broadcast`, no published port) serves that dir read-only on port 3088 and joins Jellyfin's network `loungeit_media-net` through the gitignored compose override. Amended at execution: ufw on hog drops container-to-host traffic, so a host server bound to the bridge address (192.168.0.1) was unreachable from Jellyfin; the container is narrower and needs no sudo. The loop re-reads the newest complete bulletin manifest at each story boundary; the stall card is rendered when the manifest is over 60 min old.
- Bulletins: `/mnt/fast/appdata/news-radar/bulletins/<iso>/` with `manifest.json` written last (atomic rename); keep the last 8, delete older.
- Jellyfin tuner URL: `http://news-radar-hls:3088/news.m3u`, written by playout at start, one entry, `#EXTINF:-1 tvg-id="news" tvg-name="News",News` then `http://news-radar-hls:3088/live.m3u8`.

## Plan

1. Schema: add `broadcast_story` (bulletin_at, skey, headline, country, outlets, sources jsonb, script jsonb, dropped jsonb, segment path, aired_at) to `schema.sql`, apply. Tests NB-1.
2. Pick and fetch: `newsradar/broadcast/pick.py`, `fetch.py`. Tests NB-1, NB-2.
3. Writer and claim check: `newsradar/broadcast/write.py`, `check.py`, registry entry in officers. Tests NB-3, NB-4, NB-5.
4. Voice, card, segment: `newsradar/broadcast/voice.py`, `card.py`, `segment.py`. Tests NB-6, NB-7.
5. Build entry point `broadcast.py build` and `news-radar-broadcast.{service,timer}` (OnCalendar every 15 min, offset 5 min after ingest). Test NB-8.
6. Playout and static server: `broadcast.py playout`, `news-radar-playout.service`, the `news-radar-hls` compose service (amended from a `news-radar-hls.service` host unit). Tests NB-9, NB-10.
7. Jellyfin tuner per Open question 4, guide data off. Test NB-11.
8. ARCHITECTURE.md gets the After diagram; README gains a Broadcast section. no test (docs).

## Tests

Run with `.venv/bin/pytest tests/test_broadcast.py`.

- NB-1: pick skips a story aired in the last 6 h and re-admits it when its outlet count has doubled.
- NB-2: fetch extracts body text from a saved HTML fixture and skips a story whose sources all fail.
- NB-3: check drops a sentence whose number is absent from its cited article and keeps one whose number appears as "1,200" vs "1200".
- NB-4: check drops a sentence naming a person absent from the article and keeps one naming a person present.
- NB-5: a story with fewer than two surviving sentences is dropped and its reasons are recorded in `dropped`.
- NB-6: card renders 1920x1080 and a 200-character headline fits in 3 lines without leaving the frame.
- NB-7: segment duration equals voice duration plus 2 s within 0.2 s.
- NB-8 [agent-live]: on the live system, three consecutive timer runs each write a complete bulletin with at least 3 stories, and the gateway ledger shows their calls under unit `news-radar-broadcast.service` as registered caller `news-broadcast`.
- NB-9 [agent-live]: the HLS playlist's newest segment is under 15 s old at every check over 30 min spanning a bulletin switch, and `ffmpeg volumedetect` on a 30 s capture shows max volume above -20 dB.
- NB-10 [agent-live]: visual. Capture 4 frames from the live HLS (two stories, one bulletin switch, one stall card forced by pausing the timer). A fresh subagent given only the frames and these conditions judges them; it fails if any text is clipped or leaves the frame, the AI-written badge or sources line is missing, the headline is unreadable at 1080p, two cards overlap, or the stall card shows a build time instead of the stall message. Verdict goes in Execution notes.
- NB-11 [his]: on the living room TV, Jellyfin, Live TV, "News": playback starts within 10 s, the voice is intelligible, and the stories are from today.

## Validation

Check `journalctl --user -u news-radar-broadcast -n 50` and `docker exec jellyfin curl -s http://news-radar-hls:3088/live.m3u8` after deploy (the stream is only reachable from inside the media network).

- Pass: a bulletin every 15 min in the journal with stories kept and sentences dropped counted; the playlist lists fresh segments; NB-8 to NB-10 pass. Failure: a build with 0 stories two runs running, a playlist older than 1 min, or calls showing under "Unregistered callers".
- Freshness: `SELECT max(bulletin_at) FROM broadcast_story` is within 20 min of now. Failure: older than an hour (the stall card should then be on air).
- Rollback: `systemctl --user disable --now news-radar-broadcast.timer news-radar-playout`, `docker compose --profile broadcast rm -sf hls`, delete the Jellyfin tuner, revert the merge and redeploy; the table can stay.

## Execution notes

Executed 2026-12-08 on branch `broadcast` (#1892).

Deviations, each accepted by the coordinator at a checkpoint:

- HLS server: a host server bound to the docker bridge address (192.168.0.1:3088) was unreachable from the Jellyfin container because ufw on hog drops container-to-host traffic (jellyfin also timed out on 192.168.0.1:22 and :8096). It is replaced by the nginx container `news-radar-hls` (compose profile `broadcast`, no published port), which serves the HLS dir read-only and joins `loungeit_media-net` through the gitignored compose override. That is narrower than the bridge bind and needs no sudo or ufw change. Details, Validation, Rollback and the After diagram are amended to match.
- Refill rule: when fewer than 3 stories are new (outside the 6 h skip), the bulletin is topped up to 6 with kept stories built in the last 2 h. Their segments are reused (hardlinked), so their cards keep the original build time and are never relabelled as fresh. Recorded in Behaviour. No refill has been needed yet: every live run found 6 new stories.
- Source URLs: `mention` has no URL column, so a story's sources come from `event.url` of the events whose normalised title is the story key, distinct sites first, at most 3.
- The written headline is claim-checked like the script (numbers and names against all sources) and falls back to the first source's own title.
- Playout timeline: each story's audio ran a few ms past its probed duration, so the HLS muxer rewrote audio DTS at every boundary. A 0.1 s gap between stories removed it (playout restarted at 22:42 to take it). ffmpeg still logs one "Packet corrupt" line per boundary: a continuity-counter jump on the first packet of each fed story. The packet is kept and the stream plays through; cosmetic.
- NB-10 stall frame: produced by a scratch playout with `stall_minutes=0` writing to `/tmp/nb10/scratch` (never the live HLS dir or the tuner), reading the live bulletins, run 45 s and deleted. This replaced pausing the timer for over an hour.
- Open question 4: option A. `keyed api jellyfin` holds the admin key, so the M3U tuner (`http://news-radar-hls:3088/news.m3u`, stream sharing on, no guide data) was added through the API; Jellyfin lists the "News" channel.
- Host specifics stay out of the repo: `NEWSRADAR_BROADCAST_DIR=/mnt/fast/appdata/news-radar` comes from `broadcast.conf` drop-ins for the build and playout units. The officers registry has caller `news-broadcast` (officers db95cda).

Results:

- NB-1 to NB-7: `.venv/bin/pytest tests/test_broadcast.py`, 15 passed.
- NB-8: pass. Timer runs at 22:38, 22:53 and 23:08 each wrote a 6-story bulletin (8, 9 and 10 candidates tried); a manual first run at 22:31 also wrote 6. `egress.llm_call` shows 6 qwen3:14b calls per run under unit `news-radar-broadcast.service`, one invocation id each, matching the registry entry `news-broadcast`. No story key aired in two bulletins. Across the 4 bulletins the claim check kept 156 sentences and dropped 28.
- NB-9: pass. Window 22:42:47 to 23:14:47, after the playout restart and with no further restart: 192 checks every 10 s, newest segment at most 4 s old. It spans two bulletin switches (22:57:26 and 23:11:54). volumedetect on 30 s captures: max -8.9 dB (22:37) and -8.3 dB (23:15).
- NB-10: pass. A fresh subagent, given only 20 frames (19 distinct live cards across three bulletins plus the stall card) and the failure conditions, found no failures. Its non-failing notes: one story about Microsoft's CEO is labelled INDIA (its source was bignewsnetwork.com; the country label is a location, not the story's subject, a known limit); two headlines read awkwardly or vaguely; the stall time wraps between "10:32" and "PM PST".
- NB-11: his, open.
- Off air 2026-12-09: NB-11 not run, Jameson dropped the channel (boring, cannot compete with on demand). Units disabled and unlinked, `news-radar-hls` container and the Jellyfin tuner removed. To revive: symlink and enable the units in `systemd/`, `docker compose --profile broadcast up -d hls`, re-add the tuner.
