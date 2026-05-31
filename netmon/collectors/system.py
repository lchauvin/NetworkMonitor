"""Host NIC throughput / errors / drops via psutil.

Computes byte/sec throughput from the delta of the interface's cumulative
counters between cycles, and forwards error/drop counters as deltas so Prometheus
``rate()`` works. The interface is chosen by substring match on the psutil NIC
name (``wifi.interface_match`` in config).
"""

import logging
import time

import psutil

from .. import metrics as M
from .base import Collector

log = logging.getLogger("netmon.system")


def pick_interface(match):
    """Return the psutil NIC name whose name contains ``match`` (case-insensitive).

    Falls back to the busiest interface if no name matches.
    """
    counters = psutil.net_io_counters(pernic=True)
    match_l = (match or "").lower()
    for name in counters:
        if match_l and match_l in name.lower():
            return name
    if counters:
        return max(counters, key=lambda n: counters[n].bytes_recv + counters[n].bytes_sent)
    return None


class SystemCollector(Collector):
    name = "system"

    def __init__(self, cfg, interval):
        super().__init__(cfg, interval)
        self._prev = None  # (counters, timestamp)

    def collect(self):
        nic = pick_interface(self.cfg["wifi"].get("interface_match", "Wi-Fi"))
        counters = psutil.net_io_counters(pernic=True)
        if not nic or nic not in counters:
            return {"interface": nic, "available": False}

        c = counters[nic]
        now = time.time()
        result = {"interface": nic, "available": True}

        if self._prev is not None:
            prev_c, prev_t = self._prev
            dt = max(now - prev_t, 1e-6)
            rx_rate = max(0, c.bytes_recv - prev_c.bytes_recv) / dt
            tx_rate = max(0, c.bytes_sent - prev_c.bytes_sent) / dt
            M.L(M.net_throughput, "rx").set(rx_rate)
            M.L(M.net_throughput, "tx").set(tx_rate)
            result["rx_bytes_per_s"] = rx_rate
            result["tx_bytes_per_s"] = tx_rate

            for field, metric, direction in (
                ("errin", M.net_errors, "rx"), ("errout", M.net_errors, "tx"),
                ("dropin", M.net_drops, "rx"), ("dropout", M.net_drops, "tx"),
            ):
                delta = getattr(c, field) - getattr(prev_c, field)
                if delta > 0:
                    M.L(metric, direction).inc(delta)

        self._prev = (c, now)
        return result
