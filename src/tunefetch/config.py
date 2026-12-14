"""Settings: environment variables, read from the first config file found.

Lookup order for the config file: $TUNEFETCH_CONFIG, ./.env, ~/.config/tunefetch/config.env.
Real environment variables always win over the file. Relative paths in the file are relative
to the folder the file is in (relative paths with no file: the current directory).
"""
import os
from types import SimpleNamespace

S = SimpleNamespace()  # filled by load(); other modules read S.<name> at call time


def _config_file():
    for p in (os.environ.get("TUNEFETCH_CONFIG"), os.path.join(os.getcwd(), ".env"),
              os.path.expanduser("~/.config/tunefetch/config.env")):
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    return None


def _read_env(path):
    vals = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.split(" #", 1)[0].strip().strip('"').strip("'")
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
    S.failed_log = p(get("FAILED_LOG", "failed.log"))
    S.queue_file = p(get("QUEUE_FILE", "queue.jsonl"))
    S.yt_format = get("YT_FORMAT", "mp3").lower()
    return S
