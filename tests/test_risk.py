"""Unit tests for the risk engine (stdlib unittest, no network needed).

Run:  python -m unittest discover -s tests -v
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tailguard.risk import assess  # noqa: E402

NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def healthy_snapshot():
    return {
        "address": "So11111111111111111111111111111111111111112",
        "name": "Wrapped SOL",
        "symbol": "SOL",
        "price_usd": 60.0,
        "price_change_24h_pct": 1.2,
        "market_cap_usd": 900_000_000,
        "fdv_usd": 900_000_000,
        "total_reserve_in_usd": 16_000_000_000,
        "volume_24h_usd": 2_000_000_000,
        "top_pools": [
            {"address": "pool1", "reserve_in_usd": 500_000_000,
             "base_token_address": "So11111111111111111111111111111111111111112",
             "created_at": "2023-01-01T00:00:00.000Z"},
            {"address": "pool2", "reserve_in_usd": 300_000_000,
             "base_token_address": "So11111111111111111111111111111111111111112",
             "created_at": "2023-06-01T00:00:00.000Z"},
        ],
    }


def rug_snapshot():
    return {
        "address": "NewTokenMint111111111111111111111111111111",
        "name": "MoonScam",
        "symbol": "SCAM",
        "price_usd": 0.001,
        "price_change_24h_pct": 240.0,
        "market_cap_usd": None,
        "fdv_usd": 5_000_000,
        "total_reserve_in_usd": 4_000,
        "volume_24h_usd": 900,
        "top_pools": [
            {"address": "poolX", "reserve_in_usd": 3_900,
             "base_token_address": "NewTokenMint111111111111111111111111111111",
             "created_at": "2026-12-09T01:00:00.000Z"},
        ],
    }


class TestAssess(unittest.TestCase):
    def test_healthy_token_scores_low(self):
        info = {"gt_score": 92.0, "mint_authority": None, "freeze_authority": None,
                "holders_count": 100000, "top_10_holders_pct": 12.0}
        result = assess(healthy_snapshot(), info, candles=[], now=NOW)
        self.assertEqual(result["band"], "LOW")
        self.assertLess(result["score"], 25)

    def test_rug_like_token_scores_extreme(self):
        info = {"gt_score": 12.0, "mint_authority": "SomeAuthority111",
                "freeze_authority": "SomeAuthority222",
                "holders_count": 40, "top_10_holders_pct": 78.0}
        result = assess(rug_snapshot(), info, candles=[], now=NOW)
        self.assertGreaterEqual(result["score"], 75)
        self.assertEqual(result["band"], "EXTREME")
        joined = " ".join(result["reasons"])
        self.assertIn("mint authority", joined)
        self.assertIn("liquidity", joined)

    def test_unknown_info_is_reported_not_scored(self):
        result = assess(healthy_snapshot(), None, candles=[], now=NOW)
        self.assertTrue(any("authority" in u for u in result["unknowns"]))
        # Unknowns must not silently inflate the score.
        with_info = assess(healthy_snapshot(),
                           {"gt_score": 92.0, "mint_authority": None,
                            "freeze_authority": None, "holders_count": 1,
                            "top_10_holders_pct": 12.0},
                           candles=[], now=NOW)
        self.assertLessEqual(result["score"], with_info["score"] + 15)

    def test_score_is_clamped(self):
        snap = rug_snapshot()
        snap["total_reserve_in_usd"] = 1
        info = {"gt_score": 0.0, "mint_authority": "A", "freeze_authority": "B",
                "holders_count": 1, "top_10_holders_pct": 99.0}
        result = assess(snap, info, candles=[], now=NOW)
        self.assertLessEqual(result["score"], 100)
        self.assertGreaterEqual(result["score"], 0)


if __name__ == "__main__":
    unittest.main()
