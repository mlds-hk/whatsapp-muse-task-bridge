# WhatsApp Muse Task Bridge

**Self-hosted task bridge that lets Muse work in allowlisted WhatsApp groups.**

Maintained by [MLDS](https://www.mlds.com.hk).

> **Unofficial; not affiliated with or endorsed by WhatsApp, Meta or Muse.**
> WhatsApp and Meta are trademarks of Meta Platforms, Inc. Muse is a
> trademark of its respective owner. See [docs/trademark.md](docs/trademark.md).

[繁體中文（香港）](README.zh-HK.md) · [Architecture](docs/architecture.md) ·
[Deployment](docs/deployment.md) · [API](docs/api.md) ·
[Security & privacy](docs/security-and-privacy.md) ·
[Risk & consent](docs/risk-and-consent.md) · [Self-update](docs/self-update.md)

---

## Why we built this — our story

- Muse is one-to-one: it talks to *me*, and my colleagues cannot join.
- Every team discussion became relay work — summaries and screenshots
  carried into WhatsApp, comments carried back, decisions split in two.
- I was the bottleneck for every round trip.

So we built the missing middle layer: a dedicated company number joins
the group as a clearly labelled AI assistant, stays silent until
@-mentioned, and turns each trigger into a **task** — claimed with
context and attachments, heartbeated, handed back if it stalls, and
answered in the group where everyone can see it. Voice works both
ways (driving, no typing), and opt-in signed self-update means nobody
sits at a computer redeploying it.

<details>
<summary>The longer story</summary>

We run a small systems-integration and AI company in Hong Kong. Muse
became part of how we work every day: discussing company decisions,
designing and rebuilding our company websites, reviewing product UI,
drafting proposals. The work was good — but it was all **one-to-one**.
Each colleague having their own Muse did not fix it either — then
there are three private conversations and still no shared one.

What we actually wanted was simple: **one WhatsApp group where the team
and Muse talk together** — colleagues ask, Muse answers in front of
everyone, decisions stay in one thread everyone can scroll back through.
WhatsApp is where our team already is; nobody needed another app.

Why could we not just do that?

- **Muse has no WhatsApp group presence.** There is no official way to
  add your Muse to a WhatsApp group.
- **The official WhatsApp Business API is built for one-to-one customer
  messaging**, not for a bot sitting in an internal team group.
- **Existing WhatsApp gateways only send and receive messages.** They do
  not know what a *task* is: if the agent is busy, asleep or crashes
  mid-job, a trigger message is just... a message. Nobody claims it,
  nobody notices it timed out, nobody hands it over.

We now run real company work this way: website rebuild decisions, logo
and naming choices, product UI reviews — discussed once, in the group,
with Muse in the room. This repo is that middle layer, cleaned up and
open-sourced so other teams can do the same.

Voice matters more than it sounds. Driving or walking, nobody wants to
type: @-mention the assistant, say what you need as a voice message,
and get a voice reply back — no screen involved. After a meeting, a
colleague drops a voice note with the details they forgot to mention,
and the agent turns it into a written decision in the same thread. And
when an explanation is long, speaking it is faster than typing it; the
group taps to listen. The bridge handles carrying the audio and
getting the format right so phones actually play it; turning speech
into text and text back into speech is the agent's side of the job.

And because the bridge itself lives on a server nobody wants to babysit,
it can also update itself: opt-in, signed self-update (v0.2) means you
bootstrap the container once and nobody has to sit at a computer
redeploying it for every release — your agent can trigger a verified
update, with backup and rollback, from wherever it already works.

</details>

## What this is — and what it is not

Most WhatsApp automation tools are *gateways*: they send and receive
messages. This project is the layer above a gateway. It turns messages in
**allowlisted groups only** into **tasks** that an agent (Muse, via the
bundled adapter) can claim, work on, heartbeat, hand over, complete or fail —
with context, attachments, consent and an audit trail.

The gateway itself is a replaceable adapter. The first release ships a
[WAHA](https://waha.devlike.pro/) adapter; WAHA is not the product, and the
task semantics do not depend on it.

This is **not**:

- an official WhatsApp, Meta or Muse product, integration or API;
- a bulk-messaging, marketing or outreach tool;
- a way to read groups you are not a member of, or to monitor people
  without their knowledge;
- a guarantee against account restriction or banning (see
  [Account risk](#account-risk-read-this-first)).

### Features (core + Muse adapter)

- **Allowlist first.** Only explicitly allowlisted groups can create tasks.
  **All messages in an allowlisted group are stored** on your server (not
  triggered or not) so a task can carry recent context; messages from
  non-allowlisted groups are not stored (discovery mode records only a
  chat ID and expiry, never content). There is no "listen to everything"
  mode — but allowlisting a group means storing its messages, so consent
  must cover that (see [docs/risk-and-consent.md](docs/risk-and-consent.md)).
- **Explicit trigger.** A task starts only when the bridge account is
  @-mentioned, or a message replies to a bridge message (reply triggering
  is always on; there is no switch to disable it). Ordinary group chatter
  never becomes a task — but in an allowlisted group it is still stored
  as context (see above).
- **Task lifecycle.** `pending → claimed → (heartbeat) → completed / failed`,
  with claim timeouts and **handover**: if a worker dies or stalls, the task
  returns to the queue instead of being silently lost.
- **Context & attachments.** All allowlisted-group messages are stored;
  when an agent reads context for a task it receives only the **most
  recent 20 messages by default** (`CONTEXT_LIMIT`, 1–200) plus references to
  attachments, fetched through the API.
- **Voice, both ways.** The agent can reply with a voice message in
  the group — the bundled `voice.py` converts audio to mono 48 kHz
  Opus `.oga` (the format phones reliably play as a voice note; needs
  `ffmpeg`) and sends it through the media API. Voice messages from
  group members arrive as attachments in the task context, so the
  agent can work from what people said, not only what they typed.
  Speech-to-text and text-to-speech themselves are the agent's job;
  the bridge carries the audio and gets the format right. See the
  [voice section of the Muse adapter README](adapters/muse/README.md#voice-voicepy).
- **Consent & audit.** Group members must know an agent is present, that
  **every message in the group is stored** on the operator's server, and
  that the agent reads the most recent 20 messages by default as task context (`CONTEXT_LIMIT`, 1–200) (see
  [docs/risk-and-consent.md](docs/risk-and-consent.md)).
  Claims, replies and admin actions are recorded in an audit log.
- **Scoped access.** Bearer tokens split into `read` / `write` / `admin`
  scopes, an optional IP allowlist as a second layer, mandatory HMAC
  verification on gateway webhooks, and a default bind of `127.0.0.1`.
- **Self-hosted.** Your server, your number, your data. SQLite storage,
  Docker Compose deployment, no telemetry, no phone-home.
- **Signed self-update (v0.2, opt-in, off by default).** Bootstrap the
  container once; afterwards update in place from a pinned GitHub or
  private-Gitea release, or a signed package pushed by your agent —
  signature and checksum verified, old code and database backed up,
  automatic rollback if the new version is unhealthy, and no
  `docker.sock`. Nobody redeploys by hand. See
  [docs/self-update.md](docs/self-update.md).

Not included: notice/announcement OCR and local-LLM fast replies (see
[Roadmap](#roadmap)). Self-update is included since v0.2 but strictly
opt-in: with `SELF_UPDATE_ENABLED=false` (the default) the bridge never
downloads or executes remote code.

## Architecture

```text
 WhatsApp group          Gateway adapter          Task bridge (this repo)        Agent
 (allowlisted)           (WAHA in v0.1)           -----------------------        -----
        |                        |                          |                      |
        |  @mention message      |                          |                      |
        |----------------------->|  POST /webhook/waha      |                      |
        |                        |  (HMAC-signed) --------->|  allowlist + trigger |
        |                        |                          |  check, create task  |
        |                        |                          |                      |
        |                        |                          |  GET /api/pending    |
        |                        |                          |<---------------------|
        |                        |                          |  POST .../claim      |
        |                        |                          |<---------------------|
        |                        |                          |  heartbeat / context |
        |                        |                          |<-------------------->|
        |  reply in group        |  gateway send API        |  POST /api/reply     |
        |<-----------------------|<-------------------------|<---------------------|
        |                        |                          |  complete / fail     |
        |                        |                          |<---------------------|
```

The bridge owns task state (SQLite), the allowlist, token scopes and the
audit log. The gateway owns the WhatsApp session. The agent owns the work.
Any of the three can be replaced without rewriting the other two.
Details: [docs/architecture.md](docs/architecture.md).

**Where it runs:** the bridge and WAHA live in Docker on a machine
you control — a Linux server, a Synology NAS (Container Manager), a
mini PC, or a VM you control. Muse runs elsewhere and connects to
the bridge API over a private network (the reference deployment uses
[Tailscale](https://tailscale.com/): Muse reaches the maintainer's
own server over their tailnet). No public IP, no port-forwarding,
nothing exposed to the internet; WAHA is never exposed at all. See
[Where it runs](docs/deployment.md#where-it-runs).

## Ask your agent to install it

Most people will not install this by hand — they will ask their AI
agent to do it. The repository is written for that:
[docs/agent-install.md](docs/agent-install.md) is a step-by-step guide
for an agent (each step with a verification, the points where it must
stop and ask you, and a troubleshooting table), and
`scripts/setup.py` generates the whole `.env` with fresh secrets in
one command. Copy this prompt to your agent:

```text
Install WhatsApp Muse Task Bridge from <repository-url> on my server.
Follow docs/agent-install.md in the repository exactly, step by step,
verifying each step. Use a dedicated WhatsApp number (I will tell you
which), never expose the bridge or WAHA to the public internet, never
send secrets through chat, and stop to ask me at every decision point
the guide marks — especially before I scan the QR code and before
allowlisting any group.
```

Prefer to do it yourself? The manual path is right below.

## Quick start

### Prerequisites

- A server or VM you control, with Docker and Docker Compose.
- A **dedicated WhatsApp number** for the bridge (strongly recommended —
  see [Account risk](#account-risk-read-this-first)). Do not use your
  personal number.
- A group whose members know an agent will be present and have agreed to it.
- Muse (for the bundled adapter), or your own agent speaking the
  [HTTP API](docs/api.md).

### 1. Configure

```sh
git clone <repository-url> whatsapp-muse-task-bridge
cd whatsapp-muse-task-bridge
cp .env.example .env   # if present; otherwise create .env from the table below
# or generate a ready .env with fresh secrets in one command:
# python3 scripts/setup.py
```

Generate long random secrets; never reuse passwords or tokens from elsewhere:

```sh
openssl rand -hex 32   # run once per secret below
```

Minimum `.env` (see [Configuration](#configuration) for the full table):

```dotenv
# API tokens, one per scope, all different
READ_TOKEN=replace-with-a-long-random-secret
WRITE_TOKEN=replace-with-a-different-long-random-secret
ADMIN_TOKEN=replace-with-a-third-long-random-secret

# Gateway (WAHA) + webhook
WAHA_API_KEY=replace-with-a-long-random-secret
WEBHOOK_HMAC_SECRET=replace-with-a-different-long-random-secret
WAHA_DASHBOARD_USERNAME=replace-me-dashboard-user
WAHA_DASHBOARD_PASSWORD=replace-with-a-long-random-password

# Chat policy. First run: leave ALLOWED_CHAT_IDS empty and set
# DISCOVERY_ENABLED=true to learn your group ID (discovery-first flow in
# docs/deployment.md), then fill it in and turn discovery off. In normal
# operation ALLOWED_CHAT_IDS must list your real group ID(s) (@g.us).
ALLOWED_CHAT_IDS=
DISCOVERY_ENABLED=true
# The bridge account's own identifier: read it from the WAHA dashboard /
# session information after pairing (the session's own "me" ID, @c.us).
BOT_IDENTIFIERS=00000000000@c.us
IP_ALLOWLIST=

# Behaviour
RETENTION_DAYS=90
CONTEXT_LIMIT=20
```

### 2. Safety check before you scan any QR code

Do this **before** linking the number — linking first and hardening later
is how bridges get abused:

- [ ] Dedicated number, not your personal or main business number.
- [ ] Every group member knows an agent is joining, that **all messages
      in the group will be stored** on your server, that the agent reads
      the most recent 20 by default as context (`CONTEXT_LIMIT`) plus attachments, and agrees.
- [ ] `ALLOWED_CHAT_IDS` contains only the groups you intend (empty only
      during the discovery-first setup, with `DISCOVERY_ENABLED=true`;
      never a placeholder or a group that has not consented).
- [ ] All tokens and the webhook HMAC secret are long, random and unique.
- [ ] Bridge binds to `127.0.0.1` (or a private interface only). It is
      **not** reachable from the public internet. If the agent runs
      elsewhere, reach it over a private network (e.g. a VPN / overlay
      network) and set `IP_ALLOWLIST` — do not port-forward it.
- [ ] WAHA's own dashboard/API is not publicly exposed either, and its
      API key is set.
- [ ] You have read [docs/risk-and-consent.md](docs/risk-and-consent.md)
      and accept the account risk.

### 3. Start

```sh
docker compose up -d
curl -s http://127.0.0.1:8787/healthz
```

Then link the dedicated number by scanning the gateway's QR code from
WhatsApp on that number's phone (*Settings → Linked devices*). WAHA
publishes no ports in the shipped Compose file; for pairing only, add a
temporary Compose override that publishes WAHA on host loopback
(`127.0.0.1`) only, create the `default` session in the WAHA dashboard,
scan the QR code, note the bridge account's own ID from the session
information for `BOT_IDENTIFIERS`, then remove the override and restart.
Next, discovery-first: with `DISCOVERY_ENABLED=true` and
`ALLOWED_CHAT_IDS` empty, send any message in the group, read the group
ID from `GET /api/admin/discovered` (admin token), put it in
`ALLOWED_CHAT_IDS`, set `DISCOVERY_ENABLED=false`, and restart. Full
steps with the override example: [docs/deployment.md](docs/deployment.md).
Then @-mention the bridge account in that group and confirm a task
appears:

```sh
curl -s -H "Authorization: Bearer $READ_TOKEN" \
  http://127.0.0.1:8787/api/pending
```

Full walkthrough, upgrades, backup and removal:
[docs/deployment.md](docs/deployment.md).

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `BRIDGE_BIND_HOST` / `BRIDGE_BIND_PORT` | `127.0.0.1` / `8787` | Bind interface/port when run directly. The shipped Compose file publishes the bridge on host loopback `127.0.0.1:8787` only, and WAHA publishes no ports at all. |
| `READ_TOKEN` | — (required) | Bearer token, `read` scope (pending/messages/media/status). |
| `WRITE_TOKEN` | — (required) | Bearer token, `write` scope (claim/heartbeat/reply/complete/fail). |
| `ADMIN_TOKEN` | — (required) | Bearer token, `admin` scope (allowlist, cleanup, media replies). |
| `IP_ALLOWLIST` | empty (= disabled) | Comma-separated source IPs/CIDRs allowed to call the API. Empty disables this layer; set it when the agent connects over a private network. Second layer, not a substitute for tokens. |
| `ALLOW_PUBLIC_BIND` | `false` | Must be `true` to bind any non-loopback address; the bridge refuses to start otherwise. The shipped Compose file sets it inside the container (host side still publishes loopback only). |
| `DISCOVERY_ENABLED` | `false` | Setup only: records chat ID + expiry (never content) for non-allowlisted chats so you can learn group IDs via `GET /api/admin/discovered`. Turn it off once `ALLOWED_CHAT_IDS` is filled in. |
| `WAHA_BASE_URL` / `WAHA_SESSION` | `http://waha:3000` / `default` | Gateway adapter endpoint and session name. |
| `WAHA_API_KEY` | — (required) | Gateway API key. |
| `WEBHOOK_HMAC_SECRET` | — (required) | Shared secret; webhook signatures are verified, unsigned webhooks are rejected. |
| `DB_PATH` | `/data/bridge.db` (Compose volume) | SQLite database path. |
| `RETENTION_DAYS` | `90` | Retention window, by the time records were stored (ingest time). Cleanup is **not automatic**: you must schedule `POST /api/admin/cleanup` yourself (cron example in [docs/deployment.md](docs/deployment.md)); without a schedule nothing is deleted. Attachment files live in WAHA storage (`/app/.media`) and need separate cleanup there. |
| `CLAIM_TIMEOUT_SECONDS` | `600` | A claimed task with no heartbeat for this long returns to the queue. |
| `ALLOWED_CHAT_IDS` / `BOT_IDENTIFIERS` | — (required) | Allowlisted chat IDs (may be empty **only** while `DISCOVERY_ENABLED=true` during first setup; required in normal operation); the bridge account's own identifier(s), from the WAHA dashboard/session info, used for @-trigger detection. |
| `TRIGGER_KEYWORDS` | empty | Optional extra trigger keywords. Empty = @-mention/reply triggers only (reply triggering is always on, no switch). |
| `CONTEXT_LIMIT` | `20` | Recent messages the agent may read as task context (1–200; out-of-range or non-integer values refuse startup). Raising it means the agent reads more group history, so member consent must cover the larger window. |
| `RATE_LIMIT_PER_HOUR` / `RATE_LIMIT_MIN_INTERVAL_SECONDS` | `60` / `2` | Outbound pacing limits. Keep them low. |
| `ACK_ENABLED` / `ACK_TEXT` | `false` / `Received - working on it.` | Optional immediate acknowledgement sent into the group when a task is created, before the agent replies. Off by default; enabling it adds one outbound message per trigger. |
| `REMINDER_ENABLED` / `REMINDER_TEXT` / `PENDING_REMINDER_SECONDS` | `false` / `Still waiting for a reply on the message above.` / `300` | Optional reminder sent when a task stays unclaimed longer than `PENDING_REMINDER_SECONDS` (30–86400). Off by default. |
| `MEDIA_MAX_BYTES` / `MAX_REQUEST_BYTES` | `16777216` (16 MiB) / `25165824` (24 MiB) | Caps for media replies and for any single API request body. `MAX_REQUEST_BYTES` must leave room for base64 media overhead or the bridge refuses to start. |
| `GATEWAY_TIMEOUT_SECONDS` | `15` | Timeout for calls to the gateway adapter (WAHA). |
| `DISCOVERY_TTL_SECONDS` | `3600` | How long a discovered chat ID stays listed during setup discovery (60–604800). |
| `SELF_UPDATE_ENABLED` / `SELF_UPDATE_MODE` | `false` / `agent` | Opt-in signed self-update (v0.2). Modes: `manual` (check only), `agent` (admin-API-triggered), `auto` (scheduled check + install). See [docs/self-update.md](docs/self-update.md). |
| `SELF_UPDATE_PUBLIC_KEY` / `SELF_UPDATE_PUBLIC_KEY_FILE` | — | RSA public key (PEM inline or file) that update packages must be signed with. Unsigned/wrongly signed packages are rejected. |
| `SELF_UPDATE_GITHUB_REPO` (+ optional `SELF_UPDATE_GITHUB_TOKEN`) | — | Pinned GitHub update source, `owner/name`. Sources are env-only; the API cannot repoint them. |
| `SELF_UPDATE_GITEA_BASE_URL` / `SELF_UPDATE_GITEA_REPO` / `SELF_UPDATE_GITEA_TOKEN` | — | Pinned private-Gitea update source; token read-only. |
| `SELF_UPDATE_AGENT_PUSH_ENABLED` | `false` | Allow your agent to push a signed update package via `POST /api/admin/update/push`. |
| `SELF_UPDATE_DIR` / `SELF_UPDATE_AUTO_INTERVAL_SECONDS` / `SELF_UPDATE_MAX_PACKAGE_BYTES` / `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS` | `/data/app` / see `.env.example` | Update directory, auto-check interval, package size cap, health-check timeout before automatic rollback. |

Environment variable names in your checkout are defined by the shipped
`.env.example` / Compose file; if they differ from this table, the shipped
files win and this table is a bug — please report it.

## Security defaults

- **Loopback by default.** The bridge binds `127.0.0.1`; binding any
  non-loopback address requires explicit `ALLOW_PUBLIC_BIND=true`.
- **Scoped bearer tokens.** `read` cannot reply; `write` cannot administer;
  `admin` is for allowlist/cleanup/media-reply only. Give each consumer the
  smallest scope it needs, and rotate tokens if one leaks.
- **IP allowlist as a second layer** on top of tokens, for deployments where
  the agent connects over a private network.
- **Webhook HMAC is mandatory.** Events from the gateway that fail signature
  verification are rejected; there is no "trust the LAN" mode.
- **Allowlist + trigger.** No group, no task. No @-mention/reply, no
  task. All messages in allowlisted groups are stored; agents read only
  the most recent 20 by default as context (`CONTEXT_LIMIT`, 1–200). Media replies require **both**
  `approved=true` in the request **and** the admin token. Outbound rate
  limiting reserves slots atomically; acknowledgements and reminders do
  not count against the agent-reply limit.
- **No telemetry; self-update is opt-in and signed.** The bridge does
  not phone home. Self-update (v0.2) is off by default; when enabled it
  only installs packages signed with your configured key, from sources
  pinned in environment variables, with backup and rollback — because
  self-update is remote code execution, treat the signing key and admin
  token accordingly. Manual, reviewable updates remain available either
  way (see [docs/self-update.md](docs/self-update.md) and
  [docs/deployment.md](docs/deployment.md)).
- **Bounded retention — if you schedule it.** `POST /api/admin/cleanup`
  deletes records older than `RETENTION_DAYS` by ingest time, but nothing
  runs it for you: schedule it (e.g. cron) or nothing is ever deleted.
  Attachment files in WAHA (`/app/.media`) are not deleted by cleanup and
  need their own process.

Threat model and hardening checklist:
[docs/security-and-privacy.md](docs/security-and-privacy.md).
Reporting a vulnerability: [SECURITY.md](SECURITY.md).

## Muse adapter

The bundled adapter connects Muse to the bridge's task queue. Its
reference timing is **30 / 0 / 300**:

| Setting | Value | Meaning |
|---|---|---|
| Check interval | `30` s | How often the checker polls `GET /api/pending`. |
| Queue up time | `0` s | A queued task wakes the agent immediately; no deliberate delay. |
| Platform Cron Job interval | `300` s | A slower platform-level fallback check, so a stalled checker cannot silently swallow tasks. |

Why three numbers: polling alone can stall (sleeping VM, crashed checker),
and a stalled checker looks exactly like "no work" — the worst failure mode
for a group waiting on a reply. The fast check gives responsive replies,
zero queue-up avoids artificial latency, and the 300-second platform
fallback bounds the worst-case silence. Heartbeats
(`POST /api/tasks/{id}/heartbeat`) plus claim timeout/handover cover the
other direction: an agent that dies mid-task does not take the task with it.

Adapter contract and how to write your own:
[docs/adapter-development.md](docs/adapter-development.md).

## Hong Kong

The project name carries no "HK" and there is no Hong Kong fork — one
codebase for everyone. Hong Kong is the *landing layer*:

- **繁體中文文件**：[README.zh-HK.md](README.zh-HK.md)，以香港中小企角度寫。
- **廣東話教學與玩法**：[muse.com.hk](https://muse.com.hk)（非官方香港 Muse
  用戶站，MLDS 營運）— Cantonese tutorials and local usage patterns for
  Hong Kong users.
- **本地部署支援**：[MLDS](https://www.mlds.com.hk) offers paid deployment, integration and support
  for Hong Kong SMEs that want this running on their own infrastructure
  without operating it themselves. See [docs/support.md](docs/support.md).

## Account risk (read this first)

This bridge talks to WhatsApp through an **unofficial gateway** (WAHA,
which automates a linked-device session). That is not an official WhatsApp
Business API integration, and it may violate WhatsApp's Terms of Service.

Consequences can include **rate limiting, temporary restriction, or
permanent banning of the number** — with or without warning, and possibly
without a useful appeal path. Low volume, human-like pacing, a dedicated
number and genuine group consent reduce risk; **nothing eliminates it, and
this project does not guarantee your account will not be restricted or
banned.** If losing the number would hurt, do not link it. If you need a
supported channel, use the official WhatsApp Business Platform instead.

Before deploying, read [docs/risk-and-consent.md](docs/risk-and-consent.md):
dedicated numbers, low-frequency operation, member consent, employer
policy, and data retention/deletion.

## Roadmap

- Additional gateway adapters behind the same task semantics.
- Optional modules (not core): announcement/notice OCR, local-LLM fast
  preliminary replies clearly labelled as such.
- ~~Self-update with signed releases, backup and rollback~~ — **done in
  v0.2** (opt-in, off by default; GitHub / private Gitea / agent-push
  sources, automatic and manual rollback). See
  [docs/self-update.md](docs/self-update.md).

Roadmap items are intentions, not commitments or dates.

## Support

Community support is best-effort via GitHub issues; there is no SLA.
Paid deployment/integration/support from MLDS is separate from the
open-source project and does not change the licence. Boundaries:
[docs/support.md](docs/support.md).

## Licence

Apache License 2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
Contributions are accepted under the same licence with a DCO sign-off;
see [CONTRIBUTING.md](CONTRIBUTING.md).

## Trademarks

WhatsApp Muse Task Bridge is an independent open-source project maintained
by MLDS. It is unofficial and not affiliated with or endorsed by WhatsApp,
Meta or Muse. All trademarks belong to their respective owners.
See [docs/trademark.md](docs/trademark.md).
