import unittest
from unittest import mock

import evaluate_v4
from collect_history import fetch_candles
from evaluate_v4 import Trade, hour_block, outcome, session, summarize, trades_from_candles
from signals import Signal


def candles(count: int, start: int = 0) -> list[dict]:
    return [
        {"from": start + index * 60, "open": 1.0 + index * 0.001,
         "close": 1.0005 + index * 0.001, "min": 0.99, "max": 1.01}
        for index in range(count)
    ]


class OutcomeTests(unittest.TestCase):
    def test_outcome_uses_entry_open_and_nth_close(self):
        rows = candles(10)
        self.assertTrue(outcome(rows, 2, 3, "call"))
        self.assertFalse(outcome(rows, 2, 3, "put"))
        self.assertIsNone(outcome(rows, 8, 5, "call"))

    def test_tie_is_loss_and_gap_is_skipped(self):
        rows = candles(10)
        rows[4]["close"] = rows[2]["open"]
        self.assertFalse(outcome(rows, 2, 3, "call"))
        self.assertFalse(outcome(rows, 2, 3, "put"))
        rows[5]["from"] += 60
        self.assertIsNone(outcome(rows, 4, 2, "call"))

    def test_trades_match_run_backtest(self):
        rows = candles(80)
        fired = {rows[60]["from"]}

        def fake_signal(window, strategy):
            last = window[-1]
            if last["from"] in fired:
                return Signal("call", last["from"], last["close"], 1, 1, 50, "t",
                              "freedom_v4", 5)
            return None

        with mock.patch("backtest.get_signal", fake_signal):
            trades = trades_from_candles("AUDCAD-OTC", rows)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0].entry_time, rows[61]["from"])
        self.assertTrue(all(trades[0].outcomes.values()))

    def test_grouping_and_summary(self):
        saturday = 1797465600 + 86400 * 2  # 2026-12-19 00:00 UTC, sábado
        trade = Trade("EURUSD-OTC", saturday - 60, "call", {2: True, 3: True, 4: False, 5: True})
        self.assertEqual(hour_block(trade), "00-06 UTC")
        self.assertEqual(session(trade), "OTC fin de semana")
        self.assertEqual(session(Trade("AUDUSD", saturday, "put", {5: False})),
                         "mercado abierto")
        self.assertTrue(trade.out_of_sample)
        stats = summarize([trade, Trade("AUDUSD", 0, "put", {5: False})], 0.85)
        self.assertEqual(stats["n"], 2)
        self.assertAlmostEqual(stats["expectancy"], (0.85 - 1) / 2)
        self.assertAlmostEqual(stats["break_even"], 1 / 1.85)
        self.assertFalse(Trade("AUDUSD", evaluate_v4.V4_CREATED_AT - 60, "put",
                               {5: False}).out_of_sample)


class FetchCandlesTests(unittest.TestCase):
    def test_paginates_backwards_until_since(self):
        now = 1_000_000 * 60
        history = candles(5000, start=now - 5000 * 60)

        class Client:
            def get_candles(self, asset, tf, size, end):
                eligible = [row for row in history if row["from"] <= end]
                return eligible[-size:]

        with mock.patch("collect_history.time.time", return_value=now + 60), \
                mock.patch("collect_history.time.sleep"):
            rows = fetch_candles(Client(), "X", 60, 100_000, since=now - 2500 * 60)
        self.assertEqual(len(rows), 2500)
        self.assertEqual(rows[0]["from"], now - 2500 * 60)
        times = [row["from"] for row in rows]
        self.assertEqual(times, sorted(set(times)))

    def test_stops_on_empty_batch_after_retries(self):
        client = mock.Mock()
        client.get_candles.return_value = []
        with mock.patch("collect_history.time.sleep"):
            self.assertEqual(fetch_candles(client, "X", 60, 5000, retries=2), [])
        self.assertEqual(client.get_candles.call_count, 2)


if __name__ == "__main__":
    unittest.main()
