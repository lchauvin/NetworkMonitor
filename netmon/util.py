"""Shared helpers: subprocess execution, gateway detection, small stats."""

import logging
import re
import statistics
import subprocess
import sys

log = logging.getLogger("netmon.util")

# On Windows, prevent each subprocess from flashing a console window.
_NO_WINDOW = 0
if sys.platform == "win32":
    _NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def run(args, timeout=20):
    """Run a command and return (returncode, stdout_text).

    ``args`` may be a list (preferred) or a string. Output is decoded leniently so
    locale/codepage quirks in tools like ``netsh`` never crash a collector. On any
    failure (missing binary, timeout) returns a non-zero code and the captured text.
    """
    try:
        proc = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            creationflags=_NO_WINDOW,
            shell=isinstance(args, str),
        )
        text = proc.stdout.decode("utf-8", errors="replace") if proc.stdout else ""
        return proc.returncode, text
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout.decode("utf-8", errors="replace") if exc.stdout else ""
        log.warning("command timed out: %s", args)
        return 124, partial
    except FileNotFoundError:
        log.warning("command not found: %s", args)
        return 127, ""
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("command failed (%s): %s", args, exc)
        return 1, ""


_GATEWAY_RE = re.compile(r"Default Gateway[ .]*:\s*([0-9]{1,3}(?:\.[0-9]{1,3}){3})")
_gateway_cache = {"value": None}


def get_default_gateway(refresh=False):
    """Return the IPv4 default gateway (the router), or None.

    Parsed from ``ipconfig`` and cached, since it rarely changes.
    """
    if _gateway_cache["value"] and not refresh:
        return _gateway_cache["value"]
    _, out = run(["ipconfig"], timeout=10)
    candidates = _GATEWAY_RE.findall(out)
    # Prefer the first non-empty, non-zero gateway.
    for ip in candidates:
        if ip and ip != "0.0.0.0":
            _gateway_cache["value"] = ip
            return ip
    return None


def resolve_host(host):
    """Map the sentinel ``"auto"`` to the default gateway; pass others through."""
    if host == "auto":
        return get_default_gateway()
    return host


def pstdev(values):
    """Population standard deviation, 0.0 for fewer than 2 samples."""
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return 0.0
    try:
        return statistics.pstdev(vals)
    except statistics.StatisticsError:
        return 0.0


def mean(values):
    """Arithmetic mean, or None if there are no values."""
    vals = [v for v in values if v is not None]
    return statistics.mean(vals) if vals else None
