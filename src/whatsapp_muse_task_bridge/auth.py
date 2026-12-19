"""Bearer-token scope authentication plus an optional IP allowlist layer.

Scopes form a hierarchy: read < write < admin. A token for a higher
scope satisfies lower-scope routes. Token comparison is constant-time
and always checks all three tokens so timing does not reveal which
scope a guess was closest to.
"""

from __future__ import annotations

import hmac
import ipaddress
from enum import IntEnum
from typing import Mapping

from .config import Config


class Scope(IntEnum):
    READ = 1
    WRITE = 2
    ADMIN = 3

    @classmethod
    def from_name(cls, name: str) -> "Scope":
        return cls[name.strip().upper()]


def token_scope(token: str, config: Config) -> Scope | None:
    """Return the scope a bearer token grants, or None."""
    if not token:
        return None
    candidates = (
        (config.read_token, Scope.READ),
        (config.write_token, Scope.WRITE),
        (config.admin_token, Scope.ADMIN),
    )
    matched: Scope | None = None
    for expected, scope in candidates:
        if expected and hmac.compare_digest(token, expected):
            matched = scope
    return matched


def bearer_token(headers: Mapping[str, str]) -> str:
    """Extract the token from an Authorization header (case-insensitive)."""
    value = ""
    for key, candidate in headers.items():
        if key.lower() == "authorization":
            value = candidate
            break
    parts = value.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return ""


def ip_allowed(client_ip: str, allowlist: tuple[str, ...]) -> bool:
    """True when the allowlist is empty (layer disabled) or contains the IP."""
    if not allowlist:
        return True
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for entry in allowlist:
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if address.version == network.version and address in network:
            return True
    return False


def authenticate(
    headers: Mapping[str, str], config: Config, client_ip: str
) -> Scope | None:
    """Full check: IP allowlist first, then bearer token scope."""
    if not ip_allowed(client_ip, config.ip_allowlist):
        return None
    return token_scope(bearer_token(headers), config)


def require_scope(actual: Scope | None, needed: Scope) -> bool:
    return actual is not None and actual >= needed
