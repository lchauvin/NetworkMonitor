"""ntfy.sh push notifications.

Posts a message to your ntfy topic. Subscribe to the same topic in the ntfy phone
app (or https://ntfy.sh/<topic> in a browser) to receive alerts. No account or
token is required for the public server.
"""

import logging

import requests

log = logging.getLogger("netmon.notifier")


def _ascii(text):
    """ntfy HTTP headers must be latin-1/ASCII-safe; strip anything else."""
    return text.encode("ascii", "replace").decode("ascii")


def notify(cfg, title, message, priority="default", tags=None):
    """Send an ntfy notification. Returns True on success, False otherwise.

    Silently no-ops (with a warning) if ntfy is disabled or the topic is still the
    placeholder, so the rest of the system keeps working before you configure it.
    """
    nt = cfg.get("ntfy", {})
    if not nt.get("enabled", True):
        return False
    topic = (nt.get("topic") or "").strip()
    base = (nt.get("base_url") or "https://ntfy.sh").rstrip("/")
    if not topic or "CHANGE-ME" in topic:
        log.warning("ntfy topic not configured; would have sent: %s — %s", title, message)
        return False

    headers = {"Title": _ascii(title), "Priority": str(priority)}
    if tags:
        headers["Tags"] = ",".join(tags)
    try:
        r = requests.post(
            "%s/%s" % (base, topic),
            data=message.encode("utf-8"),
            headers=headers,
            timeout=10,
        )
        if not r.ok:
            log.warning("ntfy POST failed: HTTP %s %s", r.status_code, r.text[:200])
        return r.ok
    except Exception as exc:
        log.warning("ntfy POST error: %s", exc)
        return False
