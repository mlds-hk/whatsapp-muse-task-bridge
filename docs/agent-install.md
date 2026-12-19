# Agent install guide

[繁體中文（香港）](agent-install.zh-HK.md)

This page is written for an **AI agent** installing WhatsApp Muse Task
Bridge on behalf of its owner. Follow it in order. Every step has a
verification and an expected result; if a result does not match, stop
and use the [troubleshooting table](#troubleshooting) instead of
guessing. Human-facing background: [deployment.md](deployment.md),
[risk-and-consent.md](risk-and-consent.md),
[security-and-privacy.md](security-and-privacy.md).

## Hard rules (never break these)

1. **Secrets never travel through chat.** Do not ask the owner to paste
   tokens, passwords, or the `.env` file, and never print secret values
   in your replies, logs, or commits. Generate secrets on the host with
   `scripts/setup.py`; read them from `.env` on the host only when a
   command needs one (e.g. `Authorization: Bearer $ADMIN_TOKEN` after
   sourcing the file locally).
2. **Never expose the bridge or WAHA to the public internet.** No
   port-forwarding, no public reverse proxy, no `0.0.0.0` host
   publishing. The shipped Compose file publishes the bridge on host
   loopback `127.0.0.1:8787` only and WAHA on no ports; keep it that
   way. The only exception is the temporary loopback-only pairing
   override in step 4, removed immediately after pairing.
3. **Stop and ask the owner** at every 🛑 point below. These are the
   owner's decisions, not yours: which number to dedicate, scanning the
   QR code, group consent, which groups to allowlist, and any change
   to network exposure.
4. **Dedicated number only.** Never link the owner's personal or main
   business number. The linked-device gateway is unofficial; the number
   can be restricted or banned. The owner must accept that risk first.
5. **Consent before allowlisting.** All messages in an allowlisted group
   are stored on the host (the agent reads the most recent 20 by default as
   context, `CONTEXT_LIMIT` 1–200). Only allowlist groups whose members know an agent is
   present, know messages are stored, and agree.
6. Do not commit `.env`, `compose.override.yaml`, session data, or
   backups to any repository.

## Step 0 — Confirm the decisions 🛑

Ask the owner, and wait for answers:

- Which **dedicated** WhatsApp number will the bridge use? (Not their
  personal/main business number; they accept the ban risk.)
- Which group(s) will be allowlisted, and have all members consented to
  an agent being present and all group messages being stored?
- Where will it run — a Linux server, a Synology NAS (Container
  Manager), a mini PC, or a VM they control? (See
  [deployment.md](deployment.md#where-it-runs).) On a NAS, confirm the
  model/CPU architecture (x86 vs ARM decides the WAHA image tag) and
  that the volumes will sit on backed-up storage.
- How will you (the agent) reach the bridge API? The reference shape
  is a private network — Tailscale between the host and the agent's
  machine, exposing only the bridge's loopback port to the tailnet.
  Confirm the host is (or will be) on the owner's tailnet/private
  network, and that they agree it stays loopback/private-network
  only, never public. Never propose opening a public port instead;
  if there is no private-network path, stop and ask.

Expected: explicit answers to all of the above. If any is undecided,
stop here.

## Step 1 — Check prerequisites

```sh
docker --version
docker compose version
git --version
python3 --version   # 3.11+ for scripts/setup.py
```

Expected: all four print versions. If Docker or the Compose plugin is
missing, ask the owner to install it (or install it yourself only if
the owner has authorised host changes), then re-check.

## Step 2 — Clone and generate configuration

```sh
git clone <repository-url> whatsapp-muse-task-bridge
cd whatsapp-muse-task-bridge
python3 scripts/setup.py
```

`setup.py` generates every secret (`READ_TOKEN`, `WRITE_TOKEN`,
`ADMIN_TOKEN`, `WEBHOOK_HMAC_SECRET`, `WAHA_API_KEY`, dashboard
username/password) with the `secrets` module, writes `.env` with mode
600, defaults to discovery-first (`ALLOWED_CHAT_IDS` empty,
`DISCOVERY_ENABLED=true`), reports whether Docker/Compose exist, and
prints next steps without printing any secret. It refuses to overwrite
an existing `.env` unless you pass `--force` (which backs the old file
up first). If the owner already knows the IDs, you may pass
`--bot-identifiers` and/or `--allowed-chat-ids` (discovery then
defaults off).

Verify:

```sh
ls -l .env            # permissions -rw------- (600)
grep -c replace .env  # expected: 0 (no placeholder secrets)
```

## Step 3 — Pre-flight safety check

Confirm each item; if any fails, fix it or stop and ask:

- [ ] Dedicated number chosen; owner accepts restriction/ban risk.
- [ ] Group consent confirmed (agent present, all messages stored).
- [ ] `.env` mode 600, not committed anywhere, no placeholder secrets.
- [ ] Nothing will be published beyond host loopback.
- [ ] `BOT_IDENTIFIERS` is still the placeholder
      `00000000000@c.us` — that is expected now; you replace it in
      step 5 before the bridge starts.

## Step 4 — Start WAHA and pair (QR) 🛑

WAHA publishes no ports in the shipped Compose file, so pairing uses a
temporary loopback-only override. Create `compose.override.yaml` next
to `compose.yaml` (never commit it):

```yaml
# TEMPORARY, pairing only: publish WAHA on host loopback only.
services:
  waha:
    ports:
      - "127.0.0.1:3000:3000"
```

```sh
docker compose config      # validate; expected: renders without error
docker compose up -d waha  # WAHA first; bridge needs BOT_IDENTIFIERS
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000
```

Expected: Compose renders, the `waha` container is up
(`docker compose ps`), and the dashboard answers on loopback. On ARM64
hosts, first change the WAHA image in `compose.yaml` to
`devlikeapro/waha:gows-arm-2026.11.1`.

Then create the session named to match `WAHA_SESSION` (default
`default`) — in the dashboard at `http://127.0.0.1:3000` (log in with
`WAHA_DASHBOARD_USERNAME` / `WAHA_DASHBOARD_PASSWORD` from `.env`; if
the host is remote, reach loopback via SSH local port forwarding), or
via API while the override is up:

```sh
set -a; . ./.env; set +a
curl -s -X POST http://127.0.0.1:3000/api/sessions \
  -H "X-Api-Key: $WAHA_API_KEY" -H "Content-Type: application/json" \
  -d '{"name": "default", "start": true}'
```

🛑 **Stop: the owner scans the QR code** from WhatsApp on the dedicated
number's phone (*Settings → Linked devices → Link a device*). You
cannot do this step. Wait until the session shows as working/connected
in the dashboard.

## Step 5 — Record the bot ID, remove the override, start everything

In the dashboard's session information for `default`, read the
session's own account ID (the "me" ID, ending `@c.us`; a LID may also
be shown). Write it into `.env` as `BOT_IDENTIFIERS` (comma-separated
if you list both) — edit the file on the host; do not send the value
through chat unless the owner asks. Then:

```sh
rm compose.override.yaml
docker compose up -d
docker compose ps
curl -s http://127.0.0.1:8787/healthz
curl -s -o /dev/null -w '%{http_code}\n' --max-time 3 http://127.0.0.1:3000 || echo "WAHA not reachable (expected)"
```

Expected: both containers up, `/healthz` returns a healthy response,
and WAHA is **no longer reachable** on `127.0.0.1:3000` from the host.
If `/healthz` fails, check `docker compose logs bridge` against the
troubleshooting table.

## Step 6 — Discovery: learn the group ID 🛑

With `DISCOVERY_ENABLED=true` and `ALLOWED_CHAT_IDS` empty (the bridge
refuses to start with an empty allowlist unless discovery is on):

1. 🛑 Owner adds the bridge number to the consented group and confirms
   consent in the group itself.
2. Anyone sends any message in the group. Discovery records only the
   chat ID and an expiry — never message content.
3. Read the discovered ID:

   ```sh
   set -a; . ./.env; set +a
   curl -s -H "Authorization: Bearer $ADMIN_TOKEN" \
     http://127.0.0.1:8787/api/admin/discovered
   ```

4. 🛑 Confirm with the owner that the discovered group ID (`...@g.us`)
   is exactly the consented group. Then put it in `ALLOWED_CHAT_IDS`
   in `.env`, set `DISCOVERY_ENABLED=false`, and restart:

   ```sh
   docker compose up -d
   curl -s http://127.0.0.1:8787/healthz
   ```

Expected: healthy after restart, discovery off. From now on **all
messages in that group are stored**. Never leave discovery on as a
running mode.

(If the owner gave you the group ID up front and you passed
`--allowed-chat-ids` to `setup.py`, skip discovery; still confirm
consent and that the ID matches the intended group.)

## Step 7 — Smoke test 🛑

1. 🛑 Owner (or a consenting member) @-mentions the bridge account in
   the group with a trivial request. Replying to a bridge message also
   triggers; that is always on.
2. Confirm the task appears:

   ```sh
   set -a; . ./.env; set +a
   curl -s -H "Authorization: Bearer $READ_TOKEN" \
     http://127.0.0.1:8787/api/pending
   ```

3. Claim it, reply in-group, and complete it through the API
   ([api.md](api.md)); confirm the reply lands in the group.
4. Test the failure path once: claim a task and let it time out;
   confirm it returns to pending (handover) instead of disappearing.

Expected: task created → claimed → replied → completed, and the
timeout path returns the task to pending.

## Step 8 — Verify private-network access 🛑

The bridge must be reachable by the agent over the private network —
and by nobody else. From the agent's side of the private network
(not from the host's loopback, and never via a public address):

```sh
curl -s http://<private-network-address>:8787/healthz
curl -s -H "Authorization: Bearer $READ_TOKEN" \
  http://<private-network-address>:8787/api/pending
```

(With Tailscale Serve the address is the host's tailnet name/HTTPS
endpoint instead; use the form the owner set up in step 0. Read the
token from the host's `.env` or your own secret store — never ask
the owner to paste it in chat.)

Expected: `/healthz` answers OK and `/api/pending` returns the queue
(possibly empty) with the read token, and `401` without one. Also
confirm the negative space: WAHA answers on no address at all
outside the Docker network, and the bridge does not answer on any
public address. If the agent cannot reach the bridge, fix the
private network (Tailscale ACLs, Serve config, `IP_ALLOWLIST`) with
the owner — 🛑 never "fix" it by publishing a public port,
port-forwarding, or disabling tokens.

## Step 9 — Hand over

- Schedule retention cleanup: `RETENTION_DAYS` alone deletes nothing.
  Set up the daily `POST /api/admin/cleanup` cron from
  [deployment.md](deployment.md#operating) (admin token in a 600-mode
  file, not in the crontab), and prune WAHA's media volume on the same
  schedule.
- If you are the Muse adapter, set up the 30/0/300 timing
  (check interval 30s, queue up time 0, Platform Cron Job interval
  300s) — see [deployment.md](deployment.md#muse-adapter-timing-30--0--300)
  and `adapters/muse/`.
- Self-update stays **off** unless the owner explicitly opts in after
  reading [self-update.md](self-update.md). Do not enable it as part
  of installation.
- Report to the owner (format below). Never include secret values.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `setup.py` refuses to overwrite `.env` | `.env` already exists | Inspect it; re-run with `--force` only if the owner agrees (old file is backed up) |
| `docker: command not found` / compose missing | Docker not installed | Owner installs Docker + Compose plugin; re-check step 1 |
| Compose fails with `set READ_TOKEN in .env` (etc.) | `.env` missing/incomplete | Re-run `python3 scripts/setup.py` (or fill the named variable) |
| Bridge container exits / `/healthz` fails | Placeholder secret, empty allowlist with discovery off, or `BOT_IDENTIFIERS` still placeholder/missing | `docker compose logs bridge`; fix the named setting in `.env`; `docker compose up -d` |
| Dashboard unreachable on `127.0.0.1:3000` | Override missing, or WAHA not started | Recreate the temporary override (step 4), `docker compose up -d waha`; remove the override after pairing |
| QR code never connects / session drops | Phone offline, wrong number, session expired | Owner re-scans (step 4); keep the phone online and charged |
| `/api/admin/discovered` is empty | No message sent yet, discovery off, or bridge not receiving webhooks | Send a message in the group; confirm `DISCOVERY_ENABLED=true`; check `docker compose logs` |
| @-mention creates no task | Group not allowlisted, discovery still on, wrong `BOT_IDENTIFIERS`, or member @-mentioned a different account | Verify `ALLOWED_CHAT_IDS`/`DISCOVERY_ENABLED=false`, bot ID matches the session "me" ID, restart |
| `401` from the API | Wrong token scope (read vs admin) or stale token after rotation | Use `READ_TOKEN` for reads, `ADMIN_TOKEN` for admin endpoints; re-source `.env` |
| WAHA reachable from LAN/internet | Override left in place or ports edited | Remove `compose.override.yaml`, `docker compose up -d`, re-verify step 5 |

If the symptom is not in this table, stop, collect
`docker compose ps` and the relevant log lines (redact any secrets),
and ask the owner — do not improvise network exposure or disable
authentication to "make it work".

## Report format (send this to the owner)

```text
WhatsApp Muse Task Bridge installed.
- Host: <where it runs>; bridge on 127.0.0.1:8787 only, WAHA unpublished.
- Number linked: dedicated number, session "default" connected.
- Allowlisted group(s): <group name(s)>; discovery off.
- Smoke test: @-mention task claimed, replied in-group, completed;
  timeout handover verified.
- Retention cleanup cron: <scheduled / not yet — owner decision>.
- Self-update: off (opt-in only).
- Secrets: generated on-host in .env (mode 600), never sent via chat.
- Anything needing the owner: <list, or "nothing">.
```
