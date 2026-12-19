"""Normalised inbound message model shared by core and gateway adapters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class InboundMessage:
    """One inbound WhatsApp message, gateway-agnostic.

    ``media`` is a small metadata dict (url / mimetype / filename) or
    None; the bytes themselves are fetched through the gateway on demand.
    ``timestamp`` is epoch seconds (0 when the gateway did not supply one).
    """

    account_id: str
    chat_id: str
    message_id: str
    sender_id: str
    body: str = ""
    timestamp: float = 0.0
    mentions: tuple[str, ...] = ()
    reply_to_id: str | None = None
    reply_to_participant: str | None = None
    media: dict[str, Any] | None = None
    from_me: bool = False
    message_type: str = "chat"
