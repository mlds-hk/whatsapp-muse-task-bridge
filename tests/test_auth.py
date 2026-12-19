"""Auth scopes, IP allowlist and fail-closed configuration.

All values are fake; IPs use the 192.0.2.0/24 documentation range.
"""

import unittest

from whatsapp_muse_task_bridge.auth import (
    Scope,
    authenticate,
    bearer_token,
    ip_allowed,
    require_scope,
    token_scope,
)
from whatsapp_muse_task_bridge.config import Config

READ = "read-token-0123456789abcdef"
WRITE = "write-token-0123456789abcde"
ADMIN = "admin-token-0123456789abcde"


def make_config(**overrides):
    values = dict(
        read_token=READ,
        write_token=WRITE,
        admin_token=ADMIN,
        webhook_hmac_secret="hmac-secret-0123456789abcdef",
        waha_api_key="waha-key-0123456789abcdef00",  # gitleaks:allow (fake test fixture)
        allowed_chat_ids=("group-1@g.us",),
        bot_identifiers=("bot-1@c.us",),
    )
    values.update(overrides)
    return Config(**values)


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.config = make_config()

    def test_token_scopes(self):
        self.assertEqual(token_scope(READ, self.config), Scope.READ)
        self.assertEqual(token_scope(WRITE, self.config), Scope.WRITE)
        self.assertEqual(token_scope(ADMIN, self.config), Scope.ADMIN)
        self.assertIsNone(token_scope("wrong-token-0123456789", self.config))
        self.assertIsNone(token_scope("", self.config))

    def test_hierarchy(self):
        self.assertTrue(require_scope(Scope.ADMIN, Scope.READ))
        self.assertTrue(require_scope(Scope.WRITE, Scope.READ))
        self.assertTrue(require_scope(Scope.READ, Scope.READ))
        self.assertFalse(require_scope(Scope.READ, Scope.WRITE))
        self.assertFalse(require_scope(Scope.WRITE, Scope.ADMIN))
        self.assertFalse(require_scope(None, Scope.READ))

    def test_bearer_parsing(self):
        self.assertEqual(
            bearer_token({"Authorization": f"Bearer {READ}"}), READ
        )
        self.assertEqual(
            bearer_token({"authorization": f"bearer {READ}"}), READ
        )
        self.assertEqual(bearer_token({"Authorization": READ}), "")
        self.assertEqual(bearer_token({}), "")

    def test_authenticate(self):
        headers = {"Authorization": f"Bearer {WRITE}"}
        self.assertEqual(
            authenticate(headers, self.config, "192.0.2.10"), Scope.WRITE
        )
        self.assertIsNone(authenticate({}, self.config, "192.0.2.10"))


class IpAllowlistTests(unittest.TestCase):
    def test_empty_allowlist_allows_all(self):
        self.assertTrue(ip_allowed("192.0.2.10", ()))

    def test_cidr_match_and_miss(self):
        allowlist = ("192.0.2.0/24",)
        self.assertTrue(ip_allowed("192.0.2.10", allowlist))
        self.assertFalse(ip_allowed("198.51.100.10", allowlist))

    def test_bare_ip_and_ipv6(self):
        self.assertTrue(ip_allowed("192.0.2.10", ("192.0.2.10",)))
        self.assertTrue(ip_allowed("2001:db8::1", ("2001:db8::/32",)))
        self.assertFalse(ip_allowed("192.0.2.10", ("2001:db8::/32",)))

    def test_garbage_ip_rejected(self):
        self.assertFalse(ip_allowed("not-an-ip", ("192.0.2.0/24",)))

    def test_authenticate_enforces_ip_layer(self):
        config = make_config(ip_allowlist=("192.0.2.0/24",))
        headers = {"Authorization": f"Bearer {ADMIN}"}
        self.assertEqual(authenticate(headers, config, "192.0.2.5"), Scope.ADMIN)
        self.assertIsNone(authenticate(headers, config, "198.51.100.5"))


class ConfigValidationTests(unittest.TestCase):
    def test_valid_config_passes(self):
        make_config().validate()  # no raise

    def test_missing_tokens_fail(self):
        for field in ("read_token", "write_token", "admin_token",
                      "webhook_hmac_secret", "waha_api_key"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    make_config(**{field: ""}).validate()

    def test_short_token_fails(self):
        with self.assertRaises(ValueError):
            make_config(read_token="short").validate()

    def test_duplicate_tokens_fail(self):
        with self.assertRaises(ValueError):
            make_config(write_token=READ).validate()

    def test_placeholder_secret_fails(self):
        with self.assertRaises(ValueError):
            make_config(admin_token="replace-me-admin-token-0000").validate()

    def test_empty_allowlist_fails_without_discovery(self):
        with self.assertRaises(ValueError):
            make_config(allowed_chat_ids=()).validate()
        make_config(allowed_chat_ids=(), discovery_enabled=True).validate()

    def test_empty_bot_identifiers_fail(self):
        with self.assertRaises(ValueError):
            make_config(bot_identifiers=()).validate()

    def test_public_bind_requires_opt_in(self):
        with self.assertRaises(ValueError):
            make_config(bind_host="0.0.0.0").validate()
        make_config(bind_host="0.0.0.0", allow_public_bind=True).validate()
        make_config(bind_host="127.0.0.1").validate()

    def test_non_loopback_bind_requires_opt_in(self):
        # LAN, wildcard, public and hostname binds all need opt-in.
        for host in (
            "192.168.1.10",
            "10.0.0.5",
            "172.16.0.5",
            "0.0.0.0",
            "::",
            "[::]",
            "*",
            "192.0.2.10",
            "2001:db8::1",
            "bridge.example.invalid",
            "waha",
        ):
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    make_config(bind_host=host).validate()
                make_config(
                    bind_host=host, allow_public_bind=True
                ).validate()

    def test_loopback_bind_needs_no_opt_in(self):
        for host in (
            "127.0.0.1",
            "127.5.0.9",  # whole 127.0.0.0/8 is loopback
            "::1",
            "[::1]",
            "::ffff:127.0.0.1",
            "localhost",
            "LOCALHOST",
        ):
            with self.subTest(host=host):
                make_config(bind_host=host).validate()

    def test_bad_cidr_fails(self):
        with self.assertRaises(ValueError):
            make_config(ip_allowlist=("999.0.2.0/24",)).validate()

    def test_bounds_fail(self):
        for overrides in (
            {"bind_port": 0},
            {"bind_port": 70000},
            {"retention_days": 0},
            {"retention_days": 100000},
            {"media_max_bytes": 10},
            {"rate_limit_per_hour": 0},
            {"claim_timeout_seconds": 5},
            {"gateway_timeout_seconds": 10000},
            {"max_request_bytes": 10},
            {"media_max_bytes": 32 * 1024 * 1024},  # base64 exceeds body cap
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    make_config(**overrides).validate()

    def test_waha_url_validation(self):
        with self.assertRaises(ValueError):
            make_config(waha_base_url="ftp://waha:3000").validate()
        with self.assertRaises(ValueError):
            make_config(waha_base_url="http://user:pass@waha:3000").validate()

    def test_from_env_round_trip(self):
        env = {
            "READ_TOKEN": READ,
            "WRITE_TOKEN": WRITE,
            "ADMIN_TOKEN": ADMIN,
            "WEBHOOK_HMAC_SECRET": "hmac-secret-0123456789abcdef",
            "WAHA_API_KEY": "waha-key-0123456789abcdef00",  # gitleaks:allow (fake test fixture)
            "ALLOWED_CHAT_IDS": "group-1@g.us, group-2@g.us",
            "BOT_IDENTIFIERS": "bot-1@c.us",
            "IP_ALLOWLIST": "192.0.2.0/24",
            "ACK_ENABLED": "true",
            "RETENTION_DAYS": "30",
        }
        config = Config.from_env(env)
        self.assertEqual(config.bind_host, "127.0.0.1")
        self.assertEqual(config.bind_port, 8787)
        self.assertEqual(
            config.allowed_chat_ids, ("group-1@g.us", "group-2@g.us")
        )
        self.assertTrue(config.ack_enabled)
        self.assertEqual(config.retention_days, 30)

    def test_from_env_missing_secret_fails_closed(self):
        with self.assertRaises(ValueError):
            Config.from_env({})

    def test_from_env_bad_integer_fails(self):
        env = {
            "READ_TOKEN": READ,
            "WRITE_TOKEN": WRITE,
            "ADMIN_TOKEN": ADMIN,
            "WEBHOOK_HMAC_SECRET": "hmac-secret-0123456789abcdef",
            "WAHA_API_KEY": "waha-key-0123456789abcdef00",  # gitleaks:allow (fake test fixture)
            "ALLOWED_CHAT_IDS": "group-1@g.us",
            "BOT_IDENTIFIERS": "bot-1@c.us",
            "RETENTION_DAYS": "soon",
        }
        with self.assertRaises(ValueError):
            Config.from_env(env)

    def _valid_env(self, **extra):
        env = {
            "READ_TOKEN": READ,
            "WRITE_TOKEN": WRITE,
            "ADMIN_TOKEN": ADMIN,
            "WEBHOOK_HMAC_SECRET": "hmac-secret-0123456789abcdef",
            "WAHA_API_KEY": "waha-key-0123456789abcdef00",  # gitleaks:allow (fake test fixture)
            "ALLOWED_CHAT_IDS": "group-1@g.us",
            "BOT_IDENTIFIERS": "bot-1@c.us",
        }
        env.update(extra)
        return env

    def test_context_limit_default_and_configured(self):
        self.assertEqual(Config.from_env(self._valid_env()).context_limit, 20)
        config = Config.from_env(self._valid_env(CONTEXT_LIMIT="50"))
        self.assertEqual(config.context_limit, 50)
        config = Config.from_env(self._valid_env(CONTEXT_LIMIT="200"))
        self.assertEqual(config.context_limit, 200)

    def test_context_limit_out_of_range_fails_closed(self):
        for raw in ("0", "201", "-5"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError) as ctx:
                    Config.from_env(self._valid_env(CONTEXT_LIMIT=raw))
                self.assertIn("CONTEXT_LIMIT", str(ctx.exception))

    def test_context_limit_non_integer_fails_closed(self):
        with self.assertRaises(ValueError) as ctx:
            Config.from_env(self._valid_env(CONTEXT_LIMIT="many"))
        self.assertIn("CONTEXT_LIMIT", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
