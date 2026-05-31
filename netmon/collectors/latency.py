"""Latency / packet-loss / jitter via the Windows ``ping`` command.

Uses subprocess ``ping`` (no admin rights required, unlike raw ICMP sockets).
Targets are pinged concurrently so the whole cycle fits inside the interval.
Jitter is the population stddev of the individual reply RTTs.
"""

import logging
import re
from concurrent.futures import ThreadPoolExecutor

from .. import metrics as M
from ..util import mean, pstdev, resolve_host, run
from .base import Collector

log = logging.getLogger("netmon.latency")

NAN = float("nan")
_TIME_RE = re.compile(r"time([=<])(\d+)\s*ms", re.IGNORECASE)
_LOSS_RE = re.compile(r"\((\d+)%\s*loss\)", re.IGNORECASE)
_STATS_RE = re.compile(
    r"Minimum\s*=\s*(\d+)ms.*?Maximum\s*=\s*(\d+)ms.*?Average\s*=\s*(\d+)ms",
    re.IGNORECASE | re.DOTALL,
)


def _ping(host, count):
    """Ping one host and return a readings dict."""
    rc, out = run(["ping", "-n", str(count), "-w", "1500", host], timeout=count * 3 + 5)

    # Individual reply times (also catches "<1ms" -> 0.5ms).
    times = []
    for op, val in _TIME_RE.findall(out):
        times.append(0.5 if op == "<" else float(val))

    loss_m = _LOSS_RE.search(out)
    loss_ratio = (int(loss_m.group(1)) / 100.0) if loss_m else (0.0 if times else 1.0)

    stats_m = _STATS_RE.search(out)
    if stats_m:
        rtt_min, rtt_max, rtt_avg = (float(stats_m.group(i)) for i in (1, 2, 3))
    elif times:
        rtt_min, rtt_max, rtt_avg = min(times), max(times), mean(times)
    else:
        rtt_min = rtt_max = rtt_avg = NAN

    return {
        "host": host,
        "rtt_min": rtt_min,
        "rtt_avg": rtt_avg,
        "rtt_max": rtt_max,
        "loss_ratio": loss_ratio,
        "jitter_ms": pstdev(times),
        "replies": len(times),
        "reachable": bool(times),
    }


class LatencyCollector(Collector):
    name = "latency"

    def collect(self):
        count = int(self.cfg["targets"].get("ping_count", 5))
        targets = self.cfg["targets"]["ping"]

        # Resolve names -> hosts (skip targets whose gateway can't be found).
        jobs = []
        for t in targets:
            host = resolve_host(t["host"])
            if host:
                jobs.append((t["name"], host))

        results = {}
        with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as pool:
            futures = {pool.submit(_ping, host, count): name for name, host in jobs}
            for fut, name in futures.items():
                try:
                    results[name] = fut.result()
                except Exception as exc:  # pragma: no cover - defensive
                    log.warning("ping %s failed: %s", name, exc)

        for name, r in results.items():
            M.L(M.latency_rtt, name, "min").set(r["rtt_min"])
            M.L(M.latency_rtt, name, "avg").set(r["rtt_avg"])
            M.L(M.latency_rtt, name, "max").set(r["rtt_max"])
            M.L(M.latency_loss, name).set(r["loss_ratio"])
            M.L(M.latency_jitter, name).set(r["jitter_ms"])

        return results
