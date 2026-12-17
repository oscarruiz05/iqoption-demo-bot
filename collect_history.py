"""Descarga velas históricas sin enviar órdenes y las guarda para backtesting."""

from __future__ import annotations

import argparse
import csv
import logging
import time
from pathlib import Path

import iqoptionapi.constants as OP_code
from iqoptionapi.stable_api import IQ_Option

from assets import binary_active_ids, parse_assets, register_missing_assets
from config import Settings


log = logging.getLogger("history-collector")
FIELDS = ("from", "open", "close", "min", "max", "volume")


def connect_read_only(settings: Settings):
    client = IQ_Option(settings.email, settings.password)
    ok, reason = client.connect()
    if not ok:
        raise ConnectionError(f"IQ Option rechazó la conexión: {reason}")
    return client


def register_assets(client, assets) -> None:
    """Añade a la tabla de iqoptionapi los pares que no trae (p. ej. USDJPY-OTC)."""
    missing = tuple(asset for asset in assets if asset not in OP_code.ACTIVES)
    if not missing:
        return
    init_result = (client.get_all_init() or {}).get("result") or {}
    _, unknown = register_missing_assets(
        OP_code.ACTIVES, missing, binary_active_ids(init_result)
    )
    if unknown:
        log.warning("Pares desconocidos; se omitirán: %s", ", ".join(unknown))


def fetch_candles(
    client, asset: str, timeframe_seconds: int, count: int,
    *, since: int | None = None, retries: int = 3,
) -> list[dict]:
    """Pagina hacia atrás desde ahora hasta reunir `count` velas o llegar a `since`.

    Un lote vacío tras reintentos se interpreta como el final del historial disponible.
    """
    candles_by_time: dict[int, dict] = {}
    end_time = int(time.time())
    while len(candles_by_time) < count and (since is None or end_time > since):
        batch_size = min(1000, count - len(candles_by_time))
        batch = None
        for attempt in range(retries):
            try:
                batch = client.get_candles(asset, timeframe_seconds, batch_size, end_time)
            except Exception as exc:
                log.warning("%s: lote fallido (%s); reintento %d", asset, exc, attempt + 1)
                batch = None
            if batch:
                break
            time.sleep(1.0 + attempt)
        if not batch:
            break
        now = int(time.time())
        for candle in batch:
            timestamp = int(candle["from"])
            if timestamp + timeframe_seconds <= now and (since is None or timestamp >= since):
                candles_by_time[timestamp] = candle
        oldest = min(int(candle["from"]) for candle in batch)
        if oldest >= end_time:
            break
        end_time = oldest - 1
        if len(candles_by_time) and len(candles_by_time) % 10000 < batch_size:
            log.info("%s: %d velas (hasta %s)", asset, len(candles_by_time),
                     time.strftime("%Y-%m-%d", time.gmtime(oldest)))
        time.sleep(0.25)
    return [candles_by_time[key] for key in sorted(candles_by_time)][-count:]


def write_candles(path: Path, candles: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        for candle in candles:
            writer.writerow({field: candle.get(field, "") for field in FIELDS})
    temporary.replace(path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Recolecta velas; nunca ejecuta operaciones.")
    parser.add_argument("--assets", help="Lista separada por comas; por defecto usa IQ_ASSETS")
    parser.add_argument("--candles", type=int, default=5000)
    parser.add_argument("--timeframe-min", type=int, choices=(1, 5, 15))
    parser.add_argument("--output-dir", default=str(Path(__file__).with_name("data")))
    parser.add_argument("--days", type=float,
                        help="Límite hacia atrás en días; combina con --candles como tope")
    args = parser.parse_args()
    if args.candles < 100:
        raise ValueError("Se requieren al menos 100 velas")

    settings = Settings()
    if not settings.email or not settings.password:
        raise ValueError("Completa IQ_EMAIL e IQ_PASSWORD en .env")
    assets = parse_assets(args.assets) if args.assets else settings.assets
    timeframe_min = args.timeframe_min or settings.timeframe_min
    output_dir = Path(args.output_dir)
    since = int(time.time() - args.days * 86400) if args.days else None
    client = connect_read_only(settings)
    log.warning("Conexión de solo lectura: no se enviarán órdenes")
    register_assets(client, assets)

    for asset in assets:
        try:
            candles = fetch_candles(
                client, asset, timeframe_min * 60, args.candles, since=since
            )
            if not candles:
                log.warning("%s: sin datos", asset)
                continue
            # Algunos pares (GOOGLE/MSFT-OTC) llevan "/" y no sirven como nombre de archivo.
            path = output_dir / f"{asset.replace('/', '-')}_{timeframe_min}m.csv"
            write_candles(path, candles)
            log.info("%s: %d velas guardadas en %s", asset, len(candles), path)
        except Exception as exc:
            log.warning("%s: no fue posible descargar (%s)", asset, exc)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    main()
