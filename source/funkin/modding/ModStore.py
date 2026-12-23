"""Port of funkin.modding.ModStore: a per-mod scratch dictionary shared between scripts."""
from __future__ import annotations

stores: dict = {}


def register(store_id: str, data=None):
    if store_id in stores:
        return stores[store_id]
    stores[store_id] = {} if data is None else data
    return stores[store_id]


def get(store_id: str):
    return stores.get(store_id)


def remove(store_id: str):
    return stores.pop(store_id, None)
