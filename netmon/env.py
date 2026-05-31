"""Load a ``.env`` file from the project root into ``os.environ``.

Only sets variables that are not already in the environment, so real env vars
and system-level settings always take precedence.
"""

import os

from .config import ROOT

_loaded = False


def load_dotenv():
    global _loaded
    if _loaded:
        return
    _loaded = True
    path = os.path.join(ROOT, ".env")
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("\"'")
            if key and key not in os.environ:
                os.environ[key] = value
