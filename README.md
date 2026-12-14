<p align="center"><img src="assets/wordmark.svg" width="360" alt="tunefetch"></p>

**A link or a song name in, a tagged audio file out.** tunefetch gets the best copy it can find:
FLAC from Soulseek, then MP3 320, then any MP3, and only then YouTube or SoundCloud. Then it
tags the file with album, cover art, ISRC, BPM and label.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/rogarmu8/tunefetch-cli/master/install.sh | sh
```

Works on Linux and macOS (Windows: inside WSL), and needs nothing installed first. It asks for a
Soulseek username and password (a new name is registered on first login) and a music folder.
Rerun it to update.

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

`tunefetch-cli --help` lists the options. The full reference is in
[reference.md](skills/tunefetch-cli/reference.md).

## License

MIT
