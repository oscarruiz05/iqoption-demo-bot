import unittest

import numpy as np
import pandas as pd

import research_v5
from research_v5 import (
    PHASES, Trade, asset_group, combinations, continuation_signals, m5_filter,
    outcome, passes_selection, phase_of, resample_m5, select, simulate,
    volatility_bounds, volatility_filter,
)


def candles(count: int, start: int = 0, step: int = 60) -> list[dict]:
    return [
        {"from": start + index * step, "open": 1.0 + index * 0.001,
         "close": 1.0005 + index * 0.001, "min": 0.99, "max": 1.01}
        for index in range(count)
    ]


class ProtocolTests(unittest.TestCase):
    def test_declared_combination_count(self):
        self.assertEqual(len(combinations()), 59)

    def test_phase_boundaries(self):
        dev_start, val_start, test_start = (phase[1] for phase in PHASES)
        self.assertEqual(phase_of(dev_start), "desarrollo")
        self.assertEqual(phase_of(val_start - 1), "desarrollo")
        self.assertEqual(phase_of(val_start), "validación")
        self.assertEqual(phase_of(test_start), "test")
        self.assertIsNone(phase_of(dev_start - 1))

    def test_asset_groups(self):
        self.assertEqual(asset_group("AUDUSD"), "mercado abierto")
        self.assertEqual(asset_group("TRON-OTC"), "OTC cripto/acciones")
        self.assertEqual(asset_group("GOOGLE-MSFT-OTC"), "OTC cripto/acciones")
        self.assertEqual(asset_group("EURUSD-OTC"), "OTC divisas")

    def test_selection_thresholds(self):
        good = {"n": 60, "expectancy": 0.01}
        self.assertTrue(passes_selection(good, {"n": 30, "expectancy": 0.01}))
        self.assertFalse(passes_selection({"n": 59, "expectancy": 0.5}, {"n": 30, "expectancy": 0.1}))
        self.assertFalse(passes_selection(good, {"n": 29, "expectancy": 0.1}))
        self.assertFalse(passes_selection(good, {"n": 30, "expectancy": 0.0}))

    def test_test_phase_only_opened_for_top_two(self):
        dev, val, test = (phase[1] for phase in PHASES)
        trades = []
        # Tres combinaciones ganadoras en dev/val; solo dos deben llegar al test.
        for variant, wins_val in (("2-continuacion-ruptura", 30), ("3-rechazo-inmediato", 32),
                                  ("4-v4-filtro-m5", 34)):
            for k in range(60):
                trades.append(Trade(variant, 2, "AUDUSD", dev + k * 600, "call", True))
            for k in range(40):
                trades.append(Trade(variant, 2, "AUDUSD", val + k * 600, "call", k < wins_val))
            for k in range(30):
                trades.append(Trade(variant, 2, "AUDUSD", test + k * 600, "call", False))
        rows, finalists = select(trades)
        # AUDUSD cuenta en "todos" y en "mercado abierto": ambas filas de la mejor variante.
        self.assertEqual(
            [(row["variant"], row["group"]) for row in finalists],
            [("4-v4-filtro-m5", "todos"), ("4-v4-filtro-m5", "mercado abierto")],
        )
        self.assertEqual(sum(row["selected"] for row in rows), 6)
        self.assertTrue(all("test" in row for row in finalists))
        self.assertEqual(sum("test" in row for row in rows), 2)
        self.assertFalse(any(row["test_passed"] for row in finalists))


class SimulationTests(unittest.TestCase):
    def test_outcome_tie_is_loss_and_gaps_skip(self):
        rows = candles(10)
        self.assertTrue(outcome(rows, 2, 3, "call", 60))
        rows[4]["close"] = rows[2]["open"]
        self.assertFalse(outcome(rows, 2, 3, "call", 60))
        self.assertFalse(outcome(rows, 2, 3, "put", 60))
        rows[3]["from"] += 60
        self.assertIsNone(outcome(rows, 2, 3, "call", 60))

    def test_simulate_enters_next_candle_with_cooldown(self):
        rows = candles(30)
        trades = simulate(rows, [(5, "call"), (8, "call"), (11, "put")], 2)
        self.assertEqual([t[0] for t in trades], [rows[5]["from"], rows[11]["from"]])
        self.assertEqual([t[2] for t in trades], [True, False])

    def test_resample_m5_keeps_only_complete_buckets(self):
        rows = candles(12)
        bars = resample_m5(rows)
        self.assertEqual([bar["from"] for bar in bars], [0, 300])
        self.assertEqual(bars[0]["open"], rows[0]["open"])
        self.assertEqual(bars[0]["close"], rows[4]["close"])

    def test_m5_filter_uses_last_closed_bucket_only(self):
        rows = candles(20)
        # Señal en la vela 8 (08:00) -> entrada 09:00 -> última M5 cerrada empieza en 0.
        lookup = {0: (1.0, 0.9), 300: (1.0, 2.0)}
        self.assertEqual(m5_filter(rows, [(8, "call")], lookup), [(8, "call")])
        # Señal en la vela 9 -> entrada 10:00 -> ya está cerrada la M5 que empieza en 300.
        self.assertEqual(m5_filter(rows, [(9, "call")], lookup), [])
        self.assertEqual(m5_filter(rows, [(9, "put")], lookup), [(9, "put")])


class VariantTests(unittest.TestCase):
    def test_continuation_trades_with_the_break(self):
        original = research_v5.setup_masks
        call_setup = np.zeros(1000, dtype=bool)
        put_setup = np.zeros(1000, dtype=bool)
        call_setup[900] = True
        put_setup[950] = True
        research_v5.setup_masks = lambda df: (call_setup, put_setup)
        try:
            self.assertEqual(continuation_signals(None), [(900, "put"), (950, "call")])
        finally:
            research_v5.setup_masks = original

    def test_volatility_bounds_use_development_only(self):
        dev_start, val_start = PHASES[0][1], PHASES[1][1]
        df = pd.DataFrame({
            "from": [dev_start + i * 60 for i in range(100)] + [val_start + i for i in range(50)],
            "bb_upper14": [float(i + 1) for i in range(100)] + [1000.0] * 50,
            "bb_lower14": [0.0] * 150,
            "atr14": [1.0] * 150,
        })
        low, high = volatility_bounds(df)
        self.assertAlmostEqual(low, 20.8)
        self.assertAlmostEqual(high, 80.2)
        # La vela setup es la anterior a la señal.
        self.assertEqual(volatility_filter(df, [(51, "call"), (11, "put")], (low, high)),
                         [(51, "call")])


if __name__ == "__main__":
    unittest.main()
