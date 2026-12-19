"""Entry point: validate configuration, then serve.

Fail closed: any configuration problem exits non-zero before a socket
is opened.
"""

from __future__ import annotations

import sys

from .config import Config
from .core import BridgeService
from .server import create_server
from .store import Store
from .updater import UpdateError, UpdateManager
from .waha import WahaGateway


def main() -> int:
    try:
        config = Config.from_env()
    except ValueError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2

    store = Store(config.db_path)
    gateway = WahaGateway(
        base_url=config.waha_base_url,
        api_key=config.waha_api_key,
        session=config.waha_session,
        hmac_secret=config.webhook_hmac_secret,
        timeout=config.gateway_timeout_seconds,
        max_media_bytes=config.media_max_bytes,
    )
    service = BridgeService(config, store, gateway)
    updater = None
    if config.self_update_enabled:
        try:
            updater = UpdateManager(
                config,
                audit=lambda actor, action, detail: store.audit(
                    actor, action, detail),
            )
        except (UpdateError, OSError) as exc:
            print(f"self-update configuration error: {exc}", file=sys.stderr)
            return 2
        updater.start_auto_loop()
    server = create_server(config, service, updater)
    host, port = server.server_address[0], server.server_address[1]
    print(f"whatsapp-muse-task-bridge listening on {host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
