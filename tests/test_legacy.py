from __future__ import annotations

import os
import unittest
from pathlib import Path

from syntec_lad.legacy import parse_lad


SAMPLE_ENV = os.environ.get("SYNTEC_SAMPLE_LAD") or os.environ.get("SYNTEC_LAD_SAMPLE")
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "big5_sample.lad"


def _sample() -> Path:
    if SAMPLE_ENV:
        candidate = Path(SAMPLE_ENV)
        if candidate.is_file():
            return candidate
    return FIXTURE


class LegacyAdapterTests(unittest.TestCase):
    def test_legacy_parser_loads_and_parses_sample(self) -> None:
        path = _sample()
        result = parse_lad(path, encoding="big5")
        self.assertGreater(len(result["rows"]), 0)
        self.assertGreater(len(result["comments"]), 0)
        self.assertEqual(result["integrity"]["issues"], [])
        if path.resolve() != FIXTURE.resolve():
            self.assertEqual(len(result["rows"]), 466)
            self.assertEqual(len(result["comments"]), 110)


if __name__ == "__main__":
    unittest.main()
