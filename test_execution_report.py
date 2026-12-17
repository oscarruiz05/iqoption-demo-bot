import csv
import tempfile
import unittest
from pathlib import Path

from performance import (
    analyze_execution, distribution, format_execution_report, read_trade_rows,
    reference_outcome,
)


ROWS = [
    # call ganada, referencia mejor que la entrada: también habría ganado.
    {"order_id": "1", "direction": "call", "pnl": "0.85", "order_delay_seconds": "1.0",
     "reference_open": "1.0000", "entry_price": "1.0002", "entry_slippage_atr": "0.5"},
    # call ganada, referencia peor: indeterminable.
    {"order_id": "2", "direction": "call", "pnl": "0.85", "order_delay_seconds": "2.0",
     "reference_open": "1.0003", "entry_price": "1.0002", "entry_slippage_atr": "-0.25"},
    # put perdida, referencia peor (más baja): también habría perdido.
    {"order_id": "3", "direction": "put", "pnl": "-1", "order_delay_seconds": "3.0",
     "reference_open": "1.0000", "entry_price": "1.0002", "entry_slippage_atr": "-0.5"},
    # put perdida con referencia mejor: indeterminable.
    {"order_id": "4", "direction": "put", "pnl": "-1", "order_delay_seconds": "4.0",
     "reference_open": "1.0005", "entry_price": "1.0002", "entry_slippage_atr": "0.75"},
    # sin datos de ejecución
    {"order_id": "5", "direction": "call", "pnl": "-1", "order_delay_seconds": "",
     "reference_open": "", "entry_price": "", "entry_slippage_atr": ""},
]


class ExecutionReportTests(unittest.TestCase):
    def test_distribution(self):
        stats = distribution([1, 2, 3, 4, 10])
        self.assertEqual(stats["n"], 5)
        self.assertAlmostEqual(stats["mean"], 4.0)
        self.assertAlmostEqual(stats["median"], 3.0)
        self.assertAlmostEqual(stats["p90"], 7.6)
        self.assertIsNone(distribution([]))

    def test_reference_outcome(self):
        self.assertTrue(reference_outcome("call", True, 1.0002, 1.0))
        self.assertIsNone(reference_outcome("call", True, 1.0002, 1.0003))
        self.assertFalse(reference_outcome("put", False, 1.0002, 1.0))
        self.assertIsNone(reference_outcome("put", False, 1.0002, 1.0005))
        self.assertFalse(reference_outcome("call", False, 1.0, 1.0))

    def test_bounds_without_exit_prices(self):
        report = analyze_execution(ROWS)
        self.assertEqual(report.trades, 5)
        self.assertEqual(report.real_wins, 2)
        self.assertAlmostEqual(report.order_delay["mean"], 2.5)
        self.assertAlmostEqual(report.slippage_atr["median"], 0.125)
        self.assertEqual(report.comparable, 4)
        self.assertEqual(report.reference_wins_min, 1)
        self.assertEqual(report.reference_wins_max, 3)
        self.assertIsNone(report.reference_wins_exact)
        text = format_execution_report(report)
        self.assertIn("entre 25.00% y 75.00%", text)

    def test_exact_with_exit_prices(self):
        exits = {"1": 1.0001, "2": 1.0004, "3": 1.0001, "4": 1.0003}
        report = analyze_execution(ROWS, exits)
        # call ref 1.0000 -> 1.0001 gana; call ref 1.0003 -> 1.0004 gana;
        # put ref 1.0000 -> 1.0001 pierde; put ref 1.0005 -> 1.0003 gana.
        self.assertEqual(report.reference_wins_exact, 3)

    def test_reads_csv_and_filters_strategy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trades.csv"
            with path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=[*ROWS[0].keys(), "strategy"])
                writer.writeheader()
                for row in ROWS:
                    writer.writerow({**row, "strategy": "freedom_v4"})
                writer.writerow({**ROWS[0], "strategy": "trend"})
            self.assertEqual(len(read_trade_rows(path, "freedom_v4")), 5)
            self.assertEqual(len(read_trade_rows(path)), 6)
            self.assertEqual(read_trade_rows(Path(folder) / "missing.csv"), [])

    def test_empty_report(self):
        text = format_execution_report(analyze_execution([]))
        self.assertIn("sin datos", text)


if __name__ == "__main__":
    unittest.main()
