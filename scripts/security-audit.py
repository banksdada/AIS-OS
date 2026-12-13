#!/usr/bin/env python3
"""Global security audit — scores repos against global_test.md (9 items).

Read-only: never writes to the target repo. Usage:
  python3 scripts/security-audit.py [--out audits/security-YYYY-MM-DD]
Exit code 0 always (report is the product); findings are heuristic —
every verdict cites evidence files so a human can confirm fast.
"""
import argparse, datetime, json, os, re, subprocess, sys

# Tier 1 = dynamic (login/DB/email/paid API). Tier 2 = static Coolify sites.
REPOS = {
    "Tier1": [
        ("AIS-OS", "."),
        ("businessbots (sorted-app)", "projects/sorted-app"),
        ("instant-quoting-system (sweet-soul-django)", "projects/sweet-soul-django"),
        ("speakrite", "/Users/banksdada/Desktop/speakrite"),
        ("rdv-elite-tutors", "/Users/banksdada/Desktop/rdv-elite-tutors"),
        ("money-leaks", "/Users/banksdada/Desktop/10kwebsites/money-leaks"),
        ("dickinson-professional-portfolio", "/Users/banksdada/Desktop/dickinson-professional-portfolio"),
        ("quick-stack (backbone)", "projects/quick-stack"),
    ],
    "Tier2": [
        ("advisoraconnect-clone", "projects/advisoraconnect-clone"),
        ("scroll-craft", "scroll-craft"),
        ("sweet-soul-guestinn", "workspace/sweet-soul-guest-inn"),
        ("gf-accountants-demo", "/Users/banksdada/Desktop/Projects/GF Accountant/gf-accountants-demo"),
        ("productcaregroup", "/Users/banksdada/Desktop/Projects/ProductCareGroup"),
        ("gsap-awwwaard", "/Users/banksdada/Desktop/gsap-awwwards-website"),
    ],
}
SKIP = ("node_modules/", "vendor/", ".git/", "dist/", "build/", ".next/",
        "__pycache__/", "staticfiles/", "target/")
TEST = ("test", "spec", "fixture", "seed", "example", "sample")
BIN = (".lock", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".woff",
       ".woff2", ".mp4", ".ico", ".pdf", ".zip", ".sqlite3", ".db")

CHECKS = [
    # (id, item_no, label, regex, severity_if_absent, applies_to)
    ("cost_email", 1, "Email-sending code found", r"smtplib|send_mail|EmailMessage|resend|sendgrid|mailgun|postmark|nodemailer|createTransport|Mail::|->send\(|mailer", "info", "all"),
    ("cost_sms_paid", 1, "SMS / paid-API code found", r"twilio|vonage|openai|anthropic|stripe|paypal|\bkie\b|fal\.ai|replicate|META_WHATSAPP|whatsapp.*api", "info", "all"),
    ("rate_limit", 1, "Server-side rate limit / throttle", r"rate.?limit|throttle|slowapi|express-rate-limit|RateLimiter|limiter|429", "HIGH", "dynamic"),
    ("daily_cap", 1, "Daily spend cap / quota hard-stop", r"daily.{0,20}(cap|limit|quota|budget)|DAILY_(CAP|LIMIT|QUOTA|BUDGET)|spending.?cap|AI_DAILY_BUDGET|check_daily_budget|DailySpendCap", "HIGH", "dynamic"),
    ("email_domain_check", 1, "Signup rejects non-existent email domains (MX check)", r"MX record|get_mx|mx_records|check_mx|valid_email.*domain|email_validator|disposable", "MED", "dynamic"),
    ("resend_cooldown", 1, "10-minute resend cooldown", r"cooldown|last_sent|resend.{0,20}(10|600)|throttle.*email|email.*throttle", "MED", "dynamic"),
    ("debug_prod", 2, "Debug OFF in production config", r"APP_DEBUG\s*=\s*false|DEBUG\s*=\s*False|config/settings/prod|settings_prod|production\.py|docs_url=None if|IS_PRODUCTION|assert_production_safe", "HIGH", "dynamic"),
    ("debug_true_risk", 2, "WARNING: debug=true found outside tests/dev", r"APP_DEBUG\s*=\s*true(?!.*test)|DEBUG\s*=\s*True|debug:\s*true", "HIGH", "dynamic"),
    ("error_pages", 2, "Custom 404/500 error pages", r"handler404|handler500|errors/404|errors/500|views/errors|\+error\.|error\.tsx|404\.tsx|500\.tsx|error-404|error-500|not-found\.tsx|global-error", "MED", "all"),
    ("admin_env_path", 3, "Admin path from environment variable", r"ADMIN_(PATH|URL|SLUG)|admin.*env\(|env\(['\"]ADMIN", "MED", "dynamic"),
    ("two_factor", 3, "Two-factor login for admins", r"two.?factor|2fa|totp|authenticator|pyotp|webauthn|google2fa|PANEL_MFA|MFA_ENFORCED", "HIGH", "dynamic"),
    ("login_lockout", 3, "Failed-login limit / lockout", r"lockout|MAX_ATTEMPTS|failed.{0,15}attempt|login.*throttl|throttl.*login|decayMinutes|tooManyAttempts|RateLimiter|admin_fail|login_locked_out", "HIGH", "dynamic"),
    ("security_headers", 4, "Security headers (CSP/HSTS/X-Frame-Options...)", r"Content-Security-Policy|X-Frame-Options|Strict-Transport-Security|add_header|SecurityHeaders|helmet", "MED", "all"),
    ("cors_wildcard", 4, "WARNING: CORS wildcard (*)", r"Access-Control-Allow-Origin.{0,10}\*|allow_origins\s*=\s*\[\s*['\"]\*['\"]|CORS_ALLOW_ALL_ORIGINS\s*=\s*True", "MED", "dynamic"),
    ("captcha", 4, "Captcha/Turnstile on public forms", r"turnstile|recaptcha|hcaptcha|captcha", "MED", "all"),
    ("upload_surface", 4, "File-upload surface present", r"multer|UploadedFile|request\.files|FileUpload|uploadstore|storeAs\(|->move\(|Inertia.*file|type=.file.", "info", "all"),
    ("sentry", 5, "Sentry (or equivalent) wired", r"sentry", "MED", "dynamic"),
    ("error_admin_page", 5, "Admin page to read server errors", r"error.?log.{0,20}admin|admin.{0,20}error.?log|ErrorLog|LogViewer|telescope", "MED", "dynamic"),
    ("health_endpoint", 5, "Health/uptime endpoint", r"/health|healthcheck|health_check|healthz|\(['\"]/up['\"]|Route::get\(['\"]/up", "LOW", "all"),
    ("ext_timeout_fallback", 6, "Graceful failure when external service is down (timeout + friendly error)", r"timeout\s*=|httpx\.|requests\.(get|post).*timeout|try:[\s\S]{0,200}except.*(Error|Exception)|rescue_from|ApiException", "MED", "dynamic"),
    ("spf_dkim_dmarc_doc", 7, "SPF/DKIM/DMARC records documented", r"DKIM|DMARC|v=spf1|_dmarc", "MED", "dynamic"),
    ("email_test_cmd", 7, "Test-email command present", r"send.?test.?mail|mail:test|test.?email|email:test|send_test_email", "LOW", "dynamic"),
    ("bounce_suppression", 7, "Bounced-address suppression", r"bounce|suppression|invalid.?email.?list|do.?not.?email", "MED", "dynamic"),
    ("maintenance_mode", 8, "Maintenance mode toggle (down + read-only)", r"maintenance.?mode|MAINTENANCE_MODE|down\(\)|read.?only.?mode|readonly_mode", "MED", "dynamic"),
    ("db_backup_offserver", 9, "Scheduled off-server DB backup", r"pg_dump|mysqldump|mongodump|rclone.*backup|restic|borg create|s3.*backup|backup.*s3|R2.*backup", "HIGH", "dynamic"),
    ("restore_runbook", 9, "Backup restore runbook/doc", r"restore.{0,30}backup|backup.{0,30}restore|pg_restore|psql\s+.*<\s", "MED", "dynamic"),
    ("dependabot_actions", 4, "Dependabot or CI security workflow", r"dependabot|gitleaks|codeql|npm audit|pip-audit", "LOW", "all"),
]

def git(root, *args):
    try:
        return subprocess.run(["git", "-C", root, *args], capture_output=True,
                              text=True, timeout=15).stdout.strip()
    except Exception:
        return ""

def tracked(root):
    return [f for f in git(root, "ls-files").splitlines() if f]

def read(root, rel, cap=250_000):
    try:
        with open(os.path.join(root, rel), errors="ignore") as fh:
            return fh.read(cap)
    except OSError:
        return ""

def detect_framework(root, files):
    fw = set()
    joined = "\n".join(files)
    if "artisan" in files or "composer.json" in files: fw.add("Laravel/PHP")
    if "manage.py" in files or "pyproject.toml" in files: fw.add("Django/Python")
    if re.search(r"/main\.py$|^main\.py$", joined, re.M): fw.add("FastAPI/Python")
    if "package.json" in files: fw.add("Node")
    if "next.config.js" in files or re.search(r"(^|/)next\.config\.", joined): fw.add("Next.js")
    if "vite.config.js" in files or "vite.config.ts" in files: fw.add("Vite/React")
    if "Dockerfile" in files or "docker-compose.yml" in files: fw.add("Docker/Coolify")
    return sorted(fw) or ["static?"]

def audit(name, rel):
    root = rel if os.path.isabs(rel) else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", rel)
    root = os.path.normpath(root)
    files = tracked(root)
    # corpus: non-test, non-binary tracked text, capped per file
    corpus, is_test = [], {}
    for f in files:
        if any(s in f for s in SKIP) or f.endswith(BIN): continue
        low = f.lower()
        t = any(tok in low for tok in TEST)
        is_test[f] = t
        if not t: corpus.append((f, read(root, f)))
    fw = detect_framework(root, files)
    dynamic = any(x in fw for x in ("Laravel/PHP", "Django/Python", "FastAPI/Python", "Next.js")) \
        or any(re.search(r"models\.py$|settings", f) for f in files)
    findings = []
    for cid, item, label, pat, sev, applies in CHECKS:
        warn = label.startswith("WARNING")
        evidence = [f for f, txt in corpus if re.search(pat, txt, re.I)][:4]
        if cid == "debug_true_risk":
            evidence = [f for f in evidence if os.path.basename(f) not in ("dev.py", "local.py")]
        applies_ok = applies == "all" or (applies == "dynamic" and dynamic)
        if warn:
            if evidence:
                findings.append(dict(item=item, check=cid, label=label, severity=sev,
                                     status="RISK", evidence=evidence,
                                     recommendation="Remove/confirm: only acceptable in dev/test config, never production."))
            continue
        if not applies_ok:
            status, severity = "N/A", "info"
        elif evidence:
            status, severity = "present", "info"
        else:
            status, severity = "missing", sev
        findings.append(dict(item=item, check=cid, label=label, severity=severity,
                             status=status, evidence=evidence))
    recs = {
        "cost_email": "Map every mail endpoint; add per-IP+per-user rate limit and daily cap (see #1).",
        "cost_sms_paid": "Map every paid-API call site; add daily budget hard-stop + alert (see #1/#6).",
        "rate_limit": "Add server-side throttle (per-IP AND per-user) on ALL cost/auth endpoints.",
        "daily_cap": "Add a persisted daily counter per provider that returns 429/503 when hit.",
        "email_domain_check": "MX-lookup check on signup/contact addresses before sending.",
        "resend_cooldown": "Store last-sent timestamp per address; block re-sends for 10 minutes.",
        "debug_prod": "Hard-set debug off in prod settings; assert at boot when APP_ENV=production.",
        "error_pages": "Build branded 404 + 500 pages; catch-all exception handler returning them.",
        "admin_env_path": "Read admin route from env (ADMIN_PATH), default off.",
        "two_factor": "Require TOTP/WebAuthn for admin accounts.",
        "login_lockout": "Lock/throttle after N failed attempts (e.g. 5 in 15 min).",
        "security_headers": "Add CSP, HSTS, X-Frame-Options, nosniff, Referrer-Policy at proxy/app.",
        "cors_wildcard": "Restrict CORS to known origins; never '*' with credentials.",
        "captcha": "Add Turnstile/hCaptcha to public forms (cheap bot shield).",
        "sentry": "Add Sentry SDK (free tier) — errors with URL, user, stack trace.",
        "error_admin_page": "Expose one admin page listing recent server errors (or use Sentry UI).",
        "health_endpoint": "Add /health (200 + DB ping); point UptimeRobot/Better Stack at it.",
        "ext_timeout_fallback": "Timeout every outbound call; show friendly message + alert owner on failure.",
        "spf_dkim_dmarc_doc": "Publish exact DNS records for the sending domain; document in repo.",
        "email_test_cmd": "Add one-command test send (artisan/manage.py/script) and run it.",
        "bounce_suppression": "Record hard bounces; never email that address again.",
        "maintenance_mode": "Admin-toggleable closed + read-only modes; admins bypass.",
        "db_backup_offserver": "Nightly pg_dump/mysqldump -> off-server storage (R2/S3) with retention.",
        "restore_runbook": "Document + rehearse restore into a scratch DB; verify row counts.",
        "dependabot_actions": "Enable Dependabot + gitleaks + CodeQL in .github.",
    }
    for f in findings:
        if f["status"] in ("missing", "RISK") and f["check"] in recs:
            f["recommendation"] = recs[f["check"]]
    tracked_env = [f for f in files if f == ".env"]
    if tracked_env:
        findings.append(dict(item=4, check="committed_env", label=".env COMMITTED TO GIT",
                             severity="CRITICAL", status="RISK", evidence=tracked_env,
                             recommendation="Rotate every secret in it and purge from history."))
    has_forms = any(re.search(r"<form|method=.POST|type=.submit|onSubmit", txt, re.I)
                    for _, txt in corpus[:200])
    return dict(name=name, root=root, remote=git(root, "remote", "get-url", "origin"),
                branch=git(root, "branch", "--show-current"),
                dirty=len([l for l in git(root, "status", "--porcelain").splitlines() if l]),
                last_commit=git(root, "log", "-1", "--format=%cs %h"),
                framework=fw, dynamic=bool(dynamic), tracked_files=len(files),
                has_public_forms=bool(has_forms), findings=findings)

def risk_score(findings):
    w = {"CRITICAL": 25, "HIGH": 10, "MED": 4, "LOW": 1, "info": 0}
    return sum(w.get(f["severity"], 0) for f in findings if f["status"] in ("missing", "RISK"))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    today = datetime.date.today().isoformat()
    outdir = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                   "audits", f"security-{today}")
    os.makedirs(outdir, exist_ok=True)
    allr = []
    lines = [f"# Security audit vs global_test.md — {today}\n",
             "Read-only heuristic scan (scripts/security-audit.py). `missing` = no evidence in code; verifier must confirm before fixing.\n"]
    for tier, repos in REPOS.items():
        lines.append(f"\n## {tier}\n")
        for name, rel in repos:
            r = audit(name, rel)
            r["risk_score"] = risk_score(r["findings"])
            allr.append({**r, "tier": tier})
            sev = {}
            for f in r["findings"]:
                if f["status"] in ("missing", "RISK"): sev[f["severity"]] = sev.get(f["severity"], 0) + 1
            lines.append(f"### {r['name']} — risk {r['risk_score']}  [{', '.join(r['framework'])}] "
                         f"dynamic={r['dynamic']} dirty={r['dirty']} last={r['last_commit']}\n"
                         f"remote: {r['remote'] or '-'} | findings: "
                         + ", ".join(f"{k}×{v}" for k, v in sorted(sev.items())) + "\n")
            for f in r["findings"]:
                if f["status"] in ("missing", "RISK"):
                    ev = (" — evidence: " + ", ".join(f["evidence"])) if f["evidence"] else ""
                    lines.append(f"- **#{f['item']} [{f['severity']}] {f['label']}**{ev}"
                                 + (f" → {f['recommendation']}" if f.get("recommendation") else ""))
            lines.append("")
    with open(os.path.join(outdir, "scan.json"), "w") as fh:
        json.dump(allr, fh, indent=2)
    with open(os.path.join(outdir, "REPORT.md"), "w") as fh:
        fh.write("\n".join(lines))
    print(f"Wrote {outdir}/REPORT.md and scan.json ({len(allr)} repos)")
    for r in sorted(allr, key=lambda x: -x["risk_score"]):
        print(f"  risk={r['risk_score']:>3}  {r['tier']}  {r['name']}  [{','.join(r['framework'])}]")

if __name__ == "__main__":
    main()
