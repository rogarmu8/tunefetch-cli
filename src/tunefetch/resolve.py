"""Link -> {source, kind, name, tracks:[{artist, title, album?, duration_s?, raw?, uploader?, url?}]}."""
import html
import json
import re
import shutil
import subprocess
import urllib.parse

from .util import http, log
from .youtube import js_runtime_args

JUNK = (r"official|oficial|video|v[ií]deo ?clip|audio|lyric|letra|visuali[sz]er|hd|4k|hq|m/v|mv|"
        r"remaster(ed)?\b|free ?(dl|download)|out now|premiere")


def clean_title(t):
    t = re.sub(r"\*+[^*]*\*+", " ", t)  # **FREE DL**, *OUT NOW*
    t = re.sub(rf"[\(\[][^\)\]]*({JUNK})[^\)\]]*[\)\]]", "", t, flags=re.I)
    t = re.sub(r"\s+(free ?(dl|download)|out now)\b.*$", "", t, flags=re.I)
    t = re.sub(r"\s*\|.*$", "", t)
    return re.sub(r"\s+", " ", t).strip(" -")


def split_artist_title(raw, fallback_artist=""):
    m = re.match(r"^(.+?)\s+[-–—]\s+(.+)$", raw)
    if m:
        return m.group(1).strip(), clean_title(m.group(2))
    artist = re.sub(r"\s*-\s*Topic$|VEVO$", "", fallback_artist or "").strip()
    return artist, clean_title(raw)


def _duration(d):
    # soundcloud Go+ / DRM pages expose a 30 s preview: useless as a match length
    return round(d) if d and d > 35 else None


def ytdlp_json(url, flat=False):
    if not shutil.which("yt-dlp"):
        return None
    cmd = ["yt-dlp", *js_runtime_args(), "-J", "--flat-playlist" if flat else "--no-playlist", url]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else None


def oembed(endpoint, url):
    return json.loads(http(f"{endpoint}?format=json&url={urllib.parse.quote(url, safe='')}"))


def resolve_spotify(url):
    m = re.search(r"(track|album|playlist)[/:]([A-Za-z0-9]+)", url)
    if not m:
        raise ValueError("unsupported spotify url")
    kind, sid = m.groups()
    page = http(f"https://open.spotify.com/embed/{kind}/{sid}")
    m2 = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    e = json.loads(m2.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
    if kind == "track":
        tracks = [{"artist": ", ".join(a["name"] for a in e.get("artists", [])),
                   "title": e.get("title") or e.get("name"),
                   "duration_s": round(e.get("duration", 0) / 1000) or None}]
    else:
        tracks = [{"artist": t.get("subtitle", ""), "title": t.get("title"),
                   "album": e.get("name") if kind == "album" else None,
                   "duration_s": round(t.get("duration", 0) / 1000) or None}
                  for t in e.get("trackList", [])]
    return {"source": "spotify", "kind": kind, "name": e.get("name"), "subtitle": e.get("subtitle"),
            "tracks": tracks,
            "note": "embed pages list at most ~100 tracks for long playlists" if kind == "playlist" else None}


def _single(source, url, raw, uploader, duration):
    m = re.match(r"^(.*) by (.*?)$", raw) if source == "soundcloud" else None
    a, t = split_artist_title(m.group(1) if m else raw, uploader)
    return {"source": source, "kind": "track", "name": raw,
            "tracks": [{"artist": a, "title": t, "raw": raw, "uploader": uploader,
                        "duration_s": _duration(duration), "url": url}]}


def resolve_youtube(url):
    url = url.replace("music.youtube.com", "www.youtube.com")
    if "list=" in url and "watch?v=" not in url:
        d = ytdlp_json(url, flat=True)
        if not d:
            raise ValueError("youtube playlists need yt-dlp")
        tracks = []
        for en in d.get("entries", []):
            a, t = split_artist_title(en.get("title", ""), en.get("channel") or en.get("uploader") or "")
            tracks.append({"artist": a, "title": t, "raw": en.get("title"),
                           "duration_s": _duration(en.get("duration")),
                           "url": en.get("url") or f"https://www.youtube.com/watch?v={en.get('id')}"})
        return {"source": "youtube", "kind": "playlist", "name": d.get("title"), "tracks": tracks}
    d = ytdlp_json(url)
    if d:
        return _single("youtube", url, d.get("title", ""), d.get("channel") or d.get("uploader"), d.get("duration"))
    o = oembed("https://www.youtube.com/oembed", url)
    return _single("youtube", url, html.unescape(o["title"]), o.get("author_name", ""), None)


def resolve_soundcloud(url):
    if "/sets/" in url:
        d = ytdlp_json(url, flat=True)
        if not d:
            raise ValueError("soundcloud sets need yt-dlp")
        tracks = [{"artist": "", "title": "", "raw": en.get("title"), "url": en.get("url")}
                  for en in d.get("entries", [])]
        return {"source": "soundcloud", "kind": "playlist", "name": d.get("title"), "tracks": tracks,
                "note": "set entries carry only URLs; each one is resolved on its own"}
    try:
        o = oembed("https://soundcloud.com/oembed", url)
        raw, uploader = html.unescape(o["title"]), o.get("author_name", "")
        d = ytdlp_json(url)  # for the length; fails on DRM tracks, that's fine
        return _single("soundcloud", url, raw, uploader, (d or {}).get("duration"))
    except Exception as e:  # noqa: BLE001  (oembed 403s on some tracks: ask yt-dlp instead)
        log(f"resolve: oembed failed ({e}), trying yt-dlp")
        d = ytdlp_json(url)
        if not d:
            raise
        return _single("soundcloud", url, d.get("title", ""), d.get("uploader", ""), d.get("duration"))


def clean_url(url):
    """Drop tracking params (si, utm_*, in=, in_system_playlist) that make links look like sets."""
    u = urllib.parse.urlparse(url.strip())
    if "soundcloud" in u.netloc:
        return urllib.parse.urlunparse(u._replace(query="", fragment=""))
    if "youtu" in u.netloc:
        q = [(k, v) for k, v in urllib.parse.parse_qsl(u.query) if k in ("v", "list")]
        return urllib.parse.urlunparse(u._replace(query=urllib.parse.urlencode(q), fragment=""))
    return url.strip()


def resolve(url):
    url = clean_url(url)
    host = urllib.parse.urlparse(url).netloc.lower()
    if "spotify" in host:
        r = resolve_spotify(url)
    elif "youtu" in host:
        r = resolve_youtube(url)
    elif "soundcloud" in host:
        r = resolve_soundcloud(url)
    else:
        raise ValueError(f"unsupported host {host}")
    r["url"] = url
    return {k: v for k, v in r.items() if v is not None}
