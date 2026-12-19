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
  messages** (fixed cap, not configurable), plus attachment references.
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
  messages, oldest-first, fixed cap. Attachments are fetched on demand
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
| Operator → admin scope | `admin` token for allowlist, discovered IDs, cleanup; media replies also need `approved=true`. |
| Group members → tasks | Allowlist + @-trigger + member consent (process, not code). |

The bridge must not be exposed to the public internet. If the agent runs
on another machine, connect over a private network and allowlist its
source IP. See [deployment.md](deployment.md).

## What is deliberately not here (v0.1)

- **Self-update.** No downloading or executing remote code. Roadmap only,
  and only with signed releases, backup and rollback.
- **Notice/announcement OCR** and **local-LLM fast replies.** Possible
  future optional modules, never core, and any automated preliminary
  reply must be labelled as such.
- **Multi-tenancy / hosted SaaS.** One operator, one bridge, their groups.
- **Bulk or marketing sending.** Out of scope by design; replies are
  task-scoped.
