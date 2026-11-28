import unittest
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.schemas import (
    AllocationResult,
    CustomerLocation,
    CustomerOrder,
    CustomerOrderTrackingResponse,
    InventoryReservationLine,
    OrderItem,
    OrderLineReference,
    StoreOrder,
    StoreOrderTrackingResponse,
    StoreOrderReservation,
    StoreAllocation,
    UnfulfilledItem,
)


def make_order_item(**overrides: object) -> OrderItem:
    values: dict[str, object] = {
        "product": "milk",
        "quantity": 2,
        "unit": "litre",
    }
    values.update(overrides)
    return OrderItem.model_validate(values)


def make_order_line(line_number: int = 1) -> OrderLineReference:
    return OrderLineReference(line_number=line_number, item=make_order_item())


def make_reservation_line(**overrides: object) -> InventoryReservationLine:
    values: dict[str, object] = {
        "inventory_id": uuid4(),
        "line_number": 1,
        "quantity": 2,
    }
    values.update(overrides)
    return InventoryReservationLine.model_validate(values)


def make_store_order(
    customer_order_id: UUID,
    store_id: UUID | None = None,
    assigned_items: list[OrderLineReference] | None = None,
    **overrides: object,
) -> StoreOrder:
    values: dict[str, object] = {
        "customer_order_id": customer_order_id,
        "store_id": store_id or uuid4(),
        "store_name": "Test Store",
        "store_address": "1 Test Road",
        "assigned_items": (
            assigned_items if assigned_items is not None else [make_order_line()]
        ),
    }
    values.update(overrides)
    return StoreOrder.model_validate(values)


def make_customer_order(
    order_id: UUID | None = None,
    **overrides: object,
) -> CustomerOrder:
    if order_id is None:
        order_id = uuid4()
    milk_item = make_order_item()
    bread_item = make_order_item(
        product="bread",
        quantity=12,
        unit="packet",
    )
    values: dict[str, object] = {
        "order_id": order_id,
        "customer_location": CustomerLocation(latitude=28.6, longitude=77.2),
        "requested_items": [milk_item, bread_item],
        "store_orders": [
            make_store_order(
                order_id,
                assigned_items=[OrderLineReference(line_number=1, item=milk_item)],
            ),
            make_store_order(
                order_id,
                assigned_items=[OrderLineReference(line_number=2, item=bread_item)],
            ),
        ],
    }
    values.update(overrides)
    return CustomerOrder.model_validate(values)


class InventoryReservationLineTests(unittest.TestCase):
    def test_valid_reservation_line(self) -> None:
        inventory_id = uuid4()

        reservation_line = InventoryReservationLine(
            inventory_id=inventory_id,
            line_number=2,
            quantity=1.5,
        )

        self.assertEqual(reservation_line.inventory_id, inventory_id)
        self.assertEqual(reservation_line.line_number, 2)
        self.assertEqual(reservation_line.quantity, 1.5)

    def test_invalid_line_numbers_are_rejected(self) -> None:
        for line_number in (0, -1, 1.0, True, "1"):
            with self.subTest(line_number=line_number):
                with self.assertRaises(ValidationError):
                    make_reservation_line(line_number=line_number)

    def test_invalid_quantities_are_rejected(self) -> None:
        for quantity in (
            0,
            -1,
            True,
            False,
            float("nan"),
            float("inf"),
            -float("inf"),
        ):
            with self.subTest(quantity=quantity):
                with self.assertRaises(ValidationError):
                    make_reservation_line(quantity=quantity)

    def test_inventory_id_is_required_and_validated(self) -> None:
        with self.assertRaises(ValidationError):
            InventoryReservationLine.model_validate(
                {"line_number": 1, "quantity": 2}
            )
        with self.assertRaises(ValidationError):
            make_reservation_line(inventory_id="not-a-uuid")


class StoreOrderReservationTests(unittest.TestCase):
    def make_reservation(self, **overrides: object) -> StoreOrderReservation:
        values: dict[str, object] = {
            "store_order_id": uuid4(),
            "reservation_lines": [make_reservation_line()],
            "status": "active",
        }
        values.update(overrides)
        return StoreOrderReservation.model_validate(values)

    def test_defaults_generate_reservation_uuid(self) -> None:
        reservation = self.make_reservation()

        self.assertIsInstance(reservation.reservation_id, UUID)
        self.assertEqual(reservation.status, "active")
        self.assertEqual(len(reservation.reservation_lines), 1)

    def test_supplied_reservation_uuid_is_preserved(self) -> None:
        reservation_id = uuid4()

        reservation = self.make_reservation(reservation_id=reservation_id)

        self.assertEqual(reservation.reservation_id, reservation_id)

    def test_invalid_reservation_uuid_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.make_reservation(reservation_id="not-a-uuid")

    def test_all_reservation_statuses_are_valid(self) -> None:
        for status in ("active", "released", "consumed"):
            with self.subTest(status=status):
                reservation = self.make_reservation(status=status)
                self.assertEqual(reservation.status, status)

    def test_invalid_or_missing_status_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.make_reservation(status="pending")
        with self.assertRaises(ValidationError):
            StoreOrderReservation.model_validate(
                {
                    "store_order_id": uuid4(),
                    "reservation_lines": [make_reservation_line()],
                }
            )

    def test_empty_reservation_lines_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.make_reservation(reservation_lines=[])

    def test_duplicate_order_line_numbers_are_rejected(self) -> None:
        duplicate_lines = [
            make_reservation_line(line_number=1, quantity=1),
            make_reservation_line(line_number=1, quantity=2),
        ]

        with self.assertRaisesRegex(ValidationError, "line numbers must be unique"):
            self.make_reservation(reservation_lines=duplicate_lines)

    def test_store_order_id_is_required_and_validated(self) -> None:
        with self.assertRaises(ValidationError):
            StoreOrderReservation.model_validate(
                {
                    "reservation_lines": [make_reservation_line()],
                    "status": "active",
                }
            )
        with self.assertRaises(ValidationError):
            self.make_reservation(store_order_id="not-a-uuid")


class CustomerLocationTests(unittest.TestCase):
    def test_valid_coordinates_and_boundaries(self) -> None:
        location = CustomerLocation(latitude=0, longitude=0)
        boundary_location = CustomerLocation(latitude=90, longitude=-180)

        self.assertEqual((location.latitude, location.longitude), (0, 0))
        self.assertEqual(
            (boundary_location.latitude, boundary_location.longitude),
            (90, -180),
        )

    def test_invalid_coordinates_are_rejected(self) -> None:
        invalid_coordinates = (
            (91, 0),
            (-91, 0),
            (0, 181),
            (0, -181),
            (True, 0),
            (0, False),
            (float("nan"), 0),
            (0, float("nan")),
            (float("inf"), 0),
            (0, float("inf")),
            (-float("inf"), 0),
            (0, -float("inf")),
        )

        for latitude, longitude in invalid_coordinates:
            with self.subTest(latitude=latitude, longitude=longitude):
                with self.assertRaises(ValidationError):
                    CustomerLocation(latitude=latitude, longitude=longitude)


class OrderLineReferenceTests(unittest.TestCase):
    def test_valid_order_line_reference(self) -> None:
        item = make_order_item()
        reference = OrderLineReference(line_number=1, item=item)

        self.assertEqual(reference.line_number, 1)
        self.assertIs(reference.item, item)

    def test_invalid_order_line_numbers_are_rejected(self) -> None:
        for line_number in (0, -1, 1.0, True, "1"):
            with self.subTest(line_number=line_number):
                with self.assertRaises(ValidationError):
                    OrderLineReference(line_number=line_number, item=make_order_item())

    def test_order_line_reuses_order_item_canonicalization(self) -> None:
        reference = OrderLineReference(
            line_number=2,
            item={"product": "doodh", "quantity": 2, "unit": "litre"},
        )

        self.assertEqual(reference.item.product, "milk")

    def test_order_line_reuses_order_item_validation(self) -> None:
        with self.assertRaises(ValidationError):
            OrderLineReference(
                line_number=1,
                item={"product": "mango", "quantity": 2, "unit": "kg"},
            )


class StoreAllocationTests(unittest.TestCase):
    def test_valid_store_allocation(self) -> None:
        allocation = StoreAllocation(
            store_id=uuid4(),
            store_name="Sharma Kirana",
            assigned_items=[make_order_line()],
        )

        self.assertEqual(allocation.store_name, "Sharma Kirana")
        self.assertEqual(allocation.assigned_items[0].line_number, 1)

    def test_empty_assigned_items_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            StoreAllocation(
                store_id=uuid4(),
                store_name="Sharma Kirana",
                assigned_items=[],
            )

    def test_blank_store_name_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            StoreAllocation(
                store_id=uuid4(),
                store_name=" \t ",
                assigned_items=[make_order_line()],
            )


class UnfulfilledItemTests(unittest.TestCase):
    def test_valid_unfulfilled_item(self) -> None:
        unfulfilled = UnfulfilledItem(
            order_line=make_order_line(),
            reason="No store has enough available stock.",
        )

        self.assertEqual(unfulfilled.order_line.line_number, 1)
        self.assertEqual(unfulfilled.reason, "No store has enough available stock.")

    def test_blank_reason_is_rejected(self) -> None:
        for reason in ("", " \t "):
            with self.subTest(reason=repr(reason)):
                with self.assertRaises(ValidationError):
                    UnfulfilledItem(order_line=make_order_line(), reason=reason)


class AllocationResultTests(unittest.TestCase):
    def test_valid_allocation_result(self) -> None:
        result = AllocationResult(
            store_allocations=[
                StoreAllocation(
                    store_id=uuid4(),
                    store_name="Sharma Kirana",
                    assigned_items=[make_order_line()],
                )
            ],
            unfulfilled_items=[
                UnfulfilledItem(
                    order_line=make_order_line(2),
                    reason="No store has enough available stock.",
                )
            ],
        )

        self.assertEqual(result.status, "provisional")
        self.assertFalse(result.inventory_reserved)
        self.assertEqual(len(result.store_allocations), 1)
        self.assertEqual(len(result.unfulfilled_items), 1)

    def test_allocation_result_defaults(self) -> None:
        result = AllocationResult()

        self.assertEqual(result.store_allocations, [])
        self.assertEqual(result.unfulfilled_items, [])
        self.assertEqual(result.status, "provisional")
        self.assertFalse(result.inventory_reserved)

    def test_inventory_reserved_true_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            AllocationResult(inventory_reserved=True)


class StoreOrderTests(unittest.TestCase):
    def test_defaults_generate_id_status_and_utc_timestamp(self) -> None:
        customer_order_id = uuid4()

        store_order = make_store_order(customer_order_id)

        self.assertNotEqual(store_order.store_order_id, customer_order_id)
        self.assertEqual(store_order.status, "pending_acceptance")
        self.assertEqual(store_order.created_at.utcoffset(), timedelta(0))

    def test_valid_status_and_store_details(self) -> None:
        store_order = make_store_order(
            uuid4(),
            status="ready_for_pickup",
            store_name="Sharma Kirana",
            store_address="12 Market Road",
        )

        self.assertEqual(store_order.status, "ready_for_pickup")
        self.assertEqual(store_order.store_name, "Sharma Kirana")
        self.assertEqual(store_order.store_address, "12 Market Road")

    def test_invalid_status_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            make_store_order(uuid4(), status="completed")

    def test_empty_assigned_items_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            make_store_order(uuid4(), assigned_items=[])

    def test_blank_store_name_or_address_is_rejected(self) -> None:
        for field in ("store_name", "store_address"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    make_store_order(uuid4(), **{field: " \t "})

    def test_naive_timestamp_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            make_store_order(uuid4(), created_at=datetime(2026, 1, 1))

    def test_aware_timestamp_is_normalized_to_utc(self) -> None:
        timestamp = datetime(
            2026,
            1,
            1,
            tzinfo=timezone(timedelta(hours=5, minutes=30)),
        )

        store_order = make_store_order(uuid4(), created_at=timestamp)

        self.assertEqual(store_order.created_at.utcoffset(), timedelta(0))


class CustomerOrderTrackingResponseTests(unittest.TestCase):
    def test_valid_tracking_response_and_nested_item_serialization(self) -> None:
        customer_order = make_customer_order()
        store_order = customer_order.store_orders[0]

        response = CustomerOrderTrackingResponse(
            order_id=customer_order.order_id,
            customer_order_status="preparing",
            store_orders=[
                StoreOrderTrackingResponse(
                    store_order_id=store_order.store_order_id,
                    store_name=store_order.store_name,
                    store_address=store_order.store_address,
                    status=store_order.status,
                    assigned_items=store_order.assigned_items,
                )
            ],
        )

        self.assertEqual(response.order_id, customer_order.order_id)
        self.assertIsInstance(response.order_id, UUID)
        self.assertEqual(response.customer_order_status, "preparing")
        self.assertIsInstance(response.store_orders[0].store_order_id, UUID)
        self.assertEqual(response.store_orders[0].status, "pending_acceptance")
        self.assertEqual(
            response.model_dump(mode="json")["store_orders"][0]["assigned_items"],
            [
                {
                    "line_number": 1,
                    "item": {
                        "product": "milk",
                        "quantity": 2.0,
                        "unit": "litre",
                    },
                }
            ],
        )

    def test_missing_required_fields_are_rejected(self) -> None:
        store_order_values = {
            "store_order_id": uuid4(),
            "store_name": "Test Store",
            "store_address": "1 Test Road",
            "status": "accepted",
            "assigned_items": [make_order_line()],
        }
        for field in store_order_values:
            with self.subTest(model="store order", field=field):
                values = store_order_values.copy()
                del values[field]
                with self.assertRaises(ValidationError):
                    StoreOrderTrackingResponse.model_validate(values)

        customer_order_values = {
            "order_id": uuid4(),
            "customer_order_status": "confirmed",
            "store_orders": [
                StoreOrderTrackingResponse.model_validate(store_order_values)
            ],
        }
        for field in customer_order_values:
            with self.subTest(model="customer order", field=field):
                values = customer_order_values.copy()
                del values[field]
                with self.assertRaises(ValidationError):
                    CustomerOrderTrackingResponse.model_validate(values)

    def test_invalid_store_or_customer_order_status_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            StoreOrderTrackingResponse(
                store_order_id=uuid4(),
                store_name="Test Store",
                store_address="1 Test Road",
                status="in_transit",
                assigned_items=[make_order_line()],
            )

        store_order = StoreOrderTrackingResponse.model_validate(
            {
                "store_order_id": uuid4(),
                "store_name": "Test Store",
                "store_address": "1 Test Road",
                "status": "accepted",
                "assigned_items": [make_order_line()],
            }
        )
        with self.assertRaises(ValidationError):
            CustomerOrderTrackingResponse(
                order_id=uuid4(),
                customer_order_status="in_transit",
                store_orders=[store_order],
            )

    def test_response_models_expose_only_tracking_fields(self) -> None:
        customer_order = make_customer_order()
        store_order = customer_order.store_orders[0]
        response = CustomerOrderTrackingResponse(
            order_id=customer_order.order_id,
            customer_order_status="pending_acceptance",
            store_orders=[
                StoreOrderTrackingResponse(
                    store_order_id=store_order.store_order_id,
                    store_name=store_order.store_name,
                    store_address=store_order.store_address,
                    status=store_order.status,
                    assigned_items=store_order.assigned_items,
                )
            ],
        )

        self.assertEqual(
            set(CustomerOrderTrackingResponse.model_fields),
            {"order_id", "customer_order_status", "store_orders"},
        )
        self.assertEqual(
            set(StoreOrderTrackingResponse.model_fields),
            {
                "store_order_id",
                "store_name",
                "store_address",
                "status",
                "assigned_items",
            },
        )
        serialized = response.model_dump()
        self.assertEqual(
            set(serialized),
            {"order_id", "customer_order_status", "store_orders"},
        )
        self.assertEqual(
            set(serialized["store_orders"][0]),
            {
                "store_order_id",
                "store_name",
                "store_address",
                "status",
                "assigned_items",
            },
        )


class CustomerOrderTests(unittest.TestCase):
    def test_valid_customer_order_defaults_and_line_assignments(self) -> None:
        order = make_customer_order()

        self.assertEqual(len(order.requested_items), 2)
        self.assertEqual(len(order.store_orders), 2)
        self.assertEqual(order.unfulfilled_items, [])
        self.assertEqual(order.created_at.utcoffset(), timedelta(0))
        self.assertTrue(
            all(
                store_order.customer_order_id == order.order_id
                for store_order in order.store_orders
            )
        )

    def test_partial_order_covers_assigned_and_unfulfilled_lines(self) -> None:
        order_id = uuid4()
        milk = make_order_item()
        bread = make_order_item(product="bread", quantity=2, unit="packet")

        order = make_customer_order(
            order_id=order_id,
            requested_items=[milk, bread],
            store_orders=[
                make_store_order(
                    order_id,
                    assigned_items=[OrderLineReference(line_number=1, item=milk)],
                )
            ],
            unfulfilled_items=[
                UnfulfilledItem(
                    order_line=OrderLineReference(line_number=2, item=bread),
                    reason="No store has enough bread.",
                )
            ],
        )

        self.assertEqual(order.store_orders[0].assigned_items[0].line_number, 1)
        self.assertEqual(order.unfulfilled_items[0].order_line.line_number, 2)

    def test_empty_requested_items_or_store_orders_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            make_customer_order(requested_items=[])
        with self.assertRaises(ValidationError):
            make_customer_order(store_orders=[])

    def test_naive_timestamp_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            make_customer_order(created_at=datetime(2026, 1, 1))

    def test_child_must_reference_parent_order_id(self) -> None:
        order_id = uuid4()
        child = make_store_order(uuid4())

        with self.assertRaisesRegex(ValidationError, "must reference this customer order"):
            make_customer_order(order_id=order_id, store_orders=[child])

    def test_store_ids_must_be_unique(self) -> None:
        order_id = uuid4()
        milk = make_order_item()
        bread = make_order_item(product="bread", quantity=2, unit="packet")
        store_id = uuid4()
        children = [
            make_store_order(
                order_id,
                store_id=store_id,
                assigned_items=[OrderLineReference(line_number=1, item=milk)],
            ),
            make_store_order(
                order_id,
                store_id=store_id,
                assigned_items=[OrderLineReference(line_number=2, item=bread)],
            ),
        ]

        with self.assertRaisesRegex(ValidationError, "multiple orders for one store"):
            make_customer_order(order_id=order_id, store_orders=children)

    def test_child_order_ids_must_be_unique(self) -> None:
        order_id = uuid4()
        child_order_id = uuid4()
        milk = make_order_item()
        bread = make_order_item(product="bread", quantity=2, unit="packet")
        children = [
            make_store_order(
                order_id,
                assigned_items=[OrderLineReference(line_number=1, item=milk)],
                store_order_id=child_order_id,
            ),
            make_store_order(
                order_id,
                assigned_items=[OrderLineReference(line_number=2, item=bread)],
                store_order_id=child_order_id,
            ),
        ]

        with self.assertRaisesRegex(ValidationError, "Store order IDs must be unique"):
            make_customer_order(order_id=order_id, store_orders=children)

    def test_assigned_line_must_be_in_range_and_match_original_item(self) -> None:
        order_id = uuid4()
        milk = make_order_item()
        bread = make_order_item(product="bread", quantity=2, unit="packet")

        invalid_references = (
            OrderLineReference(line_number=3, item=milk),
            OrderLineReference(line_number=1, item=bread),
        )
        for reference in invalid_references:
            with self.subTest(reference=reference):
                child = make_store_order(
                    order_id,
                    assigned_items=[reference],
                )
                with self.assertRaises(ValidationError):
                    make_customer_order(
                        order_id=order_id,
                        requested_items=[milk, bread],
                        store_orders=[child],
                    )

    def test_assigned_line_cannot_be_duplicated_across_children(self) -> None:
        order_id = uuid4()
        milk = make_order_item()
        children = [
            make_store_order(
                order_id,
                assigned_items=[OrderLineReference(line_number=1, item=milk)],
            ),
            make_store_order(
                order_id,
                assigned_items=[OrderLineReference(line_number=1, item=milk)],
            ),
        ]

        with self.assertRaisesRegex(ValidationError, "assigned more than once"):
            make_customer_order(order_id=order_id, store_orders=children)

    def test_assigned_and_unfulfilled_lines_cannot_overlap(self) -> None:
        order_id = uuid4()
        milk = make_order_item()
        bread = make_order_item(product="bread", quantity=2, unit="packet")

        with self.assertRaisesRegex(ValidationError, "both assigned and unfulfilled"):
            make_customer_order(
                order_id=order_id,
                requested_items=[milk, bread],
                store_orders=[
                    make_store_order(
                        order_id,
                        assigned_items=[OrderLineReference(line_number=1, item=milk)],
                    )
                ],
                unfulfilled_items=[
                    UnfulfilledItem(
                        order_line=OrderLineReference(line_number=1, item=milk),
                        reason="Not available.",
                    )
                ],
            )

    def test_every_requested_line_must_be_covered(self) -> None:
        order_id = uuid4()
        milk = make_order_item()
        bread = make_order_item(product="bread", quantity=2, unit="packet")

        with self.assertRaisesRegex(ValidationError, "missing lines"):
            make_customer_order(
                order_id=order_id,
                requested_items=[milk, bread],
                store_orders=[
                    make_store_order(
                        order_id,
                        assigned_items=[OrderLineReference(line_number=1, item=milk)],
                    )
                ],
            )

    def test_unfulfilled_lines_must_be_valid_unique_original_lines(self) -> None:
        order_id = uuid4()
        milk = make_order_item()
        bread = make_order_item(product="bread", quantity=2, unit="packet")
        assigned = make_store_order(
            order_id,
            assigned_items=[OrderLineReference(line_number=1, item=milk)],
        )
        invalid_unfulfilled_sets = (
            [
                UnfulfilledItem(
                    order_line=OrderLineReference(line_number=3, item=milk),
                    reason="Unavailable.",
                )
            ],
            [
                UnfulfilledItem(
                    order_line=OrderLineReference(line_number=2, item=milk),
                    reason="Unavailable.",
                )
            ],
            [
                UnfulfilledItem(
                    order_line=OrderLineReference(line_number=2, item=bread),
                    reason="Unavailable.",
                ),
                UnfulfilledItem(
                    order_line=OrderLineReference(line_number=2, item=bread),
                    reason="Still unavailable.",
                ),
            ],
        )
        for unfulfilled_items in invalid_unfulfilled_sets:
            with self.subTest(unfulfilled_items=unfulfilled_items):
                with self.assertRaises(ValidationError):
                    make_customer_order(
                        order_id=order_id,
                        requested_items=[milk, bread],
                        store_orders=[assigned],
                        unfulfilled_items=unfulfilled_items,
                    )


if __name__ == "__main__":
    unittest.main()
