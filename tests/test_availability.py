import unittest
from dataclasses import FrozenInstanceError
from decimal import Decimal
from uuid import UUID, uuid4

from app.availability import (
    ReservationPlanningError,
    calculate_inventory_quantities,
    find_available_stores,
    plan_store_order_reservation,
)
from app.sample_data import SAMPLE_INVENTORY, SAMPLE_STORES
from app.schemas import (
    InventoryReservationLine,
    OrderItem,
    OrderLineReference,
    StoreOrder,
    StoreOrderReservation,
    StoreOrderReservationPlan,
    StoreOrderStatus,
)
from app.store_models import Inventory, Store


def make_store(name: str = "Test Store", is_active: bool = True) -> Store:
    return Store(
        name=name,
        address="1 Test Road",
        neighbourhood="Test District",
        latitude=28.6,
        longitude=77.2,
        is_active=is_active,
    )


def make_inventory(
    store: Store,
    quantity: float = 5,
    product: str = "milk",
    unit: str = "litre",
    availability_status: str = "available",
    inventory_id: UUID | None = None,
) -> Inventory:
    values: dict[str, object] = {
        "store_id": store.store_id,
        "product": product,
        "quantity": quantity,
        "unit": unit,
        "availability_status": availability_status,
    }
    if inventory_id is not None:
        values["inventory_id"] = inventory_id
    return Inventory.model_validate(values)


def make_store_order(
    store: Store,
    items: list[tuple[int, str, float, str]],
    status: StoreOrderStatus = "pending_acceptance",
) -> StoreOrder:
    return StoreOrder(
        customer_order_id=uuid4(),
        store_id=store.store_id,
        store_name=store.name,
        store_address=store.address,
        assigned_items=[
            OrderLineReference(
                line_number=line_number,
                item=OrderItem(product=product, quantity=quantity, unit=unit),
            )
            for line_number, product, quantity, unit in items
        ],
        status=status,
    )


def make_reservation_line(
    inventory_id: UUID,
    line_number: int,
    quantity: float,
) -> InventoryReservationLine:
    return InventoryReservationLine(
        inventory_id=inventory_id,
        line_number=line_number,
        quantity=quantity,
    )


def make_reservation(
    reservation_lines: list[InventoryReservationLine],
    status: str = "active",
    store_order_id: UUID | None = None,
    reservation_id: UUID | None = None,
) -> StoreOrderReservation:
    values: dict[str, object] = {
        "reservation_lines": reservation_lines,
        "status": status,
    }
    if store_order_id is not None:
        values["store_order_id"] = store_order_id
    else:
        values["store_order_id"] = uuid4()
    if reservation_id is not None:
        values["reservation_id"] = reservation_id
    return StoreOrderReservation.model_validate(values)


class CalculateInventoryQuantitiesTests(unittest.TestCase):
    def test_none_and_empty_reservations_leave_all_stock_available(self) -> None:
        inventory = make_inventory(make_store(), quantity=5)

        for reservations in (None, []):
            with self.subTest(reservations=reservations):
                summary = calculate_inventory_quantities(inventory, reservations)

                self.assertEqual(summary.on_hand_quantity, 5)
                self.assertEqual(summary.reserved_quantity, 0)
                self.assertEqual(summary.available_quantity, 5)

    def test_one_active_reservation_is_counted_by_inventory_id(self) -> None:
        inventory = make_inventory(make_store(), quantity=10)
        reservation = make_reservation(
            [make_reservation_line(inventory.inventory_id, 1, 3)]
        )

        summary = calculate_inventory_quantities(inventory, [reservation])

        self.assertEqual(summary.on_hand_quantity, 10)
        self.assertEqual(summary.reserved_quantity, 3)
        self.assertEqual(summary.available_quantity, 7)

    def test_multiple_active_reservations_are_added(self) -> None:
        inventory = make_inventory(make_store(), quantity=10)
        reservations = [
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 2)]
            ),
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 3)]
            ),
        ]

        summary = calculate_inventory_quantities(inventory, reservations)

        self.assertEqual(summary.reserved_quantity, 5)
        self.assertEqual(summary.available_quantity, 5)

    def test_released_and_consumed_reservations_do_not_count(self) -> None:
        inventory = make_inventory(make_store(), quantity=10)
        reservations = [
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 4)],
                status="released",
            ),
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 3)],
                status="consumed",
            ),
        ]

        summary = calculate_inventory_quantities(inventory, reservations)

        self.assertEqual(summary.reserved_quantity, 0)
        self.assertEqual(summary.available_quantity, 10)

    def test_reservation_for_another_inventory_id_is_ignored(self) -> None:
        inventory = make_inventory(make_store(), quantity=5)
        other_inventory_id = make_inventory(make_store()).inventory_id
        reservation = make_reservation(
            [make_reservation_line(other_inventory_id, 1, 5)]
        )

        summary = calculate_inventory_quantities(inventory, [reservation])

        self.assertEqual(summary.reserved_quantity, 0)
        self.assertEqual(summary.available_quantity, 5)

    def test_multiple_lines_may_reserve_the_same_inventory_record(self) -> None:
        inventory = make_inventory(make_store(), quantity=10)
        reservation = make_reservation(
            [
                make_reservation_line(inventory.inventory_id, 1, 2),
                make_reservation_line(inventory.inventory_id, 2, 3),
            ]
        )

        summary = calculate_inventory_quantities(inventory, [reservation])

        self.assertEqual(summary.reserved_quantity, 5)
        self.assertEqual(summary.available_quantity, 5)

    def test_duplicate_reservation_ids_are_rejected(self) -> None:
        inventory = make_inventory(make_store(), quantity=10)
        reservation_id = uuid4()
        reservations = [
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 1)],
                reservation_id=reservation_id,
            ),
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 1)],
                reservation_id=reservation_id,
            ),
        ]

        with self.assertRaisesRegex(ValueError, "Duplicate reservation ID"):
            calculate_inventory_quantities(inventory, reservations)

    def test_duplicate_store_order_ids_are_rejected(self) -> None:
        inventory = make_inventory(make_store(), quantity=10)
        store_order_id = uuid4()
        reservations = [
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 1)],
                store_order_id=store_order_id,
            ),
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 2, 1)],
                store_order_id=store_order_id,
            ),
        ]

        with self.assertRaisesRegex(ValueError, "Duplicate store order ID"):
            calculate_inventory_quantities(inventory, reservations)

    def test_exactly_all_stock_can_be_reserved(self) -> None:
        inventory = make_inventory(make_store(), quantity=5)
        reservation = make_reservation(
            [make_reservation_line(inventory.inventory_id, 1, 5)]
        )

        summary = calculate_inventory_quantities(inventory, [reservation])

        self.assertEqual(summary.reserved_quantity, 5)
        self.assertEqual(summary.available_quantity, 0)

    def test_reservations_cannot_exceed_on_hand_quantity(self) -> None:
        inventory = make_inventory(make_store(), quantity=5)
        reservations = [
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 3)]
            ),
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 3)]
            ),
        ]

        with self.assertRaisesRegex(ValueError, "exceeds on-hand quantity"):
            calculate_inventory_quantities(inventory, reservations)

    def test_invalid_argument_types_are_rejected(self) -> None:
        inventory = make_inventory(make_store())

        with self.assertRaises(TypeError):
            calculate_inventory_quantities(object())  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            calculate_inventory_quantities(inventory, ())  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            calculate_inventory_quantities(inventory, [object()])  # type: ignore[arg-type]

    def test_invalid_reservation_status_is_rejected_defensively(self) -> None:
        inventory = make_inventory(make_store())
        reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[
                make_reservation_line(inventory.inventory_id, 1, 1)
            ],
            status="unknown",
        )

        with self.assertRaisesRegex(ValueError, "Unknown reservation status"):
            calculate_inventory_quantities(inventory, [reservation])

    def test_invalid_reservation_quantities_are_rejected_defensively(self) -> None:
        inventory = make_inventory(make_store())
        for quantity in (True, 0, -1, float("nan"), float("inf"), -float("inf")):
            with self.subTest(quantity=quantity):
                invalid_line = InventoryReservationLine.model_construct(
                    inventory_id=inventory.inventory_id,
                    line_number=1,
                    quantity=quantity,
                )
                reservation = StoreOrderReservation.model_construct(
                    reservation_id=uuid4(),
                    store_order_id=uuid4(),
                    reservation_lines=[invalid_line],
                    status="active",
                )

                with self.assertRaisesRegex(ValueError, "Reservation quantity"):
                    calculate_inventory_quantities(inventory, [reservation])

    def test_malformed_reservation_lines_value_is_rejected_defensively(self) -> None:
        inventory = make_inventory(make_store())
        reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=object(),
            status="active",
        )

        with self.assertRaisesRegex(TypeError, "Reservation lines must be a list"):
            calculate_inventory_quantities(inventory, [reservation])

    def test_malformed_reservation_line_entry_is_rejected_defensively(self) -> None:
        inventory = make_inventory(make_store())
        reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[object()],
            status="active",
        )

        with self.assertRaisesRegex(TypeError, "Every reservation line"):
            calculate_inventory_quantities(inventory, [reservation])

    def test_invalid_reservation_line_inventory_id_is_rejected_defensively(
        self,
    ) -> None:
        inventory = make_inventory(make_store())
        invalid_line = InventoryReservationLine.model_construct(
            inventory_id="not-a-uuid",
            line_number=1,
            quantity=1,
        )
        reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[invalid_line],
            status="active",
        )

        with self.assertRaisesRegex(ValueError, "valid inventory ID"):
            calculate_inventory_quantities(inventory, [reservation])

    def test_invalid_reservation_line_number_is_rejected_defensively(self) -> None:
        inventory = make_inventory(make_store())
        invalid_line = InventoryReservationLine.model_construct(
            inventory_id=inventory.inventory_id,
            line_number=0,
            quantity=1,
        )
        reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[invalid_line],
            status="active",
        )

        with self.assertRaisesRegex(ValueError, "positive integer"):
            calculate_inventory_quantities(inventory, [reservation])

    def test_invalid_inventory_quantity_is_rejected_defensively(self) -> None:
        inventory = make_inventory(make_store()).model_copy(
            update={"quantity": True}
        )

        with self.assertRaisesRegex(ValueError, "on-hand quantity"):
            calculate_inventory_quantities(inventory)

    def test_inputs_are_unchanged_and_result_is_immutable(self) -> None:
        inventory = make_inventory(make_store(), quantity=10)
        reservations = [
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 2)]
            )
        ]
        inventory_before = inventory.model_dump()
        reservations_before = [reservation.model_dump() for reservation in reservations]

        summary = calculate_inventory_quantities(inventory, reservations)

        self.assertEqual(inventory.model_dump(), inventory_before)
        self.assertEqual(
            [reservation.model_dump() for reservation in reservations],
            reservations_before,
        )
        with self.assertRaises(FrozenInstanceError):
            setattr(summary, "available_quantity", 0)


class FindAvailableStoresTests(unittest.TestCase):
    def test_single_eligible_store(self) -> None:
        stores = [store for store in SAMPLE_STORES if store.name == "Fresh Mart"]

        result = find_available_stores("milk", 10, "litre", stores, SAMPLE_INVENTORY)

        self.assertEqual([store.name for store in result], ["Fresh Mart"])

    def test_multiple_eligible_stores(self) -> None:
        result = find_available_stores(
            "milk", 6, "litre", SAMPLE_STORES, SAMPLE_INVENTORY
        )

        self.assertEqual(
            [store.name for store in result],
            ["Sharma Kirana", "Fresh Mart"],
        )

    def test_none_reservations_preserve_existing_results(self) -> None:
        without_reservations = find_available_stores(
            "milk", 6, "litre", SAMPLE_STORES, SAMPLE_INVENTORY
        )
        with_none = find_available_stores(
            "milk", 6, "litre", SAMPLE_STORES, SAMPLE_INVENTORY, None
        )

        self.assertEqual(with_none, without_reservations)

    def test_empty_reservations_preserve_unreserved_availability(self) -> None:
        store = make_store()
        inventory = [make_inventory(store, quantity=5)]

        result = find_available_stores(
            "milk", 5, "litre", [store], inventory, []
        )

        self.assertEqual(result, [store])

    def test_active_reservations_reduce_eligible_quantity(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=5)
        reservations = [
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 3)]
            )
        ]

        insufficient_result = find_available_stores(
            "milk", 3, "litre", [store], [inventory], reservations
        )
        sufficient_result = find_available_stores(
            "milk", 2, "litre", [store], [inventory], reservations
        )

        self.assertEqual(insufficient_result, [])
        self.assertEqual(sufficient_result, [store])

    def test_released_and_consumed_reservations_do_not_reduce_eligibility(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=5)
        reservations = [
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 5)],
                status="released",
            ),
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 5)],
                status="consumed",
            ),
        ]

        result = find_available_stores(
            "milk", 5, "litre", [store], [inventory], reservations
        )

        self.assertEqual(result, [store])

    def test_reservations_match_exact_records_without_combining_duplicates(self) -> None:
        store = make_store()
        reserved_record = make_inventory(store, quantity=5)
        other_record = make_inventory(store, quantity=3)
        reservations = [
            make_reservation(
                [make_reservation_line(reserved_record.inventory_id, 1, 2)]
            )
        ]
        inventory = [reserved_record, other_record]

        eligible_result = find_available_stores(
            "milk", 3, "litre", [store], inventory, reservations
        )
        combined_only_result = find_available_stores(
            "milk", 4, "litre", [store], inventory, reservations
        )

        self.assertEqual(eligible_result, [store])
        self.assertEqual(combined_only_result, [])

    def test_reservations_do_not_bypass_inactive_or_unavailable_filters(self) -> None:
        inactive_store = make_store(name="Inactive", is_active=False)
        unavailable_store = make_store(name="Unavailable")
        inactive_inventory = make_inventory(inactive_store, quantity=5)
        unavailable_inventory = make_inventory(
            unavailable_store,
            quantity=5,
            availability_status="unavailable",
        )
        reservations = [
            make_reservation(
                [make_reservation_line(inactive_inventory.inventory_id, 1, 1)]
            ),
            make_reservation(
                [make_reservation_line(unavailable_inventory.inventory_id, 1, 1)]
            ),
        ]

        result = find_available_stores(
            "milk",
            1,
            "litre",
            [inactive_store, unavailable_store],
            [inactive_inventory, unavailable_inventory],
            reservations,
        )

        self.assertEqual(result, [])

    def test_invalid_reservations_are_rejected_without_matching_inventory(self) -> None:
        store = make_store()

        with self.assertRaises(TypeError):
            find_available_stores(
                "milk",
                1,
                "litre",
                [store],
                [],
                (),  # type: ignore[arg-type]
            )
        with self.assertRaises(TypeError):
            find_available_stores(
                "milk",
                1,
                "litre",
                [store],
                [],
                [object()],  # type: ignore[arg-type]
            )

    def test_invalid_reservation_status_is_rejected_without_inventory(self) -> None:
        store = make_store()
        reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[
                make_reservation_line(uuid4(), 1, 1)
            ],
            status="unknown",
        )

        with self.assertRaisesRegex(ValueError, "Unknown reservation status"):
            find_available_stores("milk", 1, "litre", [store], [], [reservation])

    def test_duplicate_reservation_ids_are_rejected_without_inventory(self) -> None:
        store = make_store()
        reservation_id = uuid4()
        reservations = [
            make_reservation(
                [make_reservation_line(uuid4(), 1, 1)],
                reservation_id=reservation_id,
            ),
            make_reservation(
                [make_reservation_line(uuid4(), 1, 1)],
                reservation_id=reservation_id,
            ),
        ]

        with self.assertRaisesRegex(ValueError, "Duplicate reservation ID"):
            find_available_stores("milk", 1, "litre", [store], [], reservations)

    def test_invalid_reservation_quantity_is_rejected_without_inventory(self) -> None:
        store = make_store()
        reservation_line = InventoryReservationLine.model_construct(
            inventory_id=uuid4(),
            line_number=1,
            quantity=0,
        )
        reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[reservation_line],
            status="active",
        )

        with self.assertRaisesRegex(
            ValueError, "Reservation quantity must be finite and greater than zero"
        ):
            find_available_stores("milk", 1, "litre", [store], [], [reservation])

    def test_reservation_aware_lookup_does_not_mutate_inputs(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=5)
        reservation = make_reservation(
            [make_reservation_line(inventory.inventory_id, 1, 2)]
        )
        inventory_before = inventory.model_dump()
        reservation_before = reservation.model_dump()

        find_available_stores(
            "milk", 2, "litre", [store], [inventory], [reservation]
        )

        self.assertEqual(inventory.model_dump(), inventory_before)
        self.assertEqual(reservation.model_dump(), reservation_before)

    def test_twelve_packets_of_bread_are_available_at_sharma_kirana(self) -> None:
        result = find_available_stores(
            "bread", 12, "packet", SAMPLE_STORES, SAMPLE_INVENTORY
        )

        self.assertEqual([store.name for store in result], ["Sharma Kirana"])

    def test_ten_kg_of_rice_is_available_at_gupta_general_store(self) -> None:
        result = find_available_stores(
            "rice", 10, "kg", SAMPLE_STORES, SAMPLE_INVENTORY
        )

        self.assertEqual([store.name for store in result], ["Gupta General Store"])

    def test_ten_dozen_eggs_are_unavailable(self) -> None:
        result = find_available_stores(
            "eggs", 10, "dozen", SAMPLE_STORES, SAMPLE_INVENTORY
        )

        self.assertEqual(result, [])

    def test_each_multi_product_item_is_checked_independently(self) -> None:
        milk_stores = find_available_stores(
            "milk", 2, "litre", SAMPLE_STORES, SAMPLE_INVENTORY
        )
        bread_stores = find_available_stores(
            "bread", 1, "packet", SAMPLE_STORES, SAMPLE_INVENTORY
        )
        rice_stores = find_available_stores(
            "rice", 10, "kg", SAMPLE_STORES, SAMPLE_INVENTORY
        )

        self.assertEqual(
            [store.name for store in milk_stores],
            ["Sharma Kirana", "Fresh Mart"],
        )
        self.assertEqual(
            [store.name for store in bread_stores],
            ["Sharma Kirana", "Gupta General Store"],
        )
        self.assertEqual(
            [store.name for store in rice_stores],
            ["Gupta General Store"],
        )

    def test_product_alias_is_supported(self) -> None:
        result = find_available_stores(
            "doodh", 2, "litre", SAMPLE_STORES, SAMPLE_INVENTORY
        )

        self.assertEqual(
            [store.name for store in result],
            ["Sharma Kirana", "Fresh Mart"],
        )

    def test_product_and_unit_input_are_case_insensitive(self) -> None:
        result = find_available_stores(
            " DOODH ", 2, " LITRE ", SAMPLE_STORES, SAMPLE_INVENTORY
        )

        self.assertEqual(
            [store.name for store in result],
            ["Sharma Kirana", "Fresh Mart"],
        )

    def test_insufficient_quantity_returns_no_store(self) -> None:
        original_quantities = [item.quantity for item in SAMPLE_INVENTORY]

        result = find_available_stores(
            "milk", 13, "litre", SAMPLE_STORES, SAMPLE_INVENTORY
        )

        self.assertEqual(result, [])
        self.assertEqual(
            [item.quantity for item in SAMPLE_INVENTORY],
            original_quantities,
        )

    def test_unavailable_inventory_is_ignored(self) -> None:
        result = find_available_stores(
            "eggs", 1, "dozen", SAMPLE_STORES, SAMPLE_INVENTORY
        )

        self.assertEqual(result, [])

    def test_inactive_store_is_ignored(self) -> None:
        inactive_store = make_store(is_active=False)
        inventory = [make_inventory(inactive_store, quantity=10)]

        result = find_available_stores(
            "milk", 1, "litre", [inactive_store], inventory
        )

        self.assertEqual(result, [])

    def test_unknown_product_raises_value_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unknown product"):
            find_available_stores("mango", 1, "kg", SAMPLE_STORES, SAMPLE_INVENTORY)

    def test_unsupported_unit_raises_value_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported unit"):
            find_available_stores("milk", 1, "kg", SAMPLE_STORES, SAMPLE_INVENTORY)

    def test_invalid_requested_quantities_raise_value_error(self) -> None:
        invalid_quantities = (
            0,
            -1,
            True,
            False,
            float("nan"),
            float("inf"),
            -float("inf"),
        )

        for quantity in invalid_quantities:
            with self.subTest(quantity=quantity):
                with self.assertRaisesRegex(ValueError, "finite number greater than zero"):
                    find_available_stores(
                        "milk", quantity, "litre", SAMPLE_STORES, SAMPLE_INVENTORY
                    )

    def test_duplicate_records_are_not_combined_or_returned_twice(self) -> None:
        store = make_store()
        inventory = [
            make_inventory(store, quantity=2),
            make_inventory(store, quantity=3),
        ]

        combined_result = find_available_stores(
            "milk", 5, "litre", [store], inventory
        )
        qualifying_result = find_available_stores(
            "milk", 2, "litre", [store], inventory
        )

        self.assertEqual(combined_result, [])
        self.assertEqual(qualifying_result, [store])

    def test_empty_stores_or_inventory_returns_no_store(self) -> None:
        self.assertEqual(
            find_available_stores("milk", 1, "litre", [], SAMPLE_INVENTORY),
            [],
        )
        self.assertEqual(
            find_available_stores("milk", 1, "litre", SAMPLE_STORES, []),
            [],
        )

    def test_inventory_quantities_are_not_modified(self) -> None:
        original_quantities = [item.quantity for item in SAMPLE_INVENTORY]

        find_available_stores("milk", 2, "litre", SAMPLE_STORES, SAMPLE_INVENTORY)

        self.assertEqual(
            [item.quantity for item in SAMPLE_INVENTORY],
            original_quantities,
        )


class PlanStoreOrderReservationTests(unittest.TestCase):
    def test_creates_a_plan_for_one_line_without_reservation_state(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=5)
        store_order = make_store_order(store, [(4, "milk", 2, "litre")])

        plan = plan_store_order_reservation(store_order, [inventory])

        self.assertIsInstance(plan, StoreOrderReservationPlan)
        self.assertEqual(plan.store_order_id, store_order.store_order_id)
        self.assertEqual(
            [
                (line.inventory_id, line.line_number, line.quantity)
                for line in plan.reservation_lines
            ],
            [(inventory.inventory_id, 4, 2)],
        )
        self.assertEqual(
            set(plan.model_dump()),
            {"store_order_id", "reservation_lines"},
        )

    def test_multiple_lines_use_one_record_without_overallocating(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=5)
        store_order = make_store_order(
            store,
            [(1, "milk", 2, "litre"), (2, "milk", 3, "litre")],
        )

        plan = plan_store_order_reservation(store_order, [inventory])

        self.assertEqual(
            [line.inventory_id for line in plan.reservation_lines],
            [inventory.inventory_id, inventory.inventory_id],
        )
        self.assertEqual(
            [line.quantity for line in plan.reservation_lines],
            [2, 3],
        )

    def test_fractional_lines_exactly_fill_one_inventory_record(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=0.3)
        store_order = make_store_order(
            store,
            [(1, "milk", 0.1, "litre"), (2, "milk", 0.2, "litre")],
        )

        plan = plan_store_order_reservation(store_order, [inventory])

        self.assertEqual(
            [line.inventory_id for line in plan.reservation_lines],
            [inventory.inventory_id, inventory.inventory_id],
        )
        self.assertEqual(
            sum(
                (Decimal(str(line.quantity)) for line in plan.reservation_lines),
                Decimal(0),
            ),
            Decimal("0.3"),
        )

    def test_fractional_active_reservation_leaves_exact_decimal_stock(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=0.3)
        reservation = make_reservation(
            [make_reservation_line(inventory.inventory_id, 1, 0.1)]
        )
        store_order = make_store_order(store, [(2, "milk", 0.2, "litre")])

        plan = plan_store_order_reservation(
            store_order,
            [inventory],
            [reservation],
        )

        self.assertEqual(plan.reservation_lines[0].quantity, 0.2)

    def test_backtracking_finds_a_complete_stock_assignment(self) -> None:
        store = make_store()
        six_unit_record = make_inventory(
            store,
            quantity=6,
            inventory_id=UUID(int=1),
        )
        four_unit_record = make_inventory(
            store,
            quantity=4,
            inventory_id=UUID(int=2),
        )
        store_order = make_store_order(
            store,
            [
                (1, "milk", 4, "litre"),
                (2, "milk", 3, "litre"),
                (3, "milk", 3, "litre"),
            ],
        )

        plan = plan_store_order_reservation(
            store_order,
            [six_unit_record, four_unit_record],
        )

        self.assertEqual(
            [
                (line.line_number, line.inventory_id)
                for line in plan.reservation_lines
            ],
            [
                (1, four_unit_record.inventory_id),
                (2, six_unit_record.inventory_id),
                (3, six_unit_record.inventory_id),
            ],
        )

    def test_reversing_inventory_order_produces_the_same_plan(self) -> None:
        store = make_store()
        first_record = make_inventory(
            store,
            quantity=3,
            inventory_id=UUID(int=1),
        )
        second_record = make_inventory(
            store,
            quantity=4,
            inventory_id=UUID(int=2),
        )
        store_order = make_store_order(
            store,
            [(1, "milk", 2, "litre"), (2, "milk", 3, "litre")],
        )

        forward_plan = plan_store_order_reservation(
            store_order,
            [first_record, second_record],
        )
        reversed_plan = plan_store_order_reservation(
            store_order,
            [second_record, first_record],
        )

        self.assertEqual(
            forward_plan.model_dump(mode="json"),
            reversed_plan.model_dump(mode="json"),
        )

    def test_duplicate_inventory_records_are_not_combined_for_one_line(self) -> None:
        store = make_store()
        inventory = [
            make_inventory(store, quantity=2, inventory_id=UUID(int=1)),
            make_inventory(store, quantity=3, inventory_id=UUID(int=2)),
        ]
        store_order = make_store_order(store, [(9, "milk", 4, "litre")])

        with self.assertRaises(ReservationPlanningError) as raised:
            plan_store_order_reservation(store_order, inventory)

        self.assertEqual(raised.exception.line_numbers, (9,))

    def test_active_reservations_reduce_stock_but_closed_ones_do_not(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=5)
        reservations = [
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 2)],
                status="active",
            ),
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 5)],
                status="released",
            ),
            make_reservation(
                [make_reservation_line(inventory.inventory_id, 1, 5)],
                status="consumed",
            ),
        ]

        fitting_order = make_store_order(store, [(1, "milk", 3, "litre")])
        plan = plan_store_order_reservation(
            fitting_order,
            [inventory],
            reservations,
        )
        self.assertEqual(plan.reservation_lines[0].quantity, 3)

        larger_order = make_store_order(store, [(1, "milk", 4, "litre")])
        with self.assertRaises(ReservationPlanningError):
            plan_store_order_reservation(
                larger_order,
                [inventory],
                reservations,
            )

    def test_only_matching_store_available_product_and_unit_are_considered(self) -> None:
        store = make_store()
        other_store = make_store(name="Other Store")
        wrong_store = make_inventory(other_store, quantity=20)
        unavailable = make_inventory(
            store,
            quantity=20,
            availability_status="unavailable",
        )
        wrong_product = make_inventory(store, quantity=20, product="bread", unit="packet")
        wrong_unit = make_inventory(store, quantity=20, unit="ml")
        matching = make_inventory(store, quantity=5)
        store_order = make_store_order(store, [(1, "milk", 5, "litre")])

        plan = plan_store_order_reservation(
            store_order,
            [wrong_store, unavailable, wrong_product, wrong_unit, matching],
        )

        self.assertEqual(
            [line.inventory_id for line in plan.reservation_lines],
            [matching.inventory_id],
        )

    def test_insufficient_stock_reports_unfulfilled_original_line_numbers(self) -> None:
        store = make_store()
        inventory = [make_inventory(store, quantity=5)]
        store_order = make_store_order(
            store,
            [
                (2, "milk", 2, "litre"),
                (7, "bread", 10, "packet"),
            ],
        )

        with self.assertRaises(ReservationPlanningError) as raised:
            plan_store_order_reservation(store_order, inventory)

        self.assertEqual(raised.exception.line_numbers, (7,))
        self.assertIn("7", str(raised.exception))

    def test_cumulative_stock_failure_reports_all_competing_line_numbers(self) -> None:
        store = make_store()
        inventory = [make_inventory(store, quantity=5)]
        store_order = make_store_order(
            store,
            [
                (2, "milk", 3, "litre"),
                (7, "milk", 3, "litre"),
            ],
        )
        plan = None

        with self.assertRaises(ReservationPlanningError) as raised:
            plan = plan_store_order_reservation(store_order, inventory)

        self.assertEqual(raised.exception.line_numbers, (2, 7))
        self.assertIsNone(plan)

    def test_rejects_non_pending_order_status(self) -> None:
        store = make_store()
        inventory = [make_inventory(store)]
        store_order = make_store_order(
            store,
            [(1, "milk", 1, "litre")],
            status="accepted",
        )

        with self.assertRaisesRegex(ValueError, "pending_acceptance"):
            plan_store_order_reservation(store_order, inventory)

    def test_rejects_any_existing_reservation_for_the_store_order(self) -> None:
        store = make_store()
        inventory = make_inventory(store)
        store_order = make_store_order(store, [(1, "milk", 1, "litre")])

        for status in ("active", "released", "consumed"):
            with self.subTest(status=status):
                reservation = make_reservation(
                    [make_reservation_line(inventory.inventory_id, 1, 1)],
                    status=status,
                    store_order_id=store_order.store_order_id,
                )

                with self.assertRaisesRegex(ValueError, "already exists"):
                    plan_store_order_reservation(
                        store_order,
                        [inventory],
                        [reservation],
                    )

    def test_rejects_invalid_inventory_input_and_duplicate_ids(self) -> None:
        store = make_store()
        inventory = make_inventory(store, inventory_id=UUID(int=1))
        store_order = make_store_order(store, [(1, "milk", 1, "litre")])

        with self.assertRaises(TypeError):
            plan_store_order_reservation(
                store_order,
                (),  # type: ignore[arg-type]
            )
        with self.assertRaises(TypeError):
            plan_store_order_reservation(
                store_order,
                [object()],  # type: ignore[list-item]
            )
        with self.assertRaisesRegex(ValueError, "Duplicate inventory ID"):
            plan_store_order_reservation(
                store_order,
                [inventory, make_inventory(store, inventory_id=inventory.inventory_id)],
            )

    def test_rejects_reservation_lines_for_unknown_inventory_ids(self) -> None:
        store = make_store()
        inventory = make_inventory(store)
        store_order = make_store_order(store, [(1, "milk", 1, "litre")])
        reservation = make_reservation(
            [make_reservation_line(uuid4(), 1, 1)]
        )

        with self.assertRaisesRegex(ValueError, "unknown inventory ID"):
            plan_store_order_reservation(
                store_order,
                [inventory],
                [reservation],
            )

    def test_rejects_malformed_ledger_and_overreservation(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=5)
        store_order = make_store_order(store, [(1, "milk", 1, "litre")])
        malformed_reservation = StoreOrderReservation.model_construct(
            reservation_id=uuid4(),
            store_order_id=uuid4(),
            reservation_lines=[
                make_reservation_line(inventory.inventory_id, 1, 1)
            ],
            status="unknown",
        )

        with self.assertRaisesRegex(ValueError, "Unknown reservation status"):
            plan_store_order_reservation(
                store_order,
                [inventory],
                [malformed_reservation],
            )

        excessive_reservation = make_reservation(
            [make_reservation_line(inventory.inventory_id, 1, 6)]
        )
        with self.assertRaisesRegex(ValueError, "exceeds on-hand quantity"):
            plan_store_order_reservation(
                store_order,
                [inventory],
                [excessive_reservation],
            )

    def test_planning_does_not_mutate_store_order_inventory_or_reservations(self) -> None:
        store = make_store()
        inventory = make_inventory(store, quantity=10)
        store_order = make_store_order(store, [(3, "milk", 2, "litre")])
        reservation = make_reservation(
            [make_reservation_line(inventory.inventory_id, 1, 2)]
        )
        order_before = store_order.model_dump(mode="json")
        inventory_before = inventory.model_dump(mode="json")
        reservation_before = reservation.model_dump(mode="json")

        plan_store_order_reservation(
            store_order,
            [inventory],
            [reservation],
        )

        self.assertEqual(store_order.model_dump(mode="json"), order_before)
        self.assertEqual(inventory.model_dump(mode="json"), inventory_before)
        self.assertEqual(reservation.model_dump(mode="json"), reservation_before)


if __name__ == "__main__":
    unittest.main()