"""Opt-in self-update: signed packages from GitHub, Gitea or agent push.

Trust model (fail closed):
- Disabled unless SELF_UPDATE_ENABLED=true. No public key, no update.
- Every package is a tar.gz carrying manifest.json (version, commit,
  per-file sha256) plus manifest.json.sig, an RSA PKCS#1 v1.5 /
  SHA-256 signature over the exact manifest bytes, verified with the
  operator-configured public key using only the standard library.
- Source locations (GitHub repo, Gitea base URL + repo) come from env
  only. The API can choose *which configured source* to use, never a
  URL, so a stolen admin token cannot redirect updates elsewhere --
  and even then the signature check still has to pass.
- Install pipeline: verify signature + hashes -> extract to staging
  (path traversal / symlink / device entries rejected) -> compileall
  + version check -> back up previous release + database -> atomic
  `current` symlink swap -> process exits (75) for the wrapper /
  Docker to restart. The wrapper health-checks the new release and
  rolls back automatically on crash-loop or failed health check.

Layout under SELF_UPDATE_DIR (default /data/app):
    releases/<version>-<commit>/   extracted releases (current+previous kept)
    current -> releases/<...>      symlink the wrapper runs
    state.json                     current/previous/last result/pending
    backups/                       database copies taken before updates
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .config import Config

RESTART_EXIT_CODE = 75  # EX_TEMPFAIL: wrapper restarts into new release
MANIFEST_NAME = "manifest.json"
SIGNATURE_NAME = "manifest.json.sig"
_SHA256_DIGEST_INFO_PREFIX = bytes.fromhex(
    "3031300d060960864801650304020105000420"
)
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.-]+)?$")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class UpdateError(Exception):
    """Update refused or failed; message is safe to return to admins."""


# ----------------------------------------------------------------------
# Minimal ASN.1 DER parsing for RSA keys (no third-party dependency)
# ----------------------------------------------------------------------

def _read_der_length(data: bytes, offset: int) -> tuple[int, int]:
    first = data[offset]
    offset += 1
    if first < 0x80:
        return first, offset
    count = first & 0x7F
    if count == 0 or count > 4 or offset + count > len(data):
        raise UpdateError("invalid DER length")
    return int.from_bytes(data[offset:offset + count], "big"), offset + count


def _read_der(data: bytes, offset: int = 0) -> tuple[int, bytes, int]:
    """Return (tag, content bytes, next offset) for one DER element."""
    if offset + 2 > len(data):
        raise UpdateError("truncated DER")
    tag = data[offset]
    length, start = _read_der_length(data, offset + 1)
    end = start + length
    if end > len(data):
        raise UpdateError("truncated DER")
    return tag, data[start:end], end


def _der_sequence_items(content: bytes) -> list[tuple[int, bytes]]:
    items = []
    offset = 0
    while offset < len(content):
        tag, body, offset = _read_der(content, offset)
        items.append((tag, body))
    return items


def _der_int(content: bytes) -> int:
    if not content:
        raise UpdateError("empty DER integer")
    return int.from_bytes(content, "big")


def _pem_to_der(pem: str) -> bytes:
    lines = [line.strip() for line in pem.strip().splitlines()
             if line.strip() and not line.startswith("-----")]
    if not lines:
        raise UpdateError("empty PEM block")
    try:
        return base64.b64decode("".join(lines), validate=True)
    except ValueError as exc:
        raise UpdateError("invalid PEM base64") from exc


def parse_rsa_public_key(pem: str) -> tuple[int, int]:
    """Parse an RSA public key PEM (SubjectPublicKeyInfo or PKCS#1).

    Returns (modulus, exponent). Raises UpdateError on anything else.
    """
    der = _pem_to_der(pem)
    tag, content, end = _read_der(der)
    if tag != 0x30 or end != len(der):
        raise UpdateError("public key is not a DER sequence")
    items = _der_sequence_items(content)
    if len(items) == 2 and items[0][0] == 0x30 and items[1][0] == 0x03:
        # SubjectPublicKeyInfo: algorithm sequence + BIT STRING.
        bit_string = items[1][1]
        if not bit_string or bit_string[0] != 0:
            raise UpdateError("unsupported public key bit string")
        tag, content, end = _read_der(bit_string, 1)
        if tag != 0x30:
            raise UpdateError("public key payload is not a sequence")
        items = _der_sequence_items(content)
    if len(items) != 2 or any(item[0] != 0x02 for item in items):
        raise UpdateError("not an RSA public key")
    modulus, exponent = _der_int(items[0][1]), _der_int(items[1][1])
    if modulus.bit_length() < 1024 or exponent < 3 or exponent % 2 == 0:
        raise UpdateError("RSA public key too small or invalid")
    return modulus, exponent


def parse_rsa_private_key(pem: str) -> tuple[int, int]:
    """Parse an RSA private key PEM (PKCS#8 or PKCS#1) -> (modulus, d).

    Used by the maintainer signing script; the bridge itself only ever
    holds the public key.
    """
    der = _pem_to_der(pem)
    tag, content, end = _read_der(der)
    if tag != 0x30 or end != len(der):
        raise UpdateError("private key is not a DER sequence")
    items = _der_sequence_items(content)
    if len(items) >= 3 and items[1][0] == 0x30 and items[2][0] == 0x04:
        # PKCS#8: version, algorithm, OCTET STRING wrapping PKCS#1.
        tag, content, _ = _read_der(items[2][1])
        if tag != 0x30:
            raise UpdateError("private key payload is not a sequence")
        items = _der_sequence_items(content)
    if len(items) < 4 or any(item[0] != 0x02 for item in items[:4]):
        raise UpdateError("not an RSA private key")
    # PKCS#1: version, n, e, d, ...
    return _der_int(items[1][1]), _der_int(items[3][1])


def rsa_pkcs1v15_sign(message: bytes, modulus: int, private_exp: int) -> bytes:
    digest = hashlib.sha256(message).digest()
    tail = _SHA256_DIGEST_INFO_PREFIX + digest
    key_len = (modulus.bit_length() + 7) // 8
    if key_len < len(tail) + 11:
        raise UpdateError("RSA key too small to sign")
    padding = b"\xff" * (key_len - len(tail) - 3)
    encoded = b"\x00\x01" + padding + b"\x00" + tail
    signature = pow(int.from_bytes(encoded, "big"), private_exp, modulus)
    return signature.to_bytes(key_len, "big")


def rsa_pkcs1v15_verify(
    message: bytes, signature: bytes, modulus: int, exponent: int
) -> bool:
    key_len = (modulus.bit_length() + 7) // 8
    if len(signature) != key_len:
        return False
    value = int.from_bytes(signature, "big")
    if value >= modulus:
        return False
    encoded = pow(value, exponent, modulus).to_bytes(key_len, "big")
    digest = hashlib.sha256(message).digest()
    tail = _SHA256_DIGEST_INFO_PREFIX + digest
    if key_len < len(tail) + 11:
        return False
    expected = (
        b"\x00\x01" + b"\xff" * (key_len - len(tail) - 3) + b"\x00" + tail
    )
    return _constant_time_equal(encoded, expected)


def _constant_time_equal(left: bytes, right: bytes) -> bool:
    if len(left) != len(right):
        return False
    diff = 0
    for a, b in zip(left, right):
        diff |= a ^ b
    return diff == 0


def parse_version(version: str) -> tuple[int, int, int]:
    match = _VERSION_RE.match(version.strip().lstrip("v"))
    if not match:
        raise UpdateError(f"invalid version: {version!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


# ----------------------------------------------------------------------
# Package verification / extraction
# ----------------------------------------------------------------------

def verify_package(
    package: bytes, public_key: tuple[int, int], max_bytes: int
) -> dict[str, Any]:
    """Verify signature + manifest + per-file hashes. Returns manifest."""
    if not package:
        raise UpdateError("empty update package")
    if len(package) > max_bytes:
        raise UpdateError("update package too large")
    try:
        archive = tarfile.open(fileobj=io.BytesIO(package), mode="r:gz")
    except tarfile.TarError as exc:
        raise UpdateError("update package is not a tar.gz") from exc
    with archive:
        members = {}
        for member in archive.getmembers():
            name = member.name.lstrip("./")
            if name in members:
                raise UpdateError(f"duplicate entry in package: {name}")
            members[name] = member
        for required in (MANIFEST_NAME, SIGNATURE_NAME):
            if required not in members or not members[required].isfile():
                raise UpdateError(f"package is missing {required}")
        manifest_bytes = _read_member(archive, members[MANIFEST_NAME])
        signature = _read_member(archive, members[SIGNATURE_NAME])
        modulus, exponent = public_key
        if not rsa_pkcs1v15_verify(manifest_bytes, signature, modulus, exponent):
            raise UpdateError("package signature verification failed")
        try:
            manifest = json.loads(manifest_bytes.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise UpdateError("manifest is not valid JSON") from exc
        _validate_manifest(manifest)
        listed = {entry["path"]: entry for entry in manifest["files"]}
        payload = {
            name: member for name, member in members.items()
            if name not in (MANIFEST_NAME, SIGNATURE_NAME)
        }
        if set(payload) != set(listed):
            raise UpdateError("package files do not match the signed manifest")
        total = 0
        for name, entry in listed.items():
            member = payload[name]
            if not member.isfile():
                raise UpdateError(f"package entry is not a regular file: {name}")
            data = _read_member(archive, member)
            total += len(data)
            if total > max_bytes * 4:
                raise UpdateError("update package expands too large")
            if len(data) != entry["size"]:
                raise UpdateError(f"size mismatch for {name}")
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise UpdateError(f"sha256 mismatch for {name}")
    manifest["_package_sha256"] = hashlib.sha256(package).hexdigest()
    return manifest


def _read_member(archive: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    handle = archive.extractfile(member)
    if handle is None:
        raise UpdateError(f"cannot read package entry: {member.name}")
    return handle.read()


def _validate_manifest(manifest: Any) -> None:
    if not isinstance(manifest, dict):
        raise UpdateError("manifest must be a JSON object")
    version = manifest.get("version")
    commit = manifest.get("commit")
    files = manifest.get("files")
    if not isinstance(version, str):
        raise UpdateError("manifest version missing")
    parse_version(version)
    if not isinstance(commit, str) or not _SAFE_ID_RE.match(commit):
        raise UpdateError("manifest commit missing or unsafe")
    if not isinstance(files, list) or not files:
        raise UpdateError("manifest file list missing")
    seen = set()
    for entry in files:
        if not isinstance(entry, dict):
            raise UpdateError("manifest file entry must be an object")
        path = entry.get("path")
        if not isinstance(path, str) or not _safe_relative_path(path):
            raise UpdateError(f"unsafe path in manifest: {path!r}")
        if path in seen:
            raise UpdateError(f"duplicate path in manifest: {path}")
        seen.add(path)
        if not isinstance(entry.get("sha256"), str) or not re.fullmatch(
            r"[0-9a-f]{64}", entry["sha256"]
        ):
            raise UpdateError(f"bad sha256 in manifest for {path}")
        if not isinstance(entry.get("size"), int) or entry["size"] < 0:
            raise UpdateError(f"bad size in manifest for {path}")
    if not any(path.startswith("src/") for path in seen):
        raise UpdateError("manifest has no src/ payload")


def _safe_relative_path(path: str) -> bool:
    if not path or path.startswith(("/", "\\")) or "\x00" in path:
        return False
    parts = path.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def extract_package(package: bytes, manifest: dict[str, Any], dest: Path) -> None:
    """Extract verified payload files into dest, rejecting escapes."""
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()
    with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as archive:
        for entry in manifest["files"]:
            member = archive.getmember(entry["path"])
            if member.issym() or member.islnk() or not member.isfile():
                raise UpdateError(f"refusing non-regular entry: {entry['path']}")
            target = (dest / entry["path"]).resolve()
            if dest_resolved not in target.parents:
                raise UpdateError(f"path escapes staging: {entry['path']}")
            target.parent.mkdir(parents=True, exist_ok=True)
            data = _read_member(archive, member)
            target.write_bytes(data)


# ----------------------------------------------------------------------
# Release sources (locations from env only)
# ----------------------------------------------------------------------

def _http_get(url: str, headers: dict[str, str], timeout: int = 30,
              max_bytes: int = 64 * 1024 * 1024) -> bytes:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(max_bytes + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"download failed: {exc}") from exc
    if len(data) > max_bytes:
        raise UpdateError("download too large")
    return data


def _pick_asset(assets: list[dict[str, Any]]) -> dict[str, Any]:
    for asset in assets:
        name = str(asset.get("name") or "")
        if name.endswith(".tar.gz"):
            return asset
    raise UpdateError("release has no .tar.gz update package asset")


class GitHubSource:
    name = "github"

    def __init__(self, repo: str, token: str = "", opener=None) -> None:
        self.repo = repo
        self.token = token
        self._opener = opener or _http_get

    def _headers(self, accept: str) -> dict[str, str]:
        headers = {"Accept": accept, "User-Agent": "whatsapp-muse-task-bridge"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def latest(self) -> dict[str, Any]:
        url = f"https://api.github.com/repos/{self.repo}/releases/latest"
        raw = self._opener(url, self._headers("application/vnd.github+json"))
        try:
            release = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise UpdateError("GitHub release response is not JSON") from exc
        asset = _pick_asset(release.get("assets") or [])
        return {
            "version": str(release.get("tag_name") or "").lstrip("v"),
            "asset_url": asset.get("url") or asset.get("browser_download_url"),
            "asset_name": asset.get("name"),
        }

    def download(self, info: dict[str, Any], max_bytes: int) -> bytes:
        return self._opener(
            info["asset_url"],
            self._headers("application/octet-stream"),
            max_bytes=max_bytes,
        )


class GiteaSource:
    name = "gitea"

    def __init__(self, base_url: str, repo: str, token: str = "",
                 opener=None) -> None:
        self.base_url = base_url.rstrip("/")
        self.repo = repo
        self.token = token
        self._opener = opener or _http_get

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json",
                   "User-Agent": "whatsapp-muse-task-bridge"}
        if self.token:
            headers["Authorization"] = f"token {self.token}"
        return headers

    def latest(self) -> dict[str, Any]:
        url = f"{self.base_url}/api/v1/repos/{self.repo}/releases/latest"
        raw = self._opener(url, self._headers())
        try:
            release = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise UpdateError("Gitea release response is not JSON") from exc
        asset = _pick_asset(release.get("assets") or [])
        return {
            "version": str(release.get("tag_name") or "").lstrip("v"),
            "asset_url": asset.get("browser_download_url"),
            "asset_name": asset.get("name"),
        }

    def download(self, info: dict[str, Any], max_bytes: int) -> bytes:
        return self._opener(info["asset_url"], self._headers(),
                            max_bytes=max_bytes)


# ----------------------------------------------------------------------
# Update manager
# ----------------------------------------------------------------------

class UpdateManager:
    def __init__(
        self,
        config: Config,
        audit: Callable[..., None] | None = None,
        restart: Callable[[], None] | None = None,
        sources: dict[str, Any] | None = None,
    ) -> None:
        self.config = config
        self._audit = audit or (lambda *a, **k: None)
        self._restart = restart or _default_restart
        self.root = Path(config.self_update_dir)
        self._lock = threading.Lock()
        self._public_key: tuple[int, int] | None = None
        if config.self_update_enabled:
            pem = config.self_update_public_key
            if config.self_update_public_key_file:
                pem = Path(config.self_update_public_key_file).read_text(
                    encoding="utf-8")
            self._public_key = parse_rsa_public_key(pem)
        if sources is not None:
            self.sources = sources
        else:
            self.sources = {}
            if config.self_update_github_repo:
                self.sources["github"] = GitHubSource(
                    config.self_update_github_repo,
                    config.self_update_github_token)
            if config.self_update_gitea_repo:
                self.sources["gitea"] = GiteaSource(
                    config.self_update_gitea_base_url,
                    config.self_update_gitea_repo,
                    config.self_update_gitea_token)

    # -- state ---------------------------------------------------------
    @property
    def state_path(self) -> Path:
        return self.root / "state.json"

    def _load_state(self) -> dict[str, Any]:
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            return state if isinstance(state, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self, state: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / "state.json.tmp"
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def current_release(self) -> dict[str, Any]:
        state = self._load_state()
        current = state.get("current") or {}
        return {
            "version": current.get("version") or __version__,
            "commit": current.get("commit") or "image",
            "source": current.get("source") or "image",
        }

    def status(self) -> dict[str, Any]:
        state = self._load_state()
        return {
            "enabled": self.config.self_update_enabled,
            "mode": self.config.self_update_mode,
            "current": self.current_release(),
            "previous": state.get("previous"),
            "pending_health_check": bool(state.get("pending")),
            "sources": sorted(self.sources),
            "agent_push_enabled": self.config.self_update_agent_push_enabled,
            "last_result": state.get("last_result"),
        }

    # -- guards ---------------------------------------------------------
    def _require_enabled(self) -> None:
        if not self.config.self_update_enabled:
            raise UpdateError("self-update is disabled "
                              "(set SELF_UPDATE_ENABLED=true to opt in)")

    def _require_install_allowed(self, via: str) -> None:
        self._require_enabled()
        if self.config.self_update_mode == "manual":
            raise UpdateError(
                "SELF_UPDATE_MODE=manual: check-only, installs are refused")
        if via == "push" and not self.config.self_update_agent_push_enabled:
            raise UpdateError(
                "agent push is disabled "
                "(set SELF_UPDATE_AGENT_PUSH_ENABLED=true to opt in)")

    # -- check / apply --------------------------------------------------
    def check(self, actor: str = "admin") -> dict[str, Any]:
        self._require_enabled()
        current = parse_version(self.current_release()["version"])
        results = {}
        for name, source in self.sources.items():
            info = source.latest()
            try:
                available = parse_version(info["version"]) > current
            except UpdateError:
                available = False
            results[name] = {
                "latest_version": info["version"],
                "update_available": available,
            }
        self._audit(actor, "update_check", {"sources": results})
        return {"current_version": self.current_release()["version"],
                "sources": results}

    def apply(self, source_name: str, actor: str = "admin") -> dict[str, Any]:
        self._require_install_allowed("apply")
        if source_name not in self.sources:
            raise UpdateError(
                f"source {source_name!r} is not configured; configured "
                f"sources: {sorted(self.sources) or 'none'} "
                "(source locations come from env only)")
        source = self.sources[source_name]
        info = source.latest()
        package = source.download(
            info, self.config.self_update_max_package_bytes)
        return self.install(package, source=source_name, actor=actor)

    def push(self, package: bytes, actor: str = "admin") -> dict[str, Any]:
        self._require_install_allowed("push")
        return self.install(package, source="agent-push", actor=actor)

    # -- install pipeline ------------------------------------------------
    def install(self, package: bytes, source: str,
                actor: str = "admin") -> dict[str, Any]:
        self._require_enabled()
        assert self._public_key is not None
        with self._lock:
            try:
                result = self._install_locked(package, source, actor)
            except UpdateError as exc:
                self._record_result(source, None, f"rejected: {exc}")
                self._audit(actor, "update_rejected",
                            {"source": source, "error": str(exc)[:200]})
                raise
            self._audit(actor, "update_applied", {
                "source": source,
                "version": result["version"],
                "commit": result["commit"],
                "package_sha256": result["package_sha256"],
            })
            return result

    def _install_locked(self, package: bytes, source: str,
                        actor: str) -> dict[str, Any]:
        manifest = verify_package(
            package, self._public_key,
            self.config.self_update_max_package_bytes)
        version, commit = manifest["version"], manifest["commit"]
        current = self.current_release()
        if parse_version(version) <= parse_version(current["version"]):
            raise UpdateError(
                f"refusing {current['version']} -> {version}: not newer "
                "(use rollback to go back)")
        release_id = f"{version}-{commit}"
        if not _SAFE_ID_RE.match(release_id):
            raise UpdateError("unsafe release id")
        releases = self.root / "releases"
        staging = self.root / f".staging-{release_id}"
        target = releases / release_id
        if staging.exists():
            shutil.rmtree(staging)
        try:
            extract_package(package, manifest, staging)
            self._compile_check(staging)
            self._version_check(staging, version)
            releases.mkdir(parents=True, exist_ok=True)
            if target.exists():
                shutil.rmtree(target)
            os.replace(staging, target)
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        self._backup_database()
        state = self._load_state()
        previous = state.get("current") or {
            "version": __version__, "commit": "image", "source": "image",
            "release_id": None,
        }
        self._swap_current(release_id)
        state["previous"] = previous
        state["current"] = {
            "version": version, "commit": commit, "source": source,
            "release_id": release_id, "installed_at": int(time.time()),
            "installed_by": actor,
        }
        state["pending"] = {
            "release_id": release_id, "version": version,
            "since": int(time.time()), "attempts": 0,
        }
        state["last_result"] = {
            "source": source, "version": version, "commit": commit,
            "result": "installed, restarting for health check",
            "at": int(time.time()),
        }
        self._save_state(state)
        self._prune_releases(keep={release_id, previous.get("release_id")})
        result = {
            "version": version, "commit": commit, "source": source,
            "package_sha256": manifest["_package_sha256"],
            "restarting": True,
        }
        # Restart after the HTTP response has had a chance to flush.
        threading.Timer(0.5, self._restart).start()
        return result

    def _compile_check(self, staging: Path) -> None:
        import compileall
        if not compileall.compile_dir(
            str(staging / "src"), quiet=2, force=True
        ):
            raise UpdateError("syntax check failed (compileall)")

    def _version_check(self, staging: Path, version: str) -> None:
        init = staging / "src" / "whatsapp_muse_task_bridge" / "__init__.py"
        if not init.is_file():
            raise UpdateError("package is missing the bridge package")
        match = re.search(
            r'__version__\s*=\s*"([^"]+)"', init.read_text(encoding="utf-8"))
        if not match or match.group(1) != version:
            raise UpdateError(
                "package __version__ does not match manifest version")

    def _backup_database(self) -> None:
        db_path = Path(self.config.db_path)
        if not db_path.is_file():
            return
        backups = self.root / "backups"
        backups.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%S")
        shutil.copy2(db_path, backups / f"bridge-{stamp}.db")
        for suffix in ("-wal", "-shm"):
            side = Path(str(db_path) + suffix)
            if side.is_file():
                shutil.copy2(side, backups / f"bridge-{stamp}.db{suffix}")
        # Keep the newest few backups only.
        files = sorted(backups.glob("bridge-*.db"))
        for old in files[:-5]:
            old.unlink(missing_ok=True)

    def _swap_current(self, release_id: str | None) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        current_link = self.root / "current"
        if release_id is None:
            current_link.unlink(missing_ok=True)
            return
        tmp_link = self.root / ".current.tmp"
        tmp_link.unlink(missing_ok=True)
        tmp_link.symlink_to(Path("releases") / release_id)
        os.replace(tmp_link, current_link)

    def _prune_releases(self, keep: set) -> None:
        releases = self.root / "releases"
        if not releases.is_dir():
            return
        for entry in releases.iterdir():
            if entry.is_dir() and entry.name not in keep:
                shutil.rmtree(entry, ignore_errors=True)

    def _record_result(self, source: str, version: str | None,
                       result: str) -> None:
        state = self._load_state()
        state["last_result"] = {
            "source": source, "version": version, "result": result,
            "at": int(time.time()),
        }
        self._save_state(state)

    # -- rollback ---------------------------------------------------------
    def rollback(self, actor: str = "admin") -> dict[str, Any]:
        self._require_enabled()
        with self._lock:
            state = self._load_state()
            previous = state.get("previous")
            if not previous:
                raise UpdateError("no previous release to roll back to")
            current = state.get("current")
            self._backup_database()
            self._swap_current(previous.get("release_id"))
            state["current"] = previous
            state["previous"] = current
            state.pop("pending", None)
            state["last_result"] = {
                "source": "rollback",
                "version": previous.get("version"),
                "result": "rolled back, restarting",
                "at": int(time.time()),
            }
            self._save_state(state)
            self._audit(actor, "update_rollback", {
                "to_version": previous.get("version"),
                "from_version": (current or {}).get("version"),
            })
            threading.Timer(0.5, self._restart).start()
            return {"version": previous.get("version"),
                    "commit": previous.get("commit"), "restarting": True}

    # -- auto mode ---------------------------------------------------------
    def start_auto_loop(self) -> None:
        if not self.config.self_update_enabled:
            return
        if self.config.self_update_mode != "auto" or not self.sources:
            return

        def loop() -> None:
            while True:
                time.sleep(self.config.self_update_auto_interval_seconds)
                try:
                    report = self.check(actor="auto-update")
                    for name, info in report["sources"].items():
                        if info["update_available"]:
                            self.apply(name, actor="auto-update")
                            return
                except Exception:
                    continue

        threading.Thread(target=loop, daemon=True,
                         name="self-update-auto").start()


def _default_restart() -> None:
    # Exit code 75 tells the wrapper to restart into the new release;
    # without a wrapper, Docker's restart policy does the same job.
    os._exit(RESTART_EXIT_CODE)
