"""The fetch pipeline: request -> tracks -> Soulseek (with query variants) -> YouTube fallback -> tags."""
import os
import re
import shutil
import urllib.parse

from . import config, metadata, soulseek, store, youtube
from .config import S
from .resolve import clean_url, resolve, split_artist_title
from .util import AUDIO_EXTS, is_url, log, track_name


STAGING = ".tunefetch-incoming"  # with a folder template: download + tag here, then move


def existing_file(name):
    """A file named `name.<audio ext>` (case-insensitive) in the output folder, if any. With a folder
    template (%A, %G, dates) every folder under its fixed root counts, so a track is fetched once."""
    if not os.path.isdir(S.output_dir):
        return None
    low = name.lower()
    walk = os.walk(S.output_dir) if S.output_template else [(S.output_dir, [], os.listdir(S.output_dir))]
    for dp, dirs, files in walk:
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            stem, ext = os.path.splitext(f)
            if stem.lower() == low and ext.lstrip(".").lower() in AUDIO_EXTS:
                return os.path.join(dp, f)
    return None


def download_dir():
    return os.path.join(S.output_dir, STAGING) if S.output_template else S.output_dir


def _place(res, t, old):
    """Folder template: move the tagged file from staging into its folder (%A, %G, dates filled in).
    A --force'd old copy is removed only now, after the new one is in place."""
    if not S.output_template:
        return res
    genre = (res.get("metadata") or {}).get("genre") or metadata.file_genre(res["file"])
    folder = config.folder_for(S.output_template, t["artist"], genre)
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, os.path.basename(res["file"]))
    shutil.move(res["file"], dest)
    try:
        os.rmdir(download_dir())  # only when empty: another download may be staging
    except OSError:
        pass
    if old and os.path.exists(old) and os.path.abspath(old) != os.path.abspath(dest):
        os.remove(old)
    res["file"] = dest
    return res


def _is_media_url(url):
    return bool(url) and bool(re.search(r"youtu|soundcloud", urllib.parse.urlparse(url).netloc))


def origin_quality(res):
    """`soulseek - flac`, `soulseek - mp3 320k`, `youtube - mp3 320k`, `soundcloud - opus 128k`."""
    frm = res.get("from") or ""
    if frm.startswith("soulseek"):
        origin = "soulseek"
        fmt = os.path.splitext(res.get("file") or "")[1].lstrip(".").lower() or res.get("tier", "")
    else:
        host = urllib.parse.urlparse(frm).netloc
        origin = "soundcloud" if "soundcloud" in host else "youtube"
        fmt = res.get("codec") or os.path.splitext(res.get("file") or "")[1].lstrip(".").lower()
    br = res.get("bitrate")
    return f"{origin} - {fmt}" + (f" {br}k" if br and fmt != "flac" else "")


def _finish(res, t, opts, path, source_url, old=None):
    if opts.extend_metadata:
        res["metadata"] = metadata.enrich(path, t["artist"], t["title"], t.get("duration"),
                                          t.get("album"), source_url)
    _place(res, t, old)
    store.log_download(True, t["artist"], t["title"], origin_quality(res))
    return res


def _fail(res, t, opts):
    if opts.youtube_fallback and opts.log_failures:  # end of the pipeline: record it
        why = "not found on soulseek" if res.get("soulseek") == "not_found" else "soulseek downloads failed"
        why += f"; youtube: {str(res.get('youtube') or res['status'])[:150]}"
        if t.get("source_url"):
            why += f"; source: {t['source_url']}"
        store.log_download(False, t["artist"], t["title"], why)
        res["logged_to"] = S.downloads_log
    return res


def _download_url(url, name, old):
    """yt-dlp one url into the output folder; a --force'd old copy is only replaced on success.
    With a folder template it goes to staging and _place handles the old copy."""
    os.makedirs(download_dir(), exist_ok=True)
    log(f"youtube: {url}")
    if S.output_template:
        old = None
    if old:
        os.rename(old, old + ".old")
    path, err = youtube.yt_download(url, name, download_dir())
    if old:
        if path:
            os.remove(old + ".old")
        else:
            os.rename(old + ".old", old)
    return path, err


def _youtube(t, opts, name, old, reason, attempts, searched):
    log(f"soulseek: {reason} -> youtube fallback")
    base = {"artist": t["artist"], "title": t["title"], "soulseek": reason, "queries": searched,
            "attempts": attempts}
    tried, err = [], None
    # 1) the user's own youtube/soundcloud link; 2) a youtube search (also when 1 fails: DRM, removed)
    if _is_media_url(t.get("source_url")):
        tried.append(t["source_url"])
        path, err = _download_url(t["source_url"], name, old)
        if path:
            return _finish({"status": "ok", "file": path, "tier": "youtube", "from": t["source_url"],
                            **youtube.audio_info(path), **base}, t, opts, path, t["source_url"], old)
        log(f"youtube: source link failed: {err}")
    url, e = youtube.yt_pick(t["artist"], t["title"], t.get("duration"))
    if url and url not in tried:
        tried.append(url)
        path, err = _download_url(url, name, old)
        if path:
            # tag from the catalogs, but keep the user's link as the source comment / cover fallback
            return _finish({"status": "ok", "file": path, "tier": "youtube", "from": url,
                            **youtube.audio_info(path), **base}, t, opts, path, t.get("source_url") or url, old)
    elif not url:
        err = err or e
    return _fail({"status": "failed" if tried else "not_found", "youtube": err, **base}, t, opts)


def fetch_track(t, opts):
    """t: {artist, title, duration?, album?, source_url?}. Returns a result dict (status ok/exists/...)."""
    t = {**t, "artist": (t.get("artist") or "").strip(), "title": (t.get("title") or "").strip()}
    if not t["title"]:
        return {"status": "error", "error": "no title"}
    name = track_name(t["artist"], t["title"])
    found = existing_file(name)
    if found and not opts.force:
        return {"status": "exists", "file": found, "artist": t["artist"], "title": t["title"],
                "hint": "already in the output folder; --force=true downloads it again and replaces it"}
    old = found if opts.force else None
    s = soulseek.Slskd()
    tried, attempts, searched = set(), [], []
    for q in soulseek.queries_for(t["artist"], t["title"], opts.query):
        if len(attempts) >= opts.tries:
            break
        log(f"searching: {q}")
        searched.append(q)
        cands = soulseek.rank(soulseek.do_search(s, q, opts.timeout), t["artist"], t["title"],
                              t.get("duration"), opts.any_format)
        cands = [c for c in cands if (c["username"], c["filename"]) not in tried]
        for c in cands[: opts.tries - len(attempts)]:
            tried.add((c["username"], c["filename"]))
            log(f"trying [{c['tier']}] {c['username']}: {c['filename']}")
            result, src = soulseek.try_download(s, c, opts.stall, opts.max_wait)
            attempts.append({"username": c["username"], "filename": c["filename"], "tier": c["tier"],
                             "result": result})
            if result != "ok":
                continue
            os.makedirs(download_dir(), exist_ok=True)
            dest = os.path.join(download_dir(), f"{name}.{c['ext']}")
            if old and not S.output_template:  # with a template, _place removes it after the move
                os.remove(old)
            shutil.move(src, dest)
            try:
                os.rmdir(os.path.dirname(src))
            except OSError:
                pass
            res = {"status": "ok", "file": dest, "tier": c["tier"], "bitrate": c["bitrate"],
                   "from": f"soulseek:{c['username']}", "artist": t["artist"], "title": t["title"],
                   "query": q, "queries": searched, "attempts": attempts}
            return _finish(res, t, opts, dest, t.get("source_url"), old)
    reason = "all_candidates_failed" if attempts else "not_found"
    if not opts.youtube_fallback:
        return {"status": reason, "artist": t["artist"], "title": t["title"], "queries": searched,
                "attempts": attempts,
                "hint": "try --query with other words or --duration=0; --youtube-fallback=true allows youtube"}
    return _youtube(t, opts, name, old, reason, attempts, searched)


def link_duration(url):
    """Length of a single-track link, so the Soulseek length check still works with corrected names."""
    try:
        info = resolve(url)
    except Exception:  # noqa: BLE001 - no length just means no length check
        return None
    if info.get("kind") == "track" and len(info.get("tracks") or []) == 1:
        return info["tracks"][0].get("duration_s")
    return None


def tracks_for(opts):
    """Turn the request (--url / --title / positional text) into a list of tracks to fetch."""
    url = opts.url or (opts.request if is_url(opts.request) else None)
    text = None if url else opts.request
    if url:
        url = clean_url(url)
        if opts.title:  # the caller already knows the names: the link is only the source/fallback
            return None, [{"artist": opts.artist or "", "title": opts.title,
                           "duration": opts.duration if opts.duration is not None else link_duration(url),
                           "album": opts.album, "source_url": url}]
        info = resolve(url)
        tracks = []
        for tr in info["tracks"]:
            if not tr.get("title") and tr.get("url"):  # soundcloud set entries: resolve one by one
                try:
                    tr = resolve(tr["url"])["tracks"][0]
                except Exception as e:  # noqa: BLE001
                    tracks.append({"artist": "", "title": "", "source_url": tr.get("url"), "error": str(e)})
                    continue
            tracks.append({"artist": opts.artist or tr.get("artist", ""), "title": tr.get("title", ""),
                           "duration": opts.duration if opts.duration is not None else tr.get("duration_s"),
                           "album": opts.album or tr.get("album"),
                           "source_url": tr.get("url") or (url if info["kind"] == "track" else None),
                           "raw": tr.get("raw")})
        return info, tracks
    title, artist = opts.title, opts.artist
    if not title and text:
        artist2, title = split_artist_title(text) if " - " in text else ("", text)
        artist = artist or artist2
    return None, [{"artist": artist or "", "title": title or "", "duration": opts.duration,
                   "album": opts.album, "source_url": None}]


def fetch(opts):
    """Returns (output dict, exit code)."""
    info, tracks = tracks_for(opts)
    if opts.duration == 0:
        for t in tracks:
            t["duration"] = None
    results = []
    for i, t in enumerate(tracks, 1):
        if len(tracks) > 1:
            log(f"[{i}/{len(tracks)}] {t['artist']} - {t['title']}")
        if t.get("error"):
            res = {"status": "error", "error": t["error"], "source_url": t.get("source_url")}
        else:
            res = fetch_track(t, opts)
            if t.get("raw") and t["raw"] != f"{t['artist']} - {t['title']}":
                res["parsed_from"] = t["raw"]
        results.append(res)
    good = sum(r["status"] in ("ok", "exists") for r in results)
    code = 0 if good == len(results) else 2
    if len(results) == 1 and not (info and info.get("kind") not in (None, "track")):
        return results[0], code
    return {"status": "ok" if code == 0 else ("partial" if good else "failed"),
            "kind": (info or {}).get("kind"), "name": (info or {}).get("name"),
            "summary": {"total": len(results), "ok": sum(r["status"] == "ok" for r in results),
                        "exists": sum(r["status"] == "exists" for r in results),
                        "failed": len(results) - good},
            "tracks": results}, code
