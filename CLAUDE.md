# tunefetch-cli

A CLI that turns a link (Spotify, YouTube, YouTube Music, SoundCloud) or a song name into a
tagged audio file. It tries Soulseek through slskd first (FLAC > MP3 320 > MP3), then falls back
to YouTube/SoundCloud, then tags the file from Deezer, iTunes or the source page.

## When the user pastes links or song names

Fetch them. Follow the **tunefetch-cli skill** in [skills/tunefetch-cli/SKILL.md](skills/tunefetch-cli/SKILL.md)
(also linked as `.claude/skills/tunefetch-cli`): queue every request, get the names right, prefer
Soulseek, and report one line per track. Run `bin/tunefetch-cli` from this checkout, or
`tunefetch-cli` if it's installed. Don't ask for confirmation.

## Working on the code

- `src/tunefetch/`: `cli.py` (argparse, output), `pipeline.py` (request → tracks → Soulseek →
  fallback → tags), `soulseek.py` (slskd API, ranking, query variants), `resolve.py` (links),
  `youtube.py` (yt-dlp), `metadata.py` (Deezer/iTunes/source page, ffmpeg tagging), `store.py`
  (queue.jsonl, downloads.log), `config.py` (env / config file), `tools.py` (finds or fetches yt-dlp,
  ffmpeg, the JS runtime), `slskd_local.py` (the slskd that setup installs and starts),
  `setup_wizard.py` (`tunefetch-cli setup`). `install.sh` is the one-line installer (uv tool).
- Standard library only in the code. The only package dependencies are yt-dlp and deno (programs
  shipped as Python packages); everything must still work from a checkout with PATH copies instead.
  slskd runs managed (downloaded by setup) or in docker compose.
- Tests: `python3 -m unittest discover -s tests` (offline). Check real runs with
  `--output-dir <scratch dir>` so `music/` stays untouched.
- Keep stdout as JSON when piped, since agents parse it. Progress goes to stderr.
- When you change flags or behaviour, update the skill (`SKILL.md`, `reference.md`) and the README too.
- Never delete anything in `music/`.
