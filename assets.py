def parse_assets(value: str) -> tuple[str, ...]:
    assets = []
    for item in value.split(","):
        asset = item.strip().upper()
        if asset and asset not in assets:
            assets.append(asset)
    return tuple(assets)


def binary_active_ids(init_result: dict) -> dict[str, int]:
    """Name -> active id of every binary/turbo asset in the get_all_init result."""
    ids = {}
    for kind in ("turbo", "binary"):
        for active_id, active in (init_result.get(kind) or {}).get("actives", {}).items():
            name = str(active.get("name", "")).split(".", 1)[-1]
            if name:
                ids.setdefault(name, int(active_id))
    return ids


def register_missing_assets(
    actives: dict, assets: tuple[str, ...], known_ids: dict[str, int]
) -> tuple[list[str], list[str]]:
    """Add configured assets that iqoptionapi's static table lacks (e.g. AUDUSD-OTC).

    Existing ids are never overwritten. Returns (registered, still_unknown).
    """
    registered, unknown = [], []
    for asset in assets:
        if asset in actives:
            continue
        if asset in known_ids:
            actives[asset] = known_ids[asset]
            registered.append(asset)
        else:
            unknown.append(asset)
    return registered, unknown


def rejection_cooldown_seconds(reason) -> int:
    text = str(reason).lower()
    if "suspended" in text or "not open" in text or "closed" in text:
        return 900
    return 300


def is_connection_error(error) -> bool:
    text = str(error).lower()
    markers = (
        "reconnect", "connection", "websocket", "getaddrinfo",
        "timed out", "timeout", "winerror 10054",
    )
    return isinstance(error, (ConnectionError, TimeoutError)) or any(
        marker in text for marker in markers
    )


def next_asset_batch(
    assets: tuple[str, ...], cursor: int, batch_size: int
) -> tuple[tuple[str, ...], int]:
    """Return a round-robin batch without querying every asset in one burst."""
    if not assets:
        return (), 0
    count = min(batch_size, len(assets))
    batch = tuple(assets[(cursor + index) % len(assets)] for index in range(count))
    return batch, (cursor + count) % len(assets)
