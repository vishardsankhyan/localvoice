"""Read-only product availability lookup across a list of stores."""

import math

from app.catalogue import find_product, validate_unit
from app.store_models import Inventory, Store


def find_available_stores(
    product_name: str,
    requested_quantity: float,
    unit: str,
    stores: list[Store],
    inventory_records: list[Inventory],
) -> list[Store]:
    """Return active stores with one available record that can meet the request."""
    if not isinstance(product_name, str):
        raise ValueError("Product name must be text.")

    canonical_product = find_product(product_name)
    if canonical_product is None:
        raise ValueError(f"Unknown product: {product_name.strip()!r}.")

    if isinstance(requested_quantity, bool) or not isinstance(
        requested_quantity, (int, float)
    ):
        raise ValueError("Requested quantity must be a finite number greater than zero.")

    try:
        quantity_is_finite = math.isfinite(requested_quantity)
    except OverflowError:
        quantity_is_finite = False

    if not quantity_is_finite or requested_quantity <= 0:
        raise ValueError("Requested quantity must be a finite number greater than zero.")

    if not isinstance(unit, str):
        raise ValueError("Unit must be text.")

    unit_is_valid, unit_message = validate_unit(canonical_product, unit)
    if not unit_is_valid:
        raise ValueError(unit_message)
    normalized_unit = unit.strip().lower()

    active_stores = {
        store.store_id: store
        for store in stores
        if store.is_active
    }
    qualifying_store_ids = set()

    for inventory in inventory_records:
        if inventory.store_id not in active_stores:
            continue
        if inventory.availability_status != "available":
            continue

        inventory_product = find_product(inventory.product)
        inventory_unit = inventory.unit.strip().lower()
        if inventory_product != canonical_product or inventory_unit != normalized_unit:
            continue
        if inventory.quantity >= requested_quantity:
            qualifying_store_ids.add(inventory.store_id)

    return [
        store
        for store_id, store in active_stores.items()
        if store_id in qualifying_store_ids
    ]