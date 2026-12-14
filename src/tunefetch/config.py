"""Settings: environment variables, read from the first config file found.

Lookup order for the config file: $TUNEFETCH_CONFIG, ./.env (only if it has tunefetch settings),
~/.config/tunefetch/config.env (written by `tunefetch-cli setup`). Real environment variables always
win over the file. Relative paths in the file are relative to the folder the file is in (relative
paths with no file: the current directory).
"""
import os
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
    S.output_dir = os.path.abspath(output_dir) if output_dir else p(get("OUTPUT_DIR", "music"))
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
    S.share_dir = p(get("OUTPUT_DIR", "music"))  # shared back on Soulseek, ignores --output-dir
    S.slsk_listen_port = int(get("SLSKD_LISTEN_PORT", "50300") or 50300)
    S.data_dir = data_dir()
    return S
