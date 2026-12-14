# tunefetch-cli reference

## Fetch (the default command)

```
tunefetch-cli [request] [--url URL] [--artist A] [--title T] [--duration S] [--album ALB]
              [--query Q] [--extend-metadata BOOL] [--youtube-fallback BOOL] [--force BOOL]
              [--any-format BOOL] [--log-failures BOOL] [--tries N] [--stall S]
              [--max-wait S] [--timeout S] [--output-dir DIR] [--json BOOL]
```

- `request` (positional) is a link or `"Artist - Title"`. `--url` / `--title` are the explicit forms.
- With `--url` plus `--title`, the link is not resolved. Your names are used, and the link becomes
  the YouTube/SoundCloud fallback source and the tag source comment.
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
| `logged_to` | set when the failure was written to `failed.log` |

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
| `queue done ID [--failed] [--note N]` | close a request |
| `queue list [--all]`, `queue prune` | show open requests / drop finished ones |
| `queue run [fetch options]` | fetch every open request unattended. It takes requests as-is, so the names aren't checked |
| `failed list` / `failed add --artist A --title T [--reason R] [--source-url U]` | `failed.log` |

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
`SLSKD_DOWNLOADS_HOST_DIR` (data/downloads), `YT_FORMAT` (mp3), `FAILED_LOG` (failed.log),
`QUEUE_FILE` (queue.jsonl). Relative paths are relative to the config file's folder.

Set by `setup`: `SLSKD_MANAGED=true` (tunefetch downloads, starts and stops slskd itself, with
its files in `~/.local/share/tunefetch/`) and `SLSKD_LISTEN_PORT` (50300, the Soulseek peer port).
`setup` picks the next free ports if 5030 / 50300 are taken.

Programs: yt-dlp and deno come with the install as Python packages; ffmpeg, deno/node/bun and
yt-dlp on PATH are used when there's no packaged copy (a checkout). Without ffmpeg on PATH, a
static build is downloaded once to `~/.local/share/tunefetch/ffmpeg/`.
