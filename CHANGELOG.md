# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.1] - 2026-12-25

### Fixed

- Replying to an assistant message no longer triggers a task when the
  message mentions someone else but not the bot. Mentions are now read
  from both the payload and the message body (some gateways leave the
  payload mention list empty); mentioning the bot alongside other
  people, or using the trigger keyword, still triggers.

### Changed

- Context limit is now configurable: `CONTEXT_LIMIT` (default 20,
  range 1–200; out-of-range or non-integer values refuse startup)
  caps task context and `GET /api/messages` instead of a fixed 20.
  Raising it widens the group-member consent scope.

## [0.2.0] - 2026-12-19

### Added

- Initial public snapshot preparation: documentation (English and
  繁體中文香港）, Apache-2.0 licence and NOTICE, security/contributing
  policies, and CI configuration.
- Dependabot configuration for GitHub Actions updates.
- Agent-first install: `scripts/setup.py` (generates `.env` secrets,
  never prints them), `docs/agent-install.md` in English and
  繁體中文（香港）, and a copy-paste prompt in both READMEs.
- Deployment topology documentation: bridge on your own Linux server
  or Synology NAS, agent connecting over a Tailscale private network.
- Voice documented both ways in both READMEs, with group scenarios.
- CI: Docker image build and `/healthz` smoke test on every push.

### Changed

- Documentation now states plainly that **all messages in allowlisted
  groups are stored** (agent context reads are capped at the most
  recent 20 by default), including the group-member consent template.
- Retention documented as operator-scheduled cleanup by ingest time;
  unscheduled cleanup deletes nothing, and WAHA attachment files
  (`/app/.media`) need separate pruning.
- Deployment rewritten discovery-first (temporary loopback-only WAHA
  override for QR pairing/session creation, bot ID from WAHA
  dashboard/session info, group ID via discovery, then discovery off);
  `ALLOWED_CHAT_IDS` may be empty only during discovery.
- Compose: removed non-existent `WHATSAPP_DEFAULT_SESSION`; added
  `WHATSAPP_RESTART_ALL_SESSIONS=True`, `WHATSAPP_SWAGGER_ENABLED=false`,
  `message.any` subscription (manually sent messages stored as context,
  never trigger), `/app/.media` volume, ARM image tag and WAHA API-key
  hash/plain correspondence notes.
- Behaviour aligned in docs: media replies require `approved=true`
  **and** admin token; non-loopback bind requires
  `ALLOW_PUBLIC_BIND=true`; webhooks with a non-matching session are
  ignored; rate limiting reserves atomically and ack/reminders do not
  count against the agent-reply limit; worker names ≤64 chars, reply
  text ≤16000 chars; checker wake failures retry next poll; checker /
  voice stdout never prints message content; `IP_ALLOWLIST` empty =
  disabled; reply triggering always on; `/api/messages` oldest-first;
  no audit API endpoint (local database only); backup of the bridge
  volume is the database only, not attachments.
- SECURITY.md: private vulnerability reporting as the preferred
  route, with a no-details public issue as the fallback
  private-contact route until it is enabled.
- Trademark guidance: descriptive/nominative use only, no logos, and a
  commitment to cooperate with a rename if a trademark owner asks.
- NOTICE: WAHA Plus features merged into Apache-2.0 Core since 2026.6.1.
- CI: secret scan now runs the MIT-licensed gitleaks CLI directly
  (pinned, checksum-verified download) instead of the gitleaks GitHub
  Action, avoiding its EULA/licence-key requirement; actions upgraded
  to current Node 24 majors and pinned to full-length commit SHAs.

### Added (self-update)

- **Opt-in signed self-update** (disabled by default,
  `SELF_UPDATE_ENABLED=false`). The image wrapper runs
  `SELF_UPDATE_DIR/current` (default `/data/app/current`) when present
  and the baked-in code otherwise, so the container is bootstrapped
  once and later updates swap code in place and restart via exit code
  75 — no redeploy, no `docker.sock`.
- Three update sources delivering one signed `tar.gz` package format
  (`manifest.json` with version/commit/per-file SHA-256, plus
  `manifest.json.sig`, RSA PKCS#1 v1.5 over SHA-256): GitHub releases
  (`SELF_UPDATE_GITHUB_REPO`, optional `SELF_UPDATE_GITHUB_TOKEN`),
  private Gitea (`SELF_UPDATE_GITEA_BASE_URL` /
  `SELF_UPDATE_GITEA_REPO` / read-only `SELF_UPDATE_GITEA_TOKEN`), and
  agent API push (`SELF_UPDATE_AGENT_PUSH_ENABLED`,
  `POST /api/admin/update/push`, raw `tar.gz` or JSON
  `package_base64`). Sources are pinned in environment variables only;
  the API cannot repoint them.
- Signature verification against `SELF_UPDATE_PUBLIC_KEY` /
  `SELF_UPDATE_PUBLIC_KEY_FILE`; unsigned or wrongly signed packages
  are rejected (fail closed). `scripts/sign_release.py` builds and
  signs release packages.
- Update pipeline: signature + checksum verification, staging unpack
  with path-traversal/symlink rejection, `compileall` and version
  checks, backup of old code and database, atomic `current` symlink
  switch, restart, health check with automatic rollback on failure or
  crash-loop, retained previous version, and manual rollback.
- Modes via `SELF_UPDATE_MODE`: `manual` (check only), `agent`
  (admin-API-triggered, default), `auto` (scheduled check and install
  every `SELF_UPDATE_AUTO_INTERVAL_SECONDS`, explicit opt-in).
- Admin endpoints (admin scope, audit-logged):
  `GET /api/admin/update/status`, `POST /api/admin/update/check`,
  `POST /api/admin/update/apply`, `POST /api/admin/update/push`,
  `POST /api/admin/update/rollback`.
- Documentation: new `docs/self-update.md` /
  `docs/self-update.zh-HK.md`, and README, deployment, security,
  architecture, API, adapter and SECURITY docs updated in English and
  繁體中文（香港）.

## [0.1.0] - 2026-12-19

Core + Muse adapter (first shipped together with 0.2.0).

### Added

- Task bridge core: allowlisted groups only, @-mention trigger,
  pending/claimed task lifecycle with heartbeat, claim timeout and
  handover, complete/fail terminal states.
- Bounded context and attachment references per task
  (`GET /api/messages`, `GET /api/media`).
- Scoped bearer-token auth (`read`/`write`/`admin`), optional IP
  allowlist as a second layer, mandatory webhook HMAC verification,
  default bind `127.0.0.1`.
- HTTP API: `GET /healthz`, `GET /api/status`, `GET /api/pending`,
  `GET /api/messages`, `GET /api/media`, `POST /webhook/waha`,
  `POST /api/pending/claim`,
  `POST /api/tasks/{id}/heartbeat|handover|complete|fail`,
  `POST /api/heartbeat`, `POST /api/reply`,
  `POST /api/reply/media` (admin), `POST /api/admin/cleanup`,
  `POST /api/admin/allowlist`.
- WAHA gateway adapter (gateway is replaceable; task semantics are
  gateway-independent). Shipped Compose pins
  `devlikeapro/waha:gows-2026.11.1`.
- Muse adapter with 30 / 0 / 300 timing (check interval 30s, queue up
  time 0, platform cron fallback 300s).
- Consent/audit model and retention-bounded storage with cleanup.
- Docker Compose deployment; SQLite storage; no telemetry.

### Not included

- Self-update (roadmap only; v0.1 never downloads or executes remote code).
- Announcement/notice OCR and local-LLM fast replies (possible future
  optional modules, not core).
