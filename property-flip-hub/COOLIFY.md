# Deploy Sourced to Coolify

This app is a single Python container with two runtime files and a folder of
generated drafts. Coolify builds `property-flip-hub/Dockerfile`, terminates TLS,
and mounts one persistent volume at `/data`.

**Do not deploy without the volume.** Without it, every redeploy wipes
`properties.json`, `offers.json`, the generated drafts and the owner session
secret.

## What you need before starting

1. This folder committed and pushed to the branch Coolify watches. The data files
   and secrets are gitignored, so they are not pushed.
2. A domain or subdomain, for example `property.webawesome.co.uk`, with a DNS
   `A` record pointing at the Coolify server.
3. Access to the Coolify project where the app should live.

## Coolify settings

Create a new resource from the `github.com/banksdada/AIS-OS` repository (or your
fork) and use these settings:

| Setting | Value |
| --- | --- |
| Branch | `main` |
| Build pack | **Dockerfile** |
| Base directory | `/property-flip-hub` |
| Dockerfile location | `/Dockerfile` |
| Ports exposes | `8000` |
| Domain | `https://property.example.com` → target port `8000` |
| Replicas | `1` |

The base directory matters. The repository root has its own Dockerfile for the
AI OS; Coolify must build the one inside `property-flip-hub`.

## Environment variables

Add these in the resource's **Environment** tab. Never put them in Git.

| Key | Value |
| --- | --- |
| `SOURCED_ADMIN_PASSWORD` | A long random password. Generate one with `openssl rand -base64 24`. |
| `SOURCED_SECURE_COOKIE` | `1` when the public URL is HTTPS. |
| `SOURCED_SMTP_HOST` | Optional. Submission host, e.g. `smtp.enmail.co`. |
| `SOURCED_SMTP_PORT` | Optional. `587` (STARTTLS) or `465` (implicit TLS). |
| `SOURCED_SMTP_USER` | Optional. Mailbox username, e.g. `info@webawesome.co.uk`. |
| `SOURCED_SMTP_PASSWORD` | Optional. Mailbox password — set it only in Coolify, never in Git. |
| `SOURCED_NOTIFY_EMAIL` | Optional. Inbox that receives a notification per new offer. |
| `SOURCED_FROM_EMAIL` | Optional sender, e.g. `Sourced <info@webawesome.co.uk>` (the default). |

`SOURCED_DATA_DIR=/data` is already set in the image. Only override it if you
also move the volume mount to the same path.

With the `SOURCED_SMTP_*` variables and `SOURCED_NOTIFY_EMAIL` set, each new
offer sends the owner an email (investor, amount, message) and, when the
investor provided an email address, an acknowledgement — all through your
own mailbox's SMTP server (STARTTLS on 587, implicit TLS on 465). Set the
password only in Coolify's Environment tab. Notification failures are
logged as `[notify] ...` in the container log and never block an offer.

If you skip `SOURCED_ADMIN_PASSWORD`, the first boot generates a password and
prints it once in the deployment logs. Setting the variable is cleaner and means
the password never appears in logs.

## Persistent storage

In the resource's **Persistent Storage** (or **Volumes**) section:

- **Name:** `sourced-data`
- **Mount path / destination:** `/data`

The image creates `/data` owned by uid `10001`, which is the user the container
runs as. A named volume keeps that ownership. If you use a bind mount instead,
`chown 10001:10001` the host directory first.

The volume holds:

```text
/data/properties.json
/data/offers.json
/data/content/posts/<id>.json
/data/.admin-auth.json      # only when no env password is set
/data/.session-secret
```

Back this volume up. It contains private addresses and investor PII.

## Deploy

1. Create the resource with the settings above.
2. Add the environment variables.
3. Add the volume at `/data`.
4. Set the domain and wait for DNS, then enable HTTPS in Coolify.
5. Click **Deploy**.
6. Watch the build log. A healthy boot ends with:

   ```text
   Sourced deal room listening on http://localhost:8000/
   Admin password: set by SOURCED_ADMIN_PASSWORD.
   ```

7. Open these URLs:

   - `https://your-domain/` — public register
   - `https://your-domain/login` — owner sign-in
   - `https://your-domain/admin` — owner desk
   - `https://your-domain/api/health` — should return `{"status": "ok"}`

The first boot creates empty `properties.json`, `offers.json` and
`content/posts/` on the fresh volume. Add the first property from `/admin` or
from the container terminal with `add_property.py`.

## Verify the volume survives a redeploy

1. Add a real property from `/admin`.
2. Note its reference, for example `p1`.
3. In Coolify, click **Redeploy**.
4. Open the public page and confirm `p1` is still listed.

If it disappears, the volume is not mounted at `/data`, or `SOURCED_DATA_DIR`
was changed. Fix that before adding real data.

## Owner password

**With `SOURCED_ADMIN_PASSWORD` set:** change the variable in Coolify and restart
the resource. The environment value wins; no file is used.

**Without the variable:** open the resource terminal and run:

```bash
python3 server.py --reset-password
```

It prints a new password once and writes the hash to `/data/.admin-auth.json`.
The running server reads that file on the next sign-in, so no restart is needed.
Sign out and back in.

## Backups

Use Coolify's volume backup or your VPS snapshot schedule. Test a restore before
you rely on it. The volume contains personal data; treat backups as sensitive.

A manual copy from the Coolify host (replace the container name):

```bash
docker cp <container>:/data ./sourced-data-backup
```

## Troubleshooting

**Build fails with "Dockerfile not found"**
The Base Directory is likely `/` instead of `/property-flip-hub`.

**502 or "no available server"**
Check the container log. Confirm the app is listening on `8000`, the domain
target port is `8000`, and `/api/health` returns 200 inside the container.

**Login page reloads without signing in**
The session cookie has `Secure` but the site is being served over HTTP. Use the
HTTPS URL, or set `SOURCED_SECURE_COOKIE=0` temporarily. Do not leave it at `0`
on a public HTTPS deployment.

**Data disappears after deploy**
The `/data` volume is missing or mounted at the wrong path. Check both the mount
path and `SOURCED_DATA_DIR`.

**Permission denied writing to `/data`**
A bind mount is owned by the wrong user. Use a named volume, or
`chown 10001:10001` the host directory.

**Password reset says the environment manages it**
`SOURCED_ADMIN_PASSWORD` is set. Change the variable instead.

## Constraints

- Run one replica. The JSON store uses an in-process lock and is not designed for
  multiple writers.
- This is a small, low-traffic tool. If you outgrow it, move the store to
  Postgres before adding replicas.
- Coolify's proxy handles HTTPS. The app itself speaks HTTP on port 8000 inside
  the container.
- Never expose `GET /api/offers` or `/admin` without the owner session.
- The public page is still `index, follow`. Change the meta tag to `noindex` if
  the register should stay out of search results.
