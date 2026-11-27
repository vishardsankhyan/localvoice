"""Deterministic, provisional multi-store order allocation."""

from uuid import UUID

from app.availability import find_available_stores
from app.distance import haversine_distance_km
from app.schemas import (
    AllocationResult,
    CustomerLocation,
    Order,
    OrderItem,
    OrderLineReference,
    StoreAllocation,
    UnfulfilledItem,
)
from app.store_models import Inventory, Store


StoreKey = tuple[str, str]
AssignmentTieKey = tuple[int, int, str, str]
AllocationScore = tuple[
    int,
    int,
    float,
    tuple[StoreKey, ...],
    tuple[AssignmentTieKey, ...],
]


def _store_key(store: Store) -> StoreKey:
    """Return the stable key used to order stores in allocation tie-breaks."""
    return store.name.casefold(), str(store.store_id)


def allocate_order(
    order: Order,
    customer_location: CustomerLocation,
    stores: list[Store],
    inventory_records: list[Inventory],
) -> AllocationResult:
    """Allocate each order line to one store without changing inventory."""
    if not isinstance(order, Order):
        raise TypeError("order must be an Order instance.")
    if not isinstance(customer_location, CustomerLocation):
        raise TypeError("customer_location must be a CustomerLocation instance.")
    if not isinstance(stores, list):
        raise TypeError("stores must be a list of Store instances.")
    if not isinstance(inventory_records, list):
        raise TypeError("inventory_records must be a list of Inventory instances.")
    if any(not isinstance(store, Store) for store in stores):
        raise TypeError("Every stores entry must be a Store instance.")
    if any(not isinstance(item, Inventory) for item in inventory_records):
        raise TypeError("Every inventory_records entry must be an Inventory instance.")
    if any(not isinstance(item, OrderItem) for item in order.items):
        raise TypeError("Every order line must be an OrderItem instance.")
    if not order.items:
        raise ValueError("Order must contain at least one item.")

    store_by_id = {
        store.store_id: store
        for store in stores
        if store.is_active
    }
    if len(store_by_id) != sum(store.is_active for store in stores):
        raise ValueError("Active stores must have unique store IDs.")

    store_keys = {
        store_id: _store_key(store)
        for store_id, store in store_by_id.items()
    }
    store_distances = {
        store_id: haversine_distance_km(customer_location, store)
        for store_id, store in store_by_id.items()
    }

    # Each entry contains inventory-list indices that can fulfil this line alone.
    eligible_record_indexes: list[list[int]] = []
    for order_item in order.items:
        eligible_stores = find_available_stores(
            order_item.product,
            order_item.quantity,
            order_item.unit,
            stores,
            inventory_records,
        )
        eligible_store_ids = {store.store_id for store in eligible_stores}
        eligible_record_indexes.append(
            [
                record_index
                for record_index, inventory in enumerate(inventory_records)
                if inventory.store_id in eligible_store_ids
                and inventory.availability_status == "available"
                and inventory.product == order_item.product
                and inventory.unit == order_item.unit
                and inventory.quantity >= order_item.quantity
            ]
        )

    for record_indexes in eligible_record_indexes:
        record_indexes.sort(
            key=lambda index: (store_keys[inventory_records[index].store_id], index)
        )

    # This private list is the only stock quantity changed during search.
    remaining_quantities = [inventory.quantity for inventory in inventory_records]
    current_assignment: list[int | None] = [None] * len(order.items)
    best_assignment: tuple[int | None, ...] | None = None
    best_score: AllocationScore | None = None

    def score_current_assignment() -> AllocationScore:
        selected_store_ids = {
            inventory_records[record_index].store_id
            for record_index in current_assignment
            if record_index is not None
        }
        sorted_store_ids = sorted(
            selected_store_ids,
            key=lambda store_id: store_keys[store_id],
        )
        selected_store_keys = tuple(store_keys[store_id] for store_id in sorted_store_ids)
        distance_sum = sum(store_distances[store_id] for store_id in sorted_store_ids)

        assignment_sequence: list[AssignmentTieKey] = []
        for line_index, record_index in enumerate(current_assignment):
            line_number = line_index + 1
            if record_index is None:
                assignment_sequence.append((line_number, 1, "", ""))
            else:
                store_id = inventory_records[record_index].store_id
                store_name_key, store_uuid_key = store_keys[store_id]
                assignment_sequence.append(
                    (line_number, 0, store_name_key, store_uuid_key)
                )

        fulfilled_count = sum(
            record_index is not None for record_index in current_assignment
        )
        return (
            -fulfilled_count,
            len(selected_store_ids),
            distance_sum,
            selected_store_keys,
            tuple(assignment_sequence),
        )

    def search(line_index: int) -> None:
        nonlocal best_assignment, best_score

        if line_index == len(order.items):
            candidate_score = score_current_assignment()
            if best_score is None or candidate_score < best_score:
                best_score = candidate_score
                best_assignment = tuple(current_assignment)
            return

        order_item = order.items[line_index]
        for record_index in eligible_record_indexes[line_index]:
            if remaining_quantities[record_index] < order_item.quantity:
                continue

            remaining_quantities[record_index] -= order_item.quantity
            current_assignment[line_index] = record_index
            search(line_index + 1)
            remaining_quantities[record_index] += order_item.quantity

        # Leaving this line unassigned is also explored, with an explicit tie marker.
        current_assignment[line_index] = None
        search(line_index + 1)

    search(0)
    assert best_assignment is not None

    assigned_items_by_store: dict[UUID, list[OrderLineReference]] = {}
    unfulfilled_items: list[UnfulfilledItem] = []

    for line_index, record_index in enumerate(best_assignment):
        order_line = OrderLineReference(
            line_number=line_index + 1,
            item=order.items[line_index],
        )
        if record_index is None:
            if eligible_record_indexes[line_index]:
                reason = (
                    "Matching inventory was sufficient initially, but earlier "
                    "assigned lines left no single record with enough remaining "
                    "quantity."
                )
            else:
                item = order.items[line_index]
                reason = (
                    f"No active store has an available individual inventory record "
                    f"with at least {item.quantity:g} {item.unit} of {item.product}."
                )
            unfulfilled_items.append(
                UnfulfilledItem(order_line=order_line, reason=reason)
            )
            continue

        store_id = inventory_records[record_index].store_id
        assigned_items_by_store.setdefault(store_id, []).append(order_line)

    store_allocations = [
        StoreAllocation(
            store_id=store_id,
            store_name=store_by_id[store_id].name,
            assigned_items=assigned_items_by_store[store_id],
        )
        for store_id in sorted(assigned_items_by_store, key=lambda key: store_keys[key])
    ]

    return AllocationResult(
        store_allocations=store_allocations,
        unfulfilled_items=unfulfilled_items,
        status="provisional",
        inventory_reserved=False,
    )