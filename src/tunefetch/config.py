"""Settings: environment variables, read from the first config file found.

Lookup order for the config file: $TUNEFETCH_CONFIG, ./.env (only if it has tunefetch settings),
~/.config/tunefetch/config.env (written by `tunefetch-cli setup`). Real environment variables always
win over the file. Relative paths in the file are relative to the folder the file is in (relative
paths with no file: the current directory).
"""
import os
import re
import time
from types import SimpleNamespace

S = SimpleNamespace()  # filled by load(); other modules read S.<name> at call time

OWN_KEYS = ("SOULSEEK_", "SLSKD_", "OUTPUT_DIR", "TUNEFETCH_")


def user_config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "tunefetch", "config.env")


def data_dir():
    """Where setup keeps slskd, its downloads, the queue and the logs."""
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "tunefetch")


# ---------------------------------------------------------------- music folder template
# OUTPUT_DIR (or --output-dir) may hold placeholders, filled in per track when it's saved:
#   %DD %MM %YY %YYYY  the download date      %A  the artist (Unknown Artist)
#   %G                 the genre tag, first one if several (UNTAGGED)
# e.g. ~/Music/%G/%A or ~/Music/%YYYY-%MM-%DD. Without placeholders it's a plain folder.

PLACEHOLDER = re.compile(r"%(YYYY|YY|MM|DD|A|G)")


def split_template(path):
    """(root, template): root is the fixed part before the first placeholder (searched for
    existing files, used for staging and shared on Soulseek); template is None for a plain folder."""
    path = os.path.normpath(path)
    if not PLACEHOLDER.search(path):
        return path, None
    parts = path.split(os.sep)
    i = next(n for n, part in enumerate(parts) if PLACEHOLDER.search(part))
    return os.sep.join(parts[:i]) or os.sep, path


def folder_for(template, artist="", genre="", when=None):
    """Fill the placeholders of a music folder template for one track."""
    from .util import safe
    t = time.localtime(when)
    genre = re.split(r"\s*[;,/|]\s*", genre or "")[0]  # "House;Techno" or "Hip-Hop/Rap": the first one
    values = {"YYYY": f"{t.tm_year:04d}", "YY": f"{t.tm_year % 100:02d}", "MM": f"{t.tm_mon:02d}",
              "DD": f"{t.tm_mday:02d}", "A": safe(artist.strip()) if artist and artist.strip() else "Unknown Artist",
              "G": safe(genre.strip()) if genre and genre.strip() else "UNTAGGED"}
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], template)


def _config_file():
    explicit = os.environ.get("TUNEFETCH_CONFIG")
    if explicit:
        return os.path.abspath(explicit) if os.path.isfile(explicit) else None
    local = os.path.join(os.getcwd(), ".env")
    # another project's .env in the current folder must not hijack an installed tunefetch-cli
    if os.path.isfile(local) and any(k.startswith(OWN_KEYS) for k in _read_env(local)):
        return local
    p = user_config_path()
    return p if os.path.isfile(p) else None


def _read_env(path):
    vals = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            if v[:1] in ('"', "'") and v[0] in v[1:]:  # quoted: everything up to the last such quote
                v = v[1:v.rindex(v[0])]
            else:
                v = v.split(" #", 1)[0].strip()
            vals[k.strip()] = v
    return vals


def load(output_dir=None):
    path = _config_file()
    file_vals = _read_env(path) if path else {}
    base = os.path.dirname(path) if path else os.getcwd()

    def get(name, default=""):
        return os.environ.get(name, file_vals.get(name, default))

    def p(v):
        v = os.path.expanduser(v)
        return v if os.path.isabs(v) else os.path.join(base, v)

    S.config_file = path
    S.base_dir = base
    S.slskd_url = get("SLSKD_URL", "http://localhost:5030").rstrip("/")
    S.slskd_api_key = get("SLSKD_API_KEY")
    S.slskd_user = get("SLSKD_WEB_USER", "slskd")
    S.slskd_pass = get("SLSKD_WEB_PASS", "slskd")
    out = os.path.abspath(os.path.expanduser(output_dir)) if output_dir else p(get("OUTPUT_DIR", "music"))
    S.output_dir, S.output_template = split_template(out)  # output_dir: the fixed root
    S.downloads_dir = p(get("SLSKD_DOWNLOADS_HOST_DIR", "data/downloads"))
    # configs written before downloads.log existed only name FAILED_LOG: keep the log in that folder
    legacy = get("FAILED_LOG")
    S.downloads_log = p(get("DOWNLOADS_LOG", os.path.join(os.path.dirname(legacy), "downloads.log")
                            if legacy else "downloads.log"))
    S.queue_file = p(get("QUEUE_FILE", "queue.jsonl"))
    S.yt_format = get("YT_FORMAT", "mp3").lower()
    # managed slskd: `tunefetch-cli setup` installed it and the CLI starts it when needed
    S.slskd_managed = get("SLSKD_MANAGED", "false").lower() in ("1", "true", "yes")
    S.soulseek_user = get("SOULSEEK_USERNAME")
    S.soulseek_pass = get("SOULSEEK_PASSWORD")
    S.share_dir = split_template(p(get("OUTPUT_DIR", "music")))[0]  # shared on Soulseek; not --output-dir
    S.share = get("SOULSEEK_SHARE", "true").lower() not in ("0", "false", "no", "off")
    S.slsk_listen_port = int(get("SLSKD_LISTEN_PORT", "50300") or 50300)
    S.data_dir = data_dir()
    return S
