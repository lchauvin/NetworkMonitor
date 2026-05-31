"""Collector base class.

A collector knows its name and how often to run. ``collect()`` does the work:
it updates Prometheus metrics *and* returns a plain dict snapshot of its readings.
The returned dict is stored in shared state so the alert loop and the on-demand
diagnostic tools can reuse the latest readings without re-running the probes.
"""


class Collector:
    name = "base"
    start_delay = 0   # seconds to wait before the first run (e.g. avoid instant speedtest)

    def __init__(self, cfg, interval):
        self.cfg = cfg
        self.interval = interval

    def collect(self):
        """Run one collection cycle. Return a dict snapshot of readings."""
        raise NotImplementedError
