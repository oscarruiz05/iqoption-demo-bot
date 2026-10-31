import csv
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import iqoptionapi.constants as OP_code
from iqoptionapi.stable_api import IQ_Option
from assets import (
    binary_active_ids, is_connection_error, next_asset_batch, register_missing_assets,
    rejection_cooldown_seconds,
)
from config import Settings
from performance import analyze_pnls, format_report, read_trade_pnls
from orders import (
    RESULT_FALLBACK_INTERVAL_SECONDS, RESULT_FALLBACK_SECONDS, CandleCache, PendingOrder,
    entry_slippage_atr, find_closed_option_pnl, load_pending_orders, order_entry_price,
    poll_order_pnl, save_pending_orders,
)
from payout import PayoutCache
from risk import load_daily_risk
from strategy import STRATEGY_VERSIONS, STRATEGY_WINDOWS, get_signal
from watchdog import WATCHDOG_EXIT_CODE, Watchdog

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s",
                    handlers=[logging.StreamHandler(), logging.FileHandler("bot.log", encoding="utf-8")])
log = logging.getLogger("iq-demo-bot")

TRADE_HEADERS = [
    "utc_time", "asset", "direction", "amount", "order_id", "pnl", "rsi14",
    "strategy", "strategy_version", "candle_time", "signal_close", "ema20", "ema50",
    "reason", "balance_after", "payout_ratio", "quoted_payout", "expiration_min",
    "ema200", "ema200_slope", "ema_slope_atr", "bb_upper", "bb_lower", "rsi10",
    "trend_side_count", "band_break_atr", "signal_delay_seconds",
    "atr14", "order_delay_seconds", "reference_open", "entry_price", "entry_slippage_atr",
]
METRIC_COLUMNS = (
    "ema200", "ema200_slope", "ema_slope_atr", "bb_upper", "bb_lower",
    "rsi10", "trend_side_count", "band_break_atr", "atr14",
)
TRADE_PATH = Path(__file__).with_name("trades.csv")
PENDING_PATH = Path(__file__).with_name("pending_orders.json")
# Sin avance durante este tiempo se interrumpe la espera y se fuerza la reconexión;
# si sigue bloqueado tras el segundo plazo, el proceso termina para que run_bot.ps1
# lo reinicie. Supera el peor caso legítimo de connect_with_retry (~65 s + conexión).
WATCHDOG_STALL_SECONDS = 180
WATCHDOG_HARD_EXIT_SECONDS = 120
FREEDOM_STRATEGIES = {"freedom", "freedom_v3", "freedom_v4"}
FREEDOM_MAX_SIGNAL_DELAY_SECONDS = 8.0
# La API de IQ Option entrega como máximo 1000 velas por consulta.
MAX_CANDLES_PER_REQUEST = 1000


def ensure_trade_schema(path: Path) -> list[str] | None:
    """Añade columnas nuevas al CSV y devuelve su encabezado real."""
    if not path.exists():
        return None
    with path.open("r", newline="", encoding="utf-8") as file:
        rows = list(csv.reader(file))
    if not rows:
        return None
    header = rows[0]
    missing = [column for column in TRADE_HEADERS if column not in header]
    if not missing:
        return header
    migrated = [header + missing]
    for row in rows[1:]:
        if not row:
            continue
        defaults = {"strategy": "trend", "strategy_version": "legacy"}
        migrated.append(row + [defaults.get(column, "") for column in missing])
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows(migrated)
    temporary.replace(path)
    return header + missing


def _blank(value, digits=None):
    if value is None:
        return ""
    return round(value, digits) if digits is not None else value


def save_trade(
    order: PendingOrder, pnl, balance_after=None, entry_price=None, slippage_atr=None,
):
    path = TRADE_PATH
    header = ensure_trade_schema(path)
    signal = order.signal
    metrics = signal.metrics or {}
    row = {
        "utc_time": datetime.now(timezone.utc).isoformat(),
        "asset": order.asset,
        "direction": signal.direction,
        "amount": order.amount,
        "order_id": order.order_id,
        "pnl": pnl,
        "rsi14": round(signal.rsi14, 2),
        "strategy": signal.strategy,
        "strategy_version": STRATEGY_VERSIONS[signal.strategy],
        "candle_time": signal.candle_time,
        "signal_close": signal.close,
        "ema20": signal.ema20,
        "ema50": signal.ema50,
        "reason": signal.reason,
        "balance_after": _blank(balance_after),
        "payout_ratio": pnl / order.amount if pnl > 0 else 0.0,
        "quoted_payout": _blank(order.quoted_payout),
        "expiration_min": order.expiration_min,
        **{column: metrics.get(column, "") for column in METRIC_COLUMNS},
        "signal_delay_seconds": _blank(order.signal_delay_seconds, 3),
        "order_delay_seconds": _blank(order.order_delay_seconds, 3),
        "reference_open": _blank(order.reference_open),
        "entry_price": _blank(entry_price),
        "entry_slippage_atr": _blank(slippage_atr, 4),
    }
    with path.open("a", newline="", encoding="utf-8") as file:
        # Se escribe por nombre de columna: tras una migración el orden del archivo
        # puede diferir de TRADE_HEADERS.
        writer = csv.DictWriter(file, fieldnames=header or TRADE_HEADERS, extrasaction="ignore")
        if header is None:
            writer.writeheader()
        writer.writerow(row)


def resolve_pending_orders(client, pending: dict, risk) -> None:
    """Registra las órdenes cerradas sin bloquear el escaneo de los demás pares."""
    now = time.time()
    for order_id, order in list(pending.items()):
        try:
            pnl = poll_order_pnl(client, order_id)
            if (
                pnl is None
                and now >= order.expires_at + RESULT_FALLBACK_SECONDS
                and now - order.fallback_checked_at >= RESULT_FALLBACK_INTERVAL_SECONDS
            ):
                order.fallback_checked_at = now
                log.warning("%s | Orden %s sin resultado %.0fs después del vencimiento; "
                            "consultando historial", order.asset, order_id,
                            now - order.expires_at)
                pnl = find_closed_option_pnl(client, order_id)
        except Exception as exc:
            log.warning("%s | No se pudo consultar el resultado de %s: %s",
                        order.asset, order_id, exc)
            continue
        if pnl is None:
            continue
        entry_price = order_entry_price(client, order_id)
        slippage = entry_slippage_atr(
            order.signal.direction, entry_price, order.reference_open,
            (order.signal.metrics or {}).get("atr14"),
        )
        try:
            balance_after = float(client.get_balance())
        except Exception:
            balance_after = None
        # Primero trades.csv y después se quita de pending_orders.json: si el proceso
        # muere entre ambos pasos se duplica la fila (límites más estrictos) en vez
        # de perderla.
        save_trade(order, pnl, balance_after, entry_price, slippage)
        del pending[order_id]
        save_pending_orders(PENDING_PATH, pending)
        risk.record(pnl)
        log.info(
            "%s | Resultado orden %s PnL=%.2f | diario=%.2f | entrada=%s ref_open=%s "
            "deslizamientoATR=%s | abiertas=%d",
            order.asset, order_id, pnl, risk.pnl, _blank(entry_price),
            _blank(order.reference_open), _blank(slippage, 3), len(pending),
        )


def format_signal_metrics(signal) -> str:
    metrics = signal.metrics or {}
    if not metrics:
        return ""
    return (
        f" | EMA200={metrics.get('ema200', float('nan')):.5f}"
        f" pendiente={metrics.get('ema200_slope', float('nan')):.5f}"
        f" pendienteATR={metrics.get('ema_slope_atr', float('nan')):.3f}"
        f" BBsup={metrics.get('bb_upper', float('nan')):.5f}"
        f" BBinf={metrics.get('bb_lower', float('nan')):.5f}"
        f" RSI10={metrics.get('rsi10', float('nan')):.2f}"
        f" ladoEMA={metrics.get('trend_side_count', float('nan')):.0f}/5"
        f" rupturaATR={metrics.get('band_break_atr', float('nan')):.3f}"
    )


def _on_soft_stall(stalled_seconds: float) -> None:
    log.error("VIGILANTE | el ciclo lleva %.0fs sin avanzar; se interrumpe la espera "
              "y se fuerza la reconexión", stalled_seconds)


def _on_hard_stall(stalled_seconds: float) -> None:
    log.critical("VIGILANTE | sigue bloqueado tras %.0fs; el proceso termina con código %d "
                 "para que run_bot.ps1 lo reinicie", stalled_seconds, WATCHDOG_EXIT_CODE)
    logging.shutdown()
    # sys.exit no sirve desde otro hilo y el hilo principal está atrapado en la API.
    os._exit(WATCHDOG_EXIT_CODE)


WATCHDOG = Watchdog(
    WATCHDOG_STALL_SECONDS, WATCHDOG_HARD_EXIT_SECONDS, _on_soft_stall, _on_hard_stall,
)


def connect(settings):
    client = IQ_Option(settings.email, settings.password)
    ok, reason = client.connect()
    if not ok:
        raise ConnectionError(f"IQ Option rechazo la conexion: {reason}")
    client.change_balance(settings.account)
    log.info("Conectado a %s | saldo: %.2f", settings.account, client.get_balance())
    register_configured_assets(client, settings.assets)
    return client


def register_configured_assets(client, assets):
    """Completa la tabla fija de iqoptionapi con los ids que informa IQ Option."""
    missing = [asset for asset in assets if asset not in OP_code.ACTIVES]
    if not missing:
        return
    try:
        init_result = (client.get_all_init() or {}).get("result") or {}
    except Exception as exc:
        log.warning("No se pudo actualizar la tabla de pares: %s", exc)
        return
    registered, unknown = register_missing_assets(
        OP_code.ACTIVES, tuple(missing), binary_active_ids(init_result)
    )
    for asset in registered:
        log.info("%s | registrado con id %s", asset, OP_code.ACTIVES[asset])
    if unknown:
        log.warning("Pares desconocidos para IQ Option; se omitirán: %s", ", ".join(unknown))


def connect_with_retry(settings, attempts=5):
    delay = 5
    last_error = None
    for attempt in range(1, attempts + 1):
        WATCHDOG.beat()
        try:
            return connect(settings)
        except Exception as exc:
            last_error = exc
            log.warning("Conexion fallida (%d/%d): %s", attempt, attempts, exc)
            if attempt < attempts:
                time.sleep(delay)
                delay = min(delay * 2, 30)
    raise ConnectionError(f"No fue posible reconectar tras {attempts} intentos: {last_error}")


def reconnect(settings):
    """Devuelve un cliente nuevo, o None si se agotaron los intentos."""
    time.sleep(5)
    try:
        client = connect_with_retry(settings)
    except ConnectionError as reconnect_error:
        log.error("Reconexión agotada; se intentara nuevamente: %s", reconnect_error)
        time.sleep(60)
        return None
    log.info("Conexion restablecida; se reanuda el escaneo por lotes")
    return client


def main():
    cfg = Settings()
    cfg.validate()
    if cfg.account == "REAL":
        log.warning("MODO REAL SELECCIONADO | las operaciones usan dinero real")
        if not cfg.enforce_risk_limits:
            log.warning("REAL | límites diarios, porcentuales y de racha desactivados")
        if not cfg.require_validation_for_real:
            log.warning("REAL | validación histórica de la estrategia desactivada")
        if not cfg.enforce_max_real_amount:
            log.warning("REAL | MAX_REAL_AMOUNT desactivado; se usará IQ_AMOUNT")
        if not cfg.enforce_min_payout:
            log.warning("REAL | filtro de payout desactivado")
    WATCHDOG.start()
    client = connect_with_retry(cfg)
    payouts = PayoutCache(client)
    balance = float(client.get_balance())
    max_stake = balance * cfg.max_risk_per_trade_pct / 100
    if cfg.enforce_risk_limits and cfg.enable_trading and cfg.amount > max_stake:
        message = (
            f"IQ_AMOUNT={cfg.amount:g} arriesga más de {cfg.max_risk_per_trade_pct:g}% "
            f"del saldo ({max_stake:.2f})"
        )
        if cfg.account == "REAL":
            raise ValueError(message)
        if cfg.show_practice_risk_warnings:
            log.warning("PRACTICE | %s; se respeta el monto elegido por el usuario", message)
    percentage_daily_loss = balance * cfg.max_daily_loss_pct / 100
    if not cfg.enforce_risk_limits:
        effective_daily_loss = float("inf")
    elif cfg.account == "REAL":
        effective_daily_loss = min(cfg.max_daily_loss, percentage_daily_loss)
    else:
        effective_daily_loss = cfg.max_daily_loss
        if cfg.show_practice_risk_warnings and cfg.max_daily_loss > percentage_daily_loss:
            log.warning(
                "PRACTICE | MAX_DAILY_LOSS=%.2f supera %.1f%% del saldo (%.2f); "
                "se respeta el límite absoluto elegido",
                cfg.max_daily_loss, cfg.max_daily_loss_pct, percentage_daily_loss,
            )
    if cfg.account == "REAL" and cfg.enable_trading and cfg.require_validation_for_real:
        version = STRATEGY_VERSIONS[cfg.strategy]
        recent_pnls = read_trade_pnls(
            TRADE_PATH, strategy=cfg.strategy, strategy_version=version
        )[-cfg.validation_min_trades:]
        report = analyze_pnls(
            recent_pnls,
            minimum_trades=cfg.validation_min_trades,
            minimum_edge=cfg.validation_min_edge,
        )
        if not report.validated:
            raise ValueError("Estrategia no habilitada para REAL:\n" + format_report(report))
    risk_timezone = ZoneInfo(cfg.risk_timezone)
    risk_day = datetime.now(risk_timezone).date()
    risk = load_daily_risk(
        TRADE_PATH, cfg.max_trades_day, cfg.max_consecutive_losses, effective_daily_loss,
        day=risk_day, day_timezone=risk_timezone,
    )
    last_signal_candles = {asset: None for asset in cfg.assets}
    timeframe_seconds = cfg.timeframe_min * 60
    # Se pide una vela más que la ventana: la última está en formación y se descarta.
    candle_cache = CandleCache(
        min(STRATEGY_WINDOWS[cfg.strategy] + 1, MAX_CANDLES_PER_REQUEST)
    )
    # Órdenes que quedaron abiertas en una ejecución anterior (reinicio o Ctrl+C).
    pending: dict[int, PendingOrder] = load_pending_orders(PENDING_PATH)
    if pending:
        log.warning("Recuperadas %d órdenes abiertas de la ejecución anterior: %s",
                    len(pending), ", ".join(str(order_id) for order_id in pending))
    disabled_until = {asset: 0.0 for asset in cfg.assets}
    next_trade_candle = {asset: 0 for asset in cfg.assets}
    asset_cursor = 0
    last_minute_scan = None
    last_status_log = time.monotonic()
    status_scans = 0
    status_assets_queried = 0
    status_assets_with_candles = 0
    status_signals = 0
    last_closed_candle = None
    log.info("Cuenta=%s | configurados=%s | estrategia=%s | monto=%.2f | trading=%s",
             cfg.account, ", ".join(cfg.assets), cfg.strategy, cfg.amount, cfg.enable_trading)

    while True:
        WATCHDOG.beat()
        current_day = datetime.now(risk_timezone).date()
        if current_day != risk_day:
            risk_day = current_day
            risk = load_daily_risk(
                TRADE_PATH, cfg.max_trades_day, cfg.max_consecutive_losses,
                effective_daily_loss, day=risk_day, day_timezone=risk_timezone,
            )
        if pending:
            resolve_pending_orders(client, pending, risk)
        # Con órdenes abiertas el bot sigue activo para registrar sus resultados.
        if cfg.enable_trading and cfg.enforce_risk_limits and not pending:
            allowed, reason = risk.can_trade(cfg.amount)
            if not allowed:
                log.warning("Bot detenido: %s | PnL=%.2f", reason, risk.pnl)
                break
        try:
            if not client.check_connect():
                raise ConnectionError("WebSocket desconectado antes de consultar velas")
            if timeframe_seconds == 60:
                minute_bucket = int(time.time()) // timeframe_seconds
                if minute_bucket == last_minute_scan:
                    if cfg.enable_trading and cfg.enforce_min_payout:
                        try:
                            payouts.prefetch()
                        except Exception as payout_error:
                            log.debug("Precarga de payout fallida: %s", payout_error)
                    next_boundary = (minute_bucket + 1) * timeframe_seconds
                    wait = max(0.05, next_boundary + 0.25 - time.time())
                    # Con órdenes abiertas se despierta cada segundo para registrar
                    # el resultado apenas IQ Option lo notifique.
                    time.sleep(min(wait, 1.0) if pending else wait)
                    continue
                last_minute_scan = minute_bucket
                # En M1 se analizan todos los pares en el mismo ciclo para evitar
                # esperar 10 segundos entre lotes y entrar tarde en la vela siguiente.
                asset_batch = cfg.assets
            else:
                asset_batch, asset_cursor = next_asset_batch(
                    cfg.assets, asset_cursor, cfg.asset_batch_size
                )
            status_scans += 1
            for asset in asset_batch:
                if time.monotonic() < disabled_until[asset]:
                    continue
                # Algunas versiones de iqoptionapi entran en un bucle de reconexión
                # infinito al pedir velas de un par ausente de su tabla.
                if asset not in OP_code.ACTIVES:
                    continue
                now = int(time.time())
                try:
                    status_assets_queried += 1
                    candles = client.get_candles(
                        asset, timeframe_seconds,
                        candle_cache.request_count(asset, now, timeframe_seconds), now,
                    )
                    WATCHDOG.beat()
                    # En M1 la pausa retrasaría la entrada de los pares siguientes;
                    # la caché ya reduce cada consulta a unas pocas velas.
                    if cfg.asset_request_delay_seconds and timeframe_seconds != 60:
                        time.sleep(cfg.asset_request_delay_seconds)
                except Exception as asset_error:
                    if is_connection_error(asset_error) or not client.check_connect():
                        raise ConnectionError(
                            f"Conexion perdida consultando velas de {asset}"
                        ) from asset_error
                    disabled_until[asset] = time.monotonic() + 300
                    log.warning("%s | No disponible (%s); omitido durante 5 minutos",
                                asset, asset_error)
                    continue
                if not candles:
                    disabled_until[asset] = time.monotonic() + 300
                    log.warning("%s | Sin velas; omitido durante 5 minutos", asset)
                    continue
                status_assets_with_candles += 1
                candles = candle_cache.merge(asset, candles)
                closed = [c for c in candles if int(c["from"]) + timeframe_seconds <= now]
                if closed:
                    candle_time = int(closed[-1]["from"])
                    last_closed_candle = max(last_closed_candle or candle_time, candle_time)
                signal = get_signal(closed, cfg.strategy)
                if signal and signal.candle_time != last_signal_candles[asset]:
                    status_signals += 1
                    last_signal_candles[asset] = signal.candle_time
                    if signal.candle_time < next_trade_candle[asset]:
                        log.info("%s | Señal omitida por espera entre operaciones", asset)
                        continue
                    expiration_min = signal.expiration_min or cfg.expiration_min
                    signal_delay_seconds = max(
                        0.0, time.time() - (signal.candle_time + timeframe_seconds)
                    )
                    if (
                        signal.strategy in FREEDOM_STRATEGIES
                        and signal_delay_seconds > FREEDOM_MAX_SIGNAL_DELAY_SECONDS
                    ):
                        log.info(
                            "%s | freedom | Señal omitida por retraso %.2fs > %.2fs%s",
                            asset, signal_delay_seconds,
                            FREEDOM_MAX_SIGNAL_DELAY_SECONDS,
                            format_signal_metrics(signal),
                        )
                        continue
                    log.info(
                        "%s | %s | SEÑAL %s | close=%.5f RSI=%.2f | "
                        "expiración=%dm | retraso=%.2fs%s",
                        asset, signal.strategy, signal.direction.upper(), signal.close,
                        signal.rsi14, expiration_min, signal_delay_seconds,
                        format_signal_metrics(signal),
                    )
                    if cfg.enable_trading:
                        if any(order.asset == asset for order in pending.values()):
                            log.info("%s | Señal omitida: el par ya tiene una orden abierta",
                                     asset)
                            continue
                        if len(pending) >= cfg.max_open_trades:
                            log.info("%s | Señal omitida: %d operaciones abiertas (máximo %d)",
                                     asset, len(pending), cfg.max_open_trades)
                            continue
                        if cfg.enforce_risk_limits:
                            allowed, reason = risk.can_trade(
                                cfg.amount, len(pending),
                                sum(order.amount for order in pending.values()),
                            )
                            if not allowed:
                                log.info("%s | Señal omitida: %s (abiertas=%d)",
                                         asset, reason, len(pending))
                                continue
                        quoted_payout = None
                        if cfg.enforce_min_payout:
                            try:
                                quoted_payout = payouts.get(asset, expiration_min)
                            except Exception as payout_error:
                                log.warning("%s | No se pudo consultar payout; operación omitida: %s",
                                            asset, payout_error)
                                continue
                            if quoted_payout is None or quoted_payout < cfg.min_payout:
                                shown = "no disponible" if quoted_payout is None else f"{quoted_payout:.0%}"
                                log.info("%s | Payout %s inferior al mínimo %.0f%%; señal omitida",
                                         asset, shown, cfg.min_payout * 100)
                                continue
                        ok, order_id = client.buy(
                            cfg.amount, asset, signal.direction, expiration_min
                        )
                        if not ok:
                            cooldown = rejection_cooldown_seconds(order_id)
                            disabled_until[asset] = time.monotonic() + cooldown
                            log.warning("%s | Orden rechazada: %s | omitido %d minutos",
                                        asset, order_id, cooldown // 60)
                        else:
                            ordered_at = time.time()
                            entry_candle_time = signal.candle_time + timeframe_seconds
                            reference_open = next((
                                float(c["open"]) for c in candles
                                if int(c["from"]) == entry_candle_time
                            ), None)
                            pending[order_id] = PendingOrder(
                                order_id=order_id,
                                asset=asset,
                                signal=signal,
                                amount=cfg.amount,
                                expiration_min=expiration_min,
                                # Límite superior: IQ Option puede sumar un minuto si
                                # la orden entra en la segunda mitad del minuto.
                                expires_at=ordered_at + (expiration_min + 1) * 60,
                                quoted_payout=quoted_payout,
                                signal_delay_seconds=signal_delay_seconds,
                                order_delay_seconds=ordered_at - entry_candle_time,
                                reference_open=reference_open,
                            )
                            save_pending_orders(PENDING_PATH, pending)
                            next_trade_candle[asset] = (
                                signal.candle_time
                                + cfg.min_candles_between_trades * timeframe_seconds
                            )
                            log.info(
                                "%s | Orden %s enviada: %s | retraso_orden=%.2fs | abiertas=%d",
                                asset, cfg.account, order_id,
                                ordered_at - entry_candle_time, len(pending),
                            )
            status_elapsed = time.monotonic() - last_status_log
            if status_elapsed >= cfg.status_log_interval_min * 60:
                if last_closed_candle is None:
                    last_candle_text = "ninguna"
                else:
                    last_candle_text = datetime.fromtimestamp(
                        last_closed_candle, timezone.utc
                    ).isoformat()
                log.info(
                    "ESTADO | activo | conexión=%s | ciclos=%d | consultas=%d | "
                    "con_velas=%d | señales=%d | abiertas=%d | última_vela_UTC=%s",
                    client.check_connect(), status_scans, status_assets_queried,
                    status_assets_with_candles, status_signals, len(pending),
                    last_candle_text,
                )
                last_status_log = time.monotonic()
                status_scans = 0
                status_assets_queried = 0
                status_assets_with_candles = 0
                status_signals = 0
            if timeframe_seconds != 60:
                time.sleep(10)
        except KeyboardInterrupt:
            if not WATCHDOG.take_interrupt():
                log.info("Detenido por el usuario")
                if pending:
                    log.warning("Órdenes abiertas guardadas en %s; se registrarán al "
                                "volver a iniciar el bot: %s", PENDING_PATH.name,
                                ", ".join(str(order_id) for order_id in pending))
                break
            log.warning("VIGILANTE | espera de la API interrumpida; reconectando")
            new_client = reconnect(cfg)
            if new_client is not None:
                client = new_client
                payouts = PayoutCache(client)
        except Exception as exc:
            log.exception("Error recuperable: %s", exc)
            reconnect_required = isinstance(exc, ConnectionError)
            if not reconnect_required:
                try:
                    reconnect_required = not client.check_connect()
                except Exception:
                    reconnect_required = True
            if reconnect_required:
                new_client = reconnect(cfg)
                if new_client is not None:
                    client = new_client
                    payouts = PayoutCache(client)
            else:
                time.sleep(15)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        # La interrupción del vigilante cayó fuera del try del ciclo (p. ej. durante
        # una reconexión): se sale con el código que run_bot.ps1 reinicia.
        if WATCHDOG.take_interrupt():
            log.error("VIGILANTE | bloqueo fuera del ciclo; el proceso se reinicia")
            sys.exit(WATCHDOG_EXIT_CODE)
        log.info("Detenido por el usuario")
