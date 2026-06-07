"""Tests for the BuyBloc CLI."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from buybloc.cli import main, sample_batch


class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, payload: dict) -> Path:
        path = self.dir / "batch.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_sample_writes_file(self):
        out = self.dir / "sample.json"
        rc = main(["sample", "--output", str(out)])
        self.assertEqual(rc, 0)
        self.assertTrue(out.exists())

    def test_sample_batch_terms_set(self):
        path = self._write(sample_batch())
        rc = main(["run", "--input", str(path)])
        self.assertEqual(rc, 0)

    def test_run_coerced_exits_one(self):
        payload = {
            "policy": {},
            "members": [
                {"member_id": "m1", "demand_units": 1000.0, "dues_paid": True,
                 "redesign_capacity": 0.0, "reservation_price": 100.0},
            ],
            "refiners": [
                {"refiner_id": "r1", "price_per_unit": 50.0, "available_units": 9000.0,
                 "terms_compliant": False},
            ],
        }
        path = self._write(payload)
        rc = main(["run", "--input", str(path)])
        self.assertEqual(rc, 1)

    def test_report_writes_markdown(self):
        path = self._write(sample_batch())
        out = self.dir / "report.md"
        rc = main(["report", "--input", str(path), "--output", str(out)])
        self.assertEqual(rc, 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("BuyBloc Federation Report", text)
        self.assertIn("Verdict: TERMS_SET", text)
        self.assertIn("Evidence Trail", text)
        self.assertIn("not a binding supply contract", text)

    def test_missing_file_exits_two(self):
        rc = main(["run", "--input", str(self.dir / "nope.json")])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
