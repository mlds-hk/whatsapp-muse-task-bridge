# Deployment

[繁體中文（香港）](deployment.zh-HK.md)

Self-hosted, single-operator deployment with Docker Compose. The bridge
and gateway run on infrastructure you control; nothing phones home.
The one exception is opt-in self-update (v0.2, off by default): if you
enable it, the bridge fetches signed update packages from the source
you pinned in `.env` — see [self-update.md](self-update.md).

> Read [risk-and-consent.md](risk-and-consent.md) before linking a number,
> and [security-and-privacy.md](security-and-privacy.md) before exposing
> anything beyond loopback.

## Prerequisites

- Docker with the Compose plugin.
- A dedicated WhatsApp number for the bridge (not your personal or main
  business number).
- Consent from every member of each group you will allowlist.
- Muse, or your own agent that speaks [the API](api.md).

## Where it runs

The bridge and WAHA run in Docker on a machine **you** control. The
agent (Muse, or your own) runs somewhere else and connects in over a
private network. That split is the reference deployment: the
maintainer runs the bridge in Docker on their own Linux server, and
Muse reaches the bridge API over [Tailscale](https://tailscale.com/)
— a private, encrypted network between their own devices. Nothing is
exposed to the public internet, and no public IP or port-forwarding
is needed.

```text
 WhatsApp group
      │  (WhatsApp's network; linked-device session)
      ▼
 ┌─────────────────────────────────────────────┐
 │ Your machine (Linux server / NAS / mini PC) │
 │   Docker:  WAHA ──► bridge                  │
 │   WAHA: no published ports, ever            │
 │   bridge: 127.0.0.1:8787 (loopback only)    │
 └──────────────────┬──────────────────────────┘
                    │  Tailscale private network
                    │  (encrypted, your devices only;
                    │   not the public internet)
                    ▼
              Muse / your agent
              (polls /api/pending, claims, replies)
```

### The host: your server, NAS, or spare machine

Any always-on machine you control that runs Docker works:

- a **Linux server** at home or in the office;
- a **Synology NAS** (Container Manager — see below) or another NAS
  that runs Docker Compose;
- a **mini PC or old computer** repurposed as a home server;
- a **cloud VM you control** — still keep it private-network-only;
  a public IP on the VM is not a reason to publish the bridge.

The machine needs outbound internet access (WhatsApp, and image
pulls), but **no inbound ports**: do not port-forward on the router,
and do not publish the bridge or WAHA on a public interface.

### The agent side: Tailscale in, tokens still on

The shipped Compose file publishes the bridge on host loopback
`127.0.0.1:8787` only. To let an agent on another machine reach it,
put a private network in front — Tailscale is the reference choice;
any equivalent private network (WireGuard, a site-to-site VPN) works
the same way. Two shapes:

1. **Tailscale Serve (recommended).** Run Tailscale on the host and
   expose the loopback port to your tailnet only, e.g.
   `tailscale serve --bg http://127.0.0.1:8787` (check the current
   Tailscale docs for exact syntax). Restrict it further with
   Tailscale ACLs so only the agent's device can reach it. The
   bridge itself stays loopback-only; nothing changes in Compose.
2. **Bind the private interface.** Publish the bridge port on the
   host's Tailscale/private-network address instead of loopback
   (edit the `ports:` line in your copy of `compose.yaml` to
   `"<private-network-address>:8787:8787"`), and set `IP_ALLOWLIST`
   in `.env` to the agent's source address only (e.g. its Tailscale
   address as a `/32`). For direct non-Compose runs, binding a
   non-loopback address additionally requires `ALLOW_PUBLIC_BIND=true`
   — that flag means "I know this is not loopback", not "make it
   public"; only ever bind a private-network address this way.

Either way:

- **Bearer tokens are still required.** `READ_TOKEN` / `WRITE_TOKEN`
  / `ADMIN_TOKEN` work exactly as before; the private network and
  `IP_ALLOWLIST` are a second layer, never a replacement for tokens.
  Note that behind a proxy such as Tailscale Serve the bridge may see
  a loopback source address, so `IP_ALLOWLIST` cannot tell devices
  apart there — rely on tailnet ACLs + tokens in that shape, and use
  `IP_ALLOWLIST` where the real source address is visible.
- **WAHA is never exposed** — not to the internet, not to the LAN,
  not even to the tailnet. Only the bridge talks to it, on the
  internal Docker network. The temporary loopback-only pairing
  override (below) is the single exception, removed after pairing.
- The agent only ever needs the bridge API. If something asks you to
  open a public port "so the agent can connect", the answer is no —
  fix the private network instead.

### Synology NAS notes

A Synology NAS is a perfectly good host — the bridge is just two
containers:

- Use **Container Manager**: create a project from this repo's
  `compose.yaml` (upload/paste it, with your `.env` alongside), or
  manage the same Compose file over SSH if you prefer.
- **Volumes persist**: keep the `bridge-data`, `waha-sessions` and
  `waha-media` volumes on storage you back up. Deleting the project
  must not silently delete the WhatsApp session or the database —
  check what Container Manager asks before confirming any removal.
- **Architecture**: x86 models use the shipped amd64 WAHA tag
  (`devlikeapro/waha:gows-2026.11.1`); ARM models must switch to the
  ARM tag (`devlikeapro/waha:gows-arm-2026.11.1`) in `compose.yaml`.
  Check your model's CPU before pulling.
- **Resources**: the bridge itself is small; WAHA and stored media
  are the growing part. Leave comfortable RAM headroom (avoid the
  smallest-RAM models, or a NAS already saturated with other
  containers), and watch media volume growth against your retention
  schedule. These are conservative guidelines, not measured figures.
- **Tailscale on the NAS**: install the Tailscale package from
  Package Center, join the NAS to your tailnet, and expose the
  bridge to the tailnet as above. Do **not** open ports on the
  router, and do not use DSM's external-access / port-forwarding
  helpers for the bridge or WAHA.

## Configure

```sh
git clone <repository-url> whatsapp-muse-task-bridge
cd whatsapp-muse-task-bridge
cp .env.example .env
```

Edit `.env`. Generate each secret separately (`openssl rand -hex 32`) and
never reuse a password or token from another system. The full variable
table is in the README; the security-critical ones:

- The shipped Compose file publishes the bridge on host loopback
  `127.0.0.1:8787` only and WAHA publishes no ports. Keep it that way;
  if the agent connects over a private network, put your own private
  reverse proxy in front and set `IP_ALLOWLIST` to the agent's source
  CIDR only. (`BRIDGE_BIND_HOST`/`BRIDGE_BIND_PORT` govern direct,
  non-Compose runs; default `127.0.0.1:8787`.)
- `READ_TOKEN`, `WRITE_TOKEN`, `ADMIN_TOKEN` — three
  different long random secrets.
- `WAHA_API_KEY`, `WEBHOOK_HMAC_SECRET` — long random secrets; the
  webhook HMAC is mandatory and unsigned events are rejected. WAHA also
  accepts a hashed API key on its side (`sha512:<hex digest of the key>`);
  the bridge always needs the **plain** key in `WAHA_API_KEY`. If you use
  the hashed form, set it only on the WAHA service (override its
  `WAHA_API_KEY` environment value with `sha512:...`) and keep the plain
  value in the bridge's environment — the two must correspond, i.e. the
  hash must be the SHA-512 of exactly the plain key the bridge sends.
  The shipped Compose file passes the same plain value to both, which is
  fine inside the internal network.
- `CONTEXT_LIMIT` (default `20`, range 1–200) — recent messages the
  agent may read as task context. Out-of-range or non-integer values
  refuse startup. Raising it widens what members must consent to.
- `RETENTION_DAYS` — retention window by ingest time. Cleanup is not
  automatic; you must schedule it (see Operating).
- First run only: `ALLOWED_CHAT_IDS` empty + `DISCOVERY_ENABLED=true`
  (discovery-first, below). In normal operation `ALLOWED_CHAT_IDS` must
  list the consented group ID(s) and discovery must be off.
- `IP_ALLOWLIST` empty means disabled. Binding any non-loopback address
  (direct runs) requires `ALLOW_PUBLIC_BIND=true`.
- Self-update variables (`SELF_UPDATE_*`) are optional and off by
  default; see [Upgrading](#upgrading) and
  [self-update.md](self-update.md) before setting any of them.

`.env` contains secrets: keep it out of version control, restrict file
permissions (`chmod 600 .env`), and never paste it into issues or chats.

## Pre-flight safety check (before scanning any QR code)

- [ ] Dedicated number; you accept it could be restricted or banned.
- [ ] Group members know an agent is joining, that **all messages in the
      group will be stored** on your server (agent reads the most recent
      20 by default as context, `CONTEXT_LIMIT`), and agree.
- [ ] `ALLOWED_CHAT_IDS` lists only consented groups (empty only during
      discovery-first setup); `BOT_IDENTIFIERS` is the bridge account
      itself, read from the WAHA dashboard/session information.
- [ ] All secrets long, random, unique; `.env` not committed anywhere.
- [ ] Bridge and gateway are **not** reachable from the public internet
      (no port-forwarding, no public reverse proxy without strong auth —
      and preferably no public proxy at all).
- [ ] Data directory is on storage you back up, with sane permissions.

## Start, pair (QR), and get the IDs — discovery-first

WAHA publishes no ports in the shipped Compose file, and the bridge
needs two IDs you do not have yet: the bridge account's own ID
(`BOT_IDENTIFIERS`) and the group ID (`ALLOWED_CHAT_IDS`). The order
below gets both without guessing. (An SSH tunnel cannot reach a port
Compose never published, which is why pairing uses a temporary
loopback-only override instead.)

### 1. Temporary loopback-only override for pairing

Create `compose.override.yaml` next to `compose.yaml` (do not commit
it; it is for pairing only):

```yaml
# TEMPORARY, pairing only: publish WAHA on host loopback only.
services:
  waha:
    ports:
      - "127.0.0.1:3000:3000"
```

```sh
docker compose config      # validate the Compose file renders
docker compose up -d waha  # WAHA first; the bridge needs BOT_IDENTIFIERS
```

Open `http://127.0.0.1:3000` and log in to the WAHA dashboard with
`WAHA_DASHBOARD_USERNAME` / `WAHA_DASHBOARD_PASSWORD`. If you administer
a remote server, reach that loopback port through your usual private
access (e.g. SSH local port forwarding to the server's `127.0.0.1:3000`,
which works precisely because the override publishes it on loopback).

### 2. Create the session and scan the QR code

WAHA does not auto-create a session from an environment variable; create
it explicitly, named to match `WAHA_SESSION` (default `default`):

- Dashboard: create/start a session named `default`, then scan the QR
  code it shows from WhatsApp on the dedicated number's phone
  (*Settings → Linked devices → Link a device*); or
- API, while the override is up:

  ```sh
  curl -s -X POST http://127.0.0.1:3000/api/sessions \
    -H "X-Api-Key: $WAHA_API_KEY" -H "Content-Type: application/json" \
    -d '{"name": "default", "start": true}'
  ```

  then fetch/scan the QR via the dashboard as above.

The shipped Compose sets `WHATSAPP_RESTART_ALL_SESSIONS=True`, so the
session restarts with the container afterwards; session data persists
in the `waha-sessions` volume (`/app/.sessions`) and media in
`waha-media` (`/app/.media`). Keep the phone online and charged;
linked-device sessions can expire and need re-linking (repeat this
section).

### 3. Read the bot ID, remove the override, restart

In the dashboard's session information for `default`, read the
session's own account ID (the "me" ID, ending `@c.us`; a LID may also be
shown). Put it in `.env` as `BOT_IDENTIFIERS` (comma-separated if you
list both). Then remove the pairing access and restart everything:

```sh
rm compose.override.yaml
docker compose up -d       # recreates WAHA with no published ports
docker compose ps
curl -s http://127.0.0.1:8787/healthz
```

Verify WAHA is no longer reachable on `127.0.0.1:3000` from the host.

### 4. Discovery: learn the group ID

With `DISCOVERY_ENABLED=true` and `ALLOWED_CHAT_IDS` empty in `.env`
(the bridge refuses to start with an empty allowlist unless discovery
is on), add the bridge number to the consented group and send any
message in it. Discovery records only the chat ID and an expiry — never
message content. Then:

```sh
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" \
  http://127.0.0.1:8787/api/admin/discovered
```

Put the group ID (`...@g.us`) into `ALLOWED_CHAT_IDS`, set
`DISCOVERY_ENABLED=false`, and restart (`docker compose up -d`). From
now on **all messages in that group are stored**; the agent reads the
most recent 20 by default as task context (`CONTEXT_LIMIT`, 1–200). In normal operation the allowlist must
be filled in and discovery off — discovery is a setup tool, not a mode
to run in.

> WAHA version note: the shipped Compose file pins
> `devlikeapro/waha:gows-2026.11.1` (amd64). On ARM64 hosts use the ARM
> tag instead: change the image to
> `devlikeapro/waha:gows-arm-2026.11.1`. Keep the pin, check WAHA
> release notes before changing it, and verify any new combination in a
> throwaway group first.
>
> The Compose file subscribes WAHA to `message`, `message.any` and
> `session.status` events. `message.any` includes messages the bridge
> account sends manually from the phone; those are stored as context in
> allowlisted groups (so the agent can see what a human already said)
> but never trigger tasks.

## Allowlist a group and smoke-test

1. Add the bridge number to the group; tell members it is an agent
   operated by you, that all group messages are stored, and confirm
   consent again in the group itself.
2. Confirm the group ID is in `ALLOWED_CHAT_IDS` in `.env` and
   `DISCOVERY_ENABLED=false` (restart to apply), or add it via
   `POST /api/admin/allowlist` (admin token) — see [api.md](api.md).
3. @-mention the bridge account with a trivial request (replying to a
   bridge message also triggers; that is always on).
4. Confirm the task appears in `GET /api/pending`, your agent claims it,
   replies in-group, and the task completes. Stored context is visible
   via `GET /api/messages`; the audit log has no API endpoint — inspect
   it locally in the bridge database on the host.
5. Test the failure path once: claim a task and let it time out; confirm
   it returns to pending (handover) instead of disappearing.

## Muse adapter timing (30 / 0 / 300)

- **Check interval: 30s** — checker polls `GET /api/pending`.
- **Queue up time: 0s** — queued work wakes the agent immediately.
- **Platform Cron Job interval: 300s** — independent fallback check so a
  stalled checker cannot silently swallow tasks.

If you run a different agent, keep the same shape: a fast check, no
artificial queue delay, and an independent slower fallback. A single
poller with no fallback fails silently, which is the worst outcome for a
group waiting on a reply.

## Operating

- **Logs:** `docker compose logs -f` for bridge and gateway. Logs may
  contain message metadata; treat them as sensitive and rotate them.
- **Cleanup / retention:** `RETENTION_DAYS` alone deletes nothing.
  Cleanup is an admin endpoint **you must schedule**; if you never call
  it, records are kept forever. It deletes by ingest time (when records
  were stored), not sender timestamps. Example daily cron on the host
  (keep the admin token in a `600`-mode file, not in the crontab):

  ```cron
  17 3 * * *  curl -fsS -X POST -H "Authorization: Bearer $(cat ~/.config/bridge-admin-token)" http://127.0.0.1:8787/api/admin/cleanup
  ```

  Attachment files live in WAHA's `/app/.media` volume and are **not**
  deleted by bridge cleanup; prune that volume on the same schedule
  (e.g. delete files older than your retention window), and verify old
  attachments actually delete.
- **Token rotation:** change the token in `.env`, restart the bridge,
  update the consumer. Rotate immediately if a token may have leaked.
  The same applies to the self-update source tokens
  (`SELF_UPDATE_GITHUB_TOKEN`, `SELF_UPDATE_GITEA_TOKEN` — keep them
  read-only); the signing **private** key never lives on this server,
  only the public key does.
- **Allowlist hygiene:** remove groups that no longer consent or no longer
  need the agent. Consent is revocable; removal must be prompt.

## Backup

Back up, at minimum:

- the bridge data volume (`bridge-data`): the SQLite database only —
  it does **not** contain attachment files;
- the WAHA media volume (`waha-media`, `/app/.media`) if you need the
  attachment files themselves; and
- the gateway session storage (`waha-sessions`, `/app/.sessions`; this
  is credential material — encrypt backups, restrict access, never
  commit to git).

Stop the containers or use SQLite's online backup for a consistent copy.
Test a restore before you need it. A backup of the gateway session is
effectively a copy of the linked device; protect it accordingly.

## Upgrading

Two ways, your choice. **Manual** (always available, and the only way
while self-update is off): upgrade reviewably yourself. **Self-update**
(v0.2, opt-in, off by default): bootstrap once, then install signed
packages in place without redeploying.

### Manual upgrade

```sh
git fetch && git log --oneline HEAD..origin/main   # read what changed
# back up first (above)
git pull
docker compose pull
docker compose up -d
curl -s http://127.0.0.1:8787/healthz
```

Check `CHANGELOG.md` for breaking changes and migration notes before
upgrading, and re-run the smoke test in a throwaway group if the gateway
or task lifecycle changed. Deploying a fresh image also resets the
bridge to the image's baked-in code if `SELF_UPDATE_DIR/current` is
absent (for example after wiping the data volume); the wrapper prefers
`current` when it exists.

### Opt-in signed self-update (v0.2)

With self-update enabled, the image wrapper runs
`SELF_UPDATE_DIR/current` (default `/data/app/current`) when present
and the image code otherwise. An update verifies the package signature
and checksums, stages and sanity-checks the new code, backs up the old
code and database, atomically switches the `current` symlink, and
exits with code 75 so Docker restarts it on the new code — no
`docker.sock`, no redeploy. If the new version fails its health check
or crash-loops it rolls back automatically; the previous version is
retained for manual rollback.

Enable it in `.env` (full guide, signing steps and troubleshooting:
[self-update.md](self-update.md)):

| Variable | Default | Purpose |
|---|---|---|
| `SELF_UPDATE_ENABLED` | `false` | Master switch; off = never downloads or installs. |
| `SELF_UPDATE_MODE` | `agent` | `manual` check-only / `agent` API-triggered / `auto` scheduled install. |
| `SELF_UPDATE_PUBLIC_KEY` / `SELF_UPDATE_PUBLIC_KEY_FILE` | — | RSA public key update packages must be signed with. |
| `SELF_UPDATE_GITHUB_REPO` (+ optional `SELF_UPDATE_GITHUB_TOKEN`) | — | Pinned GitHub source (`owner/name`). |
| `SELF_UPDATE_GITEA_BASE_URL` / `SELF_UPDATE_GITEA_REPO` / `SELF_UPDATE_GITEA_TOKEN` | — | Pinned private-Gitea source; read-only token. |
| `SELF_UPDATE_AGENT_PUSH_ENABLED` | `false` | Allow signed packages pushed via the admin API. |
| `SELF_UPDATE_DIR` | `/data/app` | Versions, `current` symlink, staging, backups (persistent volume). |
| `SELF_UPDATE_AUTO_INTERVAL_SECONDS` / `SELF_UPDATE_MAX_PACKAGE_BYTES` / `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS` | see `.env.example` | Auto-check interval, package size cap, health timeout before rollback. |

Enabling steps, in order:

1. Generate a dedicated RSA 3072+ signing key pair **off** this server
   (`openssl genpkey` example in [self-update.md](self-update.md));
   private key stays off-server, public key goes on the server.
2. Set the public key and exactly the source(s) you want in `.env`.
   Sources are env-pinned only — no API call can repoint them.
3. Set `SELF_UPDATE_ENABLED=true`, start with `SELF_UPDATE_MODE=manual`
   or `agent`, and restart once (the bootstrap).
4. Verify `GET /api/admin/update/status` and
   `POST /api/admin/update/check` before the first apply; keep the
   admin token separate from day-to-day agent tokens.

Self-update is remote code execution by design: read the risk section
of [self-update.md](self-update.md) before enabling, and think twice
before `auto` mode.

## Removal / decommissioning

1. Tell group members the agent is leaving; remove the number from groups.
2. Unlink the device in WhatsApp (*Settings → Linked devices*) and delete
   the gateway session storage.
3. `docker compose down -v` (removes the bridge database, WAHA sessions
   and WAHA media volumes), then delete any remaining data and backups
   according to your retention commitments to group members.
4. Revoke/rotate any tokens that were shared with other systems.

Deleting the bridge does not delete messages already sent to groups;
coordinate with group members if content must be removed there too.
