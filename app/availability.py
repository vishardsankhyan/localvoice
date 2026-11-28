"""Read-only product availability lookup across a list of stores."""

import math
from dataclasses import dataclass
from decimal import Decimal, localcontext
from uuid import UUID

from app.catalogue import find_product, validate_unit
from app.schemas import (
    InventoryReservationLine,
    OrderItem,
    OrderLineReference,
    StoreOrder,
    StoreOrderReservation,
    StoreOrderReservationPlan,
)
from app.store_models import Inventory, Store


@dataclass(frozen=True)
class InventoryQuantitySummary:
    """On-hand, reserved, and available quantities for one inventory record."""

    on_hand_quantity: float
    reserved_quantity: float
    available_quantity: float


def _is_finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def validate_reservation_ledger(
    reservations: object,
) -> list[StoreOrderReservation]:
    """Validate reservation records before any inventory search or calculation."""
    if not isinstance(reservations, list):
        raise TypeError(
            "reservations must be a list of StoreOrderReservation instances."
        )

    seen_reservation_ids: set[UUID] = set()
    seen_store_order_ids: set[UUID] = set()

    for reservation in reservations:
        if not isinstance(reservation, StoreOrderReservation):
            raise TypeError(
                "Every reservations entry must be a StoreOrderReservation instance."
            )
        if not isinstance(reservation.reservation_id, UUID):
            raise ValueError("Reservation must have a valid reservation ID.")
        if not isinstance(reservation.store_order_id, UUID):
            raise ValueError("Reservation must have a valid store order ID.")
        if reservation.reservation_id in seen_reservation_ids:
            raise ValueError(
                f"Duplicate reservation ID: {reservation.reservation_id}."
            )
        if reservation.store_order_id in seen_store_order_ids:
            raise ValueError(
                f"Duplicate store order ID: {reservation.store_order_id}."
            )
        seen_reservation_ids.add(reservation.reservation_id)
        seen_store_order_ids.add(reservation.store_order_id)

        if reservation.status not in ("active", "released", "consumed"):
            raise ValueError(
                f"Unknown reservation status: {reservation.status!r}."
            )
        if not isinstance(reservation.reservation_lines, list):
            raise TypeError("Reservation lines must be a list.")
        if not reservation.reservation_lines:
            raise ValueError("Reservation must contain at least one reservation line.")

        seen_line_numbers: set[int] = set()
        for reservation_line in reservation.reservation_lines:
            if not isinstance(reservation_line, InventoryReservationLine):
                raise TypeError(
                    "Every reservation line must be an InventoryReservationLine instance."
                )
            if not isinstance(reservation_line.inventory_id, UUID):
                raise ValueError("Reservation line must have a valid inventory ID.")
            if (
                isinstance(reservation_line.line_number, bool)
                or not isinstance(reservation_line.line_number, int)
                or reservation_line.line_number < 1
            ):
                raise ValueError("Reservation line number must be a positive integer.")
            if reservation_line.line_number in seen_line_numbers:
                raise ValueError(
                    "Reservation line numbers must be unique within a store order."
                )
            seen_line_numbers.add(reservation_line.line_number)
            if (
                not _is_finite_number(reservation_line.quantity)
                or reservation_line.quantity <= 0
            ):
                raise ValueError(
                    "Reservation quantity must be finite and greater than zero."
                )

    return reservations


def _decimal_precision(values: list[Decimal], term_count: int) -> int:
    if not values:
        return 28
    minimum_exponent = min(value.as_tuple().exponent for value in values)
    maximum_adjusted = max(
        (value.adjusted() for value in values if value),
        default=0,
    )
    return max(
        28,
        maximum_adjusted
        - minimum_exponent
        + len(str(term_count))
        + 2,
    )


def _calculate_inventory_quantities_decimal(
    inventory: Inventory,
    reservations: list[StoreOrderReservation] | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return exact on-hand, reserved, and available stock quantities."""
    if not isinstance(inventory, Inventory):
        raise TypeError("inventory must be an Inventory instance.")
    if not isinstance(inventory.inventory_id, UUID):
        raise ValueError("Inventory record must have a valid inventory ID.")
    if not _is_finite_number(inventory.quantity) or inventory.quantity < 0:
        raise ValueError("Inventory on-hand quantity must be finite and non-negative.")
    if reservations is None:
        reservations = []
    else:
        reservations = validate_reservation_ledger(reservations)

    active_quantities: list[float] = []

    for reservation in reservations:
        for reservation_line in reservation.reservation_lines:
            if (
                reservation.status == "active"
                and reservation_line.inventory_id == inventory.inventory_id
            ):
                active_quantities.append(reservation_line.quantity)

    decimal_on_hand = Decimal(str(inventory.quantity))
    decimal_active_quantities = [
        Decimal(str(quantity)) for quantity in active_quantities
    ]
    precision = _decimal_precision(
        [decimal_on_hand, *decimal_active_quantities],
        len(decimal_active_quantities) + 1,
    )
    with localcontext() as context:
        context.prec = precision
        decimal_reserved = sum(decimal_active_quantities, Decimal(0))
        decimal_available = decimal_on_hand - decimal_reserved

    reserved_quantity = float(decimal_reserved)
    if not math.isfinite(reserved_quantity):
        raise ValueError("Active reserved quantity must be finite.")
    if decimal_reserved > decimal_on_hand:
        raise ValueError(
            f"Active reserved quantity {reserved_quantity:g} exceeds on-hand "
            f"quantity {inventory.quantity:g} for inventory {inventory.inventory_id}."
        )

    return decimal_on_hand, decimal_reserved, decimal_available


def calculate_inventory_quantities(
    inventory: Inventory,
    reservations: list[StoreOrderReservation] | None = None,
) -> InventoryQuantitySummary:
    """Calculate stock quantities without changing inventory or reservations."""
    decimal_on_hand, decimal_reserved, decimal_available = (
        _calculate_inventory_quantities_decimal(inventory, reservations)
    )
    return InventoryQuantitySummary(
        on_hand_quantity=float(decimal_on_hand),
        reserved_quantity=float(decimal_reserved),
        available_quantity=float(decimal_available),
    )


class ReservationPlanningError(ValueError):
    """Raised when one or more store-order lines cannot fit available stock."""

    def __init__(self, line_numbers: list[int]) -> None:
        self.line_numbers = tuple(line_numbers)
        line_list = ", ".join(str(line_number) for line_number in line_numbers)
        super().__init__(
            f"Unable to plan a complete reservation for order line(s): {line_list}."
        )


def plan_store_order_reservation(
    store_order: StoreOrder,
    inventory_records: list[Inventory],
    reservations: list[StoreOrderReservation] | None = None,
) -> StoreOrderReservationPlan:
    """Build a complete, read-only reservation plan for a pending store order."""
    if not isinstance(store_order, StoreOrder):
        raise TypeError("store_order must be a StoreOrder instance.")
    if store_order.status != "pending_acceptance":
        raise ValueError("Only pending_acceptance store orders can be planned.")
    if not isinstance(store_order.store_order_id, UUID):
        raise ValueError("Store order must have a valid store order ID.")
    if not isinstance(store_order.store_id, UUID):
        raise ValueError("Store order must have a valid store ID.")
    if not isinstance(inventory_records, list):
        raise TypeError("inventory_records must be a list of Inventory instances.")
    if any(not isinstance(inventory, Inventory) for inventory in inventory_records):
        raise TypeError("Every inventory_records entry must be an Inventory instance.")

    if reservations is None:
        validated_reservations: list[StoreOrderReservation] = []
    else:
        validated_reservations = validate_reservation_ledger(reservations)

    if any(
        reservation.store_order_id == store_order.store_order_id
        for reservation in validated_reservations
    ):
        raise ValueError(
            "A reservation already exists for this store order; it cannot be planned again."
        )

    if not isinstance(store_order.assigned_items, list):
        raise TypeError("store_order.assigned_items must be a list.")
    if not store_order.assigned_items:
        raise ValueError("store_order must contain at least one assigned item.")

    order_lines: list[tuple[int, OrderItem, str, str, Decimal]] = []
    seen_line_numbers: set[int] = set()
    for order_line in store_order.assigned_items:
        if not isinstance(order_line, OrderLineReference):
            raise TypeError(
                "Every assigned item must be an OrderLineReference instance."
            )
        if (
            isinstance(order_line.line_number, bool)
            or not isinstance(order_line.line_number, int)
            or order_line.line_number < 1
        ):
            raise ValueError("Order line numbers must be positive integers.")
        if order_line.line_number in seen_line_numbers:
            raise ValueError(
                "Store order line numbers must be unique when planning reservations."
            )
        seen_line_numbers.add(order_line.line_number)

        item = order_line.item
        if not isinstance(item, OrderItem):
            raise TypeError("Every assigned order line must contain an OrderItem.")
        if not isinstance(item.product, str):
            raise ValueError("Order item product must be text.")
        canonical_product = find_product(item.product)
        if canonical_product is None:
            raise ValueError(f"Unknown product: {item.product.strip()!r}.")
        if not isinstance(item.unit, str):
            raise ValueError("Order item unit must be text.")
        normalized_unit = item.unit.strip().lower()
        unit_is_valid, unit_message = validate_unit(
            canonical_product,
            normalized_unit,
        )
        if not unit_is_valid:
            raise ValueError(unit_message)
        if not _is_finite_number(item.quantity) or item.quantity <= 0:
            raise ValueError("Order item quantity must be finite and greater than zero.")

        order_lines.append(
            (
                order_line.line_number,
                item,
                canonical_product,
                normalized_unit,
                Decimal(str(item.quantity)),
            )
        )

    inventories_by_id: dict[UUID, Inventory] = {}
    for inventory in inventory_records:
        if not isinstance(inventory.inventory_id, UUID):
            raise ValueError("Inventory record must have a valid inventory ID.")
        if inventory.inventory_id in inventories_by_id:
            raise ValueError(f"Duplicate inventory ID: {inventory.inventory_id}.")
        if not isinstance(inventory.store_id, UUID):
            raise ValueError("Inventory record must have a valid store ID.")
        if inventory.availability_status not in ("available", "unavailable"):
            raise ValueError(
                f"Unknown inventory availability status: "
                f"{inventory.availability_status!r}."
            )
        inventories_by_id[inventory.inventory_id] = inventory

    for reservation in validated_reservations:
        for reservation_line in reservation.reservation_lines:
            if reservation_line.inventory_id not in inventories_by_id:
                raise ValueError(
                    "Reservation references unknown inventory ID: "
                    f"{reservation_line.inventory_id}."
                )

    available_by_id: dict[UUID, Decimal] = {
        inventory_id: _calculate_inventory_quantities_decimal(
            inventory,
            validated_reservations,
        )[2]
        for inventory_id, inventory in inventories_by_id.items()
    }

    matching_inventory: dict[UUID, tuple[str, str]] = {}
    for inventory_id, inventory in inventories_by_id.items():
        if (
            inventory.store_id != store_order.store_id
            or inventory.availability_status != "available"
        ):
            continue
        if not isinstance(inventory.product, str):
            raise ValueError("Inventory product must be text.")
        canonical_product = find_product(inventory.product)
        if canonical_product is None:
            raise ValueError(f"Unknown product: {inventory.product.strip()!r}.")
        if not isinstance(inventory.unit, str):
            raise ValueError("Inventory unit must be text.")
        normalized_unit = inventory.unit.strip().lower()
        unit_is_valid, unit_message = validate_unit(
            canonical_product,
            normalized_unit,
        )
        if not unit_is_valid:
            raise ValueError(unit_message)
        matching_inventory[inventory_id] = (canonical_product, normalized_unit)

    candidates_by_line: dict[int, list[UUID]] = {}
    for line_number, _, product, unit, quantity in order_lines:
        candidates_by_line[line_number] = sorted(
            (
                inventory_id
                for inventory_id, inventory_details in matching_inventory.items()
                if inventory_details == (product, unit)
                and available_by_id[inventory_id] >= quantity
            ),
            key=lambda inventory_id: inventory_id.int,
        )

    individually_unavailable = sorted(
        line_number
        for line_number, candidates in candidates_by_line.items()
        if not candidates
    )
    if individually_unavailable:
        raise ReservationPlanningError(individually_unavailable)

    precision = _decimal_precision(
        [*available_by_id.values(), *(line[4] for line in order_lines)],
        len(order_lines) + 1,
    )
    with localcontext() as context:
        context.prec = precision
        planning_order = sorted(
            order_lines,
            key=lambda line: (
                len(candidates_by_line[line[0]]),
                -line[4],
                line[0],
            ),
        )
        remaining_by_id = dict(available_by_id)
        planned_inventory_by_line: dict[int, UUID] = {}

        def assign_line(index: int) -> bool:
            if index == len(planning_order):
                return True

            line_number, _, _, _, quantity = planning_order[index]
            for inventory_id in candidates_by_line[line_number]:
                if remaining_by_id[inventory_id] < quantity:
                    continue
                remaining_by_id[inventory_id] -= quantity
                planned_inventory_by_line[line_number] = inventory_id
                if assign_line(index + 1):
                    return True
                del planned_inventory_by_line[line_number]
                remaining_by_id[inventory_id] += quantity
            return False

        complete_assignment = assign_line(0)

    if not complete_assignment:
        raise ReservationPlanningError(
            sorted(line_number for line_number, *_ in order_lines)
        )

    return StoreOrderReservationPlan(
        store_order_id=store_order.store_order_id,
        reservation_lines=[
            InventoryReservationLine(
                inventory_id=planned_inventory_by_line[line_number],
                line_number=line_number,
                quantity=float(quantity),
            )
            for line_number, _, _, _, quantity in sorted(order_lines)
        ],
    )


def find_available_stores(
    product_name: str,
    requested_quantity: float,
    unit: str,
    stores: list[Store],
    inventory_records: list[Inventory],
    reservations: list[StoreOrderReservation] | None = None,
) -> list[Store]:
    """Return active stores with one available record that can meet the request."""
    if reservations is not None:
        reservations = validate_reservation_ledger(reservations)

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

        available_quantity = inventory.quantity
        if reservations is not None:
            available_quantity = calculate_inventory_quantities(
                inventory,
                reservations,
            ).available_quantity
        if available_quantity >= requested_quantity:
            qualifying_store_ids.add(inventory.store_id)

    return [
        store
        for store_id, store in active_stores.items()
        if store_id in qualifying_store_ids
    ]