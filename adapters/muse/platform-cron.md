# Platform Cron Job fallback template

[繁體中文（香港）](platform-cron.zh-HK.md)

The Muse adapter of WhatsApp Muse Task Bridge checks in two layers,
never relying on a single process:

| Layer | Name | Default interval | Responsibility |
| --- | --- | --- | --- |
| Layer 1 | **VM Cron Job** (`checker.py`) | Check interval 30 seconds | Reacts fast: polls pending, de-duplicates, wakes immediately (Queue up time defaults to 0) |
| Layer 2 | **Platform Cron Job** (this template) | 300 seconds | Fallback: while the VM sleeps/restarts/is offline, independently checks pending and claims/handles anything itself |

Why two layers: a VM sleeps, restarts and loses its network, so
relying on the VM Cron Job alone creates silent delay — "the message
entered the queue, but nobody woke the worker". The Platform Cron Job
is scheduled by the agent platform and does not depend on VM state;
it is slower but does not die together with the VM. When the VM is
healthy, most of its checks find an empty queue and exit silently,
so the cost is very low.

## Platform Cron Job task template

Adapt the following into your platform's scheduled task (once every
300 seconds, i.e. `PLATFORM_CRON_INTERVAL_SECS=300`), using your own
URL and token settings; never write a real token into a public repo:

> You are the fallback checker for WhatsApp Muse Task Bridge. Run
> once every 300 seconds:
>
> 1. `GET {BRIDGE_URL}/api/pending`
>    (`Authorization: Bearer {BRIDGE_READ_TOKEN}`).
> 2. **No pending tasks: end silently, output nothing, notify
>    nobody.**
> 3. Pending tasks exist: claim each one with
>    `POST {BRIDGE_URL}/api/pending/claim` (write token); if a claim
>    fails (the VM worker got there first), skip it — never process
>    twice.
> 4. On a successful claim, handle the task by its content: if it
>    needs time, periodically `POST /api/tasks/{id}/heartbeat`;
>    reply with `POST /api/reply` (write token), labelling the reply
>    as AI and never impersonating a human; when done,
>    `POST /api/tasks/{id}/complete`; on failure,
>    `POST /api/tasks/{id}/fail`; if a human must take over,
>    `POST /api/tasks/{id}/handover` and notify the person in charge.
> 5. API error (network/5xx): end silently and try again next
>    300-second cycle; do not retry in a loop, and do not disturb
>    the user because a fallback check failed.
> 6. Handle only tasks from allowlisted groups; never proactively
>    message groups or individuals that did not trigger.

## How the two Cron Jobs divide the work

- **Whoever claims, does the work**: the VM checker does not claim by
  default, it only wakes the worker; the Platform Cron Job is the
  one actually doing the work, so it claims directly. Claiming is
  atomic — if both sides see the same task at once, only one claim
  succeeds and the other just skips.
- **Do not shorten both intervals**: VM 30 seconds is already fast
  enough; keep the Platform Cron Job at 300 seconds. Checking more
  often only burns tokens and hits the bridge; it is not much faster.
- **Queue up time is the VM layer's job**: merging rapid-fire
  messages happens in the checker; the Platform Cron Job sees "the
  batch that has waited longest" and handles it directly, no further
  waiting.
- **Re-wake and fallback complement each other**: the checker's
  `REWAKE_AFTER_SECS` handles "woken but nobody claimed"; if the wake
  itself fails, the checker retries on the next poll; the Platform
  Cron Job handles "the checker itself died". Together there is no
  single point of failure.
- **Watch the heartbeats separately**: the checker reports in via
  `POST /api/heartbeat`; if the bridge sees the checker heartbeat
  stop while the Platform Cron Job can still claim tasks, the VM
  layer is broken — notify the person in charge to fix the VM
  instead of leaning on the fallback long-term.

## Configuration reference

```
CHECK_INTERVAL_SECS=30            # VM Cron Job (checker.py)
QUEUE_UP_SECS=0                   # VM Cron Job: 0 = wake immediately
PLATFORM_CRON_INTERVAL_SECS=300   # Platform Cron Job (this template's schedule interval)
```

All three values can be tuned to group traffic, but think before
changing them: shorter intervals react faster and cost more API
calls and tokens; the fallback layer's value is independence, not
speed.
