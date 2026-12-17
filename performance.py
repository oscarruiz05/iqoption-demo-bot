"""Métricas y puerta estadística para historiales de opciones binarias."""

from __future__ import annotations

import argparse
import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class PerformanceReport:
    trades: int
    wins: int
    losses: int
    ties: int
    pnl: float
    win_rate: float
    average_win: float
    average_loss: float
    break_even_win_rate: float
    expectancy: float
    profit_factor: float
    max_drawdown: float
    wilson_low: float
    validated: bool
    reasons: tuple[str, ...]


def wilson_interval(successes: int, trials: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if trials <= 0:
        return 0.0, 1.0
    probability = successes / trials
    denominator = 1 + z * z / trials
    center = (probability + z * z / (2 * trials)) / denominator
    margin = z * math.sqrt(
        probability * (1 - probability) / trials + z * z / (4 * trials * trials)
    ) / denominator
    return max(0.0, center - margin), min(1.0, center + margin)


def analyze_pnls(
    pnls: Iterable[float],
    *,
    minimum_trades: int = 200,
    minimum_edge: float = 0.02,
) -> PerformanceReport:
    values = [float(value) for value in pnls]
    wins = [value for value in values if value > 0]
    losses = [-value for value in values if value < 0]
    ties = len(values) - len(wins) - len(losses)
    decisive = len(wins) + len(losses)
    average_win = sum(wins) / len(wins) if wins else 0.0
    average_loss = sum(losses) / len(losses) if losses else 0.0
    win_rate = len(wins) / decisive if decisive else 0.0
    break_even = (
        average_loss / (average_win + average_loss)
        if average_win > 0 and average_loss > 0
        else 1.0
    )
    wilson_low, _ = wilson_interval(len(wins), decisive)

    equity = peak = max_drawdown = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)

    gross_profit = sum(wins)
    gross_loss = sum(losses)
    profit_factor = gross_profit / gross_loss if gross_loss else math.inf if gross_profit else 0.0
    reasons = []
    if len(values) < minimum_trades:
        reasons.append(f"muestra insuficiente: {len(values)}/{minimum_trades} operaciones")
    if sum(values) <= 0:
        reasons.append("PnL acumulado no positivo")
    if wilson_low <= break_even + minimum_edge:
        reasons.append(
            "el límite inferior de acierto no supera el punto de equilibrio "
            f"más el margen ({wilson_low:.2%} <= {break_even + minimum_edge:.2%})"
        )

    return PerformanceReport(
        trades=len(values), wins=len(wins), losses=len(losses), ties=ties,
        pnl=sum(values), win_rate=win_rate, average_win=average_win,
        average_loss=average_loss, break_even_win_rate=break_even,
        expectancy=sum(values) / len(values) if values else 0.0,
        profit_factor=profit_factor, max_drawdown=max_drawdown,
        wilson_low=wilson_low, validated=not reasons, reasons=tuple(reasons),
    )


def read_trade_pnls(
    path: Path,
    *,
    strategy: str | None = None,
    strategy_version: str | None = None,
) -> list[float]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8") as file:
        rows = csv.DictReader(file)
        return [
            float(row["pnl"])
            for row in rows
            if row.get("pnl", "") != ""
            and (strategy is None or row.get("strategy") == strategy)
            and (strategy_version is None or row.get("strategy_version") == strategy_version)
        ]


def _float_or_none(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def distribution(values: Iterable[float]) -> dict[str, float] | None:
    """Media, mediana y percentil 90 (interpolación lineal)."""
    data = sorted(values)
    if not data:
        return None

    def percentile(fraction: float) -> float:
        position = (len(data) - 1) * fraction
        lower = math.floor(position)
        upper = min(lower + 1, len(data) - 1)
        return data[lower] + (data[upper] - data[lower]) * (position - lower)

    return {"n": len(data), "mean": sum(data) / len(data),
            "median": percentile(0.5), "p90": percentile(0.9)}


@dataclass(frozen=True)
class ExecutionReport:
    order_delay: dict[str, float] | None
    slippage_atr: dict[str, float] | None
    trades: int
    real_wins: int
    # Con el mismo cierre: entrar al reference_open gana con seguridad en `reference_wins`
    # y es indeterminable en `undetermined` (sin precio de cierre en trades.csv).
    comparable: int
    reference_wins_min: int
    reference_wins_max: int
    reference_wins_exact: int | None


def reference_outcome(direction: str, won: bool, entry: float, reference: float) -> bool | None:
    """Resultado al entrar a `reference` conociendo solo el resultado real.

    Call ganada: cierre > entrada. Si reference <= entrada también gana; si no,
    no se puede saber. Simétrico para pérdidas y puts. Empate cuenta como pérdida.
    """
    if direction not in ("call", "put"):
        return None
    better = reference <= entry if direction == "call" else reference >= entry
    worse = reference >= entry if direction == "call" else reference <= entry
    if won and better:
        return True
    if not won and worse:
        return False
    return None


def analyze_execution(rows: Iterable[dict], exit_prices: dict | None = None) -> ExecutionReport:
    """Resume retraso de orden, deslizamiento y acierto real frente a reference_open.

    `exit_prices` (order_id -> precio de cierre) permite calcular el acierto exacto
    al reference_open; sin él se reportan cotas mínima y máxima.
    """
    delays, slippages = [], []
    trades = real_wins = comparable = min_wins = max_wins = 0
    exact_wins, exact_count = 0, 0
    for row in rows:
        pnl = _float_or_none(row.get("pnl"))
        if pnl is None:
            continue
        trades += 1
        won = pnl > 0
        real_wins += won
        delay = _float_or_none(row.get("order_delay_seconds"))
        if delay is not None:
            delays.append(delay)
        slip = _float_or_none(row.get("entry_slippage_atr"))
        if slip is not None:
            slippages.append(slip)
        entry = _float_or_none(row.get("entry_price"))
        reference = _float_or_none(row.get("reference_open"))
        direction = row.get("direction", "")
        if entry is None or reference is None or direction not in ("call", "put"):
            continue
        comparable += 1
        result = reference_outcome(direction, won, entry, reference)
        min_wins += result is True
        max_wins += result is not False
        exit_price = (exit_prices or {}).get(str(row.get("order_id", "")))
        if exit_price is not None:
            exact_count += 1
            exact_wins += (
                exit_price > reference if direction == "call" else exit_price < reference
            )
    exact = exact_wins if exit_prices is not None and exact_count == comparable else None
    return ExecutionReport(
        distribution(delays), distribution(slippages), trades, real_wins,
        comparable, min_wins, max_wins, exact,
    )


def format_execution_report(report: ExecutionReport) -> str:
    def describe(name: str, stats: dict[str, float] | None, unit: str) -> str:
        if stats is None:
            return f"{name}: sin datos"
        return (f"{name} (n={stats['n']}): media {stats['mean']:.3f}{unit} | "
                f"mediana {stats['median']:.3f}{unit} | p90 {stats['p90']:.3f}{unit}")

    lines = [
        describe("Retraso de orden", report.order_delay, " s"),
        describe("Deslizamiento de entrada (+ = peor)", report.slippage_atr, " ATR"),
    ]
    if report.trades:
        lines.append(f"Acierto real: {report.real_wins / report.trades:.2%} "
                     f"({report.real_wins}/{report.trades})")
    if report.comparable:
        if report.reference_wins_exact is not None:
            lines.append(
                "Acierto si se hubiera entrado al reference_open: "
                f"{report.reference_wins_exact / report.comparable:.2%} "
                f"({report.reference_wins_exact}/{report.comparable})"
            )
        else:
            lines.append(
                "Acierto si se hubiera entrado al reference_open: entre "
                f"{report.reference_wins_min / report.comparable:.2%} y "
                f"{report.reference_wins_max / report.comparable:.2%} "
                f"(n={report.comparable}; trades.csv no guarda el precio de cierre)"
            )
    return "\n".join(lines)


def read_trade_rows(path: Path, strategy: str | None = None) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8") as file:
        return [
            row for row in csv.DictReader(file)
            if strategy is None or row.get("strategy") == strategy
        ]


def format_report(report: PerformanceReport) -> str:
    factor = "infinito" if math.isinf(report.profit_factor) else f"{report.profit_factor:.2f}"
    verdict = "VALIDADA" if report.validated else "NO VALIDADA"
    lines = [
        f"Estado: {verdict}",
        f"Operaciones: {report.trades} ({report.wins} ganadas, {report.losses} perdidas, {report.ties} empates)",
        f"PnL: {report.pnl:.2f} | esperanza/operación: {report.expectancy:.4f}",
        f"Acierto: {report.win_rate:.2%} | equilibrio: {report.break_even_win_rate:.2%}",
        f"Límite inferior 95% del acierto: {report.wilson_low:.2%}",
        f"Profit factor: {factor} | drawdown máximo: {report.max_drawdown:.2f}",
    ]
    lines.extend(f"- {reason}" for reason in report.reasons)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evalúa si el historial demuestra una ventaja estadística.")
    parser.add_argument("path", nargs="?", default="trades.csv")
    parser.add_argument("--strategy", choices=(
        "trend", "support_channel", "bollinger_reversal", "freedom", "freedom_v3", "freedom_v4",
    ))
    parser.add_argument("--version", help="Versión exacta de estrategia, por ejemplo trend-v2")
    parser.add_argument("--minimum-trades", type=int, default=200)
    parser.add_argument("--minimum-edge", type=float, default=0.02)
    parser.add_argument("--execution", action="store_true",
                        help="Resume retraso de orden, deslizamiento y acierto al reference_open")
    args = parser.parse_args()
    if args.execution:
        rows = [
            row for row in read_trade_rows(Path(args.path), args.strategy)
            if args.version is None or row.get("strategy_version") == args.version
        ]
        print(format_execution_report(analyze_execution(rows)))
        return
    report = analyze_pnls(
        read_trade_pnls(
            Path(args.path), strategy=args.strategy, strategy_version=args.version
        ),
        minimum_trades=args.minimum_trades,
        minimum_edge=args.minimum_edge,
    )
    print(format_report(report))


if __name__ == "__main__":
    main()
