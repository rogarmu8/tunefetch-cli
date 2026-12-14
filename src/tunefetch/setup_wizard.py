"""`tunefetch-cli setup`: write the user config, install + start slskd, fetch ffmpeg. Safe to rerun."""
import getpass
import os
import secrets
import sys
import urllib.parse

from . import config, slskd_local, tools
from .config import S
from .util import log

HEADER = "# Written by `tunefetch-cli setup`. Rerun it to change these, or edit by hand.\n"


def ask(prompt, default=""):
    sys.stderr.write(f"{prompt}{f' [{default}]' if default else ''}: ")
    sys.stderr.flush()
    v = sys.stdin.readline()
    if not v:  # EOF
        raise EOFError
    return v.strip() or default


def ask_secret(prompt, have_old):
    v = getpass.getpass(f"{prompt}{' (empty keeps the current one)' if have_old else ''}: ", stream=sys.stderr)
    return v.strip()


def quote(v):
    """Quote for config._read_env, which keeps everything up to the last closing quote."""
    v = str(v)
    if not any(c in v for c in " #'\""):
        return v
    return f"'{v}'" if '"' in v else f'"{v}"'


def free_port(want, taken_by_us):
    if taken_by_us or slskd_local.port_free(want):
        return want
    for n in range(want + 1, want + 100):
        if slskd_local.port_free(n):
            return n
    return want


def run(a):
    path = os.environ.get("TUNEFETCH_CONFIG") or config.user_config_path()
    old = config._read_env(path) if os.path.isfile(path) else {}
    interactive = sys.stdin.isatty() and not a.yes

    env_user, env_pw = os.environ.get("SOULSEEK_USERNAME"), os.environ.get("SOULSEEK_PASSWORD")
    user = a.soulseek_user or env_user or old.get("SOULSEEK_USERNAME", "")
    pw = a.soulseek_pass or env_pw or ""
    out = a.music_dir or old.get("OUTPUT_DIR") or os.path.join(os.path.expanduser("~"), "Music", "tunefetch")
    try:
        if interactive:
            log("tunefetch-cli setup. Soulseek needs an account: pick any username and password and it "
                "is created on first login (if the name is taken, pick another).")
            if not (a.soulseek_user or env_user):
                user = ask("Soulseek username", user)
            if not (a.soulseek_pass or env_pw):
                pw = ask_secret("Soulseek password", bool(old.get("SOULSEEK_PASSWORD")))
            if not a.music_dir:
                log("Music folder. Placeholders make subfolders: %A artist, %G genre, "
                    "%DD %MM %YY %YYYY date (e.g. ~/Music/%G/%A).")
                out = ask("Music folder", out)
    except (EOFError, KeyboardInterrupt):
        return {"status": "error", "error": "setup cancelled"}, 1
    pw = pw or old.get("SOULSEEK_PASSWORD", "")
    if not user or not pw:
        return {"status": "error", "error": "a Soulseek username and password are needed",
                "hint": "run `tunefetch-cli setup` in a terminal, or pass --soulseek-user and --soulseek-pass"}, 1

    data = config.data_dir()
    ours = bool(old.get("SLSKD_MANAGED") == "true" and slskd_local.pid())  # our slskd holds the ports
    http_port = free_port(urllib.parse.urlparse(old.get("SLSKD_URL", "")).port or 5030, ours)
    listen = free_port(int(old.get("SLSKD_LISTEN_PORT") or 50300), ours)
    vals = {
        "SOULSEEK_USERNAME": user, "SOULSEEK_PASSWORD": pw,
        "OUTPUT_DIR": os.path.abspath(os.path.expanduser(out)),
        "SLSKD_MANAGED": "true", "SLSKD_URL": f"http://127.0.0.1:{http_port}",
        "SLSKD_WEB_USER": old.get("SLSKD_WEB_USER") or "tunefetch",
        "SLSKD_WEB_PASS": old.get("SLSKD_WEB_PASS") or secrets.token_hex(12),
        "SLSKD_LISTEN_PORT": str(listen),
        "SLSKD_DOWNLOADS_HOST_DIR": os.path.join(data, "downloads"),
        "QUEUE_FILE": old.get("QUEUE_FILE") or os.path.join(data, "queue.jsonl"),
        "DOWNLOADS_LOG": old.get("DOWNLOADS_LOG") or os.path.join(
            os.path.dirname(old["FAILED_LOG"]) if old.get("FAILED_LOG") else data, "downloads.log"),
        "YT_FORMAT": old.get("YT_FORMAT") or "mp3",
        "SOULSEEK_SHARE": old.get("SOULSEEK_SHARE") or "true",  # false: share nothing back
    }
    # settings added by hand survive a rerun; FAILED_LOG is obsolete (downloads.log replaced it)
    keep = {k: v for k, v in old.items() if k not in vals and k != "FAILED_LOG"}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # holds the password
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(HEADER + "".join(f"{k}={quote(v)}\n" for k, v in {**vals, **keep}.items()))
    os.replace(path + ".tmp", path)
    log(f"config: {path}")

    os.environ["TUNEFETCH_CONFIG"] = path
    config.load()
    res = {"status": "ok", "kind": "setup", "config_file": path, "music_dir": S.output_template or S.output_dir,
           "slskd_url": S.slskd_url}
    try:
        slskd_local.install()
        slskd_local.stop()  # pick up new credentials / ports
        slskd_local.start()
    except Exception as e:  # noqa: BLE001
        return {**res, "status": "error", "error": f"slskd: {e}"}, 1
    log("slskd: logging in to Soulseek")
    ok, st = slskd_local.wait_logged_in(40)
    res["soulseek"] = "logged in" if ok else f"not logged in ({(st or {}).get('state', 'no answer')})"
    if not ok:
        res["status"] = "not_logged_in"
        res["hint"] = (f"check the username/password (a name someone else owns fails), then rerun setup. "
                       f"slskd log: {slskd_local.paths()['log']}")
    log("tools: checking yt-dlp, ffmpeg and the JS runtime")
    res["tools"] = tools.check()
    missing = [k for k, v in res["tools"].items() if not v]
    if missing:
        res["missing_tools"] = missing
        res["status"] = "partial" if ok else res["status"]
    return res, 0 if res["status"] == "ok" else 1


def render(r):
    if r.get("status") == "error":
        return f"setup failed: {r['error']}" + (f"\n  {r['hint']}" if r.get("hint") else "")
    lines = [f"config      {r['config_file']}", f"music       {r['music_dir']}",
             f"slskd       {r['slskd_url']}  (web UI, user/password in the config)",
             f"soulseek    {r.get('soulseek')}"]
    for k, v in (r.get("tools") or {}).items():
        lines.append(f"{k:<11} {v or 'MISSING'}")
    if r.get("hint"):
        lines.append(f"\n{r['hint']}")
    if r["status"] == "ok":
        lines.append('\nReady. Try:  tunefetch-cli "Daft Punk - One More Time"')
    return "\n".join(lines)
