"""Gateway adapter interface.

The core only ever talks to this protocol. WAHA is the first adapter;
another WhatsApp gateway can be dropped in by implementing the same
six operations.
"""

from __future__ import annotations

from typing import Any, Mapping, Protocol, runtime_checkable

from .models import InboundMessage

# parse_event result: ("message", InboundMessage) | ("session", str) | None
ParsedEvent = tuple[str, Any] | None


class GatewayError(Exception):
    """The gateway could not complete an operation."""


@runtime_checkable
class Gateway(Protocol):
    def send_text(self, chat_id: str, text: str) -> dict[str, Any]:
        """Send a text message; return the gateway response as a dict."""
        ...

    def send_media(
        self,
        chat_id: str,
        data: bytes,
        mimetype: str,
        filename: str,
        kind: str,
        caption: str = "",
    ) -> dict[str, Any]:
        """Send media. ``kind`` is one of "image", "file", "voice"."""
        ...

    def fetch_media(self, media_ref: str) -> tuple[bytes, str]:
        """Fetch inbound media bytes; return (data, mimetype).

        Implementations must refuse references outside the gateway's own
        file area (SSRF guard) and enforce a size cap.
        """
        ...

    def session_status(self) -> str:
        """Return the gateway session status string, e.g. "WORKING"."""
        ...

    def verify_webhook(self, headers: Mapping[str, str], body: bytes) -> bool:
        """Constant-time verification of a webhook delivery."""
        ...

    def parse_event(self, payload: dict[str, Any]) -> ParsedEvent:
        """Normalise one webhook payload.

        Returns ("message", InboundMessage), ("session", status_str),
        or None for events the bridge does not handle.
        """
        ...
