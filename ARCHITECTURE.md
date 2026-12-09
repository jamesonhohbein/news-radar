# Architecture

Updated to `specs/001-broadcast.md` After (on top of `specs/archive.md` and
`specs/state-youtube.md`).
Earlier specs predate the diagram policy; the adapters box stands for every
source under `newsradar/`.

```mermaid
flowchart LR
  GDELT[GDELT GKG] --> GKG[(gkg_article)]
  Other[USGS, GDACS, UCDP, ... adapters] --> Events[(event tables)]
  SMM[State Media Monitor wp-json] --> Loader[load_state_media.py monthly]
  WD[Wikidata API] --> Loader
  CSV[data/state_media_ids.csv] --> Loader
  Loader --> SO[(state_outlet)]
  Loader --> SOI[(state_outlet_id)]
  GKG --> SMA[[state_media_article view<br/>host_suffixes join]]
  SOI --> SMA
  SO --> SMA
  TG[t.me/s web preview] --> Coll[telegram adapter, ingest every 15 min]
  SOI --> Coll
  Coll --> TC[(tg_channel)]
  Coll --> TP[(tg_post)]
  Coll --> FL[(fetch_log)]
  TP --> STL[[state_telegram_link]]
  SOI --> STL
  INV[Invidious API] --> YColl[youtube adapter, each channel hourly]
  SOI --> YColl
  YColl --> YC[(yt_channel)]
  YColl --> YV[(yt_video)]
  YColl --> FL
  YV --> SYL[[state_youtube_link]]
  SOI --> SYL
  GKG --> Lens[lens and detector queries]
  Events --> Lens
  SMA --> Lens
  TP --> Lens
  STL --> Lens
  YV --> Lens
  SYL --> Lens
  Rollup[rollup.py hourly] --> Events
  Rollup --> GKG
  Rollup -- export day slice --> Scratch[scratch Parquet on NVMe]
  Scratch -- verify count, move --> Arch[(Parquet archive<br/>NEWSRADAR_ARCHIVE_DIR on hdd)]
  Arch -- count matches --> Del[DELETE slice from Postgres]
  Arch --> Duck[archive.py query, DuckDB views] --> Lens
  Events --> Dump[nightly pg_dump] --> Borg[borg]
  Arch -- .backup-tier root --> Borg
  Events --> Pick[broadcast build every 15 min: top_stories pick]
  Pick --> Fetch[fetch + extract article text]
  Fetch --> Write[writer: qwen3:14b via llm-gateway]
  Write --> Check[claim check, deterministic]
  Check --> TTS[Kokoro TTS on CPU]
  Check --> Card[title card render]
  TTS --> Seg[story segment mp4 + manifest]
  Card --> Seg
  Seg --> BS[(broadcast_story)]
  Seg --> Play[playout: one continuous HLS stream]
  Play --> HLSDir[(hls/ live.m3u8 + news.m3u)]
  HLSDir --> Nginx[news-radar-hls nginx container<br/>media network, no published port]
  Nginx --> JF[Jellyfin Live TV M3U tuner] --> TV[SHIELD on the living room TV]
```
