# Architecture

[繁體中文（香港）](architecture.zh-HK.md)

WhatsApp Muse Task Bridge is a **task layer**, not a WhatsApp gateway.
It sits between a replaceable gateway adapter (WAHA in v0.1) and an agent
(Muse via the bundled adapter, or your own), and owns the semantics
that make group work reliable: allowlist, trigger, claim, heartbeat,
handover, context, attachments, consent and audit.

## Components

```text
┌────────────────┐   webhook (HMAC)   ┌──────────────────────────────┐
│ Gateway adapter│ ─────────────────► │ Bridge core                  │
│ (WAHA in v0.1) │ ◄───────────────── │  - allowlist + trigger gate  │
│                │   send text/media  │  - task queue + lifecycle    │
│ WhatsApp       │                    │  - context + attachments     │
│ linked-device  │                    │  - token scopes + IP allowlist│
│ session        │                    │  - audit log                 │
└────────────────┘                    │  - SQLite storage            │
                                      └──────────────┬───────────────┘
                                                     │ HTTP API (bearer)
                                      ┌──────────────▼───────────────┐
                                      │ Agent adapter                │
                                      │  - Muse adapter (30/0/300)   │
                                      │  - or your own agent         │
                                      └──────────────────────────────┘
```

### Bridge core

- Receives gateway events at `POST /webhook/waha` (HMAC-verified).
- Applies the allowlist gate before anything is stored: **all messages
  in allowlisted groups are stored** as context (including manually sent
  ones received via `message.any`, which never trigger); content from
  non-allowlisted groups is not stored (setup-only discovery records
  chat ID + expiry only). Webhooks for a non-matching session are
  ignored.
- Applies the trigger gate before work is created: the bridge account
  must be @-mentioned, or the message replies to a bridge message
  (reply triggering is always on; there is no switch).
- Creates a task whose context read is capped at the **most recent 20
  messages by default** (`CONTEXT_LIMIT`, 1–200), plus attachment references.
  The cap bounds what the agent reads, not what is stored.
- Owns task state, claim leases, heartbeats, handover, completion/failure,
  replies, retention/cleanup and the audit log.
- Persists to SQLite under the data directory. No external database,
  queue or cloud service is required.

### Gateway adapter

Translates between the bridge and a WhatsApp session: inbound events out
to the webhook, outbound text/media back in. v0.1 ships one adapter, for
WAHA. The adapter boundary is deliberately narrow so another gateway can
be added without touching task semantics — see
[adapter-development.md](adapter-development.md).

The gateway holds the WhatsApp linked-device session. Treat its storage
as credential material: whoever has it can act as that number.

### Agent adapter

Polls/claims tasks, does the work, heartbeats while working, replies
through the bridge, and completes or fails the task. The bundled Muse
adapter uses the 30 / 0 / 300 timing (check interval 30s, queue up time 0,
platform cron fallback 300s); the reasoning is in the README. Any program
that speaks [the HTTP API](api.md) can be an agent.

## Task lifecycle

```text
            trigger in allowlisted group
                        │
                        ▼
                   ┌─────────┐   claim    ┌─────────┐
                   │ pending │ ─────────► │ claimed │
                   └────▲────┘            └────┬────┘
                        │                      │
        claim timeout / │        heartbeat     │ complete
        handover        │      (renews lease)  ├────────► completed
                        └──────────────────────┤
                                               │ fail
                                               └────────► failed
```

- **pending** — waiting in `GET /api/pending`.
- **claimed** — one worker holds a lease (`POST /api/pending/claim`).
  Claims are exclusive: two workers cannot own the same task.
- **heartbeat** — `POST /api/tasks/{id}/heartbeat` renews the lease while
  work is in progress. `POST /api/heartbeat` is the worker-level liveness
  signal, separate from any single task.
- **handover** — `POST /api/tasks/{id}/handover` returns a claimed task to
  the queue deliberately (worker shutting down, task out of scope). A
  claim that simply expires (no heartbeat within the claim timeout) is
  handed over automatically. Either way the task is never silently lost.
- **completed / failed** — terminal states via
  `POST /api/tasks/{id}/complete` / `.../fail`, with an optional summary
  recorded for audit.

Replies (`POST /api/reply`, text at most 16000 characters;
`POST /api/reply/media` requiring both `approved=true` and the admin
token) are recorded against the task so the audit trail shows what was
sent, by which scope, and when. Worker names are at most 64 characters.
Outbound rate limiting reserves slots atomically; acknowledgements and
reminders do not count against the agent-reply limit.

## Data flow and minimisation

- Non-allowlisted groups and non-trigger messages do not create tasks.
  But **all messages in allowlisted groups are stored** — that is the
  context store, and consent must cover it. Storage is not a short
  rolling buffer.
- Context attached to a task is bounded on read: the most recent 20
  messages by default (`CONTEXT_LIMIT`, 1–200), oldest-first. Attachments are fetched on demand
  via `GET /api/media`; the files themselves live in WAHA storage
  (`/app/.media`), not the bridge database.
- Retention is time-bounded **only if the operator schedules cleanup**:
  `POST /api/admin/cleanup` deletes records older than the retention
  window by ingest time, and nothing runs it automatically. WAHA media
  files need separate cleanup. The audit log has no API endpoint;
  inspect it locally in the database. See
  [security-and-privacy.md](security-and-privacy.md) and
  [risk-and-consent.md](risk-and-consent.md).

## Trust boundaries

| Boundary | Protection |
|---|---|
| Gateway → bridge webhook | Mandatory HMAC signature verification; non-matching session ignored. |
| Agent → bridge API | Scoped bearer tokens (`read`/`write`/`admin`) + optional IP allowlist (empty = disabled); default bind `127.0.0.1`, non-loopback requires `ALLOW_PUBLIC_BIND=true`. |
| Bridge → gateway | Gateway API key; gateway not publicly exposed. |
| Operator → admin scope | `admin` token for allowlist, discovered IDs, cleanup, self-update check/apply/push/rollback; media replies also need `approved=true`. |
| Update source → bridge | Only if self-update is enabled: source pinned in env, RSA-signed package + per-file SHA-256 verified fail-closed, admin-scope trigger (or explicit `auto` mode), backup + rollback. |
| Group members → tasks | Allowlist + @-trigger + member consent (process, not code). |

The bridge must not be exposed to the public internet. If the agent runs
on another machine, connect over a private network and allowlist its
source IP. See [deployment.md](deployment.md).

## Self-update (v0.2, opt-in, off by default)

Self-update replaces the bridge's own code in place so the container is
bootstrapped once instead of redeployed per release. It is disabled
unless `SELF_UPDATE_ENABLED=true`; disabled, the bridge never downloads
or executes remote code.

```text
 pinned source (env only)        Bridge (admin scope, audit-logged)
 ------------------------        ---------------------------------
 GitHub release        ──┐
 private Gitea release ──┼──► verify RSA signature + per-file SHA-256
 agent push (signed    ──┘    stage (no traversal/symlink escape)
   package upload)            compileall + version check
                              back up old code + database
                              atomic `current` symlink switch
                              exit 75 ──► wrapper/Docker restart
                                            │
                              wrapper runs SELF_UPDATE_DIR/current
                              (image code if `current` is absent)
                                            │
                              healthy? ── no / crash-loop ──► auto-rollback
                                 │ yes                        to previous
                              keep previous version for manual rollback
```

- **Wrapper execution model.** The image entrypoint is a wrapper that
  runs `SELF_UPDATE_DIR/current` (default `/data/app/current`) when
  present, else the code baked into the image. An update swaps the
  `current` symlink and exits with code 75 for the wrapper/Docker
  restart policy to relaunch it. No `docker.sock`, no Docker API: the
  bridge can only replace its own code in its own data volume.
- **One package format, three sources.** GitHub releases
  (`SELF_UPDATE_GITHUB_REPO`), private Gitea
  (`SELF_UPDATE_GITEA_BASE_URL`/`SELF_UPDATE_GITEA_REPO`, read-only
  token), and agent API push (`SELF_UPDATE_AGENT_PUSH_ENABLED`) all
  deliver the same signed `tar.gz`: `manifest.json` (version, commit,
  per-file SHA-256) plus `manifest.json.sig` (RSA PKCS#1 v1.5 over
  SHA-256), verified against `SELF_UPDATE_PUBLIC_KEY` /
  `SELF_UPDATE_PUBLIC_KEY_FILE`. Unsigned or wrongly signed packages
  are rejected, fail closed.
- **Sources are env-pinned.** No API call can change where updates come
  from or which key they must be signed with; that takes an `.env` edit
  and restart on the server.
- **Modes.** `SELF_UPDATE_MODE=manual` checks only; `agent` (default)
  installs when an admin-scope API call asks; `auto` checks every
  `SELF_UPDATE_AUTO_INTERVAL_SECONDS` and installs unattended
  (explicit opt-in, highest risk).
- **Rollback is part of the pipeline**, not an afterthought: backup
  before switch, health check within
  `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS`, automatic rollback on failure
  or crash-loop, previous version retained for
  `POST /api/admin/update/rollback`.

Self-update is remote code execution by design; the threat model and
operator duties are in [self-update.md](self-update.md) and
[security-and-privacy.md](security-and-privacy.md).

## What is deliberately not here
- **Notice/announcement OCR** and **local-LLM fast replies.** Possible
  future optional modules, never core, and any automated preliminary
  reply must be labelled as such.
- **Multi-tenancy / hosted SaaS.** One operator, one bridge, their groups.
- **Bulk or marketing sending.** Out of scope by design; replies are
  task-scoped.
