# Muse adapter — WhatsApp Muse Task Bridge

[繁體中文（香港）](README.zh-HK.md)

Lets Muse work as the worker for WhatsApp group tasks: the bridge
queues trigger messages, and this adapter "wakes" Muse, claims tasks
and replies — no need to watch the group by hand.

> **Unofficial notice**: WhatsApp Muse Task Bridge is maintained by
> MLDS and is a community project. It is **not** an official WhatsApp,
> Meta or Muse product, and has no affiliation with or endorsement
> from them. "WhatsApp" and "Muse" are trademarks of their respective
> owners; they are used here only to describe what this connects to.
>
> **Account-ban risk**: the bridge links a WhatsApp account by an
> unofficial method (linked device), which is not the official
> WhatsApp API model; the account may be restricted or even banned.
> Use a dedicated number, keep the frequency low, reply only to
> explicitly triggered messages, and never bulk-send or promote.
> You bear the risk; the maintainers are not liable for account loss.

## Files

| File | Purpose |
| --- | --- |
| `checker.py` | VM Cron Job checker: polls pending, de-duplicates, wakes the layer above |
| `platform-cron.md` | Platform Cron Job fallback template guide |
| `voice.py` | Voice example: converts to mono 48 kHz Opus `.oga`, then sends via the media API |
| `config.example.env` | Example configuration (placeholders — never put a real token in the repo) |

## Install / configure

Only Python 3.10+ is required (standard library, no third-party
dependencies). Voice additionally needs `ffmpeg` on the system (with
the `libopus` encoder); see the licence note at the top of `voice.py`.

```bash
cp config.example.env config.env   # fill in your own bridge URL and token
set -a; . ./config.env; set +a
python3 checker.py                 # long-running poll; --once checks once
```

All configuration is via env or CLI arguments
(`python3 checker.py --help`); the adapter hard-codes no address,
token, chat id or runtime hook.

## What 30 / 0 / 300 means

Three tunable variables; the defaults are "30/0/300":

| Variable | Default | Meaning |
| --- | --- | --- |
| `CHECK_INTERVAL_SECS` (Check interval) | `30` | How often, in seconds, the VM Cron Job checker polls pending |
| `QUEUE_UP_SECS` (Queue up time) | `0` | How long after a new task enters the queue before waking; tasks arriving in the window merge into one wake; `0` = wake immediately |
| `PLATFORM_CRON_INTERVAL_SECS` | `300` | How often, in seconds, the Platform Cron Job fallback checks (see `platform-cron.md`) |

Why split it this way: the VM checker reacts fast (within 30 seconds),
but the VM may sleep, restart or lose its network; the Platform Cron
Job is slower (300 seconds) but runs independently, so even if the VM
is down someone still checks the queue — no "message entered the
queue but nobody knew". Queue up time defaults to 0 (wake
immediately); busy groups can raise it (e.g. 20–60 seconds) to merge
rapid-fire messages into one handling pass and reduce repeat wakes,
at the cost of replies being that many seconds slower.

Also `REWAKE_AFTER_SECS` (default 600): if a task was woken but never
claimed (worker died or missed it), the checker wakes again after this
long, so it never sinks without trace. If the wake itself fails (for
example `WAKE_COMMAND` errors), the checker does **not** count it as
woken; the next poll retries immediately instead of waiting for the
re-wake interval.

## Claim / heartbeat flow

```
Group member @-triggers ──► bridge queues it (pending)
                  │
VM checker every 30s GET /api/pending (read token)
                  │  new tasks (after de-dup) ──► wake the layer above
                  ▼                         (default: print JSON;
Muse worker wakes ──► POST /api/pending/claim (write token)   or run WAKE_COMMAND)
                  │
                  ├─ while working, periodically POST /api/tasks/{id}/heartbeat
                  ├─ done: POST /api/reply to reply, then POST /api/tasks/{id}/complete
                  ├─ failed: POST /api/tasks/{id}/fail (retry / hand to a human)
                  └─ cannot handle, hand to a human: POST /api/tasks/{id}/handover
The checker itself periodically POSTs /api/heartbeat so the bridge
knows the checker is still alive.
```

Key points:

- **The checker does not claim by default.** Claiming is the worker's
  job: if the worker cannot wake, it must not squat on the task, so
  the Platform Cron Job fallback or the next re-wake gets a chance to
  take over. Use `--claim` only for single-machine deployments where
  checker and worker live and die together.
- **De-duplication**: the checker records woken task ids in
  `STATE_FILE`, so the same task is never woken twice; the record is
  cleared once the task leaves pending (claimed/completed).
- **Error backoff**: failed polls (network/API errors) retry with
  exponential backoff (capped at 300 seconds) instead of hammering
  the bridge.
- **WAKE_COMMAND**: optional. When set, that command runs on wake,
  with the wake-event JSON on stdin and `TASK_IDS` / `TASK_COUNT` in
  the env; when unset, it only prints JSON for the layer above (for
  example your agent runtime) to handle itself. Wake events and
  checker stdout **contain task ids only, never message content**.
  How Muse is woken is your deployment's decision; the adapter
  assumes no particular runtime.
- **Length limits**: worker name at most 64 characters; reply text at
  most 16000 characters.

## Identity labelling: never impersonate the user

- AI replies must be clearly labelled as an AI assistant (for example
  a dedicated number, "AI assistant" in the display name, or a label
  at the start or signature of the reply); **never speak as if you
  were a human or the account owner**.
- Do not send AI replies from the owner's private number; use a
  dedicated company/assistant number.
- What the AI says is not the owner's commitment; replies involving
  money, contracts or external commitments need the owner's
  confirmation.

## Group member informed consent

- Before adding the AI to a group, you **must notify the members**:
  **all messages in an allowlisted group are stored** on the
  operator's server (not just the triggered ones), the agent reads
  the most recent 20 by default as task context (`CONTEXT_LIMIT`), when it replies (@-trigger or
  replying to a bridge message — the latter is always on), how
  attachments/voice are handled, and how long records are kept
  (cleanup only deletes if the operator schedules it).
- Enable it only in allowlisted groups; never quietly add the AI to
  someone else's group.
- If members do not consent, do not add it; if someone withdraws
  consent, disable it and clean up the related records.
- Messages and attachments may contain personal data: keep only what
  the work needs, never publish them, and never use them to train
  models or for other purposes without separate explicit consent and
  a legal basis.

## Voice (voice.py)

```bash
# See what it would do, without actually sending:
python3 voice.py --input reply.wav --chat-id <CHAT_ID> --dry-run
# Actually send (needs an admin token):
python3 voice.py --input reply.wav --chat-id <CHAT_ID>
```

Audio is converted to mono, 48 kHz, Opus, `.oga`, with metadata
stripped, then sent via `POST /api/reply/media` as JSON (base64
data). Media sending requires **both** `approved=true` and an admin
token; neither alone is enough. Fields follow the core API contract:
`chat_id`, `kind=voice`, `mimetype`, `filename`, `caption`,
`approved`, `data_base64`. voice.py stdout never prints the base64
payload or message content.

## Tests

```bash
python3 -m unittest tests.test_muse_adapter -v   # from the repo root
```

Tests use a fake fetcher/clock; they touch no network and no real
WhatsApp.
