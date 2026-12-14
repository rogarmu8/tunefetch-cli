"""Small on-disk state: the request queue (queue.jsonl) and the download history (downloads.log)."""
import fcntl
import json
import os
import time

from .config import S


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- downloads.log

def log_download(ok, artist, title, detail):
    """One line per finished track, newest last: `OK | Artist - Title | origin - quality | time`
    or `FAILED | Artist - Title | why | time`. Append-only history, separate from the queue."""
    name = f"{artist} - {title}" if artist else title
    clean = [str(x or "").replace("|", "/").replace("\n", " ").strip() for x in (name, detail)]
    line = " | ".join([("OK" if ok else "FAILED").ljust(6), *clean, now()])
    os.makedirs(os.path.dirname(S.downloads_log), exist_ok=True)
    with open(S.downloads_log, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def read_downloads(limit=None):
    if not os.path.exists(S.downloads_log):
        return []
    with open(S.downloads_log, encoding="utf-8") as f:
        lines = [ln.rstrip("\n") for ln in f if ln.strip()]
    rows = []
    for ln in lines[-limit:] if limit else lines:
        p = ([x.strip() for x in ln.split(" | ")] + [""] * 4)[:4]
        rows.append(dict(zip(("result", "track", "detail", "time"), p)))
    return rows


def still_missing():
    """Tracks whose latest line is FAILED: nothing downloaded them since."""
    last = {}
    for r in read_downloads():
        last[r["track"].lower()] = r
    return [r for r in last.values() if r["result"] == "FAILED"]


# ---------------------------------------------------------------- queue

def queue_edit(fn):
    """Run fn(items, meta) under an exclusive lock; it may mutate both. Returns fn's result.

    Downloaded requests are removed, so the file keeps a {"last_id": N} line: ids never repeat and
    an agent holding an old id can't close a newer request.
    """
    os.makedirs(os.path.dirname(S.queue_file), exist_ok=True)
    with open(S.queue_file, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        rows = [json.loads(line) for line in f if line.strip()]
        meta = next((r for r in rows if "id" not in r), {})
        items = [r for r in rows if "id" in r]
        before = json.dumps([meta, items])
        res = fn(items, meta)
        if json.dumps([meta, items]) != before:
            f.seek(0)
            f.truncate()
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in ([meta] if meta else []) + items)
        return res


def open_count(items):
    return sum(i["state"] in ("pending", "working") for i in items)


def queue_add(texts):
    def add(items, meta):
        n = max([meta.get("last_id", 0)] + [i["id"] for i in items])
        new = []
        for t in texts:
            n += 1
            new.append({"id": n, "added": now(), "request": t, "state": "pending"})
        items.extend(new)
        meta["last_id"] = n
        return new, open_count(items)
    return queue_edit(add)


def queue_next():
    def nxt(items, meta):
        for state in ("working", "pending"):  # resume an interrupted item before new ones
            for i in items:
                if i["state"] == state:
                    i["state"], i["started"] = "working", i.get("started") or now()
                    return i, sum(x["state"] == "pending" for x in items)
        return None, 0
    return queue_edit(nxt)


def queue_done(item_id, failed=False, note=None):
    """Close a request: it leaves the queue either way (downloads.log keeps the history)."""
    def done(items, meta):
        for i in items:
            if i["id"] == item_id:
                i.update({"state": "failed" if failed else "done", "finished": now()})
                if note:
                    i["note"] = note
                items.remove(i)
                return i, open_count(items)
        return None, open_count(items)
    return queue_edit(done)


def queue_list(all_items=False):
    items = queue_edit(lambda items, meta: list(items))
    return items if all_items else [i for i in items if i["state"] in ("pending", "working")]


def queue_prune():
    def prune(items, meta):
        keep = [i for i in items if i["state"] in ("pending", "working")]
        removed = len(items) - len(keep)
        items[:] = keep
        return removed
    return queue_edit(prune)
