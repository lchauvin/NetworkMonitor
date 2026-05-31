# NetworkMonitor-v2

Always-on monitoring, alerting, and debugging for a home network (built for a Bell
fiber setup: Home Hub + a 2.4 GHz and a 5 GHz Wi-Fi extender). It continuously
records the metrics that explain slowdowns, visualizes them in Grafana, pushes a
phone notification when things degrade — with a hint at the likely cause — and
provides an on-demand diagnostic + root-cause toolkit.

## What it measures

| Area | Metrics |
|---|---|
| **Latency** | RTT (min/avg/max), packet loss, jitter — to the gateway, 1.1.1.1, 8.8.8.8 |
| **Wi-Fi** | RSSI, signal %, band, channel, link rate, **which AP/extender you're on**, roaming |
| **Wi-Fi scan** | every visible AP's signal + **per-channel congestion** |
| **DNS** | resolution time per resolver (router / Cloudflare / Google) and failures |
| **Bandwidth** | download/upload Mbps + **idle vs loaded latency (bufferbloat)** via Ookla speedtest |
| **System** | NIC throughput, errors, drops |
| **Devices** | active host count (ARP); optional presence of named devices |

## Architecture

```
[ native Windows ]                              [ Docker ]
collectors -> /metrics (:9275) <-- scrape --  Prometheus (:9090) -> Grafana (:3001)
     |
     '-> alert loop -(threshold breach)-> ntfy.sh push (phone)

diagnose.py -> reports/diag-*.{json,md}     analyze.py -> rule-based (+ optional LLM) root cause
```

The **collector runs natively on Windows** (it needs `netsh`/Wi-Fi, which a Docker
Linux container can't access). **Prometheus + Grafana run in Docker.** Prometheus
reaches the host collector via `host.docker.internal:9275`.

> **Port notes (this machine):** the exporter uses **9275** because 9000 is taken by
> Docker/MinIO, and Grafana is published on **3001** because 3000 is taken by a node
> dev server. To change them, edit `exporter.port` (config) + the target in
> `docker/prometheus/prometheus.yml`, and the `3001:3000` mapping in
> `docker/docker-compose.yml`.

## Prerequisites

- Windows 10/11, on **Wi-Fi** (so Wi-Fi metrics are meaningful)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (set it to start at login)
- Python 3.8+ (3.11/3.12 recommended; deps install fine on 3.8 too)

## Quick start

```powershell
# from D:\Python\NetworkMonitor-v2
.\scripts\install.ps1          # venv + deps + speedtest CLI + config + docker compose up
# edit config\config.yaml  (set your ntfy topic; fill in AP BSSIDs - see below)
.\scripts\run-exporter.ps1     # start collecting (Ctrl+C to stop)
```

Then open **Grafana -> http://localhost:3001** (admin / admin) -> the **Network
Overview** dashboard is auto-provisioned.

To run it permanently in the background (survives reboots):

```powershell
# elevated PowerShell:
.\scripts\register-task.ps1            # at boot, as SYSTEM
Start-ScheduledTask -TaskName "NetworkMonitor Exporter"
```

## Configuration (`config/config.yaml`)

Copy of `config.example.yaml`; every key has a documented default, so you only need
to set what you care about. The important ones:

- **`ntfy.topic`** — pick a long, hard-to-guess string, then subscribe to it in the
  [ntfy app](https://ntfy.sh/) on your phone. Until you set this, alerts are logged
  but not pushed.
- **`wifi.ap_map`** — map each AP's BSSID to a friendly name so the dashboard shows
  *which* AP you're on. List your BSSIDs with:

  ```powershell
  .\scripts\diagnose.ps1 -WifiScan
  ```

- **`alerts.rules`** — thresholds (RSSI, loss, RTT, DNS, download/upload, bufferbloat).
- **`devices.known`** — optional MAC → name for presence tracking.

## Debugging tools

```powershell
.\scripts\diagnose.ps1            # full battery: pings, traceroutes, Wi-Fi scan, DNS, speedtest
.\scripts\diagnose.ps1 -NoSpeedtest
.\scripts\analyze.ps1             # rule-based root cause of the newest report + Prometheus trends
.\scripts\analyze.ps1 -Llm        # add an LLM narrative diagnosis (needs ANTHROPIC_API_KEY)
```

Reports are written to `reports\diag-*.json` and `reports\diag-*.md`. The Markdown
report includes a plain-language **Summary** of likely problems.

## Alerts

The exporter evaluates thresholds every `intervals.alert_eval` seconds with
debounce + cooldown, and pushes to ntfy on breach (and again on recovery). Each
alert body includes a one-line context snapshot (AP / RSSI / loss / RTT / DNS /
bufferbloat) so you get the likely *why*, not just the *what*.

## Running the stack

```powershell
.\scripts\stack-up.ps1     # docker compose up -d  (Prometheus + Grafana)
.\scripts\stack-down.ps1   # docker compose down   (data persists in volumes)
```

## Troubleshooting

- **Prometheus target down** — make sure the exporter is running
  (`http://localhost:9275/metrics`) and that `docker/prometheus/prometheus.yml`
  points at `host.docker.internal:9275`.
- **No Wi-Fi metrics** — `netsh wlan show interfaces` must work; the host must be on
  Wi-Fi (not Ethernet). Field names assume an English Windows install.
- **Port already in use** — change `exporter.port` (and the Prometheus target), or
  the published `3001`/`9090` ports in `docker/docker-compose.yml`.
- **Speedtest fails** — re-run `.\scripts\install.ps1` (it downloads the Ookla CLI
  and accepts its license), or `pip install speedtest-cli` as a fallback.
- **Logs** — the background job writes to `logs\exporter.log`.

## Roadmap / optional

- **Bell Home Hub scraping** — per-device / per-AP truth straight from the router
  (`netmon/collectors/router.py` is a pluggable stub). Brittle and login-specific;
  add once the hub model + UI are confirmed.
- **Second probe** — every metric is `probe`-labeled, so a laptop or Raspberry Pi
  can push its own Wi-Fi readings to compare signal at different spots.
