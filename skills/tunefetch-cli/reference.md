# tunefetch-cli reference

## Fetch (the default command)

```
tunefetch-cli [request] [--url URL] [--artist A] [--title T] [--duration S] [--album ALB]
              [--query Q] [--extend-metadata BOOL] [--youtube-fallback BOOL] [--force BOOL]
              [--any-format BOOL] [--log-failures BOOL] [--tries N] [--stall S]
              [--max-wait S] [--timeout S] [--output-dir DIR] [--json BOOL]
```

- `request` (positional) is a link or `"Artist - Title"`. `--url` / `--title` are the explicit forms.
- With `--url` plus `--title`, your names are used, and the link becomes the YouTube/SoundCloud
  fallback source and the tag source comment. A single-track link is still looked up for its
  length (unless `--duration` is given), so the ±8 s check keeps rejecting other edits.
- With `--url` alone, the link is resolved. Spotify gives artist, title and length; albums and
  playlists give every track. YouTube and SoundCloud names are parsed from the upload title.
  Tracking parameters (`si`, `utm_*`, `in=`) are stripped.
- Files are named `Artist - Title.ext` in the output folder.

Search order on Soulseek, stopping at the first successful download:
1. `--query`, if given
2. first artist + title without brackets
3. first artist + full title
4. remixer + title, when the title has "(X Remix/Edit/Rework/Bootleg/Flip/VIP)"
5. the same as 2, without accents or punctuation
6. the title alone, when it has two or more words

Candidates must contain every title word in the filename, at least half the artist words in the
path, and a length within ±8 s of `--duration`. They're ranked FLAC > MP3 ≥245 kbps > other MP3,
then free upload slot, short queue, speed. Unwanted version words (remix/live/edit...) push a
candidate down.

Fallback order:
1. the link from `--url`, if it's YouTube/SoundCloud
2. a YouTube search, preferring "Artist - Topic" audio with a length between −10 s and +30 s of
   `--duration`, and no unwanted version

`YT_FORMAT` in the config: `mp3` (default, MP3 320), `best` (original Opus, no re-encode), `flac`.

### Result fields

| field | |
|---|---|
| `status` | `ok`, `exists`, `not_found`, `all_candidates_failed` (soulseek-only runs), `failed`, `error` |
| `file` | absolute path |
| `tier` | `flac`, `mp3-320`, `mp3`, `youtube` |
| `from` | `soulseek:<user>` or the YouTube/SoundCloud URL |
| `queries`, `attempts` | what was searched, and each download attempt with its result |
| `soulseek`, `youtube` | why each stage failed, when they did |
| `metadata` | `{tagged, sources: [deezer:ID, itunes:ID, <url>], cover, album, date, genre, isrc, bpm, label, track, disc}` |
| `parsed_from` | the raw upload title the names came from (check it) |
| `logged_to` | set when the failure was written to `downloads.log` |

## Commands

| command | |
|---|---|
| `setup [--soulseek-user U] [--soulseek-pass P] [--music-dir D] [--yes]` | write `~/.config/tunefetch/config.env`, download and start slskd, fetch ffmpeg if missing. Rerunnable; `--yes` (or no terminal) asks nothing and keeps current answers. The login can also come from `SOULSEEK_USERNAME` / `SOULSEEK_PASSWORD` |
| `slskd start\|stop\|restart\|status\|log` | the slskd that `setup` installed (only when `SLSKD_MANAGED=true`) |
| `status` | slskd reachable and logged in? Also shows the config file and folders. Starts a managed slskd if it's down |
| `resolve URL` | `{source, kind, name, tracks: [{artist, title, duration_s, raw, uploader, url}]}` |
| `search --artist A --title T [--duration S] [--query Q] [--limit N]` | ranked candidates, no download |
| `tag FILE --artist A --title T [--duration S] [--album ALB] [--source-url U]` | (re)tag an existing file |
| `queue add TEXT...` | append requests |
| `queue next` | claim the oldest open request; `{"status": "empty"}` when done |
| `queue done ID [--failed] [--note N]` | close a request. It leaves the queue either way; `downloads.log` keeps the history |
| `queue list [--all]`, `queue prune` | show open requests / drop closed ones left by older versions |
| `queue run [fetch options]` | fetch every open request unattended. It takes requests as-is, so the names aren't checked |
| `log [--limit N]` | the download history, last 50 lines by default (`0` = all) |
| `failed list` / `failed add --artist A --title T [--reason R] [--source-url U]` | tracks still missing (last line in `downloads.log` is FAILED) / record one you gave up on as a FAILED line |

## downloads.log

One line per finished track, appended, never rewritten:

```
OK     | Daft Punk - One More Time | soulseek - flac | 2026-12-14 10:12:13
OK     | Rick Astley - Never Gonna Give You Up | youtube - mp3 320k | 2026-12-14 10:13:40
FAILED | Someone - Rare Edit | not found on soulseek; youtube: no matching youtube result | 2026-12-14 10:15:01
```

Origin is `soulseek`, `youtube` or `soundcloud`; quality is the file format plus the bitrate for
lossy files. FAILED lines are written only at the end of the pipeline (not for
`--youtube-fallback=false` attempts, which you retry), and by `failed add`. `exists` results are
not logged.

## Metadata

Catalog matches (Deezer, then iTunes) need the same title words, the same version words and a
length within 8 s. When the length comes from the file (no `--duration`), they allow 25 s because
music videos run longer. This way a remix never gets the original's album or cover. The source page
(yt-dlp) fills in the date, genre and cover for uploads that aren't in any catalog. Tags already
in the file (e.g. Beatport key) are kept unless a lookup overwrites them. Writing goes through
ffmpeg with a stream copy, with no re-encode. Covers are embedded in MP3, FLAC and M4A.

## Config (env vars or the config file)

`SOULSEEK_USERNAME`, `SOULSEEK_PASSWORD`, `SLSKD_URL` (http://localhost:5030),
`SLSKD_WEB_USER` / `SLSKD_WEB_PASS` or `SLSKD_API_KEY`, `OUTPUT_DIR` (music),
`SLSKD_DOWNLOADS_HOST_DIR` (data/downloads), `YT_FORMAT` (mp3), `DOWNLOADS_LOG` (downloads.log),
`QUEUE_FILE` (queue.jsonl). Relative paths are relative to the config file's folder.

`OUTPUT_DIR` (and `--output-dir`) can hold placeholders, filled in per track when it's saved:
`%DD` `%MM` `%YY` `%YYYY` (download date), `%A` (artist, else `Unknown Artist`), `%G` (genre
from the lookup or the file's tag, the first one if several, else `UNTAGGED`). E.g.
`~/Music/%G/%A` or `~/Music/%YYYY-%MM-%DD`. The part before the first placeholder is the root:
tracks download and get tagged in `<root>/.tunefetch-incoming/` and then move to their folder,
an existing `Artist - Title.*` anywhere under the root counts as `exists`, and the root is what
slskd shares. `status` shows the template as `output_dir`.

Set by `setup`: `SLSKD_MANAGED=true` (tunefetch downloads, starts and stops slskd itself, with
its files in `~/.local/share/tunefetch/`) and `SLSKD_LISTEN_PORT` (50300, the Soulseek peer port).
`setup` picks the next free ports if 5030 / 50300 are taken.

`SOULSEEK_SHARE` (true): the managed slskd shares the music folder's root. `false` shares nothing
(some peers refuse to upload to users who share nothing); run `tunefetch-cli slskd restart` after
changing it. `status` shows `sharing`. With docker compose, edit `docker-compose.yml` instead.

Programs: yt-dlp and deno come with the install as Python packages; ffmpeg, deno/node/bun and
yt-dlp on PATH are used when there's no packaged copy (a checkout). Without ffmpeg on PATH, a
static build is downloaded once to `~/.local/share/tunefetch/ffmpeg/`.

## Install details

`install.sh` installs [uv](https://docs.astral.sh/uv) if missing (it brings its own Python), then
tunefetch-cli with yt-dlp and deno as one isolated tool in `~/.local/bin`, and runs
`tunefetch-cli setup`. It doesn't install this skill: copy `skills/tunefetch-cli/` to your agent's
skills folder (e.g. `~/.claude/skills/`). Setup
downloads [slskd](https://github.com/slskd/slskd) and starts it in the background, and downloads
ffmpeg once (~140 MB) if it isn't on PATH. Unattended:
`curl -fsSL .../install.sh | SOULSEEK_USERNAME=me SOULSEEK_PASSWORD=secret sh`.

| | |
|---|---|
| config | `~/.config/tunefetch/config.env` (rerun `tunefetch-cli setup` to change it) |
| slskd, its downloads, queue, `downloads.log`, ffmpeg | `~/.local/share/tunefetch/` |
| slskd web UI | http://127.0.0.1:5030 (login in the config) |

Uninstall (the music folder stays):
`tunefetch-cli slskd stop; uv tool uninstall tunefetch-cli; rm -rf ~/.config/tunefetch ~/.local/share/tunefetch`

From a checkout with slskd in Docker (needs Python ≥ 3.11, yt-dlp, ffmpeg, deno or node, Docker):

```bash
git clone https://github.com/rogarmu8/tunefetch-cli && cd tunefetch-cli
cp .env.example .env          # SOULSEEK_USERNAME / SOULSEEK_PASSWORD
mkdir -p data/slskd data/downloads music
docker compose up -d
bin/tunefetch-cli status      # "ok"; uses the checkout's .env, music/, queue and log
```
