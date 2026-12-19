# Security and privacy

[繁體中文（香港）](security-and-privacy.zh-HK.md)

This bridge holds three kinds of sensitive material: a WhatsApp
linked-device session (effectively the number itself), group message
content and attachments, and API tokens. This document states the threat
model, the defaults, and what remains the operator's responsibility.

## Threat model

In scope — the design defends against:

- **Unauthorised task injection**: someone who is not in an allowlisted
  group, or who does not trigger the bridge, creating work or reading
  context. Defences: allowlist + @/reply-trigger gate (reply triggering
  is always on), webhook HMAC, and ignoring webhooks whose session does
  not match the configured session.
- **Unauthorised API access**: reading pending tasks/context, replying as
  the bridge, or administering the allowlist without credentials.
  Defences: scoped bearer tokens, IP allowlist, loopback bind.
- **Privilege escalation between consumers**: a read-only dashboard
  replying in groups, or the agent administering the allowlist.
  Defences: `read` / `write` / `admin` scope separation; media replies
  require both `approved=true` and the admin scope.
- **Silent task loss**: worker or checker death swallowing group requests.
  Defences: claim leases, heartbeat, timeout handover, 30/0/300 adapter
  timing with an independent fallback check.
- **Malicious or substituted update code** (only relevant if you enable
  opt-in self-update, v0.2): someone getting the bridge to install code
  they chose. Defences: self-update off by default; packages must carry
  a valid RSA signature from your configured public key plus per-file
  SHA-256 checksums (unsigned/wrongly signed rejected, fail closed);
  sources pinned in environment variables only — the API cannot repoint
  them; update endpoints require the `admin` scope and are audit-logged;
  staging rejects path traversal/symlink escapes; old code and database
  are backed up, with automatic rollback on failed health check or
  crash-loop and manual rollback to the retained previous version. See
  [self-update.md](self-update.md).
- **Data over-retention**: group content kept forever "just in case".
  Note all messages in allowlisted groups are stored; the bound is on
  what the agent reads (most recent 20 by default, `CONTEXT_LIMIT` 1–200), not on what is stored.
  Defences: retention window plus a cleanup endpoint **the operator
  must schedule** — unscheduled, nothing is deleted.

Out of scope — the design cannot defend against:

- **A compromised signing private key, admin token, or release
  source**, if self-update is enabled. Self-update is remote code
  execution by design: whoever holds the private key (or can publish a
  validly signed package to your pinned source, or holds the admin
  token in `agent`/`auto` operation) can run code in the bridge
  container. Keep the private key off the bridge server, the admin
  token separate from day-to-day agent tokens, source tokens read-only,
  and think twice before `auto` mode, which removes the per-release
  decision. See [self-update.md](self-update.md#risks-and-hardening).
- **A compromised host.** If an attacker owns the machine running the
  bridge/gateway, they own the session, the database and the tokens.
  Harden the host; this project is not a substitute.
- **A malicious or careless operator.** The operator can read stored
  content and send as the bridge number. Consent, policy and audit are
  mitigations, not prevention. See [risk-and-consent.md](risk-and-consent.md).
- **WhatsApp/Meta platform action**, including restriction or banning of
  the number, and changes that break unofficial gateways.
- **Group members forwarding content** the agent produced, or screenshots
  of the group. Assume anything in a group can leave the group.
- **The agent's own behaviour** (what Muse or your agent does with task
  context, including sending it to a model provider). That is governed by
  the agent/provider you choose — read their data terms, and tell group
  members where task context goes.

## Security defaults

| Control | Default | Notes |
|---|---|---|
| Bind address | `127.0.0.1:8787` | Compose publishes host loopback only; WAHA publishes no ports. Never public. |
| API auth | Scoped bearer tokens | `read`/`write`/`admin`, distinct secrets. |
| IP allowlist | Empty = disabled | Set `IP_ALLOWLIST` to enable; second layer on top of tokens. |
| Non-loopback bind | Refused | Any non-loopback bind requires explicit `ALLOW_PUBLIC_BIND=true`. |
| Webhook auth | HMAC, mandatory | No unsigned mode, no "trust the LAN". |
| Group access | Allowlist, starts empty | No listen-to-everything mode. |
| Trigger | @-mention or reply (always on, no switch) | Ordinary chatter creates no tasks, but is stored as context in allowlisted groups. |
| Media replies | `approved=true` **and** admin scope | Files out need an explicit operator decision. |
| Retention | Time-bounded, operator-scheduled | Cleanup deletes beyond the window by ingest time; you must schedule it. Attachment files in WAHA (`/app/.media`) need separate cleanup. |
| Telemetry | None | No phone-home, no analytics. |
| Self-update | Off by default (v0.2, opt-in) | `SELF_UPDATE_ENABLED=false`: no remote code download/execution. Enabled: signed packages only (RSA signature + per-file SHA-256, fail closed), sources pinned in env only, admin-scope endpoints, backup + automatic/manual rollback, no `docker.sock`. See [self-update.md](self-update.md). |

If you weaken any of these, write down why, for how long, and what
compensates. "Temporarily" public exposure has a way of becoming
permanent.

## Secrets handling

- Generate tokens and the webhook HMAC secret with a CSPRNG
  (`openssl rand -hex 32`), unique per scope and per deployment.
- Store them in `.env` (mode `600`, out of version control) or your
  platform's secret store. Never commit, paste into issues/chats, or bake
  into images.
- Rotate on suspicion of leak, on operator change, and periodically.
  Rotation: update `.env`, restart, update consumers.
- Gateway session storage and its backups are credential material:
  encrypt backups, restrict access, never share.
- Self-update signing keys: use a dedicated RSA 3072+ key pair. The
  **private** key signs releases and must never be on the bridge
  server, in git, or in `.env`; store it offline/in a secret store with
  a backup. Only the public key (`SELF_UPDATE_PUBLIC_KEY` /
  `SELF_UPDATE_PUBLIC_KEY_FILE`) lives on the server, and its integrity
  must be protected — replacing it changes what the bridge trusts.
  Source tokens (`SELF_UPDATE_GITEA_TOKEN`, optional
  `SELF_UPDATE_GITHUB_TOKEN`) must be read-only.
- Logs and audit records must not contain tokens. If you find a token in
  a log, treat it as leaked and rotate.

## Privacy: what is stored, where, for how long

Stored on your infrastructure, in the bridge database:

- **All messages in allowlisted groups** (triggered or not),
  including messages the bridge account itself sent manually, so tasks
  can carry recent context. Context reads are capped at the most recent
  20 messages by default by default (`CONTEXT_LIMIT`, 1–200); storage is not capped that way.
- Tasks (trigger message, group reference, state, claim/heartbeat data,
  completion/failure summary).
- Attachment references; the attachment files themselves live in WAHA
  storage (`/app/.media` volume), fetched via the gateway.
- Audit log (claims, replies, admin actions, allowlist changes,
  cleanup, and self-update check/apply/push/rollback actions). There is no audit API endpoint; inspect it locally in the
  database on the host.
- Allowlist and configuration. During setup-only discovery mode, chat
  IDs + expiry for non-allowlisted chats (never content).

Not stored by design: message content from non-allowlisted groups,
telemetry. (The gateway itself may cache session/message data in its
own storage — include it in your retention/deletion process.)

Retention is operator-configured (`RETENTION_DAYS`, counted from when
records were stored) and enforced **only if you schedule** cleanup
(`POST /api/admin/cleanup`, admin token; cron example in
[deployment.md](deployment.md)). Nothing deletes automatically, and
cleanup does not delete attachment files in WAHA's `/app/.media` —
clean those separately. Choose the shortest window that still lets you
debug and audit; tell group members what it is; honour deletion
requests promptly, including attachments and backups on their own
schedule.

Where content goes next is your disclosure duty: if tasks are processed
by Muse or another model provider, triggered messages, context and
attachments leave your server for that provider. Group members must know
this before consenting. See [risk-and-consent.md](risk-and-consent.md).
  Checker/voice tooling does not print message content to stdout (wake
  events carry task IDs only).

## Hardening checklist

- [ ] Host patched, disk encrypted where feasible, SSH key-only, firewall
      default-deny; bridge/gateway ports not publicly reachable.
- [ ] Dedicated number; gateway dashboard/API not public; API key set.
- [ ] Tokens scoped per consumer; admin token held only by the operator.
- [ ] IP allowlist set to the agent's actual source (empty = disabled);
      bind is loopback, or non-loopback only with `ALLOW_PUBLIC_BIND=true`
      on a private interface.
- [ ] `.env` mode `600`, out of git; backups encrypted and restore-tested.
- [ ] Retention set deliberately; cleanup **scheduled by you** (it does
      not run itself); WAHA `/app/.media` cleaned on the same schedule;
      deletion verified.
- [ ] Log rotation on; logs treated as sensitive.
- [ ] Allowlist reviewed regularly; consent re-confirmed when members change.
- [ ] Upgrade process reviewed; `CHANGELOG.md` read first. If
      self-update is enabled: dedicated signing key with the private
      half off-server, sources pinned in `.env`, source tokens
      read-only, admin token held separately from agent tokens, mode
      chosen deliberately (`auto` only if you accept unattended
      installs), rollback tested once. If you do not need it, confirm
      `SELF_UPDATE_ENABLED=false`.

## Reporting vulnerabilities

See [SECURITY.md](../SECURITY.md). Do not open a public issue for a
suspected vulnerability, and never include real tokens, numbers, group
IDs or message content in a report.
