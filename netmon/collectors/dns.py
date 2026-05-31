"""DNS resolution timing per resolver/domain via dnspython.

Slow or failing DNS is a classic cause of "the internet feels sluggish" even when
bandwidth is fine, so we time each configured domain against each resolver
(your router, Cloudflare, Google) separately.
"""

import logging
import time

import dns.resolver

from .. import metrics as M
from ..util import mean, resolve_host
from .base import Collector

log = logging.getLogger("netmon.dns")

NAN = float("nan")


def resolve_time_ms(resolver_ip, domain, timeout=2.0):
    """Return resolution time in ms, or None on failure."""
    r = dns.resolver.Resolver(configure=False)
    r.nameservers = [resolver_ip]
    r.timeout = timeout
    r.lifetime = timeout
    start = time.perf_counter()
    try:
        r.resolve(domain, "A")
        return (time.perf_counter() - start) * 1000.0
    except Exception as exc:
        log.debug("dns %s @ %s failed: %s", domain, resolver_ip, exc)
        return None


class DnsCollector(Collector):
    name = "dns"

    def collect(self):
        resolvers = self.cfg["targets"]["dns_resolvers"]
        domains = self.cfg["targets"]["dns_domains"]
        out = {}

        for res in resolvers:
            ip = resolve_host(res["host"])
            if not ip:
                continue
            name = res["name"]
            per_domain = {}
            failures = 0
            for domain in domains:
                ms = resolve_time_ms(ip, domain)
                per_domain[domain] = ms
                if ms is None:
                    failures += 1
                    M.L(M.dns_failures, name).inc()
                    M.L(M.dns_resolve, name, domain).set(NAN)
                else:
                    M.L(M.dns_resolve, name, domain).set(ms)
            ok = [v for v in per_domain.values() if v is not None]
            out[name] = {
                "host": ip,
                "domains": per_domain,
                "failures": failures,
                "avg_ms": mean(ok),
            }
        return out
