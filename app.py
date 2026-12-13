import json
import os
from copy import deepcopy
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware

# Production (ENVIRONMENT=production) hides API docs/debug surfaces and
# refuses to boot with a wildcard CORS default (global_test.md #2).
IS_PRODUCTION = os.getenv("ENVIRONMENT", "development") == "production"
app = FastAPI(
    title="AI Voice Receptionist API",
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)


# --- Global-test MED pack: security headers, maintenance modes, Sentry ---
# Maintenance (item 8): MAINTENANCE_MODE=down|readonly env toggle; requests
# with header X-Admin-Token matching ADMIN_TOKEN always pass (admins in).
MAINTENANCE_MODE = os.getenv("MAINTENANCE_MODE", "off").lower()
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if IS_PRODUCTION:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response


class MaintenanceMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if MAINTENANCE_MODE == "off" or request.url.path in ("/health", "/"):
            return await call_next(request)
        if ADMIN_TOKEN and request.headers.get("x-admin-token") == ADMIN_TOKEN:
            return await call_next(request)
        if MAINTENANCE_MODE == "down":
            return JSONResponse(
                {"error": "maintenance", "detail": "We're briefly closed for maintenance. Please check back shortly."},
                status_code=503,
            )
        if MAINTENANCE_MODE == "readonly" and request.method not in ("GET", "HEAD", "OPTIONS"):
            return JSONResponse(
                {"error": "maintenance", "detail": "The site is read-only during maintenance."},
                status_code=503,
            )
        return await call_next(request)


app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(MaintenanceMiddleware)


@app.exception_handler(404)
async def not_found_handler(request: Request, exc: HTTPException):
    return JSONResponse({"error": "not_found", "detail": "That page or endpoint doesn't exist."}, status_code=404)


@app.exception_handler(500)
async def server_error_handler(request: Request, exc: Exception):
    # Log full detail server-side; visitors never see a stack trace (item 2/5).
    import traceback

    traceback.print_exc()
    return JSONResponse({"error": "server_error", "detail": "Something went wrong on our side."}, status_code=500)


# Sentry (item 5): only when SENTRY_DSN is set; no-op otherwise.
if os.getenv("SENTRY_DSN"):
    try:
        import sentry_sdk

        sentry_sdk.init(dsn=os.getenv("SENTRY_DSN"), environment="production" if IS_PRODUCTION else "development")
    except ImportError:
        pass

DATA_PATH = Path(os.getenv("VOICE_RECEPTIONIST_DATA", Path(__file__).resolve().parent / "data" / "voice-receptionist.json"))
DEFAULT_OPENING_HOURS = {
    "monday": [["09:00", "17:00"]],
    "tuesday": [["09:00", "17:00"]],
    "wednesday": [["09:00", "17:00"]],
    "thursday": [["09:00", "17:00"]],
    "friday": [["09:00", "17:00"]],
    "saturday": [],
    "sunday": [],
}
DEFAULT_FAQS = [
    {
        "question": "What are your opening hours?",
        "answer": "We are open Monday to Friday from 9am to 5pm.",
        "keywords": ["opening", "hours", "open", "time"],
    },
    {
        "question": "Can I book a consultation?",
        "answer": "Yes. I can check availability and book a consultation for you now.",
        "keywords": ["book", "consultation", "appointment", "meeting"],
    },
    {
        "question": "Can I speak to a human?",
        "answer": "Yes. I can take a message or request a transfer to the team.",
        "keywords": ["human", "person", "speak", "agent", "transfer"],
    },
]
DEFAULT_TRANSFER_NUMBER = "+447000000000"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AvailabilityRequest(BaseModel):
    requested_start: datetime
    duration_minutes: int = Field(default=30, ge=5, le=240)


class LeadRequest(BaseModel):
    caller_name: str = Field(min_length=1, max_length=120)
    caller_phone: str = Field(min_length=5, max_length=40)
    reason: str = Field(min_length=1, max_length=500)
    urgency: Literal["low", "normal", "high"] = "normal"
    notes: str | None = Field(default=None, max_length=1000)


class BookingRequest(BaseModel):
    caller_name: str = Field(min_length=1, max_length=120)
    caller_phone: str = Field(min_length=5, max_length=40)
    service: str = Field(min_length=1, max_length=120)
    requested_start: datetime
    duration_minutes: int = Field(default=30, ge=5, le=240)
    notes: str | None = Field(default=None, max_length=1000)


class FaqSearchRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class TransferRequest(BaseModel):
    caller_name: str | None = Field(default=None, max_length=120)
    caller_phone: str | None = Field(default=None, max_length=40)
    summary: str = Field(min_length=1, max_length=1000)
    department: str = Field(default="front-desk", min_length=1, max_length=80)
    urgent: bool = False


class CallCompleteRequest(BaseModel):
    caller_name: str | None = Field(default=None, max_length=120)
    caller_phone: str | None = Field(default=None, max_length=40)
    summary: str = Field(min_length=1, max_length=1500)
    outcome: Literal["booked", "lead_captured", "transferred", "message_taken", "faq_answered"]
    started_at: datetime | None = None
    ended_at: datetime | None = None


def _default_store() -> dict:
    return {
        "business": {
            "name": "AI Voice Receptionist",
            "timezone": "Europe/London",
            "opening_hours": deepcopy(DEFAULT_OPENING_HOURS),
            "transfer_number": DEFAULT_TRANSFER_NUMBER,
        },
        "faqs": deepcopy(DEFAULT_FAQS),
        "bookings": [],
        "leads": [],
        "calls": [],
        "transfer_requests": [],
    }


def _ensure_store_file() -> None:
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not DATA_PATH.exists():
        DATA_PATH.write_text(json.dumps(_default_store(), indent=2))


def load_store() -> dict:
    _ensure_store_file()
    try:
        with DATA_PATH.open() as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        data = _default_store()
        save_store(data)
    merged = _default_store()
    merged.update({k: v for k, v in data.items() if k in merged})
    merged["business"].update(data.get("business", {}))
    if data.get("faqs"):
        merged["faqs"] = data["faqs"]
    for key in ["bookings", "leads", "calls", "transfer_requests"]:
        merged[key] = data.get(key, [])
    return merged


def save_store(store: dict) -> None:
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DATA_PATH.open("w") as handle:
        json.dump(store, handle, indent=2)


def _time_from_string(value: str) -> time:
    hour, minute = value.split(":", 1)
    return time(int(hour), int(minute))


def _within_opening_hours(start: datetime, duration_minutes: int, opening_hours: dict) -> bool:
    weekday = start.strftime("%A").lower()
    windows = opening_hours.get(weekday, [])
    if not windows:
        return False
    end = start + timedelta(minutes=duration_minutes)
    for open_at, close_at in windows:
        window_start = datetime.combine(start.date(), _time_from_string(open_at), tzinfo=start.tzinfo)
        window_end = datetime.combine(start.date(), _time_from_string(close_at), tzinfo=start.tzinfo)
        if window_start <= start and end <= window_end:
            return True
    return False


def _overlapping_booking(store: dict, requested_start: datetime, duration_minutes: int) -> dict | None:
    requested_end = requested_start + timedelta(minutes=duration_minutes)
    for booking in store["bookings"]:
        if booking.get("status") != "confirmed":
            continue
        booking_start = datetime.fromisoformat(booking["requested_start"])
        booking_end = booking_start + timedelta(minutes=booking["duration_minutes"])
        if requested_start < booking_end and requested_end > booking_start:
            return booking
    return None


def _next_available_slot(store: dict, requested_start: datetime, duration_minutes: int) -> str | None:
    candidate = requested_start.replace(second=0, microsecond=0)
    limit = candidate + timedelta(days=14)
    while candidate <= limit:
        if _within_opening_hours(candidate, duration_minutes, store["business"]["opening_hours"]):
            if not _overlapping_booking(store, candidate, duration_minutes):
                return candidate.isoformat()
        candidate += timedelta(minutes=30)
    return None


def _tokenize(text: str) -> set[str]:
    return {token for token in "".join(ch.lower() if ch.isalnum() else " " for ch in text).split() if token}


def _score_faq(question: str, faq: dict) -> int:
    question_tokens = _tokenize(question)
    faq_tokens = _tokenize(faq.get("question", "")) | set(faq.get("keywords", []))
    return len(question_tokens & faq_tokens)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def read_root() -> dict[str, str]:
    return {"ok": "true", "message": "FastAPI is running"}


@app.get("/api/config")
def get_config() -> dict:
    store = load_store()
    return {
        "business": store["business"],
        "faqCount": len(store["faqs"]),
    }


@app.post("/tool/check-availability")
def check_availability(payload: AvailabilityRequest) -> dict:
    store = load_store()
    if not _within_opening_hours(payload.requested_start, payload.duration_minutes, store["business"]["opening_hours"]):
        return {
            "available": False,
            "reason": "Requested time is outside business hours.",
            "nextAvailableStart": _next_available_slot(store, payload.requested_start, payload.duration_minutes),
        }
    overlapping = _overlapping_booking(store, payload.requested_start, payload.duration_minutes)
    if overlapping:
        return {
            "available": False,
            "reason": "Requested time overlaps an existing booking.",
            "conflictingBookingId": overlapping["id"],
            "nextAvailableStart": _next_available_slot(store, payload.requested_start + timedelta(minutes=30), payload.duration_minutes),
        }
    return {
        "available": True,
        "reason": "Requested slot is available.",
        "requestedStart": payload.requested_start.isoformat(),
    }


@app.post("/tool/save-lead")
def save_lead(payload: LeadRequest) -> dict:
    store = load_store()
    lead = {
        "id": str(uuid4()),
        "caller_name": payload.caller_name,
        "caller_phone": payload.caller_phone,
        "reason": payload.reason,
        "urgency": payload.urgency,
        "notes": payload.notes,
        "created_at": _utc_now_iso(),
        "status": "new",
    }
    store["leads"].insert(0, lead)
    save_store(store)
    return {"ok": True, "leadId": lead["id"], "status": lead["status"]}


@app.post("/tool/create-booking")
def create_booking(payload: BookingRequest) -> dict:
    availability = check_availability(
        AvailabilityRequest(requested_start=payload.requested_start, duration_minutes=payload.duration_minutes)
    )
    if not availability["available"]:
        raise HTTPException(status_code=409, detail=availability)
    store = load_store()
    booking = {
        "id": str(uuid4()),
        "caller_name": payload.caller_name,
        "caller_phone": payload.caller_phone,
        "service": payload.service,
        "requested_start": payload.requested_start.isoformat(),
        "duration_minutes": payload.duration_minutes,
        "notes": payload.notes,
        "status": "confirmed",
        "created_at": _utc_now_iso(),
    }
    store["bookings"].insert(0, booking)
    save_store(store)
    return {"ok": True, "bookingId": booking["id"], "status": booking["status"]}


@app.post("/tool/faq-search")
def faq_search(payload: FaqSearchRequest) -> dict:
    store = load_store()
    ranked = sorted(store["faqs"], key=lambda faq: _score_faq(payload.question, faq), reverse=True)
    best = ranked[0] if ranked else None
    best_score = _score_faq(payload.question, best) if best else 0
    if not best or best_score == 0:
        return {
            "matched": False,
            "answer": "I do not have that answer yet, so I should take a message or transfer you to the team.",
        }
    return {
        "matched": True,
        "question": best["question"],
        "answer": best["answer"],
        "confidence": best_score,
    }


@app.post("/tool/transfer-request")
def transfer_request(payload: TransferRequest) -> dict:
    store = load_store()
    transfer = {
        "id": str(uuid4()),
        "caller_name": payload.caller_name,
        "caller_phone": payload.caller_phone,
        "summary": payload.summary,
        "department": payload.department,
        "urgent": payload.urgent,
        "target_number": store["business"].get("transfer_number", DEFAULT_TRANSFER_NUMBER),
        "created_at": _utc_now_iso(),
        "status": "pending",
    }
    store["transfer_requests"].insert(0, transfer)
    save_store(store)
    return {
        "ok": True,
        "transferRequestId": transfer["id"],
        "targetNumber": transfer["target_number"],
        "status": transfer["status"],
    }


@app.post("/calls/{call_id}/complete")
def complete_call(call_id: str, payload: CallCompleteRequest) -> dict:
    store = load_store()
    record = {
        "id": call_id,
        "caller_name": payload.caller_name,
        "caller_phone": payload.caller_phone,
        "summary": payload.summary,
        "outcome": payload.outcome,
        "started_at": payload.started_at.isoformat() if payload.started_at else None,
        "ended_at": payload.ended_at.isoformat() if payload.ended_at else None,
        "completed_at": _utc_now_iso(),
    }
    existing_index = next((idx for idx, item in enumerate(store["calls"]) if item.get("id") == call_id), None)
    if existing_index is None:
        store["calls"].insert(0, record)
    else:
        store["calls"][existing_index] = record
    save_store(store)
    return {"ok": True, "callId": call_id, "outcome": payload.outcome}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
