# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Initial public snapshot preparation: documentation (English and
  繁體中文香港）, Apache-2.0 licence and NOTICE, security/contributing
  policies, and CI configuration.
- Dependabot configuration for GitHub Actions updates.

### Changed

- Documentation now states plainly that **all messages in allowlisted
  groups are stored** (agent context reads are capped at the most
  recent 20), including the group-member consent template.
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
- SECURITY.md: private vulnerability reporting must be enabled by the
  maintainer when the repository is created, with a no-details public
  issue as the fallback private-contact route until then.
- Trademark guidance: descriptive/nominative use only, no logos, and a
  commitment to cooperate with a rename if a trademark owner asks.
- NOTICE: WAHA Plus features merged into Apache-2.0 Core since 2026.6.1.
- CI: secret scan now runs the MIT-licensed gitleaks CLI directly
  (pinned, checksum-verified download) instead of the gitleaks GitHub
  Action, avoiding its EULA/licence-key requirement; actions upgraded
  to current Node 24 majors and pinned to full-length commit SHAs.

## [0.1.0] - Unreleased

First release: core + Muse adapter. Not yet published; the date and the
tested gateway (WAHA) version will be recorded here at release time.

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
  `devlikeapro/waha:gows-2026.11.1`; confirm this is the tested version
  at release time and update this entry.
- Muse adapter with 30 / 0 / 300 timing (check interval 30s, queue up
  time 0, platform cron fallback 300s).
- Consent/audit model and retention-bounded storage with cleanup.
- Docker Compose deployment; SQLite storage; no telemetry.

### Not included

- Self-update (roadmap only; v0.1 never downloads or executes remote code).
- Announcement/notice OCR and local-LLM fast replies (possible future
  optional modules, not core).
