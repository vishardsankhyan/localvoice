import unittest
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.order_store import CustomerOrderRegistry
from app.schemas import (
    CustomerLocation,
    CustomerOrder,
    OrderItem,
    OrderLineReference,
    StoreOrder,
    StoreOrderStatus,
)


def make_customer_order(
    order_id: UUID | None = None,
    status: StoreOrderStatus = "pending_acceptance",
    quantity: float = 2,
) -> CustomerOrder:
    customer_order_id = order_id if order_id is not None else uuid4()
    item = OrderItem(product="milk", quantity=quantity, unit="litre")
    store_order = StoreOrder(
        customer_order_id=customer_order_id,
        store_id=uuid4(),
        store_name="Registry Test Store",
        store_address="1 Registry Road",
        assigned_items=[
            OrderLineReference(line_number=1, item=item),
        ],
        status=status,
    )
    return CustomerOrder(
        order_id=customer_order_id,
        customer_location=CustomerLocation(latitude=0, longitude=0),
        requested_items=[item],
        store_orders=[store_order],
    )


class CustomerOrderRegistryTests(unittest.TestCase):
    def test_register_stores_an_independent_order_snapshot(self) -> None:
        registry = CustomerOrderRegistry()
        customer_order = make_customer_order()
        expected = customer_order.model_dump(mode="json")

        registry.register(customer_order)
        customer_order.store_orders[0].assigned_items[0].item.quantity = 99

        stored_order = registry.list_orders()[0]
        self.assertEqual(stored_order.model_dump(mode="json"), expected)
        self.assertIsNot(stored_order, customer_order)
        self.assertIsNot(stored_order.store_orders[0], customer_order.store_orders[0])

    def test_duplicate_registration_is_rejected_without_overwriting(self) -> None:
        registry = CustomerOrderRegistry()
        customer_order = make_customer_order()
        registry.register(customer_order)
        stored_before = registry.list_orders()[0].model_dump(mode="json")
        duplicate = make_customer_order(
            order_id=customer_order.order_id,
            status="accepted",
            quantity=5,
        )

        with self.assertRaisesRegex(ValueError, "already exists"):
            registry.register(duplicate)

        self.assertEqual(
            registry.list_orders()[0].model_dump(mode="json"),
            stored_before,
        )

    def test_replace_updates_an_existing_order_and_stores_a_copy(self) -> None:
        registry = CustomerOrderRegistry()
        customer_order = make_customer_order()
        registry.register(customer_order)
        replacement = make_customer_order(
            order_id=customer_order.order_id,
            status="ready_for_pickup",
            quantity=4,
        )
        replacement_before = replacement.model_dump(mode="json")

        registry.replace(replacement)

        stored_order = registry.list_orders()[0]
        self.assertEqual(stored_order.order_id, customer_order.order_id)
        self.assertEqual(stored_order.model_dump(mode="json"), replacement_before)
        self.assertIsNot(stored_order, replacement)

        replacement.store_orders[0].assigned_items[0].item.quantity = 99
        self.assertEqual(
            registry.list_orders()[0].model_dump(mode="json"),
            replacement_before,
        )

    def test_replace_rejects_an_unknown_order_without_changing_registry(self) -> None:
        registry = CustomerOrderRegistry()
        customer_order = make_customer_order()
        registry.register(customer_order)
        stored_before = registry.list_orders()[0].model_dump(mode="json")
        unknown_order = make_customer_order()

        with self.assertRaisesRegex(ValueError, "is not registered"):
            registry.replace(unknown_order)

        self.assertEqual(len(registry.list_orders()), 1)
        self.assertEqual(
            registry.list_orders()[0].model_dump(mode="json"),
            stored_before,
        )

    def test_register_and_replace_reject_non_customer_order_inputs(self) -> None:
        registry = CustomerOrderRegistry()

        with self.assertRaisesRegex(TypeError, "CustomerOrder instance"):
            registry.register(object())  # type: ignore[arg-type]
        with self.assertRaisesRegex(TypeError, "CustomerOrder instance"):
            registry.replace(object())  # type: ignore[arg-type]
        self.assertEqual(registry.list_orders(), [])

    def test_invalid_orders_are_rejected_without_changing_existing_order(
        self,
    ) -> None:
        registry = CustomerOrderRegistry()
        customer_order = make_customer_order()
        registry.register(customer_order)
        stored_before = registry.list_orders()[0].model_dump(mode="json")

        invalid_registration = make_customer_order()
        invalid_registration.store_orders[0].customer_order_id = uuid4()
        with self.assertRaises(ValidationError):
            registry.register(invalid_registration)

        invalid_replacement = make_customer_order(
            order_id=customer_order.order_id,
            status="ready_for_pickup",
        )
        invalid_replacement.store_orders[0].customer_order_id = uuid4()
        with self.assertRaises(ValidationError):
            registry.replace(invalid_replacement)

        self.assertEqual(len(registry.list_orders()), 1)
        self.assertEqual(
            registry.list_orders()[0].model_dump(mode="json"),
            stored_before,
        )

    def test_list_orders_returns_independent_nested_copies(self) -> None:
        registry = CustomerOrderRegistry()
        customer_order = make_customer_order()
        registry.register(customer_order)

        first_list = registry.list_orders()
        second_list = registry.list_orders()

        self.assertIsNot(first_list, second_list)
        self.assertIsNot(first_list[0], second_list[0])
        self.assertIsNot(
            first_list[0].store_orders[0],
            second_list[0].store_orders[0],
        )
        first_list[0].store_orders[0].assigned_items[0].item.quantity = 99
        first_list.append(make_customer_order())

        self.assertEqual(len(registry.list_orders()), 1)
        stored_order = registry.list_orders()[0]
        self.assertEqual(
            stored_order.store_orders[0].assigned_items[0].item.quantity,
            2,
        )
        self.assertEqual(
            second_list[0].store_orders[0].assigned_items[0].item.quantity,
            2,
        )


if __name__ == "__main__":
    unittest.main()
