"""Core service behaviour plus an HTTP smoke test.

Fake gateway, fake ids (group-1@g.us), in-memory store. Nothing here
touches a network beyond a loopback test server on an ephemeral port.
"""

import base64
import hashlib
import hmac
import http.client
import json
import os
import socket
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock

from whatsapp_muse_task_bridge import server as server_module
from whatsapp_muse_task_bridge.config import Config
from whatsapp_muse_task_bridge.core import (
    MAX_REPLY_TEXT_LENGTH,
    MAX_WORKER_NAME_LENGTH,
    BridgeError,
    BridgeService,
    NotAllowedError,
    RateLimitedError,
    mask_chat_id,
)
from whatsapp_muse_task_bridge.gateway import GatewayError
from whatsapp_muse_task_bridge.models import InboundMessage
from whatsapp_muse_task_bridge.server import (
    SOCKET_TIMEOUT_SECONDS,
    WEBHOOK_MAX_BODY_BYTES,
    create_server,
)
from whatsapp_muse_task_bridge.store import Store
from whatsapp_muse_task_bridge.waha import WahaGateway

NOW = 1_700_000_000.0
CHAT = "group-1@g.us"
OTHER_CHAT = "group-2@g.us"
BOT = "bot-1@c.us"


class FakeGateway:
    def __init__(self):
        self.sent_text = []
        self.sent_media = []
        self.fail_send = False
        self.media_bytes = (b"media-bytes", "image/jpeg")
        self.session_status_calls = 0
        self._lock = threading.Lock()

    def send_text(self, chat_id, text):
        if self.fail_send:
            raise GatewayError("gateway down")
        with self._lock:
            self.sent_text.append((chat_id, text))
            return {"id": f"out-{len(self.sent_text)}"}

    def send_media(self, chat_id, data, mimetype, filename, kind, caption=""):
        if self.fail_send:
            raise GatewayError("gateway down")
        with self._lock:
            self.sent_media.append(
                (chat_id, data, mimetype, filename, kind, caption)
            )
        return {"id": "out-media-1"}

    def fetch_media(self, media_ref):
        return self.media_bytes

    def session_status(self):
        self.session_status_calls += 1
        return "WORKING"

    def verify_webhook(self, headers, body):
        return True

    def parse_event(self, payload):
        return None


class SlowGateway(FakeGateway):
    """Sends that stay in flight, so check-then-send races would show."""

    def send_text(self, chat_id, text):
        time.sleep(0.05)
        return super().send_text(chat_id, text)


def make_config(**overrides):
    values = dict(
        read_token="read-token-0123456789abcdef",
        write_token="write-token-0123456789abcde",
        admin_token="admin-token-0123456789abcde",
        webhook_hmac_secret="hmac-secret-0123456789abcdef",
        waha_api_key="waha-key-0123456789abcdef00",  # gitleaks:allow (fake test fixture)
        allowed_chat_ids=(CHAT,),
        bot_identifiers=(BOT,),
        rate_limit_min_interval_seconds=0,
    )
    values.update(overrides)
    return Config(**values)


def make_service(gateway=None, **config_overrides):
    gateway = gateway or FakeGateway()
    service = BridgeService(
        make_config(**config_overrides), Store(":memory:"), gateway
    )
    return service, gateway


def message(**overrides):
    values = dict(
        account_id="default",
        chat_id=CHAT,
        message_id="msg-1",
        sender_id="user-1@c.us",
        body="hello",
        timestamp=NOW,
    )
    values.update(overrides)
    return InboundMessage(**values)


class TriggerTests(unittest.TestCase):
    def test_mention_triggers(self):
        service, _ = make_service()
        result = service.handle_inbound(
            message(mentions=(BOT,)), now=NOW
        )
        self.assertTrue(result["triggered"])
        self.assertEqual(result["reason"], "mention")
        self.assertEqual(len(service.pending()), 1)

    def test_mention_matches_by_user_part(self):
        service, _ = make_service()
        result = service.handle_inbound(
            message(mentions=("bot-1@lid",)), now=NOW
        )
        self.assertTrue(result["triggered"])

    def test_reply_to_bot_participant_triggers(self):
        service, _ = make_service()
        result = service.handle_inbound(
            message(reply_to_id="msg-0", reply_to_participant=BOT), now=NOW
        )
        self.assertEqual(result["reason"], "reply")

    def test_reply_to_outbound_message_triggers(self):
        service, _ = make_service()
        service.reply_text(CHAT, "earlier answer", now=NOW)
        result = service.handle_inbound(
            message(message_id="msg-2", reply_to_id="out-1"), now=NOW + 10
        )
        self.assertTrue(result["triggered"])
        self.assertEqual(result["reason"], "reply")

    def test_keyword_triggers_when_configured(self):
        service, _ = make_service(trigger_keywords=("assistant",))
        result = service.handle_inbound(
            message(body="hey Assistant, help"), now=NOW
        )
        self.assertEqual(result["reason"], "keyword")

    def test_reply_mentioning_someone_else_does_not_trigger(self):
        service, _ = make_service()
        result = service.handle_inbound(
            message(
                reply_to_id="msg-0",
                reply_to_participant=BOT,
                mentions=("colleague-1@c.us",),
            ),
            now=NOW,
        )
        self.assertTrue(result["stored"])
        self.assertFalse(result["triggered"])
        self.assertEqual(service.pending(), [])

    def test_reply_mentioning_bot_and_someone_else_triggers(self):
        service, _ = make_service()
        result = service.handle_inbound(
            message(
                reply_to_id="msg-0",
                reply_to_participant=BOT,
                mentions=("colleague-1@c.us", BOT),
            ),
            now=NOW,
        )
        self.assertTrue(result["triggered"])
        self.assertEqual(result["reason"], "mention")

    def test_keyword_with_other_mention_triggers(self):
        service, _ = make_service(trigger_keywords=("@assistant",))
        result = service.handle_inbound(
            message(
                body="@assistant and @colleague, please look",
                mentions=("colleague-1@c.us",),
            ),
            now=NOW,
        )
        self.assertTrue(result["triggered"])
        self.assertEqual(result["reason"], "keyword")

    def test_body_mention_other_reply_does_not_trigger(self):
        # Real gateway shape: mentions empty, @ only in body text.
        service, _ = make_service(bot_identifiers=("139457621700837@lid",))
        result = service.handle_inbound(
            message(body="@154653316628576 loop test 1", mentions=(),
                    reply_to_id="msg-0",
                    reply_to_participant="139457621700837@lid"),
            now=NOW)
        self.assertFalse(result["triggered"])

    def test_body_mention_bot_and_other_triggers(self):
        service, _ = make_service(bot_identifiers=("139457621700837@lid",))
        result = service.handle_inbound(
            message(body="@139457621700837 @154653316628576 loop test 2",
                    mentions=()), now=NOW)
        self.assertTrue(result["triggered"])
        self.assertEqual(result["reason"], "mention")

    def test_body_mention_other_with_keyword_triggers(self):
        service, _ = make_service(
            bot_identifiers=("139457621700837@lid",),
            trigger_keywords=("@muse",))
        result = service.handle_inbound(
            message(body="@154653316628576 @muse loop test 4", mentions=()),
            now=NOW)
        self.assertTrue(result["triggered"])
        self.assertEqual(result["reason"], "keyword")

    def test_reply_no_body_mention_triggers(self):
        service, _ = make_service(bot_identifiers=("139457621700837@lid",))
        result = service.handle_inbound(
            message(body="loop test 3", mentions=(), reply_to_id="msg-0",
                    reply_to_participant="139457621700837@lid"), now=NOW)
        self.assertTrue(result["triggered"])
        self.assertEqual(result["reason"], "reply")

    def test_no_trigger_stores_context_only(self):
        service, _ = make_service()
        result = service.handle_inbound(message(), now=NOW)
        self.assertTrue(result["stored"])
        self.assertFalse(result["triggered"])
        self.assertEqual(service.pending(), [])
        self.assertEqual(len(service.messages(CHAT)), 1)

    def test_from_me_never_triggers(self):
        service, _ = make_service()
        result = service.handle_inbound(
            message(from_me=True, mentions=(BOT,)), now=NOW
        )
        self.assertFalse(result["triggered"])
        self.assertEqual(result["reason"], "from_me")
        # Stored as context (message.any deliveries land here) and
        # remembered as outbound, so a reply to it can trigger.
        self.assertTrue(result["stored"])
        stored = service.messages(CHAT)
        self.assertEqual([m["message_id"] for m in stored], ["msg-1"])
        self.assertTrue(stored[0]["from_me"])
        self.assertEqual(service.pending(), [])
        self.assertTrue(service.store.is_outbound_message("msg-1"))
        reply = service.handle_inbound(
            message(message_id="msg-2", reply_to_id="msg-1"), now=NOW + 10
        )
        self.assertTrue(reply["triggered"])
        self.assertEqual(reply["reason"], "reply")

    def test_duplicate_delivery_deduped(self):
        service, _ = make_service()
        first = service.handle_inbound(message(mentions=(BOT,)), now=NOW)
        second = service.handle_inbound(message(mentions=(BOT,)), now=NOW + 1)
        self.assertTrue(first["triggered"])
        self.assertEqual(second["reason"], "duplicate")
        self.assertEqual(len(service.pending()), 1)


class AllowlistTests(unittest.TestCase):
    def test_non_allowlisted_content_not_stored(self):
        service, _ = make_service()
        result = service.handle_inbound(
            message(chat_id=OTHER_CHAT, mentions=(BOT,)), now=NOW
        )
        self.assertFalse(result["stored"])
        self.assertFalse(result["triggered"])
        self.assertEqual(service.store.message_count(), 0)
        with self.assertRaises(NotAllowedError):
            service.messages(OTHER_CHAT)

    def test_discovery_records_metadata_only(self):
        service, _ = make_service(discovery_enabled=True)
        result = service.handle_inbound(
            message(
                chat_id=OTHER_CHAT,
                body="secret content",
                sender_id="someone@c.us",
                mentions=(BOT,),
            ),
            now=NOW,
        )
        self.assertTrue(result["discovered"])
        self.assertFalse(result["stored"])
        self.assertFalse(result["triggered"])
        self.assertEqual(service.store.message_count(), 0)
        self.assertEqual(service.pending(), [])
        discovered = service.store.list_discovered(NOW)
        self.assertEqual([d["chat_id"] for d in discovered], [OTHER_CHAT])
        # Only id + first-seen/expiry metadata: no body, no sender.
        self.assertEqual(
            set(discovered[0]), {"chat_id", "first_seen", "expires_at"}
        )
        self.assertNotIn("secret content", json.dumps(discovered))
        self.assertNotIn("someone", json.dumps(discovered))
        # Expired discovery rows disappear.
        self.assertEqual(
            service.store.list_discovered(NOW + 10 * 86400), []
        )

    def test_allowlisted_messages_all_stored(self):
        # Documented storage behaviour: every message in an
        # allowlisted chat is stored, triggered or not.
        service, _ = make_service()
        for index in range(3):
            result = service.handle_inbound(
                message(message_id=f"msg-{index}", body=f"chat {index}"),
                now=NOW + index,
            )
            self.assertTrue(result["stored"])
            self.assertFalse(result["triggered"])
        self.assertEqual(len(service.messages(CHAT)), 3)

    def test_admin_can_add_chat(self):
        service, _ = make_service()
        service.add_allowed_chat(OTHER_CHAT)
        result = service.handle_inbound(
            message(chat_id=OTHER_CHAT, mentions=(BOT,)), now=NOW
        )
        self.assertTrue(result["triggered"])

    def test_reply_to_non_allowlisted_rejected(self):
        service, _ = make_service()
        with self.assertRaises(NotAllowedError):
            service.reply_text(OTHER_CHAT, "hi", now=NOW)


class TaskQueueTests(unittest.TestCase):
    def setUp(self):
        self.service, self.gateway = make_service()
        self.service.handle_inbound(message(mentions=(BOT,)), now=NOW)

    def test_claim_is_exclusive(self):
        task = self.service.claim("worker-a", now=NOW + 1)
        self.assertIsNotNone(task)
        self.assertEqual(task["status"], "claimed")
        self.assertTrue(task["context"])  # context rides along
        self.assertIsNone(self.service.claim("worker-b", now=NOW + 2))

    def test_context_limit_configured(self):
        service, _ = make_service(context_limit=3)
        for i in range(5):
            service.handle_inbound(
                message(message_id=f"ctx-{i}", body=f"m{i}"),
                now=NOW + i,
            )
        service.handle_inbound(
            message(message_id="ctx-trigger", mentions=(BOT,)), now=NOW + 10
        )
        task = service.claim("worker-a", now=NOW + 11)
        self.assertEqual(len(task["context"]), 3)
        # /api/messages path: default and explicit limits are both
        # capped at CONTEXT_LIMIT.
        self.assertEqual(len(service.messages(CHAT)), 3)
        self.assertEqual(len(service.messages(CHAT, limit=100)), 3)
        self.assertEqual(len(service.messages(CHAT, limit=2)), 2)

    def test_worker_name_length_limit(self):
        with self.assertRaises(BridgeError):
            self.service.claim("w" * (MAX_WORKER_NAME_LENGTH + 1), now=NOW + 1)
        # The task was not claimed by the rejected attempt.
        task = self.service.claim("w" * MAX_WORKER_NAME_LENGTH, now=NOW + 2)
        self.assertIsNotNone(task)
        self.assertEqual(task["claimed_by"], "w" * MAX_WORKER_NAME_LENGTH)

    def test_heartbeat_and_complete(self):
        task = self.service.claim("worker-a", now=NOW + 1)
        self.assertTrue(self.service.heartbeat(task["id"], now=NOW + 100))
        self.assertTrue(self.service.complete(task["id"], now=NOW + 200))
        self.assertEqual(
            self.service.get_task(task["id"])["status"], "completed"
        )
        self.assertFalse(self.service.complete(task["id"], now=NOW + 300))

    def test_handover_returns_to_pending(self):
        task = self.service.claim("worker-a", now=NOW + 1)
        self.assertTrue(self.service.handover(task["id"]))
        again = self.service.claim("worker-b", now=NOW + 2)
        self.assertEqual(again["id"], task["id"])
        self.assertEqual(again["claimed_by"], "worker-b")
        self.assertEqual(again["attempts"], 2)

    def test_fail_records_error(self):
        task = self.service.claim("worker-a", now=NOW + 1)
        self.assertTrue(self.service.fail(task["id"], "boom", now=NOW + 2))
        stored = self.service.get_task(task["id"])
        self.assertEqual(stored["status"], "failed")
        self.assertEqual(stored["last_error"], "boom")

    def test_stale_claim_requeued_by_sweep(self):
        service, _ = make_service(claim_timeout_seconds=60)
        service.handle_inbound(message(mentions=(BOT,)), now=NOW)
        task = service.claim("worker-a", now=NOW)
        result = service.sweep(now=NOW + 61)
        self.assertEqual(result["requeued"], [task["id"]])
        self.assertEqual(service.get_task(task["id"])["status"], "pending")

    def test_fresh_claim_not_requeued(self):
        service, _ = make_service(claim_timeout_seconds=60)
        service.handle_inbound(message(mentions=(BOT,)), now=NOW)
        service.claim("worker-a", now=NOW)
        service.heartbeat(1, now=NOW + 50)
        self.assertEqual(service.sweep(now=NOW + 61)["requeued"], [])

    def test_pending_reminder_marked_once_and_announced(self):
        service, gateway = make_service(
            pending_reminder_seconds=60, reminder_enabled=True
        )
        service.handle_inbound(message(mentions=(BOT,)), now=NOW)
        first = service.sweep(now=NOW + 61)
        second = service.sweep(now=NOW + 122)
        self.assertEqual(len(first["reminded"]), 1)
        self.assertEqual(second["reminded"], [])
        self.assertEqual(len(gateway.sent_text), 1)  # one reminder message


class AckAndReplyTests(unittest.TestCase):
    def test_ack_sent_when_enabled(self):
        service, gateway = make_service(ack_enabled=True)
        result = service.handle_inbound(message(mentions=(BOT,)), now=NOW)
        self.assertTrue(result["ack_sent"])
        self.assertEqual(len(gateway.sent_text), 1)

    def test_ack_failure_keeps_task(self):
        gateway = FakeGateway()
        gateway.fail_send = True
        service, _ = make_service(gateway, ack_enabled=True)
        result = service.handle_inbound(message(mentions=(BOT,)), now=NOW)
        self.assertTrue(result["triggered"])
        self.assertFalse(result["ack_sent"])
        self.assertEqual(len(service.pending()), 1)

    def test_reply_text_records_outbound(self):
        service, gateway = make_service()
        result = service.reply_text(CHAT, "answer", now=NOW)
        self.assertEqual(result["message_id"], "out-1")
        self.assertTrue(service.store.is_outbound_message("out-1"))

    def test_rate_limit_hourly(self):
        service, _ = make_service(rate_limit_per_hour=2)
        service.reply_text(CHAT, "one", now=NOW)
        service.reply_text(CHAT, "two", now=NOW + 1)
        with self.assertRaises(RateLimitedError):
            service.reply_text(CHAT, "three", now=NOW + 2)
        # Window slides: an hour later replies work again.
        service.reply_text(CHAT, "later", now=NOW + 3601)

    def test_rate_limit_min_interval(self):
        service, _ = make_service(rate_limit_min_interval_seconds=30)
        service.reply_text(CHAT, "one", now=NOW)
        with self.assertRaises(RateLimitedError):
            service.reply_text(CHAT, "two", now=NOW + 10)

    def test_media_reply_requires_approval_and_admin(self):
        service, gateway = make_service()
        # Neither, approval-only and admin-only are all refused.
        for kwargs in (
            {},
            {"approved": True},
            {"approved": False, "scope": "admin"},
            {"scope": "admin"},
            {"approved": True, "scope": "write"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(NotAllowedError):
                    service.reply_media(
                        CHAT, b"data", "image/jpeg", "a.jpg", "image",
                        now=NOW, **kwargs,
                    )
        self.assertEqual(gateway.sent_media, [])
        service.reply_media(
            CHAT, b"data", "image/jpeg", "a.jpg", "image",
            approved=True, scope="admin", now=NOW,
        )
        self.assertEqual(len(gateway.sent_media), 1)

    def test_media_reply_size_and_kind_checks(self):
        service, _ = make_service(media_max_bytes=4)
        with self.assertRaises(Exception):
            service.reply_media(
                CHAT, b"12345", "image/jpeg", "a.jpg", "image",
                approved=True, scope="admin", now=NOW,
            )
        with self.assertRaises(Exception):
            service.reply_media(
                CHAT, b"12", "image/jpeg", "a.jpg", "sticker",
                approved=True, scope="admin", now=NOW,
            )

    def test_reply_text_length_limit(self):
        service, gateway = make_service(rate_limit_per_hour=1)
        with self.assertRaises(BridgeError):
            service.reply_text(CHAT, "x" * (MAX_REPLY_TEXT_LENGTH + 1), now=NOW)
        self.assertEqual(gateway.sent_text, [])
        # The rejected reply consumed no quota; max length is fine.
        service.reply_text(CHAT, "x" * MAX_REPLY_TEXT_LENGTH, now=NOW)
        self.assertEqual(len(gateway.sent_text), 1)

    def test_rate_limit_concurrent_replies_never_overshoot(self):
        service, gateway = make_service(
            SlowGateway(), rate_limit_per_hour=3
        )
        outcomes = []

        def reply(index):
            try:
                service.reply_text(CHAT, f"reply {index}", now=NOW)
                outcomes.append("sent")
            except RateLimitedError:
                outcomes.append("limited")

        threads = [
            threading.Thread(target=reply, args=(index,))
            for index in range(10)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(outcomes.count("sent"), 3)
        self.assertEqual(outcomes.count("limited"), 7)
        self.assertEqual(len(gateway.sent_text), 3)

    def test_rate_limit_reservation_released_on_send_failure(self):
        gateway = FakeGateway()
        gateway.fail_send = True
        service, _ = make_service(gateway, rate_limit_per_hour=1)
        with self.assertRaises(GatewayError):
            service.reply_text(CHAT, "will fail", now=NOW)
        with self.assertRaises(GatewayError):
            service.reply_media(
                CHAT, b"data", "image/jpeg", "a.jpg", "image",
                approved=True, scope="admin", now=NOW,
            )
        # Both reservations were released: quota is intact again.
        gateway.fail_send = False
        service.reply_text(CHAT, "works now", now=NOW)
        with self.assertRaises(RateLimitedError):
            service.reply_text(CHAT, "one too many", now=NOW)

    def test_ack_does_not_consume_agent_quota(self):
        service, gateway = make_service(
            ack_enabled=True,
            rate_limit_per_hour=1,
            rate_limit_min_interval_seconds=30,
        )
        result = service.handle_inbound(message(mentions=(BOT,)), now=NOW)
        self.assertTrue(result["ack_sent"])
        # Immediate formal reply: ack used no quota and started no
        # minimum-interval window.
        service.reply_text(CHAT, "formal answer", now=NOW + 1)
        with self.assertRaises(RateLimitedError):
            service.reply_text(CHAT, "second answer", now=NOW + 100)
        self.assertEqual(len(gateway.sent_text), 2)  # ack + one reply

    def test_ack_not_blocked_by_full_agent_quota(self):
        service, gateway = make_service(ack_enabled=True, rate_limit_per_hour=1)
        service.reply_text(CHAT, "formal answer", now=NOW)
        result = service.handle_inbound(
            message(message_id="msg-2", mentions=(BOT,)), now=NOW + 1
        )
        self.assertTrue(result["ack_sent"])
        self.assertEqual(len(gateway.sent_text), 2)

    def test_reminder_does_not_consume_agent_quota(self):
        service, gateway = make_service(
            pending_reminder_seconds=60,
            reminder_enabled=True,
            rate_limit_per_hour=1,
        )
        service.handle_inbound(message(mentions=(BOT,)), now=NOW)
        service.sweep(now=NOW + 61)
        self.assertEqual(len(gateway.sent_text), 1)  # the reminder
        service.reply_text(CHAT, "formal answer", now=NOW + 62)
        with self.assertRaises(RateLimitedError):
            service.reply_text(CHAT, "second answer", now=NOW + 63)


class RetentionAndStatusTests(unittest.TestCase):
    def test_retention_cleanup(self):
        service, _ = make_service(retention_days=30)
        old = NOW - 40 * 86400
        service.handle_inbound(
            message(message_id="msg-old", timestamp=old), now=old
        )
        service.handle_inbound(
            message(message_id="msg-new", timestamp=NOW), now=NOW
        )
        counts = service.cleanup(now=NOW)
        self.assertEqual(counts["messages"], 1)
        remaining = service.messages(CHAT)
        self.assertEqual([m["message_id"] for m in remaining], ["msg-new"])

    def test_retention_uses_ingest_time_not_message_timestamp(self):
        service, _ = make_service(retention_days=30)
        old = NOW - 40 * 86400
        # Future-dated by the sender, but ingested long ago: deleted.
        service.handle_inbound(
            message(message_id="msg-future", timestamp=NOW + 365 * 86400),
            now=old,
        )
        # Backdated by the sender, but only just ingested: kept.
        service.handle_inbound(
            message(message_id="msg-backdated", timestamp=old), now=NOW
        )
        counts = service.cleanup(now=NOW)
        self.assertEqual(counts["messages"], 1)
        remaining = service.messages(CHAT)
        self.assertEqual(
            [m["message_id"] for m in remaining], ["msg-backdated"]
        )

    def test_open_task_message_survives_cleanup(self):
        service, _ = make_service(retention_days=30)
        old = NOW - 40 * 86400
        service.handle_inbound(
            message(message_id="msg-old", timestamp=old, mentions=(BOT,)),
            now=old,
        )
        counts = service.cleanup(now=NOW)
        self.assertEqual(counts["messages"], 0)
        self.assertEqual(len(service.pending()), 1)

    def test_status_masks_chat_ids(self):
        service, _ = make_service()
        status = service.status(now=NOW)
        self.assertEqual(status["allowed_chats"], [mask_chat_id(CHAT)])
        self.assertNotIn(CHAT, json.dumps(status))
        self.assertEqual(status["gateway_session_status"], "WORKING")

    def test_mask_chat_id_keeps_two_characters(self):
        self.assertEqual(mask_chat_id("group-1@g.us"), "gr***@g.us")
        self.assertEqual(mask_chat_id("123456789@g.us"), "12***@g.us")
        self.assertEqual(mask_chat_id("abcdef"), "ab***")
        self.assertEqual(mask_chat_id("ab@g.us"), "***@g.us")
        self.assertEqual(mask_chat_id("ab"), "***")

    def test_status_session_status_cached(self):
        service, gateway = make_service()
        first = service.status(now=NOW)
        second = service.status(now=NOW + 4)  # inside the 5s TTL
        self.assertEqual(first["gateway_session_status"], "WORKING")
        self.assertEqual(second["gateway_session_status"], "WORKING")
        self.assertEqual(gateway.session_status_calls, 1)
        service.status(now=NOW + 6)  # TTL expired: ask the gateway again
        self.assertEqual(gateway.session_status_calls, 2)

    def test_fetch_media_via_gateway(self):
        service, _ = make_service()
        service.handle_inbound(
            message(media={"url": "/api/files/default/msg-1.jpg",
                           "mimetype": "image/jpeg", "filename": "a.jpg"}),
            now=NOW,
        )
        result = service.fetch_media("msg-1")
        self.assertEqual(result["data"], b"media-bytes")


class StorePermissionTests(unittest.TestCase):
    def test_new_db_file_is_owner_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "bridge.db")
            store = Store(path)
            try:
                mode = stat.S_IMODE(os.stat(path).st_mode)
                self.assertEqual(mode, 0o600)
                for suffix in ("-wal", "-shm"):
                    sidecar = path + suffix
                    if os.path.exists(sidecar):
                        self.assertEqual(
                            stat.S_IMODE(os.stat(sidecar).st_mode), 0o600
                        )
            finally:
                store.close()

    def test_existing_db_file_is_tightened(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "bridge.db")
            with open(path, "wb"):
                pass
            os.chmod(path, 0o644)
            store = Store(path)
            try:
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            finally:
                store.close()

    def test_chmod_failure_does_not_crash(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "bridge.db")
            with mock.patch(
                "whatsapp_muse_task_bridge.store.os.chmod",
                side_effect=OSError("not permitted"),
            ):
                store = Store(path)  # best-effort: no raise
            store.close()


class ServerSmokeTests(unittest.TestCase):
    """End-to-end over loopback HTTP with the real WAHA parser."""

    @classmethod
    def setUpClass(cls):
        cls.config = make_config(bind_port=0)
        gateway = WahaGateway(
            base_url="http://waha:3000",
            api_key=cls.config.waha_api_key,
            session="default",
            hmac_secret=cls.config.webhook_hmac_secret,
            opener=lambda request, timeout=None: _JsonResponse(),
        )
        cls.service = BridgeService(cls.config, Store(":memory:"), gateway)
        cls.server = create_server(cls.config, cls.service)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        payload = json.dumps(body).encode() if body is not None else None
        connection.request(method, path, body=payload, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, json.loads(data) if data else {}

    def auth(self, token):
        return {"Authorization": f"Bearer {token}"}

    def post_signed_webhook(self, payload):
        raw = json.dumps(payload).encode()
        signature = hmac.new(
            self.config.webhook_hmac_secret.encode(), raw, hashlib.sha512
        ).hexdigest()
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request(
            "POST", "/webhook/waha", body=raw,
            headers={"X-Webhook-Hmac": signature},
        )
        response = connection.getresponse()
        body = json.loads(response.read())
        connection.close()
        return response.status, body

    def test_healthz_public(self):
        status, body = self.request("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertIn("version", body)

    def test_admin_discovered_requires_admin(self):
        status, _ = self.request(
            "GET", "/api/admin/discovered",
            headers=self.auth(self.config.read_token))
        self.assertEqual(status, 403)
        status, body = self.request(
            "GET", "/api/admin/discovered",
            headers=self.auth(self.config.admin_token))
        self.assertEqual(status, 200)
        self.assertIn("discovered_chats", body)

    def test_status_requires_token(self):
        status, _ = self.request("GET", "/api/status")
        self.assertEqual(status, 401)
        status, body = self.request(
            "GET", "/api/status", headers=self.auth(self.config.read_token)
        )
        self.assertEqual(status, 200)
        self.assertNotIn(CHAT, json.dumps(body))

    def test_webhook_hmac_and_trigger_flow(self):
        payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg-http-1",
                "from": CHAT,
                "participant": "user-1@c.us",
                "body": "please help",
                "timestamp": int(NOW),
                "mentionedIds": [BOT],
            },
        }
        raw = json.dumps(payload).encode()
        # Unsigned webhook is rejected.
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request("POST", "/webhook/waha", body=raw)
        self.assertEqual(connection.getresponse().status, 401)
        connection.close()
        # Signed webhook creates a pending task.
        signature = hmac.new(
            self.config.webhook_hmac_secret.encode(), raw, hashlib.sha512
        ).hexdigest()
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request(
            "POST", "/webhook/waha", body=raw,
            headers={"X-Webhook-Hmac": signature},
        )
        response = connection.getresponse()
        body = json.loads(response.read())
        connection.close()
        self.assertEqual(response.status, 200)
        self.assertTrue(body["triggered"])
        # Claim it with the write token.
        status, body = self.request(
            "POST", "/api/pending/claim", {"worker": "test"},
            headers=self.auth(self.config.write_token),
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["task"]["message_id"], "msg-http-1")

    def test_webhook_wrong_session_ignored_without_storing(self):
        before_messages = self.service.store.message_count()
        before_pending = len(self.service.pending())
        status, body = self.post_signed_webhook(
            {
                "event": "message",
                "session": "someone-elses-session",
                "payload": {
                    "id": "msg-wrong-session-1",
                    "from": CHAT,
                    "participant": "user-1@c.us",
                    "body": "please help",
                    "timestamp": int(NOW),
                    "mentionedIds": [BOT],
                },
            }
        )
        self.assertEqual(status, 200)
        # Generic ignored response: no session detail leaked.
        self.assertEqual(body, {"ok": True, "ignored": True})
        self.assertEqual(self.service.store.message_count(), before_messages)
        self.assertEqual(len(self.service.pending()), before_pending)
        self.assertIsNone(
            self.service.store.get_message("msg-wrong-session-1")
        )

    def test_webhook_oversize_body_rejected_before_reading(self):
        # Headers only, no body bytes: the 413 must come from the
        # Content-Length check, not after buffering the body.
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(
                b"POST /webhook/waha HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\n"
                + f"Content-Length: {WEBHOOK_MAX_BODY_BYTES + 1}\r\n".encode()
                + b"\r\n"
            )
            response = b""
            while b"\r\n\r\n" not in response:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                response += chunk
        self.assertIn(b" 413 ", response.split(b"\r\n", 1)[0])

    def test_media_route_accepts_body_over_webhook_cap(self):
        # ~900KB of bytes -> ~1.2MB base64 JSON: over the webhook cap,
        # inside the general request limit for media uploads.
        encoded = base64.b64encode(b"x" * (900 * 1024)).decode("ascii")
        self.assertGreater(len(encoded), WEBHOOK_MAX_BODY_BYTES)
        status, body = self.request(
            "POST", "/api/reply/media",
            {"chat_id": CHAT, "kind": "file", "data_base64": encoded,
             "filename": "big.bin", "mimetype": "application/octet-stream",
             "approved": True},
            headers=self.auth(self.config.admin_token),
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])

    def test_socket_timeout_closes_stalled_connection(self):
        self.assertGreater(SOCKET_TIMEOUT_SECONDS, 0)
        self.assertEqual(server_module._Handler.timeout, SOCKET_TIMEOUT_SECONDS)
        config = make_config(bind_port=0)
        service, _ = make_service()
        with mock.patch.object(server_module._Handler, "timeout", 0.2):
            server = create_server(config, service)
            thread = threading.Thread(
                target=server.serve_forever, daemon=True
            )
            thread.start()
            try:
                port = server.server_address[1]
                with socket.create_connection(
                    ("127.0.0.1", port), timeout=5
                ) as sock:
                    # Partial request, then stall: server must hang up.
                    sock.sendall(b"GET /healthz HTTP/1.1\r\nHost: x\r\n")
                    sock.settimeout(5)
                    received = b""
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        received += chunk
                # Closed by timeout (400 or empty), not held open.
                self.assertTrue(
                    received == b"" or b" 400 " in received.split(b"\r\n", 1)[0]
                )
            finally:
                server.shutdown()
                server.server_close()

    def test_worker_and_reply_length_errors_over_http(self):
        status, body = self.request(
            "POST", "/api/pending/claim",
            {"worker": "w" * (MAX_WORKER_NAME_LENGTH + 1)},
            headers=self.auth(self.config.write_token),
        )
        self.assertEqual(status, 400)
        self.assertIn("worker", body["error"])
        status, body = self.request(
            "POST", "/api/reply",
            {"chat_id": CHAT, "text": "x" * (MAX_REPLY_TEXT_LENGTH + 1)},
            headers=self.auth(self.config.write_token),
        )
        self.assertEqual(status, 400)
        self.assertIn(str(MAX_REPLY_TEXT_LENGTH), body["error"])

    def test_scope_enforcement(self):
        # Read token cannot reply; write token cannot send media.
        status, _ = self.request(
            "POST", "/api/reply", {"chat_id": CHAT, "text": "hi"},
            headers=self.auth(self.config.read_token),
        )
        self.assertEqual(status, 403)
        status, _ = self.request(
            "POST", "/api/reply/media",
            {"chat_id": CHAT, "kind": "file", "data_base64": "aGk=",
             "approved": True},
            headers=self.auth(self.config.write_token),
        )
        self.assertEqual(status, 403)
        # Admin scope alone is not approval.
        status, _ = self.request(
            "POST", "/api/reply/media",
            {"chat_id": CHAT, "kind": "file", "data_base64": "aGk=",
             "filename": "a.txt", "mimetype": "text/plain"},
            headers=self.auth(self.config.admin_token),
        )
        self.assertEqual(status, 403)
        # Nor is a truthy non-boolean approved value.
        status, _ = self.request(
            "POST", "/api/reply/media",
            {"chat_id": CHAT, "kind": "file", "data_base64": "aGk=",
             "filename": "a.txt", "mimetype": "text/plain",
             "approved": "false"},
            headers=self.auth(self.config.admin_token),
        )
        self.assertEqual(status, 403)
        status, body = self.request(
            "POST", "/api/reply/media",
            {"chat_id": CHAT, "kind": "file", "data_base64": "aGk=",
             "filename": "a.txt", "mimetype": "text/plain",
             "approved": True},
            headers=self.auth(self.config.admin_token),
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])

    def test_messages_allowlist_enforced(self):
        status, _ = self.request(
            "GET", f"/api/messages?chat_id={OTHER_CHAT}",
            headers=self.auth(self.config.read_token),
        )
        self.assertEqual(status, 403)

    def test_no_update_endpoint(self):
        for path in ("/api/update", "/api/admin/update", "/update"):
            status, _ = self.request(
                "POST", path, {}, headers=self.auth(self.config.admin_token)
            )
            self.assertEqual(status, 404)


class _JsonResponse:
    status = 200
    headers = {}

    def read(self, size=-1):
        return b'{"id": "out-http-1"}'

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


if __name__ == "__main__":
    unittest.main()
