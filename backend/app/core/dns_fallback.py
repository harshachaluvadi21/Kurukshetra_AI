"""Fallback DNS-over-HTTPS (DoH) resolver when the OS/router DNS fails to resolve a host."""
import ipaddress
import socket
import threading
import time
from typing import Dict, List, Tuple

import httpx

_CACHE_TTL_SECONDS = 300
_cache_lock = threading.Lock()
_dns_cache: Dict[str, Tuple[float, List[str]]] = {}
_installed = False
_orig_getaddrinfo = socket.getaddrinfo


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _resolve_via_doh(hostname: str) -> List[str]:
    now = time.monotonic()
    with _cache_lock:
        cached = _dns_cache.get(hostname)
        if cached and cached[0] > now:
            return cached[1]

    endpoints = (
        ("https://1.1.1.1/dns-query", {"Accept": "application/dns-json"}),
        ("https://8.8.8.8/resolve", {"Accept": "application/dns-json"}),
    )
    ips: List[str] = []
    for url, headers in endpoints:
        try:
            resp = httpx.get(
                url,
                params={"name": hostname, "type": "A"},
                headers=headers,
                timeout=3.0,
            )
            if resp.status_code != 200:
                continue
            answers = resp.json().get("Answer") or []
            ips = [a["data"] for a in answers if a.get("type") == 1 and a.get("data")]
            if ips:
                break
        except Exception:
            continue

    if ips:
        with _cache_lock:
            _dns_cache[hostname] = (now + _CACHE_TTL_SECONDS, ips)
    return ips


def _getaddrinfo_with_doh_fallback(host, port, family=0, type=0, proto=0, flags=0):
    try:
        return _orig_getaddrinfo(host, port, family, type, proto, flags)
    except socket.gaierror:
        if (
            isinstance(host, str)
            and host
            and host != "localhost"
            and not _is_ip_literal(host)
        ):
            ips = _resolve_via_doh(host)
            for ip in ips:
                try:
                    return _orig_getaddrinfo(ip, port, family, type, proto, flags)
                except socket.gaierror:
                    continue
        raise


def install_dns_fallback() -> None:
    """Install the DoH fallback on socket.getaddrinfo once per process."""
    global _installed
    if _installed:
        return
    socket.getaddrinfo = _getaddrinfo_with_doh_fallback
    _installed = True
