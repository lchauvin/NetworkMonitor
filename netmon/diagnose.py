"""On-demand diagnostic battery.

Runs the full set of probes once (Wi-Fi association + scan, latency/loss/jitter,
DNS timing, NIC counters, device list, traceroutes, and a speedtest), then writes
a structured JSON report and a human-readable Markdown report into ``reports/``.
A rule-based root-cause summary (from ``analyze.py``) is appended automatically.

Usage::

    python -m netmon.diagnose                 # full battery (incl. speedtest)
    python -m netmon.diagnose --no-speedtest  # skip the bandwidth test (faster)
    python -m netmon.diagnose --wifi-scan     # just print visible APs and exit
"""

import argparse
import datetime as dt
import json
import logging
import os
import re
import time

from .config import ROOT, load_config
from .env import load_dotenv
from .util import resolve_host, run

log = logging.getLogger("netmon.diagnose")

REPORTS_DIR = os.path.join(ROOT, "reports")

_HOP_RE = re.compile(r"^\s*(\d+)\s+(.*\S)\s*$")
_MS_RE = re.compile(r"(\d+)\s*ms")
_HOST_RE = re.compile(r"([0-9]{1,3}(?:\.[0-9]{1,3}){3})|([A-Za-z0-9\-\.]+\.[A-Za-z]{2,})")


def traceroute(host, max_hops=20, timeout_ms=1000):
    """Run tracert and return {target, hops:[...], raw}."""
    rc, out = run(["tracert", "-d", "-h", str(max_hops), "-w", str(timeout_ms), host],
                  timeout=max_hops * 4 + 10)
    hops = []
    for line in out.splitlines():
        m = _HOP_RE.match(line)
        if not m or not m.group(1).isdigit():
            continue
        rest = m.group(2)
        times = [int(x) for x in _MS_RE.findall(rest)]
        host_m = None
        # last token that looks like an IP/host
        for token in reversed(rest.split()):
            hm = _HOST_RE.fullmatch(token)
            if hm:
                host_m = token
                break
        hops.append({
            "hop": int(m.group(1)),
            "host": host_m,
            "rtt_ms": min(times) if times else None,
            "timeout": "*" in rest and not times,
        })
    return {"target": host, "hops": hops, "raw": out.strip()}


def run_diagnostics(cfg, do_speedtest=True):
    """Run the full battery and return a report dict."""
    from .collectors.latency import LatencyCollector
    from .collectors.wifi import WifiCollector, WifiScanCollector
    from .collectors.dns import DnsCollector
    from .collectors.system import SystemCollector
    from .collectors.devices import DevicesCollector

    report = {"timestamp": dt.datetime.now().isoformat(timespec="seconds"),
              "probe": cfg.get("probe")}

    log.info("collecting Wi-Fi, latency, DNS, devices ...")
    report["wifi"] = WifiCollector(cfg, 0).collect()
    report["wifi_scan"] = WifiScanCollector(cfg, 0).collect()
    report["latency"] = LatencyCollector(cfg, 0).collect()
    report["dns"] = DnsCollector(cfg, 0).collect()
    report["devices"] = DevicesCollector(cfg, 0).collect()

    sysc = SystemCollector(cfg, 0)
    sysc.collect()
    time.sleep(1.0)
    report["system"] = sysc.collect()

    log.info("running traceroutes ...")
    tr_targets = [("gateway", resolve_host("auto")), ("cloudflare", "1.1.1.1"),
                  ("google_dns", "8.8.8.8")]
    report["traceroute"] = {name: traceroute(host)
                            for name, host in tr_targets if host}

    if do_speedtest:
        log.info("running speedtest (this uses bandwidth) ...")
        try:
            from .collectors.bandwidth import run_speedtest
            report["bandwidth"] = run_speedtest(cfg)
        except Exception as exc:
            log.warning("speedtest failed: %s", exc)
            report["bandwidth"] = {"error": str(exc)}

    # Rule-based root-cause summary (best-effort; never fail the report on this).
    try:
        from .analyze import summarize_rules
        report["analysis"] = summarize_rules(report)
    except Exception as exc:
        log.warning("analysis failed: %s", exc)
        report["analysis"] = {"findings": [], "error": str(exc)}

    return report


def _fmt(x, suffix="", nd=0):
    if x is None or (isinstance(x, float) and x != x):
        return "n/a"
    if isinstance(x, float):
        return ("%.{}f%s".format(nd)) % (x, suffix)
    return "%s%s" % (x, suffix)


def render_markdown(r):
    """Render a report dict as a readable Markdown string."""
    out = ["# Network diagnostic — %s" % r.get("timestamp", ""), ""]

    a = r.get("analysis") or {}
    if a.get("findings"):
        out += ["## Summary", ""]
        for f in a["findings"]:
            out.append("- %s" % f)
        out.append("")

    w = r.get("wifi") or {}
    out += ["## Wi-Fi", ""]
    if w.get("connected"):
        out += [
            "- **AP:** %s (`%s`)" % (w.get("ap"), w.get("bssid")),
            "- **SSID / band / channel:** %s / %s / %s" % (w.get("ssid"), w.get("band"), w.get("channel")),
            "- **RSSI / signal:** %s dBm / %s" % (_fmt(w.get("rssi_dbm")), _fmt((w.get("signal_ratio") or 0) * 100, "%")),
            "- **Link rate (rx/tx):** %s / %s Mbps" % (_fmt(w.get("rx_mbps")), _fmt(w.get("tx_mbps"))),
            "- **Radio:** %s" % w.get("radio"),
        ]
    else:
        out.append("- **Not connected**")
    out.append("")

    occ = (r.get("wifi_scan") or {}).get("occupancy") or []
    if occ:
        out += ["## Channel congestion (visible APs)", "", "| Band | Channel | APs |", "|---|---|---|"]
        for o in occ:
            out.append("| %s | %s | %s |" % (o["band"], o["channel"], o["count"]))
        out.append("")

    lat = r.get("latency") or {}
    if lat:
        out += ["## Latency", "", "| Target | avg RTT | min | max | loss | jitter |",
                "|---|---|---|---|---|---|"]
        for name, d in lat.items():
            out.append("| %s | %s | %s | %s | %s | %s |" % (
                name, _fmt(d.get("rtt_avg"), " ms"), _fmt(d.get("rtt_min"), " ms"),
                _fmt(d.get("rtt_max"), " ms"), _fmt((d.get("loss_ratio") or 0) * 100, "%"),
                _fmt(d.get("jitter_ms"), " ms", 1)))
        out.append("")

    dns = r.get("dns") or {}
    if dns:
        out += ["## DNS", "", "| Resolver | host | avg | failures |", "|---|---|---|---|"]
        for name, d in dns.items():
            out.append("| %s | %s | %s | %s |" % (
                name, d.get("host"), _fmt(d.get("avg_ms"), " ms", 1), d.get("failures")))
        out.append("")

    bw = r.get("bandwidth") or {}
    if bw and not bw.get("error"):
        out += ["## Bandwidth (speedtest)", "",
                "- **Download / Upload:** %s / %s Mbps" % (_fmt(bw.get("download_mbps"), nd=1), _fmt(bw.get("upload_mbps"), nd=1)),
                "- **Latency idle / down / up:** %s / %s / %s ms" % (
                    _fmt(bw.get("idle_latency_ms"), nd=1), _fmt(bw.get("download_latency_ms"), nd=1),
                    _fmt(bw.get("upload_latency_ms"), nd=1)),
                "- **Packet loss:** %s" % _fmt((bw.get("packet_loss_ratio") or 0) * 100, "%"),
                "- **Server / ISP:** %s / %s" % (bw.get("server"), bw.get("isp")),
                ""]
    elif bw.get("error"):
        out += ["## Bandwidth (speedtest)", "", "- error: %s" % bw["error"], ""]

    dev = r.get("devices") or {}
    if dev:
        out += ["## Devices", "", "- **Active hosts (ARP):** %s" % dev.get("count"), ""]

    tr = r.get("traceroute") or {}
    if tr:
        out += ["## Traceroutes", ""]
        for name, t in tr.items():
            last = next((h for h in reversed(t["hops"]) if h.get("rtt_ms") is not None), None)
            out.append("- **%s** (%s): %d hops%s" % (
                name, t["target"], len(t["hops"]),
                ", final %s ms" % last["rtt_ms"] if last else ""))
        out.append("")

    return "\n".join(out)


def save_report(report):
    """Write JSON + Markdown reports; return (json_path, md_path)."""
    os.makedirs(REPORTS_DIR, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = os.path.join(REPORTS_DIR, "diag-%s.json" % stamp)
    md_path = os.path.join(REPORTS_DIR, "diag-%s.md" % stamp)
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, default=str)
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(render_markdown(report))
    return json_path, md_path


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="NetworkMonitor on-demand diagnostics")
    parser.add_argument("--no-speedtest", action="store_true", help="skip the speedtest")
    parser.add_argument("--wifi-scan", action="store_true",
                        help="just list visible APs (for filling in the AP map) and exit")
    parser.add_argument("--config", help="path to config.yaml")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config(args.config)

    if args.wifi_scan:
        from .collectors.wifi import read_scan, ap_name
        for ap in sorted(read_scan(), key=lambda a: (a.get("band") or "", -(a.get("rssi_dbm") or -999))):
            print("%-18s %-22s %-8s ch %-4s %s dBm  -> %s" % (
                ap["bssid"], (ap.get("ssid") or "")[:22], ap.get("band"),
                ap.get("channel"), _fmt(ap.get("rssi_dbm")), ap_name(cfg, ap["bssid"])))
        return

    report = run_diagnostics(cfg, do_speedtest=not args.no_speedtest)
    json_path, md_path = save_report(report)
    print(render_markdown(report))
    print("\nSaved:\n  %s\n  %s" % (json_path, md_path))


if __name__ == "__main__":
    main()
