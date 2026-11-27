import unittest
from uuid import uuid4

from pydantic import ValidationError

from app.schemas import (
    AllocationResult,
    CustomerLocation,
    OrderItem,
    OrderLineReference,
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


if __name__ == "__main__":
    unittest.main()