<p align="center"><img src="assets/wordmark.svg" width="360" alt="tunefetch"></p>

**A link or a song name in, a tagged audio file out.** tunefetch gets the best copy it can find:
FLAC from Soulseek, then MP3 320, then any MP3, and only then YouTube or SoundCloud. Then it
tags the file with album, cover art, ISRC, BPM and label.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/rogarmu8/tunefetch-cli/master/install.sh | sh
```

Works on Linux and macOS (Windows: inside WSL), and needs nothing installed first. Rerun it to
update. At the end it runs the setup below.

## Setup

```bash
tunefetch-cli setup
```

It asks for:

- **Soulseek username and password.** No sign-up needed: pick a name nobody uses yet and it's
  registered on the first login. If the name is taken, setup says it couldn't log in; run it
  again with another one.
- **Music folder**, where tracks go (default `~/Music/tunefetch`). It's shared back on Soulseek,
  as is the custom there; to stop that, set `SOULSEEK_SHARE=false` in the config and run
  `tunefetch-cli slskd restart`. It can sort tracks into subfolders with placeholders:

  | placeholder | becomes | example folder | result |
  |---|---|---|---|
  | `%A` | artist | `~/Music/%A` | `~/Music/Daft Punk/` |
  | `%G` | genre, or `UNTAGGED` | `~/Music/%G/%A` | `~/Music/Dance/Daft Punk/` |
  | `%DD` `%MM` `%YY` `%YYYY` | download date | `~/Music/%DD-%MM-%YY` | `~/Music/14-12-26/` |

  A track already anywhere under `~/Music` counts as downloaded.

Then it downloads slskd (the Soulseek client) and starts it in the background, and downloads
ffmpeg if you don't have it. Run `setup` again any time to change your answers; your settings
are in `~/.config/tunefetch/config.env`.

## Use

```bash
tunefetch-cli "https://open.spotify.com/track/..."      # Spotify, YouTube, SoundCloud: tracks, albums, playlists
tunefetch-cli "RÜFÜS DU SOL - Innerbloom"               # or just a name
tunefetch-cli log                                       # what was downloaded, and what failed
```

```
OK     | RÜFÜS DU SOL - Innerbloom | soulseek - flac | 2026-12-14 10:12:13
FAILED | Someone - Rare Edit | not found on soulseek; youtube: no matching youtube result | 2026-12-14 10:15:01
```

Using a coding agent? Give it the skill in
[skills/tunefetch-cli/SKILL.md](skills/tunefetch-cli/SKILL.md) (for Claude Code, copy that folder
to `~/.claude/skills/`). Then paste links into the chat: it queues them, fixes up the names and
fetches each track.

## How it works

```mermaid
flowchart LR
    A[link or name] --> B[artist, title,<br/>length]
    B --> C[Soulseek<br/>FLAC › MP3 320 › MP3]
    C -->|not found| D[YouTube /<br/>SoundCloud]
    C --> E[tags + cover<br/>Deezer · iTunes]
    D --> E
    E --> F[music folder<br/>+ downloads.log]
```

Links are read for the track names (Spotify, YouTube, SoundCloud; albums and playlists become
one entry per track). Soulseek is searched with a few spellings of the name, and files must match
the title and the length. YouTube or SoundCloud is only used when Soulseek has nothing.

`tunefetch-cli --help` lists the options. The full reference is in
[reference.md](skills/tunefetch-cli/reference.md).

## License

MIT
