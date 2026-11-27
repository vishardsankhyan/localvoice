"""Simulated in-memory stores and inventory for local development and tests."""

from app.store_models import Inventory, Store


SHARMA_KIRANA = Store(
    name="Sharma Kirana",
    address="12 Market Road",
    neighbourhood="Connaught Place",
    latitude=28.6139,
    longitude=77.2090,
)

GUPTA_GENERAL_STORE = Store(
    name="Gupta General Store",
    address="24 Main Bazaar",
    neighbourhood="Karol Bagh",
    latitude=28.6514,
    longitude=77.1907,
)

FRESH_MART = Store(
    name="Fresh Mart",
    address="5 Green Avenue",
    neighbourhood="Lajpat Nagar",
    latitude=28.5700,
    longitude=77.2433,
)

SAMPLE_STORES = [
    SHARMA_KIRANA,
    GUPTA_GENERAL_STORE,
    FRESH_MART,
]

SAMPLE_INVENTORY = [
    Inventory(
        store_id=SHARMA_KIRANA.store_id,
        product="milk",
        quantity=8,
        unit="litre",
        availability_status="available",
    ),
    Inventory(
        store_id=SHARMA_KIRANA.store_id,
        product="bread",
        quantity=14,
        unit="packet",
        availability_status="available",
    ),
    Inventory(
        store_id=SHARMA_KIRANA.store_id,
        product="eggs",
        quantity=0,
        unit="dozen",
        availability_status="unavailable",
    ),
    Inventory(
        store_id=GUPTA_GENERAL_STORE.store_id,
        product="rice",
        quantity=25,
        unit="kg",
        availability_status="available",
    ),
    Inventory(
        store_id=GUPTA_GENERAL_STORE.store_id,
        product="apple",
        quantity=0,
        unit="piece",
        availability_status="unavailable",
    ),
    Inventory(
        store_id=GUPTA_GENERAL_STORE.store_id,
        product="bread",
        quantity=6,
        unit="packet",
        availability_status="available",
    ),
    Inventory(
        store_id=FRESH_MART.store_id,
        product="milk",
        quantity=12,
        unit="litre",
        availability_status="available",
    ),
    Inventory(
        store_id=FRESH_MART.store_id,
        product="apple",
        quantity=18,
        unit="piece",
        availability_status="available",
    ),
    Inventory(
        store_id=FRESH_MART.store_id,
        product="rice",
        quantity=0,
        unit="kg",
        availability_status="unavailable",
    ),
]