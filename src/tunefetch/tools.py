"""External programs: yt-dlp, ffmpeg/ffprobe and a JS runtime for YouTube.

PATH copies win for ffmpeg and the JS runtime. Otherwise: yt-dlp and deno come as Python packages
with an install (pyproject.toml), and ffmpeg is downloaded once into the data dir. Lookups are cached.
"""
import functools
import importlib.util
import os
import platform
import shutil
import sys
import tempfile
import urllib.request
import zipfile

from .util import log


@functools.cache
def ytdlp():
    """Base command for yt-dlp, or None."""
    if importlib.util.find_spec("yt_dlp"):
        return [sys.executable, "-m", "yt_dlp"]
    p = shutil.which("yt-dlp")
    return [p] if p else None


# static ffmpeg + ffprobe builds (the ones the static-ffmpeg package uses), pinned to a commit
FFMPEG_ZIP = "https://github.com/zackees/ffmpeg_bins/raw/df95abcb0ce6efff710dda5ef28a2f6f1dc21493/v8.0/{}.zip"


def _ffmpeg_platform():
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if sys.platform == "darwin":
        return "darwin_arm64" if arm else "darwin"
    if sys.platform.startswith("linux"):
        return "linux_arm64" if arm else "linux"
    return None


def fetch_ffmpeg():
    """Download ffmpeg + ffprobe once into the data dir (~140 MB). Returns (ffmpeg, ffprobe) or Nones."""
    from .config import data_dir
    key = _ffmpeg_platform()
    if not key:
        return None, None
    d = os.path.join(data_dir(), "ffmpeg")
    ff, fp = os.path.join(d, key, "ffmpeg"), os.path.join(d, key, "ffprobe")
    if os.path.isfile(ff) and os.path.isfile(fp):
        return ff, fp
    log("ffmpeg: not on PATH, downloading a static build once (~140 MB)")
    os.makedirs(d, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".dl-", dir=d)
    try:
        z = os.path.join(tmp, "ffmpeg.zip")
        req = urllib.request.Request(FFMPEG_ZIP.format(key), headers={"User-Agent": "tunefetch-cli"})
        with urllib.request.urlopen(req, timeout=60) as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f)
        with zipfile.ZipFile(z) as zf:
            zf.extractall(tmp)
        out = os.path.join(tmp, "out")
        os.makedirs(out)
        for dp, _, fs in os.walk(tmp):  # the zip holds <platform>/ffmpeg and <platform>/ffprobe
            for exe in ("ffmpeg", "ffprobe"):
                if exe in fs and not os.path.exists(os.path.join(out, exe)):
                    os.replace(os.path.join(dp, exe), os.path.join(out, exe))
        for exe in ("ffmpeg", "ffprobe"):
            os.chmod(os.path.join(out, exe), 0o755)  # zipfile drops the exec bit
        shutil.rmtree(os.path.join(d, key), ignore_errors=True)
        os.replace(out, os.path.join(d, key))
    except Exception as e:  # noqa: BLE001
        log(f"ffmpeg: download failed: {e}")
        return None, None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return ff, fp


@functools.cache
def _ffmpeg_pair():
    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    return (ff, fp) if ff and fp else fetch_ffmpeg()


def ffmpeg():
    return _ffmpeg_pair()[0]


def ffprobe():
    return _ffmpeg_pair()[1]


@functools.cache
def js_runtime_args():
    """yt-dlp needs a JS runtime for YouTube and only auto-detects deno on PATH: name it explicitly."""
    for rt in ("deno", "node", "bun"):
        if shutil.which(rt):
            return ("--js-runtimes", rt)
    if importlib.util.find_spec("deno"):
        try:
            import deno
            return ("--js-runtimes", f"deno:{deno.find_deno_bin()}")
        except Exception:  # noqa: BLE001
            pass
    return ()


def ytdlp_cmd(*args, need_ffmpeg=False):
    """Full yt-dlp command line, or None when yt-dlp (or ffmpeg, if needed) is missing."""
    base = ytdlp()
    if not base:
        return None
    extra = []
    if need_ffmpeg:
        ff = ffmpeg()
        if not ff:
            return None
        extra = ["--ffmpeg-location", os.path.dirname(ff)]
    return [*base, *js_runtime_args(), *extra, *args]


def check():
    """What setup reports: which program each job uses."""
    return {"yt-dlp": " ".join(ytdlp() or []) or None, "ffmpeg": ffmpeg(), "ffprobe": ffprobe(),
            "js_runtime": (js_runtime_args() or (None, None))[1]}
