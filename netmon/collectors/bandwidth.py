"""Bandwidth via speedtest.

Prefers the official Ookla ``speedtest`` CLI (most accurate); falls back to the
``speedtest`` Python module if it is installed. Speedtests consume real bandwidth,
so this collector runs on a long interval (see ``intervals.bandwidth``) and can
also be triggered on demand by ``diagnose.py``.

``run_speedtest(cfg)`` returns a normalized dict and is reused by the diagnostic
tools; ``BandwidthCollector`` wraps it and publishes the metrics.
"""

import json
import logging
import os
import shutil
import time

from .. import metrics as M
from ..config import ROOT
from ..util import run
from .base import Collector

log = logging.getLogger("netmon.bandwidth")


def find_ookla(cfg):
    """Locate the Ookla speedtest.exe: config path, then tools/, then PATH."""
    configured = (cfg["targets"]["bandwidth"].get("ookla_path") or "").strip()
    if configured and os.path.exists(configured):
        return configured
    bundled = os.path.join(ROOT, "tools", "speedtest.exe")
    if os.path.exists(bundled):
        return bundled
    return shutil.which("speedtest")


def _run_ookla(exe):
    rc, out = run(
        [exe, "--format=json", "--accept-license", "--accept-gdpr", "--progress=no"],
        timeout=120,
    )
    # Output is a single JSON object (possibly preceded by license text on first run).
    start = out.find("{")
    if start < 0:
        raise RuntimeError("no JSON in speedtest output (rc=%s)" % rc)
    data = json.loads(out[start:])
    dl = data.get("download", {})
    ul = data.get("upload", {})
    loss = data.get("packetLoss")
    return {
        "method": "ookla",
        "download_mbps": dl.get("bandwidth", 0) * 8 / 1e6,
        "upload_mbps": ul.get("bandwidth", 0) * 8 / 1e6,
        "idle_latency_ms": data.get("ping", {}).get("latency"),
        "download_latency_ms": (dl.get("latency") or {}).get("iqm"),
        "upload_latency_ms": (ul.get("latency") or {}).get("iqm"),
        "packet_loss_ratio": (loss / 100.0) if isinstance(loss, (int, float)) else None,
        "server": data.get("server", {}).get("name"),
        "isp": data.get("isp"),
        "result_url": data.get("result", {}).get("url"),
    }


def _run_speedtest_module():
    import speedtest  # type: ignore

    s = speedtest.Speedtest(secure=True)
    s.get_best_server()
    down = s.download() / 1e6   # bits/s -> Mbps
    up = s.upload() / 1e6
    res = s.results.dict()
    return {
        "method": "speedtest-cli",
        "download_mbps": down,
        "upload_mbps": up,
        "idle_latency_ms": res.get("ping"),
        "download_latency_ms": None,
        "upload_latency_ms": None,
        "packet_loss_ratio": None,
        "server": (res.get("server") or {}).get("name"),
        "isp": res.get("client", {}).get("isp"),
        "result_url": res.get("share"),
    }


def run_speedtest(cfg):
    """Run a speedtest using the configured/available method. Returns a dict."""
    method = cfg["targets"]["bandwidth"].get("method", "auto")
    exe = find_ookla(cfg)

    if method in ("ookla", "auto") and exe:
        return _run_ookla(exe)
    if method in ("speedtest-cli", "auto"):
        try:
            return _run_speedtest_module()
        except ImportError:
            pass
    if method == "ookla" and not exe:
        raise RuntimeError("Ookla speedtest.exe not found (run scripts/install.ps1)")
    raise RuntimeError(
        "no speedtest method available: install the Ookla CLI (scripts/install.ps1) "
        "or `pip install speedtest-cli`"
    )


def publish(result):
    """Set Prometheus metrics from a speedtest result dict."""
    if result.get("download_mbps") is not None:
        M.L(M.bandwidth_mbps, "down").set(result["download_mbps"])
    if result.get("upload_mbps") is not None:
        M.L(M.bandwidth_mbps, "up").set(result["upload_mbps"])
    if result.get("idle_latency_ms") is not None:
        M.L(M.bandwidth_latency, "idle").set(result["idle_latency_ms"])
    if result.get("download_latency_ms") is not None:
        M.L(M.bandwidth_latency, "download").set(result["download_latency_ms"])
    if result.get("upload_latency_ms") is not None:
        M.L(M.bandwidth_latency, "upload").set(result["upload_latency_ms"])
    if result.get("packet_loss_ratio") is not None:
        M.L(M.bandwidth_loss).set(result["packet_loss_ratio"])
    M.L(M.bandwidth_last_run).set(time.time())


class BandwidthCollector(Collector):
    name = "bandwidth"
    start_delay = 30   # don't fire a speedtest the instant the exporter (re)starts

    def collect(self):
        result = run_speedtest(self.cfg)
        publish(result)
        return result
