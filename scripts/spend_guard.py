#!/usr/bin/env python3
"""Daily spend cap hard-stop for paid-API callers (global_test.md #1).

AIOS scripts call paid APIs ad hoc (LLM providers, SMS, email...). This
guard keeps a per-day ledger (JSON) and refuses to spend once a provider's
daily cap is hit, printing an [ALERT] line for the owner.

Usage as a library:
    from scripts.spend_guard import DailySpendCap, SpendCapExceeded
    cap = DailySpendCap.from_env()            # caps from SPEND_CAPS_JSON
    cap.hit("openai", cost_usd=0.01)          # raises SpendCapExceeded over cap

Usage as a CLI gate around any command:
    python3 scripts/spend_guard.py check openai 0.05 && paid-command ...

Env:
    SPEND_CAPS_JSON   e.g. '{"openai": 5.00, "twilio": 10.00}' (USD/day)
    SPEND_LEDGER      ledger path (default: data/spend-ledger.json)
Providers without a configured cap are unlimited (and still ledgered).
"""

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path


class SpendCapExceeded(RuntimeError):
    pass


class DailySpendCap:
    def __init__(self, caps, ledger_path):
        self.caps = {k: float(v) for k, v in (caps or {}).items()}
        self.ledger_path = Path(ledger_path)

    @classmethod
    def from_env(cls, ledger_path=None):
        caps = json.loads(os.getenv("SPEND_CAPS_JSON", "{}") or "{}")
        default = Path(__file__).resolve().parent.parent / "data" / "spend-ledger.json"
        return cls(caps, ledger_path or os.getenv("SPEND_LEDGER", str(default)))

    def _load(self):
        try:
            return json.loads(self.ledger_path.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, ledger):
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(json.dumps(ledger, indent=2))

    def spent_today(self, provider):
        day = self._load().get(date.today().isoformat(), {})
        return float(day.get(provider, 0.0))

    def hit(self, provider, cost_usd=0.0):
        """Record a spend; raise SpendCapExceeded (hard-stop) once over the daily cap."""
        today = date.today().isoformat()
        ledger = self._load()
        day = ledger.setdefault(today, {})
        new_total = float(day.get(provider, 0.0)) + float(cost_usd)
        cap = self.caps.get(provider)
        if cap is not None and new_total > cap:
            print(
                f"[ALERT] daily spend cap reached for {provider}: "
                f"${new_total:.2f} > ${cap:.2f} — refusing further spend today "
                f"({datetime.now(timezone.utc).isoformat()})",
                file=sys.stderr,
            )
            raise SpendCapExceeded(
                f"Daily cap for {provider} reached (${cap:.2f}/day). Try again tomorrow."
            )
        day[provider] = round(new_total, 6)
        self._save(ledger)
        return new_total

    def check(self, provider, cost_usd=0.0):
        """Raise if this spend would exceed the cap, without recording it."""
        cap = self.caps.get(provider)
        if cap is not None and self.spent_today(provider) + float(cost_usd) > cap:
            raise SpendCapExceeded(
                f"Daily cap for {provider} reached (${cap:.2f}/day). Try again tomorrow."
            )


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) == 3 and argv[0] == "check":
        cap = DailySpendCap.from_env()
        try:
            cap.check(argv[1], float(argv[2]))
        except SpendCapExceeded as exc:
            print(f"[ALERT] {exc}", file=sys.stderr)
            return 1
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
