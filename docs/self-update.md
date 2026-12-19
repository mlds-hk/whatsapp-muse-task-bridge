# Self-update

[繁體中文（香港）](self-update.zh-HK.md)

Self-update arrived in **v0.2.0**. It is **opt-in and disabled by
default** (`SELF_UPDATE_ENABLED=false`). With it off, the bridge never
downloads or executes remote code and upgrades stay manual (see
[deployment.md](deployment.md#upgrading)). With it on, you bootstrap
the container once and afterwards update the bridge code in place —
nobody has to sit at the server and redeploy for every release.

> **Read this first: self-update is remote code execution, by design.**
> Whoever can produce a package your bridge accepts can run arbitrary
> code inside the bridge container, next to your WhatsApp session,
> group messages and tokens. The controls below — a dedicated signing
> key, sources pinned in environment variables, admin-scope endpoints,
> backup and rollback — exist to keep that power in exactly the hands
> you chose. If you do not need self-update, leave it off.

## How it works

The Docker image starts through a small **wrapper**. On every start
the wrapper runs, in order of preference:

1. the code under `SELF_UPDATE_DIR/current` (default
   `/data/app/current`) — the most recently installed update; or
2. the code baked into the image, if no update has been installed yet
   (or `current` is absent).

Installing an update does not rebuild or replace the container. The
bridge verifies and stages the new code next to the old code, backs
up the old code and the database, atomically switches the `current`
symlink to the new version, and then exits with **exit code 75** so
the wrapper / Docker restart policy starts it again on the new code.
There is **no `docker.sock` access** and no Docker API involved: the
bridge can only replace its own code inside its own data volume, it
cannot control other containers or the host.

That is the whole point of the design: **bootstrap once** (deploy the
image, set the environment variables below), and from then on updates
are a verified package swap plus a restart — triggered by you, by
your agent through the admin API, or on a schedule if you explicitly
choose that.

## The update package and signing

All three sources deliver the same thing: a single signed
**`tar.gz` update package** containing the new bridge code plus:

- `manifest.json` — the package `version`, the source `commit`, and a
  per-file **SHA-256** list covering every file in the package;
- `manifest.json.sig` — an **RSA PKCS#1 v1.5 signature over
  SHA-256** of `manifest.json`.

The bridge trusts a package only if **all** of these hold:

- the signature verifies against the public key you configured
  (`SELF_UPDATE_PUBLIC_KEY`, a PEM string, or
  `SELF_UPDATE_PUBLIC_KEY_FILE`, a path to a PEM file);
- every file in the package matches its SHA-256 in the manifest;
- the manifest version is acceptable (version check in the pipeline
  below).

Unsigned packages, packages signed with a different key, and packages
whose contents do not match the manifest are **rejected — fail
closed**. There is no "install anyway" flag. If no public key is
configured, self-update cannot install anything.

Use a **dedicated signing key** for this project (RSA 3072-bit or
larger). The private key signs releases and must never be placed on
the bridge server or in the repository; the bridge only ever holds
the public key. See [Signing a release](#signing-a-release).

## Sources

Exactly three sources exist, and **a source can only be configured
through environment variables**. The API can trigger an update from a
configured source, but it can never change where updates come from —
an attacker with API access cannot repoint your bridge at their
server.

### 1. GitHub releases

```dotenv
SELF_UPDATE_ENABLED=true
SELF_UPDATE_MODE=agent
SELF_UPDATE_PUBLIC_KEY_FILE=/data/self-update-public-key.pem
SELF_UPDATE_GITHUB_REPO=owner/name
# Optional, only if the repository is private or you need higher rate limits:
SELF_UPDATE_GITHUB_TOKEN=
```

`SELF_UPDATE_GITHUB_REPO` is pinned in the environment as
`owner/name`; the bridge fetches the signed package from that
repository's releases and nowhere else.

### 2. Private Gitea

For operators who keep their own fork or private builds on their own
Gitea instance:

```dotenv
SELF_UPDATE_ENABLED=true
SELF_UPDATE_MODE=agent
SELF_UPDATE_PUBLIC_KEY_FILE=/data/self-update-public-key.pem
SELF_UPDATE_GITEA_BASE_URL=https://gitea.example.com
SELF_UPDATE_GITEA_REPO=owner/name
SELF_UPDATE_GITEA_TOKEN=replace-with-a-read-only-token
```

`SELF_UPDATE_GITEA_TOKEN` should be a **read-only** token scoped to
that repository only. The bridge uses it to fetch the signed package;
it never writes to Gitea.

### 3. Agent API push

Your agent (or any admin-scope client) uploads the signed package
directly — useful when the bridge server cannot reach GitHub/Gitea,
or when your agent builds and signs packages itself:

```dotenv
SELF_UPDATE_ENABLED=true
SELF_UPDATE_MODE=agent
SELF_UPDATE_PUBLIC_KEY_FILE=/data/self-update-public-key.pem
SELF_UPDATE_AGENT_PUSH_ENABLED=true
```

Pushing is a separate opt-in on top of `SELF_UPDATE_ENABLED`:
`POST /api/admin/update/push` accepts the package as a raw `tar.gz`
body or as JSON with a `package_base64` field. The signature checks
are identical — pushing changes how the package arrives, never how
much it is trusted.

## Modes

`SELF_UPDATE_MODE` controls who may start an install:

| Mode | Behaviour |
|---|---|
| `manual` | Check only. The bridge can report whether an update exists (`POST /api/admin/update/check`) but never installs one. |
| `agent` (default) | An admin-scope API call triggers check/apply/push/rollback. Nothing happens on a timer. |
| `auto` | The bridge checks every `SELF_UPDATE_AUTO_INTERVAL_SECONDS` and installs new signed packages by itself. Explicit opt-in; read the risk note below. |

`auto` removes the human/agent decision from each update. A
compromised signing key or release source then becomes code execution
on your server at the next check, with no one reviewing the release
first. Only choose `auto` if you control the signing key and the
source, and you accept that trade-off for unattended patching.

## Configuration reference

| Variable | Default | Purpose |
|---|---|---|
| `SELF_UPDATE_ENABLED` | `false` | Master switch. Off = no downloading, no installing, update endpoints refuse. |
| `SELF_UPDATE_MODE` | `agent` | `manual` (check only) / `agent` (API-triggered) / `auto` (scheduled check + install). |
| `SELF_UPDATE_DIR` | `/data/app` | Where installed versions, the `current` symlink, staging and backups live. Must be on the persistent data volume. |
| `SELF_UPDATE_PUBLIC_KEY` | — | PEM public key used to verify `manifest.json.sig`. |
| `SELF_UPDATE_PUBLIC_KEY_FILE` | — | Path to a PEM public-key file; alternative to `SELF_UPDATE_PUBLIC_KEY`. |
| `SELF_UPDATE_GITHUB_REPO` | — | `owner/name` pinned GitHub source. |
| `SELF_UPDATE_GITHUB_TOKEN` | — | Optional GitHub token (private repo / rate limits). Read-only is enough. |
| `SELF_UPDATE_GITEA_BASE_URL` | — | Base URL of your Gitea instance. |
| `SELF_UPDATE_GITEA_REPO` | — | `owner/name` pinned Gitea source. |
| `SELF_UPDATE_GITEA_TOKEN` | — | Read-only Gitea token for that repository. |
| `SELF_UPDATE_AGENT_PUSH_ENABLED` | `false` | Allow signed packages to be pushed via `POST /api/admin/update/push`. |
| `SELF_UPDATE_AUTO_INTERVAL_SECONDS` | see `.env.example` | Check interval in `auto` mode. |
| `SELF_UPDATE_MAX_PACKAGE_BYTES` | see `.env.example` | Hard size cap for an update package; larger packages are rejected. |
| `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS` | see `.env.example` | How long the new version has to become healthy after restart before automatic rollback. |

Environment variable names and defaults in your checkout are defined
by the shipped `.env.example` / Compose file; if they differ from this
table, the shipped files win and this table is a bug — please report
it.

## Enabling self-update

1. Generate a dedicated signing key pair (below) and keep the private
   key somewhere that is **not** the bridge server and not the repo.
2. Put the **public** key on the server and point
   `SELF_UPDATE_PUBLIC_KEY_FILE` at it (or inline it as
   `SELF_UPDATE_PUBLIC_KEY`).
3. Choose exactly the source(s) you want and set their variables.
   Leave the others unset — an unconfigured source cannot be used.
4. Set `SELF_UPDATE_ENABLED=true` and pick a mode. Start with
   `manual` or `agent`; move to `auto` only deliberately.
5. Restart the bridge once so it picks up the environment (this is
   the bootstrap; later updates do not need it).
6. Confirm with `GET /api/admin/update/status`, then
   `POST /api/admin/update/check`. Only apply once check reports the
   version you expect.

Keep the admin token separate from the tokens your agent uses day to
day (`read`/`write`). Update endpoints require the `admin` scope: if
your agent is going to trigger updates, understand that handing it the
admin token also hands it allowlist, cleanup and media-reply powers —
see [security-and-privacy.md](security-and-privacy.md).

## Signing a release

Generate a dedicated RSA key pair (3072-bit or larger) on a machine
you control — never on the bridge server:

```sh
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 \
  -out self-update-private-key.pem
chmod 600 self-update-private-key.pem
openssl pkey -in self-update-private-key.pem -pubout \
  -out self-update-public-key.pem
```

- `self-update-private-key.pem` signs releases. Store it like a root
  credential: offline or in a secret store, backed up, never
  committed, never copied to the bridge server. If it leaks, anyone
  can sign a package your bridge will install — rotate by deploying a
  new public key to the server and re-signing future releases.
- `self-update-public-key.pem` goes on the bridge server and is what
  `SELF_UPDATE_PUBLIC_KEY_FILE` points at. It is not secret, but its
  integrity matters: whoever can replace it controls what your bridge
  trusts.

Build and sign the package with the shipped script, which produces
the `tar.gz` with `manifest.json` (version, commit, per-file SHA-256)
and `manifest.json.sig`:

```sh
python3 scripts/sign_release.py build \
  --version 0.2.0 \
  --commit <git-commit-sha> \
  --key self-update-private-key.pem \
  --out whatsapp-muse-task-bridge-0.2.0.tar.gz
```

Then publish that one file to the source you configured: attach it to
the GitHub release, upload it to your Gitea release, or push it
through `POST /api/admin/update/push`. Test the whole path first
against a throwaway deployment with its own key pair.

## Admin endpoints

All update endpoints require the **`admin` scope** and every action
is written to the audit log. With `SELF_UPDATE_ENABLED=false` they
refuse to install anything.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/admin/update/status` | Current version/commit, mode, configured sources, previous version available for rollback, last check/update result. |
| `POST` | `/api/admin/update/check` | Ask the configured source(s) whether a newer signed package exists. Installs nothing. |
| `POST` | `/api/admin/update/apply` | Download and install from a configured source: `{"source": "github"}` or `{"source": "gitea"}`. The source must already be pinned in the environment. |
| `POST` | `/api/admin/update/push` | Upload a signed package directly (raw `tar.gz` body, or JSON `{"package_base64": "..."}`). Requires `SELF_UPDATE_AGENT_PUSH_ENABLED=true`. |
| `POST` | `/api/admin/update/rollback` | Switch back to the retained previous version and restart. |

```sh
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" \
  http://127.0.0.1:8787/api/admin/update/status

curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" \
  http://127.0.0.1:8787/api/admin/update/check

curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"source": "github"}' \
  http://127.0.0.1:8787/api/admin/update/apply

# Push a signed package (raw body form)
curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/gzip" \
  --data-binary @whatsapp-muse-task-bridge-0.2.0.tar.gz \
  http://127.0.0.1:8787/api/admin/update/push

curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" \
  http://127.0.0.1:8787/api/admin/update/rollback
```

Note that a successful apply/push/rollback restarts the bridge (exit
code 75), so the connection may close as the process exits; confirm
the result afterwards with `GET /api/admin/update/status` and
`GET /healthz` rather than assuming from the apply response alone.

## Update pipeline, backup and rollback

Every install, from any source, goes through the same pipeline:

1. **Verify.** Check the RSA signature on `manifest.json`, then the
   SHA-256 of every file against the manifest. Any mismatch rejects
   the package before anything is unpacked into place.
2. **Stage safely.** Unpack into a staging directory under
   `SELF_UPDATE_DIR`, rejecting absolute paths, `..` path traversal
   and symlink entries that would escape the staging directory.
3. **Sanity-check the code.** Byte-compile the staged code
   (`compileall`) and check the manifest version, so a package that
   cannot even import is never switched in.
4. **Back up.** Copy the currently running code and the SQLite
   database aside before switching.
5. **Switch atomically.** Point the `current` symlink at the new
   version and exit with code 75; the wrapper/Docker restarts the
   bridge on the new code.
6. **Health-check.** If the new version does not become healthy
   within `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS`, or crash-loops, the
   bridge **rolls back automatically** to the previous version (and
   its backed-up database state where needed) and restarts on it.

The previous version is retained after a successful update, so
`POST /api/admin/update/rollback` can switch back manually at any
time — for example if a release is healthy but behaves badly in your
groups. Rollback is itself audit-logged. Self-update backups are a
safety net for the update itself, not a substitute for your normal
backups of the data volume, WAHA session and media (see
[deployment.md](deployment.md#backup)).

## Risks and hardening

- **Self-update is remote code execution.** Treat the signing private
  key, the admin token, and any account that can publish to your
  configured source as root-equivalent for the bridge container.
- **Dedicated signing key.** One key for this bridge's releases, RSA
  3072+, private half never on the bridge server, never in git,
  backed up offline. Rotating it means deploying a new public key.
- **Admin token stays separate.** Day-to-day agent work uses
  `read`/`write`. Update endpoints need `admin`; giving an agent the
  admin token to trigger updates also gives it allowlist/cleanup/
  media powers. Decide that deliberately, keep the IP allowlist on,
  and rotate the admin token if it may have leaked.
- **Sources are pinned in env, on purpose.** No API call can change
  `SELF_UPDATE_GITHUB_REPO`, the Gitea base URL/repo, or the public
  key. Changing them means editing `.env` on the server and
  restarting — an operator action, not a remote one.
- **Source tokens are read-only.** `SELF_UPDATE_GITEA_TOKEN` (and
  `SELF_UPDATE_GITHUB_TOKEN` if used) should be able to read the one
  repository and nothing else. A leaked read token must not become a
  publishing credential.
- **`auto` mode is the sharp edge.** It installs without a per-release
  decision. Combined with a compromised key or source, that is
  unattended code execution. Prefer `agent` or `manual` unless you
  specifically want unattended patching and control the whole chain.
- **Fail closed, always.** Unsigned, wrongly signed, oversized,
  traversing or non-compiling packages are rejected and the running
  version is untouched. If you ever see an update succeed that you
  did not expect, treat it as a security incident: disable
  self-update (`SELF_UPDATE_ENABLED=false`, restart), preserve the
  audit log, and rotate the admin token and signing key.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Update endpoints refuse / report disabled | `SELF_UPDATE_ENABLED` is not `true`, or the bridge was not restarted after editing `.env`. Check `GET /api/admin/update/status`. |
| `check` finds nothing | Source variables unset or pointing at the wrong repo; no release/package published there yet; or the published package version is not newer. Verify the env pinning, not the API — the API cannot repoint sources. |
| Package rejected: signature | Signed with a different private key than the configured public key, manifest modified after signing, or no public key configured. Re-sign with `scripts/sign_release.py` and confirm `SELF_UPDATE_PUBLIC_KEY` / `SELF_UPDATE_PUBLIC_KEY_FILE`. This rejection is the system working. |
| Package rejected: checksum / traversal / symlink | Package contents do not match `manifest.json`, or the archive contains absolute/`..` paths or escaping symlinks. Rebuild the package with the signing script; do not hand-edit a signed package. |
| Package rejected: too large | Package exceeds `SELF_UPDATE_MAX_PACKAGE_BYTES`. Confirm you are pushing the bridge package (not a full repo/image), or raise the cap deliberately in `.env`. |
| `push` refused | `SELF_UPDATE_AGENT_PUSH_ENABLED` is not `true`, or self-update is disabled, or the caller lacks the `admin` scope. |
| `apply` in `manual` mode installs nothing | That is `manual` mode working as designed: check-only. Switch to `agent` (or `auto`) in `.env` and restart if you want installs. |
| Bridge restarted but version unchanged | The health check failed or the new code crash-looped and automatic rollback restored the previous version. Check `GET /api/admin/update/status` and the container logs for the failed version's error. |
| New version healthy but misbehaving | `POST /api/admin/update/rollback` to return to the retained previous version, then investigate before re-applying. |
| Bridge runs image code instead of updated code | `SELF_UPDATE_DIR/current` is missing — the data volume was wiped/recreated, or `SELF_UPDATE_DIR` points somewhere new. The wrapper falls back to the image code by design; re-apply the update, and check your volume mounts. |
| Updates stopped after a volume restore | Restoring an old data volume also restores the old `current` symlink and update state. Check status, then check/apply again. |

## Turning it off

Set `SELF_UPDATE_ENABLED=false` and restart. The bridge keeps running
whatever code `current` points at, stops checking/downloading, and
the update endpoints refuse installs. Manual upgrades (git pull /
new image, see [deployment.md](deployment.md#upgrading)) keep working
whether self-update is on or off — deploying a fresh image is also
how you recover if the update directory itself is damaged.
