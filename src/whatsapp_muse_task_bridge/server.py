"""HTTP API on the standard library only.

Route / scope map:
    GET  /healthz                       public (ok + version only)
    GET  /api/status                    read
    GET  /api/pending                   read
    GET  /api/messages?chat_id=&limit=  read (chat must be allowlisted)
    GET  /api/media?message_id=         read (base64 JSON)
    POST /webhook/waha                  HMAC signature required
    POST /api/pending/claim             write
    POST /api/tasks/{id}/heartbeat      write
    POST /api/tasks/{id}/handover       write
    POST /api/tasks/{id}/complete       write
    POST /api/tasks/{id}/fail           write
    POST /api/heartbeat                 write (checker heartbeat)
    POST /api/reply                     write (text)
    POST /api/reply/media               admin (base64 media)
    POST /api/admin/cleanup             admin (retention)
    POST /api/admin/allowlist           admin (add a chat id)
    GET  /api/admin/update/status       admin (self-update status)
    POST /api/admin/update/check        admin (query configured sources)
    POST /api/admin/update/apply        admin ({source: github|gitea})
    POST /api/admin/update/push         admin (signed package upload)
    POST /api/admin/update/rollback     admin (back to previous release)

Self-update is opt-in (SELF_UPDATE_ENABLED, default off) and only
ever installs RSA-signed packages from env-configured sources or an
admin push; see docs/self-update.md.

The IP allowlist guards the API routes. The webhook is guarded by its
HMAC signature instead, because the gateway usually lives on a
container network whose address the operator should not have to pin.
Logs carry method + path (query stripped) + status only: never bodies,
never tokens, never message content.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import __version__
from .auth import Scope, authenticate, require_scope
from .config import Config
from .core import (
    BridgeError,
    BridgeService,
    NotAllowedError,
    NotFoundError,
    RateLimitedError,
    mask_chat_id,
)
from .gateway import GatewayError
from .updater import UpdateError, UpdateManager

_TASK_ACTION = re.compile(r"^/api/tasks/(\d+)/(heartbeat|handover|complete|fail)$")

# Per-socket-operation timeout: a stalled client must not pin a
# handler thread forever.
SOCKET_TIMEOUT_SECONDS = 30
# Webhook deliveries are small JSON events. Cap them well below the
# general request limit (which must fit base64 media uploads) and
# reject on Content-Length before reading -- an unauthenticated
# sender must not make us buffer a huge body before the HMAC check.
WEBHOOK_MAX_BODY_BYTES = 1024 * 1024


class _Handler(BaseHTTPRequestHandler):
    server_version = "whatsapp-muse-task-bridge"
    # BaseHTTPRequestHandler.setup() applies this to the socket.
    timeout = SOCKET_TIMEOUT_SECONDS
    # Injected by create_server.
    config: Config
    service: BridgeService
    updater: UpdateManager | None = None

    # ------------------------------------------------------------------
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        path = urlparse(getattr(self, "path", "")).path
        sys.stderr.write(
            f"{self.client_address[0]} {self.command} {path} "
            f"{getattr(self, '_status', '-')}\n"
        )

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._status = status
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, message: str) -> None:
        self._send_json(status, {"ok": False, "error": message})

    def _read_body(self, max_bytes: int | None = None) -> bytes | None:
        """Read a request body, rejecting oversize on Content-Length
        before a single body byte is read."""
        limit = self.config.max_request_bytes
        if max_bytes is not None:
            limit = max_bytes
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return b""
        try:
            length = int(raw_length)
        except ValueError:
            self._error(400, "invalid Content-Length")
            return None
        if length < 0:
            self._error(400, "invalid Content-Length")
            return None
        if length > limit:
            self._error(413, "request body too large")
            return None
        return self.rfile.read(length)

    def _read_json(self) -> dict[str, Any] | None:
        body = self._read_body()
        if body is None:
            return None
        if not body:
            return {}
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._error(400, "invalid JSON body")
            return None
        if not isinstance(parsed, dict):
            self._error(400, "JSON body must be an object")
            return None
        return parsed

    def _authorise(self, needed: Scope) -> bool:
        scope = authenticate(
            dict(self.headers.items()), self.config, self.client_address[0]
        )
        if scope is None:
            self._error(401, "unauthorised")
            return False
        if not require_scope(scope, needed):
            self._error(403, "insufficient scope")
            return False
        return True

    # ------------------------------------------------------------------
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path, query = parsed.path, parse_qs(parsed.query)
        try:
            if path == "/healthz":
                self._send_json(200, {"ok": True, "version": __version__})
            elif path == "/api/status":
                if self._authorise(Scope.READ):
                    self._send_json(200, {"ok": True, **self.service.status()})
            elif path == "/api/pending":
                if self._authorise(Scope.READ):
                    self.service.sweep()
                    limit = _int_query(query, "limit", 50)
                    self._send_json(
                        200, {"ok": True, "tasks": self.service.pending(limit)}
                    )
            elif path == "/api/messages":
                if self._authorise(Scope.READ):
                    chat_id = _str_query(query, "chat_id")
                    if not chat_id:
                        self._error(400, "chat_id is required")
                    else:
                        raw_limit = _str_query(query, "limit")
                        limit = (
                            _int_query(query, "limit", 50)
                            if raw_limit else None
                        )
                        messages = self.service.messages(chat_id, limit=limit)
                        self._send_json(200, {"ok": True, "messages": messages})
            elif path == "/api/admin/update/status":
                if self._authorise(Scope.ADMIN):
                    self._send_json(200, {"ok": True,
                                          **self._require_updater().status()})
            elif path == "/api/admin/discovered":
                if self._authorise(Scope.ADMIN):
                    self._send_json(
                        200,
                        {"ok": True,
                         "discovered_chats": self.service.discovered_chats()},
                    )
            elif path == "/api/media":
                if self._authorise(Scope.READ):
                    message_id = _str_query(query, "message_id")
                    if not message_id:
                        self._error(400, "message_id is required")
                    else:
                        media = self.service.fetch_media(message_id)
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "data_base64": base64.b64encode(
                                    media["data"]
                                ).decode("ascii"),
                                "mimetype": media["mimetype"],
                                "filename": media["filename"],
                            },
                        )
            else:
                self._error(404, "not found")
        except UpdateError as exc:
            self._error(409, _safe_message(exc))
        except NotAllowedError:
            self._error(403, "chat is not on the allowlist")
        except NotFoundError:
            self._error(404, "not found")
        except (BridgeError, GatewayError) as exc:
            self._error(502, _safe_message(exc))

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/webhook/waha":
                self._handle_webhook()
            elif path == "/api/pending/claim":
                if self._authorise(Scope.WRITE):
                    body = self._read_json()
                    if body is not None:
                        task = self.service.claim(str(body.get("worker") or "agent"))
                        self._send_json(200, {"ok": True, "task": task})
            elif path == "/api/heartbeat":
                if self._authorise(Scope.WRITE):
                    body = self._read_json()
                    if body is not None:
                        stamp = self.service.record_checker_heartbeat()
                        sweep = self.service.sweep()
                        self._send_json(
                            200, {"ok": True, "heartbeat_at": stamp, **sweep}
                        )
            elif path == "/api/reply":
                if self._authorise(Scope.WRITE):
                    body = self._read_json()
                    if body is not None:
                        result = self.service.reply_text(
                            str(body.get("chat_id") or ""),
                            str(body.get("text") or ""),
                            task_id=_optional_int(body.get("task_id")),
                            complete=bool(body.get("complete")),
                        )
                        self._send_json(200, {"ok": True, **result})
            elif path == "/api/reply/media":
                if self._authorise(Scope.ADMIN):
                    body = self._read_json()
                    if body is not None:
                        self._handle_reply_media(body)
            elif path in ("/api/admin/update/check",
                          "/api/admin/update/apply",
                          "/api/admin/update/push",
                          "/api/admin/update/rollback"):
                if self._authorise(Scope.ADMIN):
                    self._handle_update(path)
            elif path == "/api/admin/cleanup":
                if self._authorise(Scope.ADMIN):
                    body = self._read_json()
                    if body is not None:
                        counts = self.service.cleanup()
                        self._send_json(200, {"ok": True, "deleted": counts})
            elif path == "/api/admin/allowlist":
                if self._authorise(Scope.ADMIN):
                    body = self._read_json()
                    if body is not None:
                        chat_id = str(body.get("chat_id") or "")
                        if str(body.get("action") or "add") == "remove":
                            allowed = self.service.remove_allowed_chat(chat_id)
                        else:
                            allowed = self.service.add_allowed_chat(chat_id)
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "chat": mask_chat_id(chat_id),
                                "allowed_chats": [
                                    mask_chat_id(item) for item in allowed
                                ],
                            },
                        )
            else:
                match = _TASK_ACTION.match(path)
                if match:
                    if self._authorise(Scope.WRITE):
                        body = self._read_json()
                        if body is not None:
                            self._handle_task_action(
                                int(match.group(1)), match.group(2), body
                            )
                else:
                    self._error(404, "not found")
        except NotAllowedError:
            self._error(403, "not allowed")
        except NotFoundError:
            self._error(404, "not found")
        except UpdateError as exc:
            self._error(409, _safe_message(exc))
        except RateLimitedError:
            self._error(429, "rate limit reached for this chat")
        except BridgeError as exc:
            self._error(400, _safe_message(exc))
        except GatewayError:
            self._error(502, "gateway request failed")

    # ------------------------------------------------------------------
    def _require_updater(self) -> UpdateManager:
        if self.updater is None:
            raise UpdateError("self-update is disabled "
                              "(set SELF_UPDATE_ENABLED=true to opt in)")
        return self.updater

    def _handle_update(self, path: str) -> None:
        updater = self._require_updater()
        actor = f"admin@{self.client_address[0]}"
        if path.endswith("/push"):
            body = self._read_body(
                max_bytes=self.config.self_update_max_package_bytes)
            if body is None:
                return
            package = body
            if body[:1] == b"{":
                try:
                    parsed = json.loads(body.decode("utf-8"))
                    package = base64.b64decode(
                        str(parsed.get("package_base64") or ""),
                        validate=True)
                except (ValueError, UnicodeDecodeError,
                        binascii.Error):
                    self._error(400, "package_base64 is not valid base64")
                    return
            result = updater.push(package, actor=actor)
            self._send_json(200, {"ok": True, **result})
            return
        body = self._read_json()
        if body is None:
            return
        if path.endswith("/check"):
            result = updater.check(actor=actor)
        elif path.endswith("/rollback"):
            result = updater.rollback(actor=actor)
        else:  # apply: source name only -- URLs/repos come from env.
            forbidden = {"url", "repo", "base_url", "asset_url"} & set(body)
            if forbidden:
                raise UpdateError(
                    "update source locations come from env only; "
                    f"refusing request fields: {sorted(forbidden)}")
            result = updater.apply(str(body.get("source") or ""), actor=actor)
        self._send_json(200, {"ok": True, **result})

    def _handle_webhook(self) -> None:
        body = self._read_body(max_bytes=WEBHOOK_MAX_BODY_BYTES)
        if body is None:
            return
        gateway = self.service.gateway
        if not gateway.verify_webhook(dict(self.headers.items()), body):
            self._error(401, "invalid webhook signature")
            return
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except (ValueError, UnicodeDecodeError):
            self._error(400, "invalid JSON body")
            return
        if not isinstance(payload, dict):
            self._error(400, "JSON body must be an object")
            return
        parsed = gateway.parse_event(payload)
        if parsed is None:
            self._send_json(200, {"ok": True, "ignored": True})
            return
        kind, value = parsed
        if kind == "session":
            self.service.handle_session_status(str(value))
            self._send_json(200, {"ok": True, "session_status": str(value)})
        else:
            result = self.service.handle_inbound(value)
            self._send_json(200, {"ok": True, **result})

    def _handle_task_action(
        self, task_id: int, action: str, body: dict[str, Any]
    ) -> None:
        if self.service.get_task(task_id) is None:
            self._error(404, "task not found")
            return
        if action == "heartbeat":
            done = self.service.heartbeat(task_id)
        elif action == "handover":
            done = self.service.handover(task_id)
        elif action == "complete":
            done = self.service.complete(task_id)
        else:  # fail
            done = self.service.fail(task_id, error=str(body.get("error") or ""))
        if not done:
            self._error(409, f"task cannot {action} from its current state")
            return
        self._send_json(200, {"ok": True, "task_id": task_id, "action": action})

    def _handle_reply_media(self, body: dict[str, Any]) -> None:
        encoded = str(body.get("data_base64") or "")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            self._error(400, "data_base64 is not valid base64")
            return
        result = self.service.reply_media(
            str(body.get("chat_id") or ""),
            data,
            str(body.get("mimetype") or "application/octet-stream"),
            str(body.get("filename") or "attachment"),
            str(body.get("kind") or "file"),
            caption=str(body.get("caption") or ""),
            # Literal JSON true only: "false"/1 must not read as approval.
            approved=body.get("approved") is True,
            scope="admin",
        )
        self._send_json(200, {"ok": True, **result})


def _str_query(query: dict[str, list[str]], name: str) -> str:
    values = query.get(name) or []
    return values[0] if values else ""


def _int_query(query: dict[str, list[str]], name: str, default: int) -> int:
    try:
        return max(1, min(int(_str_query(query, name)), 500))
    except ValueError:
        return default


def _optional_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _safe_message(exc: Exception) -> str:
    """BridgeError messages are written for clients; cap their length."""
    message = str(exc)
    return message[:200] if message else "request failed"


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Stalled/reset clients are routine once socket timeouts are
        # on; do not dump a traceback per dead connection.
        if isinstance(
            sys.exc_info()[1], (TimeoutError, ConnectionError, BrokenPipeError)
        ):
            return
        super().handle_error(request, client_address)


def create_server(
    config: Config,
    service: BridgeService,
    updater: UpdateManager | None = None,
) -> ThreadingHTTPServer:
    handler = type(
        "BoundHandler", (_Handler,),
        {"config": config, "service": service, "updater": updater},
    )
    return _Server((config.bind_host, config.bind_port), handler)
