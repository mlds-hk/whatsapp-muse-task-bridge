#!/usr/bin/env python3
"""Send a WhatsApp voice note through WhatsApp Muse Task Bridge.

Converts any input audio to the one widely-compatible voice-note shape --
mono, 48 kHz, Opus in an ``.oga`` container, metadata stripped -- then sends
it via ``POST /api/reply/media`` (admin token) as JSON with base64 data.

Prerequisites and licensing
---------------------------
* ``ffmpeg`` is an *external* tool: it is not bundled with this project and
  must be installed separately (e.g. your OS package manager), with the
  ``libopus`` encoder enabled. Check ``ffmpeg -encoders | grep libopus``.
* ffmpeg is licensed under the LGPL, or the GPL for builds that enable
  GPL-only components. This script merely invokes the ffmpeg binary you
  installed; if you redistribute ffmpeg yourself, its licence terms are
  yours to satisfy. Opus itself is royalty-free (BSD-style licence).

Configuration (env or CLI, nothing hard-coded):

    BRIDGE_URL            e.g. https://bridge.example.com
    BRIDGE_ADMIN_TOKEN    bearer token for POST /api/reply/media
    CHAT_ID               destination chat id (or --chat-id)

``--dry-run`` prints the conversion command and a payload summary
without converting or sending anything. Stdout/stderr only ever carry
a summary (success/failure, byte size, masked chat id): the base64
payload and caption are never printed.
"""

from __future__ import annotations

import argparse
import base64
import ipaddress
import json
import mimetypes
import os
import shlex
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

VOICE_MIME = "audio/ogg; codecs=opus"

# runner(argv) -> None, raises on failure
Runner = Callable[[list], None]
# sender(url, token, payload) -> parsed JSON
Sender = Callable[[str, Optional[str], dict], dict]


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
    """Warn (stderr) if the admin token would travel over cleartext http.

    Only ``http://`` to a non-loopback host warns; loopback http and
    https stay silent. Never blocks sending. The URL itself is not
    printed (it could embed credentials).
    """
    try:
        parsed = urlparse(bridge_url or "")
    except ValueError:
        return False
    if parsed.scheme.lower() != "http" or _is_loopback_host(parsed.hostname):
        return False
    print("voice: warning: BRIDGE_URL uses http:// with a non-loopback "
          "host; the admin token will be sent in cleartext. Use https:// "
          "or a private tunnel.", file=stream or sys.stderr, flush=True)
    return True


def mask_chat_id(chat_id: str) -> str:
    """Mask a chat id for logs: keep 2 chars each end, hide the rest."""
    chat_id = str(chat_id or "")
    if len(chat_id) <= 4:
        return "***"
    return f"{chat_id[:2]}***{chat_id[-2:]}"


def summarize_outcome(outcome: dict) -> dict:
    """Print-safe summary of a convert_and_send outcome.

    Never includes data_base64, the full payload, the caption or the
    full chat id.
    """
    payload = outcome.get("payload") or {}
    summary = {
        "ok": True,
        "dry_run": bool(outcome.get("dry_run")),
        "chat_id": mask_chat_id(payload.get("chat_id", "")),
        "kind": payload.get("kind"),
        "filename": payload.get("filename"),
        "bytes": outcome.get("bytes"),
        "url": outcome.get("url"),
    }
    if outcome.get("dry_run"):
        summary["command_shell"] = outcome.get("command_shell")
    result = outcome.get("result")
    if isinstance(result, dict) and "ok" in result:
        summary["result_ok"] = bool(result["ok"])
    return summary


def build_ffmpeg_command(input_path: str, output_path: str,
                         ffmpeg: str = "ffmpeg",
                         bitrate: str = "32k") -> list[str]:
    """Build the mono 48 kHz Opus .oga conversion command.

    ``-map_metadata -1`` strips all metadata (title, encoder tags, etc.) so
    nothing about the source file leaks into the group.
    """
    if not output_path.lower().endswith(".oga"):
        raise ValueError("voice output must use the .oga extension")
    return [
        ffmpeg, "-y",
        "-i", input_path,
        "-vn",                      # no video stream
        "-ac", "1",                 # mono
        "-ar", "48000",             # 48 kHz
        "-c:a", "libopus",
        "-b:a", bitrate,
        "-application", "voip",
        "-map_metadata", "-1",      # strip metadata
        output_path,
    ]


def build_media_payload(chat_id: str, filename: str,
                        caption: Optional[str] = None,
                        voice: bool = True,
                        file_bytes: Optional[bytes] = None) -> dict:
    """JSON payload for POST /api/reply/media (core contract).

    ``approved`` is set because sending a voice note through this script is
    an explicit operator action; the endpoint itself also requires the
    admin-scope token.
    """
    if not chat_id:
        raise ValueError("chat_id is required")
    if voice and not filename.lower().endswith(".oga"):
        raise ValueError("voice notes must be .oga files")
    payload = {
        "chat_id": chat_id,
        "kind": "voice" if voice else "file",
        "filename": filename,
        "mimetype": VOICE_MIME if voice else (
            mimetypes.guess_type(filename)[0] or "application/octet-stream"),
        "approved": True,
    }
    if caption:
        payload["caption"] = caption
    if file_bytes is not None:
        payload["data_base64"] = base64.b64encode(file_bytes).decode("ascii")
    return payload


def default_runner(argv: list) -> None:
    subprocess.run(argv, check=True)


def default_sender(bridge_url: str) -> Sender:
    def send(url: str, token: Optional[str], payload: dict) -> dict:
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(
            url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            text = resp.read().decode("utf-8", "replace").strip()
            return json.loads(text) if text else {}

    return send


def convert_and_send(input_path: str, chat_id: str, bridge_url: str,
                     admin_token: Optional[str],
                     output_path: Optional[str] = None,
                     caption: Optional[str] = None,
                     dry_run: bool = False,
                     runner: Optional[Runner] = None,
                     sender: Optional[Sender] = None) -> dict:
    """Convert ``input_path`` to .oga and send it as a voice note.

    With ``dry_run=True`` nothing is converted or sent; the returned dict
    describes exactly what would happen.
    """
    runner = runner or default_runner
    own_tmp = output_path is None
    if own_tmp:
        fd, output_path = tempfile.mkstemp(suffix=".oga")
        os.close(fd)
    command = build_ffmpeg_command(input_path, output_path)
    filename = Path(output_path).name
    payload = build_media_payload(chat_id, filename, caption=caption)
    url = bridge_url.rstrip("/") + "/api/reply/media"

    if dry_run:
        return {"dry_run": True, "command": command,
                "command_shell": shlex.join(command),
                "url": url, "payload": payload, "bytes": None}

    try:
        runner(command)
        file_bytes = Path(output_path).read_bytes()
        payload = build_media_payload(chat_id, filename, caption=caption,
                                      file_bytes=file_bytes)
        send = sender or default_sender(bridge_url)
        result = send(url, admin_token, payload)
        return {"dry_run": False, "command": command, "url": url,
                "payload": payload, "result": result,
                "bytes": len(file_bytes)}
    finally:
        if own_tmp:
            Path(output_path).unlink(missing_ok=True)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Send a voice note via WhatsApp Muse Task Bridge")
    p.add_argument("--input", required=True, help="source audio file")
    p.add_argument("--chat-id", default=None, help="default: $CHAT_ID")
    p.add_argument("--bridge-url", default=None, help="default: $BRIDGE_URL")
    p.add_argument("--admin-token", default=None,
                   help="default: $BRIDGE_ADMIN_TOKEN")
    p.add_argument("--output", default=None,
                   help="converted .oga path (default: temp file)")
    p.add_argument("--caption", default=None)
    p.add_argument("--dry-run", action="store_true",
                   help="print the conversion command and payload only")
    return p


def main(argv: Optional[list] = None,
         env: Optional[dict] = None) -> int:
    env = os.environ if env is None else env
    args = build_arg_parser().parse_args(argv)
    chat_id = args.chat_id or env.get("CHAT_ID", "")
    bridge_url = args.bridge_url or env.get("BRIDGE_URL", "")
    admin_token = args.admin_token or env.get("BRIDGE_ADMIN_TOKEN")
    if not chat_id or not bridge_url:
        print("voice: --chat-id/$CHAT_ID and --bridge-url/$BRIDGE_URL "
              "are required", file=sys.stderr)
        return 2
    if not args.dry_run and not admin_token:
        print("voice: BRIDGE_ADMIN_TOKEN / --admin-token is required "
              "to send (media endpoint is admin-only)", file=sys.stderr)
        return 2
    warn_if_insecure_bridge_url(bridge_url)
    try:
        outcome = convert_and_send(
            args.input, chat_id, bridge_url, admin_token,
            output_path=args.output, caption=args.caption,
            dry_run=args.dry_run)
    except Exception as exc:
        # Failure summary only: an exception message could embed the
        # payload or caption, so print just the error type.
        print(json.dumps({
            "ok": False, "dry_run": bool(args.dry_run),
            "chat_id": mask_chat_id(chat_id),
            "error": type(exc).__name__,
        }), file=sys.stderr)
        return 1
    print(json.dumps(summarize_outcome(outcome), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
