"""Root-cause analysis of a diagnostic report.

Two layers:

  * :func:`summarize_rules` — deterministic heuristics that correlate the signals
    (Wi-Fi RSSI / AP stickiness / channel congestion / gateway-vs-internet latency
    / bufferbloat / DNS) into plain-language findings. No API key required; this is
    what ``diagnose.py`` embeds in every report.
  * :func:`analyze_with_llm` — optional single grounded Anthropic API call that turns
    the evidence + rule findings into a narrative diagnosis with prioritized fixes.
    Enabled with ``--llm`` (and ``ANTHROPIC_API_KEY`` / ``analyze.llm_enabled``).

It can also pull recent trends from Prometheus to add historical context (best
effort — it degrades gracefully if Prometheus isn't reachable).

Usage::

    python -m netmon.analyze                 # newest report (or run a fresh one)
    python -m netmon.analyze --report PATH    # analyze a specific report
    python -m netmon.analyze --llm            # add the LLM diagnosis
    python -m netmon.analyze --window 3h      # Prometheus trend window
"""

import argparse
import glob
import json
import logging
import math
import os

import requests

from .config import ROOT, load_config
from .env import load_dotenv

log = logging.getLogger("netmon.analyze")

REPORTS_DIR = os.path.join(ROOT, "reports")


def _isnum(x):
    return isinstance(x, (int, float)) and not math.isnan(x)


# --------------------------------------------------------------------------- #
# Rule-based heuristics
# --------------------------------------------------------------------------- #
def summarize_rules(report):
    """Return {'findings': [str, ...]} derived from a diagnostic report dict."""
    findings = []
    wifi = report.get("wifi") or {}
    scan = report.get("wifi_scan") or {}
    lat = report.get("latency") or {}
    dns = report.get("dns") or {}
    bw = report.get("bandwidth") or {}

    rssi = wifi.get("rssi_dbm")
    ap = wifi.get("ap") or wifi.get("ssid") or wifi.get("bssid") or "unknown"
    connected = wifi.get("connected")

    if not connected:
        findings.append("Wi-Fi is not connected on this host.")
    else:
        if _isnum(rssi):
            if rssi < -75:
                findings.append(
                    "Very weak Wi-Fi signal (RSSI %.0f dBm) on %s — at this level "
                    "throughput collapses and frames are retransmitted, which directly "
                    "causes stalls. Improve placement or move this device/AP." % (rssi, ap))
            elif rssi < -70:
                findings.append("Weak Wi-Fi signal (RSSI %.0f dBm) on %s." % (rssi, ap))

        # "Sticky client": a clearly stronger AP (esp. same SSID family) is visible.
        cur_bssid = wifi.get("bssid")
        aps = scan.get("aps") or []
        if cur_bssid and _isnum(rssi):
            ssid = wifi.get("ssid") or ""
            fam = ssid.split("_")[0] if "_" in ssid else ssid
            stronger = [a for a in aps
                        if a.get("bssid") != cur_bssid and _isnum(a.get("rssi_dbm"))
                        and a["rssi_dbm"] >= rssi + 8]
            fam_stronger = [a for a in stronger if fam and (a.get("ssid") or "").startswith(fam)]
            best = max(fam_stronger or stronger, key=lambda a: a["rssi_dbm"], default=None)
            if best:
                findings.append(
                    "A stronger AP is visible (%s '%s' %.0f dBm vs current %.0f dBm) — "
                    "this device may be 'sticking' to a weaker AP/extender instead of "
                    "roaming. Consider band-steering/roaming-aggressiveness settings or "
                    "rejoining the stronger AP." % (best.get("bssid"), best.get("ssid"),
                                                    best["rssi_dbm"], rssi))

        # Channel congestion on the current channel.
        occ = scan.get("occupancy") or []
        cur_ch = wifi.get("channel")
        cur_band = wifi.get("band")
        for o in occ:
            same_ch = str(o.get("channel")) == str(cur_ch)
            same_band = (not cur_band) or o.get("band") == cur_band
            if cur_ch is not None and same_ch and same_band and o.get("count", 0) >= 3:
                findings.append(
                    "Your Wi-Fi channel (%s ch %s) has %d visible APs — co-channel "
                    "contention/interference. Try a less crowded channel." % (
                        o["band"], o["channel"], o["count"]))

    # Latency / loss: localize to gateway (local Wi-Fi/LAN) vs internet (ISP/path).
    gw = lat.get("gateway") or {}
    inet = {k: d for k, d in lat.items() if k != "gateway"}
    inet_loss = [d.get("loss_ratio") for d in inet.values() if _isnum(d.get("loss_ratio"))]
    worst_loss = max(inet_loss) if inet_loss else 0.0
    gw_loss = gw.get("loss_ratio") if _isnum(gw.get("loss_ratio")) else 0.0
    if worst_loss > 0.02 or gw_loss > 0.02:
        if gw_loss > 0.02:
            findings.append(
                "Packet loss to your own gateway (%.0f%%) — this is a *local* "
                "Wi-Fi/LAN problem (signal/interference), not the ISP." % (gw_loss * 100))
        else:
            findings.append(
                "Packet loss to the internet (%.0f%%) while the gateway is clean — "
                "points to the ISP or path beyond your router." % (worst_loss * 100))

    gw_rtt = gw.get("rtt_avg")
    if _isnum(gw_rtt) and gw_rtt > 30:
        findings.append(
            "High latency to your own router (%.0f ms avg) — typically weak or "
            "contended Wi-Fi between this PC and the AP." % gw_rtt)

    # Bufferbloat — the classic 'everything freezes when something downloads'.
    if bw and not bw.get("error"):
        idle = bw.get("idle_latency_ms")
        dl = bw.get("download_latency_ms")
        ul = bw.get("upload_latency_ms")
        if _isnum(idle) and _isnum(dl) and (dl - idle) > 150:
            findings.append(
                "Severe bufferbloat: latency rises from %.0f ms idle to %.0f ms under "
                "download load (+%.0f ms). When any device saturates the link, "
                "everything stalls — this strongly matches 'streaming freezes'. Fix "
                "with SQM/QoS (e.g. cake/fq_codel on the router or an OpenWrt device) "
                "and identify the bandwidth hog." % (idle, dl, dl - idle))
        elif _isnum(idle) and _isnum(ul) and (ul - idle) > 150:
            findings.append(
                "Bufferbloat under upload: latency rises from %.0f ms to %.0f ms "
                "(+%.0f ms) — uploads (backups, cloud sync, video calls) will hurt "
                "everything else. Apply SQM/QoS." % (idle, ul, ul - idle))

        dlm = bw.get("download_mbps")
        if _isnum(dlm) and dlm < 300 and connected and _isnum(rssi) and rssi <= -65:
            findings.append(
                "Download (%.0f Mbps) is likely capped by Wi-Fi: this host is on %s at "
                "%.0f dBm. Run a wired test to see your true fiber speed." % (dlm, ap, rssi))

    # DNS: router resolver vs public resolvers.
    rt = dns.get("router") or {}
    pub = [d.get("avg_ms") for k, d in dns.items() if k != "router" and _isnum(d.get("avg_ms"))]
    if (rt.get("failures") or 0) > 0:
        findings.append(
            "Your router did not answer %d DNS queries during the test — intermittent "
            "router-DNS failures cause pages to hang before loading. Consider pointing "
            "DNS at 1.1.1.1 / 8.8.8.8." % rt["failures"])
    elif _isnum(rt.get("avg_ms")) and pub and rt["avg_ms"] > 100 and rt["avg_ms"] > 2 * min(pub):
        findings.append(
            "Router DNS is slow (%.0f ms) vs public resolvers (%.0f ms) — switching "
            "DNS to 1.1.1.1 / 8.8.8.8 will speed up browsing." % (rt["avg_ms"], min(pub)))

    if not findings:
        findings.append("No obvious problems in this snapshot — metrics look healthy.")
    return {"findings": findings}


# --------------------------------------------------------------------------- #
# Prometheus trends (optional, best-effort)
# --------------------------------------------------------------------------- #
def _prom_query(url, query, timeout=5):
    """Run an instant PromQL query, return the first scalar value or None."""
    try:
        r = requests.get("%s/api/v1/query" % url.rstrip("/"),
                         params={"query": query}, timeout=timeout)
        result = r.json().get("data", {}).get("result", [])
        if result:
            return float(result[0]["value"][1])
    except Exception as exc:
        log.debug("prom query failed (%s): %s", query, exc)
    return None


def recent_trends(cfg, window="1h"):
    """Pull a few _over_time aggregates from Prometheus for historical context."""
    url = cfg["analyze"].get("prometheus_url", "http://localhost:9090")
    w = window
    queries = {
        "min_rssi_dbm": "min(min_over_time(netmon_wifi_rssi_dbm[%s]))" % w,
        "worst_loss_ratio": "max(max_over_time(netmon_latency_loss_ratio{target!=\"gateway\"}[%s]))" % w,
        "peak_rtt_ms": "max(max_over_time(netmon_latency_rtt_ms{stat=\"avg\",target!=\"gateway\"}[%s]))" % w,
        "peak_dns_ms": "max(max_over_time(netmon_dns_resolve_ms[%s]))" % w,
        "min_download_mbps": "min(min_over_time(netmon_bandwidth_mbps{direction=\"down\"}[%s]))" % w,
    }
    trends = {}
    for name, q in queries.items():
        val = _prom_query(url, q)
        if val is not None:
            trends[name] = val
    return trends


def trend_findings(trends, window):
    out = []
    if not trends:
        return out
    bits = []
    if "min_rssi_dbm" in trends:
        bits.append("min RSSI %.0f dBm" % trends["min_rssi_dbm"])
    if "worst_loss_ratio" in trends:
        bits.append("worst loss %.0f%%" % (trends["worst_loss_ratio"] * 100))
    if "peak_rtt_ms" in trends:
        bits.append("peak RTT %.0f ms" % trends["peak_rtt_ms"])
    if "peak_dns_ms" in trends:
        bits.append("peak DNS %.0f ms" % trends["peak_dns_ms"])
    if "min_download_mbps" in trends:
        bits.append("min download %.0f Mbps" % trends["min_download_mbps"])
    if bits:
        out.append("Over the last %s: %s." % (window, ", ".join(bits)))
    return out


# --------------------------------------------------------------------------- #
# Optional LLM diagnosis
# --------------------------------------------------------------------------- #
def analyze_with_llm(report, rule_findings, trends, cfg):
    """Single grounded Anthropic call. Returns text, or an explanatory string."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "(LLM disabled: set ANTHROPIC_API_KEY to enable.)"
    try:
        import anthropic
    except ImportError:
        return "(LLM unavailable: run `pip install anthropic`.)"

    evidence = {
        "report": report,
        "rule_findings": rule_findings.get("findings", []),
        "prometheus_trends": trends,
    }
    system = (
        "You are a senior network engineer debugging a home network: Bell fiber, a "
        "Home Hub plus a 2.4 GHz and a 5 GHz Wi-Fi extender. The owner reports "
        "intermittent slowdowns (streaming freezes, sluggish browsing). You are given "
        "a JSON snapshot of measurements plus rule-based findings. Diagnose the most "
        "LIKELY root cause(s), strictly grounded in the evidence — do not invent "
        "numbers. Then give a short, prioritized list of concrete fixes the owner can "
        "actually do. Be concise and practical."
    )
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=cfg["analyze"].get("model", "claude-opus-4-8"),
        max_tokens=1200,
        system=system,
        messages=[{"role": "user",
                   "content": "Evidence:\n```json\n%s\n```" % json.dumps(evidence, default=str, indent=2)}],
    )
    return "".join(block.text for block in msg.content if getattr(block, "type", None) == "text")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _latest_report():
    files = sorted(glob.glob(os.path.join(REPORTS_DIR, "diag-*.json")))
    return files[-1] if files else None


def load_report(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="NetworkMonitor root-cause analysis")
    parser.add_argument("--report", help="path to a diag-*.json report (default: newest)")
    parser.add_argument("--llm", action="store_true", help="add an LLM narrative diagnosis")
    parser.add_argument("--window", default="1h", help="Prometheus trend window (e.g. 1h, 6h)")
    parser.add_argument("--no-speedtest", action="store_true",
                        help="if generating a fresh report, skip the speedtest")
    parser.add_argument("--config", help="path to config.yaml")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config(args.config)

    path = args.report or _latest_report()
    if path:
        log.info("analyzing report: %s", path)
        report = load_report(path)
    else:
        log.info("no existing report — running a fresh diagnostic")
        from .diagnose import run_diagnostics
        report = run_diagnostics(cfg, do_speedtest=not args.no_speedtest)

    rule_findings = report.get("analysis") or summarize_rules(report)
    trends = recent_trends(cfg, args.window)

    print("\n=== Rule-based findings ===")
    for f in rule_findings.get("findings", []):
        print(" - " + f)
    for t in trend_findings(trends, args.window):
        print(" - " + t)

    if args.llm or cfg["analyze"].get("llm_enabled"):
        print("\n=== LLM diagnosis ===")
        print(analyze_with_llm(report, rule_findings, trends, cfg))


if __name__ == "__main__":
    main()
