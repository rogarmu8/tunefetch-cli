#!/usr/bin/env python3
"""soulseek-agent helper CLI. Standard library only.

Commands (every command prints JSON on stdout):
  status                       check slskd is reachable and logged in to Soulseek
  resolve URL                  Spotify / YouTube / SoundCloud link -> track list
  search --artist A --title T  search Soulseek and print ranked candidates
  get --artist A --title T     search, download the best candidate (with fallbacks),
                               move it into OUTPUT_DIR as "Artist - Title.ext".
                               If Soulseek has nothing, falls back to YouTube (yt-dlp + ffmpeg).

Quality order: FLAC  >  MP3 320 (incl. V0 ~245+)  >  any other MP3  >  YouTube best audio.
"""
import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


# ---------------------------------------------------------------- config

def load_env():
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()


def cfg(name, default=""):
    return os.environ.get(name, default)


def abspath(p):
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


SLSKD_URL = cfg("SLSKD_URL", "http://localhost:5030").rstrip("/")
OUTPUT_DIR = abspath(cfg("OUTPUT_DIR", "music"))
DOWNLOADS_DIR = abspath(cfg("SLSKD_DOWNLOADS_HOST_DIR", "data/downloads"))


def out(obj, code=0):
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- http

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


class Slskd:
    def __init__(self):
        self.headers = {}
        key = cfg("SLSKD_API_KEY")
        if key:
            self.headers["X-API-Key"] = key
        else:
            try:
                tok = json.loads(http(f"{SLSKD_URL}/api/v0/session", "POST", {
                    "username": cfg("SLSKD_WEB_USER", "slskd"),
                    "password": cfg("SLSKD_WEB_PASS", "slskd"),
                }))["token"]
            except urllib.error.URLError as e:
                out({"status": "error", "error": f"cannot reach slskd at {SLSKD_URL}: {e}",
                     "hint": "run: docker compose up -d"}, 3)
            self.headers["Authorization"] = f"Bearer {tok}"

    def call(self, path, method="GET", body=None):
        raw = http(f"{SLSKD_URL}/api/v0{path}", method, body, self.headers)
        return json.loads(raw) if raw.strip() else None


# ---------------------------------------------------------------- resolve

def clean_title(t):
    t = re.sub(r"[\(\[][^\)\]]*(official|oficial|video|audio|lyric|letra|visuali[sz]er|hd|4k|remaster(ed)?\b|hq|m/v|mv)[^\)\]]*[\)\]]", "", t, flags=re.I)
    t = re.sub(r"\s*\|.*$", "", t)
    return re.sub(r"\s+", " ", t).strip(" -")


def split_artist_title(raw, fallback_artist=""):
    m = re.match(r"^(.+?)\s+[-–—]\s+(.+)$", raw)
    if m:
        return m.group(1).strip(), clean_title(m.group(2))
    artist = re.sub(r"\s*-\s*Topic$|VEVO$", "", fallback_artist).strip()
    return artist, clean_title(raw)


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
    return {"source": "spotify", "kind": kind, "name": e.get("name"),
            "subtitle": e.get("subtitle"), "tracks": tracks,
            "note": "embed pages list at most ~100 tracks for long playlists" if kind == "playlist" else None}


def oembed(endpoint, url):
    return json.loads(http(f"{endpoint}?format=json&url={urllib.parse.quote(url, safe='')}"))


def ytdlp_flat(url):
    if not shutil.which("yt-dlp"):
        return None
    p = subprocess.run(["yt-dlp", "-J", "--flat-playlist", url], capture_output=True, text=True, timeout=120)
    return json.loads(p.stdout) if p.returncode == 0 else None


def resolve_youtube(url):
    url = url.replace("music.youtube.com", "www.youtube.com")
    if "list=" in url and "watch?v=" not in url:
        d = ytdlp_flat(url)
        if not d:
            raise ValueError("youtube playlists need yt-dlp installed (pip install yt-dlp)")
        tracks = []
        for en in d.get("entries", []):
            a, t = split_artist_title(en.get("title", ""), en.get("channel") or en.get("uploader") or "")
            tracks.append({"artist": a, "title": t, "raw": en.get("title"), "duration_s": en.get("duration")})
        return {"source": "youtube", "kind": "playlist", "name": d.get("title"), "tracks": tracks}
    o = oembed("https://www.youtube.com/oembed", url)
    a, t = split_artist_title(html.unescape(o["title"]), o.get("author_name", ""))
    return {"source": "youtube", "kind": "track", "name": o["title"],
            "tracks": [{"artist": a, "title": t, "raw": o["title"], "uploader": o.get("author_name")}]}


def resolve_soundcloud(url):
    if "/sets/" in url:
        d = ytdlp_flat(url)
        if not d:
            raise ValueError("soundcloud sets need yt-dlp installed (pip install yt-dlp)")
        tracks = [{"artist": "", "title": "", "raw": en.get("title") or en.get("url")} for en in d.get("entries", [])]
        return {"source": "soundcloud", "kind": "playlist", "name": d.get("title"), "tracks": tracks,
                "note": "flat set entries may only carry URLs; resolve each one individually"}
    o = oembed("https://soundcloud.com/oembed", url)
    raw = html.unescape(o["title"])
    author = o.get("author_name", "")
    m = re.match(r"^(.*) by (.*?)$", raw)
    track_part = m.group(1) if m else raw
    a, t = split_artist_title(track_part, author)
    return {"source": "soundcloud", "kind": "track", "name": raw,
            "tracks": [{"artist": a, "title": t, "raw": raw, "uploader": author}]}


def cmd_resolve(args):
    u = args.url.strip()
    host = urllib.parse.urlparse(u).netloc.lower()
    try:
        if "spotify" in host:
            r = resolve_spotify(u)
        elif "youtu" in host:
            r = resolve_youtube(u)
        elif "soundcloud" in host:
            r = resolve_soundcloud(u)
        else:
            out({"status": "error", "error": f"unsupported host {host}"}, 1)
    except Exception as e:  # noqa: BLE001
        out({"status": "error", "error": str(e)}, 1)
    out({k: v for k, v in r.items() if v is not None})


# ---------------------------------------------------------------- matching

VERSION_WORDS = {"remix", "live", "instrumental", "karaoke", "cover", "acoustic", "edit",
                 "mix", "version", "demo", "remaster", "remastered", "extended", "rework", "bootleg", "sped", "slowed"}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def tokens(s):
    return [w for w in norm(s).split() if w not in {"the", "a", "and", "feat", "ft", "featuring"}]


def quality(f):
    ext = (f.get("extension") or os.path.splitext(f.get("filename", ""))[1].lstrip(".")).lower()
    br = f.get("bitRate")
    if not br and f.get("length"):
        br = int(f["size"] * 8 / f["length"] / 1000)
    if ext == "flac":
        return 0, "flac", br
    if ext == "mp3":
        return (1 if br and br >= 245 else 2), "mp3", br
    return None, ext, br


def rank(responses, artist, title, duration=None, allow_any=False):
    core = re.sub(r"\(.*?\)|\[.*?\]", " ", title)
    t_tok = tokens(core) or tokens(title)
    a_tok = tokens(re.split(r",| feat\.? | ft\.? ", artist, flags=re.I)[0])
    wanted_versions = set(tokens(title)) & VERSION_WORDS
    cands = []
    for r in responses:
        for f in r.get("files", []):
            if f.get("isLocked"):
                continue
            tier, ext, br = quality(f)
            if tier is None and not allow_any:
                continue
            path = f["filename"].replace("\\", "/")
            base_tok = set(tokens(os.path.basename(path)))
            path_tok = set(tokens(path))
            t_cov = sum(w in base_tok for w in t_tok) / max(len(t_tok), 1)
            a_cov = sum(w in path_tok for w in a_tok) / max(len(a_tok), 1) if a_tok else 1.0
            if t_cov < 1.0 or a_cov < 0.5:
                continue
            unwanted = (base_tok & VERSION_WORDS) - wanted_versions
            if duration and f.get("length") and abs(f["length"] - duration) > 8:
                continue
            cands.append({
                "username": r["username"], "filename": f["filename"], "size": f["size"],
                "ext": ext, "bitrate": br, "length": f.get("length"),
                "bitDepth": f.get("bitDepth"), "sampleRate": f.get("sampleRate"),
                "freeSlot": r.get("hasFreeUploadSlot"), "queue": r.get("queueLength"),
                "speed": r.get("uploadSpeed"),
                "_key": (bool(unwanted), tier if tier is not None else 9, -a_cov,
                         0 if r.get("hasFreeUploadSlot") else 1, r.get("queueLength") or 0,
                         -(r.get("uploadSpeed") or 0)),
            })
    cands.sort(key=lambda c: c["_key"])
    for c in cands:
        c["tier"] = ["flac", "mp3-320", "mp3"][c["_key"][1]] if c["_key"][1] < 3 else c["ext"]
        c["version_mismatch"] = c["_key"][0]
        del c["_key"]
    return cands


# ---------------------------------------------------------------- search / download

def do_search(s, query, timeout_s):
    sid = str(uuid.uuid4())
    s.call("/searches", "POST", {"id": sid, "searchText": query, "searchTimeout": timeout_s * 1000,
                                 "responseLimit": 200, "fileLimit": 20000, "filterResponses": True})
    deadline = time.time() + timeout_s + 15
    while time.time() < deadline:
        time.sleep(2)
        st = s.call(f"/searches/{sid}")
        if st and st.get("isComplete"):
            break
    responses = s.call(f"/searches/{sid}/responses") or []
    try:
        s.call(f"/searches/{sid}", "DELETE")
    except Exception:  # noqa: BLE001
        pass
    return responses


def queries_for(artist, title, query):
    if query:
        return [query]
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", title)
    t = re.sub(r"\s+", " ", t).strip()
    first_artist = re.split(r",|&| feat\.? | ft\.? | x ", artist, flags=re.I)[0].strip()
    qs = [f"{first_artist} {t}".strip(), f"{first_artist} {title}".strip()]
    return list(dict.fromkeys(q for q in qs if q))


def cmd_search(args):
    s = Slskd()
    allc = []
    for q in queries_for(args.artist, args.title, args.query):
        log(f"searching: {q}")
        allc = rank(do_search(s, q, args.timeout), args.artist, args.title, args.duration, args.any_format)
        if allc:
            break
    out({"status": "ok" if allc else "not_found", "count": len(allc), "candidates": allc[: args.limit]})


def find_transfer(s, username, filename):
    d = s.call(f"/transfers/downloads/{urllib.parse.quote(username)}")
    for dr in (d or {}).get("directories", []):
        for f in dr.get("files", []):
            if f.get("filename") == filename:
                return f
    return None


def locate_local(filename, since):
    base = filename.replace("\\", "/").split("/")[-1]
    best = None
    for dp, _, fs in os.walk(DOWNLOADS_DIR):
        for f in fs:
            if f == base or (f.startswith(os.path.splitext(base)[0]) and f.endswith(os.path.splitext(base)[1])):
                p = os.path.join(dp, f)
                if os.path.getmtime(p) >= since - 5 and (not best or os.path.getmtime(p) > os.path.getmtime(best)):
                    best = p
    return best


def safe(s):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s).strip(" .") or "untitled"


def try_download(s, c, stall_s, max_s):
    start = time.time()
    s.call(f"/transfers/downloads/{urllib.parse.quote(c['username'])}", "POST",
           [{"filename": c["filename"], "size": c["size"]}])
    last_bytes, last_change = -1, time.time()
    while time.time() - start < max_s:
        time.sleep(3)
        t = find_transfer(s, c["username"], c["filename"])
        if not t:
            continue
        state = t.get("state", "")
        if "Succeeded" in state:
            return "ok", t
        if state.startswith("Completed"):
            return state, t
        b = t.get("bytesTransferred") or 0
        if b != last_bytes:
            last_bytes, last_change = b, time.time()
            log(f"  {state} {t.get('percentComplete', 0):.0f}%")
        elif time.time() - last_change > stall_s:
            cancel(s, c, t)
            return f"stalled ({state})", t
    t = find_transfer(s, c["username"], c["filename"])
    cancel(s, c, t)
    return "timeout", t


def cancel(s, c, t):
    if t and t.get("id"):
        try:
            s.call(f"/transfers/downloads/{urllib.parse.quote(c['username'])}/{t['id']}?remove=true", "DELETE")
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- youtube fallback

YT_FORMAT = cfg("YT_FORMAT", "mp3").lower()  # mp3 = MP3 320 (rekordbox-safe) | best = original stream (opus), no re-encode | flac


def yt_pick(artist, title, duration):
    """Search YouTube, prefer official 'Artist - Topic' audio uploads with matching length."""
    q = f"{artist} - {title}" if artist else title
    p = subprocess.run(["yt-dlp", "-J", "--flat-playlist", f"ytsearch10:{q}"],
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        return None, p.stderr.strip()[-300:]
    t_tok = set(tokens(re.sub(r"\(.*?\)|\[.*?\]", " ", title)))
    wanted = set(tokens(title)) & VERSION_WORDS
    best, best_key = None, None
    for e in json.loads(p.stdout).get("entries", []):
        et = set(tokens(e.get("title", "")))
        if not t_tok <= et:
            continue
        d = e.get("duration")
        if duration and d and abs(d - duration) > 10:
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


def js_runtime_args():
    """YouTube needs a JS runtime for yt-dlp; yt-dlp only auto-uses deno, so pass node/bun if present."""
    for rt in ("deno", "node", "bun"):
        if shutil.which(rt):
            return ["--js-runtimes", rt]
    return []


def yt_download(url, name):
    if not shutil.which("yt-dlp") or not shutil.which("ffmpeg"):
        return None, "yt-dlp and ffmpeg are required for the youtube fallback"
    fmt = {"best": ["--audio-format", "best"],
           "mp3": ["--audio-format", "mp3", "--audio-quality", "320K"],
           "flac": ["--audio-format", "flac"]}.get(YT_FORMAT, ["--audio-format", "mp3", "--audio-quality", "320K"])
    p = subprocess.run(["yt-dlp", *js_runtime_args(), "--no-playlist", "-f", "bestaudio/best", "-x", *fmt,
                        "--embed-metadata", "--no-progress", "-o",
                        os.path.join(OUTPUT_DIR, f"{name}.%(ext)s"),
                        "--print", "after_move:filepath", url],
                       capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        return None, p.stderr.strip()[-300:]
    path = p.stdout.strip().splitlines()[-1]
    return path, None


def audio_info(path):
    if not shutil.which("ffprobe"):
        return {}
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                        "stream=codec_name,bit_rate,sample_rate:format=bit_rate", "-of", "json", path],
                       capture_output=True, text=True)
    try:
        d = json.loads(p.stdout)
        st = d["streams"][0]
        br = st.get("bit_rate") or d.get("format", {}).get("bit_rate")
        return {"codec": st.get("codec_name"), "bitrate": int(br) // 1000 if br else None}
    except Exception:  # noqa: BLE001
        return {}


def youtube_fallback(args, reason, attempts):
    if args.no_youtube:
        out({"status": reason, "artist": args.artist, "title": args.title, "attempts": attempts,
             "hint": "retry with --query using fewer/different words; drop --no-youtube to allow the youtube fallback"}, 2)
    log(f"soulseek: {reason} -> youtube fallback")
    url, err = args.source_url, None
    if not url or not re.search(r"youtu|soundcloud", urllib.parse.urlparse(url).netloc):
        url, err = yt_pick(args.artist, args.title, args.duration)
    if not url:
        out({"status": "not_found", "soulseek": reason, "youtube": err, "attempts": attempts}, 2)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    name = safe(f"{args.artist} - {args.title}") if args.artist else safe(args.title)
    old = existing_file(name)  # only set with --force; yt-dlp would otherwise skip or clash
    log(f"youtube: {url}")
    if old:
        os.rename(old, old + ".old")
    path, err = yt_download(url, name)
    if old:
        if path:
            os.remove(old + ".old")
        else:
            os.rename(old + ".old", old)
    if not path:
        out({"status": "failed", "soulseek": reason, "youtube": err, "attempts": attempts}, 2)
    info = audio_info(path)
    out({"status": "ok", "file": path, "tier": "youtube", "from": url, "soulseek": reason,
         **info, "attempts": attempts})


AUDIO_EXTS = {"flac", "mp3", "opus", "m4a", "ogg", "wav", "aiff", "aif", "aac", "alac", "webm"}


def existing_file(name):
    """Return a file in OUTPUT_DIR named `name.<audio ext>`, if any (case-insensitive)."""
    if not os.path.isdir(OUTPUT_DIR):
        return None
    low = name.lower()
    for f in os.listdir(OUTPUT_DIR):
        stem, ext = os.path.splitext(f)
        if stem.lower() == low and ext.lstrip(".").lower() in AUDIO_EXTS:
            return os.path.join(OUTPUT_DIR, f)
    return None


def cmd_get(args):
    name = safe(f"{args.artist} - {args.title}") if args.artist else safe(args.title)
    found = existing_file(name)
    if found and not args.force:
        out({"status": "exists", "file": found,
             "hint": "already in the output folder; pass --force to download again and replace it"})
    s = Slskd()
    cands, used_q = [], None
    for q in queries_for(args.artist, args.title, args.query):
        log(f"searching: {q}")
        cands = rank(do_search(s, q, args.timeout), args.artist, args.title, args.duration, args.any_format)
        if cands:
            used_q = q
            break
    if not cands:
        youtube_fallback(args, "not_found", [])
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    attempts = []
    for c in cands[: args.tries]:
        log(f"trying [{c['tier']}] {c['username']}: {c['filename']}")
        since = time.time()
        status, _ = try_download(s, c, args.stall, args.max_wait)
        attempts.append({"username": c["username"], "filename": c["filename"], "tier": c["tier"], "result": status})
        if status != "ok":
            continue
        src = None
        for _ in range(10):
            src = locate_local(c["filename"], since)
            if src:
                break
            time.sleep(1)
        if not src:
            out({"status": "error", "error": "download succeeded but file not found on disk",
                 "downloads_dir": DOWNLOADS_DIR, "attempts": attempts}, 1)
        dest = os.path.join(OUTPUT_DIR, f"{name}.{c['ext']}")
        if found:  # --force: replace the old copy, whatever its format
            os.remove(found)
        shutil.move(src, dest)
        try:
            os.rmdir(os.path.dirname(src))
        except OSError:
            pass
        out({"status": "ok", "file": dest, "tier": c["tier"], "bitrate": c["bitrate"],
             "from": c["username"], "query": used_q, "attempts": attempts})
    youtube_fallback(args, "all_candidates_failed", attempts)


def cmd_status(args):
    s = Slskd()
    try:
        srv = s.call("/server")
    except Exception as e:  # noqa: BLE001
        out({"status": "error", "error": str(e)}, 1)
    ok = bool(srv and srv.get("isLoggedIn"))
    out({"status": "ok" if ok else "not_logged_in", "server": srv,
         "output_dir": OUTPUT_DIR, "downloads_dir": DOWNLOADS_DIR}, 0 if ok else 1)


# ---------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status").set_defaults(fn=cmd_status)

    r = sub.add_parser("resolve")
    r.add_argument("url")
    r.set_defaults(fn=cmd_resolve)

    for name, fn in (("search", cmd_search), ("get", cmd_get)):
        x = sub.add_parser(name)
        x.add_argument("--artist", default="")
        x.add_argument("--title", required=True)
        x.add_argument("--duration", type=int, help="expected length in seconds (rejects files off by >8s)")
        x.add_argument("--query", help="override the Soulseek search text")
        x.add_argument("--timeout", type=int, default=15, help="search duration in seconds")
        x.add_argument("--any-format", action="store_true", help="also accept non flac/mp3 files as last resort")
        if name == "search":
            x.add_argument("--limit", type=int, default=15)
        else:
            x.add_argument("--tries", type=int, default=6, help="candidates to try before giving up")
            x.add_argument("--stall", type=int, default=60, help="give up on a peer after N s without progress")
            x.add_argument("--max-wait", type=int, default=900, help="max seconds per download attempt")
            x.add_argument("--no-youtube", action="store_true", help="soulseek only, skip the youtube fallback")
            x.add_argument("--source-url", help="original youtube/soundcloud link, used directly by the fallback")
            x.add_argument("--force", action="store_true", help="re-download even if Artist - Title already exists")
        x.set_defaults(fn=fn)

    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
