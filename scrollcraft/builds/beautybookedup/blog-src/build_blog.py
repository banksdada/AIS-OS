#!/usr/bin/env python3
"""Beauty Booked Up blog builder.

Each post is a small JSON file in blog-src/posts/<slug>.json. This script checks
every post against the house rules, then writes:
  blog/<slug>.html   one page per post
  blog/index.html    the list of all posts, newest first
  sitemap.xml        every public page, so Google can find the posts

Usage (from the beautybookedup folder):
  python3 blog-src/build_blog.py            check and build everything
  python3 blog-src/build_blog.py --check    check only, write nothing

It exits with an error (and writes nothing) if any post breaks a rule.
Standard library only, so it runs anywhere.
"""
import html
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POSTS_DIR = ROOT / "blog-src" / "posts"
OUT_DIR = ROOT / "blog"
SITE = "https://beautybookedup.co.uk"
CTA_URL = "https://www.supersaas.co.uk/schedule/beautybookedup/Consultation"
BYLINE = "The Beauty Booked Up team"
GTM_ID = "GTM-N3GX4LCK"

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MIN_WORDS = 600
MAX_WORDS = 1800
MAX_TITLE = 70
MAX_DESC = 160
# Claims we never make automatically.
BANNED = [
    "guaranteed", "guarantee ", "100%", "risk-free", "double your", "triple your",
    "overnight", "get rich", "best in", "number one", "#1",
]
# Topics that must cite an official source.
OFFICIAL_TOPICS = ["hmrc", "vat", "self assessment", "self-assessment", "tax", "national insurance",
                   "gdpr", "ico", "insurance", "legal", "law"]
OFFICIAL_DOMAINS = ("gov.uk", "ico.org.uk", "legislation.gov.uk", "nhs.uk")
PAGES = ["index.html", "blog.html", "privacy.html", "terms.html", "cookies.html"]


class PostError(Exception):
    pass


def words(text):
    return len(re.findall(r"[A-Za-z0-9£'’-]+", text))


def post_text(p):
    parts = [p["title"], p["intro"]]
    for s in p["sections"]:
        parts.append(s["heading"])
        parts.extend(s["paragraphs"])
        parts.extend(s.get("bullets", []))
    for f in p.get("faq", []):
        parts.extend([f["q"], f["a"]])
    return " ".join(parts)


def validate(p, slug):
    errs = []
    need = ["slug", "title", "description", "keyword", "date", "intro", "sections"]
    for k in need:
        if not p.get(k):
            errs.append(f"missing '{k}'")
    if errs:
        raise PostError(f"{slug}: " + "; ".join(errs))
    if p["slug"] != slug:
        errs.append(f"slug '{p['slug']}' does not match file name '{slug}'")
    if not SLUG_RE.match(p["slug"]):
        errs.append("slug must be lowercase letters, numbers and hyphens")
    try:
        d = datetime.strptime(p["date"], "%Y-%m-%d").date()
        if d > date.today():
            errs.append("date is in the future")
    except ValueError:
        errs.append("date must look like 2026-12-18")
    if len(p["title"]) > MAX_TITLE:
        errs.append(f"title longer than {MAX_TITLE} characters")
    if len(p["description"]) > MAX_DESC:
        errs.append(f"description longer than {MAX_DESC} characters")
    if p["keyword"].lower() not in (p["title"] + " " + p["intro"]).lower():
        errs.append("the target keyword must appear in the title or opening paragraph")
    if len(p["sections"]) < 4:
        errs.append("needs at least 4 sections")
    for s in p["sections"]:
        if not s.get("heading") or not s.get("paragraphs"):
            errs.append("every section needs a heading and paragraphs")
    text = post_text(p)
    n = words(text)
    if n < MIN_WORDS:
        errs.append(f"only {n} words, minimum {MIN_WORDS}")
    if n > MAX_WORDS:
        errs.append(f"{n} words, maximum {MAX_WORDS}")
    low = text.lower()
    for b in BANNED:
        if b in low:
            errs.append(f"banned claim wording: '{b.strip()}'")
    if "£" in text and not p.get("money_checked"):
        errs.append("contains a £ figure: only allowed when 'money_checked' is true and the figure is in 'sources'")
    if any(re.search(r"\b" + re.escape(t) + r"\b", low) for t in OFFICIAL_TOPICS):
        srcs = p.get("sources", [])
        if not any(any(dom in s.get("url", "") for dom in OFFICIAL_DOMAINS) for s in srcs):
            errs.append("tax/legal/insurance topic needs at least one official source (gov.uk, ico.org.uk)")
    for s in p.get("sources", []):
        if not (s.get("url", "").startswith("https://") and s.get("title")):
            errs.append("each source needs a title and an https URL")
    if "<" in text or ">" in text:
        errs.append("plain text only: no HTML tags in post fields")
    if errs:
        raise PostError(f"{slug}: " + "; ".join(errs))


def e(s):
    return html.escape(s, quote=True)


def render_post(p):
    body = []
    for s in p["sections"]:
        body.append(f"  <h2>{e(s['heading'])}</h2>")
        for para in s["paragraphs"]:
            body.append(f"  <p>{e(para)}</p>")
        if s.get("bullets"):
            body.append("  <ul>" + "".join(f"<li>{e(b)}</li>" for b in s["bullets"]) + "</ul>")
    faq_html, faq_ld = "", None
    if p.get("faq"):
        faq_html = "  <h2>Quick answers</h2>\n" + "\n".join(
            f"  <h3>{e(f['q'])}</h3>\n  <p>{e(f['a'])}</p>" for f in p["faq"]
        )
        faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": f["q"],
             "acceptedAnswer": {"@type": "Answer", "text": f["a"]}} for f in p["faq"]]}
    src_html = ""
    if p.get("sources"):
        src_html = "  <h2>Sources</h2>\n  <ul>" + "".join(
            f'<li><a href="{e(s["url"])}" target="_blank" rel="noopener noreferrer">{e(s["title"])}</a></li>'
            for s in p["sources"]) + "</ul>"
    nice = datetime.strptime(p["date"], "%Y-%m-%d").strftime("%-d %B %Y")
    article_ld = {"@context": "https://schema.org", "@type": "Article", "headline": p["title"],
                  "datePublished": p["date"], "dateModified": p["date"],
                  "author": {"@type": "Organization", "name": "Beauty Booked Up"},
                  "publisher": {"@type": "Organization", "name": "Beauty Booked Up"},
                  "description": p["description"],
                  "mainEntityOfPage": f"{SITE}/blog/{p['slug']}.html"}
    ld = [article_ld] + ([faq_ld] if faq_ld else [])
    ld_tags = "\n".join(f'<script type="application/ld+json">\n{json.dumps(x, ensure_ascii=False)}\n</script>' for x in ld)
    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(p['title'])} · Beauty Booked Up</title>
<meta name="description" content="{e(p['description'])}">
<link rel="canonical" href="{SITE}/blog/{p['slug']}.html">
<meta property="og:type" content="article">
<meta property="og:title" content="{e(p['title'])}">
<meta property="og:description" content="{e(p['description'])}">
<meta property="og:url" content="{SITE}/blog/{p['slug']}.html">
<meta property="og:image" content="{SITE}/assets/og-image.png">
<link rel="icon" href="/assets/favicon.jpg" type="image/jpeg">
<link rel="stylesheet" href="/scrollcraft.css">
<link rel="stylesheet" href="/app.css">
<link rel="stylesheet" href="/docs.css">
{ld_tags}
</head>
<body class="doc-page">
<header class="site-bar">
  <a class="brand" href="/index.html"><img class="brand__mark" src="/assets/logo.jpg" alt="" width="32" height="32"><span class="brand__name">Beauty Booked Up</span></a>
  <a class="bar-cta" href="{CTA_URL}" target="_blank" rel="noopener noreferrer">Book a free call</a>
</header>
<main class="doc">
  <p class="meta"><a href="/blog/index.html">All tips</a> · {nice} · {e(BYLINE)}</p>
  <h1>{e(p['title'])}</h1>
  <p class="lede">{e(p['intro'])}</p>

{chr(10).join(body)}

{faq_html}

{src_html}

  <h2>Want a hand with it?</h2>
  <p>Book a free call and we will look at what is working now, what is taking up your time and which step will make the biggest difference for your business.</p>
  <div class="links">
    <a href="{CTA_URL}" target="_blank" rel="noopener noreferrer">Book a free call</a>
    <a href="/index.html">See the services</a>
  </div>

  <p class="meta" style="margin-top:var(--sc-6);">Analytics only run if you accept the cookie choice. General information, not legal, tax or financial advice.</p>

  <footer>
    <p>{e(BYLINE)} · Beauty Booked Up · Wigan, Manchester and the North West</p>
    <p><a href="/privacy.html">Privacy</a> · <a href="/cookies.html">Cookies</a> · <a href="/terms.html">Terms</a></p>
  </footer>
</main>
<script src="/consent.js" data-gtm-id="{GTM_ID}" defer></script>
</body>
</html>
"""


def render_index(posts):
    items = "\n".join(
        f'  <h2><a href="/blog/{p["slug"]}.html">{e(p["title"])}</a></h2>\n'
        f'  <p class="meta">{datetime.strptime(p["date"], "%Y-%m-%d").strftime("%-d %B %Y")}</p>\n'
        f'  <p>{e(p["description"])}</p>' for p in posts)
    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Free tips for beauty businesses · Beauty Booked Up</title>
<meta name="description" content="Practical tips for beauticians in Wigan and Manchester on getting found, getting booked and saving admin time.">
<link rel="canonical" href="{SITE}/blog/index.html">
<link rel="icon" href="/assets/favicon.jpg" type="image/jpeg">
<link rel="stylesheet" href="/scrollcraft.css">
<link rel="stylesheet" href="/app.css">
<link rel="stylesheet" href="/docs.css">
</head>
<body class="doc-page">
<header class="site-bar">
  <a class="brand" href="/index.html"><img class="brand__mark" src="/assets/logo.jpg" alt="" width="32" height="32"><span class="brand__name">Beauty Booked Up</span></a>
  <a class="bar-cta" href="{CTA_URL}" target="_blank" rel="noopener noreferrer">Book a free call</a>
</header>
<main class="doc">
  <h1>Free tips for beauty businesses</h1>
  <p class="lede">Practical ideas for getting found, getting booked and saving time. Newest first.</p>
{items}
  <h2><a href="/blog.html">How to fill your diary without living on your phone</a></h2>
  <p class="meta">25 November 2026</p>
  <p>Seven practical steps for beauty businesses in Wigan and Manchester.</p>
  <footer>
    <p>Beauty Booked Up · Wigan, Manchester and the North West</p>
    <p><a href="/privacy.html">Privacy</a> · <a href="/cookies.html">Cookies</a> · <a href="/terms.html">Terms</a></p>
  </footer>
</main>
<script src="/consent.js" data-gtm-id="{GTM_ID}" defer></script>
</body>
</html>
"""


def render_sitemap(posts):
    urls = [f"{SITE}/", f"{SITE}/blog.html", f"{SITE}/blog/index.html"] + \
           [f"{SITE}/{n}" for n in ("privacy.html", "terms.html", "cookies.html")] + \
           [f"{SITE}/blog/{p['slug']}.html" for p in posts]
    body = "\n".join(f"  <url><loc>{u}</loc></url>" for u in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}\n</urlset>\n'


def load_all():
    posts = []
    for f in sorted(POSTS_DIR.glob("*.json")):
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as ex:
            raise PostError(f"{f.stem}: not valid JSON ({ex})")
        validate(p, f.stem)
        posts.append(p)
    slugs = [p["slug"] for p in posts]
    if len(slugs) != len(set(slugs)):
        raise PostError("duplicate slugs")
    kws = [p["keyword"].lower() for p in posts]
    if len(kws) != len(set(kws)):
        raise PostError("two posts target the same keyword")
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)
    return posts


def main(argv):
    check_only = "--check" in argv
    try:
        posts = load_all()
    except PostError as ex:
        print(f"BLOCKED: {ex}", file=sys.stderr)
        return 1
    if check_only:
        print(f"OK: {len(posts)} post(s) pass every rule")
        return 0
    OUT_DIR.mkdir(exist_ok=True)
    keep = {f"{p['slug']}.html" for p in posts} | {"index.html"}
    for old in OUT_DIR.glob("*.html"):
        if old.name not in keep:
            old.unlink()
    for p in posts:
        (OUT_DIR / f"{p['slug']}.html").write_text(render_post(p), encoding="utf-8")
    (OUT_DIR / "index.html").write_text(render_index(posts), encoding="utf-8")
    (ROOT / "sitemap.xml").write_text(render_sitemap(posts), encoding="utf-8")
    print(f"Built {len(posts)} post(s), blog/index.html and sitemap.xml")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
