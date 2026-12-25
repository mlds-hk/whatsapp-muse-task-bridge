"""Self-update tests: signature trust, install pipeline, rollback,
modes, admin endpoints and the three package sources (mocked)."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import secrets
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from whatsapp_muse_task_bridge.config import Config
from whatsapp_muse_task_bridge.core import BridgeService
from whatsapp_muse_task_bridge.gateway import Gateway
from whatsapp_muse_task_bridge.server import create_server
from whatsapp_muse_task_bridge.store import Store
from whatsapp_muse_task_bridge.updater import (
    GitHubSource,
    GiteaSource,
    UpdateError,
    UpdateManager,
    parse_rsa_public_key,
    rsa_pkcs1v15_sign,
    rsa_pkcs1v15_verify,
    verify_package,
)

# ----------------------------------------------------------------------
# Test RSA key generation + PEM encoding (stdlib only, like production)
# ----------------------------------------------------------------------

def _is_probable_prime(n: int) -> bool:
    if n < 2:
        return False
    for small in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % small == 0:
            return n == small
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for base in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        x = pow(base, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


def _gen_prime(bits: int) -> int:
    while True:
        candidate = secrets.randbits(bits) | (1 << (bits - 1)) | 1
        if _is_probable_prime(candidate):
            return candidate


def _der_length(length: int) -> bytes:
    if length < 0x80:
        return bytes([length])
    raw = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _der(tag: int, content: bytes) -> bytes:
    return bytes([tag]) + _der_length(len(content)) + content


def _der_int(value: int) -> bytes:
    raw = value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return _der(0x02, raw)


def _pem(label: str, der: bytes) -> str:
    body = base64.encodebytes(der).decode()
    return f"-----BEGIN {label}-----\n{body}-----END {label}-----\n"


class TestKey:
    def __init__(self, bits: int = 2048) -> None:
        e = 65537
        while True:
            p, q = _gen_prime(bits // 2), _gen_prime(bits // 2)
            if p == q:
                continue
            phi = (p - 1) * (q - 1)
            if math.gcd(e, phi) != 1:
                continue
            break
        self.n, self.e = p * q, e
        self.d = pow(e, -1, phi)
        rsa_pub = _der(0x30, _der_int(self.n) + _der_int(self.e))
        algorithm = _der(0x30, bytes.fromhex("06092a864886f70d0101010500"))
        spki = _der(0x30, algorithm + _der(0x03, b"\x00" + rsa_pub))
        self.public_pem = _pem("PUBLIC KEY", spki)
        private = _der(0x30, b"".join(
            _der_int(v) for v in (0, self.n, self.e, self.d)))
        self.private_pem = _pem("RSA PRIVATE KEY", private)

    def sign(self, message: bytes) -> bytes:
        return rsa_pkcs1v15_sign(message, self.n, self.d)


_KEY = TestKey()
_OTHER_KEY = TestKey()


def build_package(version="0.2.2", commit="abc1234", key=_KEY,
                  extra_files=None, init_version=None, tamper=False):
    init = (
        '"""bridge"""\n__version__ = "%s"\n' % (init_version or version)
    ).encode()
    payload = {
        "src/whatsapp_muse_task_bridge/__init__.py": init,
        "src/whatsapp_muse_task_bridge/__main__.py": b"# entry\n",
    }
    if extra_files:
        payload.update(extra_files)
    manifest = {
        "name": "whatsapp-muse-task-bridge",
        "version": version,
        "commit": commit,
        "created_at": int(time.time()),
        "files": [
            {"path": path,
             "sha256": hashlib.sha256(data).hexdigest(),
             "size": len(data)}
            for path, data in sorted(payload.items())
        ],
    }
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode()
    signature = key.sign(manifest_bytes)
    if tamper:
        payload["src/whatsapp_muse_task_bridge/__main__.py"] = b"# evil\n"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in [("manifest.json", manifest_bytes),
                           ("manifest.json.sig", signature),
                           *sorted(payload.items())]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def make_config(tmp: str, **overrides) -> Config:
    values = dict(
        read_token="r" * 24, write_token="w" * 24, admin_token="a" * 24,
        webhook_hmac_secret="h" * 24, waha_api_key="k" * 24,
        allowed_chat_ids=("120363000000000000@g.us",),
        bot_identifiers=("10000000000@c.us",),
        db_path=str(Path(tmp) / "bridge.db"),
        self_update_enabled=True,
        self_update_dir=str(Path(tmp) / "app"),
        self_update_public_key=_KEY.public_pem,
        self_update_agent_push_enabled=True,
    )
    values.update(overrides)
    config = Config(**values)
    config.validate()
    return config


class SignatureTests(unittest.TestCase):
    def test_pem_round_trip_and_verify(self):
        modulus, exponent = parse_rsa_public_key(_KEY.public_pem)
        self.assertEqual((modulus, exponent), (_KEY.n, _KEY.e))
        signature = _KEY.sign(b"hello")
        self.assertTrue(rsa_pkcs1v15_verify(b"hello", signature,
                                            modulus, exponent))
        self.assertFalse(rsa_pkcs1v15_verify(b"hellp", signature,
                                             modulus, exponent))

    def test_wrong_key_rejected(self):
        package = build_package(key=_OTHER_KEY)
        with self.assertRaises(UpdateError):
            verify_package(package, (_KEY.n, _KEY.e), 10_000_000)

    def test_tampered_payload_rejected(self):
        package = build_package(tamper=True)
        with self.assertRaises(UpdateError):
            verify_package(package, (_KEY.n, _KEY.e), 10_000_000)

    def test_unsigned_package_rejected(self):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            data = b"{}"
            info = tarfile.TarInfo("manifest.json")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        with self.assertRaises(UpdateError):
            verify_package(buffer.getvalue(), (_KEY.n, _KEY.e), 10_000_000)

    def test_path_traversal_in_manifest_rejected(self):
        package = build_package(
            extra_files={"../escape.py": b"x"})
        with self.assertRaises(UpdateError):
            verify_package(package, (_KEY.n, _KEY.e), 10_000_000)

    def test_symlink_entry_rejected(self):
        # Manifest lists a regular file; archive carries a symlink
        # under that name instead.
        manifest = {
            "version": "0.2.2", "commit": "abc1234",
            "files": [{"path": "src/link.py",
                       "sha256": hashlib.sha256(b"x").hexdigest(),
                       "size": 1}],
        }
        manifest_bytes = json.dumps(manifest).encode()
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for name, data in [("manifest.json", manifest_bytes),
                               ("manifest.json.sig", _KEY.sign(manifest_bytes))]:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            link = tarfile.TarInfo("src/link.py")
            link.type = tarfile.SYMTYPE
            link.linkname = "/etc/passwd"
            archive.addfile(link)
        with self.assertRaises(UpdateError):
            verify_package(buffer.getvalue(), (_KEY.n, _KEY.e), 10_000_000)


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.restarts = []
        self.audits = []
        self.config = make_config(self.tmp)
        Path(self.config.db_path).write_bytes(b"fake-db")
        self.manager = UpdateManager(
            self.config,
            audit=lambda actor, action, detail: self.audits.append(
                (actor, action, detail)),
            restart=lambda: self.restarts.append(True),
        )

    def test_install_swaps_current_and_backs_up(self):
        result = self.manager.push(build_package(), actor="admin@test")
        self.assertEqual(result["version"], "0.2.2")
        root = Path(self.config.self_update_dir)
        current = root / "current"
        self.assertTrue(current.is_symlink())
        self.assertEqual(os.readlink(current), "releases/0.2.2-abc1234")
        self.assertTrue((root / "backups").is_dir())
        self.assertTrue(list((root / "backups").glob("bridge-*.db")))
        status = self.manager.status()
        self.assertEqual(status["current"]["version"], "0.2.2")
        self.assertEqual(status["current"]["source"], "agent-push")
        self.assertTrue(status["pending_health_check"])
        self.assertTrue(any(a[1] == "update_applied" for a in self.audits))
        time.sleep(0.7)
        self.assertEqual(len(self.restarts), 1)

    def test_bad_signature_never_installs(self):
        with self.assertRaises(UpdateError):
            self.manager.push(build_package(key=_OTHER_KEY))
        root = Path(self.config.self_update_dir)
        self.assertFalse((root / "current").exists())
        self.assertIn("rejected",
                      self.manager.status()["last_result"]["result"])

    def test_reinstall_same_version_refused(self):
        self.manager.push(build_package())
        with self.assertRaises(UpdateError):
            self.manager.push(build_package())

    def test_downgrade_refused(self):
        self.manager.push(build_package(version="0.3.0", commit="aaa1111"))
        with self.assertRaises(UpdateError):
            self.manager.push(build_package(version="0.2.2", commit="bbb2222"))

    def test_version_mismatch_refused(self):
        with self.assertRaises(UpdateError):
            self.manager.push(build_package(init_version="9.9.9"))

    def test_manual_rollback(self):
        self.manager.push(build_package(version="0.2.2", commit="aaa1111"))
        self.manager.push(build_package(version="0.2.9", commit="bbb2222"))
        result = self.manager.rollback(actor="admin@test")
        self.assertEqual(result["version"], "0.2.2")
        root = Path(self.config.self_update_dir)
        self.assertEqual(os.readlink(root / "current"),
                         "releases/0.2.2-aaa1111")
        self.assertTrue(any(a[1] == "update_rollback" for a in self.audits))

    def test_rollback_without_previous_refused(self):
        with self.assertRaises(UpdateError):
            self.manager.rollback()

    def test_manual_mode_refuses_install(self):
        config = make_config(self.tmp, self_update_mode="manual")
        manager = UpdateManager(config, restart=lambda: None)
        with self.assertRaises(UpdateError):
            manager.push(build_package())

    def test_push_disabled_refused(self):
        config = make_config(self.tmp, self_update_agent_push_enabled=False,
                             self_update_github_repo="o/r")
        manager = UpdateManager(config, restart=lambda: None)
        with self.assertRaises(UpdateError):
            manager.push(build_package())

    def test_disabled_refuses_everything(self):
        config = make_config(self.tmp, self_update_enabled=False)
        manager = UpdateManager(config, restart=lambda: None)
        with self.assertRaises(UpdateError):
            manager.check()
        with self.assertRaises(UpdateError):
            manager.push(build_package())


class SourceTests(unittest.TestCase):
    def _opener(self, release, package):
        calls = []

        def opener(url, headers, max_bytes=64 * 1024 * 1024):
            calls.append((url, headers))
            if url.endswith("/releases/latest"):
                return json.dumps(release).encode()
            return package

        return opener, calls

    def test_github_source(self):
        package = build_package()
        release = {"tag_name": "v0.2.2", "assets": [
            {"name": "notes.txt", "url": "https://api.example/1"},
            {"name": "bridge-0.2.2.tar.gz", "url": "https://api.example/2"},
        ]}
        opener, calls = self._opener(release, package)
        source = GitHubSource("mlds-hk/whatsapp-muse-task-bridge",
                              token="tok", opener=opener)
        info = source.latest()
        self.assertEqual(info["version"], "0.2.2")
        self.assertIn("api.github.com/repos/mlds-hk/", calls[0][0])
        self.assertEqual(source.download(info, 10_000_000), package)

    def test_gitea_source(self):
        package = build_package()
        release = {"tag_name": "v0.2.2", "assets": [
            {"name": "bridge.tar.gz",
             "browser_download_url": "https://gitea.example/dl/1"},
        ]}
        opener, calls = self._opener(release, package)
        source = GiteaSource("https://gitea.example/", "example-owner/bridge",
                             token="tok", opener=opener)
        info = source.latest()
        self.assertEqual(
            calls[0][0],
            "https://gitea.example/api/v1/repos/example-owner/bridge/releases/latest")
        self.assertEqual(source.download(info, 10_000_000), package)

    def test_apply_from_configured_source_only(self):
        tmp = tempfile.mkdtemp()
        package = build_package()
        release = {"tag_name": "v0.2.2", "assets": [
            {"name": "b.tar.gz", "url": "https://api.example/2"}]}
        opener, _ = self._opener(release, package)
        config = make_config(tmp, self_update_agent_push_enabled=False,
                             self_update_github_repo="o/r")
        manager = UpdateManager(
            config, restart=lambda: None,
            sources={"github": GitHubSource("o/r", opener=opener)})
        report = manager.check()
        self.assertTrue(report["sources"]["github"]["update_available"])
        result = manager.apply("github")
        self.assertEqual(result["source"], "github")
        with self.assertRaises(UpdateError):
            manager.apply("gitea")  # not configured


class _FakeGateway(Gateway):
    def verify_webhook(self, headers, body):
        return False

    def parse_event(self, payload):
        return None

    def send_text(self, chat_id, text):
        return {}

    def send_media(self, chat_id, data, mimetype, filename, kind, caption=""):
        return {}

    def fetch_media(self, message_id):
        return {}

    def session_status(self):
        return "WORKING"


class EndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        import dataclasses
        cls.config = dataclasses.replace(
            make_config(cls.tmp, self_update_github_repo="o/r"),
            bind_port=0)
        cls.store = Store(cls.config.db_path)
        cls.service = BridgeService(cls.config, cls.store, _FakeGateway())
        cls.manager = UpdateManager(cls.config, restart=lambda: None)
        cls.server = create_server(cls.config, cls.service, cls.manager)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.store.close()

    def _request(self, method, path, token=None, body=None,
                 content_type="application/json"):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=body)
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        if body is not None:
            request.add_header("Content-Type", content_type)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_status_requires_admin(self):
        status, _ = self._request("GET", "/api/admin/update/status",
                                  token="w" * 24)
        self.assertEqual(status, 403)
        status, payload = self._request("GET", "/api/admin/update/status",
                                        token="a" * 24)
        self.assertEqual(status, 200)
        self.assertTrue(payload["enabled"])
        self.assertNotIn("tok", json.dumps(payload).lower().replace(
            "token", ""))  # no token material in status

    def test_push_signed_package_via_api(self):
        status, payload = self._request(
            "POST", "/api/admin/update/push", token="a" * 24,
            body=build_package(version="0.2.5", commit="ccc3333"),
            content_type="application/gzip")
        self.assertEqual(status, 200)
        self.assertEqual(payload["version"], "0.2.5")

    def test_push_bad_package_rejected(self):
        status, _ = self._request(
            "POST", "/api/admin/update/push", token="a" * 24,
            body=build_package(version="0.2.6", key=_OTHER_KEY),
            content_type="application/gzip")
        self.assertEqual(status, 409)

    def test_apply_cannot_redirect_source(self):
        status, payload = self._request(
            "POST", "/api/admin/update/apply", token="a" * 24,
            body=json.dumps({"source": "github",
                             "url": "https://evil.example/x"}).encode())
        self.assertEqual(status, 409)
        self.assertIn("env only", payload["error"])


class WrapperRollbackTests(unittest.TestCase):
    """Crash-loop / unhealthy new release rolls back via wrapper logic."""

    def test_wrapper_rollback_swaps_symlink(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "wrapper", Path(__file__).resolve().parent.parent / "wrapper.py")
        wrapper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wrapper)
        tmp = Path(tempfile.mkdtemp())
        (tmp / "releases" / "0.2.2-aaa").mkdir(parents=True)
        (tmp / "releases" / "0.2.9-bbb").mkdir(parents=True)
        (tmp / "current").symlink_to("releases/0.2.9-bbb")
        wrapper.save_state(tmp, {
            "current": {"version": "0.2.9", "release_id": "0.2.9-bbb"},
            "previous": {"version": "0.2.2", "release_id": "0.2.2-aaa"},
            "pending": {"version": "0.2.9"},
        })
        self.assertTrue(wrapper.rollback(tmp, "health check timed out"))
        self.assertEqual(os.readlink(tmp / "current"), "releases/0.2.2-aaa")
        state = wrapper.load_state(tmp)
        self.assertEqual(state["current"]["version"], "0.2.2")
        self.assertNotIn("pending", state)


if __name__ == "__main__":
    unittest.main()
