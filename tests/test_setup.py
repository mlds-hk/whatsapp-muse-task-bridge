"""Tests for scripts/setup.py (the .env generator)."""

from __future__ import annotations

import importlib.util
import io
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "bridge_setup", REPO_ROOT / "scripts" / "setup.py"
)
setup = importlib.util.module_from_spec(_spec)
sys.modules["bridge_setup"] = setup
_spec.loader.exec_module(setup)


def parse_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key] = value
    return values


class SetupScriptTests(unittest.TestCase):
    def run_setup(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = setup.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_generates_env_with_distinct_long_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            code, out, _ = self.run_setup(["--env-path", str(env_path)])
            self.assertEqual(code, 0)
            values = parse_env(env_path)
            secrets_found = [values[key] for key in setup.SECRET_KEYS]
            self.assertEqual(len(set(secrets_found)), len(secrets_found))
            for value in secrets_found:
                self.assertGreaterEqual(len(value), 32)
                self.assertNotIn("replace", value)
            self.assertTrue(values["WAHA_DASHBOARD_USERNAME"])
            # Discovery-first defaults.
            self.assertEqual(values["ALLOWED_CHAT_IDS"], "")
            self.assertEqual(values["DISCOVERY_ENABLED"], "true")
            self.assertEqual(
                values["BOT_IDENTIFIERS"], setup.PLACEHOLDER_BOT_ID
            )
            self.assertEqual(values["SELF_UPDATE_ENABLED"], "false")
            # Output must never contain a secret value.
            for value in secrets_found:
                self.assertNotIn(value, out)

    def test_env_file_mode_600(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            code, _, _ = self.run_setup(["--env-path", str(env_path)])
            self.assertEqual(code, 0)
            mode = stat.S_IMODE(env_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_refuses_to_overwrite_without_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text("READ_TOKEN=keep-me\n", encoding="utf-8")
            code, _, err = self.run_setup(["--env-path", str(env_path)])
            self.assertEqual(code, 1)
            self.assertIn("Refusing to overwrite", err)
            self.assertEqual(
                env_path.read_text(encoding="utf-8"), "READ_TOKEN=keep-me\n"
            )

    def test_force_backs_up_existing_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text("READ_TOKEN=old-value\n", encoding="utf-8")
            code, out, _ = self.run_setup(
                ["--env-path", str(env_path), "--force"]
            )
            self.assertEqual(code, 0)
            backups = list(Path(tmp).glob(".env.bak-*"))
            self.assertEqual(len(backups), 1)
            self.assertIn(
                "old-value", backups[0].read_text(encoding="utf-8")
            )
            self.assertEqual(
                stat.S_IMODE(backups[0].stat().st_mode), 0o600
            )
            self.assertNotEqual(
                parse_env(env_path)["READ_TOKEN"], "old-value"
            )
            self.assertNotIn("old-value", out)

    def test_allowed_chat_ids_turn_discovery_off_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            code, _, _ = self.run_setup(
                [
                    "--env-path", str(env_path),
                    "--allowed-chat-ids", "1234567890@g.us",
                    "--bot-identifiers", "85200000000@c.us",
                ]
            )
            self.assertEqual(code, 0)
            values = parse_env(env_path)
            self.assertEqual(values["ALLOWED_CHAT_IDS"], "1234567890@g.us")
            self.assertEqual(values["DISCOVERY_ENABLED"], "false")
            self.assertEqual(values["BOT_IDENTIFIERS"], "85200000000@c.us")

    def test_explicit_discovery_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            code, _, _ = self.run_setup(
                [
                    "--env-path", str(env_path),
                    "--allowed-chat-ids", "1234567890@g.us",
                    "--discovery",
                ]
            )
            self.assertEqual(code, 0)
            self.assertEqual(
                parse_env(env_path)["DISCOVERY_ENABLED"], "true"
            )


if __name__ == "__main__":
    unittest.main()
