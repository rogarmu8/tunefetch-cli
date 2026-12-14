"""Soulseek through slskd's REST API: search, rank, download."""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import uuid

from .config import S
from .util import (VERSION_WORDS, SlskdUnreachable, first_artist, http, log, norm, strip_brackets,
                   tokens)


class Slskd:
    def __init__(self, autostart=True):
        self.headers = {}
        if S.slskd_api_key:
            self.headers["X-API-Key"] = S.slskd_api_key
            return
        try:
            tok = self._login()
        except (urllib.error.URLError, OSError) as e:
            if not (autostart and S.slskd_managed):
                raise SlskdUnreachable(f"cannot reach slskd at {S.slskd_url}: {e}") from e
            from . import slskd_local  # the managed slskd isn't running yet: start it
            try:
                slskd_local.start()
                tok = self._login()
            except Exception as e2:  # noqa: BLE001
                raise SlskdUnreachable(f"could not start slskd: {e2}") from e2
            self.headers["Authorization"] = f"Bearer {tok}"
            for _ in range(30):  # a fresh slskd needs a few seconds to log in to Soulseek
                st = self.call("/server")
                if st and st.get("isLoggedIn"):
                    break
                time.sleep(1)
            return
        self.headers["Authorization"] = f"Bearer {tok}"

    @staticmethod
    def _login():
        return json.loads(http(f"{S.slskd_url}/api/v0/session", "POST",
                               {"username": S.slskd_user, "password": S.slskd_pass}))["token"]

    def call(self, path, method="GET", body=None):
        raw = http(f"{S.slskd_url}/api/v0{path}", method, body, self.headers)
        return json.loads(raw) if raw.strip() else None


def status():
    s = Slskd()
    st = s.call("/server")
    ok = bool(st and st.get("isLoggedIn"))
    return {"status": "ok" if ok else "not_logged_in", "server": st, "output_dir": S.output_template or S.output_dir, "sharing": S.share,
            "downloads_dir": S.downloads_dir, "config_file": S.config_file}, (0 if ok else 1)


# ---------------------------------------------------------------- ranking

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


TIERS = ["flac", "mp3-320", "mp3"]


def rank(responses, artist, title, duration=None, allow_any=False):
    t_tok = tokens(strip_brackets(title)) or tokens(title)
    a_tok = tokens(re.split(r",| feat\.? | ft\.? ", artist or "", flags=re.I)[0])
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
            if duration and f.get("length") and abs(f["length"] - duration) > 8:
                continue
            unwanted = (base_tok & VERSION_WORDS) - wanted_versions
            cands.append({
                "username": r["username"], "filename": f["filename"], "size": f["size"],
                "ext": ext, "bitrate": br, "length": f.get("length"),
                "freeSlot": r.get("hasFreeUploadSlot"), "queue": r.get("queueLength"),
                "speed": r.get("uploadSpeed"),
                "_key": (bool(unwanted), tier if tier is not None else 9, -a_cov,
                         0 if r.get("hasFreeUploadSlot") else 1, r.get("queueLength") or 0,
                         -(r.get("uploadSpeed") or 0)),
            })
    cands.sort(key=lambda c: c["_key"])
    for c in cands:
        c["tier"] = TIERS[c["_key"][1]] if c["_key"][1] < 3 else c["ext"]
        c["version_mismatch"] = c["_key"][0]
        del c["_key"]
    return cands


def queries_for(artist, title, query=None):
    """Search texts to try in order: what an experienced user would type, then looser variants."""
    core = strip_brackets(title)
    fa = first_artist(artist)
    qs = [query] if query else []
    qs += [f"{fa} {core}", f"{fa} {title}"]
    m = re.search(r"[\(\[]([^\)\]]+?)\s+(remix|edit|rework|bootleg|flip|vip)[\)\]]", title, re.I)
    if m:  # remixes are often filed under the remixer
        qs.append(f"{m.group(1)} {core}")
    qs.append(f"{norm(fa)} {norm(core)}")  # no accents / punctuation / apostrophes
    if len(tokens(core)) >= 2:
        qs.append(core)  # title only; rank() still checks the artist
    out, seen = [], set()
    for q in qs:
        q = re.sub(r"\s+", " ", (q or "").replace("'", " ")).strip()
        if q and norm(q) not in seen:
            seen.add(norm(q))
            out.append(q)
    return out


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


def find_transfer(s, username, filename):
    d = s.call(f"/transfers/downloads/{urllib.parse.quote(username)}")
    for dr in (d or {}).get("directories", []):
        for f in dr.get("files", []):
            if f.get("filename") == filename:
                return f
    return None


def locate_local(filename, since):
    base = filename.replace("\\", "/").split("/")[-1]
    stem, ext = os.path.splitext(base)
    best = None
    for dp, _, fs in os.walk(S.downloads_dir):
        for f in fs:
            if f == base or (f.startswith(stem) and f.endswith(ext)):
                p = os.path.join(dp, f)
                if os.path.getmtime(p) >= since - 5 and (not best or os.path.getmtime(p) > os.path.getmtime(best)):
                    best = p
    return best


def cancel(s, c, t):
    if t and t.get("id"):
        try:
            s.call(f"/transfers/downloads/{urllib.parse.quote(c['username'])}/{t['id']}?remove=true", "DELETE")
        except Exception:  # noqa: BLE001
            pass


def try_download(s, c, stall_s, max_s):
    """Returns ("ok", local_path) or (reason, None)."""
    start = time.time()
    s.call(f"/transfers/downloads/{urllib.parse.quote(c['username'])}", "POST",
           [{"filename": c["filename"], "size": c["size"]}])
    last_bytes, last_change, t = -1, time.time(), None
    while time.time() - start < max_s:
        time.sleep(3)
        t = find_transfer(s, c["username"], c["filename"])
        if not t:
            continue
        state = t.get("state", "")
        if "Succeeded" in state:
            for _ in range(10):
                src = locate_local(c["filename"], start)
                if src:
                    return "ok", src
                time.sleep(1)
            return f"downloaded but not found under {S.downloads_dir} (check SLSKD_DOWNLOADS_HOST_DIR)", None
        if state.startswith("Completed"):
            return state, None
        b = t.get("bytesTransferred") or 0
        if b != last_bytes:
            last_bytes, last_change = b, time.time()
            log(f"  {state} {t.get('percentComplete', 0):.0f}%")
        elif time.time() - last_change > stall_s:
            cancel(s, c, t)
            return f"stalled ({state})", None
    cancel(s, c, t)
    return "timeout", None
