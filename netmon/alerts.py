"""Threshold alerting with debounce, cooldown, recovery, and cause hints.

The exporter calls :meth:`AlertManager.evaluate` on the shared state snapshot every
``intervals.alert_eval`` seconds. Each rule must breach for ``debounce_samples``
consecutive evaluations before it fires (avoids flapping on a single bad sample),
and must be healthy for ``recovery_samples`` before a recovery notice is sent. A
``cooldown_seconds`` gate prevents repeat spam while a condition persists.

Every alert body includes a one-line context snapshot (AP/RSSI/loss/RTT/DNS) so the
push tells you not just *what* tripped but the likely *why*.
"""

import logging
import math
import time

from .notifier import notify

log = logging.getLogger("netmon.alerts")


def _isnum(x):
    return isinstance(x, (int, float)) and not math.isnan(x)


def compute_values(data):
    """Flatten the per-collector snapshot into the scalars the rules need."""
    v = {}
    wifi = data.get("wifi") or {}
    v["has_wifi"] = "wifi" in data
    v["wifi_connected"] = bool(wifi.get("connected"))
    v["rssi"] = wifi.get("rssi_dbm") if wifi.get("connected") else None
    v["ap"] = wifi.get("ap") or wifi.get("ssid")
    v["channel"] = wifi.get("channel")

    lat = data.get("latency") or {}
    inet = {k: r for k, r in lat.items() if k != "gateway"}
    losses = [(k, r.get("loss_ratio")) for k, r in inet.items() if _isnum(r.get("loss_ratio"))]
    if losses:
        v["loss_target"], v["loss"] = max(losses, key=lambda x: x[1])
    else:
        v["loss_target"], v["loss"] = None, None
    rtts = [(k, r.get("rtt_avg")) for k, r in inet.items() if _isnum(r.get("rtt_avg"))]
    if rtts:
        v["rtt_target"], v["rtt"] = max(rtts, key=lambda x: x[1])
    else:
        v["rtt_target"], v["rtt"] = None, None

    dns = data.get("dns") or {}
    best = [r.get("avg_ms") for r in dns.values() if _isnum(r.get("avg_ms"))]
    v["dns_best"] = min(best) if best else None

    bw = data.get("bandwidth") or {}
    v["download"] = bw.get("download_mbps")
    v["upload"] = bw.get("upload_mbps")
    idle, dl_lat = bw.get("idle_latency_ms"), bw.get("download_latency_ms")
    v["bufferbloat"] = (dl_lat - idle) if (_isnum(idle) and _isnum(dl_lat)) else None
    return v


def build_checks(v, data, th):
    """Return the applicable rule checks for the current values."""
    checks = []

    if v["has_wifi"]:
        if not v["wifi_connected"]:
            checks.append(dict(key="wifi_down", breached=True, value=0,
                               prio="urgent", tags=["rotating_light"],
                               title="Wi-Fi disconnected",
                               summary="the Wi-Fi interface is not connected"))
        elif _isnum(v["rssi"]):
            checks.append(dict(key="rssi_low", breached=v["rssi"] < th["rssi_dbm_min"],
                               value=v["rssi"], prio="high", tags=["signal_strength"],
                               title="Weak Wi-Fi signal",
                               summary="RSSI %.0f dBm on %s (ch %s), threshold %d dBm"
                               % (v["rssi"], v["ap"], v["channel"], th["rssi_dbm_min"])))

    if _isnum(v["loss"]):
        checks.append(dict(key="high_loss", breached=v["loss"] > th["loss_ratio_max"],
                           value=v["loss"], prio="urgent", tags=["warning"],
                           title="Packet loss",
                           summary="%.0f%% loss to %s, threshold %.0f%%"
                           % (v["loss"] * 100, v["loss_target"], th["loss_ratio_max"] * 100)))

    if _isnum(v["rtt"]):
        checks.append(dict(key="high_latency", breached=v["rtt"] > th["rtt_ms_max"],
                           value=v["rtt"], prio="high", tags=["warning"],
                           title="High latency",
                           summary="%.0f ms avg RTT to %s, threshold %d ms"
                           % (v["rtt"], v["rtt_target"], th["rtt_ms_max"])))

    if _isnum(v["dns_best"]):
        checks.append(dict(key="slow_dns", breached=v["dns_best"] > th["dns_ms_max"],
                           value=v["dns_best"], prio="default", tags=["hourglass"],
                           title="Slow DNS",
                           summary="best resolver %.0f ms, threshold %d ms"
                           % (v["dns_best"], th["dns_ms_max"])))

    if _isnum(v["download"]):
        checks.append(dict(key="low_download", breached=v["download"] < th["download_mbps_min"],
                           value=v["download"], prio="high", tags=["snail"],
                           title="Low download speed",
                           summary="%.0f Mbps down, threshold %d Mbps"
                           % (v["download"], th["download_mbps_min"])))

    if _isnum(v["upload"]):
        checks.append(dict(key="low_upload", breached=v["upload"] < th["upload_mbps_min"],
                           value=v["upload"], prio="default", tags=["snail"],
                           title="Low upload speed",
                           summary="%.0f Mbps up, threshold %d Mbps"
                           % (v["upload"], th["upload_mbps_min"])))

    if _isnum(v["bufferbloat"]):
        limit = th.get("bufferbloat_ms_max", 150)
        checks.append(dict(key="bufferbloat", breached=v["bufferbloat"] > limit,
                           value=v["bufferbloat"], prio="high", tags=["ocean"],
                           title="Bufferbloat",
                           summary="latency +%.0f ms under load, threshold %d ms"
                           % (v["bufferbloat"], limit)))

    return checks


def context_line(v):
    """Compact 'likely why' snapshot appended to every alert body."""
    parts = []
    if _isnum(v["rssi"]):
        parts.append("AP %s RSSI %.0f dBm" % (v["ap"], v["rssi"]))
    elif v["has_wifi"] and not v["wifi_connected"]:
        parts.append("Wi-Fi down")
    if _isnum(v["loss"]):
        parts.append("loss %.0f%% (%s)" % (v["loss"] * 100, v["loss_target"]))
    if _isnum(v["rtt"]):
        parts.append("rtt %.0f ms (%s)" % (v["rtt"], v["rtt_target"]))
    if _isnum(v["dns_best"]):
        parts.append("dns %.0f ms" % v["dns_best"])
    if _isnum(v["bufferbloat"]):
        parts.append("bloat +%.0f ms" % v["bufferbloat"])
    return " | ".join(parts)


class AlertManager:
    def __init__(self, cfg):
        self.cfg = cfg
        self.acfg = cfg["alerts"]
        self.th = self.acfg["rules"]
        self.state = {}

    def _st(self, key):
        return self.state.setdefault(
            key, {"breaches": 0, "oks": 0, "firing": False, "last_sent": 0.0})

    def evaluate(self, snapshot):
        if not self.acfg.get("enabled", True):
            return
        data = snapshot.get("data", {})
        v = compute_values(data)
        ctx = context_line(v)
        debounce = self.acfg.get("debounce_samples", 3)
        recovery = self.acfg.get("recovery_samples", 3)
        cooldown = self.acfg.get("cooldown_seconds", 900)
        now = time.time()

        for chk in build_checks(v, data, self.th):
            st = self._st(chk["key"])
            if chk["breached"]:
                st["breaches"] += 1
                st["oks"] = 0
            else:
                st["oks"] += 1
                st["breaches"] = 0

            fire = False
            if st["breaches"] >= debounce:
                if not st["firing"]:
                    st["firing"] = True
                    fire = True
                elif now - st["last_sent"] >= cooldown:
                    fire = True   # periodic reminder while still bad

            if fire:
                body = chk["summary"]
                if ctx:
                    body += "\n" + ctx
                log.warning("ALERT %s: %s", chk["key"], chk["summary"])
                notify(self.cfg, "⚠️ " + chk["title"], body,
                       priority=chk["prio"], tags=chk["tags"])
                st["last_sent"] = now

            elif st["firing"] and st["oks"] >= recovery:
                st["firing"] = False
                log.info("RECOVERED %s", chk["key"])
                notify(self.cfg, "✅ Recovered: " + chk["title"],
                       chk["summary"] + " — back to normal", priority="low",
                       tags=["white_check_mark"])
