"""Medición fuera de muestra de freedom_v4 sin reajustar la estrategia.

Reutiliza run_backtest/get_signal (entrada en la apertura de la vela siguiente a la
señal, empate = pérdida) y, solo como análisis, recalcula cada operación con
vencimientos alternativos de 2 a 5 velas.

    python evaluate_v4.py data/*_1m.csv --output-json data/evaluate_v4.json
"""

from __future__ import annotations

import argparse
import json
import math
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from backtest import read_candles, run_backtest
from performance import analyze_pnls


STRATEGY = "freedom_v4"
# freedom_v4 se creó el 2026-10-05: toda señal posterior es fuera de muestra real.
V4_CREATED_AT = int(datetime(2026, 10, 5, tzinfo=timezone.utc).timestamp())
V4_PAIRS = ("AUDCAD-OTC", "AUDUSD", "USDJPY-OTC")
PAYOUTS = (0.80, 0.85)
EXPIRATIONS = (2, 3, 4, 5)
HOUR_BLOCKS = ((0, 6), (6, 12), (12, 18), (18, 24))
TIMEFRAME_SECONDS = 60


@dataclass(frozen=True)
class Trade:
    asset: str
    signal_time: int
    direction: str
    # Resultado por vencimiento en velas; None si faltan velas contiguas.
    outcomes: dict[int, bool | None]

    @property
    def entry_time(self) -> int:
        return self.signal_time + TIMEFRAME_SECONDS

    @property
    def won(self) -> bool:
        return bool(self.outcomes[5])

    @property
    def out_of_sample(self) -> bool:
        return self.signal_time >= V4_CREATED_AT


def is_otc(asset: str) -> bool:
    return asset.upper().endswith("-OTC")


def outcome(candles: list[dict], entry_index: int, bars: int, direction: str) -> bool | None:
    """Gana si el cierre de la vela `bars` supera la apertura de entrada; empate pierde."""
    last = entry_index + bars - 1
    if last >= len(candles):
        return None
    for position in range(entry_index + 1, last + 1):
        if candles[position]["from"] - candles[position - 1]["from"] != TIMEFRAME_SECONDS:
            return None
    entry = candles[entry_index]["open"]
    exit_price = candles[last]["close"]
    return exit_price > entry if direction == "call" else exit_price < entry


def trades_from_candles(asset: str, candles: list[dict]) -> list[Trade]:
    result = run_backtest(
        candles, strategy=STRATEGY, payout=1.0, minimum_trades=1, timeframe_seconds=None,
    )
    index_by_time = {candle["from"]: index for index, candle in enumerate(candles)}
    trades = []
    for pnl, signal_time, direction in zip(result.pnls, result.signal_times, result.directions):
        entry_index = index_by_time[signal_time + TIMEFRAME_SECONDS]
        outcomes = {
            bars: outcome(candles, entry_index, bars, direction) for bars in EXPIRATIONS
        }
        # Comprobación cruzada: el vencimiento de 5 velas debe coincidir con run_backtest.
        if outcomes[5] != (pnl > 0):
            raise AssertionError(f"{asset} {signal_time}: resultado inconsistente")
        trades.append(Trade(asset, signal_time, direction, outcomes))
    return trades


def asset_name(path: Path) -> str:
    return path.stem.rsplit("_", 1)[0]


def evaluate_file(path_text: str) -> dict:
    path = Path(path_text)
    candles = read_candles(path)
    trades = trades_from_candles(asset_name(path), candles)
    return {
        "asset": asset_name(path),
        "candles": len(candles),
        "first": candles[0]["from"] if candles else None,
        "last": candles[-1]["from"] if candles else None,
        "trades": [asdict(trade) for trade in trades],
    }


def trade_from_dict(row: dict) -> Trade:
    return Trade(
        row["asset"], int(row["signal_time"]), row["direction"],
        {int(key): value for key, value in row["outcomes"].items()},
    )


def summarize(trades: list[Trade], payout: float, bars: int = 5) -> dict:
    results = [trade.outcomes[bars] for trade in trades if trade.outcomes[bars] is not None]
    pnls = [payout if won else -1.0 for won in results]
    report = analyze_pnls(pnls, minimum_trades=200, minimum_edge=0.02)
    return {
        "n": report.trades,
        "win_rate": report.win_rate,
        "wilson_low": report.wilson_low,
        "break_even": 1 / (1 + payout),
        "expectancy": report.expectancy,
        "profit_factor": report.profit_factor,
        "max_drawdown": report.max_drawdown,
        "pnl": report.pnl,
        "validated": report.validated,
    }


def hour_block(trade: Trade) -> str:
    hour = datetime.fromtimestamp(trade.entry_time, timezone.utc).hour
    for start, end in HOUR_BLOCKS:
        if start <= hour < end:
            return f"{start:02d}-{end:02d} UTC"
    raise ValueError(hour)


def session(trade: Trade) -> str:
    """Mercado abierto: par normal. OTC se separa entre semana y fin de semana."""
    if not is_otc(trade.asset):
        return "mercado abierto"
    weekday = datetime.fromtimestamp(trade.entry_time, timezone.utc).weekday()
    return "OTC fin de semana" if weekday >= 5 else "OTC entre semana"


def period(trade: Trade) -> str:
    return "post-2026-10-05 (fuera de muestra)" if trade.out_of_sample else "pre-2026-10-05"


def _fmt_factor(value: float) -> str:
    return "inf" if math.isinf(value) else f"{value:.2f}"


def table(title: str, groups: dict[str, list[Trade]], bars: int = 5) -> list[str]:
    lines = [
        f"### {title}", "",
        "| grupo | n | acierto | Wilson 95% | E@0.80 | E@0.85 | PF@0.85 | DD@0.85 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, members in groups.items():
        low = summarize(members, 0.80, bars)
        high = summarize(members, 0.85, bars)
        lines.append(
            f"| {name} | {high['n']} | {high['win_rate']:.2%} | {high['wilson_low']:.2%} "
            f"| {low['expectancy']:+.4f} | {high['expectancy']:+.4f} "
            f"| {_fmt_factor(high['profit_factor'])} | {high['max_drawdown']:.2f} |"
        )
    lines.append("")
    return lines


def group_by(trades: list[Trade], key) -> dict[str, list[Trade]]:
    groups: dict[str, list[Trade]] = {}
    for trade in sorted(trades, key=lambda item: item.entry_time):
        groups.setdefault(key(trade), []).append(trade)
    return dict(sorted(groups.items()))


def build_report(files: list[dict]) -> str:
    trades = sorted(
        (trade_from_dict(row) for item in files for row in item["trades"]),
        key=lambda trade: trade.entry_time,
    )
    v4_trades = [trade for trade in trades if trade.asset in V4_PAIRS]
    day = lambda ts: datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")
    lines = [
        "# Evaluación fuera de muestra de freedom_v4", "",
        f"Equilibrio: 1/(1+payout) = {1 / 1.80:.2%} a 0.80 y {1 / 1.85:.2%} a 0.85. "
        "Empate = pérdida; entrada en la apertura siguiente a la señal.", "",
        "| par | velas | desde (UTC) | hasta (UTC) | señales | post-2026-10-05 |",
        "|---|---:|---|---|---:|---:|",
    ]
    for item in sorted(files, key=lambda entry: entry["asset"]):
        oos = sum(1 for row in item["trades"] if int(row["signal_time"]) >= V4_CREATED_AT)
        lines.append(
            f"| {item['asset']} | {item['candles']} | {day(item['first'])} "
            f"| {day(item['last'])} | {len(item['trades'])} | {oos} |"
        )
    lines.append("")
    by_asset = group_by(trades, lambda trade: trade.asset)
    by_asset["TOTAL pares v4"] = v4_trades
    by_asset["TOTAL todos"] = trades
    lines += table("Por par (vencimiento 5 velas)", by_asset)
    lines += table("Por tramo de fechas (todos los pares)", group_by(trades, period))
    lines += table("Por tramo de fechas (pares v4)", group_by(v4_trades, period))
    lines += table("Por bloque horario de entrada (todos los pares)", group_by(trades, hour_block))
    lines += table("Por bloque horario de entrada (pares v4)", group_by(v4_trades, hour_block))
    lines += table("Por sesión (todos los pares)", group_by(trades, session))
    lines += table("Por dirección (todos los pares)", group_by(trades, lambda t: t.direction))
    for bars in EXPIRATIONS:
        lines += table(
            f"Vencimiento alternativo {bars} velas (solo análisis)",
            {"pares v4": v4_trades, "todos": trades}, bars,
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evalúa freedom_v4 en velas M1 nuevas.")
    parser.add_argument("csv", nargs="*", help="CSV de velas M1 (data/<PAR>_1m.csv)")
    parser.add_argument("--output-json", help="Guarda las operaciones para no recalcular")
    parser.add_argument("--from-json", help="Genera el informe desde un JSON previo")
    parser.add_argument("--report", help="Escribe el informe Markdown en este archivo")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    if args.from_json:
        files = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
    else:
        # PowerShell no expande comodines: se expanden aquí.
        paths = sorted({
            str(match) for pattern in args.csv
            for match in (Path().glob(pattern) if any(c in pattern for c in "*?[") else [Path(pattern)])
        })
        if not paths:
            parser.error("indica CSV o --from-json")
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            files = list(pool.map(evaluate_file, paths))
        if args.output_json:
            Path(args.output_json).write_text(json.dumps(files), encoding="utf-8")
    report = build_report(files)
    if args.report:
        Path(args.report).write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
