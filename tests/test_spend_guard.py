"""Tests for scripts/spend_guard.py (global_test.md #1 daily cap)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from spend_guard import DailySpendCap, SpendCapExceeded  # noqa: E402


class SpendGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / "ledger.json"
        self.cap = DailySpendCap({"openai": 1.00}, self.ledger)

    def tearDown(self):
        self.tmp.cleanup()

    def test_under_cap_records(self):
        self.assertEqual(self.cap.hit("openai", 0.40), 0.40)
        self.assertEqual(self.cap.spent_today("openai"), 0.40)

    def test_over_cap_hard_stops_without_recording(self):
        self.cap.hit("openai", 0.90)
        with self.assertRaises(SpendCapExceeded):
            self.cap.hit("openai", 0.20)
        self.assertEqual(self.cap.spent_today("openai"), 0.90)

    def test_check_does_not_record(self):
        self.cap.check("openai", 0.50)
        self.assertEqual(self.cap.spent_today("openai"), 0.0)
        with self.assertRaises(SpendCapExceeded):
            self.cap.hit("openai", 0.60)
            self.cap.check("openai", 0.50)

    def test_uncapped_provider_unlimited(self):
        for _ in range(5):
            self.cap.hit("other", 100.0)
        self.assertEqual(self.cap.spent_today("other"), 500.0)


if __name__ == "__main__":
    unittest.main()
