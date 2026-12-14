"""YouTube / SoundCloud fallback via yt-dlp + ffmpeg."""
import json
import os
import re
import shutil
import subprocess

from .config import S
from .util import VERSION_WORDS, strip_brackets, tokens


def js_runtime_args():
    """YouTube needs a JS runtime for yt-dlp; yt-dlp only auto-uses deno, so pass node/bun if present."""
    for rt in ("deno", "node", "bun"):
        if shutil.which(rt):
            return ["--js-runtimes", rt]
    return []


def yt_pick(artist, title, duration):
    """Search YouTube, prefer official 'Artist - Topic' audio uploads with matching length."""
    if not shutil.which("yt-dlp"):
        return None, "yt-dlp not installed"
    q = f"{artist} - {title}" if artist else title
    p = subprocess.run(["yt-dlp", *js_runtime_args(), "-J", "--flat-playlist", f"ytsearch10:{q}"],
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        return None, p.stderr.strip()[-300:]
    t_tok = set(tokens(strip_brackets(title)))
    wanted = set(tokens(title)) & VERSION_WORDS
    best, best_key = None, None
    for e in json.loads(p.stdout).get("entries", []):
        et = set(tokens(e.get("title", "")))
        if not t_tok <= et:
            continue
        d = e.get("duration")
        # music videos run longer than the track (intros/outros): allow more slack upwards
        if duration and d and not (duration - 10 <= d <= duration + 30):
            continue
        chan = e.get("channel") or e.get("uploader") or ""
        unwanted = (et & VERSION_WORDS) - wanted
        key = (bool(unwanted), not chan.endswith(" - Topic"),
               "video" in et and "audio" not in et, abs((d or 0) - (duration or d or 0)))
        if best_key is None or key < best_key:
            best, best_key = e, key
    if not best:
        return None, "no matching youtube result"
    return best.get("url") or f"https://www.youtube.com/watch?v={best['id']}", None


def yt_download(url, name):
    if not shutil.which("yt-dlp") or not shutil.which("ffmpeg"):
        return None, "yt-dlp and ffmpeg are required for the youtube fallback"
    mp3 = ["--audio-format", "mp3", "--audio-quality", "320K"]
    fmt = {"best": ["--audio-format", "best"], "mp3": mp3, "flac": ["--audio-format", "flac"]}.get(S.yt_format, mp3)
    p = subprocess.run(["yt-dlp", *js_runtime_args(), "--no-playlist", "-f", "bestaudio/best", "-x", *fmt,
                        "--embed-metadata", "--no-progress", "-o", os.path.join(S.output_dir, f"{name}.%(ext)s"),
                        "--print", "after_move:filepath", url],
                       capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        err = p.stderr.strip()[-300:]
        if re.search(r"DRM", err):
            err = "the upload is DRM protected; search youtube instead (leave the url out of the fallback)"
        return None, err
    return p.stdout.strip().splitlines()[-1], None


def audio_info(path):
    if not shutil.which("ffprobe"):
        return {}
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                        "stream=codec_name,bit_rate:format=bit_rate,duration", "-of", "json", path],
                       capture_output=True, text=True)
    try:
        d = json.loads(p.stdout)
        st = d["streams"][0]
        br = st.get("bit_rate") or d.get("format", {}).get("bit_rate")
        dur = d.get("format", {}).get("duration")
        return {"codec": st.get("codec_name"), "bitrate": int(br) // 1000 if br else None,
                "duration_s": round(float(dur)) if dur else None}
    except Exception:  # noqa: BLE001
        return {}
