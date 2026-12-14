"""Small on-disk state: the request queue (queue.jsonl) and the failure log (failed.log)."""
import fcntl
import json
import os
import time

from .config import S


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- failed.log

def log_failure(artist, title, status, reason="", source=""):
    """Append one tab-separated line per track that ended up not downloaded."""
    name = f"{artist} - {title}" if artist else title
    line = "\t".join(str(x or "").replace("\t", " ").replace("\n", " ")
                     for x in (now(), name, status, reason, source))
    os.makedirs(os.path.dirname(S.failed_log), exist_ok=True)
    with open(S.failed_log, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def unlog_failure(artist, title):
    """A track that finally downloaded is no longer missing: drop its lines."""
    if not os.path.exists(S.failed_log):
        return
    name = f"{artist} - {title}" if artist else title
    with open(S.failed_log, encoding="utf-8") as f:
        lines = f.readlines()
    keep = [ln for ln in lines if (ln.split("\t") + ["", ""])[1] != name]
    if len(keep) != len(lines):
        with open(S.failed_log, "w", encoding="utf-8") as f:
            f.writelines(keep)


def read_failures():
    if not os.path.exists(S.failed_log):
        return []
    rows = []
    with open(S.failed_log, encoding="utf-8") as f:
        for ln in f:
            p = (ln.rstrip("\n").split("\t") + [""] * 5)[:5]
            rows.append(dict(zip(("time", "track", "status", "reason", "source"), p)))
    return rows


# ---------------------------------------------------------------- queue

def queue_edit(fn):
    """Run fn(items) under an exclusive lock; it may mutate the list. Returns fn's result."""
    os.makedirs(os.path.dirname(S.queue_file), exist_ok=True)
    with open(S.queue_file, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        items = [json.loads(line) for line in f if line.strip()]
        before = json.dumps(items)
        res = fn(items)
        if json.dumps(items) != before:
            f.seek(0)
            f.truncate()
            f.writelines(json.dumps(i, ensure_ascii=False) + "\n" for i in items)
        return res


def open_count(items):
    return sum(i["state"] in ("pending", "working") for i in items)


def queue_add(texts):
    def add(items):
        n = max((i["id"] for i in items), default=0)
        new = []
        for t in texts:
            n += 1
            new.append({"id": n, "added": now(), "request": t, "state": "pending"})
        items.extend(new)
        return new, open_count(items)
    return queue_edit(add)


def queue_next():
    def nxt(items):
        for state in ("working", "pending"):  # resume an interrupted item before new ones
            for i in items:
                if i["state"] == state:
                    i["state"], i["started"] = "working", i.get("started") or now()
                    return i, sum(x["state"] == "pending" for x in items)
        return None, 0
    return queue_edit(nxt)


def queue_done(item_id, failed=False, note=None):
    def done(items):
        for i in items:
            if i["id"] == item_id:
                i.update({"state": "failed" if failed else "done", "finished": now()})
                if note:
                    i["note"] = note
                return i, open_count(items)
        return None, open_count(items)
    return queue_edit(done)


def queue_list(all_items=False):
    items = queue_edit(lambda items: list(items))
    return items if all_items else [i for i in items if i["state"] in ("pending", "working")]


def queue_prune():
    def prune(items):
        keep = [i for i in items if i["state"] in ("pending", "working")]
        removed = len(items) - len(keep)
        items[:] = keep
        return removed
    return queue_edit(prune)
