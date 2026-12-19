# Contributing

[繁體中文（香港）](CONTRIBUTING.zh-HK.md)

Thanks for helping improve WhatsApp Muse Task Bridge. This project is
maintained by MLDS under the Apache License 2.0.

## Before you start

- For bugs and features, open or comment on an issue first if the change
  is non-trivial — especially anything touching the allowlist/trigger
  gate, token scopes, webhook verification, task lifecycle, retention,
  or the non-goals in [docs/adapter-development.md](docs/adapter-development.md)
  (arbitrary sending, bulk messaging, covert monitoring, adapter-built update channels).
- Security vulnerabilities: private route only, see [SECURITY.md](SECURITY.md).
- Documentation contributions (English and 繁體中文香港） are welcome;
  keep the two READMEs substantively in sync.

## Developer Certificate of Origin (DCO)

Contributions are accepted under the Apache License 2.0 with a
[Developer Certificate of Origin](https://developercertificate.org/)
sign-off. By signing off, you certify you have the right to submit the
contribution under the project's licence.

Add a sign-off line to every commit:

```text
Signed-off-by: Your Name <your-email@example.com>
```

Use `git commit -s` to add it automatically. Use a real name and an email
you control. Pull requests without sign-offs will be asked to amend.

## Development and tests

- Run the unit tests before submitting:

  ```sh
  PYTHONPATH=src python -m unittest discover
  ```

- New behaviour needs tests; bug fixes need a regression test where
  feasible. Security-relevant paths need explicit tests: allowlist
  rejection, non-trigger rejection, bad-HMAC rejection, scope enforcement
  (`read` cannot reply, `write` cannot administer), claim exclusivity,
  heartbeat lease renewal, timeout handover.
- Tests must run offline with synthetic data: no real WhatsApp number,
  group, gateway session, or network calls to WhatsApp/Meta/Muse.
- If you change the Compose/deployment files, validate them:

  ```sh
  docker compose config
  ```

- If you change the API, update [docs/api.md](docs/api.md) in the same
  pull request. If you add a dependency, update [NOTICE](NOTICE) with its
  licence/attribution in the same pull request.

## Never commit private data or secrets

Do not commit, in code, tests, fixtures, docs, issues or pull requests:

- Tokens, API keys, HMAC secrets, passwords, `.env` files.
- Gateway/WhatsApp session data or QR pairing material.
- Real phone numbers, group IDs, message content, attachments, or
  screenshots containing them.
- Personal data of group members, clients or colleagues.

Use obviously synthetic examples. CI runs a secret scan, but it cannot
catch everything — if you commit a secret, rotate it immediately and tell
the maintainers; history rewriting alone does not un-leak it.

## Pull request checklist

- [ ] Commits signed off (`git commit -s`).
- [ ] Tests pass (`PYTHONPATH=src python -m unittest discover`); new
      behaviour covered.
- [ ] Compose validates if deployment files changed.
- [ ] Docs updated if behaviour/API/configuration changed.
- [ ] NOTICE updated if a dependency was added.
- [ ] No secrets or private data anywhere in the diff.
- [ ] Security defaults not weakened (loopback bind, scoped tokens,
      mandatory webhook HMAC, allowlist + trigger) — or the change is
      explicitly justified in the pull request for maintainer review.

## Code of conduct

Be direct, be kind, assume good faith, and keep discussion technical.
Harassment, discrimination and personal attacks are not tolerated;
maintainers may remove content and contributors who violate this.
