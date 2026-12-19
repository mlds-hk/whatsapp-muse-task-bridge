# API

[繁體中文（香港）](api.zh-HK.md)

HTTP JSON API of the bridge core. The Muse adapter is one client of this
API; your own agent can be another. Gateway webhooks are inbound-only and
not part of the agent-facing surface.

> This document describes the current contract (v0.2, including opt-in self-update). If the shipped code and this
> document disagree, that is a bug in one of them — please report it with
> the version you are running. Field-level schemas should be confirmed
> against the release you deploy.

## Authentication and scopes

Every `/api/*` request requires a bearer token:

```http
Authorization: Bearer <token>
```

| Scope | Token | May |
|---|---|---|
| `read` | `READ_TOKEN` | status, pending, messages, media |
| `write` | `WRITE_TOKEN` | claim, heartbeat, handover, complete, fail, reply (text) |
| `admin` | `ADMIN_TOKEN` | allowlist, discovered IDs, cleanup, media replies (with `approved=true`), self-update status/check/apply/push/rollback |

Rules:

- Give each consumer the smallest scope it needs. A status dashboard gets
  `read`; the agent gets `write` (plus `read` if it polls); `admin` stays
  with the operator.
- An optional IP allowlist (`IP_ALLOWLIST`, empty = disabled) is
  enforced as a second layer. It complements tokens; it does not
  replace them.
- The bridge binds `127.0.0.1` by default; any non-loopback bind
  requires `ALLOW_PUBLIC_BIND=true`. It must not be exposed to the
  public internet. Reach it over loopback or a private network.
- Tokens are compared in constant time; failed auth returns `401`
  (missing/invalid token) or `403` (valid token, insufficient scope or
  source IP not allowlisted). Do not log tokens.

`GET /healthz` is unauthenticated and returns liveness only — no task,
group or configuration data. Keep it that way if you add health detail;
put detail behind `GET /api/status` with `read` scope.

## Endpoints

### Health and status

| Method | Path | Scope | Purpose |
|---|---|---|---|
| `GET` | `/healthz` | — | Liveness probe. No sensitive data. |
| `GET` | `/api/status` | read | Bridge/gateway status, queue depth, version, uptime. |

### Tasks

| Method | Path | Scope | Purpose |
|---|---|---|---|
| `GET` | `/api/pending` | read | List pending (unclaimed) tasks. |
| `POST` | `/api/pending/claim` | write | Claim one pending task; returns the task with context and attachment references. |
| `POST` | `/api/tasks/{id}/heartbeat` | write | Renew the claim lease for a task you hold. |
| `POST` | `/api/tasks/{id}/handover` | write | Return a claimed task to the pending queue. |
| `POST` | `/api/tasks/{id}/complete` | write | Mark a claimed task completed (optional summary). |
| `POST` | `/api/tasks/{id}/fail` | write | Mark a claimed task failed (optional reason). |
| `POST` | `/api/heartbeat` | write | Worker-level liveness, independent of any task. |

Claim semantics:

- Claims are exclusive and leased. If no heartbeat arrives within the
  claim timeout, the task is handed back to pending automatically.
- `handover` is the deliberate version of the same thing (shutdown,
  out-of-scope task). Prefer it over letting a lease expire.
- `complete` / `fail` are terminal. A completed task is not re-queued;
  if the group needs more work, they trigger a new task.
- Only the claiming worker should heartbeat/complete/fail its task;
  include your worker identity in requests where the schema asks for it,
  so the audit log can attribute actions. Worker names are at most
  **64 characters**.

### Messages and media

| Method | Path | Scope | Purpose |
|---|---|---|---|
| `GET` | `/api/messages` | read | Stored context for an allowlisted group, **oldest-first**, capped at the most recent `CONTEXT_LIMIT` messages (default 20, range 1–200; a `limit` query parameter may ask for fewer, never more). All messages in allowlisted groups are stored; this endpoint returns only that recent window. |
| `GET` | `/api/media` | read | Fetch an attachment referenced by a task/message. |
| `POST` | `/api/reply` | write | Send a text reply for a claimed task, into its group. Reply text is at most **16000 characters**. |
| `POST` | `/api/reply/media` | admin | Send a media reply. Requires **both** `approved=true` in the request body **and** the admin token; either alone is rejected. |

Replies are task-scoped: you reply to the group a task came from, not to
arbitrary chats. There is no general-purpose "send to any number/group"
endpoint, and adding one would change the project's risk profile — see
[adapter-development.md](adapter-development.md).

Outbound rate limiting reserves a slot atomically before sending, so
concurrent replies cannot race past the limit. Acknowledgements and
pending reminders do not count against the agent-reply limit.

### Gateway webhook (inbound)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `POST` | `/webhook/waha` | HMAC signature | Gateway events (messages, session state). |

- Signature verification with `WEBHOOK_HMAC_SECRET` is **mandatory**.
  Unsigned or badly signed events are rejected. There is no configuration
  to disable this.
- Events whose session does not match the configured session
  (`WAHA_SESSION`) are ignored.
- All messages in allowlisted groups are stored as context (including
  manually sent ones via `message.any`, which never trigger). Only a
  valid trigger (@-mention, or replying to a bridge message — always
  on, no switch) creates a task. Non-allowlisted content is not stored;
  in setup-only discovery mode only chat ID + expiry are recorded.
- This endpoint is for the gateway on your private network, not for the
  public internet.

### Admin

| Method | Path | Scope | Purpose |
|---|---|---|---|
| `POST` | `/api/admin/allowlist` | admin | Add a group to the allowlist (persisted), or `{"action": "remove"}` for a runtime-added group; env-configured groups need an env edit + restart. |
| `GET` | `/api/admin/discovered` | admin | Full discovered chat ids (discovery opt-in only) so the operator can allowlist them; status output masks ids. |
| `POST` | `/api/admin/cleanup` | admin | Delete records older than `RETENTION_DAYS` by ingest time. **Not automatic** — schedule it yourself; unscheduled, nothing is deleted. Does not delete attachment files in WAHA storage (`/app/.media`); clean those separately. |

Allowlist changes and cleanup runs are audit-logged, as are all
self-update actions below.

### Self-update (admin, opt-in, off by default)

Self-update (v0.2) is disabled unless `SELF_UPDATE_ENABLED=true`; with
it off these endpoints install nothing. Sources (GitHub / private
Gitea / agent push) and the signing public key are pinned in
environment variables only — no API call can change where updates come
from or which key they must be signed with. Packages are signed
`tar.gz` files (`manifest.json` + `manifest.json.sig`); unsigned or
wrongly signed packages are rejected, fail closed. Full guide:
[self-update.md](self-update.md).

| Method | Path | Scope | Purpose |
|---|---|---|---|
| `GET` | `/api/admin/update/status` | admin | Current version/commit, mode (`manual`/`agent`/`auto`), configured sources, previous version retained for rollback, last check/update result. |
| `POST` | `/api/admin/update/check` | admin | Check the configured source(s) for a newer signed package. Installs nothing; the only update action available in `manual` mode. |
| `POST` | `/api/admin/update/apply` | admin | Download and install from a configured source: `{"source": "github"}` or `{"source": "gitea"}`. |
| `POST` | `/api/admin/update/push` | admin | Upload a signed package directly, raw `tar.gz` body or JSON `{"package_base64": "..."}`. Requires `SELF_UPDATE_AGENT_PUSH_ENABLED=true`. |
| `POST` | `/api/admin/update/rollback` | admin | Switch back to the retained previous version and restart. |

A successful apply/push/rollback backs up the old code and database,
atomically switches the `current` symlink, and restarts the bridge
(exit code 75), so the connection may close as the process exits;
confirm via `GET /api/admin/update/status` and `GET /healthz`. If the
new version fails its health check or crash-loops, it rolls back
automatically. Self-update is remote code execution: keep the admin
token separate from day-to-day agent tokens. There is no audit
API endpoint; the audit log lives in the bridge database and is
inspected locally on the host. Removing a group
stops new tasks from it immediately; decide explicitly what
happens to its existing tasks and stored context, and honour member
requests for deletion (see [risk-and-consent.md](risk-and-consent.md)).

## Typical agent loop

```text
loop:
  GET  /api/pending                 (read)
  if a task is waiting:
    POST /api/pending/claim         (write)   -> task + context + media refs
    GET  /api/media ...             (read)    -> attachments, if needed
    ... do the work, POST /api/tasks/{id}/heartbeat while it runs ...
    POST /api/reply                 (write)   -> answer in group
    POST /api/tasks/{id}/complete   (write)
  POST /api/heartbeat               (write)   -> worker liveness
```

The Muse adapter wraps this loop with 30 / 0 / 300 timing (30s check,
0s queue-up, 300s platform fallback). Your agent should preserve the
shape — fast check, no artificial delay, independent fallback — even if
the mechanism differs.

## Errors and idempotency

- `400` malformed request; `401` missing/invalid token; `403` scope or
  IP not allowed; `404` unknown task/resource; `409` claim conflict
  (task already claimed/completed); `5xx` bridge/gateway failure.
- Treat `409` on claim as "someone else won", not as an error to retry
  blindly.
- Retries of `complete`/`fail`/`handover` should be safe to repeat for a
  task already in that state, or return `409` — confirm against your
  release and code defensively either way.
- Never retry a reply send without checking whether the first attempt
  landed; duplicate messages in a group are user-visible. When in doubt,
  check task/message state before re-sending.

## Versioning

The API is versioned with the project (see `CHANGELOG.md`). Breaking
changes are called out there with migration notes. There is currently no `/v1`
prefix; if one is introduced, old paths will be documented as
deprecated before removal.
