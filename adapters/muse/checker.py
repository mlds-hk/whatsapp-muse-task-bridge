#!/usr/bin/env python3
"""Muse adapter checker for WhatsApp Muse Task Bridge.

Polls the bridge for pending tasks and wakes an upper layer (by default it
only prints one JSON line per wake event). It deliberately does NOT claim
tasks unless ``--claim`` is given: claiming is the Muse worker's job, so a
checker that dies after waking cannot strand a claimed-but-unworked task.

No addresses, tokens, chat ids or runtime hooks are hard-coded. Everything
comes from environment variables or CLI flags:

    BRIDGE_URL                    e.g. https://bridge.example.com
    BRIDGE_READ_TOKEN             bearer token for GET  /api/pending
    BRIDGE_WRITE_TOKEN            bearer token for POST /api/heartbeat
                                  (and claim, only with --claim)
    CHECK_INTERVAL_SECS=30        VM Cron Job / checker poll interval
    QUEUE_UP_SECS=0               wait this long to merge new tasks into
                                  one wake event; 0 = wake immediately
    PLATFORM_CRON_INTERVAL_SECS=300
                                  documented Platform Cron Job fallback
                                  interval (used by platform-cron.md, not
                                  by this loop; kept here so one config
                                  file describes the whole 30/0/300 setup)
    REWAKE_AFTER_SECS=600         re-wake if a task is still pending this
                                  long after the previous wake (i.e. the
                                  worker never claimed it)
    STATE_FILE                    JSON file remembering woken task ids
    WAKE_COMMAND                  optional shell command run on wake;
                                  the wake event JSON is passed on stdin
                                  and TASK_IDS / TASK_COUNT in the env.
                                  Default: print the JSON to stdout.
                                  The event carries task_ids and metadata
                                  only -- never task bodies or context.
    WORKER_ID                     only used with --claim

Numeric settings are validated at startup: the Check interval, Platform
Cron Job interval and re-wake delay must be > 0; Queue up time may be 0
(the 30/0/300 default wakes immediately). A wake that fails (handler
exception or non-zero WAKE_COMMAND exit) is logged to stderr without any
message content, does not record ``last_wake``, and is retried on the
next poll instead of waiting for the re-wake delay.

The core logic (``Checker.poll_once`` / ``Checker.run``) takes an injected
``fetcher`` and ``clock`` so it can be unit-tested with fakes and no network.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

# fetcher(method, path, token, payload) -> parsed JSON (dict or list)
Fetcher = Callable[[str, str, Optional[str], Optional[dict]], Any]
Clock = Callable[[], float]
WakeHandler = Callable[[dict], None]


class WakeError(Exception):
    """A wake attempt failed; the task must be retried next poll."""


def _is_loopback_host(host: Optional[str]) -> bool:
    if not host:
        return False
    host = host.strip().lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def warn_if_insecure_bridge_url(bridge_url: str, stream=None) -> bool:
    """Warn (stderr) if tokens would travel over cleartext http.

    Only ``http://`` to a non-loopback host warns; loopback http and
    https stay silent. Never blocks startup. The URL itself is not
    printed (it could embed credentials).
    """
    try:
        parsed = urlparse(bridge_url or "")
    except ValueError:
        return False
    if parsed.scheme.lower() != "http" or _is_loopback_host(parsed.hostname):
        return False
    print("checker: warning: BRIDGE_URL uses http:// with a non-loopback "
          "host; bearer tokens will be sent in cleartext. Use https:// "
          "or a private tunnel.", file=stream or sys.stderr, flush=True)
    return True


@dataclass
class CheckerConfig:
    bridge_url: str = ""
    read_token: Optional[str] = None
    write_token: Optional[str] = None
    check_interval_secs: float = 30.0        # Check interval
    queue_up_secs: float = 0.0               # Queue up time
    platform_cron_interval_secs: float = 300.0
    rewake_after_secs: float = 600.0
    state_file: Optional[str] = None
    wake_command: Optional[str] = None
    worker_id: str = "muse-checker"
    claim: bool = False
    heartbeat: bool = True
    max_backoff_secs: float = 300.0

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Reject numeric settings that would break or spin the loop.

        Queue up time 0 is legal (wake immediately, the 30/0/300
        default); every interval/delay must be finite and > 0.
        Raises ValueError naming the offending setting.
        """
        rules = (
            ("CHECK_INTERVAL_SECS", self.check_interval_secs, False),
            ("QUEUE_UP_SECS", self.queue_up_secs, True),
            ("PLATFORM_CRON_INTERVAL_SECS",
             self.platform_cron_interval_secs, False),
            ("REWAKE_AFTER_SECS", self.rewake_after_secs, False),
            ("max_backoff_secs", self.max_backoff_secs, False),
        )
        for name, value, zero_ok in rules:
            bound = ">= 0" if zero_ok else "> 0"
            if (not isinstance(value, (int, float))
                    or isinstance(value, bool)
                    or not math.isfinite(value)
                    or value < 0 or (value == 0 and not zero_ok)):
                raise ValueError(
                    f"{name} must be {bound} (got {value!r})")

    @classmethod
    def from_env(cls, env: Optional[dict] = None) -> "CheckerConfig":
        env = os.environ if env is None else env

        def _float(name: str, default: float) -> float:
            raw = env.get(name)
            if raw in (None, ""):
                return default
            try:
                return float(raw)
            except (TypeError, ValueError):
                raise ValueError(
                    f"{name} must be a number (got {raw!r})") from None

        return cls(
            bridge_url=env.get("BRIDGE_URL", ""),
            read_token=env.get("BRIDGE_READ_TOKEN") or None,
            write_token=env.get("BRIDGE_WRITE_TOKEN") or None,
            check_interval_secs=_float("CHECK_INTERVAL_SECS", 30.0),
            queue_up_secs=_float("QUEUE_UP_SECS", 0.0),
            platform_cron_interval_secs=_float(
                "PLATFORM_CRON_INTERVAL_SECS", 300.0),
            rewake_after_secs=_float("REWAKE_AFTER_SECS", 600.0),
            state_file=env.get("STATE_FILE") or None,
            wake_command=env.get("WAKE_COMMAND") or None,
            worker_id=env.get("WORKER_ID", "muse-checker"),
        )


def make_http_fetcher(bridge_url: str, timeout: float = 15.0) -> Fetcher:
    """Default fetcher: plain urllib, Bearer auth, JSON in/out."""
    base = bridge_url.rstrip("/")

    def fetch(method: str, path: str, token: Optional[str],
              payload: Optional[dict] = None) -> Any:
        if not base:
            raise ValueError("BRIDGE_URL is not set")
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(
            base + path, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace").strip()
            return json.loads(body) if body else {}

    return fetch


def extract_tasks(payload: Any) -> list[dict]:
    """Tolerate the common pending-response shapes.

    Accepts a bare list, or a dict with a ``tasks`` / ``pending`` / ``items``
    list. Anything else yields no tasks rather than crashing the loop.
    """
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        items = []
        for key in ("tasks", "pending", "items"):
            if isinstance(payload.get(key), list):
                items = payload[key]
                break
    else:
        items = []
    return [t for t in items if isinstance(t, dict) and task_id(t)]


def task_id(task: dict) -> Optional[str]:
    raw = task.get("id", task.get("task_id"))
    return None if raw is None else str(raw)


def next_backoff(current: float, base: float, cap: float) -> float:
    """Exponential backoff: base, 2*base, 4*base, ... capped at ``cap``."""
    if current <= 0:
        return min(base, cap)
    return min(current * 2, cap)


@dataclass
class Checker:
    config: CheckerConfig
    fetcher: Fetcher
    clock: Clock = time.time
    wake_handler: Optional[WakeHandler] = None
    sleeper: Callable[[float], None] = time.sleep
    # True when the most recent poll's wake (or post-wake claim) failed
    # and will be retried on the next poll. Lets --once exit non-zero.
    last_wake_failed: bool = False
    # state: task_id -> {"first_seen": ts, "last_wake": ts or None}
    _state: dict = field(default_factory=dict)
    _state_loaded: bool = False

    def __post_init__(self) -> None:
        # Re-validate in case the config was mutated after construction
        # (e.g. CLI overrides applied with setattr).
        self.config.validate()

    # -- state file ------------------------------------------------------
    def _load_state(self) -> None:
        if self._state_loaded:
            return
        self._state_loaded = True
        if not self.config.state_file:
            return
        try:
            raw = Path(self.config.state_file).read_text(encoding="utf-8")
            data = json.loads(raw)
            if isinstance(data, dict):
                self._state = {
                    str(k): dict(v) for k, v in data.items()
                    if isinstance(v, dict)
                }
        except (OSError, ValueError):
            self._state = {}  # missing/corrupt state: start clean

    def _save_state(self) -> None:
        if not self.config.state_file:
            return
        path = Path(self.config.state_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self._state, sort_keys=True),
                       encoding="utf-8")
        tmp.replace(path)

    # -- wake ------------------------------------------------------------
    def _wake(self, event: dict) -> None:
        """Deliver one wake event; raise on any failure.

        The event carries task_ids + metadata only, so the default
        stdout print, the handler and the WAKE_COMMAND stdin can never
        leak task bodies or message text. A non-zero WAKE_COMMAND exit
        code is a failure, exactly like a handler exception.
        """
        if self.wake_handler is not None:
            self.wake_handler(event)
        elif self.config.wake_command:
            env = dict(os.environ)
            env["TASK_IDS"] = ",".join(event["task_ids"])
            env["TASK_COUNT"] = str(len(event["task_ids"]))
            result = subprocess.run(
                self.config.wake_command, shell=True, env=env,
                input=json.dumps(event), text=True, check=False)
            if result.returncode != 0:
                raise WakeError(
                    f"wake command exited with code {result.returncode}")
        else:
            print(json.dumps(event), flush=True)

    # -- core ------------------------------------------------------------
    def poll_once(self, now: Optional[float] = None) -> list[dict]:
        """Poll pending once; return the wake events emitted (0 or 1).

        New tasks are merged: with ``queue_up_secs > 0`` the first new task
        opens a window and the wake only fires once the window has elapsed,
        carrying every task that arrived inside it. Already-woken tasks are
        de-duplicated via the state file, and re-woken only after
        ``rewake_after_secs`` if they are still pending (never claimed).
        """
        self._load_state()
        self.last_wake_failed = False
        now = self.clock() if now is None else now

        if self.config.heartbeat and self.config.write_token:
            try:
                self.fetcher("POST", "/api/heartbeat",
                             self.config.write_token,
                             {"worker_id": self.config.worker_id,
                              "role": "checker"})
            except Exception:
                pass  # heartbeat failure must not block task polling

        payload = self.fetcher(
            "GET", "/api/pending", self.config.read_token, None)
        tasks = extract_tasks(payload)
        pending_ids = {task_id(t) for t in tasks}

        # Forget tasks that left the queue (claimed/completed/failed), so a
        # recycled id can wake again later.
        self._state = {tid: s for tid, s in self._state.items()
                       if tid in pending_ids}

        due: list[dict] = []
        fresh: list[dict] = []
        for task in tasks:
            tid = task_id(task)
            entry = self._state.setdefault(
                tid, {"first_seen": now, "last_wake": None})
            if entry.get("last_wake") is None:
                fresh.append(task)
            elif now - entry["last_wake"] >= self.config.rewake_after_secs:
                due.append(task)  # still unclaimed: re-wake

        if fresh:
            window_start = min(
                self._state[task_id(t)]["first_seen"] for t in fresh)
            if now - window_start >= self.config.queue_up_secs:
                due.extend(fresh)
            # else: Queue up time not yet elapsed; keep merging.

        if not due:
            self._save_state()
            return []

        due_ids = [task_id(t) for t in due]
        # Metadata only: no task bodies/context, so nothing downstream
        # (stdout, handler, WAKE_COMMAND stdin) can print message text.
        event = {
            "event": "pending_tasks",
            "task_ids": due_ids,
            "task_count": len(due_ids),
            "woken_at": now,
            "rewake": any(self._state[tid].get("last_wake") is not None
                          for tid in due_ids),
        }

        # Wake first, and only record last_wake after it succeeds. A
        # failed wake must not silently swallow the task until the
        # re-wake delay: last_wake stays unset, so the very next poll
        # retries. Claiming also happens after a successful wake, so a
        # failed wake never strands a claimed-but-unwoken task.
        try:
            self._wake(event)
            if self.config.claim:
                # Core claim is atomic next-pending (no task_id
                # selector): call once per woken task.
                for _tid in due_ids:
                    self.fetcher("POST", "/api/pending/claim",
                                 self.config.write_token,
                                 {"worker": self.config.worker_id})
        except Exception as exc:
            self.last_wake_failed = True
            # Count + error type only: a handler's exception message
            # could embed message content, so it is never printed.
            # WakeError is ours and carries only the exit code.
            detail = str(exc) if isinstance(exc, WakeError) \
                else type(exc).__name__
            print(f"checker: wake failed for {len(due_ids)} task(s) "
                  f"({detail}); will retry on the next poll",
                  file=sys.stderr, flush=True)
            self._save_state()  # persist first_seen; last_wake untouched
            return []

        for tid in due_ids:
            self._state[tid]["last_wake"] = now
        self._save_state()
        return [event]

    def run(self, max_iterations: Optional[int] = None) -> int:
        """Poll loop with error backoff. Returns the number of polls made."""
        backoff = 0.0
        polls = 0
        while max_iterations is None or polls < max_iterations:
            polls += 1
            try:
                self.poll_once()
                backoff = 0.0
                delay = self.config.check_interval_secs
            except Exception as exc:  # network/API error: back off, retry
                print(f"checker: poll failed: {exc}", file=sys.stderr,
                      flush=True)
                backoff = next_backoff(
                    backoff, self.config.check_interval_secs,
                    self.config.max_backoff_secs)
                delay = backoff
            if max_iterations is None or polls < max_iterations:
                self.sleeper(delay)
        return polls


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="WhatsApp Muse Task Bridge - Muse checker")
    p.add_argument("--bridge-url", default=None,
                   help="default: $BRIDGE_URL")
    p.add_argument("--read-token", default=None,
                   help="default: $BRIDGE_READ_TOKEN")
    p.add_argument("--write-token", default=None,
                   help="default: $BRIDGE_WRITE_TOKEN")
    p.add_argument("--check-interval-secs", type=float, default=None,
                   help="Check interval (default 30)")
    p.add_argument("--queue-up-secs", type=float, default=None,
                   help="Queue up time (default 0 = wake immediately)")
    p.add_argument("--platform-cron-interval-secs", type=float, default=None,
                   help="Platform Cron Job interval (default 300; "
                        "informational for this loop)")
    p.add_argument("--rewake-after-secs", type=float, default=None,
                   help="re-wake unclaimed tasks after this long "
                        "(default 600)")
    p.add_argument("--state-file", default=None, help="default: $STATE_FILE")
    p.add_argument("--wake-command", default=None,
                   help="command to run on wake (default: print JSON)")
    p.add_argument("--worker-id", default=None)
    p.add_argument("--claim", action="store_true",
                   help="claim woken tasks (default: do not claim; "
                        "the Muse worker claims)")
    p.add_argument("--no-heartbeat", action="store_true")
    p.add_argument("--once", action="store_true",
                   help="poll once and exit")
    return p


def config_from_args(argv: Optional[list] = None,
                     env: Optional[dict] = None) -> tuple[CheckerConfig, bool]:
    args = build_arg_parser().parse_args(argv)
    cfg = CheckerConfig.from_env(env)
    for attr, value in (
            ("bridge_url", args.bridge_url),
            ("read_token", args.read_token),
            ("write_token", args.write_token),
            ("check_interval_secs", args.check_interval_secs),
            ("queue_up_secs", args.queue_up_secs),
            ("platform_cron_interval_secs",
             args.platform_cron_interval_secs),
            ("rewake_after_secs", args.rewake_after_secs),
            ("state_file", args.state_file),
            ("wake_command", args.wake_command),
            ("worker_id", args.worker_id)):
        if value is not None:
            setattr(cfg, attr, value)
    cfg.claim = args.claim
    cfg.heartbeat = not args.no_heartbeat
    cfg.validate()  # CLI overrides bypass __post_init__
    return cfg, args.once


def main(argv: Optional[list] = None) -> int:
    try:
        cfg, once = config_from_args(argv)
    except ValueError as exc:
        print(f"checker: invalid configuration: {exc}", file=sys.stderr)
        return 2
    if not cfg.bridge_url:
        print("checker: BRIDGE_URL / --bridge-url is required",
              file=sys.stderr)
        return 2
    warn_if_insecure_bridge_url(cfg.bridge_url)
    checker = Checker(cfg, make_http_fetcher(cfg.bridge_url))
    if once:
        try:
            checker.poll_once()
        except Exception as exc:
            print(f"checker: poll failed: {type(exc).__name__}",
                  file=sys.stderr)
            return 1
        # A failed wake retries on the next poll; with --once there is
        # no next poll, so surface it in the exit code instead.
        return 1 if checker.last_wake_failed else 0
    try:
        checker.run()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
