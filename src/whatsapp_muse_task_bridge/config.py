"""Configuration with fail-closed validation.

Every secret must be supplied explicitly; there are no usable defaults.
The bridge refuses to start when tokens are missing, short, duplicated,
still placeholders, or when the bind address is non-loopback without
an explicit opt-in.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass
from typing import Mapping
from urllib.parse import urlparse

MIN_SECRET_LENGTH = 16
_PLACEHOLDER_MARKERS = ("replace-me", "change-me", "placeholder", "example")


def _is_loopback_host(host: str) -> bool:
    """True only for loopback bind hosts: 127.0.0.0/8, ::1, localhost.

    Everything else -- wildcard (0.0.0.0 / :: / *), LAN addresses such
    as 192.168.x.x, public addresses and any other hostname -- is
    treated as a non-loopback bind and needs the explicit opt-in.
    Hostnames are never resolved: an unresolvable or rebinding name
    must not slip past the check.
    """
    candidate = host.strip().lower()
    if candidate.startswith("[") and candidate.endswith("]"):
        candidate = candidate[1:-1]
    if candidate in ("localhost", "localhost."):
        return True
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return False
    if address.is_loopback:
        return True
    # IPv4-mapped IPv6 loopback, e.g. ::ffff:127.0.0.1.
    mapped = getattr(address, "ipv4_mapped", None)
    return bool(mapped is not None and mapped.is_loopback)

# (field name, minimum, maximum) bounds checked in validate().
_BOUNDS = {
    "bind_port": (1, 65535),
    "retention_days": (1, 3650),
    "media_max_bytes": (1024, 64 * 1024 * 1024),
    "rate_limit_per_hour": (1, 10000),
    "rate_limit_min_interval_seconds": (0, 3600),
    "claim_timeout_seconds": (30, 86400),
    "pending_reminder_seconds": (30, 86400),
    "context_limit": (1, 200),
    "gateway_timeout_seconds": (1, 120),
    "max_request_bytes": (1024, 128 * 1024 * 1024),
    "discovery_ttl_seconds": (60, 7 * 86400),
    "self_update_max_package_bytes": (65536, 256 * 1024 * 1024),
    "self_update_auto_interval_seconds": (300, 7 * 86400),
    "self_update_health_timeout_seconds": (5, 600),
}


@dataclass(frozen=True)
class Config:
    # Network
    bind_host: str = "127.0.0.1"
    bind_port: int = 8787
    allow_public_bind: bool = False
    ip_allowlist: tuple[str, ...] = ()

    # API bearer tokens, one per scope. All required, all distinct.
    read_token: str = ""
    write_token: str = ""
    admin_token: str = ""

    # Gateway (WAHA)
    webhook_hmac_secret: str = ""
    waha_api_key: str = ""
    waha_base_url: str = "http://waha:3000"
    waha_session: str = "default"
    gateway_timeout_seconds: int = 15

    # Chat policy
    allowed_chat_ids: tuple[str, ...] = ()
    discovery_enabled: bool = False
    discovery_ttl_seconds: int = 3600
    bot_identifiers: tuple[str, ...] = ()
    trigger_keywords: tuple[str, ...] = ()

    # Behaviour
    ack_enabled: bool = False
    ack_text: str = "Received - working on it."
    reminder_enabled: bool = False
    reminder_text: str = "Still waiting for a reply on the message above."

    # Storage / limits
    db_path: str = "data/bridge.db"
    retention_days: int = 90
    media_max_bytes: int = 16 * 1024 * 1024
    max_request_bytes: int = 24 * 1024 * 1024
    rate_limit_per_hour: int = 60
    rate_limit_min_interval_seconds: int = 2
    claim_timeout_seconds: int = 600
    pending_reminder_seconds: int = 300
    # How many recent messages an agent may read as task context
    # (CONTEXT_LIMIT, 1-200). Raising it widens what group members
    # must consent to the agent reading.
    context_limit: int = 20

    # Self-update (opt-in; default off). Source locations come from
    # env only -- the API can never redirect updates elsewhere.
    self_update_enabled: bool = False
    self_update_mode: str = "agent"  # manual | agent | auto
    self_update_dir: str = "/data/app"
    self_update_public_key: str = ""
    self_update_public_key_file: str = ""
    self_update_github_repo: str = ""
    self_update_github_token: str = ""
    self_update_gitea_base_url: str = ""
    self_update_gitea_repo: str = ""
    self_update_gitea_token: str = ""
    self_update_agent_push_enabled: bool = False
    self_update_max_package_bytes: int = 32 * 1024 * 1024
    self_update_auto_interval_seconds: int = 3600
    self_update_health_timeout_seconds: int = 60

    # ------------------------------------------------------------------
    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Config":
        """Build and validate a Config from environment variables."""
        source = os.environ if env is None else env
        errors: list[str] = []

        def text(name: str, default: str = "") -> str:
            return source.get(name, default).strip()

        def integer(name: str, default: int) -> int:
            raw = source.get(name, "").strip()
            if not raw:
                return default
            try:
                return int(raw)
            except ValueError:
                errors.append(f"{name} must be an integer")
                return default

        def boolean(name: str, default: bool = False) -> bool:
            raw = source.get(name, "").strip().lower()
            if not raw:
                return default
            if raw in ("true", "1", "yes", "on"):
                return True
            if raw in ("false", "0", "no", "off"):
                return False
            errors.append(f"{name} must be true or false")
            return default

        def csv(name: str) -> tuple[str, ...]:
            raw = source.get(name, "")
            return tuple(part.strip() for part in raw.split(",") if part.strip())

        defaults = cls()
        config = cls(
            bind_host=text("BRIDGE_BIND_HOST", defaults.bind_host),
            bind_port=integer("BRIDGE_BIND_PORT", defaults.bind_port),
            allow_public_bind=boolean("ALLOW_PUBLIC_BIND"),
            ip_allowlist=csv("IP_ALLOWLIST"),
            read_token=text("READ_TOKEN"),
            write_token=text("WRITE_TOKEN"),
            admin_token=text("ADMIN_TOKEN"),
            webhook_hmac_secret=text("WEBHOOK_HMAC_SECRET"),
            waha_api_key=text("WAHA_API_KEY"),
            waha_base_url=text("WAHA_BASE_URL", defaults.waha_base_url),
            waha_session=text("WAHA_SESSION", defaults.waha_session),
            gateway_timeout_seconds=integer(
                "GATEWAY_TIMEOUT_SECONDS", defaults.gateway_timeout_seconds
            ),
            allowed_chat_ids=csv("ALLOWED_CHAT_IDS"),
            discovery_enabled=boolean("DISCOVERY_ENABLED"),
            discovery_ttl_seconds=integer(
                "DISCOVERY_TTL_SECONDS", defaults.discovery_ttl_seconds
            ),
            bot_identifiers=csv("BOT_IDENTIFIERS"),
            trigger_keywords=csv("TRIGGER_KEYWORDS"),
            ack_enabled=boolean("ACK_ENABLED"),
            ack_text=text("ACK_TEXT", defaults.ack_text),
            reminder_enabled=boolean("REMINDER_ENABLED"),
            reminder_text=text("REMINDER_TEXT", defaults.reminder_text),
            db_path=text("DB_PATH", defaults.db_path),
            retention_days=integer("RETENTION_DAYS", defaults.retention_days),
            media_max_bytes=integer("MEDIA_MAX_BYTES", defaults.media_max_bytes),
            max_request_bytes=integer(
                "MAX_REQUEST_BYTES", defaults.max_request_bytes
            ),
            rate_limit_per_hour=integer(
                "RATE_LIMIT_PER_HOUR", defaults.rate_limit_per_hour
            ),
            rate_limit_min_interval_seconds=integer(
                "RATE_LIMIT_MIN_INTERVAL_SECONDS",
                defaults.rate_limit_min_interval_seconds,
            ),
            claim_timeout_seconds=integer(
                "CLAIM_TIMEOUT_SECONDS", defaults.claim_timeout_seconds
            ),
            pending_reminder_seconds=integer(
                "PENDING_REMINDER_SECONDS", defaults.pending_reminder_seconds
            ),
            context_limit=integer("CONTEXT_LIMIT", defaults.context_limit),
            self_update_enabled=boolean("SELF_UPDATE_ENABLED"),
            self_update_mode=text(
                "SELF_UPDATE_MODE", defaults.self_update_mode).lower(),
            self_update_dir=text(
                "SELF_UPDATE_DIR", defaults.self_update_dir),
            self_update_public_key=source.get(
                "SELF_UPDATE_PUBLIC_KEY", "").strip(),
            self_update_public_key_file=text("SELF_UPDATE_PUBLIC_KEY_FILE"),
            self_update_github_repo=text("SELF_UPDATE_GITHUB_REPO"),
            self_update_github_token=text("SELF_UPDATE_GITHUB_TOKEN"),
            self_update_gitea_base_url=text("SELF_UPDATE_GITEA_BASE_URL"),
            self_update_gitea_repo=text("SELF_UPDATE_GITEA_REPO"),
            self_update_gitea_token=text("SELF_UPDATE_GITEA_TOKEN"),
            self_update_agent_push_enabled=boolean(
                "SELF_UPDATE_AGENT_PUSH_ENABLED"),
            self_update_max_package_bytes=integer(
                "SELF_UPDATE_MAX_PACKAGE_BYTES",
                defaults.self_update_max_package_bytes),
            self_update_auto_interval_seconds=integer(
                "SELF_UPDATE_AUTO_INTERVAL_SECONDS",
                defaults.self_update_auto_interval_seconds),
            self_update_health_timeout_seconds=integer(
                "SELF_UPDATE_HEALTH_TIMEOUT_SECONDS",
                defaults.self_update_health_timeout_seconds),
        )
        if errors:
            raise ValueError("; ".join(errors))
        config.validate()
        return config

    # ------------------------------------------------------------------
    def validate(self) -> None:
        """Raise ValueError listing every problem; never start half-safe."""
        errors: list[str] = []

        secrets = {
            "READ_TOKEN": self.read_token,
            "WRITE_TOKEN": self.write_token,
            "ADMIN_TOKEN": self.admin_token,
            "WEBHOOK_HMAC_SECRET": self.webhook_hmac_secret,
            "WAHA_API_KEY": self.waha_api_key,
        }
        for name, value in secrets.items():
            if not value:
                errors.append(f"{name} is required")
            elif len(value) < MIN_SECRET_LENGTH:
                errors.append(
                    f"{name} must be at least {MIN_SECRET_LENGTH} characters"
                )
            elif any(marker in value.lower() for marker in _PLACEHOLDER_MARKERS):
                errors.append(f"{name} still looks like a placeholder")

        tokens = [self.read_token, self.write_token, self.admin_token]
        if all(tokens) and len(set(tokens)) != 3:
            errors.append("READ_TOKEN, WRITE_TOKEN and ADMIN_TOKEN must differ")

        if not self.bind_host.strip():
            errors.append("BRIDGE_BIND_HOST must not be empty")
        elif not _is_loopback_host(self.bind_host) and not self.allow_public_bind:
            errors.append(
                "binding to a non-loopback address requires "
                "ALLOW_PUBLIC_BIND=true"
            )

        if not self.allowed_chat_ids and not self.discovery_enabled:
            errors.append(
                "ALLOWED_CHAT_IDS must not be empty "
                "(or set DISCOVERY_ENABLED=true to learn chat ids first)"
            )
        if not self.bot_identifiers:
            errors.append("BOT_IDENTIFIERS must not be empty")
        if not self.waha_session:
            errors.append("WAHA_SESSION must not be empty")
        if not self.db_path:
            errors.append("DB_PATH must not be empty")
        if self.ack_enabled and not self.ack_text:
            errors.append("ACK_TEXT must not be empty when ACK_ENABLED=true")
        if self.reminder_enabled and not self.reminder_text:
            errors.append(
                "REMINDER_TEXT must not be empty when REMINDER_ENABLED=true"
            )

        for entry in self.ip_allowlist:
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError:
                errors.append(f"IP_ALLOWLIST entry is not a valid CIDR: {entry!r}")

        parsed = urlparse(self.waha_base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            errors.append("WAHA_BASE_URL must be an http(s) URL with a host")
        if parsed.username or parsed.password:
            errors.append("WAHA_BASE_URL must not contain credentials")
        if parsed.query or parsed.fragment:
            errors.append("WAHA_BASE_URL must not contain a query or fragment")

        if self.self_update_mode not in ("manual", "agent", "auto"):
            errors.append("SELF_UPDATE_MODE must be manual, agent or auto")
        if self.self_update_enabled:
            if not (self.self_update_public_key
                    or self.self_update_public_key_file):
                errors.append(
                    "SELF_UPDATE_PUBLIC_KEY or SELF_UPDATE_PUBLIC_KEY_FILE "
                    "is required when SELF_UPDATE_ENABLED=true")
            if not (self.self_update_github_repo
                    or self.self_update_gitea_repo
                    or self.self_update_agent_push_enabled):
                errors.append(
                    "self-update needs a source: SELF_UPDATE_GITHUB_REPO, "
                    "SELF_UPDATE_GITEA_REPO or "
                    "SELF_UPDATE_AGENT_PUSH_ENABLED=true")
            if not self.self_update_dir:
                errors.append("SELF_UPDATE_DIR must not be empty")
        for name, repo in (
            ("SELF_UPDATE_GITHUB_REPO", self.self_update_github_repo),
            ("SELF_UPDATE_GITEA_REPO", self.self_update_gitea_repo),
        ):
            if repo and not re.fullmatch(
                    r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
                errors.append(f"{name} must look like owner/name")
        if self.self_update_gitea_repo and not self.self_update_gitea_base_url:
            errors.append(
                "SELF_UPDATE_GITEA_BASE_URL is required with "
                "SELF_UPDATE_GITEA_REPO")
        if self.self_update_gitea_base_url:
            gitea = urlparse(self.self_update_gitea_base_url)
            if gitea.scheme not in ("http", "https") or not gitea.hostname:
                errors.append(
                    "SELF_UPDATE_GITEA_BASE_URL must be an http(s) URL")
            if gitea.username or gitea.password:
                errors.append(
                    "SELF_UPDATE_GITEA_BASE_URL must not contain credentials")

        for name, (low, high) in _BOUNDS.items():
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool):
                errors.append(f"{name.upper()} must be an integer")
            elif not low <= value <= high:
                errors.append(
                    f"{name.upper()} must be between {low} and {high}")

        # A base64 media upload must fit inside one request body.
        if self.max_request_bytes < (self.media_max_bytes * 4 // 3) + 65536:
            errors.append(
                "MAX_REQUEST_BYTES must fit a base64 MEDIA_MAX_BYTES upload"
            )

        if errors:
            raise ValueError("; ".join(errors))
