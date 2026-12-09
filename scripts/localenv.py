"""Local settings for this repo's scripts, from <repo>/.env (see .env.example).

    from localenv import require
    HA_URL, TOKEN_FILE = require("HA_URL", "HA_TOKEN_FILE")

Variables already set in the environment win over .env. Mirrors localenv.sh.
"""
import os
import pathlib
import sys

ENV_FILE = pathlib.Path(__file__).resolve().parent.parent / ".env"


def load():
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), os.path.expanduser(value))


def require(*names):
    load()
    missing = [n for n in names if not os.environ.get(n) or "<" in os.environ[n]]
    if missing:
        sys.exit(f"ERROR: set {', '.join(missing)} in {ENV_FILE} (copy .env.example and fill it in)")
    return [os.environ[n] for n in names]
