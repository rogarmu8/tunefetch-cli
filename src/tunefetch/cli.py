"""tunefetch-cli command line.

  tunefetch-cli --url URL [options]             fetch a Spotify / YouTube / SoundCloud link
  tunefetch-cli --title T [--artist A] [options] fetch by name
  tunefetch-cli "Artist - Title" | URL          same, positional
  tunefetch-cli <command> ...                   setup | slskd | status | resolve | search | tag | queue | failed
"""
import argparse
import json
import os
import sys

from . import __version__, config, metadata, pipeline, setup_wizard, slskd_local, soulseek, store
from .resolve import resolve
from .util import SlskdUnreachable, log

COMMANDS = ("setup", "slskd", "status", "resolve", "search", "tag", "queue", "log", "failed")

EPILOG = """commands:
  setup                       first run: Soulseek login, music folder, install + start slskd
  slskd start|stop|restart|status|log   the slskd that setup installed
  status                      is slskd up and logged in to Soulseek?
  resolve URL                 link -> artist / title / duration (no download)
  search --title T ...        ranked Soulseek candidates (no download)
  tag FILE --title T ...      look up metadata and (re)tag an existing file
  queue add|next|done|list|prune|run   request queue (queue.jsonl); closed requests leave it
  log [--limit N]             download history: OK / FAILED, track, origin - quality (downloads.log)
  failed list|add             tracks still missing: FAILED in downloads.log, not downloaded since

booleans take true/false (also yes/no, 1/0); a bare flag means true.
exit codes: 0 ok / already there, 2 not found or failed, 3 slskd unreachable, 1 other errors.
output: JSON on stdout when piped (or --json=true), short text lines on a terminal.
"""


def boolean(v):
    s = str(v).strip().lower()
    if s in ("1", "true", "t", "yes", "y", "on"):
        return True
    if s in ("0", "false", "f", "no", "n", "off"):
        return False
    raise argparse.ArgumentTypeError(f"expected true/false, got {v!r}")


def add_bool(p, name, default, help_):
    p.add_argument(name, type=boolean, nargs="?", const=True, default=default, metavar="BOOL",
                   help=f"{help_} (default: {str(default).lower()})")


def add_track_args(p, title_required=False):
    p.add_argument("--artist", default="", help="artist name")
    p.add_argument("--title", required=title_required, help="track title (keep version info: remix, edit, feat.)")
    p.add_argument("--duration", type=int, help="expected length in seconds; 0 disables the length check")
    p.add_argument("--album", help="album name, if known")


def add_common(p):
    p.add_argument("--output-dir", help="where files go (default: OUTPUT_DIR from the config, or ./music). "
                   "Placeholders make subfolders: %%DD %%MM %%YY %%YYYY (date), %%A (artist), %%G (genre)")
    p.add_argument("--json", type=boolean, nargs="?", const=True, default=None, metavar="BOOL",
                   help="JSON output (default: true when stdout is not a terminal)")


def add_fetch_args(p):
    p.add_argument("--url", help="Spotify / YouTube / SoundCloud link (track, album, playlist or set)")
    add_track_args(p)
    p.add_argument("--query", help="Soulseek search text to try first")
    add_bool(p, "--extend-metadata", True, "look up tags + cover on Deezer / iTunes / the source page")
    add_bool(p, "--youtube-fallback", True, "use YouTube / the SoundCloud link when Soulseek has nothing")
    add_bool(p, "--force", False, "download again and replace a file that is already there")
    add_bool(p, "--any-format", False, "also accept other formats than flac/mp3 from Soulseek")
    add_bool(p, "--log-failures", True, "write final failures to downloads.log")
    p.add_argument("--tries", type=int, default=6, help="Soulseek candidates to try (default: 6)")
    p.add_argument("--stall", type=int, default=60, help="give up on a peer after N s without progress (default: 60)")
    p.add_argument("--max-wait", type=int, default=900, help="max seconds per download (default: 900)")
    p.add_argument("--timeout", type=int, default=15, help="seconds per Soulseek search (default: 15)")
    add_common(p)


def fetch_parser():
    p = argparse.ArgumentParser(prog="tunefetch-cli", description="Fetch tracks from a link or a name: Soulseek first (FLAC > MP3 320 > MP3), "
                                "then YouTube / SoundCloud, then tag the file.",
                                epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("request", nargs="?", help='a link, or "Artist - Title"')
    p.add_argument("--version", action="version", version=f"tunefetch-cli {__version__}")
    add_fetch_args(p)
    return p


def command_parser(cmd):
    p = argparse.ArgumentParser(prog=f"tunefetch-cli {cmd}")
    if cmd == "setup":
        p.add_argument("--soulseek-user", help="Soulseek username (or $SOULSEEK_USERNAME; new names are registered on first login)")
        p.add_argument("--soulseek-pass", help="Soulseek password (or $SOULSEEK_PASSWORD)")
        p.add_argument("--music-dir", help="where tracks go (default: ~/Music/tunefetch)")
        add_bool(p, "--yes", False, "don't ask; use the flags and the current config")
        add_common(p)
    elif cmd == "slskd":
        p.add_argument("action", choices=("start", "stop", "restart", "status", "log"))
        add_common(p)
    elif cmd == "status":
        add_common(p)
    elif cmd == "resolve":
        p.add_argument("url")
        add_common(p)
    elif cmd == "search":
        add_track_args(p, title_required=True)
        p.add_argument("--query", help="search text (default: tries the usual variants)")
        p.add_argument("--timeout", type=int, default=15)
        p.add_argument("--limit", type=int, default=15)
        add_bool(p, "--any-format", False, "also list other formats than flac/mp3")
        add_common(p)
    elif cmd == "tag":
        p.add_argument("file")
        add_track_args(p, title_required=True)
        p.add_argument("--source-url", help="youtube/soundcloud page: cover / date fallback")
        add_common(p)
    elif cmd == "queue":
        sub = p.add_subparsers(dest="action", required=True)
        a = sub.add_parser("add", help="append requests (links or names), one per argument")
        a.add_argument("items", nargs="+")
        sub.add_parser("next", help="claim the oldest open request (resumes an unfinished one first)")
        d = sub.add_parser("done", help="close a request (it leaves the queue; downloads.log has the history)")
        d.add_argument("id", type=int)
        add_bool(d, "--failed", False, "nothing could be downloaded")
        d.add_argument("--note")
        ls = sub.add_parser("list", help="open requests")
        add_bool(ls, "--all", False, "include closed ones left by older versions")
        sub.add_parser("prune", help="drop closed requests left by older versions")
        r = sub.add_parser("run", help="fetch every open request in order, unattended")
        add_fetch_args(r)
        for sp in sub.choices.values():
            if sp is not r:
                add_common(sp)
    elif cmd == "log":
        p.add_argument("--limit", type=int, default=50, help="last N lines (default: 50; 0 = all)")
        add_common(p)
    elif cmd == "failed":
        sub = p.add_subparsers(dest="action", required=True)
        add_common(sub.add_parser("list", help="tracks still missing (from downloads.log)"))
        a = sub.add_parser("add", help="record a track you gave up on")
        a.add_argument("--artist", default="")
        a.add_argument("--title", required=True)
        a.add_argument("--reason", default="")
        a.add_argument("--source-url", default="")
        add_common(a)
    return p


# ---------------------------------------------------------------- output

def render_text(obj):
    def line(r):
        name = f"{r.get('artist')} - {r.get('title')}" if r.get("artist") else (r.get("title") or "")
        st = r.get("status")
        if st == "ok":
            q = r.get("tier", "")
            if q == "youtube":
                q = f"youtube->{r.get('codec', '')} {r.get('bitrate') or ''}k (lossy rip)".replace(" k", "")
            m = r.get("metadata") or {}
            tags = ", ".join(m.get("sources") or []) or ("no match" if m else "off")
            return f"OK      {os.path.basename(r['file'])}  [{q}]  tags: {tags}"
        if st == "exists":
            return f"EXISTS  {os.path.basename(r['file'])}"
        why = r.get("youtube") or r.get("error") or r.get("soulseek") or st
        return f"FAILED  {name}: {why}"
    if "summary" in obj:
        head = f"{obj.get('kind') or 'request'}: {obj.get('name') or ''}  ({obj['summary']['ok']} ok, " \
               f"{obj['summary']['exists']} already there, {obj['summary']['failed']} failed)"
        return "\n".join([head] + ["  " + line(r) for r in obj["tracks"]])
    return line(obj)


def emit(obj, code, as_json, cmd):
    if as_json is None:
        as_json = not sys.stdout.isatty()
    if as_json or "status" not in obj:
        out = json.dumps(obj, indent=2, ensure_ascii=False)
    elif cmd == "fetch":
        out = render_text(obj)
    elif cmd == "setup":
        out = setup_wizard.render(obj)
    elif cmd == "log":
        out = "\n".join(" | ".join([e["result"].ljust(6), e["track"], e["detail"], e["time"]])
                        for e in obj["entries"]) or f"nothing logged yet ({obj['file']})"
    elif cmd == "slskd" and "log" in obj and isinstance(obj["log"], str) and "\n" in obj["log"]:
        out = obj["log"]
    else:
        out = json.dumps(obj, indent=2, ensure_ascii=False)
    print(out)
    sys.exit(code)


# ---------------------------------------------------------------- commands

def slskd_command(action):
    if not config.S.slskd_managed:
        return {"status": "error", "error": f"slskd at {config.S.slskd_url} isn't managed by tunefetch-cli",
                "hint": "run `tunefetch-cli setup` to install one, or start yours (docker compose up -d)"}, 1
    try:
        if action == "start":
            return slskd_local.start(), 0
        if action == "stop":
            return slskd_local.stop(), 0
        if action == "restart":
            slskd_local.stop()
            return slskd_local.start(), 0
        if action == "log":
            return {"status": "ok", "log": slskd_local.tail(slskd_local.paths()["log"], 40)}, 0
        st = slskd_local.status()
        return {"status": "running" if st["pid"] else "stopped", **st}, 0
    except RuntimeError as e:
        return {"status": "error", "error": str(e)}, 1


def unreachable_hint():
    if config.S.slskd_managed:
        return "tunefetch-cli slskd start, then tunefetch-cli slskd log if it fails"
    if not config.S.config_file:
        return "run `tunefetch-cli setup` first"
    return "start slskd: docker compose up -d (in the tunefetch-cli folder), or rerun `tunefetch-cli setup`"


def run_command(cmd, a):
    if cmd == "setup":
        return setup_wizard.run(a)
    if cmd == "slskd":
        return slskd_command(a.action)
    if cmd == "status":
        return soulseek.status()
    if cmd == "resolve":
        try:
            return resolve(a.url), 0
        except Exception as e:  # noqa: BLE001
            return {"status": "error", "error": str(e)}, 1
    if cmd == "search":
        s = soulseek.Slskd()
        for q in ([a.query] if a.query else soulseek.queries_for(a.artist, a.title)):
            log(f"searching: {q}")
            c = soulseek.rank(soulseek.do_search(s, q, a.timeout), a.artist, a.title,
                              a.duration or None, a.any_format)
            if c:
                return {"status": "ok", "query": q, "count": len(c), "candidates": c[: a.limit]}, 0
        return {"status": "not_found", "count": 0, "candidates": []}, 2
    if cmd == "tag":
        if not os.path.isfile(a.file):
            return {"status": "error", "error": f"no such file: {a.file}"}, 1
        m = metadata.enrich(a.file, a.artist, a.title, a.duration, a.album, a.source_url)
        return {"status": "ok" if m.get("tagged") else "error", "file": a.file, "metadata": m}, \
            (0 if m.get("tagged") else 1)
    if cmd == "log":
        return {"status": "ok", "file": config.S.downloads_log, "entries": store.read_downloads(a.limit)}, 0
    if cmd == "failed":
        if a.action == "add":
            why = f"gave up: {a.reason}" if a.reason else "gave up"
            store.log_download(False, a.artist, a.title, why + (f"; source: {a.source_url}" if a.source_url else ""))
            return {"status": "logged", "file": config.S.downloads_log}, 0
        return {"status": "ok", "file": config.S.downloads_log, "failures": store.still_missing()}, 0
    if cmd == "queue":
        if a.action == "add":
            new, n = store.queue_add(a.items)
            return {"status": "queued", "added": new, "open": n}, 0
        if a.action == "next":
            item, left = store.queue_next()
            return ({"status": "empty"} if not item else {"status": "next", "item": item, "pending_after": left}), 0
        if a.action == "done":
            item, n = store.queue_done(a.id, a.failed, a.note)
            return ({"status": "ok", "item": item, "open": n} if item
                    else {"status": "error", "error": f"no queue item {a.id}"}), (0 if item else 1)
        if a.action == "list":
            return {"status": "ok", "items": store.queue_list(a.all)}, 0
        if a.action == "prune":
            return {"status": "ok", "removed": store.queue_prune()}, 0
        if a.action == "run":
            return queue_run(a)
    raise AssertionError(cmd)


def queue_run(a):
    done = []
    while True:
        item, _ = store.queue_next()
        if not item:
            break
        log(f"queue #{item['id']}: {item['request']}")
        a.request, a.url = item["request"], None
        try:
            res, code = pipeline.fetch(a)
        except SlskdUnreachable:
            raise
        except Exception as e:  # noqa: BLE001
            res, code = {"status": "error", "error": str(e)}, 1
        store.queue_done(item["id"], failed=code != 0, note=res.get("status"))
        done.append({"id": item["id"], "request": item["request"], "result": res})
    bad = sum(d["result"].get("status") not in ("ok", "exists") for d in done)
    return {"status": "empty" if not done else ("ok" if not bad else "partial"), "processed": done}, \
        (0 if not bad else 2)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in COMMANDS:
        cmd, a = argv[0], command_parser(argv[0]).parse_args(argv[1:])
    else:
        cmd, a = "fetch", fetch_parser().parse_args(argv)
        if not (a.url or a.title or a.request):
            fetch_parser().print_help(sys.stderr)
            sys.exit(1)
    config.load(getattr(a, "output_dir", None))
    try:
        out, code = pipeline.fetch(a) if cmd == "fetch" else run_command(cmd, a)
    except SlskdUnreachable as e:
        out, code = {"status": "error", "error": str(e), "hint": unreachable_hint()}, 3
    except KeyboardInterrupt:
        sys.exit(130)
    emit(out, code, getattr(a, "json", None), cmd)


if __name__ == "__main__":
    main()
