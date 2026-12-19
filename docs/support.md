# Support

[繁體中文（香港）](support.zh-HK.md)

## Community support (free, best-effort)

- **GitHub issues** for bugs and feature requests. Search existing issues
  first; include version, deployment shape (OS, Docker/Compose versions,
  gateway and version), what you expected, what happened, and redacted
  logs. **Never** include tokens, real phone numbers, group IDs, message
  content, `.env` files or session data.
- **Security issues** go through the private route in
  [SECURITY.md](../SECURITY.md), not public issues.
- Documentation fixes are welcome as pull requests — see
  [CONTRIBUTING.md](../CONTRIBUTING.md).

Community support has **no SLA**: no guaranteed response time, fix time,
or compatibility commitment. Maintainers triage as capacity allows.
Account restriction/banning by WhatsApp, gateway breakage from platform
changes, and your hosting/network problems are outside what community
support can resolve.

## Paid support from MLDS (separate from the open-source project)

MLDS, the maintainer, offers paid services for organisations — in
particular Hong Kong SMEs — that want the outcome without operating the
bridge themselves:

- Deployment on your infrastructure (server/NAS/cloud you control),
  including the safety/consent setup in these docs.
- Integration with your workflows and agent setup.
- Training for operators and group admins (Cantonese available).
- Ongoing support under a written agreement with defined scope and
  response targets.

Boundaries, so expectations are clear:

- Paid support is a **separate commercial agreement** with MLDS. It does
  not change the Apache-2.0 licence, and the open-source code remains
  usable without it.
- No support tier can guarantee against WhatsApp restriction/banning,
  platform changes breaking unofficial gateways, or third-party
  (WhatsApp/Meta/Muse/gateway) availability. Anyone promising otherwise
  is overselling.
- Paid work does not buy roadmap control or private forks of core
  security fixes; security fixes land in the public project.
- Hong Kong landing resources (Cantonese tutorials, local usage
  patterns) live at [muse.com.hk](https://muse.com.hk), an unofficial
  Hong Kong Muse user site. The project itself has no Hong Kong fork.

For paid enquiries, use the contact route published by MLDS / on
muse.com.hk. Do not send secrets, tokens or group content in an initial
enquiry.

## What to include in a bug report

```text
Version:            (bridge release / commit)
Gateway:            (name + pinned version, e.g. WAHA x.y.z)
Deployment:         (OS, Docker/Compose versions, bind/IP-allowlist shape)
Agent:              (Muse adapter 30/0/300, or your own)
Expected:
Actual:
Redacted logs:      (no tokens, numbers, group IDs, message content)
```

Reports that include real personal data or secrets will be asked to
redact and resubmit; maintainers may delete such content from the issue
to limit exposure.
