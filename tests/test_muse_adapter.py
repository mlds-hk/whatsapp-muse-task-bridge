"""Unit tests for the Muse adapter (checker + voice).

Fake fetcher / clock only: no network, no real WhatsApp, fake data only.
Run from the repo root:  python3 -m unittest tests.test_muse_adapter -v
"""

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_DIR = ROOT / "adapters" / "muse"


def _load(name):
    spec = importlib.util.spec_from_file_location(
        name, ADAPTER_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checker_mod = _load("checker")
voice_mod = _load("voice")


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, secs):
        self.now += secs


class FakeFetcher:
    """Records calls; serves a scriptable pending list."""

    def __init__(self, tasks=None):
        self.tasks = list(tasks or [])
        self.calls = []
        self.fail_next = 0

    def __call__(self, method, path, token, payload=None):
        self.calls.append((method, path, token, payload))
        if self.fail_next > 0:
            self.fail_next -= 1
            raise ConnectionError("fake network failure")
        if method == "GET" and path == "/api/pending":
            return {"tasks": list(self.tasks)}
        return {"ok": True}

    def paths(self):
        return [(m, p) for m, p, _t, _pl in self.calls]


def make_checker(fetcher, clock, wakes, **overrides):
    cfg = checker_mod.CheckerConfig(
        bridge_url="https://bridge.example.com",
        read_token="fake-read", write_token="fake-write",
        **overrides)
    return checker_mod.Checker(
        cfg, fetcher, clock=clock, wake_handler=wakes.append,
        sleeper=lambda _s: None)


def task(tid):
    return {"id": tid, "chat_id": "fake-chat", "text": f"task {tid}"}


class CheckerDedupTests(unittest.TestCase):
    def test_wakes_once_then_dedupes(self):
        clock, wakes = FakeClock(), []
        fetcher = FakeFetcher([task("t1")])
        checker = make_checker(fetcher, clock, wakes)

        events = checker.poll_once()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["task_ids"], ["t1"])
        self.assertEqual(len(wakes), 1)

        clock.advance(30)
        self.assertEqual(checker.poll_once(), [])
        self.assertEqual(len(wakes), 1)  # no duplicate wake

    def test_state_file_persists_dedup_across_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = str(Path(tmp) / "state.json")
            clock, wakes = FakeClock(), []
            fetcher = FakeFetcher([task("t1")])
            make_checker(fetcher, clock, wakes,
                         state_file=state).poll_once()
            self.assertEqual(len(wakes), 1)
            saved = json.loads(Path(state).read_text())
            self.assertIn("t1", saved)

            # New checker instance (simulated restart) must not re-wake.
            clock.advance(30)
            wakes2 = []
            events = make_checker(
                fetcher, clock, wakes2, state_file=state).poll_once()
            self.assertEqual(events, [])
            self.assertEqual(wakes2, [])

    def test_task_leaving_queue_clears_state(self):
        clock, wakes = FakeClock(), []
        fetcher = FakeFetcher([task("t1")])
        checker = make_checker(fetcher, clock, wakes)
        checker.poll_once()
        fetcher.tasks = []          # claimed/completed elsewhere
        clock.advance(30)
        checker.poll_once()
        fetcher.tasks = [task("t1")]  # id recycled later
        clock.advance(30)
        self.assertEqual(len(checker.poll_once()), 1)

    def test_no_claim_by_default_and_heartbeat_sent(self):
        clock, wakes = FakeClock(), []
        fetcher = FakeFetcher([task("t1")])
        make_checker(fetcher, clock, wakes).poll_once()
        self.assertIn(("POST", "/api/heartbeat"), fetcher.paths())
        self.assertNotIn(("POST", "/api/pending/claim"), fetcher.paths())
        # read token used for pending, write token for heartbeat
        tokens = {(m, p): t for m, p, t, _ in fetcher.calls}
        self.assertEqual(tokens[("GET", "/api/pending")], "fake-read")
        self.assertEqual(tokens[("POST", "/api/heartbeat")], "fake-write")

    def test_claim_option_claims_woken_tasks(self):
        clock, wakes = FakeClock(), []
        fetcher = FakeFetcher([task("t1"), task("t2")])
        make_checker(fetcher, clock, wakes, claim=True).poll_once()
        claims = [pl for m, p, _t, pl in fetcher.calls
                  if (m, p) == ("POST", "/api/pending/claim")]
        self.assertEqual([c["worker"] for c in claims],
                         ["muse-checker", "muse-checker"])


class CheckerQueueUpTests(unittest.TestCase):
    def test_queue_up_merges_tasks_into_one_wake(self):
        clock, wakes = FakeClock(), []
        fetcher = FakeFetcher([task("t1")])
        checker = make_checker(fetcher, clock, wakes, queue_up_secs=60)

        self.assertEqual(checker.poll_once(), [])   # window opens
        clock.advance(30)
        fetcher.tasks.append(task("t2"))            # arrives in window
        self.assertEqual(checker.poll_once(), [])   # still merging
        clock.advance(31)                           # window elapsed
        events = checker.poll_once()
        self.assertEqual(len(events), 1)            # one merged wake
        self.assertEqual(events[0]["task_ids"], ["t1", "t2"])
        self.assertEqual(len(wakes), 1)

    def test_queue_up_zero_wakes_immediately(self):
        clock, wakes = FakeClock(), []
        fetcher = FakeFetcher([task("t1")])
        checker = make_checker(fetcher, clock, wakes, queue_up_secs=0)
        self.assertEqual(len(checker.poll_once()), 1)


class CheckerRewakeTests(unittest.TestCase):
    def test_rewake_after_timeout_if_still_unclaimed(self):
        clock, wakes = FakeClock(), []
        fetcher = FakeFetcher([task("t1")])
        checker = make_checker(fetcher, clock, wakes,
                               rewake_after_secs=600)
        checker.poll_once()
        clock.advance(599)
        self.assertEqual(checker.poll_once(), [])
        clock.advance(1)
        events = checker.poll_once()
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["rewake"])
        self.assertEqual(len(wakes), 2)


class CheckerBackoffTests(unittest.TestCase):
    def test_next_backoff_doubles_and_caps(self):
        self.assertEqual(checker_mod.next_backoff(0, 30, 300), 30)
        self.assertEqual(checker_mod.next_backoff(30, 30, 300), 60)
        self.assertEqual(checker_mod.next_backoff(240, 30, 300), 300)
        self.assertEqual(checker_mod.next_backoff(300, 30, 300), 300)

    def test_run_backs_off_on_errors_then_recovers(self):
        clock, wakes, sleeps = FakeClock(), [], []
        fetcher = FakeFetcher([task("t1")])
        fetcher.fail_next = 2
        cfg = checker_mod.CheckerConfig(
            bridge_url="https://bridge.example.com",
            read_token="fake-read", write_token=None, heartbeat=False)
        checker = checker_mod.Checker(
            cfg, fetcher, clock=clock, wake_handler=wakes.append,
            sleeper=sleeps.append)
        checker.run(max_iterations=3)
        self.assertEqual(sleeps, [30, 60])  # backoff, then success
        self.assertEqual(len(wakes), 1)

    def test_config_defaults_are_30_0_300(self):
        cfg = checker_mod.CheckerConfig.from_env({})
        self.assertEqual(cfg.check_interval_secs, 30)
        self.assertEqual(cfg.queue_up_secs, 0)
        self.assertEqual(cfg.platform_cron_interval_secs, 300)

    def test_extract_tasks_tolerates_shapes(self):
        self.assertEqual(
            len(checker_mod.extract_tasks([task("a")])), 1)
        self.assertEqual(
            len(checker_mod.extract_tasks({"pending": [task("a")]})), 1)
        self.assertEqual(checker_mod.extract_tasks({"nope": 1}), [])
        self.assertEqual(checker_mod.extract_tasks(None), [])


class VoiceCommandTests(unittest.TestCase):
    def test_ffmpeg_command_is_mono_48k_opus_oga_stripped(self):
        cmd = voice_mod.build_ffmpeg_command("in.wav", "out.oga")
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertIn("libopus", cmd)
        self.assertEqual(cmd[cmd.index("-ac") + 1], "1")
        self.assertEqual(cmd[cmd.index("-ar") + 1], "48000")
        self.assertEqual(cmd[cmd.index("-map_metadata") + 1], "-1")
        self.assertEqual(cmd[-1], "out.oga")

    def test_ffmpeg_command_rejects_non_oga_output(self):
        with self.assertRaises(ValueError):
            voice_mod.build_ffmpeg_command("in.wav", "out.mp3")


class VoicePayloadTests(unittest.TestCase):
    def test_media_payload_fields(self):
        payload = voice_mod.build_media_payload(
            "fake-chat", "reply.oga", caption="hi")
        self.assertEqual(payload["chat_id"], "fake-chat")
        self.assertEqual(payload["kind"], "voice")
        self.assertEqual(payload["filename"], "reply.oga")
        self.assertEqual(payload["mimetype"], "audio/ogg; codecs=opus")
        self.assertTrue(payload["approved"])
        self.assertEqual(payload["caption"], "hi")

    def test_media_payload_requires_chat_and_oga(self):
        with self.assertRaises(ValueError):
            voice_mod.build_media_payload("", "reply.oga")
        with self.assertRaises(ValueError):
            voice_mod.build_media_payload("fake-chat", "reply.mp3")

    def test_payload_carries_base64_data(self):
        import base64 as b64
        payload = voice_mod.build_media_payload(
            "fake-chat", "reply.oga", file_bytes=b"FAKE-OGG-BYTES")
        self.assertEqual(b64.b64decode(payload["data_base64"]),
                         b"FAKE-OGG-BYTES")

class VoiceDryRunTests(unittest.TestCase):
    def test_dry_run_converts_and_sends_nothing(self):
        calls = []

        def runner(argv):
            calls.append(("run", argv))

        def sender(*args):
            calls.append(("send", args))
            return {"ok": True}

        outcome = voice_mod.convert_and_send(
            "in.wav", "fake-chat", "https://bridge.example.com",
            "fake-admin", output_path="out.oga", dry_run=True,
            runner=runner, sender=sender)
        self.assertEqual(calls, [])  # nothing executed, nothing sent
        self.assertTrue(outcome["dry_run"])
        self.assertEqual(
            outcome["url"], "https://bridge.example.com/api/reply/media")
        self.assertIn("libopus", outcome["command"])
        self.assertIn("libopus", outcome["command_shell"])
        self.assertEqual(outcome["payload"]["kind"], "voice")

    def test_real_send_uses_admin_token_and_media_endpoint(self):
        sent = {}

        def runner(argv):
            Path(argv[-1]).write_bytes(b"FAKE-OGG-BYTES")

        def sender(url, token, payload):
            sent.update(url=url, token=token, payload=payload)
            return {"ok": True, "id": "fake-msg"}

        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "reply.oga")
            outcome = voice_mod.convert_and_send(
                "in.wav", "fake-chat", "https://bridge.example.com/",
                "fake-admin", output_path=out,
                runner=runner, sender=sender)
        self.assertFalse(outcome["dry_run"])
        self.assertEqual(
            sent["url"], "https://bridge.example.com/api/reply/media")
        self.assertEqual(sent["token"], "fake-admin")
        import base64 as b64
        self.assertEqual(b64.b64decode(sent["payload"]["data_base64"]),
                         b"FAKE-OGG-BYTES")
        self.assertEqual(sent["payload"]["chat_id"], "fake-chat")
        self.assertEqual(sent["payload"]["kind"], "voice")


SECRET_TEXT = "SECRET-MESSAGE-TEXT"


def secret_task(tid="t1"):
    return {"id": tid, "chat_id": "123456789@g.us", "text": SECRET_TEXT,
            "context": [{"text": SECRET_TEXT}]}


class CheckerWakeFailureTests(unittest.TestCase):
    def test_handler_failure_retries_next_poll_not_rewake(self):
        clock = FakeClock()
        fetcher = FakeFetcher([secret_task()])
        attempts = []

        def flaky(event):
            attempts.append(event)
            if len(attempts) == 1:
                raise RuntimeError(f"boom {SECRET_TEXT}")

        with tempfile.TemporaryDirectory() as tmp:
            state = str(Path(tmp) / "state.json")
            cfg = checker_mod.CheckerConfig(
                bridge_url="https://bridge.example.com",
                read_token="fake-read", write_token="fake-write",
                state_file=state, rewake_after_secs=600)
            checker = checker_mod.Checker(
                cfg, fetcher, clock=clock, wake_handler=flaky,
                sleeper=lambda _s: None)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(checker.poll_once(), [])
            # Logged to stderr, without any message content.
            self.assertIn("wake failed", err.getvalue())
            self.assertNotIn(SECRET_TEXT, err.getvalue())
            self.assertTrue(checker.last_wake_failed)
            # last_wake was NOT recorded, in memory or on disk.
            self.assertIsNone(checker._state["t1"]["last_wake"])
            saved = json.loads(Path(state).read_text())
            self.assertIsNone(saved["t1"]["last_wake"])

            clock.advance(30)  # next poll, far before 600s re-wake
            events = checker.poll_once()
            self.assertEqual(len(events), 1)
            self.assertEqual(len(attempts), 2)
            self.assertFalse(checker.last_wake_failed)
            saved = json.loads(Path(state).read_text())
            self.assertIsNotNone(saved["t1"]["last_wake"])

    def test_wake_command_nonzero_exit_is_failure_and_retries(self):
        clock, wakes = FakeClock(), []
        fetcher = FakeFetcher([secret_task()])
        cfg = checker_mod.CheckerConfig(
            bridge_url="https://bridge.example.com",
            read_token="fake-read", write_token="fake-write",
            wake_command="exit 3")
        checker = checker_mod.Checker(
            cfg, fetcher, clock=clock, sleeper=lambda _s: None)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(checker.poll_once(), [])
        self.assertIn("wake failed", err.getvalue())
        self.assertIn("code 3", err.getvalue())
        self.assertNotIn(SECRET_TEXT, err.getvalue())
        self.assertIsNone(checker._state["t1"]["last_wake"])

        cfg.wake_command = "true"  # command fixed; next poll retries
        clock.advance(30)
        self.assertEqual(len(checker.poll_once()), 1)
        self.assertIsNotNone(checker._state["t1"]["last_wake"])

    def test_failed_wake_does_not_claim(self):
        clock = FakeClock()
        fetcher = FakeFetcher([task("t1")])
        attempts = []

        def flaky(event):
            attempts.append(event)
            if len(attempts) == 1:
                raise RuntimeError("boom")

        cfg = checker_mod.CheckerConfig(
            bridge_url="https://bridge.example.com",
            read_token="fake-read", write_token="fake-write", claim=True)
        checker = checker_mod.Checker(
            cfg, fetcher, clock=clock, wake_handler=flaky,
            sleeper=lambda _s: None)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(checker.poll_once(), [])
        self.assertNotIn(("POST", "/api/pending/claim"), fetcher.paths())
        clock.advance(30)
        self.assertEqual(len(checker.poll_once()), 1)
        self.assertIn(("POST", "/api/pending/claim"), fetcher.paths())


class CheckerStdoutTests(unittest.TestCase):
    def test_default_wake_prints_ids_and_metadata_only(self):
        clock = FakeClock()
        fetcher = FakeFetcher([secret_task()])
        cfg = checker_mod.CheckerConfig(
            bridge_url="https://bridge.example.com",
            read_token="fake-read", write_token="fake-write")
        checker = checker_mod.Checker(
            cfg, fetcher, clock=clock, sleeper=lambda _s: None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            events = checker.poll_once()
        printed = out.getvalue()
        self.assertIn('"t1"', printed)
        self.assertNotIn(SECRET_TEXT, printed)
        self.assertNotIn("123456789@g.us", printed)
        self.assertNotIn("tasks", events[0])
        self.assertEqual(events[0]["task_ids"], ["t1"])
        self.assertEqual(events[0]["task_count"], 1)


class CheckerConfigValidationTests(unittest.TestCase):
    def test_invalid_numeric_settings_rejected(self):
        bad = [
            {"check_interval_secs": 0}, {"check_interval_secs": -30},
            {"queue_up_secs": -1},
            {"platform_cron_interval_secs": 0},
            {"platform_cron_interval_secs": -300},
            {"rewake_after_secs": 0}, {"rewake_after_secs": -600},
            {"max_backoff_secs": 0},
            {"check_interval_secs": float("nan")},
            {"queue_up_secs": float("inf")},
        ]
        for overrides in bad:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    checker_mod.CheckerConfig(**overrides)

    def test_queue_up_zero_is_legal(self):
        cfg = checker_mod.CheckerConfig(queue_up_secs=0)
        self.assertEqual(cfg.queue_up_secs, 0)
        cfg = checker_mod.CheckerConfig.from_env({"QUEUE_UP_SECS": "0"})
        self.assertEqual(cfg.queue_up_secs, 0)

    def test_env_validation_names_the_setting(self):
        with self.assertRaisesRegex(ValueError, "CHECK_INTERVAL_SECS"):
            checker_mod.CheckerConfig.from_env(
                {"CHECK_INTERVAL_SECS": "-5"})
        with self.assertRaisesRegex(
                ValueError, "PLATFORM_CRON_INTERVAL_SECS"):
            checker_mod.CheckerConfig.from_env(
                {"PLATFORM_CRON_INTERVAL_SECS": "0"})
        with self.assertRaisesRegex(ValueError, "QUEUE_UP_SECS"):
            checker_mod.CheckerConfig.from_env({"QUEUE_UP_SECS": "abc"})

    def test_cli_overrides_validated_and_main_exits_2(self):
        with self.assertRaisesRegex(ValueError, "CHECK_INTERVAL_SECS"):
            checker_mod.config_from_args(
                ["--check-interval-secs", "-5"], env={})
        cfg, _once = checker_mod.config_from_args(
            ["--queue-up-secs", "0"], env={})
        self.assertEqual(cfg.queue_up_secs, 0)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = checker_mod.main(
                ["--bridge-url", "https://bridge.example.com",
                 "--check-interval-secs", "0"])
        self.assertEqual(rc, 2)
        self.assertIn("invalid configuration", err.getvalue())


class BridgeUrlWarningTests(unittest.TestCase):
    def check(self, warn, url):
        err = io.StringIO()
        warned = warn(url, stream=err)
        return warned, err.getvalue()

    def test_checker_http_non_loopback_warns(self):
        for url in ("http://bridge.example.com",
                    "http://192.168.1.10:8787",
                    "http://100.64.0.1:8787"):
            with self.subTest(url=url):
                warned, text = self.check(
                    checker_mod.warn_if_insecure_bridge_url, url)
                self.assertTrue(warned)
                self.assertIn("cleartext", text)

    def test_checker_loopback_and_https_do_not_warn(self):
        for url in ("http://127.0.0.1:8787", "http://localhost:8787",
                    "http://[::1]:8787", "https://bridge.example.com"):
            with self.subTest(url=url):
                warned, text = self.check(
                    checker_mod.warn_if_insecure_bridge_url, url)
                self.assertFalse(warned)
                self.assertEqual(text, "")

    def test_voice_http_non_loopback_warns_loopback_silent(self):
        warned, text = self.check(
            voice_mod.warn_if_insecure_bridge_url,
            "http://bridge.example.com")
        self.assertTrue(warned)
        self.assertIn("cleartext", text)
        warned, text = self.check(
            voice_mod.warn_if_insecure_bridge_url,
            "http://127.0.0.1:8787")
        self.assertFalse(warned)
        self.assertEqual(text, "")


class VoiceStdoutTests(unittest.TestCase):
    def run_main(self, argv, env):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = voice_mod.main(argv, env=env)
        return rc, out.getvalue(), err.getvalue()

    def test_dry_run_stdout_is_summary_only(self):
        rc, out, err = self.run_main(
            ["--input", "in.wav", "--output", "out.oga", "--dry-run"],
            {"CHAT_ID": "123456789@g.us",
             "BRIDGE_URL": "https://bridge.example.com"})
        self.assertEqual(rc, 0)
        self.assertNotIn("data_base64", out)
        self.assertNotIn("123456789@g.us", out)
        summary = json.loads(out)
        self.assertTrue(summary["ok"])
        self.assertTrue(summary["dry_run"])
        self.assertEqual(summary["chat_id"], "12***us")
        self.assertEqual(summary["kind"], "voice")
        self.assertEqual(err, "")

    def test_send_stdout_hides_payload_caption_and_chat(self):
        outcome = {
            "dry_run": False, "command": ["ffmpeg"],
            "url": "https://bridge.example.com/api/reply/media",
            "bytes": 1234, "result": {"ok": True},
            "payload": {"chat_id": "123456789@g.us", "kind": "voice",
                        "filename": "reply.oga",
                        "caption": SECRET_TEXT,
                        "data_base64": "U0VDUkVULUJBU0U2NA=="},
        }
        with mock.patch.object(voice_mod, "convert_and_send",
                               return_value=outcome):
            rc, out, _err = self.run_main(
                ["--input", "in.wav"],
                {"CHAT_ID": "123456789@g.us",
                 "BRIDGE_URL": "https://bridge.example.com",
                 "BRIDGE_ADMIN_TOKEN": "fake-admin"})
        self.assertEqual(rc, 0)
        self.assertNotIn("data_base64", out)
        self.assertNotIn("U0VDUkVULUJBU0U2NA==", out)
        self.assertNotIn(SECRET_TEXT, out)
        self.assertNotIn("123456789@g.us", out)
        summary = json.loads(out)
        self.assertEqual(summary["bytes"], 1234)
        self.assertEqual(summary["chat_id"], "12***us")
        self.assertTrue(summary["result_ok"])

    def test_failure_stdout_is_summary_only(self):
        with mock.patch.object(
                voice_mod, "convert_and_send",
                side_effect=RuntimeError(f"send failed {SECRET_TEXT}")):
            rc, out, err = self.run_main(
                ["--input", "in.wav"],
                {"CHAT_ID": "123456789@g.us",
                 "BRIDGE_URL": "https://bridge.example.com",
                 "BRIDGE_ADMIN_TOKEN": "fake-admin"})
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertNotIn(SECRET_TEXT, err)
        self.assertNotIn("123456789@g.us", err)
        summary = json.loads(err)
        self.assertFalse(summary["ok"])
        self.assertEqual(summary["error"], "RuntimeError")
        self.assertEqual(summary["chat_id"], "12***us")

    def test_http_warning_in_main_loopback_silent(self):
        _rc, _out, err = self.run_main(
            ["--input", "in.wav", "--output", "out.oga", "--dry-run"],
            {"CHAT_ID": "123456789@g.us",
             "BRIDGE_URL": "http://bridge.example.com"})
        self.assertIn("cleartext", err)
        _rc, _out, err = self.run_main(
            ["--input", "in.wav", "--output", "out.oga", "--dry-run"],
            {"CHAT_ID": "123456789@g.us",
             "BRIDGE_URL": "http://127.0.0.1:8787"})
        self.assertEqual(err, "")

    def test_mask_chat_id(self):
        self.assertEqual(voice_mod.mask_chat_id("123456789@g.us"),
                         "12***us")
        self.assertEqual(voice_mod.mask_chat_id("ab"), "***")
        self.assertEqual(voice_mod.mask_chat_id(""), "***")


if __name__ == "__main__":
    unittest.main()
