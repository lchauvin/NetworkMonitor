"""Router collector — pluggable stub (Phase 2 / optional).

This is the place to add per-device / per-AP truth scraped from the router's web UI
(e.g. ISP hub at http://<router-ip>). It is intentionally NOT wired into the exporter
yet: scraping is brittle and login/model-specific, so it should be implemented once
the exact hub model and what its UI exposes are confirmed.

Implementation sketch:
  * authenticate to the hub (session cookie / digest — varies by firmware),
  * fetch the connected-devices / Wi-Fi pages,
  * parse per-device RSSI, band, AP, rx/tx rates, and per-AP client counts,
  * publish them as Prometheus metrics labelled by device + ap.

Until then, whole-home visibility comes from this host's own association plus the
passive Wi-Fi scan (see wifi.py).
"""

from .base import Collector


class RouterCollector(Collector):
    name = "router"

    def __init__(self, cfg, interval):
        super().__init__(cfg, interval)
        self.enabled = bool((cfg.get("router") or {}).get("enabled", False))

    def collect(self):
        # Not implemented yet — see module docstring.
        return {"enabled": self.enabled, "implemented": False}
