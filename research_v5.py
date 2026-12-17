"""Búsqueda predeclarada de una v5 (protocolo en VALIDATION.md, 2026-12-17).

Las variantes 1-5 calculan los indicadores de freedom_v4 de forma vectorizada sobre la serie
M1 completa (solo velas cerradas: la señal en la vela i usa filas <= i y entra en i+1).
Las variantes 6-7 reutilizan run_backtest/get_signal sobre velas M5 remuestreadas.

    python research_v5.py data/*_1m.csv --report data/research_v5.md
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import read_candles, run_backtest
from freedom import add_freedom_indicators
from freedom_v4 import MAX_BREAK_ATR, MIN_BREAK_ATR, MIN_REENTRY_ATR
from performance import analyze_pnls
from strategy import FREEDOM_MIN_CANDLES, add_indicators


PAYOUT = 0.85
COOLDOWN = 5
M1 = 60
M5 = 300
M1_EXPIRATIONS = (2, 3, 5)
MIN_DEV_TRADES = 60
MIN_VAL_TRADES = 30
MIN_TEST_TRADES = 30
MAX_FINALISTS = 2


def _ts(day: str) -> int:
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())


PHASES = (
    ("desarrollo", _ts("2026-10-18"), _ts("2026-11-18")),
    ("validación", _ts("2026-11-18"), _ts("2026-12-03")),
    ("test", _ts("2026-12-03"), _ts("2026-12-18")),
)
DEV_START, DEV_END = PHASES[0][1], PHASES[0][2]

OPEN_MARKET = ("AUDUSD", "EURUSD")
OTC_CRYPTO_STOCKS = (
    "GOOGLE-OTC", "GOOGLE-MSFT-OTC", "ONYXCOINUSD-OTC", "SHIBUSD-OTC", "TRON-OTC",
)


def asset_group(asset: str) -> str:
    if asset in OPEN_MARKET or not asset.upper().endswith("-OTC"):
        return "mercado abierto"
    if asset in OTC_CRYPTO_STOCKS:
        return "OTC cripto/acciones"
    return "OTC divisas"


GROUPS = ("todos", "mercado abierto", "OTC cripto/acciones", "OTC divisas")
VARIANTS = {
    "1-v4-mercado-abierto": (M1_EXPIRATIONS, ("mercado abierto",)),
    "2-continuacion-ruptura": (M1_EXPIRATIONS, GROUPS),
    "3-rechazo-inmediato": (M1_EXPIRATIONS, GROUPS),
    "4-v4-filtro-m5": (M1_EXPIRATIONS, GROUPS),
    "5-v4-filtro-volatilidad": (M1_EXPIRATIONS, GROUPS),
    "6-trend-m5": ((1,), GROUPS),
    "7-support-channel-m5": ((1,), GROUPS),
}


def combinations() -> list[tuple[str, int, str]]:
    return [
        (variant, bars, group)
        for variant, (expirations, groups) in VARIANTS.items()
        for bars in expirations for group in groups
    ]


def phase_of(timestamp: int) -> str | None:
    for name, start, end in PHASES:
        if start <= timestamp < end:
            return name
    return None


@dataclass(frozen=True)
class Trade:
    variant: str
    bars: int
    asset: str
    signal_time: int
    direction: str
    won: bool

    @property
    def phase(self) -> str | None:
        return phase_of(self.signal_time)


# --- Velas -----------------------------------------------------------------------------

def resample_m5(candles: list[dict]) -> list[dict]:
    """Cubos M5 completos (5 velas M1 contiguas); el cubo se cierra en from + 300."""
    buckets: dict[int, list[dict]] = {}
    for candle in candles:
        buckets.setdefault(candle["from"] - candle["from"] % M5, []).append(candle)
    result = []
    for start in sorted(buckets):
        rows = sorted(buckets[start], key=lambda row: row["from"])
        if len(rows) != 5:
            continue
        result.append({
            "from": start, "open": rows[0]["open"], "close": rows[-1]["close"],
            "min": min(row["min"] for row in rows), "max": max(row["max"] for row in rows),
        })
    return result


def m5_ema50_lookup(candles: list[dict]) -> dict[int, tuple[float, float]]:
    """Inicio de cubo M5 -> (cierre, EMA50) calculado solo con cubos hasta ese."""
    m5 = resample_m5(candles)
    if not m5:
        return {}
    close = pd.Series([row["close"] for row in m5], dtype=float)
    ema = close.ewm(span=50, adjust=False).mean()
    return {
        row["from"]: (row["close"], float(value))
        for row, value, position in zip(m5, ema, range(len(m5)))
        if position >= 49
    }


# --- Señales vectorizadas M1 ------------------------------------------------------------

def enrich(candles: list[dict]) -> pd.DataFrame:
    return add_freedom_indicators(add_indicators(candles))


def _shift(values: np.ndarray, periods: int) -> np.ndarray:
    result = np.full(values.shape, np.nan)
    if periods < len(values):
        result[periods:] = values[: len(values) - periods]
    return result


def _rolling_count(mask: np.ndarray, window: int) -> np.ndarray:
    """Cuenta de True en las `window` filas que terminan en cada posición."""
    return pd.Series(mask.astype(float)).rolling(window).sum().to_numpy()


def trend_masks(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Tendencia EMA200 de freedom_v4 evaluada con la fila como vela setup."""
    close = df["close"].to_numpy(float)
    ema = df["ema200"].to_numpy(float)
    atr = df["atr14"].to_numpy(float)
    slope = ema - _shift(ema, 5)
    above = _rolling_count(close > ema, 5)
    below = _rolling_count(close < ema, 5)
    with np.errstate(invalid="ignore"):
        bullish = (close > ema) & (slope >= 0.15 * atr) & (above >= 4)
        bearish = (close < ema) & (slope <= -0.15 * atr) & (below >= 4)
    return bullish, bearish


def setup_masks(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Setup de freedom_v4 en cada fila: (call_setup, put_setup)."""
    close = df["close"].to_numpy(float)
    lower = df["bb_lower14"].to_numpy(float)
    upper = df["bb_upper14"].to_numpy(float)
    atr = df["atr14"].to_numpy(float)
    rsi = df["rsi10"].to_numpy(float)
    bullish, bearish = trend_masks(df)
    with np.errstate(invalid="ignore", divide="ignore"):
        lower_break = (lower - close) / atr
        upper_break = (close - upper) / atr
        lower_walk = _rolling_count(close < lower, 3)
        upper_walk = _rolling_count(close > upper, 3)
        valid = (atr > 0) & ~np.isnan(rsi) & ~np.isnan(lower)
        call = valid & bullish & (lower_break >= MIN_BREAK_ATR) & (lower_break <= MAX_BREAK_ATR) \
            & (rsi <= 30) & (lower_walk <= 1)
        put = valid & bearish & (upper_break >= MIN_BREAK_ATR) & (upper_break <= MAX_BREAK_ATR) \
            & (rsi >= 70) & (upper_walk <= 1)
    return call, put


def v4_signals(df: pd.DataFrame) -> list[tuple[int, str]]:
    """(índice de la vela de confirmación, dirección) de freedom_v4."""
    call_setup, put_setup = setup_masks(df)
    close = df["close"].to_numpy(float)
    open_ = df["open"].to_numpy(float)
    lower = df["bb_lower14"].to_numpy(float)
    upper = df["bb_upper14"].to_numpy(float)
    rsi = df["rsi10"].to_numpy(float)
    setup_atr = _shift(df["atr14"].to_numpy(float), 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        call = (
            _shift(call_setup.astype(float), 1).astype(bool)
            & (close > open_) & ((close - lower) / setup_atr >= MIN_REENTRY_ATR)
            & (rsi > _shift(rsi, 1))
        )
        put = (
            _shift(put_setup.astype(float), 1).astype(bool)
            & (close < open_) & ((upper - close) / setup_atr >= MIN_REENTRY_ATR)
            & (rsi < _shift(rsi, 1))
        )
    return _collect(call, put)


def continuation_signals(df: pd.DataFrame) -> list[tuple[int, str]]:
    """Variante 2: setup v4 en la vela de ruptura, operando a favor de la ruptura."""
    call_setup, put_setup = setup_masks(df)
    # Ruptura inferior (setup call de v4) -> put; ruptura superior -> call.
    return _collect(put_setup, call_setup)


def rejection_signals(df: pd.DataFrame) -> list[tuple[int, str]]:
    """Variante 3: mecha que perfora la banda >= 0,25 ATR y cierre dentro, a favor de EMA200."""
    open_ = df["open"].to_numpy(float)
    close = df["close"].to_numpy(float)
    low = df["min"].to_numpy(float)
    high = df["max"].to_numpy(float)
    lower = df["bb_lower14"].to_numpy(float)
    upper = df["bb_upper14"].to_numpy(float)
    atr = df["atr14"].to_numpy(float)
    bullish, bearish = trend_masks(df)
    candle_range = high - low
    inside = (close >= lower) & (close <= upper)
    with np.errstate(invalid="ignore", divide="ignore"):
        call = (
            bullish & (atr > 0) & inside & (candle_range > 0)
            & ((lower - low) / atr >= MIN_BREAK_ATR)
            & (np.minimum(open_, close) - low >= 0.5 * candle_range)
        )
        put = (
            bearish & (atr > 0) & inside & (candle_range > 0)
            & ((high - upper) / atr >= MIN_BREAK_ATR)
            & (high - np.maximum(open_, close) >= 0.5 * candle_range)
        )
    return _collect(call, put)


def _collect(call: np.ndarray, put: np.ndarray) -> list[tuple[int, str]]:
    # Igual que get_signal: hacen falta al menos FREEDOM_MIN_CANDLES velas cerradas.
    signals = [(int(i), "call") for i in np.flatnonzero(call) if i >= FREEDOM_MIN_CANDLES - 1]
    signals += [(int(i), "put") for i in np.flatnonzero(put) if i >= FREEDOM_MIN_CANDLES - 1]
    return sorted(signals)


def m5_filter(candles: list[dict], signals, lookup) -> list[tuple[int, str]]:
    """Variante 4: la última M5 cerrada a la hora de entrada respalda la dirección."""
    result = []
    for index, direction in signals:
        entry_time = candles[index]["from"] + M1
        bucket = entry_time - entry_time % M5 - M5
        if bucket not in lookup:
            continue
        close, ema = lookup[bucket]
        if (direction == "call" and close > ema) or (direction == "put" and close < ema):
            result.append((index, direction))
    return result


def volatility_bounds(df: pd.DataFrame) -> tuple[float, float] | None:
    """Percentiles 20 y 80 del ancho BB/ATR, solo con velas de desarrollo."""
    times = df["from"].to_numpy()
    width = ((df["bb_upper14"] - df["bb_lower14"]) / df["atr14"]).to_numpy(float)
    mask = (times >= DEV_START) & (times < DEV_END) & np.isfinite(width)
    if not mask.any():
        return None
    return float(np.percentile(width[mask], 20)), float(np.percentile(width[mask], 80))


def volatility_filter(df: pd.DataFrame, signals, bounds) -> list[tuple[int, str]]:
    if bounds is None:
        return []
    width = ((df["bb_upper14"] - df["bb_lower14"]) / df["atr14"]).to_numpy(float)
    low, high = bounds
    # La vela setup de la v4 es la anterior a la confirmación.
    return [(i, d) for i, d in signals if low <= width[i - 1] <= high]


def weekday_filter(candles: list[dict], signals) -> list[tuple[int, str]]:
    return [
        (i, d) for i, d in signals
        if datetime.fromtimestamp(candles[i]["from"] + M1, timezone.utc).weekday() < 5
    ]


# --- Simulación ------------------------------------------------------------------------

def outcome(candles: list[dict], entry: int, bars: int, direction: str, step: int) -> bool | None:
    """Entrada en la apertura de `entry`; cierre de la vela `bars`. Empate = pérdida."""
    last = entry + bars - 1
    if entry < 1 or last >= len(candles):
        return None
    for position in range(entry, last + 1):
        if candles[position]["from"] - candles[position - 1]["from"] != step:
            return None
    start, exit_price = candles[entry]["open"], candles[last]["close"]
    return exit_price > start if direction == "call" else exit_price < start


def simulate(candles, signals, bars: int, step: int = M1, cooldown: int = COOLDOWN):
    """Aplica cooldown en velas desde la entrada, como run_backtest."""
    trades = []
    next_allowed = 0
    for index, direction in signals:
        entry = index + 1
        if entry < next_allowed:
            continue
        won = outcome(candles, entry, bars, direction, step)
        if won is None:
            continue
        trades.append((candles[index]["from"], direction, won))
        next_allowed = entry + cooldown
    return trades


def m5_trades(m5: list[dict], strategy: str) -> list[tuple[int, str, bool]]:
    result = run_backtest(
        m5, strategy=strategy, payout=1.0, expiration_bars=1, cooldown_bars=COOLDOWN,
        minimum_trades=1, timeframe_seconds=M5,
    )
    return [
        (time, direction, pnl > 0)
        for pnl, time, direction in zip(result.pnls, result.signal_times, result.directions)
    ]


def evaluate_file(path_text: str) -> dict:
    path = Path(path_text)
    asset = path.stem.rsplit("_", 1)[0]
    candles = read_candles(path)
    df = enrich(candles)
    v4 = v4_signals(df)
    families = {
        "2-continuacion-ruptura": continuation_signals(df),
        "3-rechazo-inmediato": rejection_signals(df),
        "4-v4-filtro-m5": m5_filter(candles, v4, m5_ema50_lookup(candles)),
        "5-v4-filtro-volatilidad": volatility_filter(df, v4, volatility_bounds(df)),
    }
    if asset_group(asset) == "mercado abierto":
        families["1-v4-mercado-abierto"] = weekday_filter(candles, v4)
    trades = []
    for variant, signals in families.items():
        for bars in M1_EXPIRATIONS:
            trades += [
                Trade(variant, bars, asset, time, direction, won)
                for time, direction, won in simulate(candles, signals, bars)
            ]
    m5 = resample_m5(candles)
    for variant, strategy in (("6-trend-m5", "trend"), ("7-support-channel-m5", "support_channel")):
        trades += [
            Trade(variant, 1, asset, time, direction, won)
            for time, direction, won in m5_trades(m5, strategy)
        ]
    # v4 con vencimiento 5 permite contrastar contra evaluate_v4 (run_backtest).
    v4_check = [time for time, _, _ in simulate(candles, v4, 5)]
    return {"asset": asset, "trades": [asdict(trade) for trade in trades], "v4_check": v4_check}


# --- Selección -------------------------------------------------------------------------

def summarize(trades: list[Trade]) -> dict:
    report = analyze_pnls([PAYOUT if t.won else -1.0 for t in trades], minimum_trades=1)
    return {
        "n": report.trades, "win_rate": report.win_rate,
        "wilson_low": report.wilson_low, "expectancy": report.expectancy,
    }


def members(trades: list[Trade], variant: str, bars: int, group: str, phase: str) -> list[Trade]:
    return [
        t for t in trades
        if t.variant == variant and t.bars == bars and t.phase == phase
        and (group == "todos" or asset_group(t.asset) == group)
    ]


def passes_selection(dev: dict, val: dict) -> bool:
    return (
        dev["n"] >= MIN_DEV_TRADES and val["n"] >= MIN_VAL_TRADES
        and dev["expectancy"] > 0 and val["expectancy"] > 0
    )


def select(trades: list[Trade]) -> tuple[list[dict], list[dict]]:
    """Devuelve (filas dev/val de las 59 combinaciones, finalistas con su test)."""
    rows = []
    for variant, bars, group in combinations():
        dev = summarize(members(trades, variant, bars, group, "desarrollo"))
        val = summarize(members(trades, variant, bars, group, "validación"))
        rows.append({
            "variant": variant, "bars": bars, "group": group, "dev": dev, "val": val,
            "selected": passes_selection(dev, val),
        })
    finalists = sorted(
        (row for row in rows if row["selected"]),
        key=lambda row: row["val"]["wilson_low"], reverse=True,
    )[:MAX_FINALISTS]
    for row in finalists:
        # Única apertura del test sellado, solo para los finalistas.
        test = summarize(members(trades, row["variant"], row["bars"], row["group"], "test"))
        row["test"] = test
        row["test_passed"] = test["n"] >= MIN_TEST_TRADES and test["expectancy"] > 0
    return rows, finalists


def _cell(stats: dict) -> str:
    return f"{stats['n']} | {stats['win_rate']:.2%} | {stats['expectancy']:+.4f}"


def build_report(rows: list[dict], finalists: list[dict], v4_match: str) -> str:
    lines = [
        "# Investigación v5 (protocolo predeclarado)", "",
        f"Payout {PAYOUT}; equilibrio {1 / (1 + PAYOUT):.2%}. Combinaciones probadas: {len(rows)}.",
        f"Contraste v4 vectorizada vs run_backtest (5 velas): {v4_match}.", "",
        "| variante | venc. | grupo | n dev | acierto dev | E dev | n val | acierto val "
        "| E val | Wilson val | pasa |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    ranked = sorted(rows, key=lambda r: min(r["dev"]["expectancy"], r["val"]["expectancy"]),
                    reverse=True)
    for row in ranked:
        lines.append(
            f"| {row['variant']} | {row['bars']} | {row['group']} | {_cell(row['dev'])} "
            f"| {_cell(row['val'])} | {row['val']['wilson_low']:.2%} "
            f"| {'sí' if row['selected'] else 'no'} |"
        )
    lines += ["", "## Test sellado", ""]
    if not finalists:
        lines.append("Ningún candidato pasó desarrollo y validación; el test no se abrió.")
    for row in finalists:
        lines.append(
            f"- {row['variant']} / {row['bars']} velas / {row['group']}: test "
            f"{_cell(row['test'])} -> {'PASA' if row['test_passed'] else 'NO pasa'}"
        )
    return "\n".join(lines)


def v4_consistency(files: list[dict], reference_path: Path) -> str:
    if not reference_path.exists():
        return "sin data/evaluate_v4.json"
    reference = {
        item["asset"]: {int(row["signal_time"]) for row in item["trades"]}
        for item in json.loads(reference_path.read_text(encoding="utf-8"))
    }
    ours = {item["asset"]: set(item["v4_check"]) for item in files}
    common = sum(len(ours.get(a, set()) & times) for a, times in reference.items())
    total_ref = sum(len(times) for times in reference.values())
    total_ours = sum(len(times) for times in ours.values())
    return f"{common} coincidencias; {total_ours} vectorizadas vs {total_ref} de referencia"


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigación v5 predeclarada.")
    parser.add_argument("csv", nargs="+")
    parser.add_argument("--report")
    parser.add_argument("--output-json")
    parser.add_argument("--reference-json", default="data/evaluate_v4.json")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    paths = sorted({
        str(match) for pattern in args.csv
        for match in (Path().glob(pattern) if any(c in pattern for c in "*?[") else [Path(pattern)])
    })
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        files = list(pool.map(evaluate_file, paths))
    trades = [Trade(**row) for item in files for row in item["trades"]]
    rows, finalists = select(trades)
    report = build_report(rows, finalists, v4_consistency(files, Path(args.reference_json)))
    if args.output_json:
        Path(args.output_json).write_text(
            json.dumps({"rows": rows, "finalists": finalists}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    if args.report:
        Path(args.report).write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
