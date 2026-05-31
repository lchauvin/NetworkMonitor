"""Device discovery via the ARP table (``arp -a``).

Counts the active (dynamic, unicast) hosts the machine has recently talked to,
and—if you list important devices' MACs in config—reports whether each is present.
This is a lightweight presence signal; full per-device truth needs the router
(a future, optional collector).
"""

import logging
import re

from .. import metrics as M
from ..util import run
from .base import Collector

log = logging.getLogger("netmon.devices")

# e.g. "  192.168.x.x           aa-bb-cc-dd-ee-ff     dynamic"
_ARP_RE = re.compile(
    r"(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})\s+(\w+)"
)


def _is_real_host(ip, mac):
    """Exclude broadcast / multicast / unspecified entries."""
    if ip.endswith(".255") or ip == "0.0.0.0":
        return False
    if ip.startswith("224.") or ip.startswith("239.") or ip.startswith("255."):
        return False
    if mac in ("ff:ff:ff:ff:ff:ff", "00:00:00:00:00:00"):
        return False
    if mac.startswith("01:00:5e") or mac.startswith("33:33"):  # IPv4/IPv6 multicast
        return False
    return True


def read_arp():
    """Return a list of {ip, mac, type} for real hosts in the ARP table."""
    rc, out = run(["arp", "-a"], timeout=10)
    seen = {}
    for ip, mac, typ in _ARP_RE.findall(out):
        mac = mac.lower().replace("-", ":")
        if _is_real_host(ip, mac):
            seen[mac] = {"ip": ip, "mac": mac, "type": typ.lower()}
    return list(seen.values())


class DevicesCollector(Collector):
    name = "devices"

    def collect(self):
        devices = read_arp()
        M.L(M.devices_active).set(len(devices))

        known = self.cfg["devices"].get("known", {}) or {}
        present_macs = {d["mac"] for d in devices}
        for mac, name in known.items():
            M.L(M.device_present, name).set(1 if mac.lower() in present_macs else 0)

        return {"count": len(devices), "devices": devices}
