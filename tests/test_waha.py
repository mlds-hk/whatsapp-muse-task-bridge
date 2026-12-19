"""WAHA adapter: HMAC, payload parsing, send payloads, SSRF guard.

All ids and hosts are fake (group-1@g.us, waha.invalid-style base URL
is never contacted: the opener is injected).
"""

import base64
import hashlib
import hmac
import io
import json
import unittest

from whatsapp_muse_task_bridge.gateway import GatewayError
from whatsapp_muse_task_bridge.waha import WahaGateway

SECRET = "hmac-secret-0123456789abcdef"
API_KEY = "waha-key-0123456789abcdef00"  # gitleaks:allow (fake test fixture)
BASE = "http://waha:3000"


class FakeResponse(io.BytesIO):
    def __init__(self, body=b"{}", status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class FakeOpener:
    def __init__(self, response=None):
        self.requests = []
        self.response = response or FakeResponse(b'{"id": "msg-out-1"}')

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        return self.response


def make_gateway(opener=None, **overrides):
    values = dict(
        base_url=BASE,
        api_key=API_KEY,
        session="default",
        hmac_secret=SECRET,
        opener=opener or FakeOpener(),
    )
    values.update(overrides)
    return WahaGateway(**values)


def sign(body: bytes, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()


class WebhookVerifyTests(unittest.TestCase):
    def setUp(self):
        self.gateway = make_gateway()
        self.body = b'{"event": "message"}'

    def test_valid_signature(self):
        headers = {"X-Webhook-Hmac": sign(self.body)}
        self.assertTrue(self.gateway.verify_webhook(headers, self.body))

    def test_header_name_case_insensitive(self):
        headers = {"x-webhook-hmac": sign(self.body)}
        self.assertTrue(self.gateway.verify_webhook(headers, self.body))

    def test_missing_header_fails(self):
        self.assertFalse(self.gateway.verify_webhook({}, self.body))

    def test_wrong_signature_fails(self):
        headers = {"X-Webhook-Hmac": sign(self.body, "other-secret-0123456789")}
        self.assertFalse(self.gateway.verify_webhook(headers, self.body))

    def test_tampered_body_fails(self):
        headers = {"X-Webhook-Hmac": sign(self.body)}
        self.assertFalse(self.gateway.verify_webhook(headers, b'{"event": "x"}'))


class ParseEventTests(unittest.TestCase):
    def setUp(self):
        self.gateway = make_gateway()

    def test_message_basic(self):
        kind, message = self.gateway.parse_event(
            {
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "msg-1",
                    "from": "group-1@g.us",
                    "participant": "user-1@c.us",
                    "body": "hello",
                    "timestamp": 1700000000,
                    "fromMe": False,
                    "type": "chat",
                },
            }
        )
        self.assertEqual(kind, "message")
        self.assertEqual(message.chat_id, "group-1@g.us")
        self.assertEqual(message.sender_id, "user-1@c.us")
        self.assertEqual(message.body, "hello")
        self.assertEqual(message.timestamp, 1700000000)
        self.assertFalse(message.from_me)

    def test_mention_shapes(self):
        shapes = [
            ["bot-1@c.us"],
            [{"id": {"_serialized": "bot-1@c.us"}}],
            [{"_serialized": "bot-1@c.us"}],
            [{"id": "bot-1@c.us"}],
        ]
        for mentioned in shapes:
            with self.subTest(mentioned=mentioned):
                _, message = self.gateway.parse_event(
                    {
                        "event": "message",
                        "session": "default",
                        "payload": {
                            "id": "msg-1",
                            "from": "group-1@g.us",
                            "body": "hi",
                            "mentionedIds": mentioned,
                        },
                    }
                )
                self.assertEqual(message.mentions, ("bot-1@c.us",))

    def test_reply_shapes(self):
        cases = [
            ({"id": "msg-0", "participant": "bot-1@c.us"}, "msg-0", "bot-1@c.us"),
            ("msg-0", "msg-0", None),
            ({"id": {"_serialized": "msg-0"}}, "msg-0", None),
        ]
        for reply_to, want_id, want_participant in cases:
            with self.subTest(reply_to=reply_to):
                _, message = self.gateway.parse_event(
                    {
                        "event": "message",
                        "session": "default",
                        "payload": {
                            "id": "msg-1",
                            "from": "group-1@g.us",
                            "body": "hi",
                            "replyTo": reply_to,
                        },
                    }
                )
                self.assertEqual(message.reply_to_id, want_id)
                self.assertEqual(message.reply_to_participant, want_participant)

    def test_media_and_from_me_and_ms_timestamp(self):
        _, message = self.gateway.parse_event(
            {
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "msg-2",
                    "from": "group-1@g.us",
                    "body": "",
                    "timestamp": 1700000000000,
                    "fromMe": True,
                    "type": "image",
                    "media": {
                        "url": "http://waha:3000/api/files/default/msg-2.jpg",
                        "mimetype": "image/jpeg",
                        "filename": "photo.jpg",
                    },
                },
            }
        )
        self.assertTrue(message.from_me)
        self.assertEqual(message.timestamp, 1700000000)
        self.assertEqual(message.media["mimetype"], "image/jpeg")
        self.assertEqual(message.message_type, "image")

    def test_session_status(self):
        parsed = self.gateway.parse_event(
            {
                "event": "session.status",
                "session": "default",
                "payload": {"status": "WORKING"},
            }
        )
        self.assertEqual(parsed, ("session", "WORKING"))

    def test_unknown_event_ignored(self):
        self.assertIsNone(
            self.gateway.parse_event({"event": "presence.update", "session": "default", "payload": {}})
        )
        self.assertIsNone(self.gateway.parse_event({"event": "message", "session": "default", "payload": {}}))
        self.assertIsNone(self.gateway.parse_event("not-a-dict"))

    def test_wrong_session_ignored(self):
        message_payload = {
            "event": "message",
            "payload": {
                "id": "msg-1",
                "from": "group-1@g.us",
                "body": "hello",
                "mentionedIds": ["bot-1@c.us"],
            },
        }
        for session in ("other-session", "", None, 123):
            with self.subTest(session=session):
                payload = dict(message_payload, session=session)
                self.assertIsNone(self.gateway.parse_event(payload))
        # Missing session is ignored too (fail closed).
        self.assertIsNone(self.gateway.parse_event(message_payload))
        # Session-status events for another session are ignored.
        self.assertIsNone(
            self.gateway.parse_event(
                {
                    "event": "session.status",
                    "session": "other-session",
                    "payload": {"status": "WORKING"},
                }
            )
        )

    def test_message_any_from_me_parsed(self):
        kind, message = self.gateway.parse_event(
            {
                "event": "message.any",
                "session": "default",
                "payload": {
                    "id": "msg-own-1",
                    "from": "group-1@g.us",
                    "body": "sent from my phone",
                    "timestamp": 1700000000,
                    "fromMe": True,
                    "type": "chat",
                },
            }
        )
        self.assertEqual(kind, "message")
        self.assertTrue(message.from_me)
        self.assertEqual(message.body, "sent from my phone")


class SendTests(unittest.TestCase):
    def test_send_text_payload_and_header(self):
        opener = FakeOpener()
        gateway = make_gateway(opener)
        gateway.send_text("group-1@g.us", "hello there")
        request = opener.requests[0]
        self.assertEqual(request.full_url, BASE + "/api/sendText")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.headers.get("X-api-key"), API_KEY)
        payload = json.loads(request.data.decode())
        self.assertEqual(
            payload,
            {"session": "default", "chatId": "group-1@g.us", "text": "hello there"},
        )

    def test_send_media_kinds(self):
        endpoints = {
            "image": "/api/sendImage",
            "file": "/api/sendFile",
            "voice": "/api/sendVoice",
        }
        for kind, endpoint in endpoints.items():
            with self.subTest(kind=kind):
                opener = FakeOpener()
                gateway = make_gateway(opener)
                gateway.send_media(
                    "group-1@g.us",
                    b"fake-bytes",
                    "application/octet-stream",
                    "thing.bin",
                    kind,
                    caption="a caption",
                )
                request = opener.requests[0]
                self.assertEqual(request.full_url, BASE + endpoint)
                payload = json.loads(request.data.decode())
                self.assertEqual(payload["session"], "default")
                self.assertEqual(payload["chatId"], "group-1@g.us")
                self.assertEqual(payload["caption"], "a caption")
                self.assertEqual(
                    base64.b64decode(payload["file"]["data"]), b"fake-bytes"
                )
                self.assertEqual(payload["file"]["filename"], "thing.bin")

    def test_send_media_unknown_kind_and_oversize(self):
        gateway = make_gateway(max_media_bytes=4)
        with self.assertRaises(GatewayError):
            gateway.send_media("group-1@g.us", b"1234", "x/y", "f", "sticker")
        with self.assertRaises(GatewayError):
            gateway.send_media("group-1@g.us", b"12345", "x/y", "f", "file")

    def test_session_status(self):
        opener = FakeOpener(FakeResponse(b'{"name": "default", "status": "WORKING"}'))
        gateway = make_gateway(opener)
        self.assertEqual(gateway.session_status(), "WORKING")
        self.assertEqual(
            opener.requests[0].full_url, BASE + "/api/sessions/default"
        )

    def test_gateway_http_error_raises(self):
        opener = FakeOpener(FakeResponse(b"nope", status=500))
        gateway = make_gateway(opener)
        with self.assertRaises(GatewayError):
            gateway.send_text("group-1@g.us", "hi")


class FetchMediaTests(unittest.TestCase):
    def test_fetch_ok_relative_and_absolute(self):
        for ref in (
            "/api/files/default/msg-2.jpg",
            "http://waha:3000/api/files/default/msg-2.jpg",
        ):
            with self.subTest(ref=ref):
                opener = FakeOpener(
                    FakeResponse(
                        b"jpeg-bytes", headers={"Content-Type": "image/jpeg"}
                    )
                )
                gateway = make_gateway(opener)
                data, mimetype = gateway.fetch_media(ref)
                self.assertEqual(data, b"jpeg-bytes")
                self.assertEqual(mimetype, "image/jpeg")
                self.assertEqual(
                    opener.requests[0].headers.get("X-api-key"), API_KEY
                )

    def test_ssrf_rejections(self):
        gateway = make_gateway()
        bad_refs = [
            "http://169.254.169.254/latest/meta-data/",
            "http://waha:3000/api/sessions/default",
            "https://waha:3000/api/files/default/x.jpg",  # wrong scheme/origin
            "http://waha:9999/api/files/default/x.jpg",  # wrong port
            "http://user:pass@waha:3000/api/files/default/x.jpg",
            "/api/files/../sessions/default",
            "/etc/passwd",
            "api/files/default/x.jpg",
            "",
        ]
        for ref in bad_refs:
            with self.subTest(ref=ref):
                with self.assertRaises(GatewayError):
                    gateway.fetch_media(ref)

    def test_redirect_not_followed(self):
        opener = FakeOpener(FakeResponse(b"", status=302))
        gateway = make_gateway(opener)
        with self.assertRaises(GatewayError):
            gateway.fetch_media("/api/files/default/msg-2.jpg")

    def test_oversize_rejected(self):
        opener = FakeOpener(FakeResponse(b"123456"))
        gateway = make_gateway(opener, max_media_bytes=4)
        with self.assertRaises(GatewayError):
            gateway.fetch_media("/api/files/default/msg-2.jpg")


if __name__ == "__main__":
    unittest.main()
