#!/usr/bin/env python3
"""Sourced deal room — stdlib HTTP server, shared store and draft generation.

Run from this folder:

    python3 server.py

Standard library only. No external calls, no third-party credentials, no
auto-posting. Owner access is a single local password; see README.md.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import tempfile
import threading
import time
import traceback
from datetime import datetime, timezone
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import parseaddr

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("SOURCED_DATA_DIR") or BASE_DIR).expanduser()
PROPERTIES_PATH = DATA_DIR / "properties.json"
OFFERS_PATH = DATA_DIR / "offers.json"
POSTS_DIR = DATA_DIR / "content" / "posts"
DEAL_ROOM_PATH = BASE_DIR / "deal_room.html"
ADMIN_PAGE_PATH = BASE_DIR / "admin.html"
LOGIN_PAGE_PATH = BASE_DIR / "login.html"
GUIDE_PAGE_PATH = BASE_DIR / "guide.html"
BLOG_INDEX_PATH = BASE_DIR / "blog.html"
BLOG_DIR = BASE_DIR / "blog"
BLOG_SLUGS = (
    "selling-a-house-uk-process",
    "uk-property-maintenance-checklist",
    "prepare-home-for-sale-uk",
    "what-affects-house-value-uk",
    "how-much-does-it-cost-to-sell-a-house-uk",
    "epc-ratings-explained-uk",
    "damp-in-uk-homes-causes-and-fixes",
    "leasehold-vs-freehold-uk-explained",
    "chain-free-property-sales-uk-explained",
    "first-time-buyer-mistakes-uk",
)
ASSETS_DIR = BASE_DIR / "assets"
ADMIN_AUTH_PATH = DATA_DIR / ".admin-auth.json"
SESSION_SECRET_PATH = DATA_DIR / ".session-secret"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
MAX_BODY_BYTES = 1_000_000
VALID_STATUSES = ("active", "sold")
UNKNOWN_AREA = "Location shared on request"

ADMIN_PASSWORD_ENV = "SOURCED_ADMIN_PASSWORD"
SESSION_COOKIE = "sourced_session"
SESSION_TTL_SECONDS = 12 * 60 * 60
PBKDF2_ITERATIONS = 260_000
LOGIN_MAX_FAILURES = 10
LOGIN_FAILURE_WINDOW = 10 * 60
OFFER_RATE_LIMIT = 20
OFFER_RATE_WINDOW = 10 * 60

_STORE_LOCK = threading.Lock()


class StoreError(RuntimeError):
    """Raised when a JSON store cannot be read or written."""


class ValidationError(ValueError):
    """Raised when submitted data is invalid."""


class PayloadTooLarge(Exception):
    """Raised when a request body exceeds MAX_BODY_BYTES."""


# ---------------------------------------------------------------------------
# Store helpers
# ---------------------------------------------------------------------------


def _remove_quietly(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _read_json_list(path: Path) -> list:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise StoreError(f"Could not read {path.name}: {exc}") from exc
    if not isinstance(data, list):
        raise StoreError(f"{path.name} must contain a JSON list.")
    return data


def _write_json(path: Path, payload) -> None:
    """Write JSON through a temp file so a crash cannot truncate the store."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary_name, path)
    except OSError as exc:
        _remove_quietly(temporary_name)
        raise StoreError(f"Could not write {path.name}: {exc}") from exc
    except BaseException:
        _remove_quietly(temporary_name)
        raise


def _write_private_text(path: Path, text: str) -> None:
    """Write a private file (mode 600) through an atomic replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temporary_name, path)
    except OSError as exc:
        _remove_quietly(temporary_name)
        raise StoreError(f"Could not write {path.name}: {exc}") from exc
    except BaseException:
        _remove_quietly(temporary_name)
        raise


def load_properties() -> list:
    return _read_json_list(PROPERTIES_PATH)


def load_offers() -> list:
    return _read_json_list(OFFERS_PATH)


def save_properties(properties: list) -> None:
    _write_json(PROPERTIES_PATH, properties)


def save_offers(offers: list) -> None:
    _write_json(OFFERS_PATH, offers)


def ensure_store() -> None:
    """Create missing store files and the posts directory."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not PROPERTIES_PATH.exists():
        _write_json(PROPERTIES_PATH, [])
    if not OFFERS_PATH.exists():
        _write_json(OFFERS_PATH, [])
    POSTS_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Owner authentication
# ---------------------------------------------------------------------------

_SESSION_SECRET: bytes | None = None
_SESSION_SECRET_LOCK = threading.Lock()


def _store_password(password: str) -> None:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    payload = {
        "salt": salt.hex(),
        "hash": digest.hex(),
        "iterations": PBKDF2_ITERATIONS,
    }
    _write_private_text(ADMIN_AUTH_PATH, json.dumps(payload, indent=2) + "\n")


def _ensure_session_secret() -> bytes:
    """Return the signing secret, creating it on first use."""
    global _SESSION_SECRET
    with _SESSION_SECRET_LOCK:
        if _SESSION_SECRET is not None:
            return _SESSION_SECRET
        try:
            raw = SESSION_SECRET_PATH.read_text(encoding="utf-8").strip()
        except OSError:
            raw = ""
        if raw:
            try:
                _SESSION_SECRET = bytes.fromhex(raw)
                return _SESSION_SECRET
            except ValueError:
                pass
        secret = secrets.token_bytes(32)
        _write_private_text(SESSION_SECRET_PATH, secret.hex() + "\n")
        _SESSION_SECRET = secret
        return secret


def ensure_auth(force_reset: bool = False) -> str | None:
    """Create credentials and the session secret.

    Returns a generated password when one was created, so the caller can print
    it once. An environment password takes precedence and is never printed.
    """
    _ensure_session_secret()
    if os.environ.get(ADMIN_PASSWORD_ENV):
        return None
    if force_reset or not ADMIN_AUTH_PATH.exists():
        password = secrets.token_urlsafe(12)
        _store_password(password)
        return password
    return None


def verify_password(candidate: str) -> bool:
    env_password = os.environ.get(ADMIN_PASSWORD_ENV)
    if env_password:
        return hmac.compare_digest(
            candidate.encode("utf-8"), env_password.encode("utf-8")
        )
    try:
        state = json.loads(ADMIN_AUTH_PATH.read_text(encoding="utf-8"))
        salt = bytes.fromhex(state["salt"])
        expected = bytes.fromhex(state["hash"])
        iterations = int(state["iterations"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256", candidate.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(digest, expected)


def create_session_token() -> str:
    expires = int(time.time()) + SESSION_TTL_SECONDS
    payload = f"v1.{expires}"
    signature = hmac.new(
        _ensure_session_secret(), payload.encode("ascii"), hashlib.sha256
    ).hexdigest()
    return f"{payload}.{signature}"


def session_is_valid(token: str) -> bool:
    if not token:
        return False
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "v1":
        return False
    payload = f"{parts[0]}.{parts[1]}"
    expected = hmac.new(
        _ensure_session_secret(), payload.encode("ascii"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(parts[2], expected):
        return False
    try:
        return int(parts[1]) >= int(time.time())
    except ValueError:
        return False


class FailureThrottle:
    """Count failed attempts per key inside a rolling window."""

    def __init__(self, limit: int, window: int) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window
        hits = [stamp for stamp in self._hits.get(key, []) if stamp >= cutoff]
        if hits:
            self._hits[key] = hits
        else:
            self._hits.pop(key, None)
        return hits

    def is_blocked(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            return len(self._prune(key, now)) >= self.limit

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            hits = self._prune(key, now)
            hits.append(now)
            self._hits[key] = hits

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


class SlidingWindowLimiter:
    """Allow a fixed number of hits per key inside a rolling window."""

    def __init__(self, limit: int, window: int) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window
        with self._lock:
            hits = [stamp for stamp in self._hits.get(key, []) if stamp >= cutoff]
            if len(hits) >= self.limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True


_LOGIN_THROTTLE = FailureThrottle(LOGIN_MAX_FAILURES, LOGIN_FAILURE_WINDOW)
_OFFER_LIMITER = SlidingWindowLimiter(OFFER_RATE_LIMIT, OFFER_RATE_WINDOW)


# ---------------------------------------------------------------------------
# Validation and normalisation
# ---------------------------------------------------------------------------


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        raise ValidationError("Text fields must be strings.")
    return str(value).strip()


_POSTCODE_AT_END = re.compile(
    r"([A-Z]{1,2}[0-9][A-Z0-9]?)\s+[0-9][A-Z]{2}\s*$", re.IGNORECASE
)


def derive_area(address: str) -> str:
    """Derive a safe public label from a full address.

    Returns the outward postcode when the address ends with a full UK postcode,
    otherwise the final comma-separated place name. Street lines and house
    numbers are never returned, so an exact address cannot leak by accident.
    """
    text = _as_text(address)
    if not text:
        return ""
    postcode = _POSTCODE_AT_END.search(text)
    if postcode:
        return postcode.group(1).upper()
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if len(parts) > 1:
        candidate = parts[-1]
        if len(candidate) <= 40 and not re.search(r"\d", candidate):
            return candidate
    return ""


def public_area(property_record: dict) -> str:
    """Return the stored area, a derived one, or a neutral fallback."""
    stored = _as_text(property_record.get("area"))
    if stored:
        return stored
    return derive_area(_as_text(property_record.get("address"))) or UNKNOWN_AREA


def public_property(property_record: dict) -> dict:
    """Project a stored property onto the fields that are safe to publish."""
    return {
        "id": property_record.get("id"),
        "title": property_record.get("title"),
        "area": public_area(property_record),
        "price": property_record.get("price"),
        "status": property_record.get("status", "active"),
    }


def parse_amount(value, field: str = "amount") -> int | float:
    """Accept 450000, 450000.0 or '£450,000' and return a positive number."""
    if isinstance(value, bool):
        raise ValidationError(f"{field} must be a positive number.")
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", "").replace("£", "").replace("$", "").replace("€", "")
        if not cleaned:
            raise ValidationError(f"{field} is required.")
        try:
            number = float(cleaned)
        except ValueError as exc:
            raise ValidationError(f"{field} must be a positive number.") from exc
    else:
        raise ValidationError(f"{field} must be a positive number.")
    if not math.isfinite(number) or number <= 0:
        raise ValidationError(f"{field} must be a positive number.")
    return int(number) if number.is_integer() else round(number, 2)


def format_price(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "price on request"
    if not math.isfinite(number):
        return "price on request"
    if number.is_integer():
        return f"£{int(number):,}"
    return f"£{number:,.2f}"


def normalize_property(payload) -> dict:
    if not isinstance(payload, dict):
        raise ValidationError("Property must be a JSON object.")

    title = _as_text(payload.get("title"))
    address = _as_text(payload.get("address"))
    if not title:
        raise ValidationError("title is required.")
    if not address:
        raise ValidationError("address is required.")
    if "price" not in payload or payload.get("price") in (None, ""):
        raise ValidationError("price is required.")
    price = parse_amount(payload.get("price"), "price")
    status = _as_text(payload.get("status")).lower() or "active"
    if status not in VALID_STATUSES:
        raise ValidationError('status must be "active" or "sold".')
    notes = _as_text(payload.get("notes"))
    area = _as_text(payload.get("area")) or derive_area(address) or UNKNOWN_AREA

    record = {
        "title": title,
        "address": address,
        "area": area,
        "price": price,
        "status": status,
    }
    if notes:
        record["notes"] = notes
    return record


def normalize_offer(payload, property_ids: set[str]) -> dict:
    if not isinstance(payload, dict):
        raise ValidationError("Offer must be a JSON object.")

    property_id = _as_text(payload.get("property_id"))
    if not property_id:
        raise ValidationError("property_id is required.")
    if property_id not in property_ids:
        raise ValidationError(f"Unknown property_id: {property_id}.")

    investor = _as_text(payload.get("investor"))
    message = _as_text(payload.get("message"))
    if not investor:
        raise ValidationError("investor is required.")
    if not message:
        raise ValidationError("message is required.")
    if "offer" not in payload or payload.get("offer") in (None, ""):
        raise ValidationError("offer is required.")
    offer = parse_amount(payload.get("offer"), "offer")

    record = {
        "property_id": property_id,
        "investor": investor,
        "offer": offer,
        "message": message,
    }
    email = _as_text(payload.get("email"))
    if email:
        record["email"] = email
    return record


# ---------------------------------------------------------------------------
# Draft generation
# ---------------------------------------------------------------------------

_HASHTAGS = {
    "active": {
        "instagram": "#PropertyForSale #RealEstate #PropertyInvesting #HouseHunting #PropertyOpportunity #UKProperty",
        "facebook": "#PropertyForSale #PropertyOpportunity",
        "tiktok": "#propertytok #realestate #propertyopportunity #fyp #foryou",
    },
    "sold": {
        "instagram": "#JustSold #RealEstate #PropertyInvesting #Sold #PropertyOpportunity #UKProperty",
        "facebook": "#JustSold #PropertyOpportunity",
        "tiktok": "#propertytok #sold #propertyopportunity #fyp #realestate",
    },
}


def build_post_drafts(property_record: dict) -> dict:
    """Build one short, platform-styled line per network. Text only.

    Only the public area is used, never the stored street address.
    """
    title = _as_text(property_record.get("title")) or "Untitled property"
    area = public_area(property_record)
    price = format_price(property_record.get("price"))
    status = "sold" if property_record.get("status") == "sold" else "active"
    tags = _HASHTAGS[status]
    location = title if area == UNKNOWN_AREA else f"{title} in {area}"

    if status == "sold":
        instagram = (
            f"✅ SOLD: {location} — {price}. Another successful completion and a happy buyer. "
            f"Follow along for the next opportunity. {tags['instagram']}"
        )
        facebook = (
            f"SOLD — {location}, offered at {price}. Thank you to everyone who enquired. "
            f"Message the page if you would like first look at the next opportunity. {tags['facebook']}"
        )
        tiktok = (
            f"We just sold {location} for {price} 🤯 Next opportunity is already in the works — "
            f"follow so you don't miss the tour. {tags['tiktok']}"
        )
    else:
        instagram = (
            f"🏡 NOW AVAILABLE: {location} — {price}. A sourced opportunity with scope to add value, "
            f"open for offers. DM us for the full pack. {tags['instagram']}"
        )
        facebook = (
            f"New to market: {location}, offered at {price}. Message us for photos, "
            f"figures and viewing times — serious offers welcome. {tags['facebook']}"
        )
        tiktok = (
            f"POV: you just found {location} for {price} 👀 Full walkthrough coming — "
            f"follow for the reveal. {tags['tiktok']}"
        )

    return {"instagram": instagram, "facebook": facebook, "tiktok": tiktok}


def write_post_drafts(property_record: dict) -> Path:
    property_id = _as_text(property_record.get("id"))
    if not re.fullmatch(r"p\d+", property_id):
        raise StoreError(f"Refusing to write drafts for invalid id {property_id!r}.")
    path = POSTS_DIR / f"{property_id}.json"
    _write_json(path, build_post_drafts(property_record))
    return path


# ---------------------------------------------------------------------------
# Store operations (shared by the CLI and the HTTP server)
# ---------------------------------------------------------------------------


def next_property_id(properties: list) -> str:
    highest = 0
    for property_record in properties:
        match = re.fullmatch(r"p(\d+)", str(property_record.get("id", "")))
        if match:
            highest = max(highest, int(match.group(1)))
    return f"p{highest + 1}"


def add_property(payload) -> dict:
    """Validate, append a property with a new id, then regenerate its drafts."""
    cleaned = normalize_property(payload)
    with _STORE_LOCK:
        properties = load_properties()
        record = {"id": next_property_id(properties), **cleaned}
        properties.append(record)
        save_properties(properties)
        write_post_drafts(record)
    return record


def update_property_status(property_id: str, status: str) -> dict:
    """Change status and regenerate the drafts for that property."""
    property_id = _as_text(property_id)
    status = _as_text(status).lower()
    if not re.fullmatch(r"p\d+", property_id):
        raise ValidationError(f"Invalid property id: {property_id!r}.")
    if status not in VALID_STATUSES:
        raise ValidationError('status must be "active" or "sold".')

    with _STORE_LOCK:
        properties = load_properties()
        for property_record in properties:
            if property_record.get("id") == property_id:
                property_record["status"] = status
                save_properties(properties)
                write_post_drafts(property_record)
                return property_record
    raise LookupError(f"No property with id {property_id!r}.")


def submit_offer(payload) -> dict:
    """Validate the property reference, append the offer and stamp it in UTC."""
    with _STORE_LOCK:
        properties = load_properties()
        property_ids = {str(item.get("id")) for item in properties}
        cleaned = normalize_offer(payload, property_ids)
        record = {
            **cleaned,
            "submitted": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        offers = load_offers()
        offers.append(record)
        save_offers(offers)
    return record


def offers_summary() -> dict:
    """Return aggregate offer activity for the public page."""
    offers = load_offers()
    total = 0.0
    for offer in offers:
        try:
            value = float(offer.get("offer"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            total += value
    return {
        "offers_received": len(offers),
        "total_offered": int(total) if total.is_integer() else round(total, 2),
    }


# ---------------------------------------------------------------------------
# Offer email notifications (optional, via SMTP)
# ---------------------------------------------------------------------------

def _send_email(to_addresses, subject: str, text_body: str) -> bool:
    """Send one plain-text email through the configured SMTP server.

    Settings (all environment variables):
      SOURCED_SMTP_HOST      submission host, e.g. smtp.example.co.uk
      SOURCED_SMTP_PORT      587 (STARTTLS) or 465 (implicit TLS); default 587
      SOURCED_SMTP_USER      mailbox username (default info@webawesome.co.uk)
      SOURCED_SMTP_PASSWORD  mailbox password — only ever set in the
                             deployment environment, never in code or Git
      SOURCED_FROM_EMAIL     sender header (default Sourced <info@...>)
    Never raises; returns False when mail is not configured.
    """
    password = _as_text(os.environ.get("SOURCED_SMTP_PASSWORD"))
    host = _as_text(os.environ.get("SOURCED_SMTP_HOST"))
    recipients = [_as_text(address) for address in to_addresses]
    recipients = [address for address in recipients if address]
    if not password or not host or not recipients:
        return False
    try:
        port = int(_as_text(os.environ.get("SOURCED_SMTP_PORT")) or "587")
    except ValueError:
        port = 587
    username = _as_text(os.environ.get("SOURCED_SMTP_USER")) or (
        "info@webawesome.co.uk"
    )
    sender = _as_text(os.environ.get("SOURCED_FROM_EMAIL")) or (
        "Sourced <info@webawesome.co.uk>"
    )
    _, sender_addr = parseaddr(sender)
    if not sender_addr:
        sender_addr = username

    message = EmailMessage()
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message["Subject"] = subject
    message.set_content(text_body)

    context = ssl.create_default_context()
    try:
        if port == 465:
            smtp = smtplib.SMTP_SSL(
                host, port, context=context, timeout=10
            )
        else:
            smtp = smtplib.SMTP(host, port, timeout=10)
            smtp.ehlo()
            if "starttls" in smtp.esmtp_features:
                smtp.starttls(context=context)
                smtp.ehlo()
        smtp.login(username, password)
        smtp.send_message(
            message, from_addr=sender_addr, to_addrs=recipients
        )
        smtp.quit()
        print(f"[notify] email to {', '.join(recipients)} -> sent via SMTP")
        return True
    except Exception as exc:  # mail must never break offer submission
        print(f"[notify] SMTP email failed: {exc}")
        return False


def notify_new_offer(record: dict) -> None:
    """Email the owner about a new offer; acknowledge the investor if possible.

    Runs in a background thread. Disabled unless SOURCED_SMTP_PASSWORD (and
    host) are set, so the register works exactly as before with no mail
    configuration.
    """
    try:
        if not _as_text(os.environ.get("SOURCED_SMTP_PASSWORD")):
            return
        notify_to = _as_text(os.environ.get("SOURCED_NOTIFY_EMAIL"))
        investor_email = _as_text(record.get("email"))
        if not notify_to and not investor_email:
            return

        property_record = next(
            (
                item
                for item in load_properties()
                if str(item.get("id")) == str(record.get("property_id"))
            ),
            {},
        )
        title = _as_text(property_record.get("title")) or str(
            record.get("property_id") or "a property"
        )
        area = public_area(property_record) if property_record else ""
        amount = format_price(record.get("offer"))
        where = f" ({area})" if area and area != UNKNOWN_AREA else ""

        if notify_to:
            body = "\n".join(
                [
                    f"New offer received for {title}{where}.",
                    "",
                    f"Investor: {_as_text(record.get('investor')) or '—'}",
                    f"Email: {investor_email or '—'}",
                    f"Offer: {amount}",
                    f"Submitted: {record.get('submitted', '—')}",
                    "",
                    _as_text(record.get("message")) or "(no message)",
                    "",
                    "Open the owner desk to review it: /admin",
                ]
            )
            _send_email(
                [notify_to], f"New offer {amount} — {title}{where}", body
            )

        if investor_email:
            body = "\n".join(
                [
                    f"Thank you — your offer of {amount} for {title}{where} "
                    "has been received.",
                    "",
                    "The vendor reviews offers in the order received and will "
                    "be in touch. The exact address is shared once an offer "
                    "is reviewed. Nothing is binding until terms are agreed.",
                ]
            )
            _send_email(
                [investor_email], "We received your offer — Sourced", body
            )
    except Exception as exc:  # never surface notification errors to investors
        print(f"[notify] failed: {exc}")


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------

_SECURITY_HEADERS = (
    ("Cache-Control", "no-store"),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    (
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; base-uri 'none'; form-action 'self'",
    ),
)


class PropertyFlipHandler(BaseHTTPRequestHandler):
    server_version = "SourcedDealRoom/1.0"
    sys_version = ""

    def log_message(self, format, *args):  # noqa: A002 - matching stdlib signature
        stamp = datetime.now().strftime("%H:%M:%S")
        print(f"[{stamp}] {self.client_address[0]} {format % args}")

    # -- responses ---------------------------------------------------------

    def _send(
        self,
        status_code: int,
        body: bytes,
        content_type: str,
        extra_headers=None,
    ) -> None:
        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in _SECURITY_HEADERS:
            self.send_header(name, value)
        for name, value in extra_headers or ():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, status_code: int, payload) -> None:
        body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        self._send(status_code, body, "application/json; charset=utf-8")

    def _redirect(self, location: str, extra_headers=None) -> None:
        headers = [("Location", location)]
        headers.extend(extra_headers or ())
        self._send(303, b"", "text/plain; charset=utf-8", headers)

    def _send_deal_room(self) -> None:
        self._send_html_file(DEAL_ROOM_PATH, "deal_room.html")

    def _send_html_file(self, path: Path, missing_name: str) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self._send_json(500, {"error": f"{missing_name} is missing."})
            return
        self._send(200, body, "text/html; charset=utf-8")

    def _send_asset(self, name: str) -> None:
        """Serve a raster image from assets/; never paths outside it."""
        content_types = {
            ".webp": "image/webp",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".gif": "image/gif",
            ".avif": "image/avif",
            ".css": "text/css; charset=utf-8",
        }
        filename = unquote(name)
        if not re.fullmatch(r"[A-Za-z0-9._-]+", filename) or ".." in filename:
            self._send_json(404, {"error": "Not found."})
            return
        content_type = content_types.get(Path(filename).suffix.lower())
        if not content_type:
            self._send_json(404, {"error": "Not found."})
            return
        path = (ASSETS_DIR / filename).resolve()
        if not path.is_relative_to(ASSETS_DIR.resolve()):
            self._send_json(404, {"error": "Not found."})
            return
        try:
            body = path.read_bytes()
        except OSError:
            self._send_json(404, {"error": "Not found."})
            return
        self._send(
            200,
            body,
            content_type,
            [("Cache-Control", "public, max-age=86400")],
        )

    def _render_login(self, error: str = "", status: int = 200) -> None:
        try:
            template = LOGIN_PAGE_PATH.read_text(encoding="utf-8")
        except OSError:
            self._send_json(500, {"error": "login.html is missing."})
            return
        block = (
            f'<p class="form-error" role="alert">{escape(error)}</p>'
            if error
            else ""
        )
        body = template.replace("<!--LOGIN_ERROR-->", block).encode("utf-8")
        self._send(status, body, "text/html; charset=utf-8")

    # -- request parsing ---------------------------------------------------

    def _read_body(self, noun: str) -> bytes:
        raw_length = (self.headers.get("Content-Length") or "").strip()
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise ValidationError("Content-Length must be a number.") from exc
        if length <= 0:
            raise ValidationError(f"Request body must contain {noun}.")
        if length > MAX_BODY_BYTES:
            raise PayloadTooLarge()
        return self.rfile.read(length)

    def _read_json_object(self) -> dict:
        raw = self._read_body("JSON")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError("Request body must be valid JSON.") from exc
        if not isinstance(payload, dict):
            raise ValidationError("Request body must be a JSON object.")
        return payload

    def _read_form(self) -> dict:
        raw = self._read_body("a form")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationError("Form body must be UTF-8.") from exc
        try:
            parsed = parse_qs(text, keep_blank_values=True, max_num_fields=20)
        except ValueError as exc:
            raise ValidationError("Form body is invalid.") from exc
        return {key: values[-1] for key, values in parsed.items()}

    def _request_path(self) -> str:
        path = urlparse(self.path).path or "/"
        if len(path) > 1:
            path = path.rstrip("/")
        return path

    # -- authentication ----------------------------------------------------

    def _cookie_value(self, name: str) -> str:
        raw = self.headers.get("Cookie")
        if not raw:
            return ""
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except CookieError:
            return ""
        morsel = cookie.get(name)
        return morsel.value if morsel else ""

    def _is_owner(self) -> bool:
        return session_is_valid(self._cookie_value(SESSION_COOKIE))

    def _require_owner_json(self) -> bool:
        if self._is_owner():
            return True
        self._send_json(401, {"error": "Authentication required."})
        return False

    def _same_origin(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        host = (self.headers.get("Host") or "").strip()
        if not host:
            return False
        scheme = (
            (self.headers.get("X-Forwarded-Proto") or "http")
            .split(",")[0]
            .strip()
        )
        return origin.rstrip("/") == f"{scheme}://{host}"

    def _cookie_secure(self) -> bool:
        forced = os.environ.get("SOURCED_SECURE_COOKIE")
        if forced == "1":
            return True
        if forced == "0":
            return False
        proto = (
            (self.headers.get("X-Forwarded-Proto") or "")
            .split(",")[0]
            .strip()
            .lower()
        )
        return proto == "https"

    def _session_cookie_header(self) -> str:
        parts = [
            f"{SESSION_COOKIE}={create_session_token()}",
            "Path=/",
            "HttpOnly",
            "SameSite=Strict",
            f"Max-Age={SESSION_TTL_SECONDS}",
        ]
        if self._cookie_secure():
            parts.append("Secure")
        return "; ".join(parts)

    def _clear_session_cookie_header(self) -> str:
        parts = [
            f"{SESSION_COOKIE}=",
            "Path=/",
            "HttpOnly",
            "SameSite=Strict",
            "Max-Age=0",
        ]
        if self._cookie_secure():
            parts.append("Secure")
        return "; ".join(parts)

    def _handle_login(self) -> None:
        ip = self.client_address[0]
        if _LOGIN_THROTTLE.is_blocked(ip):
            self._render_login(
                "Too many attempts. Wait a few minutes and try again.", 429
            )
            return
        try:
            form = self._read_form()
        except PayloadTooLarge:
            self._render_login("That request was too large.", 413)
            return
        except ValidationError as exc:
            self._render_login(str(exc), 400)
            return

        if not verify_password(form.get("password", "")):
            _LOGIN_THROTTLE.record_failure(ip)
            self._render_login("Incorrect password.", 401)
            return

        _LOGIN_THROTTLE.clear(ip)
        self._redirect("/admin", [("Set-Cookie", self._session_cookie_header())])

    def _handle_logout(self) -> None:
        self._redirect("/login", [("Set-Cookie", self._clear_session_cookie_header())])

    # -- routes ------------------------------------------------------------

    def do_GET(self):  # noqa: N802 - stdlib name
        path = self._request_path()

        if path in ("/", "/index.html", "/deal_room.html"):
            self._send_deal_room()
            return

        if path == "/login":
            if self._is_owner():
                self._redirect("/admin")
            else:
                self._render_login()
            return

        if path == "/admin":
            if not self._is_owner():
                self._redirect("/login")
                return
            self._send_html_file(ADMIN_PAGE_PATH, "admin.html")
            return

        if path == "/admin/guide":
            if not self._is_owner():
                self._redirect("/login")
                return
            self._send_html_file(GUIDE_PAGE_PATH, "guide.html")
            return

        if path == "/blog":
            self._send_html_file(BLOG_INDEX_PATH, "blog.html")
            return

        blog_match = re.fullmatch(r"/blog/([a-z0-9-]+)", path)
        if blog_match and blog_match.group(1) in BLOG_SLUGS:
            self._send_html_file(
                BLOG_DIR / f"{blog_match.group(1)}.html", "blog post"
            )
            return

        if path == "/robots.txt":
            self._send(
                200,
                (
                    "User-agent: *\n"
                    "Allow: /\n"
                    "Disallow: /admin\n"
                    "Disallow: /login\n"
                    "Disallow: /api/\n"
                    "Sitemap: https://www.offers.webawesome.co.uk/sitemap.xml\n"
                ).encode("utf-8"),
                "text/plain; charset=utf-8",
            )
            return

        if path == "/sitemap.xml":
            sitemap_paths = ["/", "/blog"] + [
                f"/blog/{slug}" for slug in BLOG_SLUGS
            ]
            entries = "".join(
                "  <url>\n"
                f"    <loc>https://www.offers.webawesome.co.uk{item}</loc>\n"
                "    <changefreq>monthly</changefreq>\n"
                "    <priority>0.8</priority>\n"
                "  </url>\n"
                for item in sitemap_paths
            )
            self._send(
                200,
                (
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                    + entries
                    + "</urlset>\n"
                ).encode("utf-8"),
                "application/xml; charset=utf-8",
            )
            return

        if path == "/api/properties":
            try:
                self._send_json(
                    200, [public_property(item) for item in load_properties()]
                )
            except StoreError as exc:
                self._send_json(500, {"error": str(exc)})
            return

        if path == "/api/summary":
            try:
                self._send_json(200, offers_summary())
            except StoreError as exc:
                self._send_json(500, {"error": str(exc)})
            return

        if path == "/api/offers":
            if not self._require_owner_json():
                return
            try:
                self._send_json(200, load_offers())
            except StoreError as exc:
                self._send_json(500, {"error": str(exc)})
            return

        if path == "/api/admin/properties":
            if not self._require_owner_json():
                return
            try:
                self._send_json(200, load_properties())
            except StoreError as exc:
                self._send_json(500, {"error": str(exc)})
            return

        if path in ("/api/health", "/health"):
            self._send_json(200, {"status": "ok"})
            return

        if path.startswith("/assets/"):
            self._send_asset(path[len("/assets/"):])
            return

        self._send_json(404, {"error": "Not found."})

    def do_POST(self):  # noqa: N802 - stdlib name
        path = self._request_path()

        if path == "/login":
            self._handle_login()
            return

        if path == "/logout":
            self._handle_logout()
            return

        try:
            if path == "/api/offers":
                if not _OFFER_LIMITER.allow(self.client_address[0]):
                    self._send_json(
                        429,
                        {"error": "Too many offers submitted. Try again later."},
                    )
                    return
                record = submit_offer(self._read_json_object())
                threading.Thread(
                    target=notify_new_offer, args=(record,), daemon=True
                ).start()
                self._send_json(201, record)
                return

            status_match = re.fullmatch(r"/api/properties/(p\d+)/status", path)
            if path == "/api/properties" or status_match:
                if not self._require_owner_json():
                    return
                if not self._same_origin():
                    self._send_json(403, {"error": "Cross-origin request blocked."})
                    return
                payload = self._read_json_object()
                if status_match:
                    record = update_property_status(
                        status_match.group(1), payload.get("status")
                    )
                    self._send_json(200, record)
                else:
                    self._send_json(201, add_property(payload))
                return

            self._send_json(404, {"error": "Not found."})
        except PayloadTooLarge:
            self._send_json(413, {"error": "Request body is too large."})
        except ValidationError as exc:
            self._send_json(400, {"error": str(exc)})
        except LookupError as exc:
            self._send_json(404, {"error": str(exc)})
        except StoreError as exc:
            self._send_json(500, {"error": str(exc)})
        except Exception:
            traceback.print_exc()
            self._send_json(500, {"error": "Internal server error."})


class PropertyFlipServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def run_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> int:
    try:
        ensure_store()
        generated_password = ensure_auth()
        httpd = PropertyFlipServer((host, port), PropertyFlipHandler)
    except (OSError, StoreError, OverflowError) as exc:
        print(f"Could not start server on {host}:{port}: {exc}")
        return 1

    host_label = "localhost" if host in ("127.0.0.1", "0.0.0.0", "::") else host
    print(f"Sourced deal room listening on http://{host_label}:{port}/")
    if generated_password:
        print("")
        print("=" * 66)
        print("Admin password (shown once): " + generated_password)
        print(f"Sign in at http://{host_label}:{port}/login")
        print("Reset later with: python3 server.py --reset-password")
        print("=" * 66)
    elif os.environ.get(ADMIN_PASSWORD_ENV):
        print("Admin password: set by SOURCED_ADMIN_PASSWORD.")
    else:
        print("Admin sign-in: /login (password stored in .admin-auth.json).")
    print("Press Ctrl+C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
    finally:
        httpd.server_close()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the Sourced deal room server.")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Bind address (default 127.0.0.1).")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Port (default 8000).")
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="Generate a new admin password, print it once, and exit.",
    )
    args = parser.parse_args(argv)

    if args.reset_password:
        if os.environ.get(ADMIN_PASSWORD_ENV):
            print(
                "The password is managed by SOURCED_ADMIN_PASSWORD. "
                "Update the environment variable instead."
            )
            return 1
        password = ensure_auth(force_reset=True)
        if not password:
            print("Could not generate a password.")
            return 1
        print("New admin password: " + password)
        print("Sign in at /login. This password is shown once.")
        return 0

    return run_server(args.host, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
