# Risk and consent

[繁體中文（香港）](risk-and-consent.zh-HK.md)

Deploying this bridge is a decision about **account risk** and **other
people's consent**, not just a technical install. This document is the
plain-language version. If any part of it is unacceptable to you or your
group, do not deploy — use the official WhatsApp Business Platform or a
different channel instead.

## Account risk: restriction and banning

- The bridge reaches WhatsApp through an **unofficial gateway** (WAHA in
  v0.1) automating a linked-device session. It is not an official
  WhatsApp Business API integration.
- Unofficial automation **may violate WhatsApp's Terms of Service**.
  Consequences can include rate limiting, temporary restriction, forced
  re-verification, or **permanent banning of the number**, with or without
  warning and possibly without a useful appeal.
- Risk reducers: dedicated number, low message volume, human-like pacing,
  replies only to explicit triggers in allowlisted groups, no bulk or
  marketing sending, no messaging strangers, no scraping.
- **None of this guarantees safety.** This project, MLDS and contributors
  do not promise that your account will not be restricted or banned, and
  are not liable if it is. The decision and the risk are the operator's.
- Platform changes can break unofficial gateways at any time. Have a
  fallback way to reach your group that does not depend on this bridge.

### Use a dedicated number

- Never link your personal number or your main business number. If the
  bridge number is banned, you lose that number — make sure that is
  survivable.
- The dedicated number should be clearly identifiable in groups as an
  agent/bot operated by you (name, profile, and an introduction message),
  never impersonating a human colleague.
- Keep the number's phone secure and online; whoever controls it or the
  gateway session controls the bridge identity.

### Low-frequency operation

- Reply when triggered; do not chatter, broadcast, or send unsolicited
  messages. Task-scoped replies only.
- Avoid bursts: many messages in a short window look automated because
  they are. Pace replies, batch where sensible, respect quiet hours.
- Media sending requires both `approved=true` in the request and the
  admin token, for a reason. Files, especially to many
  groups, raise both account risk and consent stakes.
- If the number is restricted, stop, do not evade (no rapid number
  rotation to dodge enforcement), and reassess whether to continue.

## Consent: group members must know and agree

**All messages in an allowlisted group are stored** on your server —
triggered or not — for a retention period, so that a triggered
task can carry recent context. When the agent works on a task it reads
the most recent 20 stored messages by default (`CONTEXT_LIMIT`, 1–200) plus attachments, and — if you use
Muse or another model — that content is sent to that provider for
processing. Messages from non-allowlisted groups are not stored
(discovery mode, used only during setup, records just a chat ID and
expiry, never content). If you raise `CONTEXT_LIMIT` above the
default 20, the agent reads more of the group history on every task,
so the consent you obtained must cover that larger window — tell the
group the actual number. Every member is entitled to know all of this
**before** the agent joins.

Minimum consent practice:

1. **Tell the group first**: an agent is joining, who operates it, what
   triggers it (@-mention or replying to the bridge; reply triggering is
   always on), that **every message in the group will be stored** on your
   server, that the agent reads the most recent 20 messages by default (`CONTEXT_LIMIT`, 1–200) plus
   attachments when working on a task, where content is processed (your
   server; Muse/model provider if applicable), how long it is kept, and
   how to opt out or ask for deletion.
2. **Get actual agreement**, not silence. In a work group, agreement via
   your organisation's legitimate process counts; surprise does not.
3. **Re-confirm when membership changes.** New members did not consent to
   yesterday's arrangement. A pinned/standing notice helps, but tell them.
4. **Honour withdrawal.** If the group or a member withdraws consent,
   remove the group from the allowlist promptly, leave if asked, and
   delete stored content as requested.
5. **Never** add the bridge to a group to monitor people covertly, to
   read a group you are not legitimately part of, or to collect content
   for purposes members did not agree to. That is misuse of this project,
   regardless of technical possibility.

A short template you can adapt (send it as yourself, before adding the
bridge number):

> I would like to add an AI assistant (operated by me, powered by Muse)
> to this group. It only replies when @-mentioned or replied to, but
> please note: **all messages in this group will be stored on my
> server**, so that when it works on a request it can read the most
> recent 20 messages by default (`CONTEXT_LIMIT`) and any attachments as context. That context is
> processed via Muse. Stored messages are kept for [retention period]
> and then deleted by a scheduled cleanup. It does not store messages
> from other groups. Please say if you are not comfortable — if anyone
> objects, I will not add it / will remove it.

## Employer and organisational policy

- If the group is a work group, check your employer's policy on AI tools,
  messaging automation, data protection and record-keeping **before**
  deploying. "The software allowed it" is not a defence.
- Client, patient, student or other third-party confidential information
  needs extra care: legal/regulatory duties may forbid sending it to a
  model provider or storing it on your bridge at all.
- Hong Kong operators: consider the Personal Data (Privacy) Ordinance
  (Cap. 486) — purpose limitation, data minimisation, retention and
  security of personal data, and your duties as a data user. Other
  jurisdictions have equivalents (e.g. GDPR). This document is not legal
  advice; get advice for your situation.
- Decide who in the organisation holds the admin token, who can see the
  audit log, and what happens when the operator leaves.

## Data retention and deletion

- Set the shortest retention that still allows debugging and audit
  (`RETENTION_DAYS`). Cleanup is **not automatic**: `POST
  /api/admin/cleanup` is an admin endpoint you must schedule yourself
  (e.g. cron — example in [deployment.md](deployment.md)); if you never
  schedule it, nothing is ever deleted. Cleanup deletes by the time
  records were stored (ingest time), not by sender-supplied timestamps.
- Attachment files themselves live in WAHA's storage (`/app/.media`),
  not in the bridge database, and cleanup does not delete them. Clean
  that volume on the same schedule, and verify deletion actually
  happens — including attachments and backups.
- Include the gateway's own storage and your backups in the retention
  story; deleting the bridge database while keeping session/message
  backups forever is not deletion.
- On a member's deletion request: remove their content from tasks,
  context and attachments as far as your systems allow, confirm what was
  deleted and what (if anything) must be retained and why (e.g. legal
  hold), and do it promptly.
- On decommissioning: unlink the device, delete session storage, data
  directory and backups per your commitments. Messages already sent into
  groups remain there unless deleted in WhatsApp; coordinate with members.

## If something goes wrong

- **Number restricted/banned:** stop sending, do not evade enforcement,
  inform groups via another channel, decide whether the use case belongs
  on the official platform.
- **Token/session leak:** rotate tokens, unlink the device, review the
  audit log (stored in the bridge database; there is no audit API
  endpoint — inspect it locally on the host) for unauthorised
  replies/allowlist changes, inform affected groups honestly.
- **Wrong reply sent:** correct it in-group promptly and visibly; review
  whether a human-approval step is needed for your use case.
- **Consent dispute:** remove first, argue never. Take the group off the
  allowlist while you sort it out.
