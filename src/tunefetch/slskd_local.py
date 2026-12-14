"""A private slskd, installed by `tunefetch-cli setup` and started on demand (no Docker needed).

Layout under the data dir (~/.local/share/tunefetch):
  slskd/<version>/slskd   the release binary      slskd/app/   slskd's own state
  slskd.pid, slskd.log    the running daemon      downloads/, incomplete/
"""
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from .config import S
from .util import UA, http, log

VERSION = "0.26.2"
RELEASE = "https://github.com/slskd/slskd/releases/download/{v}/slskd-{v}-{p}.zip"


def paths():
    d = S.data_dir
    return {"root": os.path.join(d, "slskd"), "bin": os.path.join(d, "slskd", VERSION, "slskd"),
            "app": os.path.join(d, "slskd", "app"), "pid": os.path.join(d, "slskd.pid"),
            "log": os.path.join(d, "slskd.log"), "downloads": os.path.join(d, "downloads"),
            "incomplete": os.path.join(d, "incomplete")}


def platform_id():
    """slskd release name for this machine, e.g. linux-x64, linux-musl-arm64, osx-arm64."""
    m = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64",
            "armv7l": "arm", "armv6l": "arm"}.get(m)
    if not arch:
        raise RuntimeError(f"no slskd build for CPU {m!r}")
    if sys.platform == "darwin":
        return f"osx-{arch}"
    if sys.platform.startswith("linux"):
        musl = any(n.startswith("ld-musl") for n in os.listdir("/lib")) if os.path.isdir("/lib") else False
        return f"linux-{'musl-' if musl else ''}{arch}"
    raise RuntimeError(f"no slskd build for {sys.platform}; run slskd yourself and set SLSKD_URL")


def installed():
    return os.path.isfile(paths()["bin"])


def install():
    """Download the pinned slskd release (~55 MB) unless it's already there."""
    p = paths()
    if installed():
        return p["bin"]
    url = RELEASE.format(v=VERSION, p=platform_id())
    log(f"slskd: downloading {url}")
    dest = os.path.dirname(p["bin"])
    os.makedirs(p["root"], exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".install-", dir=p["root"])
    try:
        z = os.path.join(tmp, "slskd.zip")
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f)
        out = os.path.join(tmp, "x")
        with zipfile.ZipFile(z) as zf:
            zf.extractall(out)
        os.chmod(os.path.join(out, "slskd"), 0o755)  # zipfile drops the exec bit
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(out, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for old in os.listdir(p["root"]):  # drop older versions
        if old not in (VERSION, "app") and not old.startswith("."):
            shutil.rmtree(os.path.join(p["root"], old), ignore_errors=True)
    return p["bin"]


def pid():
    try:
        n = int(open(paths()["pid"]).read().strip())
        os.kill(n, 0)
        return n
    except (OSError, ValueError):
        return None


def port():
    return urllib.parse.urlparse(S.slskd_url).port or 5030


def port_free(n):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", n))
            return True
        except OSError:
            return False


def api_up():
    try:
        http(f"{S.slskd_url}/api/v0/session", "POST", {"username": S.slskd_user, "password": S.slskd_pass},
             timeout=3)
        return True
    except (urllib.error.URLError, OSError):
        return False


def start(wait=60):
    """Start the managed slskd in the background (it outlives this process). Returns a status dict."""
    p = paths()
    if not installed():
        raise RuntimeError("slskd is not installed: run `tunefetch-cli setup`")
    if pid():
        return {"status": "running", "pid": pid(), "url": S.slskd_url}
    for d in (p["app"], p["downloads"], p["incomplete"], S.share_dir):
        os.makedirs(d, exist_ok=True)
    # share what you download back (Soulseek etiquette), unless SOULSEEK_SHARE=false: with no shared
    # dir slskd rescans and shares nothing, even if it shared before
    share = {"SLSKD_SHARED_DIR": S.share_dir} if S.share else {}
    env = dict(os.environ,
               DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="1",  # no libicu needed
               SLSKD_APP_DIR=p["app"], SLSKD_HTTP_PORT=str(port()), SLSKD_NO_HTTPS="true",
               SLSKD_NO_LOGO="true", SLSKD_NO_VERSION_CHECK="true", SLSKD_REMOTE_CONFIGURATION="false",
               SLSKD_USERNAME=S.slskd_user, SLSKD_PASSWORD=S.slskd_pass,
               SLSKD_SLSK_USERNAME=S.soulseek_user, SLSKD_SLSK_PASSWORD=S.soulseek_pass,
               SLSKD_SLSK_LISTEN_PORT=str(S.slsk_listen_port),
               SLSKD_DOWNLOADS_DIR=p["downloads"], SLSKD_INCOMPLETE_DIR=p["incomplete"], **share)
    log(f"slskd: starting on {S.slskd_url}")
    with open(p["log"], "ab") as lf:
        proc = subprocess.Popen([p["bin"]], cwd=os.path.dirname(p["bin"]), env=env, stdin=subprocess.DEVNULL,
                                stdout=lf, stderr=lf, start_new_session=True)
    with open(p["pid"], "w") as f:
        f.write(str(proc.pid))
    deadline = time.time() + wait
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"slskd exited with code {proc.returncode}; see {p['log']}\n" + tail(p["log"], 8))
        if api_up():
            return {"status": "started", "pid": proc.pid, "url": S.slskd_url}
        time.sleep(1)
    raise RuntimeError(f"slskd did not answer within {wait} s; see {p['log']}")


def stop():
    n = pid()
    if not n:
        return {"status": "stopped"}
    os.kill(n, signal.SIGTERM)
    for _ in range(20):
        time.sleep(0.5)
        if not pid():
            break
    else:
        os.kill(n, signal.SIGKILL)
    try:
        os.remove(paths()["pid"])
    except OSError:
        pass
    return {"status": "stopped", "pid": n}


def wait_logged_in(timeout=30):
    """True once slskd reports a Soulseek login; also returns the last server state."""
    from .soulseek import Slskd
    s, st = Slskd(autostart=False), None
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = s.call("/server")
        if st and st.get("isLoggedIn"):
            return True, st
        time.sleep(1)
    return False, st


def tail(path, n=20):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError:
        return ""


def status():
    p = paths()
    return {"managed": True, "installed": installed(), "version": VERSION, "pid": pid(),
            "url": S.slskd_url, "api": api_up(), "log": p["log"], "downloads_dir": p["downloads"],
            "shared_dir": S.share_dir if S.share else None}
