"""Metadata enrichment: Deezer, then iTunes, then the source page (yt-dlp); written with ffmpeg."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
import uuid

from . import tools
from .util import UA, VERSION_WORDS, http_json, log, tokens


def same_track(artist, title, duration, c_artist, c_title, c_dur, tol=8):
    """Is the catalog entry (c_*) the track we have? Strict on title words and version words."""
    base = set(tokens(re.sub(r"\(.*?\)|\[.*?\]", " ", title)))
    ct = set(tokens(c_title))
    if not base or not base <= ct | set(tokens(c_artist)):
        return False
    if (set(tokens(title)) & VERSION_WORDS) != (ct & VERSION_WORDS):
        return False  # remix vs original, live vs studio...
    if artist and not set(tokens(artist)) & set(tokens(c_artist) + tokens(c_title)):
        return False
    if duration and c_dur and abs(duration - c_dur) > tol:
        return False
    return True


def meta_deezer(artist, title, duration, tol=8):
    q = f'artist:"{artist}" track:"{title}"' if artist else title
    plain = re.sub(r"[()\[\]]", " ", title)
    for query in (q, f"{artist} {plain}"):
        d = http_json("https://api.deezer.com/search?limit=15&q=" + urllib.parse.quote(query))
        for e in (d or {}).get("data", []):
            if not same_track(artist, title, duration, e["artist"]["name"], e["title"], e.get("duration"), tol):
                continue
            t = http_json(f"https://api.deezer.com/track/{e['id']}") or {}
            al = http_json(f"https://api.deezer.com/album/{e['album']['id']}") or {}
            genres = [g["name"] for g in (al.get("genres") or {}).get("data", [])]
            return {"source": f"deezer:{e['id']}", "album": e["album"].get("title"),
                    "album_artist": (al.get("artist") or {}).get("name"),
                    "date": t.get("release_date") or al.get("release_date"),
                    "track": t.get("track_position"), "tracks": al.get("nb_tracks"),
                    "disc": t.get("disk_number"), "isrc": t.get("isrc"),
                    "bpm": round(t["bpm"]) if t.get("bpm") else None,
                    "label": al.get("label"), "genre": genres[0] if genres else None,
                    "cover": al.get("cover_xl") or e["album"].get("cover_xl")}
    return None


def meta_itunes(artist, title, duration, tol=8):
    term = urllib.parse.quote(f"{artist} {title}".strip())
    d = http_json(f"https://itunes.apple.com/search?media=music&entity=song&limit=15&term={term}")
    for e in (d or {}).get("results", []):
        dur = round(e["trackTimeMillis"] / 1000) if e.get("trackTimeMillis") else None
        if not same_track(artist, title, duration, e.get("artistName", ""), e.get("trackName", ""), dur, tol):
            continue
        art = e.get("artworkUrl100") or ""
        return {"source": f"itunes:{e.get('trackId')}", "album": e.get("collectionName"),
                "album_artist": e.get("collectionArtistName") or e.get("artistName"),
                "date": (e.get("releaseDate") or "")[:10] or None,
                "track": e.get("trackNumber"), "tracks": e.get("trackCount"), "disc": e.get("discNumber"),
                "genre": e.get("primaryGenreName"), "label": None,
                "cover": art.replace("100x100bb", "1200x1200bb") if art else None}
    return None


def meta_source(url):
    """For uploads no catalog knows (SoundCloud edits, YouTube-only tracks): use the page itself."""
    cmd = tools.ytdlp_cmd("-J", "--no-playlist", url) if url else None
    if not cmd:
        return None
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        return None
    e = json.loads(p.stdout)
    thumbs = [t for t in e.get("thumbnails") or [] if t.get("url")]
    # soundcloud: "original" artwork first; otherwise the biggest one
    thumbs.sort(key=lambda t: (t.get("id") == "original", t.get("width") or 0, t.get("preference") or 0))
    ud = e.get("upload_date") or ""
    genre = e.get("genre") or ((e.get("genres") or [None])[0])
    return {"source": url, "date": f"{ud[:4]}-{ud[4:6]}-{ud[6:]}" if len(ud) == 8 else None,
            "genre": genre,
            # several sizes, biggest first: soundcloud's "original" 404s on some old uploads
            "cover": [t["url"] for t in reversed(thumbs[-3:])] or [e.get("thumbnail")]}


def file_genre(path):
    """The genre tag already in the file (e.g. from Soulseek or yt-dlp), or None."""
    if not tools.ffprobe():
        return None
    p = subprocess.run([tools.ffprobe(), "-v", "error", "-show_entries", "format_tags=genre",
                        "-of", "default=nw=1:nk=1", path], capture_output=True, text=True)
    return p.stdout.strip().splitlines()[0] if p.stdout.strip() else None


def has_cover(path):
    p = subprocess.run([tools.ffprobe(), "-v", "error", "-select_streams", "v", "-show_entries",
                        "stream=index", "-of", "csv=p=0", path], capture_output=True, text=True)
    return bool(p.stdout.strip())


def fetch_cover(url, dest_dir):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
    except Exception as e:  # noqa: BLE001
        log(f"metadata: cover download failed: {e}")
        return None
    if data[:3] == b"\xff\xd8\xff":
        ext = "jpg"
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        ext = "png"
    else:  # webp etc.: convert, since ID3/FLAC pictures should be jpg/png
        raw = os.path.join(dest_dir, "cover.src")
        open(raw, "wb").write(data)
        out_p = os.path.join(dest_dir, "cover.jpg")
        r = subprocess.run([tools.ffmpeg(), "-v", "error", "-y", "-i", raw, out_p], capture_output=True)
        return out_p if r.returncode == 0 else None
    path = os.path.join(dest_dir, f"cover.{ext}")
    open(path, "wb").write(data)
    return path


def write_tags(path, tags, cover):
    """Rewrite the file with new tags (and cover) via ffmpeg, stream copy, atomic replace."""
    ext = os.path.splitext(path)[1].lower()
    mp3 = ext == ".mp3"
    keys = {"isrc": "TSRC" if mp3 else "ISRC", "bpm": "TBPM" if mp3 else "BPM",
            "label": "publisher" if mp3 else "LABEL"}
    can_pic = ext in (".mp3", ".flac", ".m4a")
    tmp = os.path.join(os.path.dirname(path), f".tagging-{uuid.uuid4().hex}{ext}")
    cmd = [tools.ffmpeg(), "-v", "error", "-y", "-i", path]
    if cover and can_pic:
        cmd += ["-i", cover, "-map", "0:a", "-map", "1:0", "-disposition:v", "attached_pic",
                "-metadata:s:v", "title=Album cover", "-metadata:s:v", "comment=Cover (front)"]
    else:
        cmd += ["-map", "0"]
    cmd += ["-c", "copy", "-map_metadata", "0"]
    for k, v in tags.items():
        if v not in (None, ""):
            cmd += ["-metadata", f"{keys.get(k, k)}={v}"]
    for k in ("description", "synopsis"):  # yt-dlp dumps whole video descriptions/lyrics here
        cmd += ["-metadata", f"{k}="]
    if mp3:
        cmd += ["-id3v2_version", "3", "-write_id3v1", "1"]
    p = subprocess.run(cmd + [tmp], capture_output=True, text=True)
    if p.returncode != 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        return p.stderr.strip()[-300:]
    os.replace(tmp, path)
    return None


def enrich(path, artist, title, duration=None, album=None, source_url=None):
    """Look the track up (Deezer, iTunes, then the source page) and tag the file. Never fatal."""
    if not tools.ffmpeg() or not tools.ffprobe():
        return {"tagged": False, "error": "ffmpeg not found"}
    try:
        tol = 8
        if not duration:  # measured from the file: music-video rips carry intros/outros, be looser
            tol = 25
            p = subprocess.run([tools.ffprobe(), "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", path], capture_output=True, text=True)
            duration = round(float(p.stdout.strip())) if p.stdout.strip() else None
        log("metadata: looking up deezer / itunes")
        dz = meta_deezer(artist, title, duration, tol)
        it = meta_itunes(artist, title, duration, tol)
        src = meta_source(source_url) if not (dz or it) or not has_cover(path) else None
        found = [m for m in (dz, it, src) if m]
        merged = {}
        for m in found:  # earlier sources win, later ones fill gaps
            for k, v in m.items():
                if v not in (None, "") and k not in merged:
                    merged[k] = v
        tags = {"artist": artist, "title": title}
        if album or merged.get("album"):
            tags["album"] = album or merged["album"]
        for k in ("album_artist", "date", "genre", "isrc", "bpm", "label"):
            tags[k] = merged.get(k)
        if merged.get("track"):
            tags["track"] = f"{merged['track']}/{merged['tracks']}" if merged.get("tracks") else merged["track"]
        if merged.get("disc"):
            tags["disc"] = merged["disc"]
        if source_url:
            tags["comment"] = source_url
        cover = None
        tmpdir = tempfile.mkdtemp(prefix="tunefetch-cover-")
        try:
            if merged.get("cover") and (dz or it or not has_cover(path)):
                urls = merged["cover"] if isinstance(merged["cover"], list) else [merged["cover"]]
                for u in filter(None, urls):
                    cover = fetch_cover(u, tmpdir)
                    if cover:
                        break
            err = write_tags(path, tags, cover)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        res = {"tagged": err is None, "sources": [m["source"] for m in found], "cover": bool(cover),
               **{k: v for k, v in tags.items() if v not in (None, "") and k != "comment"}}
        if err:
            res["error"] = err
        return res
    except Exception as e:  # noqa: BLE001
        return {"tagged": False, "error": str(e)}
