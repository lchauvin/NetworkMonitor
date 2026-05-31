"""Prometheus metric definitions.

All metrics carry a ``probe`` label (the monitoring host's name) so additional
probes can be added later without colliding. Call :func:`set_probe` once at
startup; collectors then use the ``L(...)`` helper which prepends the probe label.

Metrics whose label sets change over time (current AP, Wi-Fi scan results, the
device list) are rebuilt each cycle: call ``metric.clear()`` then set the current
children, so stale series disappear instead of lingering.
"""

from prometheus_client import Counter, Gauge

PROBE = "main-pc"


def set_probe(name):
    global PROBE
    PROBE = name


# --- collector health -------------------------------------------------------
collector_last_run = Gauge(
    "netmon_collector_last_run_timestamp", "Unix time of last successful run",
    ["probe", "collector"],
)
collector_duration = Gauge(
    "netmon_collector_duration_seconds", "Duration of last collector run",
    ["probe", "collector"],
)
collector_errors = Counter(
    "netmon_collector_errors_total", "Collector run errors",
    ["probe", "collector"],
)

# --- latency / loss / jitter ------------------------------------------------
latency_rtt = Gauge(
    "netmon_latency_rtt_ms", "ICMP round-trip time (ms)",
    ["probe", "target", "stat"],   # stat = min|avg|max
)
latency_loss = Gauge(
    "netmon_latency_loss_ratio", "ICMP packet loss ratio (0-1)",
    ["probe", "target"],
)
latency_jitter = Gauge(
    "netmon_latency_jitter_ms", "ICMP RTT jitter (stddev, ms)",
    ["probe", "target"],
)

# --- wifi (current association) --------------------------------------------
wifi_connected = Gauge(
    "netmon_wifi_connected", "1 if the Wi-Fi interface is connected", ["probe"],
)
wifi_rssi = Gauge("netmon_wifi_rssi_dbm", "Wi-Fi RSSI (dBm)", ["probe"])
wifi_signal = Gauge("netmon_wifi_signal_ratio", "Wi-Fi signal quality (0-1)", ["probe"])
wifi_channel = Gauge("netmon_wifi_channel", "Current Wi-Fi channel", ["probe"])
wifi_link_rate = Gauge(
    "netmon_wifi_link_rate_mbps", "Negotiated Wi-Fi link rate (Mbps)",
    ["probe", "direction"],         # direction = rx|tx
)
# Info-style: value is always 1; the labels describe the current AP. Cleared and
# re-set each cycle so only the current association is present.
wifi_ap_info = Gauge(
    "netmon_wifi_ap_info", "Current AP (value always 1)",
    ["probe", "ap", "bssid", "ssid", "band", "radio"],
)

# --- wifi scan (all visible APs) -------------------------------------------
wifi_scan_rssi = Gauge(
    "netmon_wifi_scan_rssi_dbm", "RSSI of a visible AP (dBm)",
    ["probe", "ap", "bssid", "ssid", "band", "channel"],
)
wifi_channel_occupancy = Gauge(
    "netmon_wifi_channel_occupancy", "Count of visible APs on a channel",
    ["probe", "band", "channel", "current"],
)

# --- dns --------------------------------------------------------------------
dns_resolve = Gauge(
    "netmon_dns_resolve_ms", "DNS resolution time (ms)",
    ["probe", "resolver", "domain"],
)
dns_failures = Counter(
    "netmon_dns_failures_total", "DNS resolution failures",
    ["probe", "resolver"],
)

# --- system NIC -------------------------------------------------------------
net_throughput = Gauge(
    "netmon_net_throughput_bytes", "NIC throughput (bytes/sec)",
    ["probe", "direction"],         # direction = rx|tx
)
net_errors = Counter(
    "netmon_net_errors_total", "NIC error count", ["probe", "direction"],
)
net_drops = Counter(
    "netmon_net_drops_total", "NIC dropped packet count", ["probe", "direction"],
)

# --- bandwidth (speedtest) --------------------------------------------------
bandwidth_mbps = Gauge(
    "netmon_bandwidth_mbps", "Speedtest throughput (Mbps)",
    ["probe", "direction"],         # direction = down|up
)
bandwidth_latency = Gauge(
    "netmon_bandwidth_latency_ms", "Speedtest latency (ms)",
    ["probe", "kind"],              # kind = idle|download|upload
)
bandwidth_loss = Gauge(
    "netmon_bandwidth_packet_loss_ratio", "Speedtest packet loss ratio (0-1)",
    ["probe"],
)
bandwidth_last_run = Gauge(
    "netmon_bandwidth_last_run_timestamp", "Unix time of last speedtest", ["probe"],
)

# --- devices ----------------------------------------------------------------
devices_active = Gauge(
    "netmon_devices_active", "Active devices seen in the ARP table", ["probe"],
)
device_present = Gauge(
    "netmon_device_present", "1 if a known device is present (by MAC)",
    ["probe", "device"],
)


def L(metric, *label_values):
    """Return the child of ``metric`` with PROBE prepended to the label values."""
    return metric.labels(PROBE, *label_values)
