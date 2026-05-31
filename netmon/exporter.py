"""Exporter entrypoint.

Starts a Prometheus ``/metrics`` HTTP server and runs each collector in its own
thread on its configured interval, storing the latest readings in shared State.
When alerting is enabled it also runs an alert-evaluation loop.

Run it with::

    python -m netmon.exporter            # serve metrics forever
    python -m netmon.exporter --once     # run each collector once and print (debug)
"""

import argparse
import json
import logging
import signal
import threading
import time

from prometheus_client import start_http_server

from . import metrics as M
from .config import load_config
from .env import load_dotenv
from .state import State

log = logging.getLogger("netmon.exporter")


def build_collectors(cfg):
    """Instantiate the enabled collectors as (collector, interval) pairs."""
    from .collectors.latency import LatencyCollector
    from .collectors.wifi import WifiCollector, WifiScanCollector
    from .collectors.dns import DnsCollector
    from .collectors.system import SystemCollector

    iv = cfg["intervals"]
    collectors = [
        LatencyCollector(cfg, iv["latency"]),
        WifiCollector(cfg, iv["wifi"]),
        WifiScanCollector(cfg, iv["wifi_scan"]),
        DnsCollector(cfg, iv["dns"]),
        SystemCollector(cfg, iv["system"]),
    ]

    # Optional collectors (added in later phases). Import lazily so the exporter
    # still starts if a module/dependency is missing.
    try:
        from .collectors.devices import DevicesCollector
        collectors.append(DevicesCollector(cfg, iv["devices"]))
    except Exception as exc:
        log.info("devices collector unavailable: %s", exc)
    try:
        from .collectors.bandwidth import BandwidthCollector
        if cfg["targets"]["bandwidth"].get("enabled", True):
            collectors.append(BandwidthCollector(cfg, iv["bandwidth"]))
    except Exception as exc:
        log.info("bandwidth collector unavailable: %s", exc)

    return collectors


def _run_collector(collector, state, stop):
    """Loop: run one collector on its interval until ``stop`` is set."""
    if getattr(collector, "start_delay", 0):
        stop.wait(collector.start_delay)
    while not stop.is_set():
        start = time.time()
        try:
            readings = collector.collect()
            state.update(collector.name, readings)
            M.L(M.collector_last_run, collector.name).set(time.time())
        except Exception:
            M.L(M.collector_errors, collector.name).inc()
            log.exception("collector %s failed", collector.name)
        finally:
            M.L(M.collector_duration, collector.name).set(time.time() - start)
        stop.wait(collector.interval)


def _start_alert_loop(cfg, state, stop):
    """Start the alert-evaluation thread if alerting is enabled and available."""
    if not cfg["alerts"].get("enabled", True):
        return None
    try:
        from .alerts import AlertManager
    except Exception as exc:
        log.info("alerting unavailable: %s", exc)
        return None

    manager = AlertManager(cfg)
    interval = cfg["intervals"].get("alert_eval", 15)

    def loop():
        while not stop.is_set():
            try:
                manager.evaluate(state.snapshot())
            except Exception:
                log.exception("alert evaluation failed")
            stop.wait(interval)

    t = threading.Thread(target=loop, name="alerts", daemon=True)
    t.start()
    return t


def run(cfg):
    M.set_probe(cfg.get("probe", "main-pc"))
    state = State()
    stop = threading.Event()

    host = cfg["exporter"]["host"]
    port = int(cfg["exporter"]["port"])
    start_http_server(port, addr=host)
    log.info("metrics on http://%s:%d/metrics (probe=%s)", host, port, M.PROBE)

    threads = []
    for c in build_collectors(cfg):
        t = threading.Thread(target=_run_collector, args=(c, state, stop),
                             name=c.name, daemon=True)
        t.start()
        threads.append(t)
        log.info("started collector %s (every %ss)", c.name, c.interval)

    _start_alert_loop(cfg, state, stop)

    def _stop(*_):
        log.info("shutting down")
        stop.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    while not stop.is_set():
        time.sleep(0.5)


def run_once(cfg):
    """Run each collector (twice for rate-based ones) and print readings."""
    M.set_probe(cfg.get("probe", "main-pc"))
    state = State()
    collectors = build_collectors(cfg)
    # First pass establishes baselines for rate-based collectors.
    for c in collectors:
        try:
            c.collect()
        except Exception:
            log.exception("collector %s failed (pass 1)", c.name)
    time.sleep(1.5)
    for c in collectors:
        try:
            readings = c.collect()
            state.update(c.name, readings)
            print("\n=== %s ===" % c.name)
            print(json.dumps(readings, indent=2, default=str))
        except Exception:
            log.exception("collector %s failed", c.name)


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="NetworkMonitor exporter")
    parser.add_argument("--once", action="store_true",
                        help="run each collector once, print readings, and exit")
    parser.add_argument("--config", help="path to config.yaml")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    cfg = load_config(args.config)
    if args.once:
        run_once(cfg)
    else:
        run(cfg)


if __name__ == "__main__":
    main()
