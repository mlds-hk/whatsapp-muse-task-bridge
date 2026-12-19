# Security Policy

[繁體中文（香港）](SECURITY.zh-HK.md)

## Reporting a vulnerability

Please report suspected vulnerabilities **privately**, not as a public
issue, pull request, or group message.

Preferred route: **GitHub private vulnerability reporting** for this
repository (GitHub → Security tab → "Report a vulnerability").

That feature is not on by default: the maintainer must enable it in the
repository settings (Settings → Code security → Private vulnerability
reporting) when the repository is created, before the first public
release. Until you can see the "Report a vulnerability" button on the
Security tab, do not assume it is enabled — use this fallback instead:
open a **minimal public issue that contains no vulnerability details**
(e.g. title "Security report — private contact requested", body asking
a maintainer to open a private channel), and a maintainer will reply
with a private route (for example a draft GitHub Security Advisory you
can be added to, or another private contact the maintainer publishes
in that reply). Do not put details, proof-of-concept, or secrets in the
public issue, and do not send them by any other route until the private
channel is established.

Please include:

- Affected version/commit and component (bridge core, Muse adapter,
  gateway adapter, self-update, deployment files, docs with security
  impact).
- Impact: what an attacker gains (task injection, context disclosure,
  reply as the bridge, admin actions, session compromise, …) and what
  access they need first.
- Reproduction steps using **synthetic data only**.
- Suggested fix, if you have one.

**Never include** real tokens, HMAC secrets, phone numbers, group IDs,
message content, attachments, `.env` files, or gateway session data in a
report. If a secret was exposed while investigating, rotate it and say
so; do not send the secret itself.

## What to expect

- Acknowledgement on a best-effort basis. This is a small open-source
  project; there is no security SLA.
- Coordinated disclosure: please give maintainers a reasonable window to
  fix and release before publishing details. If a vulnerability is being
  actively exploited, say so in the report.
- Credit in the release notes if you would like it, under the name/handle
  you provide.

## Supported versions

| Version | Supported |
|---|---|
| 0.2.x (latest release) | Yes — security fixes land here first. |
| Older / unreleased snapshots | No — upgrade to the latest release. |

Before the first public release, only the current development snapshot
exists; report against it with the commit identified. This table must be
updated at each release.

## Operator responsibilities (not vulnerabilities in this project)

The following are deployment/operator issues; see
[docs/security-and-privacy.md](docs/security-and-privacy.md) and
[docs/risk-and-consent.md](docs/risk-and-consent.md):

- Exposing the bridge or gateway to the public internet.
- Weak, reused or leaked tokens; committing `.env` or session data.
- Linking a personal/main number; account restriction or banning.
- Adding groups without member consent.
- Compromise of the host machine or of the agent/model provider account.
- Enabling opt-in self-update and then losing control of its signing
  private key, admin token, or pinned release source; choosing `auto`
  mode without accepting unattended installs. (A flaw that lets an
  unsigned/wrongly signed package install, repoints a source via the
  API, or escapes the staging directory **is** in scope — report it.
  See [docs/self-update.md](docs/self-update.md).)

That said, if the **defaults or documentation** lead a careful operator
into an insecure deployment, that is in scope — report it.

## Secret handling in this repository

- No secrets in git history: tokens, HMAC secrets, API keys, session
  data, real numbers/group IDs/message content. CI runs a secret scan;
  it is a safety net, not a substitute for care.
- If a secret is committed: rotate it first, then purge history.
  Rotation is what actually closes the hole.
- Test fixtures use synthetic data only.
- The self-update signing private key is never committed and never
  placed on a bridge server; only the public key is deployed there.
