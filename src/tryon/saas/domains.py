"""Allowed-domain matching for the widget (which websites may open a retailer's try-on)."""
from __future__ import annotations

from urllib.parse import urlparse


def normalize_domain(value: str) -> str:
    """'https://Shop.Example.com/path' -> 'shop.example.com';  'http://localhost:3000' -> 'localhost:3000'."""
    v = (value or "").strip().lower()
    if not v:
        raise ValueError("Enter a domain, for example shop.example.com or localhost:3000.")
    if "://" not in v:
        v = "//" + v
    parsed = urlparse(v)
    host = parsed.hostname or ""
    if not host or " " in host:
        raise ValueError("That does not look like a domain.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("That port number is not valid.") from exc
    default = {"http": 80, "https": 443}.get(parsed.scheme)
    return f"{host}:{port}" if port and port != default else host


def origin_host(origin: str) -> tuple[str, int | None, str]:
    p = urlparse(origin or "")
    return (p.hostname or "").lower(), p.port, p.scheme


def origin_allowed(origin: str | None, domains: list[str]) -> bool:
    """True when the browser Origin (e.g. 'http://localhost:3000') matches one of the tenant's allowed domains."""
    if not origin or origin == "null":
        return False
    host, port, scheme = origin_host(origin)
    if not host:
        return False
    default = {"http": 80, "https": 443}.get(scheme)
    for entry in domains:
        e_host, _, e_port = entry.partition(":")
        if e_host.startswith("*."):
            hit = host.endswith(e_host[1:]) and host != e_host[2:]
        else:
            hit = host == e_host
        if not hit:
            continue
        if e_port:
            if str(port or default) == e_port:
                return True
        elif port is None or port == default:        # a bare domain means its normal http/https port
            return True
    return False
