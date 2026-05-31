"""Thread-safe store of the latest readings from each collector.

The scheduler writes here after every collection cycle; the alert loop and the
on-demand diagnostic tools read from here so they reuse fresh data instead of
re-running probes.
"""

import threading
import time


class State:
    def __init__(self):
        self._lock = threading.Lock()
        self._data = {}        # collector name -> readings dict
        self._updated = {}     # collector name -> unix timestamp

    def update(self, name, readings):
        with self._lock:
            self._data[name] = readings
            self._updated[name] = time.time()

    def get(self, name, default=None):
        with self._lock:
            return self._data.get(name, default)

    def snapshot(self):
        """Return a shallow copy of all readings plus their update times."""
        with self._lock:
            return {
                "data": dict(self._data),
                "updated": dict(self._updated),
            }
