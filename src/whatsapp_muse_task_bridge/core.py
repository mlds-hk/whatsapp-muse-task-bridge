"""Core bridge service: trigger policy, task queue semantics, replies.

The core knows nothing about WAHA payload shapes and nothing about any
particular agent. It stores context only for allowlisted chats, creates
a task when the bot is mentioned / replied to / (optionally) a keyword
appears, and lets an agent claim, heartbeat, hand over, complete or
fail tasks. Stale claims and overdue pending tasks are swept back into
view so a trigger is never silently dropped.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from . import __version__
from .config import Config
from .gateway import Gateway, GatewayError
from .models import InboundMessage
from .store import Store

_EXTRA_ALLOWLIST_KEY = "extra_allowed_chat_ids"
_CHECKER_HEARTBEAT_KEY = "checker_heartbeat_at"
_SESSION_STATUS_KEY = "gateway_session_status"
_MEDIA_KINDS = ("image", "file", "voice")

MAX_WORKER_NAME_LENGTH = 64
MAX_REPLY_TEXT_LENGTH = 16000
# Status polls must not hammer the gateway: cache its session status.
SESSION_STATUS_CACHE_TTL_SECONDS = 5.0


class BridgeError(Exception):
    """Base class for core errors the HTTP layer maps to status codes."""


class NotAllowedError(BridgeError):
    """The chat is not on the allowlist."""


class RateLimitedError(BridgeError):
    """Outbound rate limit for this chat has been reached."""


class NotFoundError(BridgeError):
    """The referenced task or message does not exist."""


def mask_chat_id(chat_id: str) -> str:
    """Mask a chat id for logs/status: first two characters at most."""
    if "@" in chat_id:
        local, _, domain = chat_id.partition("@")
        if len(local) <= 2:
            return f"***@{domain}"
        return f"{local[:2]}***@{domain}"
    return f"{chat_id[:2]}***" if len(chat_id) > 2 else "***"


def _normalise_id(identifier: str) -> str:
    """Compare ids by their user part, ignoring the JID domain."""
    return identifier.strip().lower().split("@", 1)[0]


class BridgeService:
    def __init__(self, config: Config, store: Store, gateway: Gateway) -> None:
        self.config = config
        self.store = store
        self.gateway = gateway
        self._session_status_cache: tuple[float, str] | None = None
        self._session_status_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Allowlist
    # ------------------------------------------------------------------
    def allowed_chat_ids(self) -> tuple[str, ...]:
        extra: list[str] = []
        raw = self.store.get_state(_EXTRA_ALLOWLIST_KEY)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    extra = [str(item) for item in parsed]
            except ValueError:
                extra = []
        merged = list(self.config.allowed_chat_ids)
        for chat_id in extra:
            if chat_id not in merged:
                merged.append(chat_id)
        return tuple(merged)

    def is_allowed(self, chat_id: str) -> bool:
        return chat_id in self.allowed_chat_ids()

    def add_allowed_chat(self, chat_id: str) -> tuple[str, ...]:
        chat_id = chat_id.strip()
        if not chat_id or len(chat_id) > 128 or any(c.isspace() for c in chat_id):
            raise BridgeError("invalid chat id")
        current = self.allowed_chat_ids()
        if chat_id not in current:
            extra = [c for c in current if c not in self.config.allowed_chat_ids]
            extra.append(chat_id)
            self.store.set_state(_EXTRA_ALLOWLIST_KEY, json.dumps(extra))
            self.store.audit(
                "admin", "allowlist_add", {"chat": mask_chat_id(chat_id)}
            )
        return self.allowed_chat_ids()

    def remove_allowed_chat(self, chat_id: str) -> tuple[str, ...]:
        """Remove a runtime-added chat. Env-configured chats stay until
        the operator edits ALLOWED_CHAT_IDS and restarts."""
        chat_id = chat_id.strip()
        if chat_id in self.config.allowed_chat_ids:
            raise BridgeError(
                "chat is configured via ALLOWED_CHAT_IDS; edit env and restart")
        extra = [c for c in self.allowed_chat_ids()
                 if c not in self.config.allowed_chat_ids and c != chat_id]
        self.store.set_state(_EXTRA_ALLOWLIST_KEY, json.dumps(extra))
        self.store.audit(
            "admin", "allowlist_remove", {"chat": mask_chat_id(chat_id)})
        return self.allowed_chat_ids()

    # ------------------------------------------------------------------
    # Inbound
    # ------------------------------------------------------------------
    def handle_inbound(
        self, message: InboundMessage, now: float | None = None
    ) -> dict[str, Any]:
        stamp = time.time() if now is None else now

        if not self.is_allowed(message.chat_id):
            # Non-allowlisted content is never stored. Discovery mode
            # (explicit opt-in) records only chat id + expiry so the
            # operator can learn ids to allowlist.
            discovered = False
            if self.config.discovery_enabled:
                self.store.record_discovery(
                    message.chat_id, stamp, self.config.discovery_ttl_seconds
                )
                discovered = True
            return {
                "stored": False,
                "triggered": False,
                "task_id": None,
                "reason": "not_allowlisted",
                "discovered": discovered,
            }

        inserted = self.store.add_message(message, now=stamp)
        if not inserted:
            return {
                "stored": False,
                "triggered": False,
                "task_id": None,
                "reason": "duplicate",
            }

        if message.from_me:
            self.store.record_outbound(
                message.chat_id, message.message_id, "observed", now=stamp
            )
            return {
                "stored": True,
                "triggered": False,
                "task_id": None,
                "reason": "from_me",
            }

        reason = self._trigger_reason(message)
        if reason is None:
            return {
                "stored": True,
                "triggered": False,
                "task_id": None,
                "reason": "no_trigger",
            }

        task = self.store.create_task(message.message_id, message.chat_id, now=stamp)
        if task is None:  # raced with a duplicate delivery
            return {
                "stored": True,
                "triggered": False,
                "task_id": None,
                "reason": "duplicate",
            }
        self.store.audit(
            "bridge",
            "task_created",
            {
                "task_id": task["id"],
                "chat": mask_chat_id(message.chat_id),
                "trigger": reason,
            },
            now=stamp,
        )
        ack_sent = False
        if self.config.ack_enabled:
            # A failed ACK must never lose the task.
            ack_sent = self._send_text_best_effort(
                message.chat_id, self.config.ack_text, "ack", stamp
            )
        return {
            "stored": True,
            "triggered": True,
            "task_id": task["id"],
            "reason": reason,
            "ack_sent": ack_sent,
        }

    def _trigger_reason(self, message: InboundMessage) -> str | None:
        bot_ids = {_normalise_id(item) for item in self.config.bot_identifiers}
        if any(_normalise_id(mention) in bot_ids for mention in message.mentions):
            return "mention"
        body = message.body.casefold()
        # Some gateways leave mentions empty and render @-mentions only in
        # the body as @<numeric id>; parse those and merge with mentions.
        body_mentions = set(re.findall(r"(?<![\w])@(\d{8,20})(?!\d)", body))
        bot_numbers = {
            item.split("@")[0] for item in bot_ids if item.split("@")[0].isdigit()
        }
        if body_mentions & bot_numbers:
            return "mention"
        for keyword in self.config.trigger_keywords:
            if keyword and keyword.casefold() in body:
                return "keyword"
        # The message addresses someone else, not the bot: stay out of it,
        # even when it replies to one of the bot's own messages.
        if message.mentions or (body_mentions - bot_numbers):
            return None
        if message.reply_to_participant and (
            _normalise_id(message.reply_to_participant) in bot_ids
        ):
            return "reply"
        if message.reply_to_id and self.store.is_outbound_message(
            message.reply_to_id
        ):
            return "reply"
        return None

    def handle_session_status(self, status: str, now: float | None = None) -> None:
        stamp = time.time() if now is None else now
        with self._session_status_lock:
            self._session_status_cache = (stamp, status)
        self.store.set_state(_SESSION_STATUS_KEY, status)
        self.store.audit("gateway", "session_status", {"status": status}, now=stamp)

    # ------------------------------------------------------------------
    # Task queue
    # ------------------------------------------------------------------
    def _with_context(self, task: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(task)
        enriched["context"] = self.store.list_messages(
            task["chat_id"], limit=self.config.context_limit)
        return enriched

    def pending(self, limit: int = 50) -> list[dict[str, Any]]:
        return [self._with_context(task) for task in self.store.list_pending(limit)]

    def claim(self, worker: str = "agent", now: float | None = None) -> dict | None:
        stamp = time.time() if now is None else now
        name = str(worker or "").strip() or "agent"
        if len(name) > MAX_WORKER_NAME_LENGTH:
            raise BridgeError(
                f"worker name must be at most {MAX_WORKER_NAME_LENGTH} characters"
            )
        self.sweep(now=stamp)
        task = self.store.claim_next(name, now=stamp)
        if task is None:
            return None
        self.store.audit(
            name, "task_claimed", {"task_id": task["id"]}, now=stamp
        )
        return self._with_context(task)

    def heartbeat(self, task_id: int, now: float | None = None) -> bool:
        return self.store.heartbeat(task_id, now=now)

    def handover(self, task_id: int) -> bool:
        done = self.store.handover(task_id)
        if done:
            self.store.audit("agent", "task_handover", {"task_id": task_id})
        return done

    def complete(self, task_id: int, now: float | None = None) -> bool:
        done = self.store.complete(task_id, now=now)
        if done:
            self.store.audit("agent", "task_completed", {"task_id": task_id}, now=now)
        return done

    def fail(self, task_id: int, error: str = "", now: float | None = None) -> bool:
        done = self.store.fail(task_id, error=error, now=now)
        if done:
            self.store.audit("agent", "task_failed", {"task_id": task_id}, now=now)
        return done

    def get_task(self, task_id: int) -> dict[str, Any] | None:
        return self.store.get_task(task_id)

    def record_checker_heartbeat(self, now: float | None = None) -> float:
        stamp = time.time() if now is None else now
        self.store.set_state(_CHECKER_HEARTBEAT_KEY, repr(stamp))
        return stamp

    # ------------------------------------------------------------------
    # Replies
    # ------------------------------------------------------------------
    def _reserve_reply_slot(self, chat_id: str, kind: str, now: float) -> int:
        """Atomically reserve rate-limit quota before an agent send.

        The reservation counts immediately, so concurrent replies
        cannot overshoot the limit; the caller releases it if the
        send fails. Ack/reminder never come through here: they do not
        count against the agent-reply limit.
        """
        reservation_id, reason = self.store.reserve_outbound(
            chat_id,
            kind,
            now,
            self.config.rate_limit_per_hour,
            self.config.rate_limit_min_interval_seconds,
        )
        if reservation_id is None:
            if reason == "interval":
                raise RateLimitedError(
                    "minimum interval between replies not reached"
                )
            raise RateLimitedError("hourly reply limit reached for this chat")
        return reservation_id

    @staticmethod
    def _response_message_id(response: Any) -> str | None:
        if isinstance(response, dict):
            raw = response.get("id")
            if isinstance(raw, str):
                return raw
            if isinstance(raw, dict):
                inner = raw.get("_serialized") or raw.get("id")
                return str(inner) if inner else None
        return None

    def _record_sent(
        self, chat_id: str, kind: str, response: Any, now: float
    ) -> str | None:
        message_id = self._response_message_id(response)
        self.store.record_outbound(chat_id, message_id, kind, now=now)
        return message_id

    def _send_text_best_effort(
        self, chat_id: str, text: str, kind: str, now: float
    ) -> bool:
        # Ack/reminder are system messages: they neither consume the
        # agent-reply quota nor are blocked by it, so they can never
        # crowd out (or be crowded out by) a formal reply.
        try:
            response = self.gateway.send_text(chat_id, text)
        except Exception as exc:  # ACK/reminder failure must not break flow
            self.store.audit(
                "bridge",
                f"{kind}_failed",
                {"chat": mask_chat_id(chat_id), "error": type(exc).__name__},
                now=now,
            )
            return False
        self._record_sent(chat_id, kind, response, now)
        return True

    def reply_text(
        self,
        chat_id: str,
        text: str,
        task_id: int | None = None,
        complete: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        stamp = time.time() if now is None else now
        if not self.is_allowed(chat_id):
            raise NotAllowedError("chat is not on the allowlist")
        if not text or not text.strip():
            raise BridgeError("text must not be empty")
        if len(text) > MAX_REPLY_TEXT_LENGTH:
            raise BridgeError(
                f"text must be at most {MAX_REPLY_TEXT_LENGTH} characters"
            )
        reservation_id = self._reserve_reply_slot(chat_id, "text", stamp)
        try:
            response = self.gateway.send_text(chat_id, text)
        except Exception:
            self.store.release_outbound(reservation_id)
            raise
        message_id = self._response_message_id(response)
        self.store.finalize_outbound(reservation_id, message_id)
        self.store.audit(
            "agent",
            "reply_text",
            {"chat": mask_chat_id(chat_id), "task_id": task_id},
            now=stamp,
        )
        completed = False
        if complete and task_id is not None:
            completed = self.complete(task_id, now=stamp)
        return {"message_id": message_id, "completed": completed}

    def reply_media(
        self,
        chat_id: str,
        data: bytes,
        mimetype: str,
        filename: str,
        kind: str,
        caption: str = "",
        approved: bool = False,
        scope: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Media replies need approval AND admin scope, both.

        approved=False is refused even for an admin caller, and an
        approval flag without admin scope is refused too. The HTTP
        layer enforces admin scope; this check is defence in depth so
        no other caller can bypass the gate by accident. Note the flag
        is a guard against mistakes, not proof of human review.
        """
        stamp = time.time() if now is None else now
        if not approved or scope != "admin":
            raise NotAllowedError(
                "media replies require approval and admin scope"
            )
        if kind not in _MEDIA_KINDS:
            raise BridgeError(f"unsupported media kind: {kind!r}")
        if not data:
            raise BridgeError("media data must not be empty")
        if len(data) > self.config.media_max_bytes:
            raise BridgeError("media exceeds the configured size limit")
        if not self.is_allowed(chat_id):
            raise NotAllowedError("chat is not on the allowlist")
        reservation_id = self._reserve_reply_slot(chat_id, kind, stamp)
        try:
            response = self.gateway.send_media(
                chat_id, data, mimetype, filename, kind, caption
            )
        except Exception:
            self.store.release_outbound(reservation_id)
            raise
        message_id = self._response_message_id(response)
        self.store.finalize_outbound(reservation_id, message_id)
        self.store.audit(
            "agent",
            "reply_media",
            {"chat": mask_chat_id(chat_id), "kind": kind},
            now=stamp,
        )
        return {"message_id": message_id}

    def fetch_media(self, message_id: str) -> dict[str, Any]:
        message = self.store.get_message(message_id)
        if message is None:
            raise NotFoundError("message not found")
        media = message.get("media") or {}
        ref = str(media.get("url") or "")
        if not ref:
            raise NotFoundError("message has no media")
        data, mimetype = self.gateway.fetch_media(ref)
        if len(data) > self.config.media_max_bytes:
            raise GatewayError("media exceeds the configured size limit")
        return {
            "data": data,
            "mimetype": mimetype or str(media.get("mimetype") or ""),
            "filename": str(media.get("filename") or ""),
        }

    def messages(
        self, chat_id: str, limit: int | None = None
    ) -> list[dict[str, Any]]:
        if not self.is_allowed(chat_id):
            raise NotAllowedError("chat is not on the allowlist")
        # The configured context limit is the ceiling: callers may ask
        # for fewer, never more than CONTEXT_LIMIT.
        effective = self.config.context_limit
        if limit is not None:
            effective = max(1, min(int(limit), effective))
        return self.store.list_messages(chat_id, limit=effective)

    # ------------------------------------------------------------------
    # Sweep, status, retention
    # ------------------------------------------------------------------
    def sweep(self, now: float | None = None) -> dict[str, Any]:
        """Requeue stale claims; mark (and optionally announce) overdue
        pending tasks so nothing waits in silence."""
        stamp = time.time() if now is None else now
        requeued = self.store.requeue_stale_claimed(
            stamp, self.config.claim_timeout_seconds
        )
        for task in requeued:
            self.store.audit(
                "bridge", "task_requeued_stale", {"task_id": task["id"]}, now=stamp
            )
        reminded: list[int] = []
        due = self.store.pending_due_reminder(
            stamp, self.config.pending_reminder_seconds
        )
        for task in due:
            if not self.store.mark_reminder(task["id"], now=stamp):
                continue
            reminded.append(task["id"])
            self.store.audit(
                "bridge",
                "task_reminder",
                {"task_id": task["id"], "chat": mask_chat_id(task["chat_id"])},
                now=stamp,
            )
            if self.config.reminder_enabled:
                self._send_text_best_effort(
                    task["chat_id"], self.config.reminder_text, "reminder", stamp
                )
        return {
            "requeued": [task["id"] for task in requeued],
            "reminded": reminded,
        }

    def status(self, now: float | None = None) -> dict[str, Any]:
        stamp = time.time() if now is None else now
        checker_raw = self.store.get_state(_CHECKER_HEARTBEAT_KEY)
        checker_age: float | None = None
        if checker_raw:
            try:
                checker_age = max(0.0, stamp - float(checker_raw))
            except ValueError:
                checker_age = None
        session_status = self._gateway_session_status(stamp)
        discovered = self.store.list_discovered(stamp)
        return {
            "version": __version__,
            "tasks": self.store.task_counts(),
            "messages_stored": self.store.message_count(),
            "allowed_chats": [
                mask_chat_id(chat_id) for chat_id in self.allowed_chat_ids()
            ],
            "discovery_enabled": self.config.discovery_enabled,
            "discovered_chats": [
                mask_chat_id(entry["chat_id"]) for entry in discovered
            ],
            "checker_heartbeat_age_seconds": checker_age,
            "gateway_session_status": session_status,
        }

    def _gateway_session_status(self, stamp: float) -> str:
        """Gateway session status, cached for a few seconds.

        The lock is held across the gateway call so a burst of status
        polls makes one gateway request, not one each. Failures fall
        back to the last webhook-reported status and are cached too,
        so a down gateway is not hammered either.
        """
        with self._session_status_lock:
            cached = self._session_status_cache
            if (
                cached is not None
                and 0 <= stamp - cached[0] < SESSION_STATUS_CACHE_TTL_SECONDS
            ):
                return cached[1]
            try:
                session_status = self.gateway.session_status()
            except Exception:
                session_status = self.store.get_state(
                    _SESSION_STATUS_KEY, "unknown"
                )
            self._session_status_cache = (stamp, session_status)
            return session_status

    def discovered_chats(self, now: float | None = None) -> list[dict[str, Any]]:
        """Full discovered chat ids for the operator (admin endpoint only).

        Status output masks ids; this is how an operator learns the exact
        id to allowlist after an opt-in discovery window.
        """
        stamp = time.time() if now is None else now
        return self.store.list_discovered(stamp)

    def cleanup(self, now: float | None = None) -> dict[str, int]:
        stamp = time.time() if now is None else now
        counts = self.store.cleanup(self.config.retention_days, stamp)
        self.store.audit("admin", "retention_cleanup", dict(counts), now=stamp)
        return counts
