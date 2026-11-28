"""Services for creating customer orders from provisional allocations."""

from dataclasses import dataclass
from decimal import Decimal, localcontext
from uuid import UUID, uuid4

from app.availability import (
    _calculate_inventory_quantities_decimal,
    _decimal_precision,
    _is_finite_number,
    plan_store_order_reservation,
    validate_reservation_ledger,
)
from app.schemas import (
    AllocationResult,
    CustomerLocation,
    CustomerOrder,
    CustomerOrderStatus,
    InventoryReservationLine,
    Order,
    OrderLineReference,
    StoreOrder,
    StoreOrderReservation,
    StoreOrderStatus,
)
from app.store_models import Inventory, Store


@dataclass(frozen=True)
class StoreOrderAcceptanceResult:
    """The accepted order and its newly active inventory reservation."""

    accepted_store_order: StoreOrder
    reservation: StoreOrderReservation


@dataclass(frozen=True)
class StoreOrderCancellationResult:
    """The cancelled order and its released reservation, if it had one."""

    cancelled_store_order: StoreOrder
    reservation: StoreOrderReservation | None


@dataclass(frozen=True)
class StoreOrderCollectionResult:
    """The collected order, complete updated stock snapshot, and consumed claim."""

    collected_store_order: StoreOrder
    updated_inventories: list[Inventory]
    reservation: StoreOrderReservation


@dataclass(frozen=True)
class CustomerOrderCollectionResult:
    """The updated customer order and complete collection state snapshots."""

    updated_customer_order: CustomerOrder
    customer_order_status: CustomerOrderStatus
    updated_inventories: list[Inventory]
    updated_reservations: list[StoreOrderReservation]


@dataclass(frozen=True)
class CustomerOrderTrackingResult:
    """A customer order snapshot and its derived consolidated status."""

    customer_order: CustomerOrder
    customer_order_status: CustomerOrderStatus


_ALLOWED_STORE_ORDER_TRANSITIONS: dict[
    StoreOrderStatus, frozenset[StoreOrderStatus]
] = {
    "pending_acceptance": frozenset(
        {"accepted", "rejected", "cancelled"}
    ),
    "accepted": frozenset({"preparing", "cancelled"}),
    "rejected": frozenset(),
    "preparing": frozenset({"ready_for_pickup", "cancelled"}),
    "ready_for_pickup": frozenset({"collected", "cancelled"}),
    "collected": frozenset(),
    "cancelled": frozenset(),
}


def create_customer_order(
    order: Order,
    customer_location: CustomerLocation,
    allocation_result: AllocationResult,
    stores: list[Store],
) -> CustomerOrder:
    """Create an order snapshot without reserving or changing inventory."""
    if not isinstance(order, Order):
        raise TypeError("order must be an Order instance.")
    if not isinstance(customer_location, CustomerLocation):
        raise TypeError("customer_location must be a CustomerLocation instance.")
    if not isinstance(allocation_result, AllocationResult):
        raise TypeError("allocation_result must be an AllocationResult instance.")
    if not isinstance(stores, list):
        raise TypeError("stores must be a list of Store instances.")
    if any(not isinstance(store, Store) for store in stores):
        raise TypeError("Every stores entry must be a Store instance.")

    if allocation_result.status != "provisional":
        raise ValueError("Only provisional allocations can create customer orders.")
    if allocation_result.inventory_reserved is not False:
        raise ValueError("Allocation must not have reserved inventory.")
    if not allocation_result.store_allocations:
        raise ValueError("Cannot create a customer order without store allocations.")

    stores_by_id: dict[UUID, Store] = {}
    for store in stores:
        if store.store_id in stores_by_id:
            raise ValueError(f"Duplicate store ID: {store.store_id}.")
        stores_by_id[store.store_id] = store

    customer_order_id = uuid4()
    store_orders: list[StoreOrder] = []
    for store_allocation in allocation_result.store_allocations:
        store = stores_by_id.get(store_allocation.store_id)
        if store is None:
            raise ValueError(
                f"Store {store_allocation.store_id} from the allocation was not found."
            )
        if store.name != store_allocation.store_name:
            raise ValueError(
                f"Store name mismatch for {store.store_id}: allocation has "
                f"{store_allocation.store_name!r}, store record has {store.name!r}."
            )

        store_orders.append(
            StoreOrder(
                customer_order_id=customer_order_id,
                store_id=store.store_id,
                store_name=store.name,
                store_address=store.address,
                assigned_items=[
                    order_line.model_copy(deep=True)
                    for order_line in store_allocation.assigned_items
                ],
            )
        )

    return CustomerOrder(
        order_id=customer_order_id,
        customer_location=customer_location.model_copy(deep=True),
        requested_items=[
            item.model_copy(deep=True) for item in order.items
        ],
        store_orders=store_orders,
        unfulfilled_items=[
            item.model_copy(deep=True)
            for item in allocation_result.unfulfilled_items
        ],
    )


def find_customer_order(
    customer_orders: list[CustomerOrder],
    order_id: UUID,
) -> CustomerOrder | None:
    """Return an independent copy of the matching customer order, if present."""
    if not isinstance(customer_orders, list):
        raise TypeError("customer_orders must be a list of CustomerOrder instances.")
    if any(
        not isinstance(customer_order, CustomerOrder)
        for customer_order in customer_orders
    ):
        raise TypeError("Every customer_orders entry must be a CustomerOrder instance.")
    if not isinstance(order_id, UUID):
        raise ValueError("order_id must be a valid UUID.")

    matching_orders = [
        customer_order
        for customer_order in customer_orders
        if customer_order.order_id == order_id
    ]
    if len(matching_orders) > 1:
        raise ValueError(
            f"Multiple customer orders exist for order ID {order_id}."
        )
    if not matching_orders:
        return None

    return matching_orders[0].model_copy(deep=True)


def transition_store_order(
    store_order: StoreOrder,
    new_status: StoreOrderStatus,
) -> StoreOrder:
    """Return a copy of a store order with a valid next status."""
    if not isinstance(store_order, StoreOrder):
        raise TypeError("store_order must be a StoreOrder instance.")

    current_status = store_order.status
    valid_statuses = _ALLOWED_STORE_ORDER_TRANSITIONS
    if not isinstance(new_status, str) or new_status not in valid_statuses:
        raise ValueError(
            f"Cannot transition StoreOrder from {current_status!r} to "
            f"{new_status!r}: unknown requested status."
        )
    if not isinstance(current_status, str) or current_status not in valid_statuses:
        raise ValueError(
            f"Cannot transition StoreOrder from {current_status!r} to "
            f"{new_status!r}: unknown current status."
        )
    if new_status not in valid_statuses[current_status]:
        raise ValueError(
            f"Cannot transition StoreOrder from {current_status!r} to "
            f"{new_status!r}."
        )

    return store_order.model_copy(
        deep=True,
        update={"status": new_status},
    )


def accept_store_order(
    store_order: StoreOrder,
    inventory_records: list[Inventory],
    reservations: list[StoreOrderReservation] | None = None,
) -> StoreOrderAcceptanceResult:
    """Plan stock first, then return an accepted order and active reservation."""
    if not isinstance(store_order, StoreOrder):
        raise TypeError("store_order must be a StoreOrder instance.")
    if store_order.status != "pending_acceptance":
        raise ValueError("Only pending_acceptance store orders can be accepted.")

    plan = plan_store_order_reservation(
        store_order,
        inventory_records,
        reservations,
    )
    reservation = StoreOrderReservation(
        store_order_id=store_order.store_order_id,
        reservation_lines=[
            reservation_line.model_copy(deep=True)
            for reservation_line in plan.reservation_lines
        ],
        status="active",
    )
    accepted_store_order = transition_store_order(store_order, "accepted")
    return StoreOrderAcceptanceResult(
        accepted_store_order=accepted_store_order,
        reservation=reservation,
    )


def cancel_store_order(
    store_order: StoreOrder,
    reservations: list[StoreOrderReservation],
) -> StoreOrderCancellationResult:
    """Cancel a StoreOrder and release its reservation without mutating inputs."""
    if not isinstance(store_order, StoreOrder):
        raise TypeError("store_order must be a StoreOrder instance.")
    if not isinstance(store_order.store_order_id, UUID):
        raise ValueError("StoreOrder must have a valid store order ID.")

    validated_reservations = validate_reservation_ledger(reservations)
    matching_reservations = [
        reservation
        for reservation in validated_reservations
        if reservation.store_order_id == store_order.store_order_id
    ]
    if len(matching_reservations) > 1:
        raise ValueError(
            f"Multiple reservations exist for store order {store_order.store_order_id}."
        )
    reservation = matching_reservations[0] if matching_reservations else None

    if store_order.status == "cancelled":
        if reservation is not None and reservation.status != "released":
            raise ValueError(
                "A cancelled store order cannot have an active or consumed reservation."
            )
        return StoreOrderCancellationResult(
            cancelled_store_order=store_order.model_copy(deep=True),
            reservation=(
                reservation.model_copy(deep=True)
                if reservation is not None
                else None
            ),
        )

    if store_order.status == "pending_acceptance":
        if reservation is not None:
            raise ValueError(
                "A pending store order cannot have an inventory reservation."
            )
        return StoreOrderCancellationResult(
            cancelled_store_order=transition_store_order(
                store_order,
                "cancelled",
            ),
            reservation=None,
        )

    if store_order.status in ("accepted", "preparing", "ready_for_pickup"):
        if reservation is None or reservation.status != "active":
            raise ValueError(
                f"A {store_order.status} store order must have an active "
                "reservation to be cancelled."
            )
        released_reservation = reservation.model_copy(
            deep=True,
            update={"status": "released"},
        )
        cancelled_store_order = transition_store_order(
            store_order,
            "cancelled",
        )
        return StoreOrderCancellationResult(
            cancelled_store_order=cancelled_store_order,
            reservation=released_reservation,
        )

    return StoreOrderCancellationResult(
        cancelled_store_order=transition_store_order(
            store_order,
            "cancelled",
        ),
        reservation=None,
    )


def collect_store_order(
    store_order: StoreOrder,
    inventory_records: list[Inventory],
    reservations: list[StoreOrderReservation],
) -> StoreOrderCollectionResult:
    """Consume an active reservation and return updated copies without mutation."""
    if not isinstance(store_order, StoreOrder):
        raise TypeError("store_order must be a StoreOrder instance.")
    if not isinstance(store_order.store_order_id, UUID):
        raise ValueError("StoreOrder must have a valid store order ID.")
    if not isinstance(store_order.store_id, UUID):
        raise ValueError("StoreOrder must have a valid store ID.")
    if not isinstance(inventory_records, list):
        raise TypeError("inventory_records must be a list of Inventory instances.")
    if any(not isinstance(inventory, Inventory) for inventory in inventory_records):
        raise TypeError(
            "Every inventory_records entry must be an Inventory instance."
        )

    validated_reservations = validate_reservation_ledger(reservations)

    inventories_by_id: dict[UUID, Inventory] = {}
    for inventory in inventory_records:
        if not isinstance(inventory.inventory_id, UUID):
            raise ValueError("Inventory record must have a valid inventory ID.")
        if inventory.inventory_id in inventories_by_id:
            raise ValueError(f"Duplicate inventory ID: {inventory.inventory_id}.")
        if not isinstance(inventory.store_id, UUID):
            raise ValueError("Inventory record must have a valid store ID.")
        if not _is_finite_number(inventory.quantity) or inventory.quantity < 0:
            raise ValueError(
                "Inventory on-hand quantity must be finite and non-negative."
            )
        if inventory.availability_status not in ("available", "unavailable"):
            raise ValueError(
                f"Unknown inventory availability status: "
                f"{inventory.availability_status!r}."
            )
        if inventory.availability_status == "available" and inventory.quantity == 0:
            raise ValueError("Zero inventory quantity cannot be marked available.")
        inventories_by_id[inventory.inventory_id] = inventory

    for reservation in validated_reservations:
        for reservation_line in reservation.reservation_lines:
            if reservation_line.inventory_id not in inventories_by_id:
                raise ValueError(
                    "Reservation references unknown inventory ID: "
                    f"{reservation_line.inventory_id}."
                )

    matching_reservations = [
        reservation
        for reservation in validated_reservations
        if reservation.store_order_id == store_order.store_order_id
    ]
    if len(matching_reservations) != 1:
        raise ValueError(
            "Collection requires exactly one reservation for this store order."
        )
    reservation = matching_reservations[0]

    if store_order.status == "ready_for_pickup":
        if reservation.status != "active":
            raise ValueError(
                "A ready_for_pickup store order requires an active reservation."
            )
    elif store_order.status == "collected":
        if reservation.status != "consumed":
            raise ValueError(
                "A collected store order requires a consumed reservation."
            )
    else:
        raise ValueError(
            "Only ready_for_pickup store orders can be collected."
        )

    for reservation_line in reservation.reservation_lines:
        inventory = inventories_by_id[reservation_line.inventory_id]
        if inventory.store_id != store_order.store_id:
            raise ValueError(
                "Reservation inventory must belong to the StoreOrder's store."
            )

    assigned_lines_by_number: dict[int, OrderLineReference] = {}
    for assigned_line in store_order.assigned_items:
        if assigned_line.line_number in assigned_lines_by_number:
            raise ValueError(
                "StoreOrder assigned line numbers must be unique."
            )
        assigned_lines_by_number[assigned_line.line_number] = assigned_line

    reservation_lines_by_number: dict[int, InventoryReservationLine] = {}
    for reservation_line in reservation.reservation_lines:
        line_number = reservation_line.line_number
        if line_number not in assigned_lines_by_number:
            raise ValueError(
                f"Reservation references unknown or unassigned StoreOrder "
                f"line number {line_number}."
            )
        if line_number in reservation_lines_by_number:
            raise ValueError(
                f"Multiple reservation lines reference StoreOrder line "
                f"number {line_number}."
            )
        reservation_lines_by_number[line_number] = reservation_line

    missing_line_numbers = (
        assigned_lines_by_number.keys() - reservation_lines_by_number.keys()
    )
    if missing_line_numbers:
        raise ValueError(
            "Reservation is missing StoreOrder line numbers: "
            f"{sorted(missing_line_numbers)}."
        )

    for line_number, assigned_line in assigned_lines_by_number.items():
        reservation_line = reservation_lines_by_number[line_number]
        if reservation_line.quantity != assigned_line.item.quantity:
            raise ValueError(
                f"Reservation quantity does not match assigned quantity for "
                f"StoreOrder line number {line_number}."
            )
        inventory = inventories_by_id[reservation_line.inventory_id]
        if inventory.product != assigned_line.item.product:
            raise ValueError(
                f"Reservation inventory product does not match assigned "
                f"product for StoreOrder line number {line_number}."
            )
        if inventory.unit != assigned_line.item.unit:
            raise ValueError(
                f"Reservation inventory unit does not match assigned unit "
                f"for StoreOrder line number {line_number}."
            )

    quantities_by_inventory: dict[UUID, list[Decimal]] = {}
    for reservation_line in reservation.reservation_lines:
        quantities_by_inventory.setdefault(
            reservation_line.inventory_id,
            [],
        ).append(Decimal(str(reservation_line.quantity)))

    on_hand_by_inventory: dict[UUID, Decimal] = {}
    for inventory_id in quantities_by_inventory:
        on_hand, _, _ = _calculate_inventory_quantities_decimal(
            inventories_by_id[inventory_id],
            validated_reservations,
        )
        on_hand_by_inventory[inventory_id] = on_hand

    if store_order.status == "collected":
        return StoreOrderCollectionResult(
            collected_store_order=store_order.model_copy(deep=True),
            updated_inventories=[
                inventory.model_copy(deep=True)
                for inventory in inventory_records
            ],
            reservation=reservation.model_copy(deep=True),
        )

    updated_quantities: dict[UUID, float] = {}
    for inventory_id, line_quantities in quantities_by_inventory.items():
        precision = _decimal_precision(line_quantities, len(line_quantities) + 1)
        with localcontext() as context:
            context.prec = precision
            deduction = sum(line_quantities, Decimal(0))

        on_hand = on_hand_by_inventory[inventory_id]
        if deduction > on_hand:
            raise ValueError(
                f"Reservation quantity {deduction} exceeds on-hand quantity "
                f"{on_hand} for inventory {inventory_id}."
            )

        precision = _decimal_precision(
            [on_hand, deduction],
            len(line_quantities) + 1,
        )
        with localcontext() as context:
            context.prec = precision
            remaining_quantity = on_hand - deduction
        remaining_float = float(remaining_quantity)
        if not _is_finite_number(remaining_float) or remaining_float < 0:
            raise ValueError(
                f"Updated quantity is invalid for inventory {inventory_id}."
            )
        updated_quantities[inventory_id] = remaining_float

    updated_inventories: list[Inventory] = []
    for inventory in inventory_records:
        updated_quantity = updated_quantities.get(inventory.inventory_id)
        if updated_quantity is None:
            updated_inventories.append(inventory.model_copy(deep=True))
            continue
        availability_status = inventory.availability_status
        if updated_quantity == 0:
            availability_status = "unavailable"
        updated_inventories.append(
            inventory.model_copy(
                deep=True,
                update={
                    "quantity": updated_quantity,
                    "availability_status": availability_status,
                },
            )
        )

    consumed_reservation = reservation.model_copy(
        deep=True,
        update={"status": "consumed"},
    )
    collected_store_order = transition_store_order(store_order, "collected")
    return StoreOrderCollectionResult(
        collected_store_order=collected_store_order,
        updated_inventories=updated_inventories,
        reservation=consumed_reservation,
    )


def derive_customer_order_status(
    store_orders: list[StoreOrder],
) -> CustomerOrderStatus:
    """Derive a parent status from its child store-order statuses."""
    if not isinstance(store_orders, list):
        raise TypeError("store_orders must be a list of StoreOrder instances.")
    if not store_orders:
        raise ValueError("Cannot derive a customer status without store orders.")
    if any(not isinstance(store_order, StoreOrder) for store_order in store_orders):
        raise TypeError("Every store_orders entry must be a StoreOrder instance.")

    statuses = [store_order.status for store_order in store_orders]
    for index, status in enumerate(statuses):
        if not isinstance(status, str) or status not in _ALLOWED_STORE_ORDER_TRANSITIONS:
            raise ValueError(
                f"Store order at index {index} has unknown status {status!r}."
            )

    if all(status == "collected" for status in statuses):
        return "completed"
    if all(status == "rejected" for status in statuses):
        return "not_accepted"
    if all(status == "cancelled" for status in statuses):
        return "cancelled"

    terminal_statuses = {"rejected", "collected", "cancelled"}
    if all(status in terminal_statuses for status in statuses):
        return "mixed_terminal"

    if "collected" in statuses:
        return "partially_collected"

    if "ready_for_pickup" in statuses:
        if all(status == "ready_for_pickup" for status in statuses):
            return "ready_for_pickup"
        return "partially_ready"

    if "preparing" in statuses:
        return "preparing"

    if "cancelled" in statuses:
        return "partially_cancelled"

    if all(status == "accepted" for status in statuses):
        return "confirmed"
    if "accepted" in statuses:
        return "partially_accepted"

    return "pending_acceptance"


def get_customer_order_tracking(
    customer_orders: list[CustomerOrder],
    order_id: UUID,
) -> CustomerOrderTrackingResult | None:
    """Return a validated tracking snapshot, or None if the order is missing."""
    customer_order = find_customer_order(customer_orders, order_id)
    if customer_order is None:
        return None

    validated_customer_order = CustomerOrder.model_validate(
        customer_order.model_dump()
    )
    return CustomerOrderTrackingResult(
        customer_order=validated_customer_order,
        customer_order_status=derive_customer_order_status(
            validated_customer_order.store_orders
        ),
    )


def confirm_store_order_collection(
    customer_order: CustomerOrder,
    store_order_id: UUID,
    inventory_records: list[Inventory],
    reservations: list[StoreOrderReservation],
) -> CustomerOrderCollectionResult:
    """Collect one child order and return a consistent updated snapshot."""
    if not isinstance(customer_order, CustomerOrder):
        raise TypeError("customer_order must be a CustomerOrder instance.")
    if not isinstance(store_order_id, UUID):
        raise ValueError("StoreOrder ID must be a valid UUID.")

    validated_customer_order = CustomerOrder.model_validate(
        customer_order.model_dump()
    )
    matching_store_orders = [
        store_order
        for store_order in validated_customer_order.store_orders
        if store_order.store_order_id == store_order_id
    ]
    if len(matching_store_orders) != 1:
        raise ValueError(
            f"StoreOrder {store_order_id} was not found in CustomerOrder "
            f"{validated_customer_order.order_id}."
        )

    collection_result = collect_store_order(
        matching_store_orders[0],
        inventory_records,
        reservations,
    )

    updated_store_orders = [
        (
            collection_result.collected_store_order
            if store_order.store_order_id == store_order_id
            else store_order.model_copy(deep=True)
        )
        for store_order in validated_customer_order.store_orders
    ]
    updated_customer_order_data = validated_customer_order.model_dump()
    updated_customer_order_data["store_orders"] = [
        store_order.model_dump()
        for store_order in updated_store_orders
    ]
    updated_customer_order = CustomerOrder.model_validate(
        updated_customer_order_data
    )

    updated_reservations = [
        (
            collection_result.reservation.model_copy(deep=True)
            if reservation.store_order_id == store_order_id
            else reservation.model_copy(deep=True)
        )
        for reservation in reservations
    ]
    return CustomerOrderCollectionResult(
        updated_customer_order=updated_customer_order,
        customer_order_status=derive_customer_order_status(
            updated_customer_order.store_orders
        ),
        updated_inventories=collection_result.updated_inventories,
        updated_reservations=updated_reservations,
    )
