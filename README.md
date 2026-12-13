# soulseek-agent

Paste a Spotify, YouTube or SoundCloud link, or just a song name, into a coding agent (Claude
Code, T3 Code, Codex and others). It ends up in `music/`: **FLAC** if possible, otherwise **MP3
320**, otherwise any MP3. If Soulseek has nothing, it falls back to the best audio on YouTube, converted to MP3 320
(rekordbox-friendly; set `YT_FORMAT=best` in `.env` to keep the original Opus instead).

## Install

Requirements: Docker, Python 3, `yt-dlp`, `ffmpeg`, and a JS runtime for YouTube (`deno` or `node`)
(Arch: `sudo pacman -S yt-dlp ffmpeg deno`).

```bash
git clone <this repo> soulseek-agent && cd soulseek-agent
cp .env.example .env          # set SOULSEEK_USERNAME / SOULSEEK_PASSWORD (new names auto-register)
mkdir -p data/slskd data/downloads music
docker compose up -d          # starts slskd, the Soulseek client (web UI: http://localhost:5030)
python3 slsk.py status        # should say "ok"
```

Open the folder in your agent and paste links or song names.

## How it works

```mermaid
flowchart TD
    A[Paste a link or a song name] --> B{What is it?}
    B -->|Spotify| C[resolve: embed page<br/>track / album / playlist]
    B -->|YouTube / SoundCloud| D[resolve: oEmbed<br/>playlists via yt-dlp]
    B -->|Plain name| E[Agent parses it<br/>web search if ambiguous]
    C --> F[Agent cleans artist + title + duration]
    D --> F
    E --> F
    F --> G[get --no-youtube<br/>Soulseek search via slskd]
    G --> H[Filter: title words, artist, length ±8s, no unwanted remix/live<br/>Rank: FLAC > MP3 320 > MP3, then free slot / queue / speed]
    H --> I[Download best candidate<br/>stalled 60s → next, up to 6]
    I -->|ok| Z[music/Artist - Title.ext]
    I -->|not found / all failed| J[Agent retries Soulseek up to 3×<br/>shorter query, drop feat/accents]
    J -->|ok| Z
    J -->|still nothing| K[get: YouTube fallback<br/>source URL, or ytsearch preferring Topic audio]
    K --> L[yt-dlp bestaudio + ffmpeg<br/>converted to MP3 320]
    L --> Z
```
