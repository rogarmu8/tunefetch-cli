# tunefetch-cli

Give it a Spotify, YouTube or SoundCloud link, or just a song name, and you get a tagged audio
file. It tries **FLAC** from Soulseek first, then **MP3 320**, then any MP3. Only when Soulseek
has nothing does it fall back to YouTube/SoundCloud (converted to MP3 320, rekordbox-friendly).
It then looks the track up on Deezer / iTunes and writes the album, date, genre, track number,
ISRC, BPM, label and cover art.

It works on its own as a CLI, and it ships with an [agent skill](skills/tunefetch-cli/SKILL.md),
so coding agents (Claude Code, T3 Code, Codex, ...) can take links you paste and fetch them.

```bash
tunefetch-cli --url "https://open.spotify.com/track/..."
tunefetch-cli --url "https://soundcloud.com/..." --artist "Real Artist" --title "Track (X Remix)"
tunefetch-cli --title "Innerbloom" --artist "RÜFÜS DU SOL"
tunefetch-cli "Space 92 - Dimension" --extend-metadata=false --youtube-fallback=false
```

## Install

You need Docker, Python ≥ 3.10, `yt-dlp`, `ffmpeg`, and a JS runtime for YouTube (`deno` or
`node`). On Arch: `sudo pacman -S yt-dlp ffmpeg deno`.

```bash
git clone https://github.com/rogarmu8/tunefetch-cli && cd tunefetch-cli
cp .env.example .env          # set SOULSEEK_USERNAME / SOULSEEK_PASSWORD (new names auto-register)
mkdir -p data/slskd data/downloads music
docker compose up -d          # slskd, the Soulseek client (web UI: http://localhost:5030)
bin/tunefetch-cli status      # should say "ok"
```

To use it as a command, either link the checkout's launcher, which uses this folder's `.env`,
`music/`, queue and failure log:

```bash
ln -s "$PWD/bin/tunefetch-cli" ~/.local/bin/tunefetch-cli
```

or install it with `pipx install .` / `uv tool install .`. In that case put the config in
`~/.config/tunefetch/config.env` or `./.env`, or point `TUNEFETCH_CONFIG` at it.

## Usage

```
tunefetch-cli [request] [--url URL] [--title T] [--artist A] [options]
tunefetch-cli status | resolve URL | search ... | tag FILE ... | queue ... | failed ...
```

| option | default | |
|---|---|---|
| `--url` | | Spotify / YouTube / SoundCloud track, album, playlist or set |
| `--title`, `--artist`, `--album` | | names. With `--url`, they replace the names parsed from the link |
| `--duration S` | from the link | rejects other edits (±8 s). `0` turns the check off |
| `--query Q` | | Soulseek search text to try first |
| `--extend-metadata` | `true` | tags + cover from Deezer / iTunes / the source page |
| `--youtube-fallback` | `true` | use YouTube/SoundCloud when Soulseek has nothing |
| `--force` | `false` | replace a file that is already there |
| `--any-format` | `false` | accept other formats than flac/mp3 |
| `--log-failures` | `true` | append final failures to `failed.log` |
| `--output-dir` | `music/` | |
| `--json` | auto | JSON on stdout (default when piped), short lines on a terminal |
| `--tries 6`, `--stall 60`, `--timeout 15`, `--max-wait 900` | | Soulseek tuning |

Booleans accept `true/false`, `yes/no` or `1/0`, and a bare flag means `true`. Exit codes: `0`
ok or already there, `2` not found / failed, `3` slskd unreachable.

- **Queue:** `tunefetch-cli queue add "<link>" "Artist - Title" ...` adds requests, and
  `tunefetch-cli queue run` works through them unattended. Agents use `queue next` / `queue done`
  and check the names themselves.
- **Failures:** tracks that couldn't be found anywhere go to `failed.log` (`tunefetch-cli failed
  list`). They're dropped from it once they're downloaded.
- **Retagging:** `tunefetch-cli tag FILE --artist A --title T` looks up and rewrites the tags of an
  existing file.

Full reference: [skills/tunefetch-cli/reference.md](skills/tunefetch-cli/reference.md).

## How it works

```mermaid
flowchart TD
    A[link or name] --> B{what is it?}
    B -->|Spotify| C[resolve: embed page<br/>track / album / playlist]
    B -->|YouTube / SoundCloud| D[resolve: yt-dlp / oEmbed<br/>names parsed from the upload]
    B -->|name| E[Artist - Title]
    C --> F[tracks: artist, title, length]
    D --> F
    E --> F
    F --> G[Soulseek via slskd<br/>query variants: artist+title, remixer, no accents, title only]
    G --> H[filter: title words, artist, length ±8s<br/>rank: FLAC > MP3 320 > MP3, free slot, queue, speed]
    H --> I[download, next candidate on stall, up to 6]
    I -->|ok| Z[music/Artist - Title.ext]
    I -->|nothing| K[the user's YouTube/SoundCloud link<br/>or a YouTube search preferring Topic audio]
    K -->|ok| Z
    K -->|nothing| X[failed.log]
    Z --> T[tags: Deezer → iTunes → source page<br/>album, date, genre, ISRC, BPM, label, cover]
```

## Development

```bash
python3 -m unittest discover -s tests     # offline tests
bin/tunefetch-cli --title T --artist A --output-dir /tmp/x   # try changes without touching music/
```

## License

MIT. See [LICENSE](LICENSE).
