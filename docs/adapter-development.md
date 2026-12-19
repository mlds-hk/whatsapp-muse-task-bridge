# Adapter development

[繁體中文（香港）](adapter-development.zh-HK.md)

There are two adapter seams. Keep them separate: confusing them is how a
task bridge quietly becomes an anything-goes gateway.

1. **Gateway adapters** connect the bridge core to a messaging platform
   session (WAHA/WhatsApp in v0.1).
2. **Agent adapters** connect a worker (Muse in v0.1, or yours) to the
   bridge's task API.

## Agent adapters (the common case)

An agent adapter is any program that speaks [the HTTP API](api.md):

```text
poll GET /api/pending (read)
  -> POST /api/pending/claim (write)
  -> fetch context/attachments (read)
  -> work, POST /api/tasks/{id}/heartbeat (write)
  -> POST /api/reply (write)
  -> POST /api/tasks/{id}/complete | /fail (write)
POST /api/heartbeat (write) for worker liveness
```

Requirements for a well-behaved agent adapter:

- **Least scope.** `read` + `write` at most. Never give an agent the
  `admin` token by default; allowlist/cleanup/media-reply and the
  self-update endpoints (`/api/admin/update/*`) are operator actions.
  The one deliberate exception is an operator who wants their agent to
  trigger signed self-updates — understand that the admin token also
  carries allowlist/cleanup/media powers, keep the IP allowlist on,
  and see [self-update.md](self-update.md) before doing it.
- **Heartbeat honestly.** Heartbeat while working; hand over
  (`POST /api/tasks/{id}/handover`) when shutting down or when a task is
  out of scope, instead of letting the lease expire.
- **No silent death.** Pair a fast check with an independent slower
  fallback, as the Muse adapter does with 30 / 0 / 300 (30s check
  interval, 0s queue-up, 300s platform cron fallback). If your checker
  can stall, something else must notice.
- **Reply discipline.** Replies are task-scoped and user-visible. Check
  before re-sending after an ambiguous failure; do not duplicate. Label
  automated/preliminary content as such where members could mistake it
  for a human or a final answer.
- **Context minimisation.** The bridge stores all messages in
  allowlisted groups and hands you the most recent 20 by default (`CONTEXT_LIMIT`, 1–200,
  oldest-first) as task context. Use that; do not scrape or archive
  group history beyond the task. Forward to a model provider only what
  the task needs, and make sure member consent covers both the storage
  and that processing (see [risk-and-consent.md](risk-and-consent.md)).
- **Size limits.** Worker names at most 64 characters; reply text at
  most 16000 characters. Media replies require both `approved=true`
  and the admin token — an agent adapter should not hold the admin
  token, so media sending stays an operator action.
- **Fail visibly.** On repeated failure, complete the loop with
  `fail` and, where appropriate, a short in-group note — not silence.

## Gateway adapters

A gateway adapter translates platform events into bridge webhooks and
bridge replies into platform sends. To add one:

- **Inbound:** deliver events to the bridge webhook with HMAC signing
  equivalent to the WAHA path (`POST /webhook/waha` is the v0.1 endpoint;
  a new gateway should get its own webhook path and secret, not reuse
  WAHA's). Preserve the data the core needs: group/chat reference, sender,
  message ID, timestamp, trigger information (@-mentions/reply-to),
  attachment references.
- **Outbound:** implement text send for task replies; media send stays
  behind `POST /api/reply/media`, which requires both `approved=true`
  and the admin token.
- **Session handling:** document how the session is linked, stored,
  backed up and revoked. Session storage is credential material.
- **Risk honesty:** document the platform's terms and enforcement risk
  for your gateway as plainly as [risk-and-consent.md](risk-and-consent.md)
  does for WhatsApp. An adapter that hides account risk will not be merged.
- **No semantic leakage:** allowlist, trigger, claim/heartbeat/handover,
  retention and audit live in the core. If your gateway needs a core
  change, propose it as a core change with tests, not as adapter magic.

## Non-goals for adapters

These change the project's risk and consent profile and will not be
accepted as drive-by additions; propose them as issues first:

- Sending to arbitrary numbers/groups outside a task.
- Bulk, broadcast or marketing sending.
- Reading non-allowlisted groups or building group-history archives.
- Covert monitoring, impersonation of a human, or hiding agent identity.
- Adapter-implemented self-update, or any mechanism that
  downloads/executes remote code outside the core's opt-in signed
  self-update (v0.2: off by default, env-pinned sources, signature
  verification, backup and rollback — see
  [self-update.md](self-update.md)). Adapters must not add their own
  update channel, repoint update sources, or hold the signing private
  key.
- Notice/announcement OCR or local-LLM fast replies in the core; these
  belong, if anywhere, in clearly-labelled optional modules.

## Testing your adapter

- Unit tests must not require a real WhatsApp number, a real group, or
  network access to WhatsApp/Meta/Muse. Fake the gateway/agent boundary.
- Include: allowlist rejection, non-trigger rejection, bad-HMAC
  rejection, claim exclusivity, heartbeat lease renewal, timeout
  handover, complete/fail terminality, scope enforcement
  (`read` cannot reply, `write` cannot administer).
- Never commit real numbers, group IDs, message content, tokens or
  session data as fixtures. Synthetic data only — see
  [CONTRIBUTING.md](../CONTRIBUTING.md).
