# Sourced — private property register

A standalone property sourcing system: enlist opportunities, generate Instagram,
Facebook and TikTok post drafts, and collect investor offers in a private deal
room.

The public-facing brand is **Sourced**. The working folder is still
`property-flip-hub`; nothing in that path is exposed on the site.

Python 3.12+ standard library only. No pip installs, no external API calls, no
third-party credentials, and nothing is ever posted to a social network.

## Privacy model

The exact address and internal notes are stored locally but are **never** sent to
the public browser, the public API or the social drafts. Public output uses an
`area` label only.

| Where | What it sees |
| --- | --- |
| Public deal room | `title`, `area`, `price`, `status` |
| `GET /api/properties` | `id`, `title`, `area`, `price`, `status` |
| `GET /api/summary` | Offer count and total offered, no investor data |
| Social drafts | `title`, `area`, `price`, `status` |
| Owner desk | Full `address`, `notes`, and every offer with email and message |
| `properties.json` | Full `address` and internal `notes` |
| `offers.json` | Full offer, email and message |

When adding a property, pass `--area "North Leeds, LS6"`. If you leave it out,
the server derives a safe label: the outward postcode when the address ends in a
full UK postcode, otherwise the final comma-separated place name. If neither is
available it falls back to `Location shared on request`. House numbers and street
lines are never used as the public label.

The exact address is released to an investor only after you have reviewed their
offer. See **Before a public launch** for the identity and proof-of-funds checks
that should happen first.

## Owner access

The owner areas are behind a single password. There is no user table, no email
reset flow and no third-party auth service.

On the first run, `server.py` prints a generated password once:

```text
==================================================================
Admin password (shown once): <generated>
Sign in at http://localhost:8000/login
Reset later with: python3 server.py --reset-password
==================================================================
```

- The password is stored as a salted PBKDF2-SHA256 hash in `.admin-auth.json`
  (file mode `600`). The plain password is not stored.
- The session is an HMAC-signed, `HttpOnly`, `SameSite=Strict` cookie valid for
  12 hours. The signing secret lives in `.session-secret` (file mode `600`).
- Failed logins are throttled: 10 failures from one address within 10 minutes
  pause further attempts.
- Offer submissions are limited to 20 per address per 10 minutes.
- To reset the password: `python3 server.py --reset-password`.
- To manage the password from the environment instead:

  ```bash
  SOURCED_ADMIN_PASSWORD='a-long-password' python3 server.py
  ```

  The environment password takes precedence and is never printed. Behind an
  HTTPS proxy the session cookie is marked `Secure` automatically from
  `X-Forwarded-Proto`; set `SOURCED_SECURE_COOKIE=1` to force it, or `0` to
  disable it while testing over plain HTTP.
- Offer email notifications (optional, via SMTP): set `SOURCED_SMTP_HOST`,
  `SOURCED_SMTP_PORT` (587 STARTTLS or 465 implicit TLS), `SOURCED_SMTP_USER`,
  `SOURCED_SMTP_PASSWORD` and `SOURCED_NOTIFY_EMAIL` (your inbox) and every
  new offer emails you the investor, amount and message; if the investor
  gave an email, they get an acknowledgement too. `SOURCED_FROM_EMAIL` sets
  the sender header (default `Sourced <info@webawesome.co.uk>`). The SMTP
  password lives only in the deployment environment — never in code or Git.
  Notifications run in a background thread and never fail an offer
  submission; outcomes are logged as `[notify] ...`. With no SMTP password
  set, the register behaves exactly as before.
- The CLI writes files directly and therefore needs no login. Use it only on the
  machine or container that hosts the register.

## Quick start

From this folder:

```bash
python3 server.py
```

Open <http://127.0.0.1:8000/> for the public register and
<http://127.0.0.1:8000/admin> for the owner desk. Stop the server with `Ctrl+C`.

In a second terminal, enlist an opportunity from the CLI:

```bash
python3 add_property.py \
  --title "Two-bed terrace with scope" \
  --address "12 Oak Lane, Leeds" \
  --area "Leeds" \
  --price 450000 \
  --notes "Needs cosmetic work; chain free"
```

The property is appended to `properties.json` as the next `p<n>` id, and
`content/posts/<id>.json` is created with three drafts. The public area is printed
back so you can confirm what will be shown.

You can also add from the owner desk at `/admin`, which is easier from a phone.

## Deploy on Coolify

The app ships with a Dockerfile and a step-by-step deployment guide in
[`COOLIFY.md`](COOLIFY.md). The important parts:

- Coolify Base Directory: `/property-flip-hub`
- Container port: `8000`
- Persistent volume mounted at `/data`
- `SOURCED_ADMIN_PASSWORD` set in Coolify's environment
- One replica only

Runtime files follow `SOURCED_DATA_DIR` (default: this folder). In the container
it is `/data`, so the volume survives redeploys.

## Files

| File | Purpose |
| --- | --- |
| `properties.json` | JSON list of properties, including the private address. |
| `offers.json` | JSON list of offers. |
| `add_property.py` | Manual enlist CLI. |
| `server.py` | HTTP server, auth, shared store logic, draft generation. |
| `deal_room.html` | Public register and offer form, served at `GET /`. |
| `assets/london-mews-terraced-houses.webp` | Lightened London mews terrace used as the masthead background and share image (Pexels: AXP Photography). Decorative on the page. |
| `login.html` | Owner sign-in page. |
| `admin.html` | Owner desk: full records, offers inbox, add form. |
| `guide.html` | Owner guide at `/admin/guide` (signed-in only, `noindex`). |
| `blog/<slug>.html` | SEO guide articles at `/blog/<slug>`. The index (`/blog`) and category pages (`/blog/category/<slug>`) are generated by `server.py` from `BLOG_POSTS`/`BLOG_CATEGORIES` — to publish a post, add the HTML file plus one registry entry, then redeploy. |
| `assets/blog.css` | Shared stylesheet for the guides. |
| `content/posts/<id>.json` | Generated drafts for one property. |
| `.admin-auth.json` | Salted password hash (created on first run, `600`). |
| `.session-secret` | Session signing key (created on first run, `600`). |
| `Dockerfile` | Container image for Coolify. |
| `.dockerignore` | Keeps secrets and runtime data out of the image. |
| `COOLIFY.md` | Deployment guide, volume, environment and troubleshooting. |
| `README.md` | This file. |

`properties.json` and `offers.json` are created as empty lists if they are
missing. Writes go through a temporary file and an atomic replace, so a crash
cannot leave a half-written JSON file.

Do not commit `.admin-auth.json` or `.session-secret`. They are local secrets.
`property-flip-hub/.gitignore` also excludes `properties.json`, `offers.json`
and `content/posts/`, because real records contain private addresses and investor
PII. Keep your own backup of those files.

## Enlisting properties

### CLI

```bash
python3 add_property.py --title T --address A --price N [--area A] [--status active|sold] [--notes N]
```

- `--address` is required and stays private.
- `--area` is the public label, e.g. `"North Leeds, LS6"`. If omitted it is
  derived safely from the address.
- `--price` accepts `450000`, `450000.0` or `450,000`.
- `--status` defaults to `active`.
- `--notes` is optional and only appears in the local data store.
- The CLI assigns the next numeric id (`p1`, `p2`, ...) based on existing ids.
- It then regenerates `content/posts/<id>.json`.

To change a status and regenerate the drafts:

```bash
python3 add_property.py --update-status p1 sold
```

### HTTP API

Property writes now require the owner session. Sign in first and keep the cookie:

```bash
curl -c cookies.txt -X POST http://127.0.0.1:8000/login \
  --data-urlencode 'password=YOUR_PASSWORD'

curl -b cookies.txt -X POST http://127.0.0.1:8000/api/properties \
  -H 'Content-Type: application/json' \
  -d '{
    "title": "Three-bed semi, investment grade",
    "address": "48 Mill Road, Manchester",
    "area": "Manchester",
    "price": 525000,
    "status": "active",
    "notes": "Refurbished 2025"
  }'
```

Send the property without an `id`; the server assigns it and creates the drafts.
`title`, `address` and `price` are required. `area` is optional and derived if
omitted. `status` is `active` or `sold`. `notes` is optional. The POST response
is the saved record, including the private fields, because the caller supplied
them; `GET /api/properties` returns the public projection only.

A write with no session gets `401`. A write from another origin gets `403`.

To change a status through the API:

```bash
curl -b cookies.txt -X POST http://127.0.0.1:8000/api/properties/p1/status \
  -H 'Content-Type: application/json' \
  -d '{"status": "sold"}'
```

### Owner desk

`GET /admin` requires the session and renders `admin.html`. The page:

- lists every property with its private address and notes;
- marks a property sold or active without touching JSON by hand;
- shows the full offer inbox: investor, email, amount, message and timestamp;
- adds a property with title, private address, public area, guide price, status
  and notes.

After an addition it regenerates the public register and the social drafts.

## Social drafts (manual publishing)

Each add or status change writes `content/posts/<id>.json` with exactly three
string keys:

```json
{
  "instagram": "🏡 NOW AVAILABLE: ... #PropertyForSale ...",
  "facebook": "New to market: ...",
  "tiktok": "POV: you just found ... #propertytok ..."
}
```

Drafts are plain text, written in each platform's register and hashtag style.
They are derived from the property title, public area, price and status. Sold
properties get a "just sold" angle instead of a listing angle. The exact address
is never written into a draft.

**Nothing is posted automatically.** Copy a draft into the platform yourself when
you are ready. There are no images or video.

## Public deal room

`GET /` serves `deal_room.html`. The page:

- presents the register as a table of opportunities with reference, title, area,
  guide price and status;
- loads the same opportunities into the offer dropdown, showing title, area,
  price and status;
- shows the selected opportunity with a reminder that the exact address follows
  offer review;
- shows aggregate activity only: available count, offers received and total
  offered, from `GET /api/summary`;
- submits investor, optional email, offer amount and message to `POST /api/offers`;
- says the offer is visible only to the vendor — names, emails and messages are
  never rendered on the public page;
- has SEO metadata and generated `ItemList`/`RealEstateListing` structured data
  built from public fields only.

### Endpoints

| Method | Path | Access | Behaviour |
| --- | --- | --- | --- |
| `GET` | `/` | Public | Serves the public register. |
| `GET` | `/api/properties` | Public | `id`, `title`, `area`, `price`, `status`. No address or notes. |
| `GET` | `/api/summary` | Public | `offers_received` and `total_offered`, no investor details. |
| `POST` | `/api/offers` | Public | Validates an existing `property_id`, stores the offer with a UTC `submitted` timestamp. Returns `201`. |
| `GET` | `/api/health` | Public | Returns `{"status": "ok"}`. `/health` is an alias. |
| `GET` | `/login` | Public | Owner sign-in page. |
| `POST` | `/login` | Public | Checks the password, sets the session cookie, redirects to `/admin`. |
| `POST` | `/logout` | Public | Clears the session cookie and redirects to `/login`. |
| `GET` | `/admin` | Owner | Owner desk page. Redirects to `/login` without a session. |
| `GET` | `/admin/guide` | Owner | Owner guide page (`noindex`). Redirects to `/login` without a session. |
| `GET` | `/robots.txt` | Public | Allows `/`, disallows owner/API paths, points to the sitemap. |
| `GET` | `/sitemap.xml` | Public | Sitemap for the register homepage, guides index and articles. |
| `GET` | `/blog` | Public | Guides index (generated from `BLOG_POSTS`). |
| `GET` | `/blog/category/<slug>` | Public | Category listing page (from `BLOG_CATEGORIES`). |
| `GET` | `/blog/<slug>` | Public | Guide article (allow-listed slugs in `server.py`). |
| `GET` | `/api/admin/properties` | Owner | Full property records, including address and notes. |
| `POST` | `/api/properties` | Owner | Adds a property, assigns `p<n>`, regenerates drafts. Returns `201`. |
| `POST` | `/api/properties/<id>/status` | Owner | Updates status and regenerates drafts. |
| `GET` | `/api/offers` | Owner | Full offer records, including email and message. |

Example offer:

```bash
curl -X POST http://127.0.0.1:8000/api/offers \
  -H 'Content-Type: application/json' \
  -d '{
    "property_id": "p1",
    "investor": "Alex Morgan",
    "email": "alex@example.com",
    "offer": 470000,
    "message": "Cash buyer, can complete in four weeks."
  }'
```

Offers require `property_id` (an existing property), `investor`, positive `offer`
and non-empty `message`. `email` is optional. Invalid input returns `400` with a
JSON error.

`GET /api/offers` returns names, emails, amounts and messages. It is owner-only,
and the public page never calls it.

## Data schemas

```json
{"id": "p1", "title": "...", "address": "...", "area": "...", "price": 450000, "status": "active", "notes": "..."}
```

```json
{"property_id": "p1", "investor": "...", "offer": 500000, "message": "...", "email": "...", "submitted": "2026-12-10T10:00:00Z"}
```

`status` defaults to `active`. `area` is public; `address` and `notes` are
private. `notes` and `email` are omitted when empty. `submitted` is set by the
server, never accepted from the client.

## Assumptions

- Prices are displayed in GBP (`£`) because the schema has no currency field.
  To change it, edit `format_price()` in `server.py` and the `Intl.NumberFormat`
  currency in `deal_room.html` and `admin.html`.
- This is a single-owner tool. One password, one session type, no roles.
- One server process is expected. Writes are protected by an in-process lock, and
  password failure counters are in memory, so they reset when the server restarts.
- Drafts are text only. No images, video or platform integrations exist by design.
- Derived area labels are a convenience, not a guarantee. Review `properties.json`
  or pass `--area` explicitly before publishing drafts.

## Before a public launch

1. Follow [`COOLIFY.md`](COOLIFY.md): HTTPS, `/data` volume, environment password,
   one replica.
2. Verify identity and proof of funds before releasing a full address.
3. Add a real domain, then set a canonical URL and an absolute `og:image`.
4. Replace the demo records and the `Sourced` placeholder brand with the real ones.
5. Review the `robots` setting. The public page currently sets `index, follow`;
   use `noindex` if offers should stay out of search results. The owner pages are
   already `noindex, nofollow`.
6. Back up the `/data` volume, including `.admin-auth.json` and
   `.session-secret`. Test a restore.

## Useful commands

```bash
# Different port or bind address
python3 server.py --port 8001
python3 server.py --host 0.0.0.0 --port 8000

# Keep runtime data outside the code folder (used by the container)
SOURCED_DATA_DIR=/data python3 server.py

# Reset the owner password (prints a new one once)
python3 server.py --reset-password

# Check the existing data
python3 -m json.tool properties.json
python3 -m json.tool offers.json

# List generated drafts
ls content/posts

# Demo data can be reset by stopping the server and replacing
# properties.json and offers.json with [] (and clearing content/posts).
```

## Constraints honoured

- Python 3.12+ standard library only.
- No pip packages, external APIs, paid services or third-party credentials.
- No automatic posting to Instagram, Facebook or TikTok.
- Social output is text only.
