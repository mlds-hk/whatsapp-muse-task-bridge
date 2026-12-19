"""WAHA gateway adapter.

WAHA (https://waha.devlike.pro) runs a linked WhatsApp session and
delivers webhooks signed with HMAC-SHA512. This adapter is the only
place that knows WAHA payload shapes; the core sees InboundMessage.

Security notes:
- Webhooks are verified with a constant-time HMAC comparison; a
  missing header is a failure, never a pass.
- Media fetches are restricted to the WAHA origin's /api/files/ path,
  redirects are not followed, and the size is capped (SSRF guard).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping

from .gateway import GatewayError, ParsedEvent
from .models import InboundMessage

_MEDIA_ENDPOINTS = {
    "image": "/api/sendImage",
    "file": "/api/sendFile",
    "voice": "/api/sendVoice",
}
_FILES_PREFIX = "/api/files/"
_JSON_RESPONSE_CAP = 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # surfaces as HTTPError instead of following


def _default_opener(request: urllib.request.Request, timeout: float):
    opener = urllib.request.build_opener(_NoRedirect)
    return opener.open(request, timeout=timeout)


def _as_id(value: Any) -> str:
    """WAHA ids arrive as strings or dicts ({_serialized} / {id} / {user})."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("_serialized", "id", "user"):
            inner = value.get(key)
            if isinstance(inner, str) and inner:
                return inner
            if isinstance(inner, dict):
                nested = _as_id(inner)
                if nested:
                    return nested
    return ""


def _mentions(payload: dict[str, Any]) -> tuple[str, ...]:
    raw: Any = None
    for key in ("mentionedIds", "mentions"):
        if payload.get(key):
            raw = payload[key]
            break
    if raw is None and isinstance(payload.get("_data"), dict):
        raw = payload["_data"].get("mentionedJidList")
    found: list[str] = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            identifier = _as_id(item)
            if identifier and identifier not in found:
                found.append(identifier)
    elif raw:
        identifier = _as_id(raw)
        if identifier:
            found.append(identifier)
    return tuple(found)


def _reply(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    reply_to_id: str | None = None
    participant: str | None = None
    reply_to = payload.get("replyTo")
    if isinstance(reply_to, str):
        reply_to_id = reply_to or None
    elif isinstance(reply_to, dict):
        reply_to_id = _as_id(reply_to.get("id")) or _as_id(reply_to) or None
        participant = (
            _as_id(reply_to.get("participant"))
            or _as_id(reply_to.get("author"))
            or None
        )
    if reply_to_id is None:
        quoted = payload.get("quotedMsg")
        if isinstance(quoted, dict):
            reply_to_id = _as_id(quoted.get("id")) or None
            participant = participant or _as_id(quoted.get("author")) or None
    if participant is None:
        participant = _as_id(payload.get("quotedParticipant")) or None
        if participant is None and isinstance(payload.get("_data"), dict):
            participant = _as_id(payload["_data"].get("quotedParticipant")) or None
    return reply_to_id, participant


def _media(payload: dict[str, Any]) -> dict[str, Any] | None:
    media = payload.get("media")
    if isinstance(media, dict) and (media.get("url") or media.get("mimetype")):
        return {
            "url": str(media.get("url") or ""),
            "mimetype": str(media.get("mimetype") or ""),
            "filename": str(media.get("filename") or ""),
        }
    if payload.get("hasMedia") and payload.get("mediaUrl"):
        return {
            "url": str(payload["mediaUrl"]),
            "mimetype": str(payload.get("mimetype") or ""),
            "filename": str(payload.get("filename") or ""),
        }
    return None


def _timestamp(value: Any) -> float:
    try:
        stamp = float(value)
    except (TypeError, ValueError):
        return 0.0
    if stamp > 1e12:  # milliseconds
        stamp /= 1000.0
    return stamp if stamp > 0 else 0.0


class WahaGateway:
    """Gateway implementation talking to one WAHA session."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        session: str,
        hmac_secret: str,
        timeout: float = 15,
        max_media_bytes: int = 16 * 1024 * 1024,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.session = session
        self.hmac_secret = hmac_secret
        self.timeout = timeout
        self.max_media_bytes = max_media_bytes
        self._opener = opener or _default_opener
        parsed = urllib.parse.urlparse(self.base_url)
        self._origin = (parsed.scheme, parsed.hostname, parsed.port)

    # ------------------------------------------------------------------
    # Webhook side
    # ------------------------------------------------------------------
    def verify_webhook(self, headers: Mapping[str, str], body: bytes) -> bool:
        supplied = ""
        for key, value in headers.items():
            if key.lower() == "x-webhook-hmac":
                supplied = value.strip().lower()
                break
        if not supplied or not self.hmac_secret:
            return False
        expected = hmac.new(
            self.hmac_secret.encode("utf-8"), body, hashlib.sha512
        ).hexdigest()
        return hmac.compare_digest(supplied, expected)

    def parse_event(self, payload: dict[str, Any]) -> ParsedEvent:
        if not isinstance(payload, dict):
            return None
        # Only our configured session may drive the bridge. A payload
        # for any other session (or with no session at all) is ignored
        # wholesale: no task, no stored message, no detail leaked in
        # the response (the HTTP layer answers a generic "ignored").
        if payload.get("session") != self.session:
            return None
        event = str(payload.get("event") or "")
        inner = payload.get("payload")
        if not isinstance(inner, dict):
            inner = payload

        if event == "session.status":
            status = str(inner.get("status") or payload.get("status") or "")
            return ("session", status) if status else None
        # "message.any" also carries our own from-me messages, which
        # the core stores as context without triggering; duplicates
        # of "message" deliveries are deduped by message id there.
        if event not in ("message", "message.any", ""):
            return None
        if event == "" and not (inner.get("from") or inner.get("chatId")):
            return None

        chat_id = _as_id(inner.get("from")) or _as_id(inner.get("chatId"))
        message_id = _as_id(inner.get("id"))
        if not chat_id or not message_id:
            return None
        sender_id = (
            _as_id(inner.get("participant"))
            or _as_id(inner.get("author"))
            or chat_id
        )
        reply_to_id, reply_participant = _reply(inner)
        return (
            "message",
            InboundMessage(
                account_id=self.session,
                chat_id=chat_id,
                message_id=message_id,
                sender_id=sender_id,
                body=str(inner.get("body") or ""),
                timestamp=_timestamp(inner.get("timestamp")),
                mentions=_mentions(inner),
                reply_to_id=reply_to_id,
                reply_to_participant=reply_participant,
                media=_media(inner),
                from_me=bool(inner.get("fromMe")),
                message_type=str(inner.get("type") or "chat"),
            ),
        )

    # ------------------------------------------------------------------
    # Outbound side
    # ------------------------------------------------------------------
    def send_text(self, chat_id: str, text: str) -> dict[str, Any]:
        return self._post_json(
            "/api/sendText",
            {"session": self.session, "chatId": chat_id, "text": text},
        )

    def send_media(
        self,
        chat_id: str,
        data: bytes,
        mimetype: str,
        filename: str,
        kind: str,
        caption: str = "",
    ) -> dict[str, Any]:
        endpoint = _MEDIA_ENDPOINTS.get(kind)
        if endpoint is None:
            raise GatewayError(f"unsupported media kind: {kind!r}")
        if len(data) > self.max_media_bytes:
            raise GatewayError("media exceeds the configured size limit")
        payload: dict[str, Any] = {
            "session": self.session,
            "chatId": chat_id,
            "file": {
                "mimetype": mimetype,
                "filename": filename,
                "data": base64.b64encode(data).decode("ascii"),
            },
        }
        if caption:
            payload["caption"] = caption
        return self._post_json(endpoint, payload)

    def session_status(self) -> str:
        quoted = urllib.parse.quote(self.session, safe="")
        result = self._get_json(f"/api/sessions/{quoted}")
        if isinstance(result, dict):
            return str(result.get("status") or "unknown")
        return "unknown"

    def fetch_media(self, media_ref: str) -> tuple[bytes, str]:
        url = self._validated_files_url(media_ref)
        request = urllib.request.Request(
            url, headers={"X-Api-Key": self.api_key}, method="GET"
        )
        try:
            with self._opener(request, timeout=self.timeout) as response:
                status = getattr(response, "status", 200)
                if status != 200:
                    raise GatewayError(f"media fetch failed with HTTP {status}")
                data = response.read(self.max_media_bytes + 1)
                headers = getattr(response, "headers", {}) or {}
                mimetype = ""
                if hasattr(headers, "get"):
                    mimetype = str(headers.get("Content-Type") or "")
        except GatewayError:
            raise
        except Exception as exc:  # HTTPError, URLError, timeouts...
            raise GatewayError(f"media fetch failed: {type(exc).__name__}") from exc
        if len(data) > self.max_media_bytes:
            raise GatewayError("media exceeds the configured size limit")
        return data, mimetype.split(";")[0].strip()

    def _validated_files_url(self, media_ref: str) -> str:
        """Only the WAHA origin's /api/files/ area may be fetched."""
        if not media_ref or "\\" in media_ref:
            raise GatewayError("invalid media reference")
        parsed = urllib.parse.urlparse(media_ref)
        if parsed.scheme or parsed.netloc:
            origin = (parsed.scheme, parsed.hostname, parsed.port)
            if origin != self._origin or parsed.username or parsed.password:
                raise GatewayError("media reference points outside the gateway")
            path = parsed.path
            query = parsed.query
        else:
            path = parsed.path
            query = parsed.query
        decoded = urllib.parse.unquote(path)
        if not decoded.startswith(_FILES_PREFIX):
            raise GatewayError("media reference is outside the gateway file area")
        if ".." in decoded.split("/"):
            raise GatewayError("media reference contains a traversal segment")
        if parsed.fragment:
            raise GatewayError("media reference must not contain a fragment")
        url = self.base_url + path
        if query:
            url += "?" + query
        return url

    # ------------------------------------------------------------------
    def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path,
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-Api-Key": self.api_key,
            },
            method="POST",
        )
        return self._read_json(request)

    def _get_json(self, path: str) -> Any:
        request = urllib.request.Request(
            self.base_url + path,
            headers={"X-Api-Key": self.api_key},
            method="GET",
        )
        return self._read_json(request)

    def _read_json(self, request: urllib.request.Request) -> Any:
        try:
            with self._opener(request, timeout=self.timeout) as response:
                status = getattr(response, "status", 200)
                raw = response.read(_JSON_RESPONSE_CAP + 1)
        except Exception as exc:
            raise GatewayError(
                f"gateway request failed: {type(exc).__name__}"
            ) from exc
        if status < 200 or status >= 300:
            raise GatewayError(f"gateway request failed with HTTP {status}")
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise GatewayError("gateway returned invalid JSON") from exc
        return parsed if isinstance(parsed, dict) else {"result": parsed}
