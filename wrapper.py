"""Container entrypoint wrapper: run the self-updated release if any.

Bootstrap once, then never redeploy by hand: the bridge installs
signed updates into $SELF_UPDATE_DIR (default /data/app) and exits
with code 75; this wrapper restarts it from the new `current`
release. On first boot (or after a rollback to the image) there is
no `current`, so the image-bundled code runs.

Health gate: after an update the state file carries a `pending`
marker. The wrapper polls /healthz; if the new release crashes
repeatedly or never becomes healthy within
SELF_UPDATE_HEALTH_TIMEOUT_SECONDS, it swaps `current` back to the
previous release and restarts that instead. No docker.sock, ever.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

RESTART_EXIT_CODE = 75
IMAGE_SRC = Path(os.environ.get("BRIDGE_IMAGE_SRC", "/app/src"))


def update_root() -> Path:
    return Path(os.environ.get("SELF_UPDATE_DIR", "/data/app"))


def load_state(root: Path) -> dict:
    try:
        state = json.loads((root / "state.json").read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(root: Path, state: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / "state.json.tmp"
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp, root / "state.json")


def current_src(root: Path) -> Path:
    candidate = root / "current" / "src"
    if (candidate / "whatsapp_muse_task_bridge" / "__main__.py").is_file():
        return candidate
    return IMAGE_SRC


def health_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/healthz", timeout=3
        ) as response:
            return response.status == 200
    except Exception:
        return False


def rollback(root: Path, reason: str) -> bool:
    """Swap current back to the previous release. True if swapped."""
    state = load_state(root)
    previous = state.get("previous")
    if not previous:
        return False
    current = state.get("current")
    release_id = previous.get("release_id")
    link = root / "current"
    if release_id:
        tmp = root / ".current.tmp"
        tmp.unlink(missing_ok=True)
        tmp.symlink_to(Path("releases") / release_id)
        os.replace(tmp, link)
    else:
        link.unlink(missing_ok=True)
    state["current"] = previous
    state["previous"] = current
    state.pop("pending", None)
    state["last_result"] = {
        "source": "auto-rollback",
        "version": previous.get("version"),
        "result": f"rolled back: {reason}",
        "at": int(time.time()),
    }
    save_state(root, state)
    print(f"wrapper: rolled back to {previous.get('version')} ({reason})",
          flush=True)
    return True


def confirm_healthy(root: Path) -> None:
    state = load_state(root)
    if state.pop("pending", None) is not None:
        current = state.get("current") or {}
        state["last_result"] = {
            "source": current.get("source"),
            "version": current.get("version"),
            "result": "update confirmed healthy",
            "at": int(time.time()),
        }
        save_state(root, state)
        print(f"wrapper: release {current.get('version')} healthy",
              flush=True)


def run_once(root: Path, port: int, health_timeout: int) -> int:
    src = current_src(root)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src)
    print(f"wrapper: starting bridge from {src}", flush=True)
    child = subprocess.Popen(
        [sys.executable, "-m", "whatsapp_muse_task_bridge"], env=env)
    pending = bool(load_state(root).get("pending"))
    deadline = time.time() + health_timeout
    healthy = False
    try:
        while True:
            code = child.poll()
            if code is not None:
                if pending and not healthy and code != RESTART_EXIT_CODE:
                    if rollback(root, f"new release exited with {code} "
                                       "before becoming healthy"):
                        return RESTART_EXIT_CODE
                return code
            if not healthy and health_ok(port):
                healthy = True
                confirm_healthy(root)
            if pending and not healthy and time.time() > deadline:
                child.terminate()
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                if rollback(root, "health check timed out after update"):
                    return RESTART_EXIT_CODE
                return 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        child.terminate()
        return child.wait()


def main() -> int:
    root = update_root()
    port = int(os.environ.get("BRIDGE_BIND_PORT", "8787"))
    health_timeout = int(
        os.environ.get("SELF_UPDATE_HEALTH_TIMEOUT_SECONDS", "60"))
    crash_streak = 0
    while True:
        started = time.time()
        code = run_once(root, port, health_timeout)
        if code == RESTART_EXIT_CODE:
            crash_streak = 0
            continue
        # Crash-loop guard for non-update crashes: brief retries, then
        # exit so Docker's restart policy (and its backoff) takes over.
        if time.time() - started < 10:
            crash_streak += 1
            if crash_streak >= 3:
                print("wrapper: crash loop, exiting for Docker restart",
                      flush=True)
                return code or 1
            time.sleep(2)
            continue
        return code


if __name__ == "__main__":
    raise SystemExit(main())
