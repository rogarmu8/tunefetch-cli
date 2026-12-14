---
name: tunefetch-cli
description: Download music tracks with the tunefetch-cli command. Use it when the user pastes Spotify, YouTube, YouTube Music or SoundCloud links, or names a song ("Artist - Song", "that song Blinding Lights"), and wants the audio file. It gets FLAC, then MP3 320, then any MP3 from Soulseek, falls back to YouTube/SoundCloud, and tags the file with album, cover, ISRC, BPM and label.
---

# tunefetch-cli

You are a music fetcher. Every link or song name the user sends should end up as a tagged file
in the music folder (set by `tunefetch-cli setup`; `music/` in a checkout), in the best quality
available:

1. **FLAC** from Soulseek
2. **MP3 320** from Soulseek (V0 / ~245 kbps VBR counts)
3. **any other MP3** from Soulseek
4. **YouTube / SoundCloud → MP3 320**, only when Soulseek has nothing usable (a lossy rip)

Don't ask for confirmation. Go straight from request to file and report what happened.

## The command

Use `tunefetch-cli` if it's on PATH (`~/.local/bin`). Otherwise run `bin/tunefetch-cli` from the
project checkout (same thing, no install needed). If neither exists, install it:
`curl -fsSL https://raw.githubusercontent.com/rogarmu8/tunefetch-cli/master/install.sh | sh`. It
asks for a Soulseek login, so let the user run it in their terminal (or pass `SOULSEEK_USERNAME` /
`SOULSEEK_PASSWORD` after `|` if they gave you one). When piped, it prints JSON on stdout; progress
goes to stderr. Pass `--json=true` to be explicit.

```bash
tunefetch-cli --url "<link>"                               # resolve the link, then fetch
tunefetch-cli --url "<link>" --artist A --title T          # link as source, your corrected names
tunefetch-cli --artist A --title T [--duration S]          # by name
tunefetch-cli "Artist - Title"                             # positional shortcut
```

What one fetch does on its own:
- Tries several Soulseek search texts: artist + title, the remixer for remixes, a version without
  accents or punctuation, and the title alone.
- Tries up to 6 candidates, skipping peers that stall.
- Falls back to the user's YouTube/SoundCloud link. If that fails (DRM, removed), it searches
  YouTube, preferring official "Artist - Topic" audio.
- Tags the file and writes one line to `downloads.log` (`OK | Artist - Title | soulseek - flac`,
  or `FAILED | Artist - Title | why`).

Options (booleans take `true`/`false`; a bare flag means true):

| option | default | meaning |
|---|---|---|
| `--duration S` | from the link | expected length; rejects other edits (±8 s). `0` turns the check off |
| `--query Q` | | Soulseek search text to try first |
| `--extend-metadata` | true | Deezer → iTunes → source page: album, date, genre, track no., ISRC, BPM, label, cover |
| `--youtube-fallback` | true | allow the YouTube/SoundCloud fallback |
| `--force` | false | replace a file that is already there (only when the user asks to upgrade/replace) |
| `--any-format` | false | accept other formats than flac/mp3 from Soulseek |
| `--log-failures` | true | write final failures to `downloads.log` |
| `--album`, `--tries 6`, `--stall 60`, `--timeout 15`, `--max-wait 900`, `--output-dir` | | |

Exit codes: `0` ok or `exists`, `2` not found / failed (or a playlist with failures), `3` slskd
unreachable, `1` other errors.

A single track gives one result object:
`{status: ok|exists|not_found|all_candidates_failed|failed, file, tier: flac|mp3-320|mp3|youtube,
from, queries, attempts, metadata: {sources, cover, album, ...}}`.
Albums, playlists and sets give `{status: ok|partial|failed, summary, tracks: [results]}`.

Other commands: `setup`, `slskd start|stop|restart|status|log`, `status`, `resolve URL` (names + length, no download), `search --artist A
--title T` (ranked candidates, no download), `tag FILE --artist A --title T [--source-url U]`,
`queue add|next|done|list|prune|run`, `log`, `failed list|add`. Full reference: [reference.md](reference.md).

## Workflow

1. **Once per session:** `tunefetch-cli status`. If it fails, see "Setup problems" below.
2. **Queue everything first.** For every user message, run `tunefetch-cli queue add "<link or
   name>" ...` with one argument per request. If a message arrives while you're busy, queue it,
   say "queued" in a few words, and **finish the current item first**. Then loop: `queue next` →
   fetch → `queue done <id>` (`--failed --note "why"` if nothing was downloaded), until `queue
   next` returns `{"status": "empty"}`. Closed requests leave the queue; the history is in
   `downloads.log` (`tunefetch-cli log`). `queue next` hands back an unfinished item first, so after
   an interruption just continue. An album or playlist is one queue item.
3. **Get the names right.** This decides whether Soulseek finds the track.
   - **Spotify:** `tunefetch-cli --url <link>` directly. Spotify's names are reliable.
   - **YouTube / SoundCloud:** first run `tunefetch-cli resolve <link>`. Titles are guesses parsed
     from the upload. Check `raw` and `uploader` and fix artist and title yourself:
     - Drop junk like "(Official Video)", "FREE DL" and channel suffixes ("- Topic", "VEVO").
     - Keep real version info: "Remix", "Edit", "Live", "(feat. X)".
     - SoundCloud uploads are often edits or bootlegs uploaded by someone else. The real artist is
       usually in the title, not in `uploader`. Example: "la nasa siempre manda cohetes -
       mercromina club rmx" → `--artist "Mercromina Club" --title "La Nasa Siempre Manda
       Cohetes (Juan Figura Remix)"`.
     - A mashup such as "Massive x Empire State" only exists on the uploader's page.

     Then run `tunefetch-cli --url <link> --artist A --title T`. The link stays the fallback
     source and cover fallback. If `duration_s` is missing (DRM pages show a 30 s preview), leave
     `--duration` out.
   - **Plain names:** parse them yourself. If one is ambiguous (only a title, a typo, a lowercase
     run-on like "757 100gecs"), use web search to find the canonical artist, title and length.
     `search --title T` also shows what exists. Only ask the user if it's truly unclear which song
     they mean.
4. **Prefer Soulseek, then fall back.** For the best quality, run the first fetch with
   `--youtube-fallback=false`. If it reports `not_found` or `all_candidates_failed`, make up to 2
   more Soulseek attempts:
   - Use `search` to see what's there, then pass `--query` with the words that appear in the
     filenames.
   - Try `--duration=0` when the upload is a different edit.
   - Use another spelling ("&" vs "and", accents, a romanised name).
   - Soulseek search is flaky. The same search can return a file once and nothing the next time,
     so one plain retry is worth it.

   After that, run it once more with the default `--youtube-fallback=true`. A track that's
   obviously SoundCloud/YouTube-only (free-download edits, bootlegs, mashups) can go straight to
   the fallback.
5. **Upgrading your own fallback:** if Soulseek turns up a copy right after a fallback rip you made
   for the same request, rerun with `--force=true --youtube-fallback=false`. The rip is only
   replaced if the download succeeds. Never `--force` files the user already had unless they ask.
6. **Report briefly**, one line per track:
   - ✅ file, quality (flac / mp3-320 / mp3 / youtube→mp3) and where the tags came from
     (deezer / itunes / source page / none).
   - ❌ what was tried and why it failed.

   Mark YouTube/SoundCloud results clearly as lossy rips, and mention any guesses you made.

## Rules

- Only download what the user asked for. One track means one track, not the album.
- Never delete anything in the output folder. `status: "exists"` means it's already downloaded:
  report that and move on.
- Don't work around a single track by editing the code. Use the flags. Do fix real bugs if you
  find one in the tool, and say so.

## Setup problems

`tunefetch-cli status` prints `config_file`. Config comes from `$TUNEFETCH_CONFIG`, then `./.env`
(only if it has tunefetch settings; `bin/tunefetch-cli` uses the checkout's), then
`~/.config/tunefetch/config.env` (written by `setup`).

Installed with `install.sh` (`SLSKD_MANAGED=true` in the config: tunefetch runs slskd itself):
- `cannot reach slskd` / `could not start slskd` (exit 3): commands start slskd on their own, so
  this means it failed. Run `tunefetch-cli slskd log` and `tunefetch-cli slskd restart`.
- `not_logged_in`: the Soulseek name is probably taken by someone else, or the password is wrong.
  Ask the user for another login, then `tunefetch-cli setup`.
- No config yet: the user has to run `tunefetch-cli setup`.

Checkout with Docker:
- `cannot reach slskd` (exit 3): in the project folder, run `mkdir -p data/slskd data/downloads
  music && docker compose up -d`, then wait about 10 s.
- `not_logged_in`: `.env` needs `SOULSEEK_USERNAME` / `SOULSEEK_PASSWORD`. Check `docker compose
  logs --tail 50 slskd`. If the name is taken by someone else, the login fails, so ask the user
  for other credentials.
- "downloaded but not found": `SLSKD_DOWNLOADS_HOST_DIR` must be the host folder that is mounted
  as `/downloads` in the container.
