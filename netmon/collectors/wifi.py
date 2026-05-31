"""Wi-Fi metrics from ``netsh wlan`` (Windows-only).

Two collectors:
  * WifiCollector       -> current association (RSSI, AP, channel, link rates)
  * WifiScanCollector   -> all visible APs (signal + per-channel congestion)

Field names below assume an English Windows install (confirmed on this host). The
parsing is tolerant: missing fields degrade gracefully rather than raising.
"""

import logging
import re

from .. import metrics as M
from ..util import run
from .base import Collector

log = logging.getLogger("netmon.wifi")

NAN = float("nan")


def _num(text):
    """Extract the first number (int or float) from a string, or None."""
    if text is None:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(m.group(0)) if m else None


def band_from_channel(channel):
    """Infer a band label from a channel number."""
    if channel is None:
        return "unknown"
    ch = int(channel)
    if 1 <= ch <= 14:
        return "2.4 GHz"
    if 32 <= ch <= 177:
        return "5 GHz"
    return "6 GHz"


def normalize_band(s):
    """Canonicalize a band string from netsh.

    netsh sometimes uses a non-breaking space in '5 GHz', which would otherwise
    create duplicate ('5 GHz' vs '5\\xa0GHz') metric labels and split channel
    counts. Returns None for empty input so callers can fall back to the channel.
    """
    if not s:
        return None
    s = re.sub(r"\s+", " ", s).strip()
    low = s.lower()
    if low.startswith("2.4"):
        return "2.4 GHz"
    if low.startswith("5"):
        return "5 GHz"
    if low.startswith("6"):
        return "6 GHz"
    return s


def ap_name(cfg, bssid):
    """Friendly AP name for a BSSID, or empty string if not mapped."""
    if not bssid:
        return "unknown"
    return cfg["wifi"].get("ap_map", {}).get(bssid.lower(), "")


def parse_interface(text):
    """Parse ``netsh wlan show interfaces`` output into a readings dict.

    Handles multiple interface blocks by returning the first connected one.
    """
    blocks, current = [], {}
    for line in text.splitlines():
        if re.match(r"\s*Name\s*:", line) and current:
            blocks.append(current)
            current = {}
        if ":" in line:
            key, _, val = line.partition(":")
            current[key.strip()] = val.strip()
    if current:
        blocks.append(current)

    chosen = None
    for b in blocks:
        if b.get("State", "").lower() == "connected":
            chosen = b
            break
    if chosen is None:
        return {"connected": False}

    d = chosen
    bssid = d.get("AP BSSID") or d.get("BSSID")
    signal = _num(d.get("Signal"))
    rssi = _num(d.get("Rssi"))
    if rssi is None and signal is not None:
        rssi = signal / 2.0 - 100.0   # standard Windows signal%->dBm approximation
    channel = _num(d.get("Channel"))
    band = normalize_band(d.get("Band")) or band_from_channel(channel)
    return {
        "connected": True,
        "ssid": d.get("SSID"),
        "bssid": (bssid or "").lower() or None,
        "band": band,
        "channel": int(channel) if channel is not None else None,
        "radio": d.get("Radio type"),
        "rx_mbps": _num(d.get("Receive rate (Mbps)")),
        "tx_mbps": _num(d.get("Transmit rate (Mbps)")),
        "signal_ratio": (signal / 100.0) if signal is not None else None,
        "rssi_dbm": rssi,
    }


def read_interface():
    """Return the current Wi-Fi association readings."""
    rc, out = run(["netsh", "wlan", "show", "interfaces"], timeout=10)
    return parse_interface(out)


def parse_scan(text):
    """Parse ``netsh wlan show networks mode=bssid`` into a list of AP dicts."""
    aps = []
    ssid = None
    cur = None
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r"SSID\s+\d+\s*:\s*(.*)$", s)
        if m:
            ssid = m.group(1).strip()
            continue
        m = re.match(r"BSSID\s+\d+\s*:\s*([0-9a-fA-F:]{17})", s)
        if m:
            cur = {"ssid": ssid, "bssid": m.group(1).lower(),
                   "signal": None, "band": None, "channel": None}
            aps.append(cur)
            continue
        if cur is None:
            continue
        if s.startswith("Signal"):
            cur["signal"] = _num(s)
        elif s.startswith("Band"):
            cur["band"] = normalize_band(s.split(":", 1)[1])
        elif re.match(r"^Channel\s*:", s):
            # Must not match "Channel Utilization:" (inside Bss Load blocks).
            cur["channel"] = _num(s)
    for ap in aps:
        if not ap["band"]:
            ap["band"] = band_from_channel(ap["channel"])
        ap["rssi_dbm"] = (ap["signal"] / 2.0 - 100.0) if ap["signal"] is not None else None
    return aps


def read_scan():
    """Return a list of all visible APs."""
    rc, out = run(["netsh", "wlan", "show", "networks", "mode=bssid"], timeout=15)
    return parse_scan(out)


class WifiCollector(Collector):
    name = "wifi"

    def collect(self):
        r = read_interface()
        M.wifi_ap_info.clear()
        if not r.get("connected"):
            M.L(M.wifi_connected).set(0)
            M.L(M.wifi_rssi).set(NAN)
            M.L(M.wifi_signal).set(NAN)
            return r

        M.L(M.wifi_connected).set(1)
        if r["rssi_dbm"] is not None:
            M.L(M.wifi_rssi).set(r["rssi_dbm"])
        if r["signal_ratio"] is not None:
            M.L(M.wifi_signal).set(r["signal_ratio"])
        if r["channel"] is not None:
            M.L(M.wifi_channel).set(r["channel"])
        if r["rx_mbps"] is not None:
            M.L(M.wifi_link_rate, "rx").set(r["rx_mbps"])
        if r["tx_mbps"] is not None:
            M.L(M.wifi_link_rate, "tx").set(r["tx_mbps"])

        r["ap"] = ap_name(self.cfg, r["bssid"])
        M.L(
            M.wifi_ap_info, r["ap"], r["bssid"] or "?", r.get("ssid") or "?",
            r.get("band") or "?", r.get("radio") or "?",
        ).set(1)
        return r


class WifiScanCollector(Collector):
    name = "wifi_scan"

    # Channels that should always be reported (even with 0 APs) so the
    # Grafana bargauge panels have a consistent number of bars.
    _STANDARD_CHANNELS = {
        "2.4 GHz": ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11"],
        "5 GHz": ["36", "40", "44", "48", "52", "56", "60", "64",
                  "100", "104", "108", "112", "132", "136",
                  "149", "153", "157", "161"],
    }

    def collect(self):
        aps = read_scan()
        iface = read_interface()
        cur_ch = str(iface.get("channel")) if iface.get("channel") is not None else None
        cur_band = iface.get("band")

        occ = {}
        new_rssi_keys = set()
        for ap in aps:
            name = ap_name(self.cfg, ap["bssid"])
            ap["ap"] = name
            ch = str(int(ap["channel"])) if ap["channel"] is not None else "?"
            if ap["rssi_dbm"] is not None:
                M.L(
                    M.wifi_scan_rssi, name, ap["bssid"], ap.get("ssid") or "?",
                    ap.get("band") or "?", ch,
                ).set(ap["rssi_dbm"])
                new_rssi_keys.add((name, ap["bssid"], ap.get("ssid") or "?",
                                   ap.get("band") or "?", ch))
            key = (ap.get("band") or "?", ch)
            occ[key] = occ.get(key, 0) + 1

        # Pad with zeros for standard channels so Grafana always sees the full set.
        for band, channels in self._STANDARD_CHANNELS.items():
            for ch in channels:
                key = (band, ch)
                if key not in occ:
                    occ[key] = 0

        # Set new values first, then clear stale ones — avoids a blank scrape
        # window between .clear() and re-populate.
        new_occ_keys = set()
        for (band, ch), n in occ.items():
            is_current = "1" if (ch == cur_ch and band == cur_band) else "0"
            M.L(M.wifi_channel_occupancy, band, ch, is_current).set(n)
            new_occ_keys.add((band, ch, is_current))
            # Zero out the opposite current label if it exists from a previous cycle.
            opposite = "0" if is_current == "1" else "1"
            try:
                M.wifi_channel_occupancy.remove(M.PROBE, band, ch, opposite)
            except KeyError:
                pass

        # Remove RSSI series for APs no longer visible.
        if hasattr(self, "_prev_rssi_keys"):
            for stale in self._prev_rssi_keys - new_rssi_keys:
                try:
                    M.wifi_scan_rssi.remove(M.PROBE, *stale)
                except KeyError:
                    pass
        self._prev_rssi_keys = new_rssi_keys

        # Remove occupancy series for channels no longer visible.
        if hasattr(self, "_prev_occ_keys"):
            for stale in self._prev_occ_keys - new_occ_keys:
                try:
                    M.wifi_channel_occupancy.remove(M.PROBE, *stale)
                except KeyError:
                    pass
        self._prev_occ_keys = new_occ_keys

        # JSON-safe shape (tuple keys can't be serialized for snapshots/diagnostics).
        occupancy = [{"band": b, "channel": c, "count": n,
                      "current": c == cur_ch and b == cur_band}
                     for (b, c), n in sorted(occ.items())]
        return {"count": len(aps), "aps": aps, "occupancy": occupancy}
