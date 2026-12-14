# Security deploy checklist — global_test.md HIGH + MED batches

Apply in this order. PRs reference `security/global-test-highs` branches
(HIGH+MED commits). Nothing here is merged yet — merge per repo, then
work down its section, top to bottom.

## 0. Repo-wide, before merging anything

- [ ] `gh auth refresh -h github.com -s workflow` (own terminal) → then
      `workflows/security.yml` (gitleaks) gets added to businessbots,
      speakrite, instant-quoting, quick-stack. Copies saved locally at
      `audits/security-2026-12-13/workflow-files/`.
- [ ] Rotate the Google OAuth client secret found by GitHub push
      protection in unpushed AIOS commits
      (`scripts/pyrunner/beautybookedup-docs-generator.py:336`); strip it
      to an env var before those commits are ever pushed. Local AIOS
      `main` is diverged (10 ahead / 23 behind origin) — reconcile
      deliberately, never force-push.
- [ ] Create Sentry projects (free tier) for: businessbots, speakrite,
      instant-quoting, rdv, AIS-OS — keep each DSN ready.
- [ ] Create/choose off-server backup storage (Cloudflare R2 or S3) and
      an rclone remote, e.g. `r2:backups`. This one target serves all
      `backup-db.sh` scripts below.

## 1. Static sites (merge anytime — headers/404 only, no env)

advisoraconnect-clone #1 · scroll-craft #1 · gf-accountants-demo #1 ·
gsap-awwwaard #1 · productcaregroup #1 (base `aios`) · money-leaks #1

- [ ] Merge + redeploy on Coolify (rebuild picks up new nginx.conf).
- [ ] Spot-check: `curl -I https://<site>/` shows the security headers;
      a nonsense URL shows the 404 page (gsap/scroll-craft SPA fallbacks
      still serve index for document routes — expected).

## 2. dickinsoncool #1

- [ ] Merge + redeploy. Optional env in Coolify: `ENQUIRY_DAILY_CAP=100`,
      `ENQUIRY_IP_HOURLY_CAP=5` (defaults already sane).
- [ ] Turnstile (optional): create site in Cloudflare dashboard for
      jdickinson.co.uk → set `TURNSTILE_SECRET_KEY` +
      `VITE_TURNSTILE_SITE_KEY` → redeploy → submit a test enquiry.
- [ ] Fix the stale local `origin` remote
      (`dickinson-professional-portfolio` → `dickinsoncool`).

## 3. businessbots #10 (Laravel, Filament admin+ops)

- [ ] Merge → deploy → `php artisan migrate` (adds `google2fa_secret`).
- [ ] Env: `LOGIN_LINK_DAILY_CAP=500`, `AI_DAILY_CAP=1000`,
      `SENTRY_LARAVEL_DSN=<dsn>`, `CSP_ENFORCE` left unset for now.
- [ ] Turnstile (optional): `TURNSTILE_SITE_KEY` + `TURNSTILE_SECRET_KEY`.
- [ ] Admins enrol 2FA at `/2fa/setup` (is_admin accounts only).
- [ ] Backup: Coolify scheduled command nightly →
      `bash scripts/backup-db.sh` with `BACKUP_RCLONE_REMOTE=r2:backups/businessbots`.
      Rehearse restore into a scratch DB (commands in script header).
- [ ] Email DNS for businessbots.com: follow `docs/EMAIL-DNS.md` in-repo
      (SPF → DKIM → DMARC `p=none` → tighten), verify with
      `php artisan mail:test you@example.com`.
- [ ] UptimeRobot: monitor `https://<domain>/up` + `/` every 5 min.

## 4. speakrite #6 (Laravel, Filament /app)

- [ ] Merge → deploy → `php artisan migrate` (`google2fa_secret`).
- [ ] Env: `WHISPER_DAILY_CAP=500`, `STRUCTURING_DAILY_CAP=1000`,
      `SENTRY_LARAVEL_DSN=<dsn>`.
- [ ] Turnstile (optional) on signup + sign-in-link forms.
- [ ] Admins/supervisors enrol at `/2fa/setup`.
- [ ] Backup: nightly `bash scripts/backup-db.sh` with
      `BACKUP_RCLONE_REMOTE=r2:backups/speakrite` (set `DB_CONNECTION=pgsql`
      + PG* env if production DB is Postgres; sqlite path otherwise).
- [ ] Email DNS: fill the sending domain from production
      `MAIL_FROM_ADDRESS`, then follow `docs/EMAIL-DNS.md` in-repo.
- [ ] UptimeRobot: `/up` + `/`.

## 5. instant-quoting #9 (Django)

- [ ] Merge → deploy. No migrations (constance setting only).
- [ ] Panel → AI settings: confirm `AI_DAILY_BUDGET_USD` (default $10/day).
- [ ] Env: `SENTRY_DSN=<dsn>` (init already coded, off when empty).
- [ ] Captcha (optional): `CAPTCHA_PROVIDER=turnstile` + keys.
- [ ] Backup: follow the repo's own §Backup in SECURITY/docs — Coolify
      schedule + off-server target still needed there.
- [ ] Uptime: monitor `/health` equivalent already documented in-repo.

## 6. rdv-elite-tutors (MED PR vs `rebuild/quick-stack`)

- [ ] Review the 3 newer local commits on the MED branch (first-admin
      bootstrap etc.) — they ride along in that PR.
- [ ] Env: `SENTRY_DSN=<dsn>` (optional), confirm production
      `AUTH_SECRET` + `ADMIN_TOTP_SECRET` are set (auth returns 503 without).
- [ ] Pre-existing failing test `test_same_email_deduped_within_window`
      needs a separate fix — not caused by the MED commit.
- [ ] Backup/Uptime: follow `SECURITY.md` §Backup / §Uptime in-repo.

## 7. AIS-OS #1 (this repo)

- [ ] Merge (cherry-picked branch; ignore the stale local branch of the
      same name in the AIOS folder — delete it after merge to avoid
      pushing the secret-bearing history over it).
- [ ] Env on Coolify: `ENVIRONMENT=production`,
      `SPEND_CAPS_JSON={"openai":5,"twilio":10}` (tune to reality),
      `SENTRY_DSN=<dsn>` + `pip install sentry-sdk` only if used,
      `MAINTENANCE_MODE`/`ADMIN_TOKEN` when you want maintenance switches.
- [ ] Backup: nightly `bash scripts/backup-db.sh` with
      `BACKUP_RCLONE_REMOTE=r2:backups/aios`; rehearse the tarball restore.
- [ ] UptimeRobot: `/health` + `/`.

## 8. quick-stack #1 (template, no deploy)

- [ ] Merge when ready. Nothing runs from it until template `main.py`
      is repaired (separate work) — then wire `security_pack` per
      `docs/SECURITY.md`.

## 9. After each merge: verify (2 minutes per app)

```bash
curl -sI https://<domain>/ | grep -iE "x-content-type|x-frame|strict-transport"
python3 scripts/security-audit.py   # from AIOS root — risk scores should stay at post-MED levels
```

Rollback: every schema change is additive/nullable (`google2fa_secret`);
reverting a merge is a normal `git revert` + redeploy. No data loss paths.

## Known remainders (not blockers, tracked separately)

- advisoraconnect-app: excluded by owner decision — still has HIGHs
  (CORS `*` default, no login lockout, unlimited magic-link mail).
- Laravel 91/78 composer advisories: Dependabot PRs will surface them;
  patch in batches (audit workflow is report-only until cleared).
- CSP enforce mode, bounce-suppression tables (Laravel), Filament
  admin-path-from-env: documented follow-ups per repo PR.
