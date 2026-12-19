#!/usr/bin/env python3
"""Build and sign a self-update package (maintainer tool).

Generate a dedicated signing key once (keep the private key offline /
in your password manager; the bridge only ever gets the public key):

    openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 \
        -out update-signing.key
    openssl pkey -in update-signing.key -pubout -out update-signing.pub

Build + sign a release package from this repo:

    python3 scripts/sign_release.py build \
        --version 0.2.0 --commit "$(git rev-parse --short HEAD)" \
        --key update-signing.key \
        --out whatsapp-muse-task-bridge-0.2.0.tar.gz

Upload the .tar.gz as a GitHub/Gitea release asset, or push it to a
running bridge:  POST /api/admin/update/push  (admin token, raw body).

Verify a package against a public key:

    python3 scripts/sign_release.py verify \
        --package whatsapp-muse-task-bridge-0.2.0.tar.gz \
        --pubkey update-signing.pub
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tarfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from whatsapp_muse_task_bridge.updater import (  # noqa: E402
    parse_rsa_private_key,
    parse_rsa_public_key,
    rsa_pkcs1v15_sign,
    verify_package,
)

# Payload shipped in an update package: the bridge source tree.
PAYLOAD_DIRS = ("src",)


def build(args: argparse.Namespace) -> int:
    root = Path(args.root)
    files = []
    payload: dict[str, bytes] = {}
    for dirname in PAYLOAD_DIRS:
        for path in sorted((root / dirname).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            rel = path.relative_to(root).as_posix()
            data = path.read_bytes()
            payload[rel] = data
            files.append({
                "path": rel,
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
            })
    if not files:
        print("no payload files found", file=sys.stderr)
        return 1
    manifest = {
        "name": "whatsapp-muse-task-bridge",
        "version": args.version,
        "commit": args.commit,
        "created_at": int(time.time()),
        "files": files,
    }
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode()
    modulus, private_exp = parse_rsa_private_key(
        Path(args.key).read_text(encoding="utf-8"))
    signature = rsa_pkcs1v15_sign(manifest_bytes, modulus, private_exp)
    out = Path(args.out)
    with tarfile.open(out, "w:gz") as archive:
        for name, data in [("manifest.json", manifest_bytes),
                           ("manifest.json.sig", signature),
                           *sorted(payload.items())]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = int(time.time())
            archive.addfile(info, io.BytesIO(data))
    print(f"wrote {out} ({out.stat().st_size} bytes, "
          f"version {args.version}, commit {args.commit})")
    return 0


def verify(args: argparse.Namespace) -> int:
    public_key = parse_rsa_public_key(
        Path(args.pubkey).read_text(encoding="utf-8"))
    manifest = verify_package(
        Path(args.package).read_bytes(), public_key, 256 * 1024 * 1024)
    print(f"OK: version {manifest['version']} commit {manifest['commit']} "
          f"({len(manifest['files'])} files)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build_parser = sub.add_parser("build")
    build_parser.add_argument("--version", required=True)
    build_parser.add_argument("--commit", required=True)
    build_parser.add_argument("--key", required=True)
    build_parser.add_argument("--out", required=True)
    build_parser.add_argument("--root", default=".")
    build_parser.set_defaults(func=build)
    verify_parser = sub.add_parser("verify")
    verify_parser.add_argument("--package", required=True)
    verify_parser.add_argument("--pubkey", required=True)
    verify_parser.set_defaults(func=verify)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
