"""Configuration loading.

Loads ``config/config.yaml`` (or a path given by the ``NETMON_CONFIG`` env var),
deep-merging it onto a set of built-in defaults so a partial user config still
yields a complete, valid configuration. Falls back to ``config.example.yaml`` and
finally to the bare defaults if no user config exists.
"""

import copy
import os

import yaml

# Repository root = parent of the netmon package directory.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(ROOT, "config")

DEFAULTS = {
    "probe": "main-pc",
    "exporter": {"host": "0.0.0.0", "port": 9275},
    "intervals": {
        "latency": 15,
        "wifi": 10,
        "wifi_scan": 60,
        "dns": 30,
        "system": 10,
        "devices": 60,
        "bandwidth": 1800,
        "alert_eval": 15,
    },
    "targets": {
        "ping_count": 5,
        "ping": [
            {"name": "gateway", "host": "auto"},
            {"name": "cloudflare", "host": "1.1.1.1"},
            {"name": "google", "host": "8.8.8.8"},
        ],
        "dns_resolvers": [
            {"name": "router", "host": "auto"},
            {"name": "cloudflare", "host": "1.1.1.1"},
            {"name": "google", "host": "8.8.8.8"},
        ],
        "dns_domains": ["google.com", "cloudflare.com", "netflix.com"],
        "bandwidth": {"enabled": True, "method": "auto", "ookla_path": ""},
    },
    "wifi": {"interface_match": "Wi-Fi", "ap_map": {}},
    "devices": {"known": {}},
    "alerts": {
        "enabled": True,
        "debounce_samples": 3,
        "recovery_samples": 3,
        "cooldown_seconds": 900,
        "rules": {
            "rssi_dbm_min": -72,
            "loss_ratio_max": 0.02,
            "rtt_ms_max": 80,
            "dns_ms_max": 200,
            "download_mbps_min": 100,
            "upload_mbps_min": 20,
            "bufferbloat_ms_max": 150,
        },
    },
    "ntfy": {
        "enabled": True,
        "base_url": "https://ntfy.sh",
        "topic": "CHANGE-ME-netmon-pick-something-random",
    },
    "analyze": {
        "prometheus_url": "http://localhost:9090",
        "llm_enabled": False,
        "model": "claude-opus-4-8",
    },
}


def _deep_merge(base, override):
    """Recursively merge ``override`` onto a copy of ``base`` and return it.

    Dicts are merged key-by-key; any non-dict value in ``override`` replaces the
    corresponding value in ``base``.
    """
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def config_path():
    """Return the path to the active user config file (may not exist)."""
    env = os.environ.get("NETMON_CONFIG")
    if env:
        return env
    user = os.path.join(CONFIG_DIR, "config.yaml")
    if os.path.exists(user):
        return user
    return os.path.join(CONFIG_DIR, "config.example.yaml")


def load_config(path=None):
    """Load and return the merged configuration dict."""
    path = path or config_path()
    user_cfg = {}
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            user_cfg = yaml.safe_load(fh) or {}
    return _deep_merge(DEFAULTS, user_cfg)
