import json
import re
import sys
import unicodedata
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

VERSION_WORDS = {"remix", "live", "instrumental", "karaoke", "cover", "acoustic", "edit",
                 "mix", "version", "demo", "remaster", "remastered", "extended", "rework", "bootleg",
                 "sped", "slowed"}

AUDIO_EXTS = {"flac", "mp3", "opus", "m4a", "ogg", "wav", "aiff", "aif", "aac", "alac", "webm"}


class SlskdUnreachable(Exception):
    pass


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def http(url, method="GET", body=None, headers=None, timeout=30):
    h = {"User-Agent": UA}
    h.update(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return raw.decode("utf-8", "replace")


def http_json(url, timeout=20):
    try:
        return json.loads(http(url, timeout=timeout))
    except Exception as e:  # noqa: BLE001
        log(f"http: {urllib.parse.urlparse(url).netloc}: {e}")
        return None


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def tokens(s):
    return [w for w in norm(s).split() if w not in {"the", "a", "and", "feat", "ft", "featuring"}]


def strip_brackets(s):
    return re.sub(r"\s+", " ", re.sub(r"\(.*?\)|\[.*?\]", " ", s or "")).strip()


def first_artist(artist):
    return re.split(r",|&| feat\.? | ft\.? | x | vs\.? ", artist or "", flags=re.I)[0].strip()


def safe(s):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s).strip(" .") or "untitled"


def track_name(artist, title):
    return safe(f"{artist} - {title}") if artist else safe(title)


def is_url(s):
    return bool(re.match(r"^https?://", (s or "").strip(), re.I))
