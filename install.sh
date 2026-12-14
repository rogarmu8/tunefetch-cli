#!/bin/sh
# tunefetch-cli installer (Linux, macOS). Rerun it to update.
#
#   curl -fsSL https://raw.githubusercontent.com/rogarmu8/tunefetch-cli/master/install.sh | sh
#
# Unattended:  curl ... | SOULSEEK_USERNAME=me SOULSEEK_PASSWORD=secret [TUNEFETCH_MUSIC_DIR=~/Music] sh
#
# What it does: installs uv if missing (it brings its own Python), installs tunefetch-cli with
# yt-dlp, deno and ffmpeg as one isolated tool, adds the agent skill to ~/.claude/skills if you
# use Claude Code, then runs `tunefetch-cli setup` (Soulseek login, music folder, slskd).
set -eu

REPO="${TUNEFETCH_REPO:-https://github.com/rogarmu8/tunefetch-cli}"
REF="${TUNEFETCH_REF:-master}"
RAW="https://raw.githubusercontent.com/rogarmu8/tunefetch-cli/$REF"

say() { printf '%s\n' "$*" >&2; }
die() { say "error: $*"; exit 1; }

case "$(uname -s)" in
  Linux | Darwin) ;;
  *) die "Linux and macOS only (on Windows, run this inside WSL)" ;;
esac
command -v curl > /dev/null 2>&1 || die "curl is needed"

# 1. uv: installs Python and the tool in its own environment, nothing system-wide
UV="$(command -v uv 2> /dev/null || true)"
if [ -z "$UV" ]; then
  for c in "${XDG_BIN_HOME:-}/uv" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
    [ -x "$c" ] && UV="$c" && break
  done
fi
if [ -z "$UV" ]; then
  say "==> Installing uv (https://docs.astral.sh/uv)"
  curl -LsSf https://astral.sh/uv/install.sh | sh >&2
  for c in "${XDG_BIN_HOME:-}/uv" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
    [ -x "$c" ] && UV="$c" && break
  done
  [ -n "$UV" ] || die "uv was installed but not found; open a new terminal and rerun this"
fi

# 2. tunefetch-cli + yt-dlp, deno, static-ffmpeg (always the latest commit of $REF)
say "==> Installing tunefetch-cli from $REPO ($REF)"
"$UV" tool install --force --refresh-package tunefetch-cli --reinstall-package tunefetch-cli \
  "tunefetch-cli @ git+$REPO@$REF" >&2
BIN="$("$UV" tool dir --bin)/tunefetch-cli"
[ -x "$BIN" ] || die "install finished but $BIN is missing"
"$UV" tool update-shell > /dev/null 2>&1 || true # puts the tool folder on PATH in your shell config

# 3. agent skill, for Claude Code users
if [ -d "$HOME/.claude" ]; then
  d="$HOME/.claude/skills/tunefetch-cli"
  mkdir -p "$d"
  if curl -fsSL "$RAW/skills/tunefetch-cli/SKILL.md" -o "$d/SKILL.md.tmp" &&
    curl -fsSL "$RAW/skills/tunefetch-cli/reference.md" -o "$d/reference.md.tmp"; then
    mv "$d/SKILL.md.tmp" "$d/SKILL.md" && mv "$d/reference.md.tmp" "$d/reference.md"
    say "==> Claude Code skill installed: $d"
  else
    rm -f "$d"/*.tmp
    say "    (could not download the Claude Code skill; skipping)"
  fi
fi

# 4. setup: needs a terminal for the questions, or SOULSEEK_USERNAME / SOULSEEK_PASSWORD.
#    An update (config already there) keeps the current answers.
say "==> Setting up"
CONFIG="${TUNEFETCH_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/tunefetch/config.env}"
if [ -f "$CONFIG" ] || { [ -n "${SOULSEEK_USERNAME:-}" ] && [ -n "${SOULSEEK_PASSWORD:-}" ]; }; then
  "$BIN" setup --yes ${TUNEFETCH_MUSIC_DIR:+--music-dir "$TUNEFETCH_MUSIC_DIR"} || die "setup failed (see above); rerun: tunefetch-cli setup"
elif (: < /dev/tty) 2> /dev/null; then
  "$BIN" setup < /dev/tty || die "setup failed (see above); rerun: tunefetch-cli setup"
else
  say "No terminal to ask questions in. Finish with:  tunefetch-cli setup"
fi

if ! command -v tunefetch-cli > /dev/null 2>&1; then
  say ""
  say "tunefetch-cli is in $(dirname "$BIN"). Open a new terminal so it's on your PATH."
fi
