import unittest
from dataclasses import FrozenInstanceError
from itertools import permutations
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.allocation import allocate_order
from app.availability import ReservationPlanningError
from app.order_service import (
    StoreOrderAcceptanceResult,
    StoreOrderCancellationResult,
    StoreOrderCollectionResult,
    CustomerOrderCollectionResult,
    CustomerOrderTrackingResult,
    accept_store_order,
    cancel_store_order,
    collect_store_order,
    confirm_store_order_collection,
    create_customer_order,
    derive_customer_order_status,
    find_customer_order,
    get_customer_order_tracking,
    transition_store_order,
)
from app.sample_data import SAMPLE_INVENTORY, SAMPLE_STORES
from app.schemas import (
    AllocationResult,
    CustomerLocation,
    CustomerOrder,
    CustomerOrderStatus,
    InventoryReservationLine,
    Order,
    OrderItem,
    OrderLineReference,
    StoreAllocation,
    StoreOrder,
    StoreOrderReservation,
    StoreOrderStatus,
)
from app.store_models import Inventory, Store


def make_item(product: str, quantity: float, unit: str) -> OrderItem:
    return OrderItem(product=product, quantity=quantity, unit=unit)


def make_sample_order() -> Order:
    return Order(
        items=[
            make_item("milk", 2, "litre"),
            make_item("bread", 12, "packet"),
            make_item("rice", 10, "kg"),
            make_item("eggs", 10, "dozen"),
        ]
    )


STORE_ORDER_STATUSES: tuple[StoreOrderStatus, ...] = (
    "pending_acceptance",
    "accepted",
    "rejected",
    "preparing",
    "ready_for_pickup",
    "collected",
    "cancelled",
)

ALLOWED_STORE_ORDER_TRANSITIONS = (
    ("pending_acceptance", "accepted"),
    ("pending_acceptance", "rejected"),
    ("pending_acceptance", "cancelled"),
    ("accepted", "preparing"),
    ("accepted", "cancelled"),
    ("preparing", "ready_for_pickup"),
    ("preparing", "cancelled"),
    ("ready_for_pickup", "collected"),
    ("ready_for_pickup", "cancelled"),
)


def make_store_order(status: StoreOrderStatus) -> StoreOrder:
    return StoreOrder(
        customer_order_id=uuid4(),
        store_id=uuid4(),
        store_name="Test Store",
        store_address="1 Test Road",
        assigned_items=[
            OrderLineReference(
                line_number=1,
                item=make_item("milk", 2, "litre"),
            )
        ],
        status=status,
    )


def make_acceptance_order(
    items: list[tuple[int, str, float, str]] | None = None,
    status: StoreOrderStatus = "pending_acceptance",
) -> StoreOrder:
    if items is None:
        items = [(1, "milk", 2, "litre")]
    return StoreOrder(
        customer_order_id=uuid4(),
        store_id=uuid4(),
        store_name="Acceptance Test Store",
        store_address="1 Acceptance Road",
        assigned_items=[
            OrderLineReference(
                line_number=line_number,
                item=make_item(product, quantity, unit),
            )
            for line_number, product, quantity, unit in items
        ],
        status=status,
    )


def make_acceptance_inventory(
    store_order: StoreOrder,
    product: str = "milk",
    quantity: float = 5,
    unit: str = "litre",
    inventory_id: UUID | None = None,
) -> Inventory:
    values: dict[str, object] = {
        "store_id": store_order.store_id,
        "product": product,
        "quantity": quantity,
        "unit": unit,
        "availability_status": "available",
    }
    if inventory_id is not None:
        values["inventory_id"] = inventory_id
    return Inventory.model_validate(values)


CUSTOMER_STATUS_CASES: tuple[
    tuple[tuple[StoreOrderStatus, ...], CustomerOrderStatus],
    ...
] = (
    (("pending_acceptance", "pending_acceptance"), "pending_acceptance"),
    (("rejected", "pending_acceptance"), "pending_acceptance"),
    (("rejected", "accepted"), "partially_accepted"),
    (("accepted", "pending_acceptance"), "partially_accepted"),
    (("accepted", "accepted"), "confirmed"),
    (("preparing", "pending_acceptance"), "preparing"),
    (("preparing", "accepted"), "preparing"),
    (("preparing", "preparing"), "preparing"),
    (("ready_for_pickup", "pending_acceptance"), "partially_ready"),
    (("ready_for_pickup", "accepted"), "partially_ready"),
    (("ready_for_pickup", "preparing"), "partially_ready"),
    (("ready_for_pickup", "ready_for_pickup"), "ready_for_pickup"),
    (("rejected", "ready_for_pickup"), "partially_ready"),
    (("cancelled", "ready_for_pickup"), "partially_ready"),
    (("collected", "pending_acceptance"), "partially_collected"),
    (("collected", "accepted"), "partially_collected"),
    (("collected", "preparing"), "partially_collected"),
    (("collected", "ready_for_pickup"), "partially_collected"),
    (
        ("collected", "rejected", "pending_acceptance"),
        "partially_collected",
    ),
    (("collected", "collected"), "completed"),
    (("cancelled", "pending_acceptance"), "partially_cancelled"),
    (("cancelled", "accepted"), "partially_cancelled"),
    (("cancelled", "preparing"), "preparing"),
    (("rejected", "preparing"), "preparing"),
    (("rejected", "rejected"), "not_accepted"),
    (("cancelled", "cancelled"), "cancelled"),
    (("collected", "rejected"), "mixed_terminal"),
    (("collected", "cancelled"), "mixed_terminal"),
    (("rejected", "cancelled"), "mixed_terminal"),
    (("collected", "rejected", "cancelled"), "mixed_terminal"),
)


class CreateCustomerOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.customer_location = CustomerLocation(
            latitude=28.6139,
            longitude=77.2090,
        )

    def create_sample_allocation(self) -> tuple[Order, AllocationResult]:
        order = make_sample_order()
        allocation = allocate_order(
            order,
            self.customer_location,
            SAMPLE_STORES,
            SAMPLE_INVENTORY,
        )
        return order, allocation

    def test_converts_sample_allocation_with_original_lines_and_store_snapshots(
        self,
    ) -> None:
        order, allocation = self.create_sample_allocation()

        customer_order = create_customer_order(
            order,
            self.customer_location,
            allocation,
            SAMPLE_STORES,
        )

        stores_by_name = {store.name: store for store in SAMPLE_STORES}
        store_orders_by_id = {
            store_order.store_id: store_order
            for store_order in customer_order.store_orders
        }
        self.assertEqual(len(customer_order.store_orders), 2)
        self.assertEqual(
            set(store_orders_by_id),
            {
                stores_by_name["Sharma Kirana"].store_id,
                stores_by_name["Gupta General Store"].store_id,
            },
        )
        self.assertEqual(customer_order.requested_items, order.items)
        self.assertEqual(customer_order.customer_location, self.customer_location)

        expected_assignments = {
            "Sharma Kirana": [1, 2],
            "Gupta General Store": [3],
        }
        for store_name, line_numbers in expected_assignments.items():
            store = stores_by_name[store_name]
            store_order = store_orders_by_id[store.store_id]
            self.assertEqual(store_order.customer_order_id, customer_order.order_id)
            self.assertEqual(store_order.store_name, store.name)
            self.assertEqual(store_order.store_address, store.address)
            self.assertEqual(
                [line.line_number for line in store_order.assigned_items],
                line_numbers,
            )
            self.assertEqual(store_order.status, "pending_acceptance")
            for line in store_order.assigned_items:
                self.assertEqual(line.item, order.items[line.line_number - 1])

        self.assertEqual(len(customer_order.unfulfilled_items), 1)
        self.assertEqual(
            customer_order.unfulfilled_items,
            allocation.unfulfilled_items,
        )
        self.assertEqual(
            customer_order.unfulfilled_items[0].order_line.line_number,
            4,
        )
        self.assertEqual(
            customer_order.unfulfilled_items[0].order_line.item,
            order.items[3],
        )

    def test_rejects_non_provisional_allocation(self) -> None:
        order = Order(items=[make_item("milk", 1, "litre")])
        store = SAMPLE_STORES[0]
        allocation = AllocationResult.model_construct(
            store_allocations=[
                StoreAllocation(
                    store_id=store.store_id,
                    store_name=store.name,
                    assigned_items=[
                        OrderLineReference(
                            line_number=1,
                            item=order.items[0],
                        )
                    ],
                )
            ],
            unfulfilled_items=[],
            status="confirmed",
            inventory_reserved=False,
        )

        with self.assertRaisesRegex(ValueError, "Only provisional allocations"):
            create_customer_order(
                order,
                self.customer_location,
                allocation,
                [store],
            )

    def test_rejects_allocation_that_reserved_inventory(self) -> None:
        order = Order(items=[make_item("milk", 1, "litre")])
        store = SAMPLE_STORES[0]
        allocation = AllocationResult.model_construct(
            store_allocations=[
                StoreAllocation(
                    store_id=store.store_id,
                    store_name=store.name,
                    assigned_items=[
                        OrderLineReference(
                            line_number=1,
                            item=order.items[0],
                        )
                    ],
                )
            ],
            unfulfilled_items=[],
            status="provisional",
            inventory_reserved=True,
        )

        with self.assertRaisesRegex(ValueError, "must not have reserved inventory"):
            create_customer_order(
                order,
                self.customer_location,
                allocation,
                [store],
            )

    def test_rejects_empty_store_allocations(self) -> None:
        order = Order(items=[make_item("milk", 1, "litre")])

        with self.assertRaisesRegex(ValueError, "without store allocations"):
            create_customer_order(
                order,
                self.customer_location,
                AllocationResult(),
                SAMPLE_STORES,
            )

    def test_rejects_unknown_store_uuid(self) -> None:
        order = Order(items=[make_item("milk", 1, "litre")])
        allocation = AllocationResult(
            store_allocations=[
                StoreAllocation(
                    store_id=uuid4(),
                    store_name="Missing Store",
                    assigned_items=[
                        OrderLineReference(line_number=1, item=order.items[0])
                    ],
                )
            ]
        )

        with self.assertRaisesRegex(ValueError, "was not found"):
            create_customer_order(
                order,
                self.customer_location,
                allocation,
                SAMPLE_STORES,
            )

    def test_rejects_duplicate_store_uuids_in_store_list(self) -> None:
        order, allocation = self.create_sample_allocation()
        store = SAMPLE_STORES[0]
        duplicated_stores = [store, store.model_copy(deep=True)]

        with self.assertRaisesRegex(ValueError, "Duplicate store ID"):
            create_customer_order(
                order,
                self.customer_location,
                allocation,
                duplicated_stores,
            )

    def test_rejects_store_name_mismatch(self) -> None:
        order = Order(items=[make_item("milk", 1, "litre")])
        store = SAMPLE_STORES[0]
        allocation = AllocationResult(
            store_allocations=[
                StoreAllocation(
                    store_id=store.store_id,
                    store_name="Different Name",
                    assigned_items=[
                        OrderLineReference(line_number=1, item=order.items[0])
                    ],
                )
            ]
        )

        with self.assertRaisesRegex(ValueError, "Store name mismatch"):
            create_customer_order(
                order,
                self.customer_location,
                allocation,
                [store],
            )

    def test_customer_order_validation_errors_propagate(self) -> None:
        order = Order(items=[make_item("milk", 1, "litre")])
        store = SAMPLE_STORES[0]
        allocation = AllocationResult(
            store_allocations=[
                StoreAllocation(
                    store_id=store.store_id,
                    store_name=store.name,
                    assigned_items=[
                        OrderLineReference(line_number=2, item=order.items[0])
                    ],
                )
            ]
        )

        with self.assertRaises(ValidationError):
            create_customer_order(
                order,
                self.customer_location,
                allocation,
                [store],
            )

    def test_conversion_does_not_mutate_or_share_input_models(self) -> None:
        order, allocation = self.create_sample_allocation()
        order_before = order.model_dump()
        location_before = self.customer_location.model_dump()
        allocation_before = allocation.model_dump()
        stores_before = [store.model_dump() for store in SAMPLE_STORES]
        inventory_before = [item.model_dump() for item in SAMPLE_INVENTORY]

        customer_order = create_customer_order(
            order,
            self.customer_location,
            allocation,
            SAMPLE_STORES,
        )

        self.assertEqual(order.model_dump(), order_before)
        self.assertEqual(self.customer_location.model_dump(), location_before)
        self.assertEqual(allocation.model_dump(), allocation_before)
        self.assertEqual(
            [store.model_dump() for store in SAMPLE_STORES],
            stores_before,
        )
        self.assertEqual(
            [item.model_dump() for item in SAMPLE_INVENTORY],
            inventory_before,
        )

        customer_order.requested_items[0].quantity = 7
        customer_order.customer_location.latitude = 0
        customer_order.store_orders[0].assigned_items[0].item.quantity = 8
        customer_order.unfulfilled_items[0].reason = "Changed copy."

        self.assertEqual(order.model_dump(), order_before)
        self.assertEqual(self.customer_location.model_dump(), location_before)
        self.assertEqual(allocation.model_dump(), allocation_before)
        self.assertEqual(
            [store.model_dump() for store in SAMPLE_STORES],
            stores_before,
        )
        self.assertEqual(
            [item.model_dump() for item in SAMPLE_INVENTORY],
            inventory_before,
        )


class FindCustomerOrderTests(unittest.TestCase):
    def make_customer_order(self, order_id: UUID | None = None) -> CustomerOrder:
        customer_order_id = order_id if order_id is not None else uuid4()
        item = make_item("milk", 2, "litre")
        store_order = StoreOrder(
            customer_order_id=customer_order_id,
            store_id=uuid4(),
            store_name="Lookup Test Store",
            store_address="1 Lookup Road",
            assigned_items=[
                OrderLineReference(line_number=1, item=item),
            ],
        )
        return CustomerOrder(
            order_id=customer_order_id,
            customer_location=CustomerLocation(latitude=0, longitude=0),
            requested_items=[item],
            store_orders=[store_order],
        )

    def test_returns_matching_customer_order(self) -> None:
        customer_order = self.make_customer_order()

        result = find_customer_order([customer_order], customer_order.order_id)

        self.assertIsNotNone(result)
        self.assertEqual(result.order_id, customer_order.order_id)

    def test_returns_none_for_nonexistent_order_id(self) -> None:
        customer_order = self.make_customer_order()

        result = find_customer_order([customer_order], uuid4())

        self.assertIsNone(result)

    def test_returns_none_for_empty_list(self) -> None:
        self.assertIsNone(find_customer_order([], uuid4()))

    def test_rejects_non_list_input(self) -> None:
        with self.assertRaisesRegex(TypeError, "must be a list"):
            find_customer_order((), uuid4())  # type: ignore[arg-type]

    def test_rejects_non_customer_order_entries(self) -> None:
        with self.assertRaisesRegex(TypeError, "Every customer_orders entry"):
            find_customer_order([object()], uuid4())  # type: ignore[list-item]

    def test_rejects_invalid_order_id(self) -> None:
        with self.assertRaisesRegex(ValueError, "valid UUID"):
            find_customer_order([], str(uuid4()))  # type: ignore[arg-type]

    def test_rejects_duplicate_matching_order_ids(self) -> None:
        customer_order = self.make_customer_order()
        duplicate = customer_order.model_copy(deep=True)

        with self.assertRaisesRegex(ValueError, "Multiple customer orders"):
            find_customer_order(
                [customer_order, duplicate],
                customer_order.order_id,
            )

    def test_lookup_does_not_mutate_input_list_or_customer_orders(self) -> None:
        customer_order = self.make_customer_order()
        customer_orders = [customer_order]
        orders_before = [order.model_dump(mode="json") for order in customer_orders]

        find_customer_order(customer_orders, customer_order.order_id)

        self.assertEqual(len(customer_orders), 1)
        self.assertIs(customer_orders[0], customer_order)
        self.assertEqual(
            [order.model_dump(mode="json") for order in customer_orders],
            orders_before,
        )

    def test_lookup_returns_independent_copy_including_nested_store_orders(
        self,
    ) -> None:
        customer_order = self.make_customer_order()

        result = find_customer_order([customer_order], customer_order.order_id)

        self.assertIsNotNone(result)
        self.assertIsNot(result, customer_order)
        self.assertIsNot(result.store_orders[0], customer_order.store_orders[0])
        self.assertIsNot(
            result.store_orders[0].assigned_items[0],
            customer_order.store_orders[0].assigned_items[0],
        )
        self.assertIsNot(
            result.store_orders[0].assigned_items[0].item,
            customer_order.store_orders[0].assigned_items[0].item,
        )

        result.store_orders[0].status = "accepted"
        result.store_orders[0].assigned_items[0].item.quantity = 99

        self.assertEqual(customer_order.store_orders[0].status, "pending_acceptance")
        self.assertEqual(
            customer_order.store_orders[0].assigned_items[0].item.quantity,
            2,
        )


class CustomerOrderTrackingTests(unittest.TestCase):
    def make_customer_order(
        self,
        statuses: tuple[StoreOrderStatus, ...],
        order_id: UUID | None = None,
    ) -> CustomerOrder:
        customer_order_id = order_id if order_id is not None else uuid4()
        requested_items = [
            make_item("milk", index + 1, "litre")
            for index in range(len(statuses))
        ]
        store_orders = [
            StoreOrder(
                customer_order_id=customer_order_id,
                store_id=uuid4(),
                store_name=f"Tracking Store {index + 1}",
                store_address=f"{index + 1} Tracking Road",
                assigned_items=[
                    OrderLineReference(
                        line_number=index + 1,
                        item=item,
                    )
                ],
                status=status,
            )
            for index, (status, item) in enumerate(
                zip(statuses, requested_items)
            )
        ]
        return CustomerOrder(
            order_id=customer_order_id,
            customer_location=CustomerLocation(latitude=0, longitude=0),
            requested_items=requested_items,
            store_orders=store_orders,
        )

    def test_existing_order_returns_tracking_snapshot_and_child_statuses(
        self,
    ) -> None:
        customer_order = self.make_customer_order(
            ("ready_for_pickup", "preparing")
        )
        customer_orders = [customer_order]
        order_before = customer_order.model_dump(mode="json")

        result = get_customer_order_tracking(
            customer_orders,
            customer_order.order_id,
        )

        self.assertIsInstance(result, CustomerOrderTrackingResult)
        self.assertEqual(result.customer_order.order_id, customer_order.order_id)
        self.assertEqual(
            [
                store_order.status
                for store_order in result.customer_order.store_orders
            ],
            ["ready_for_pickup", "preparing"],
        )
        self.assertEqual(result.customer_order_status, "partially_ready")
        self.assertIs(customer_orders[0], customer_order)
        self.assertEqual(customer_order.model_dump(mode="json"), order_before)

    def test_tracking_uses_existing_customer_status_aggregation(self) -> None:
        for statuses, expected_status in CUSTOMER_STATUS_CASES:
            with self.subTest(statuses=statuses):
                customer_order = self.make_customer_order(statuses)

                result = get_customer_order_tracking(
                    [customer_order],
                    customer_order.order_id,
                )

                self.assertIsNotNone(result)
                self.assertEqual(result.customer_order_status, expected_status)
                self.assertEqual(
                    [
                        store_order.status
                        for store_order in result.customer_order.store_orders
                    ],
                    list(statuses),
                )

    def test_missing_order_id_and_empty_list_return_none(self) -> None:
        customer_order = self.make_customer_order(("pending_acceptance",))

        self.assertIsNone(
            get_customer_order_tracking([customer_order], uuid4())
        )
        self.assertIsNone(get_customer_order_tracking([], uuid4()))

    def test_invalid_list_entries_and_order_id_are_rejected(self) -> None:
        with self.assertRaisesRegex(TypeError, "must be a list"):
            get_customer_order_tracking((), uuid4())  # type: ignore[arg-type]
        with self.assertRaisesRegex(TypeError, "Every customer_orders entry"):
            get_customer_order_tracking(
                [object()],  # type: ignore[list-item]
                uuid4(),
            )
        with self.assertRaisesRegex(ValueError, "valid UUID"):
            get_customer_order_tracking(
                [],
                str(uuid4()),  # type: ignore[arg-type]
            )

    def test_duplicate_matching_order_ids_are_rejected(self) -> None:
        customer_order = self.make_customer_order(("pending_acceptance",))
        duplicate = customer_order.model_copy(deep=True)

        with self.assertRaisesRegex(ValueError, "Multiple customer orders"):
            get_customer_order_tracking(
                [customer_order, duplicate],
                customer_order.order_id,
            )

    def test_inconsistent_mutated_order_is_rejected_without_mutation(self) -> None:
        customer_order = self.make_customer_order(
            ("ready_for_pickup", "preparing")
        )
        customer_order.store_orders[1].customer_order_id = uuid4()
        customer_orders = [customer_order]
        orders_before = [order.model_dump(mode="json") for order in customer_orders]

        with self.assertRaises(ValidationError):
            get_customer_order_tracking(customer_orders, customer_order.order_id)

        self.assertIs(customer_orders[0], customer_order)
        self.assertEqual(
            [order.model_dump(mode="json") for order in customer_orders],
            orders_before,
        )

    def test_tracking_result_and_nested_store_orders_are_independent_copies(
        self,
    ) -> None:
        customer_order = self.make_customer_order(
            ("ready_for_pickup", "preparing")
        )
        customer_orders = [customer_order]
        orders_before = [order.model_dump(mode="json") for order in customer_orders]

        result = get_customer_order_tracking(
            customer_orders,
            customer_order.order_id,
        )

        self.assertIsNotNone(result)
        self.assertIsNot(result.customer_order, customer_order)
        for returned, original in zip(
            result.customer_order.store_orders,
            customer_order.store_orders,
        ):
            self.assertIsNot(returned, original)
            self.assertIsNot(returned.assigned_items[0], original.assigned_items[0])
            self.assertIsNot(
                returned.assigned_items[0].item,
                original.assigned_items[0].item,
            )

        result.customer_order.store_orders[0].status = "collected"
        result.customer_order.store_orders[0].assigned_items[0].item.quantity = 99

        self.assertEqual(
            [order.model_dump(mode="json") for order in customer_orders],
            orders_before,
        )


class TransitionStoreOrderTests(unittest.TestCase):
    def test_all_allowed_transitions_return_the_requested_status(self) -> None:
        self.assertEqual(len(ALLOWED_STORE_ORDER_TRANSITIONS), 9)

        for current_status, new_status in ALLOWED_STORE_ORDER_TRANSITIONS:
            with self.subTest(current=current_status, requested=new_status):
                original = make_store_order(current_status)

                updated = transition_store_order(original, new_status)

                self.assertEqual(updated.status, new_status)

    def test_all_forty_forbidden_status_combinations_are_rejected(self) -> None:
        allowed_transitions = set(ALLOWED_STORE_ORDER_TRANSITIONS)
        forbidden_count = 0

        for current_status in STORE_ORDER_STATUSES:
            for new_status in STORE_ORDER_STATUSES:
                if (current_status, new_status) in allowed_transitions:
                    continue

                with self.subTest(current=current_status, requested=new_status):
                    original = make_store_order(current_status)
                    original_before = original.model_dump()

                    with self.assertRaises(ValueError) as raised:
                        transition_store_order(original, new_status)

                    self.assertIn(current_status, str(raised.exception))
                    self.assertIn(new_status, str(raised.exception))
                    self.assertEqual(original.model_dump(), original_before)
                    forbidden_count += 1

        self.assertEqual(forbidden_count, 40)

    def test_invalid_status_values_are_rejected(self) -> None:
        original = make_store_order("pending_acceptance")
        original_before = original.model_dump()

        for invalid_status in ("unknown", "", None):
            with self.subTest(status=invalid_status):
                with self.assertRaises(ValueError) as raised:
                    transition_store_order(  # type: ignore[arg-type]
                        original,
                        invalid_status,
                    )

                self.assertIn("pending_acceptance", str(raised.exception))
                self.assertIn(repr(invalid_status), str(raised.exception))
                self.assertEqual(original.model_dump(), original_before)

    def test_successful_transition_preserves_original_and_other_fields(self) -> None:
        original = make_store_order("accepted")
        original_before = original.model_dump()
        expected_updated = original_before.copy()
        expected_updated["status"] = "preparing"

        updated = transition_store_order(original, "preparing")

        self.assertIsNot(updated, original)
        self.assertEqual(updated.model_dump(), expected_updated)
        self.assertEqual(original.model_dump(), original_before)

    def test_failed_transition_leaves_original_unchanged(self) -> None:
        original = make_store_order("accepted")
        original_before = original.model_dump()

        with self.assertRaises(ValueError):
            transition_store_order(original, "rejected")

        self.assertEqual(original.model_dump(), original_before)

    def test_returned_order_has_independent_nested_assigned_items(self) -> None:
        original = make_store_order("pending_acceptance")
        updated = transition_store_order(original, "accepted")

        updated.assigned_items[0].item.quantity = 9
        updated.assigned_items[0].line_number = 2

        self.assertEqual(original.assigned_items[0].item.quantity, 2)
        self.assertEqual(original.assigned_items[0].line_number, 1)


class AcceptStoreOrderTests(unittest.TestCase):
    def test_successful_acceptance_returns_order_and_active_reservation(self) -> None:
        store_order = make_acceptance_order(
            [
                (4, "milk", 2, "litre"),
                (9, "bread", 3, "packet"),
            ]
        )
        milk_inventory = make_acceptance_inventory(
            store_order,
            quantity=5,
            inventory_id=UUID(int=1),
        )
        bread_inventory = make_acceptance_inventory(
            store_order,
            product="bread",
            quantity=5,
            unit="packet",
            inventory_id=UUID(int=2),
        )
        existing_reservation = StoreOrderReservation(
            store_order_id=uuid4(),
            reservation_lines=[
                InventoryReservationLine(
                    inventory_id=milk_inventory.inventory_id,
                    line_number=1,
                    quantity=1,
                )
            ],
            status="active",
        )
        inventory_records = [milk_inventory, bread_inventory]
        reservations = [existing_reservation]
        order_before = store_order.model_dump(mode="json")
        inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in inventory_records
        ]
        reservations_before = [
            reservation.model_dump(mode="json")
            for reservation in reservations
        ]

        result = accept_store_order(
            store_order,
            inventory_records,
            reservations,
        )

        self.assertIsInstance(result, StoreOrderAcceptanceResult)
        self.assertIsNot(result.accepted_store_order, store_order)
        self.assertEqual(result.accepted_store_order.status, "accepted")
        self.assertEqual(store_order.status, "pending_acceptance")
        self.assertEqual(
            result.accepted_store_order.store_order_id,
            store_order.store_order_id,
        )
        self.assertIsInstance(result.reservation.reservation_id, UUID)
        self.assertNotEqual(
            result.reservation.reservation_id,
            existing_reservation.reservation_id,
        )
        self.assertEqual(
            result.reservation.store_order_id,
            store_order.store_order_id,
        )
        self.assertEqual(result.reservation.status, "active")
        self.assertEqual(
            [
                (line.line_number, line.inventory_id, line.quantity)
                for line in result.reservation.reservation_lines
            ],
            [
                (4, milk_inventory.inventory_id, 2),
                (9, bread_inventory.inventory_id, 3),
            ],
        )
        self.assertEqual(
            [inventory.quantity for inventory in inventory_records],
            [5, 5],
        )
        self.assertEqual(
            store_order.model_dump(mode="json"),
            order_before,
        )
        self.assertEqual(
            [inventory.model_dump(mode="json") for inventory in inventory_records],
            inventories_before,
        )
        self.assertEqual(
            [reservation.model_dump(mode="json") for reservation in reservations],
            reservations_before,
        )

        with self.assertRaises(FrozenInstanceError):
            result.accepted_store_order = store_order  # type: ignore[misc]

        result.accepted_store_order.assigned_items[0].item.quantity = 99
        result.reservation.reservation_lines[0].quantity = 99
        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(
            [reservation.model_dump(mode="json") for reservation in reservations],
            reservations_before,
        )
        self.assertEqual([inventory.quantity for inventory in inventory_records], [5, 5])

    def test_insufficient_stock_propagates_without_partial_result_or_mutation(
        self,
    ) -> None:
        store_order = make_acceptance_order(
            [
                (2, "milk", 3, "litre"),
                (7, "milk", 3, "litre"),
            ]
        )
        inventory = make_acceptance_inventory(store_order, quantity=5)
        order_before = store_order.model_dump(mode="json")
        inventory_before = inventory.model_dump(mode="json")
        reservations: list[StoreOrderReservation] = []
        result = None

        with self.assertRaises(ReservationPlanningError) as raised:
            result = accept_store_order(store_order, [inventory], reservations)

        self.assertEqual(raised.exception.line_numbers, (2, 7))
        self.assertIsNone(result)
        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(inventory.model_dump(mode="json"), inventory_before)
        self.assertEqual(reservations, [])

    def test_rejects_non_store_order_input(self) -> None:
        with self.assertRaises(TypeError):
            accept_store_order(object(), [])  # type: ignore[arg-type]

    def test_rejects_non_list_inventory_without_changing_inputs(self) -> None:
        store_order = make_acceptance_order()
        inventory = make_acceptance_inventory(store_order)
        existing_reservation = StoreOrderReservation(
            store_order_id=uuid4(),
            reservation_lines=[
                InventoryReservationLine(
                    inventory_id=inventory.inventory_id,
                    line_number=1,
                    quantity=1,
                )
            ],
            status="released",
        )
        reservations = [existing_reservation]
        order_before = store_order.model_dump(mode="json")
        inventory_before = inventory.model_dump(mode="json")
        reservations_before = [
            reservation.model_dump(mode="json")
            for reservation in reservations
        ]
        result = None

        with self.assertRaises(TypeError):
            result = accept_store_order(
                store_order,
                (inventory,),  # type: ignore[arg-type]
                reservations,
            )

        self.assertIsNone(result)
        self.assertEqual(store_order.status, "pending_acceptance")
        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(inventory.model_dump(mode="json"), inventory_before)
        self.assertEqual(
            [reservation.model_dump(mode="json") for reservation in reservations],
            reservations_before,
        )

    def test_rejects_accepted_and_other_non_pending_orders(self) -> None:
        for status in STORE_ORDER_STATUSES:
            if status == "pending_acceptance":
                continue
            with self.subTest(status=status):
                store_order = make_acceptance_order(status=status)

                with self.assertRaisesRegex(ValueError, "pending_acceptance"):
                    accept_store_order(store_order, [])

                self.assertEqual(store_order.status, status)

    def test_rejects_existing_reservations_in_every_lifecycle_state(self) -> None:
        store_order = make_acceptance_order()
        inventory = make_acceptance_inventory(store_order)

        for status in ("active", "released", "consumed"):
            with self.subTest(status=status):
                reservation = StoreOrderReservation(
                    store_order_id=store_order.store_order_id,
                    reservation_lines=[
                        InventoryReservationLine(
                            inventory_id=inventory.inventory_id,
                            line_number=1,
                            quantity=1,
                        )
                    ],
                    status=status,
                )

                with self.assertRaisesRegex(ValueError, "already exists"):
                    accept_store_order(
                        store_order,
                        [inventory],
                        [reservation],
                    )

    def test_rejects_malformed_ledger_duplicate_inventory_ids_and_orphans(
        self,
    ) -> None:
        store_order = make_acceptance_order()
        inventory = make_acceptance_inventory(
            store_order,
            inventory_id=UUID(int=1),
        )
        malformed_reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[
                InventoryReservationLine(
                    inventory_id=inventory.inventory_id,
                    line_number=1,
                    quantity=1,
                )
            ],
            status="unknown",
        )
        with self.assertRaisesRegex(ValueError, "Unknown reservation status"):
            accept_store_order(
                store_order,
                [inventory],
                [malformed_reservation],
            )

        duplicate_inventory = make_acceptance_inventory(
            store_order,
            inventory_id=inventory.inventory_id,
        )
        with self.assertRaisesRegex(ValueError, "Duplicate inventory ID"):
            accept_store_order(
                store_order,
                [inventory, duplicate_inventory],
            )

        orphan_reservation = StoreOrderReservation(
            store_order_id=uuid4(),
            reservation_lines=[
                InventoryReservationLine(
                    inventory_id=uuid4(),
                    line_number=1,
                    quantity=1,
                )
            ],
            status="released",
        )
        with self.assertRaisesRegex(ValueError, "unknown inventory ID"):
            accept_store_order(
                store_order,
                [inventory],
                [orphan_reservation],
            )

    def test_repeated_acceptance_using_returned_order_is_rejected(self) -> None:
        store_order = make_acceptance_order()
        inventory = make_acceptance_inventory(store_order)
        result = accept_store_order(store_order, [inventory])
        reservations = [result.reservation]

        with self.assertRaisesRegex(ValueError, "pending_acceptance"):
            accept_store_order(
                result.accepted_store_order,
                [inventory],
                reservations,
            )

        self.assertEqual(len(reservations), 1)
        self.assertEqual(result.accepted_store_order.status, "accepted")


class CancelStoreOrderTests(unittest.TestCase):
    def make_reservation(
        self,
        store_order_id: UUID,
        status: str,
        inventory_id: UUID | None = None,
        reservation_id: UUID | None = None,
    ) -> StoreOrderReservation:
        return StoreOrderReservation(
            reservation_id=reservation_id or uuid4(),
            store_order_id=store_order_id,
            reservation_lines=[
                InventoryReservationLine(
                    inventory_id=inventory_id or uuid4(),
                    line_number=1,
                    quantity=2,
                )
            ],
            status=status,  # type: ignore[arg-type]
        )

    def test_pending_order_without_reservation_can_be_cancelled(self) -> None:
        store_order = make_acceptance_order()
        order_before = store_order.model_dump(mode="json")

        result = cancel_store_order(store_order, [])

        self.assertIsInstance(result, StoreOrderCancellationResult)
        self.assertEqual(result.cancelled_store_order.status, "cancelled")
        self.assertIsNone(result.reservation)
        self.assertEqual(store_order.status, "pending_acceptance")
        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertIsNot(result.cancelled_store_order, store_order)

    def test_active_reservations_are_released_for_cancellable_states(self) -> None:
        for status in ("accepted", "preparing", "ready_for_pickup"):
            with self.subTest(status=status):
                store_order = make_acceptance_order(status=status)
                target = self.make_reservation(
                    store_order.store_order_id,
                    "active",
                    inventory_id=UUID(int=1),
                )
                other_order = make_acceptance_order()
                unrelated = self.make_reservation(
                    other_order.store_order_id,
                    "active",
                    inventory_id=UUID(int=2),
                )
                reservations = [target, unrelated]
                order_before = store_order.model_dump(mode="json")
                reservations_before = [
                    reservation.model_dump(mode="json")
                    for reservation in reservations
                ]

                result = cancel_store_order(store_order, reservations)

                self.assertEqual(result.cancelled_store_order.status, "cancelled")
                self.assertEqual(result.reservation.status, "released")
                self.assertEqual(
                    result.reservation.reservation_id,
                    target.reservation_id,
                )
                self.assertEqual(
                    result.reservation.store_order_id,
                    store_order.store_order_id,
                )
                self.assertIsNot(result.reservation, target)
                self.assertEqual(
                    [line.model_dump() for line in result.reservation.reservation_lines],
                    [line.model_dump() for line in target.reservation_lines],
                )
                self.assertEqual(store_order.model_dump(mode="json"), order_before)
                self.assertEqual(
                    [
                        reservation.model_dump(mode="json")
                        for reservation in reservations
                    ],
                    reservations_before,
                )

                result.cancelled_store_order.assigned_items[0].item.quantity = 99
                result.reservation.reservation_lines[0].quantity = 99
                self.assertEqual(store_order.model_dump(mode="json"), order_before)
                self.assertEqual(
                    [
                        reservation.model_dump(mode="json")
                        for reservation in reservations
                    ],
                    reservations_before,
                )

    def test_cancelled_order_with_released_reservation_is_an_idempotent_no_op(
        self,
    ) -> None:
        store_order = make_acceptance_order(status="cancelled")
        reservation = self.make_reservation(
            store_order.store_order_id,
            "released",
        )
        order_before = store_order.model_dump(mode="json")
        reservation_before = reservation.model_dump(mode="json")

        result = cancel_store_order(store_order, [reservation])

        self.assertEqual(result.cancelled_store_order.status, "cancelled")
        self.assertEqual(result.reservation.status, "released")
        self.assertIsNot(result.cancelled_store_order, store_order)
        self.assertIsNot(result.reservation, reservation)
        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(reservation.model_dump(mode="json"), reservation_before)

    def test_cancelled_order_without_reservation_is_an_idempotent_no_op(self) -> None:
        store_order = make_acceptance_order(status="cancelled")
        order_before = store_order.model_dump(mode="json")

        result = cancel_store_order(store_order, [])

        self.assertEqual(result.cancelled_store_order.status, "cancelled")
        self.assertIsNone(result.reservation)
        self.assertIsNot(result.cancelled_store_order, store_order)
        self.assertEqual(store_order.model_dump(mode="json"), order_before)

    def test_pending_order_with_any_reservation_is_rejected(self) -> None:
        store_order = make_acceptance_order()
        order_before = store_order.model_dump(mode="json")

        for reservation_status in ("active", "released", "consumed"):
            with self.subTest(reservation_status=reservation_status):
                reservation = self.make_reservation(
                    store_order.store_order_id,
                    reservation_status,
                )
                reservation_before = reservation.model_dump(mode="json")

                with self.assertRaisesRegex(ValueError, "pending store order"):
                    cancel_store_order(store_order, [reservation])

                self.assertEqual(store_order.model_dump(mode="json"), order_before)
                self.assertEqual(
                    reservation.model_dump(mode="json"),
                    reservation_before,
                )

    def test_active_orders_require_an_active_reservation(self) -> None:
        for order_status in ("accepted", "preparing", "ready_for_pickup"):
            for reservation_status in (None, "released", "consumed"):
                with self.subTest(
                    order_status=order_status,
                    reservation_status=reservation_status,
                ):
                    store_order = make_acceptance_order(status=order_status)
                    order_before = store_order.model_dump(mode="json")
                    reservations = (
                        []
                        if reservation_status is None
                        else [
                            self.make_reservation(
                                store_order.store_order_id,
                                reservation_status,
                            )
                        ]
                    )
                    reservations_before = [
                        reservation.model_dump(mode="json")
                        for reservation in reservations
                    ]

                    with self.assertRaisesRegex(ValueError, "must have an active"):
                        cancel_store_order(store_order, reservations)

                    self.assertEqual(
                        store_order.model_dump(mode="json"),
                        order_before,
                    )
                    self.assertEqual(
                        [
                            reservation.model_dump(mode="json")
                            for reservation in reservations
                        ],
                        reservations_before,
                    )

    def test_cancelled_order_with_active_or_consumed_reservation_is_rejected(
        self,
    ) -> None:
        store_order = make_acceptance_order(status="cancelled")
        order_before = store_order.model_dump(mode="json")

        for reservation_status in ("active", "consumed"):
            with self.subTest(reservation_status=reservation_status):
                reservation = self.make_reservation(
                    store_order.store_order_id,
                    reservation_status,
                )
                reservation_before = reservation.model_dump(mode="json")

                with self.assertRaisesRegex(ValueError, "cancelled store order"):
                    cancel_store_order(store_order, [reservation])

                self.assertEqual(store_order.model_dump(mode="json"), order_before)
                self.assertEqual(
                    reservation.model_dump(mode="json"),
                    reservation_before,
                )

    def test_rejected_and_collected_orders_cannot_be_cancelled(self) -> None:
        for status in ("rejected", "collected"):
            with self.subTest(status=status):
                store_order = make_acceptance_order(status=status)
                order_before = store_order.model_dump(mode="json")

                with self.assertRaisesRegex(ValueError, "Cannot transition"):
                    cancel_store_order(store_order, [])

                self.assertEqual(store_order.model_dump(mode="json"), order_before)

    def test_invalid_store_order_type_is_rejected(self) -> None:
        with self.assertRaises(TypeError):
            cancel_store_order(object(), [])  # type: ignore[arg-type]

    def test_malformed_and_duplicate_reservation_ledgers_are_rejected(self) -> None:
        store_order = make_acceptance_order(status="accepted")
        invalid_status_reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[
                InventoryReservationLine(
                    inventory_id=uuid4(),
                    line_number=1,
                    quantity=1,
                )
            ],
            status="unknown",
        )
        with self.assertRaisesRegex(ValueError, "Unknown reservation status"):
            cancel_store_order(store_order, [invalid_status_reservation])

        duplicate_reservation_id = uuid4()
        duplicate_ids = [
            self.make_reservation(
                store_order.store_order_id,
                "active",
                reservation_id=duplicate_reservation_id,
            ),
            self.make_reservation(
                uuid4(),
                "released",
                reservation_id=duplicate_reservation_id,
            ),
        ]
        with self.assertRaisesRegex(ValueError, "Duplicate reservation ID"):
            cancel_store_order(store_order, duplicate_ids)

        duplicate_store_order_ids = [
            self.make_reservation(store_order.store_order_id, "active"),
            self.make_reservation(store_order.store_order_id, "released"),
        ]
        with self.assertRaisesRegex(ValueError, "Duplicate store order ID"):
            cancel_store_order(store_order, duplicate_store_order_ids)


class CollectStoreOrderTests(unittest.TestCase):
    def make_reservation(
        self,
        store_order_id: UUID,
        status: str,
        lines: list[tuple[UUID, int, float]],
    ) -> StoreOrderReservation:
        return StoreOrderReservation(
            store_order_id=store_order_id,
            reservation_lines=[
                InventoryReservationLine(
                    inventory_id=inventory_id,
                    line_number=line_number,
                    quantity=quantity,
                )
                for inventory_id, line_number, quantity in lines
            ],
            status=status,  # type: ignore[arg-type]
        )

    def assert_invalid_collection_preserves_inputs(
        self,
        store_order: StoreOrder,
        inventory_records: list[Inventory],
        reservations: list[StoreOrderReservation],
    ) -> None:
        order_before = store_order.model_dump(mode="json")
        inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in inventory_records
        ]
        reservations_before = [
            reservation.model_dump(mode="json")
            for reservation in reservations
        ]

        with self.assertRaises(ValueError):
            collect_store_order(store_order, inventory_records, reservations)

        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(
            [
                inventory.model_dump(mode="json")
                for inventory in inventory_records
            ],
            inventories_before,
        )
        self.assertEqual(
            [
                reservation.model_dump(mode="json")
                for reservation in reservations
            ],
            reservations_before,
        )

    def test_collection_rejects_reservation_for_unknown_line_number(self) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")
        inventory = make_acceptance_inventory(store_order, quantity=5)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 2, 2)],
        )

        self.assert_invalid_collection_preserves_inputs(
            store_order,
            [inventory],
            [reservation],
        )

    def test_collection_rejects_duplicate_assigned_line_numbers(self) -> None:
        store_order = make_acceptance_order(
            [
                (1, "milk", 2, "litre"),
                (1, "bread", 3, "packet"),
            ],
            status="ready_for_pickup",
        )
        inventory = make_acceptance_inventory(store_order, quantity=5)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 2)],
        )

        self.assert_invalid_collection_preserves_inputs(
            store_order,
            [inventory],
            [reservation],
        )

    def test_collection_rejects_assigned_line_without_reservation(self) -> None:
        store_order = make_acceptance_order(
            [
                (1, "milk", 2, "litre"),
                (4, "bread", 3, "packet"),
            ],
            status="ready_for_pickup",
        )
        inventory = make_acceptance_inventory(store_order, quantity=5)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 2)],
        )

        self.assert_invalid_collection_preserves_inputs(
            store_order,
            [inventory],
            [reservation],
        )

    def test_collection_rejects_reservation_quantity_mismatch(self) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")
        inventory = make_acceptance_inventory(store_order, quantity=5)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 1)],
        )

        self.assert_invalid_collection_preserves_inputs(
            store_order,
            [inventory],
            [reservation],
        )

    def test_collection_rejects_referenced_inventory_product_mismatch(self) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")
        inventory = make_acceptance_inventory(
            store_order,
            product="bread",
            quantity=5,
            unit="packet",
        )
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 2)],
        )

        self.assert_invalid_collection_preserves_inputs(
            store_order,
            [inventory],
            [reservation],
        )

    def test_collection_rejects_referenced_inventory_unit_mismatch(self) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")
        inventory = make_acceptance_inventory(
            store_order,
            quantity=5,
            unit="ml",
        )
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 2)],
        )

        self.assert_invalid_collection_preserves_inputs(
            store_order,
            [inventory],
            [reservation],
        )

    def test_collection_rejects_duplicate_reservation_line_numbers(self) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")
        inventory = make_acceptance_inventory(store_order, quantity=5)
        reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=store_order.store_order_id,
            reservation_lines=[
                InventoryReservationLine(
                    inventory_id=inventory.inventory_id,
                    line_number=1,
                    quantity=1,
                ),
                InventoryReservationLine(
                    inventory_id=inventory.inventory_id,
                    line_number=1,
                    quantity=1,
                ),
            ],
            status="active",
        )

        self.assert_invalid_collection_preserves_inputs(
            store_order,
            [inventory],
            [reservation],
        )

    def test_collection_matches_multiple_assigned_and_reserved_lines(self) -> None:
        store_order = make_acceptance_order(
            [
                (2, "milk", 2, "litre"),
                (7, "bread", 3, "packet"),
            ],
            status="ready_for_pickup",
        )
        milk = make_acceptance_inventory(
            store_order,
            product="milk",
            quantity=5,
            unit="litre",
            inventory_id=UUID(int=1),
        )
        bread = make_acceptance_inventory(
            store_order,
            product="bread",
            quantity=7,
            unit="packet",
            inventory_id=UUID(int=2),
        )
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [
                (bread.inventory_id, 7, 3),
                (milk.inventory_id, 2, 2),
            ],
        )

        result = collect_store_order(
            store_order,
            [milk, bread],
            [reservation],
        )

        self.assertEqual(
            [inventory.quantity for inventory in result.updated_inventories],
            [3, 4],
        )

    def test_collection_deducts_target_stock_and_returns_complete_ordered_copies(
        self,
    ) -> None:
        store_order = make_acceptance_order(
            [(2, "milk", 2, "litre")],
            status="ready_for_pickup",
        )
        untouched = make_acceptance_inventory(
            store_order,
            quantity=8,
            inventory_id=UUID(int=1),
        )
        targeted = make_acceptance_inventory(
            store_order,
            quantity=5,
            inventory_id=UUID(int=2),
        )
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(targeted.inventory_id, 2, 2)],
        )
        inventory_records = [untouched, targeted]
        order_before = store_order.model_dump(mode="json")
        inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in inventory_records
        ]
        reservation_before = reservation.model_dump(mode="json")

        result = collect_store_order(
            store_order,
            inventory_records,
            [reservation],
        )

        self.assertIsInstance(result, StoreOrderCollectionResult)
        self.assertEqual(result.collected_store_order.status, "collected")
        self.assertEqual(
            result.reservation.model_dump(mode="json")["status"],
            "consumed",
        )
        self.assertEqual(
            [
                (inventory.inventory_id, inventory.quantity)
                for inventory in result.updated_inventories
            ],
            [(untouched.inventory_id, 8), (targeted.inventory_id, 3)],
        )
        self.assertEqual(
            [inventory.inventory_id for inventory in result.updated_inventories],
            [inventory.inventory_id for inventory in inventory_records],
        )
        self.assertTrue(
            all(
                updated is not original
                for updated, original in zip(
                    result.updated_inventories,
                    inventory_records,
                )
            )
        )
        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(
            [
                inventory.model_dump(mode="json")
                for inventory in inventory_records
            ],
            inventories_before,
        )
        self.assertEqual(reservation.model_dump(mode="json"), reservation_before)

        result.collected_store_order.assigned_items[0].item.quantity = 99
        result.updated_inventories[0].quantity = 99
        result.reservation.reservation_lines[0].quantity = 99
        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(
            [
                inventory.model_dump(mode="json")
                for inventory in inventory_records
            ],
            inventories_before,
        )
        self.assertEqual(reservation.model_dump(mode="json"), reservation_before)

    def test_multiple_lines_on_one_record_are_summed_and_exact_stock_goes_unavailable(
        self,
    ) -> None:
        store_order = make_acceptance_order(
            [
                (1, "milk", 1, "litre"),
                (4, "milk", 2, "litre"),
            ],
            status="ready_for_pickup",
        )
        inventory = make_acceptance_inventory(store_order, quantity=3)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [
                (inventory.inventory_id, 1, 1),
                (inventory.inventory_id, 4, 2),
            ],
        )

        result = collect_store_order(store_order, [inventory], [reservation])

        self.assertEqual(result.updated_inventories[0].quantity, 0)
        self.assertEqual(
            result.updated_inventories[0].availability_status,
            "unavailable",
        )

    def test_insufficient_combined_quantity_fails_without_mutating_inputs(
        self,
    ) -> None:
        store_order = make_acceptance_order(
            [
                (1, "milk", 3, "litre"),
                (4, "milk", 3, "litre"),
            ],
            status="ready_for_pickup",
        )
        inventory = make_acceptance_inventory(store_order, quantity=5)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [
                (inventory.inventory_id, 1, 3),
                (inventory.inventory_id, 4, 3),
            ],
        )
        order_before = store_order.model_dump(mode="json")
        inventory_before = inventory.model_dump(mode="json")
        reservation_before = reservation.model_dump(mode="json")

        with self.assertRaisesRegex(ValueError, "exceeds on-hand quantity"):
            collect_store_order(store_order, [inventory], [reservation])

        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(inventory.model_dump(mode="json"), inventory_before)
        self.assertEqual(reservation.model_dump(mode="json"), reservation_before)

    def test_collection_uses_only_the_referenced_duplicate_product_record(
        self,
    ) -> None:
        store_order = make_acceptance_order(
            [(1, "milk", 4, "litre")],
            status="ready_for_pickup",
        )
        first_record = make_acceptance_inventory(
            store_order,
            quantity=2,
            inventory_id=UUID(int=1),
        )
        referenced_record = make_acceptance_inventory(
            store_order,
            quantity=6,
            inventory_id=UUID(int=2),
        )
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(referenced_record.inventory_id, 1, 4)],
        )

        result = collect_store_order(
            store_order,
            [first_record, referenced_record],
            [reservation],
        )

        self.assertEqual(
            [record.quantity for record in result.updated_inventories],
            [2, 2],
        )
        self.assertEqual(
            [record.availability_status for record in result.updated_inventories],
            ["available", "available"],
        )

    def test_other_active_reservations_remain_covered_and_unchanged(self) -> None:
        store_order = make_acceptance_order(
            [(1, "milk", 3, "litre")],
            status="ready_for_pickup",
        )
        inventory = make_acceptance_inventory(store_order, quantity=10)
        target_reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 3)],
        )
        other_order = make_acceptance_order()
        other_reservation = self.make_reservation(
            other_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 4)],
        )
        ledger_before = [
            target_reservation.model_dump(mode="json"),
            other_reservation.model_dump(mode="json"),
        ]

        result = collect_store_order(
            store_order,
            [inventory],
            [target_reservation, other_reservation],
        )

        self.assertEqual(result.updated_inventories[0].quantity, 7)
        self.assertEqual(result.reservation.status, "consumed")
        self.assertEqual(other_reservation.status, "active")
        self.assertEqual(
            [
                target_reservation.model_dump(mode="json"),
                other_reservation.model_dump(mode="json"),
            ],
            ledger_before,
        )

    def test_collection_rejects_stock_promised_beyond_physical_quantity(self) -> None:
        store_order = make_acceptance_order(
            [(1, "milk", 3, "litre")],
            status="ready_for_pickup",
        )
        inventory = make_acceptance_inventory(store_order, quantity=5)
        target_reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 3)],
        )
        other_order = make_acceptance_order()
        other_reservation = self.make_reservation(
            other_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 3)],
        )
        inventory_before = inventory.model_dump(mode="json")
        target_before = target_reservation.model_dump(mode="json")
        other_before = other_reservation.model_dump(mode="json")

        with self.assertRaisesRegex(ValueError, "exceeds on-hand quantity"):
            collect_store_order(
                store_order,
                [inventory],
                [target_reservation, other_reservation],
            )

        self.assertEqual(inventory.model_dump(mode="json"), inventory_before)
        self.assertEqual(target_reservation.model_dump(mode="json"), target_before)
        self.assertEqual(other_reservation.model_dump(mode="json"), other_before)

    def test_ready_order_requires_an_active_matching_reservation(self) -> None:
        for reservation_status in (None, "released", "consumed"):
            with self.subTest(reservation_status=reservation_status):
                store_order = make_acceptance_order(status="ready_for_pickup")
                inventory = make_acceptance_inventory(store_order)
                reservations = (
                    []
                    if reservation_status is None
                    else [
                        self.make_reservation(
                            store_order.store_order_id,
                            reservation_status,
                            [(inventory.inventory_id, 1, 1)],
                        )
                    ]
                )

                with self.assertRaises(ValueError):
                    collect_store_order(store_order, [inventory], reservations)

    def test_collected_order_with_consumed_reservation_is_an_idempotent_no_op(
        self,
    ) -> None:
        store_order = make_acceptance_order(status="collected")
        inventory = make_acceptance_inventory(store_order, quantity=3)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "consumed",
            [(inventory.inventory_id, 1, 2)],
        )
        order_before = store_order.model_dump(mode="json")
        inventory_before = inventory.model_dump(mode="json")
        reservation_before = reservation.model_dump(mode="json")

        result = collect_store_order(store_order, [inventory], [reservation])

        self.assertEqual(result.collected_store_order.status, "collected")
        self.assertEqual(result.updated_inventories[0].quantity, 3)
        self.assertEqual(result.reservation.status, "consumed")
        self.assertIsNot(result.collected_store_order, store_order)
        self.assertIsNot(result.updated_inventories[0], inventory)
        self.assertIsNot(result.reservation, reservation)
        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(inventory.model_dump(mode="json"), inventory_before)
        self.assertEqual(reservation.model_dump(mode="json"), reservation_before)

        repeated = collect_store_order(
            result.collected_store_order,
            result.updated_inventories,
            [result.reservation],
        )
        self.assertEqual(repeated.updated_inventories[0].quantity, 3)

    def test_positive_quantity_preserves_existing_unavailable_status(self) -> None:
        store_order = make_acceptance_order(
            [(1, "milk", 4, "litre")],
            status="ready_for_pickup",
        )
        inventory = make_acceptance_inventory(store_order, quantity=6).model_copy(
            update={"availability_status": "unavailable"}
        )
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 4)],
        )

        result = collect_store_order(store_order, [inventory], [reservation])

        self.assertEqual(result.updated_inventories[0].quantity, 2)
        self.assertEqual(
            result.updated_inventories[0].availability_status,
            "unavailable",
        )

    def test_collected_order_requires_consumed_reservation(self) -> None:
        for reservation_status in (None, "active", "released"):
            with self.subTest(reservation_status=reservation_status):
                store_order = make_acceptance_order(status="collected")
                inventory = make_acceptance_inventory(store_order)
                reservations = (
                    []
                    if reservation_status is None
                    else [
                        self.make_reservation(
                            store_order.store_order_id,
                            reservation_status,
                            [(inventory.inventory_id, 1, 1)],
                        )
                    ]
                )

                with self.assertRaises(ValueError):
                    collect_store_order(store_order, [inventory], reservations)

    def test_other_store_order_statuses_cannot_be_collected(self) -> None:
        for status in (
            "pending_acceptance",
            "accepted",
            "rejected",
            "preparing",
            "cancelled",
        ):
            with self.subTest(status=status):
                store_order = make_acceptance_order(status=status)
                inventory = make_acceptance_inventory(store_order)
                reservation = self.make_reservation(
                    store_order.store_order_id,
                    "active",
                    [(inventory.inventory_id, 1, 1)],
                )

                with self.assertRaisesRegex(ValueError, "Only ready_for_pickup"):
                    collect_store_order(store_order, [inventory], [reservation])

    def test_duplicate_inventory_ids_are_rejected(self) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")
        inventory = make_acceptance_inventory(store_order)
        duplicate = inventory.model_copy(deep=True)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 1)],
        )

        with self.assertRaisesRegex(ValueError, "Duplicate inventory ID"):
            collect_store_order(store_order, [inventory, duplicate], [reservation])

    def test_orphan_inventory_references_anywhere_in_ledger_are_rejected(
        self,
    ) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")
        inventory = make_acceptance_inventory(store_order)
        target_reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(inventory.inventory_id, 1, 1)],
        )
        unrelated_reservation = self.make_reservation(
            uuid4(),
            "released",
            [(uuid4(), 1, 1)],
        )

        with self.assertRaisesRegex(ValueError, "unknown inventory ID"):
            collect_store_order(
                store_order,
                [inventory],
                [target_reservation, unrelated_reservation],
            )

    def test_reservation_cannot_reference_inventory_from_another_store(self) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")
        other_store_order = make_acceptance_order()
        wrong_store_inventory = make_acceptance_inventory(other_store_order)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [(wrong_store_inventory.inventory_id, 1, 1)],
        )

        with self.assertRaisesRegex(ValueError, "belong to the StoreOrder"):
            collect_store_order(
                store_order,
                [wrong_store_inventory],
                [reservation],
            )

    def test_invalid_inventory_types_and_quantities_are_rejected(self) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")

        with self.assertRaises(TypeError):
            collect_store_order(
                store_order,
                [object()],  # type: ignore[list-item]
                [],
            )
        with self.assertRaises(TypeError):
            collect_store_order(
                store_order,
                {},  # type: ignore[arg-type]
                [],
            )

        for quantity in (float("nan"), float("inf"), -1):
            with self.subTest(quantity=quantity):
                malformed_inventory = Inventory.model_construct(
                    inventory_id=uuid4(),
                    store_id=store_order.store_id,
                    product="milk",
                    quantity=quantity,
                    unit="litre",
                    availability_status="available",
                )
                with self.assertRaisesRegex(ValueError, "finite and non-negative"):
                    collect_store_order(
                        store_order,
                        [malformed_inventory],
                        [],
                    )

        malformed_id_inventory = Inventory.model_construct(
            inventory_id="not-a-uuid",
            store_id=store_order.store_id,
            product="milk",
            quantity=1,
            unit="litre",
            availability_status="available",
        )
        with self.assertRaisesRegex(ValueError, "valid inventory ID"):
            collect_store_order(store_order, [malformed_id_inventory], [])

    def test_invalid_store_order_type_is_rejected(self) -> None:
        with self.assertRaises(TypeError):
            collect_store_order(
                object(),  # type: ignore[arg-type]
                [],
                [],
            )

    def test_invalid_ledger_is_rejected(self) -> None:
        store_order = make_acceptance_order(status="ready_for_pickup")
        with self.assertRaises(TypeError):
            collect_store_order(store_order, [], [object()])  # type: ignore[list-item]

        malformed_reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[],
            status="unknown",
        )

        with self.assertRaisesRegex(ValueError, "Unknown reservation status"):
            collect_store_order(store_order, [], [malformed_reservation])

    def test_fractional_reservation_lines_deduct_without_rounding_error(
        self,
    ) -> None:
        store_order = make_acceptance_order(
            [
                (1, "milk", 0.1, "litre"),
                (2, "milk", 0.2, "litre"),
            ],
            status="ready_for_pickup",
        )
        inventory = make_acceptance_inventory(store_order, quantity=0.3)
        reservation = self.make_reservation(
            store_order.store_order_id,
            "active",
            [
                (inventory.inventory_id, 1, 0.1),
                (inventory.inventory_id, 2, 0.2),
            ],
        )

        result = collect_store_order(store_order, [inventory], [reservation])

        self.assertEqual(result.updated_inventories[0].quantity, 0)
        self.assertEqual(
            result.updated_inventories[0].availability_status,
            "unavailable",
        )


class ConfirmStoreOrderCollectionTests(unittest.TestCase):
    def make_customer_order_and_state(
        self,
        statuses: tuple[StoreOrderStatus, StoreOrderStatus] = (
            "ready_for_pickup",
            "ready_for_pickup",
        ),
    ) -> tuple[
        CustomerOrder,
        list[Inventory],
        list[StoreOrderReservation],
    ]:
        customer_order_id = uuid4()
        milk = make_item("milk", 2, "litre")
        bread = make_item("bread", 3, "packet")
        milk_inventory = Inventory(
            store_id=uuid4(),
            product="milk",
            quantity=5,
            unit="litre",
            availability_status="available",
        )
        bread_inventory = Inventory(
            store_id=uuid4(),
            product="bread",
            quantity=7,
            unit="packet",
            availability_status="available",
        )
        milk_store_order = StoreOrder(
            customer_order_id=customer_order_id,
            store_id=milk_inventory.store_id,
            store_name="Milk Test Store",
            store_address="1 Milk Road",
            assigned_items=[
                OrderLineReference(line_number=1, item=milk),
            ],
            status=statuses[0],
        )
        bread_store_order = StoreOrder(
            customer_order_id=customer_order_id,
            store_id=bread_inventory.store_id,
            store_name="Bread Test Store",
            store_address="2 Bread Road",
            assigned_items=[
                OrderLineReference(line_number=2, item=bread),
            ],
            status=statuses[1],
        )
        customer_order = CustomerOrder(
            order_id=customer_order_id,
            customer_location=CustomerLocation(latitude=0, longitude=0),
            requested_items=[milk, bread],
            store_orders=[milk_store_order, bread_store_order],
        )
        reservations = [
            StoreOrderReservation(
                store_order_id=milk_store_order.store_order_id,
                reservation_lines=[
                    InventoryReservationLine(
                        inventory_id=milk_inventory.inventory_id,
                        line_number=1,
                        quantity=2,
                    )
                ],
                status="active",
            ),
            StoreOrderReservation(
                store_order_id=bread_store_order.store_order_id,
                reservation_lines=[
                    InventoryReservationLine(
                        inventory_id=bread_inventory.inventory_id,
                        line_number=2,
                        quantity=3,
                    )
                ],
                status="active",
            ),
        ]
        return customer_order, [milk_inventory, bread_inventory], reservations

    def assert_inputs_unchanged(
        self,
        customer_order: CustomerOrder,
        inventory_records: list[Inventory],
        reservations: list[StoreOrderReservation],
        order_before: dict[str, object],
        inventories_before: list[dict[str, object]],
        reservations_before: list[dict[str, object]],
    ) -> None:
        self.assertEqual(customer_order.model_dump(mode="json"), order_before)
        self.assertEqual(
            [
                inventory.model_dump(mode="json")
                for inventory in inventory_records
            ],
            inventories_before,
        )
        self.assertEqual(
            [
                reservation.model_dump(mode="json")
                for reservation in reservations
            ],
            reservations_before,
        )

    def test_collection_updates_only_target_and_returns_complete_copies(self) -> None:
        customer_order, inventories, reservations = (
            self.make_customer_order_and_state(
                ("ready_for_pickup", "preparing")
            )
        )
        order_before = customer_order.model_dump(mode="json")
        inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in inventories
        ]
        reservations_before = [
            reservation.model_dump(mode="json")
            for reservation in reservations
        ]
        target_store_order_id = customer_order.store_orders[0].store_order_id
        sibling_before = customer_order.store_orders[1].model_dump(mode="json")

        result = confirm_store_order_collection(
            customer_order,
            target_store_order_id,
            inventories,
            reservations,
        )

        self.assertIsInstance(result, CustomerOrderCollectionResult)
        self.assertEqual(result.customer_order_status, "partially_collected")
        self.assertEqual(
            [
                store_order.status
                for store_order in result.updated_customer_order.store_orders
            ],
            ["collected", "preparing"],
        )
        self.assertEqual(
            result.updated_customer_order.store_orders[1].model_dump(mode="json"),
            sibling_before,
        )
        self.assertEqual(
            [inventory.quantity for inventory in result.updated_inventories],
            [3, 7],
        )
        self.assertEqual(
            [reservation.status for reservation in result.updated_reservations],
            ["consumed", "active"],
        )
        self.assertEqual(
            [
                reservation.store_order_id
                for reservation in result.updated_reservations
            ],
            [reservation.store_order_id for reservation in reservations],
        )
        self.assertEqual(
            [inventory.model_dump(mode="json") for inventory in inventories],
            inventories_before,
        )
        self.assert_inputs_unchanged(
            customer_order,
            inventories,
            reservations,
            order_before,
            inventories_before,
            reservations_before,
        )

        self.assertIsNot(result.updated_customer_order, customer_order)
        self.assertIsNot(
            result.updated_customer_order.store_orders[1],
            customer_order.store_orders[1],
        )
        self.assertTrue(
            all(
                updated is not original
                for updated, original in zip(result.updated_inventories, inventories)
            )
        )
        self.assertTrue(
            all(
                updated is not original
                for updated, original in zip(
                    result.updated_reservations,
                    reservations,
                )
            )
        )

        result.updated_customer_order.store_orders[1].assigned_items[0].item.quantity = 99
        result.updated_inventories[0].quantity = 99
        result.updated_reservations[1].reservation_lines[0].quantity = 99
        self.assert_inputs_unchanged(
            customer_order,
            inventories,
            reservations,
            order_before,
            inventories_before,
            reservations_before,
        )

    def test_final_store_collection_derives_completed(self) -> None:
        customer_order, inventories, reservations = (
            self.make_customer_order_and_state()
        )
        first_result = confirm_store_order_collection(
            customer_order,
            customer_order.store_orders[0].store_order_id,
            inventories,
            reservations,
        )

        result = confirm_store_order_collection(
            first_result.updated_customer_order,
            first_result.updated_customer_order.store_orders[1].store_order_id,
            first_result.updated_inventories,
            first_result.updated_reservations,
        )

        self.assertEqual(result.customer_order_status, "completed")
        self.assertEqual(
            [
                store_order.status
                for store_order in result.updated_customer_order.store_orders
            ],
            ["collected", "collected"],
        )
        self.assertEqual(
            [inventory.quantity for inventory in result.updated_inventories],
            [3, 4],
        )
        self.assertEqual(
            [reservation.status for reservation in result.updated_reservations],
            ["consumed", "consumed"],
        )

    def test_repeated_collection_does_not_deduct_stock_again(self) -> None:
        customer_order, inventories, reservations = (
            self.make_customer_order_and_state()
        )
        first_result = confirm_store_order_collection(
            customer_order,
            customer_order.store_orders[0].store_order_id,
            inventories,
            reservations,
        )
        first_order = first_result.updated_customer_order.model_dump(mode="json")
        first_inventories = [
            inventory.model_dump(mode="json")
            for inventory in first_result.updated_inventories
        ]
        first_reservations = [
            reservation.model_dump(mode="json")
            for reservation in first_result.updated_reservations
        ]

        repeated_result = confirm_store_order_collection(
            first_result.updated_customer_order,
            customer_order.store_orders[0].store_order_id,
            first_result.updated_inventories,
            first_result.updated_reservations,
        )

        self.assertEqual(repeated_result.customer_order_status, "partially_collected")
        self.assertEqual(
            [
                inventory.model_dump(mode="json")
                for inventory in repeated_result.updated_inventories
            ],
            first_inventories,
        )
        self.assertEqual(
            [
                reservation.model_dump(mode="json")
                for reservation in repeated_result.updated_reservations
            ],
            first_reservations,
        )
        self.assertEqual(
            first_result.updated_customer_order.model_dump(mode="json"),
            first_order,
        )

    def test_rejects_invalid_customer_order_and_store_order_id(self) -> None:
        customer_order, inventories, reservations = (
            self.make_customer_order_and_state()
        )

        with self.assertRaises(TypeError):
            confirm_store_order_collection(
                object(),  # type: ignore[arg-type]
                customer_order.store_orders[0].store_order_id,
                inventories,
                reservations,
            )
        with self.assertRaisesRegex(ValueError, "valid UUID"):
            confirm_store_order_collection(
                customer_order,
                str(customer_order.store_orders[0].store_order_id),  # type: ignore[arg-type]
                inventories,
                reservations,
            )

    def test_rejects_unknown_or_foreign_store_order_id_without_mutation(
        self,
    ) -> None:
        customer_order, inventories, reservations = (
            self.make_customer_order_and_state()
        )
        foreign_customer_order, _, _ = self.make_customer_order_and_state()
        order_before = customer_order.model_dump(mode="json")
        inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in inventories
        ]
        reservations_before = [
            reservation.model_dump(mode="json")
            for reservation in reservations
        ]

        for invalid_store_order_id in (
            uuid4(),
            foreign_customer_order.store_orders[0].store_order_id,
        ):
            with self.subTest(store_order_id=invalid_store_order_id):
                with self.assertRaisesRegex(ValueError, "was not found"):
                    confirm_store_order_collection(
                        customer_order,
                        invalid_store_order_id,
                        inventories,
                        reservations,
                    )
                self.assert_inputs_unchanged(
                    customer_order,
                    inventories,
                    reservations,
                    order_before,
                    inventories_before,
                    reservations_before,
                )

    def test_revalidates_mutated_customer_order_without_mutating_other_inputs(
        self,
    ) -> None:
        customer_order, inventories, reservations = (
            self.make_customer_order_and_state()
        )
        customer_order.store_orders[1].customer_order_id = uuid4()
        order_before = customer_order.model_dump(mode="json")
        inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in inventories
        ]
        reservations_before = [
            reservation.model_dump(mode="json")
            for reservation in reservations
        ]

        with self.assertRaises(ValidationError):
            confirm_store_order_collection(
                customer_order,
                customer_order.store_orders[0].store_order_id,
                inventories,
                reservations,
            )

        self.assert_inputs_unchanged(
            customer_order,
            inventories,
            reservations,
            order_before,
            inventories_before,
            reservations_before,
        )

    def test_missing_reservation_or_invalid_lifecycle_fails_atomically(self) -> None:
        customer_order, inventories, reservations = (
            self.make_customer_order_and_state()
        )
        order_before = customer_order.model_dump(mode="json")
        inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in inventories
        ]
        reservations_before = [
            reservation.model_dump(mode="json")
            for reservation in reservations
        ]

        with self.assertRaisesRegex(ValueError, "exactly one reservation"):
            confirm_store_order_collection(
                customer_order,
                customer_order.store_orders[0].store_order_id,
                inventories,
                [],
            )
        self.assert_inputs_unchanged(
            customer_order,
            inventories,
            reservations,
            order_before,
            inventories_before,
            reservations_before,
        )

        preparing_order, preparing_inventories, preparing_reservations = (
            self.make_customer_order_and_state(
                ("preparing", "ready_for_pickup")
            )
        )
        preparing_order_before = preparing_order.model_dump(mode="json")
        preparing_inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in preparing_inventories
        ]
        preparing_reservations_before = [
            reservation.model_dump(mode="json")
            for reservation in preparing_reservations
        ]
        with self.assertRaisesRegex(ValueError, "Only ready_for_pickup"):
            confirm_store_order_collection(
                preparing_order,
                preparing_order.store_orders[0].store_order_id,
                preparing_inventories,
                preparing_reservations,
            )
        self.assert_inputs_unchanged(
            preparing_order,
            preparing_inventories,
            preparing_reservations,
            preparing_order_before,
            preparing_inventories_before,
            preparing_reservations_before,
        )
        self.assert_inputs_unchanged(
            customer_order,
            inventories,
            reservations,
            order_before,
            inventories_before,
            reservations_before,
        )


class DeriveCustomerOrderStatusTests(unittest.TestCase):
    def test_aggregation_precedence_cases(self) -> None:
        for statuses, expected_status in CUSTOMER_STATUS_CASES:
            with self.subTest(statuses=statuses):
                store_orders = [
                    make_store_order(status) for status in statuses
                ]

                actual_status = derive_customer_order_status(store_orders)

                self.assertEqual(actual_status, expected_status)

    def test_result_is_independent_of_child_order(self) -> None:
        for statuses, expected_status in CUSTOMER_STATUS_CASES:
            for reordered_statuses in set(permutations(statuses)):
                with self.subTest(statuses=reordered_statuses):
                    store_orders = [
                        make_store_order(status) for status in reordered_statuses
                    ]

                    self.assertEqual(
                        derive_customer_order_status(store_orders),
                        expected_status,
                    )

    def test_derivation_does_not_change_child_orders(self) -> None:
        store_orders = [
            make_store_order("collected"),
            make_store_order("rejected"),
            make_store_order("pending_acceptance"),
        ]
        original_values = [store_order.model_dump() for store_order in store_orders]

        result = derive_customer_order_status(store_orders)

        self.assertEqual(result, "partially_collected")
        self.assertEqual(
            [store_order.model_dump() for store_order in store_orders],
            original_values,
        )

    def test_empty_child_list_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "without store orders"):
            derive_customer_order_status([])

    def test_non_list_input_is_rejected(self) -> None:
        with self.assertRaises(TypeError):
            derive_customer_order_status(())  # type: ignore[arg-type]

    def test_non_store_order_entries_are_rejected(self) -> None:
        with self.assertRaises(TypeError):
            derive_customer_order_status([object()])  # type: ignore[arg-type]

    def test_unknown_child_status_is_rejected(self) -> None:
        invalid_store_order = make_store_order("accepted").model_copy(
            update={"status": "unknown"}
        )

        with self.assertRaisesRegex(ValueError, "unknown status"):
            derive_customer_order_status([invalid_store_order])


if __name__ == "__main__":
    unittest.main()
