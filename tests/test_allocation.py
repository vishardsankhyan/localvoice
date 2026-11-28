import unittest
from uuid import UUID

from pydantic import ValidationError

from app.allocation import allocate_order
from app.schemas import CustomerLocation, Order, OrderItem
from app.sample_data import SAMPLE_INVENTORY, SAMPLE_STORES
from app.store_models import Inventory, Store


def make_store(
    name: str,
    latitude: float = 0,
    longitude: float = 0,
    store_id: UUID | None = None,
    is_active: bool = True,
) -> Store:
    values: dict[str, object] = {
        "name": name,
        "address": "1 Test Road",
        "neighbourhood": "Test District",
        "latitude": latitude,
        "longitude": longitude,
        "is_active": is_active,
    }
    if store_id is not None:
        values["store_id"] = store_id
    return Store.model_validate(values)


def make_inventory(
    store: Store,
    product: str = "milk",
    quantity: float = 5,
    unit: str = "litre",
    availability_status: str = "available",
) -> Inventory:
    return Inventory(
        store_id=store.store_id,
        product=product,
        quantity=quantity,
        unit=unit,
        availability_status=availability_status,
    )


def make_order(*items: OrderItem) -> Order:
    return Order(items=list(items))


def make_item(product: str, quantity: float, unit: str) -> OrderItem:
    return OrderItem(product=product, quantity=quantity, unit=unit)


class AllocateOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.customer = CustomerLocation(latitude=28.6139, longitude=77.2090)

    def test_approved_sample_allocation(self) -> None:
        order = make_order(
            make_item("milk", 2, "litre"),
            make_item("bread", 12, "packet"),
            make_item("rice", 10, "kg"),
        )

        result = allocate_order(
            order, self.customer, SAMPLE_STORES, SAMPLE_INVENTORY
        )

        allocations = {
            allocation.store_name: allocation
            for allocation in result.store_allocations
        }
        self.assertEqual(set(allocations), {"Sharma Kirana", "Gupta General Store"})
        self.assertEqual(
            [line.line_number for line in allocations["Sharma Kirana"].assigned_items],
            [1, 2],
        )
        self.assertEqual(
            [line.line_number for line in allocations["Gupta General Store"].assigned_items],
            [3],
        )
        self.assertEqual(result.unfulfilled_items, [])
        self.assertEqual(result.status, "provisional")
        self.assertFalse(result.inventory_reserved)

    def test_mixed_sample_order_preserves_every_line_once(self) -> None:
        order = make_order(
            make_item("milk", 2, "litre"),
            make_item("bread", 12, "packet"),
            make_item("rice", 10, "kg"),
            make_item("eggs", 10, "dozen"),
        )
        original_inventory_quantities = [
            item.quantity for item in SAMPLE_INVENTORY
        ]

        result = allocate_order(
            order, self.customer, SAMPLE_STORES, SAMPLE_INVENTORY
        )

        fulfilled_lines = [
            line
            for allocation in result.store_allocations
            for line in allocation.assigned_items
        ]
        unfulfilled_lines = [
            item.order_line for item in result.unfulfilled_items
        ]
        fulfilled_line_numbers = [line.line_number for line in fulfilled_lines]
        unfulfilled_line_numbers = [line.line_number for line in unfulfilled_lines]
        all_line_numbers = fulfilled_line_numbers + unfulfilled_line_numbers

        self.assertCountEqual(all_line_numbers, [1, 2, 3, 4])
        self.assertEqual(len(all_line_numbers), len(set(all_line_numbers)))
        self.assertTrue(set(fulfilled_line_numbers).isdisjoint(unfulfilled_line_numbers))

        for line in fulfilled_lines + unfulfilled_lines:
            self.assertEqual(line.item, order.items[line.line_number - 1])

        stores_by_name = {store.name: store for store in SAMPLE_STORES}
        self.assertEqual(
            {
                allocation.store_id: (
                    allocation.store_name,
                    [line.line_number for line in allocation.assigned_items],
                )
                for allocation in result.store_allocations
            },
            {
                stores_by_name["Sharma Kirana"].store_id: (
                    "Sharma Kirana",
                    [1, 2],
                ),
                stores_by_name["Gupta General Store"].store_id: (
                    "Gupta General Store",
                    [3],
                ),
            },
        )
        self.assertEqual(len(result.unfulfilled_items), 1)
        unfulfilled_item = result.unfulfilled_items[0]
        self.assertEqual(unfulfilled_item.order_line.line_number, 4)
        self.assertEqual(unfulfilled_item.order_line.item, order.items[3])
        self.assertTrue(unfulfilled_item.reason.strip())
        self.assertIn("No active store", unfulfilled_item.reason)
        self.assertIn("10 dozen of eggs", unfulfilled_item.reason)
        self.assertEqual(result.status, "provisional")
        self.assertFalse(result.inventory_reserved)
        self.assertEqual(
            [item.quantity for item in SAMPLE_INVENTORY],
            original_inventory_quantities,
        )

    def test_maximum_fulfilment_takes_priority_over_proximity(self) -> None:
        customer = CustomerLocation(latitude=0, longitude=0)
        nearby_store = make_store("Near", latitude=0.001)
        distant_store = make_store("Far", latitude=10)
        stores = [nearby_store, distant_store]
        inventory = [
            make_inventory(nearby_store, quantity=1),
            make_inventory(distant_store, quantity=2),
        ]
        order = make_order(
            make_item("milk", 1, "litre"),
            make_item("milk", 1, "litre"),
        )

        result = allocate_order(order, customer, stores, inventory)

        self.assertEqual([entry.store_name for entry in result.store_allocations], ["Far"])
        self.assertEqual(
            [line.line_number for line in result.store_allocations[0].assigned_items],
            [1, 2],
        )
        self.assertEqual(result.unfulfilled_items, [])

    def test_minimum_store_count_takes_priority_over_distance(self) -> None:
        customer = CustomerLocation(latitude=0, longitude=0)
        distant_combined_store = make_store("Distant Combined", latitude=0.1)
        nearby_milk_store = make_store("Nearby Milk", latitude=0.001)
        nearby_bread_store = make_store("Nearby Bread", latitude=0.001, longitude=0.001)
        stores = [nearby_milk_store, nearby_bread_store, distant_combined_store]
        inventory = [
            make_inventory(nearby_milk_store, quantity=1),
            make_inventory(nearby_bread_store, product="bread", quantity=1, unit="packet"),
            make_inventory(distant_combined_store, quantity=1),
            make_inventory(
                distant_combined_store,
                product="bread",
                quantity=1,
                unit="packet",
            ),
        ]
        order = make_order(
            make_item("milk", 1, "litre"),
            make_item("bread", 1, "packet"),
        )

        result = allocate_order(order, customer, stores, inventory)

        self.assertEqual(
            [entry.store_name for entry in result.store_allocations],
            ["Distant Combined"],
        )

    def test_minimum_total_distinct_store_distance(self) -> None:
        customer = CustomerLocation(latitude=0, longitude=0)
        farther_store = make_store("Alpha Far", latitude=1)
        nearer_store = make_store("Zulu Near", latitude=0.01)
        stores = [farther_store, nearer_store]
        inventory = [
            make_inventory(farther_store),
            make_inventory(nearer_store),
        ]

        result = allocate_order(
            make_order(make_item("milk", 1, "litre")),
            customer,
            stores,
            inventory,
        )

        self.assertEqual([entry.store_name for entry in result.store_allocations], ["Zulu Near"])

    def test_store_key_tie_break_uses_name_then_uuid(self) -> None:
        customer = CustomerLocation(latitude=0, longitude=0)
        alpha_higher_id = make_store(
            "Alpha Shop",
            latitude=0.01,
            store_id=UUID("00000000-0000-0000-0000-000000000002"),
        )
        alpha_lower_id = make_store(
            "Alpha Shop",
            latitude=-0.01,
            store_id=UUID("00000000-0000-0000-0000-000000000001"),
        )
        zulu_lower_id = make_store(
            "Zulu Shop",
            latitude=0.01,
            store_id=UUID("00000000-0000-0000-0000-000000000000"),
        )
        stores = [zulu_lower_id, alpha_higher_id, alpha_lower_id]
        inventory = [make_inventory(store) for store in stores]

        result = allocate_order(
            make_order(make_item("milk", 1, "litre")),
            customer,
            stores,
            inventory,
        )

        self.assertEqual(result.store_allocations[0].store_id, alpha_lower_id.store_id)

    def test_assignment_sequence_tie_break_preserves_line_order(self) -> None:
        alpha_store = make_store("Alpha Store")
        beta_store = make_store("Beta Store")
        stores = [beta_store, alpha_store]
        inventory = [
            make_inventory(alpha_store, quantity=1),
            make_inventory(beta_store, quantity=1),
        ]
        order = make_order(
            make_item("milk", 1, "litre"),
            make_item("milk", 1, "litre"),
        )

        result = allocate_order(order, self.customer, stores, inventory)

        allocations = {entry.store_name: entry for entry in result.store_allocations}
        self.assertEqual(allocations["Alpha Store"].assigned_items[0].line_number, 1)
        self.assertEqual(allocations["Beta Store"].assigned_items[0].line_number, 2)

    def test_no_initially_eligible_record_has_clear_reason(self) -> None:
        result = allocate_order(
            make_order(make_item("rice", 30, "kg")),
            self.customer,
            SAMPLE_STORES,
            SAMPLE_INVENTORY,
        )

        self.assertEqual(len(result.unfulfilled_items), 1)
        self.assertEqual(result.unfulfilled_items[0].order_line.line_number, 1)
        self.assertIn("No active store", result.unfulfilled_items[0].reason)
        self.assertEqual(result.store_allocations, [])

    def test_temporary_stock_exhaustion_has_distinct_reason(self) -> None:
        store = make_store("One Store")
        inventory = [make_inventory(store, quantity=5)]
        order = make_order(
            make_item("milk", 3, "litre"),
            make_item("milk", 3, "litre"),
        )

        result = allocate_order(order, self.customer, [store], inventory)

        self.assertEqual(
            [line.line_number for line in result.store_allocations[0].assigned_items],
            [1],
        )
        self.assertEqual(result.unfulfilled_items[0].order_line.line_number, 2)
        self.assertIn("earlier assigned lines", result.unfulfilled_items[0].reason)

    def test_repeated_lines_do_not_overallocate_stock(self) -> None:
        store = make_store("Limited Stock")
        inventory = [make_inventory(store, quantity=5)]
        order = make_order(
            make_item("milk", 2, "litre"),
            make_item("milk", 2, "litre"),
            make_item("milk", 2, "litre"),
        )

        result = allocate_order(order, self.customer, [store], inventory)

        self.assertEqual(
            len(result.store_allocations[0].assigned_items),
            2,
        )
        self.assertEqual(len(result.unfulfilled_items), 1)
        self.assertLessEqual(
            sum(line.item.quantity for line in result.store_allocations[0].assigned_items),
            inventory[0].quantity,
        )

    def test_duplicate_inventory_records_are_not_combined(self) -> None:
        store = make_store("Duplicate Rows")
        inventory = [
            make_inventory(store, quantity=2),
            make_inventory(store, quantity=3),
        ]
        order = make_order(make_item("milk", 4, "litre"))

        result = allocate_order(order, self.customer, [store], inventory)

        self.assertEqual(result.store_allocations, [])
        self.assertIn("No active store", result.unfulfilled_items[0].reason)

    def test_multiple_inventory_records_fulfil_separate_order_lines(self) -> None:
        store = make_store("Multiple Rows")
        inventory = [
            make_inventory(store, quantity=4),
            make_inventory(store, quantity=3),
        ]
        order = make_order(
            make_item("milk", 2, "litre"),
            make_item("milk", 2, "litre"),
            make_item("milk", 3, "litre"),
        )

        result = allocate_order(order, self.customer, [store], inventory)

        self.assertEqual(len(result.store_allocations), 1)
        self.assertEqual(
            [line.line_number for line in result.store_allocations[0].assigned_items],
            [1, 2, 3],
        )
        self.assertEqual(result.unfulfilled_items, [])
        self.assertEqual(
            sum(line.item.quantity for line in result.store_allocations[0].assigned_items),
            sum(item.quantity for item in inventory),
        )

    def test_record_selection_preserves_stock_for_later_order_line(self) -> None:
        store = make_store("Preserved Stock")
        inventory = [
            make_inventory(store, quantity=3),
            make_inventory(store, quantity=4),
        ]
        order = make_order(
            make_item("milk", 2, "litre"),
            make_item("milk", 3, "litre"),
        )

        result = allocate_order(order, self.customer, [store], inventory)

        self.assertEqual(len(result.store_allocations), 1)
        self.assertEqual(
            [line.line_number for line in result.store_allocations[0].assigned_items],
            [1, 2],
        )
        self.assertEqual(result.unfulfilled_items, [])

    def test_reversing_inventory_order_preserves_external_allocation(self) -> None:
        store = make_store("Order Independent")
        inventory = [
            make_inventory(store, quantity=3),
            make_inventory(store, quantity=4),
        ]
        order = make_order(
            make_item("milk", 2, "litre"),
            make_item("milk", 3, "litre"),
        )

        result = allocate_order(order, self.customer, [store], inventory)
        reversed_result = allocate_order(
            order, self.customer, [store], list(reversed(inventory))
        )

        self.assertEqual(result.model_dump(), reversed_result.model_dump())

    def test_repeated_calls_produce_identical_results(self) -> None:
        store = make_store("Repeatable")
        inventory = [
            make_inventory(store, quantity=3),
            make_inventory(store, quantity=4),
        ]
        order = make_order(
            make_item("milk", 2, "litre"),
            make_item("milk", 3, "litre"),
        )

        results = [
            allocate_order(order, self.customer, [store], inventory).model_dump()
            for _ in range(3)
        ]

        self.assertEqual(results[1:], [results[0], results[0]])

    def test_store_and_inventory_models_are_unchanged(self) -> None:
        store = make_store("Immutable Inputs")
        stores = [store]
        inventory = [
            make_inventory(store, quantity=3),
            make_inventory(store, quantity=4),
        ]
        original_stores = [item.model_dump() for item in stores]
        original_inventory = [item.model_dump() for item in inventory]
        order = make_order(
            make_item("milk", 2, "litre"),
            make_item("milk", 3, "litre"),
        )

        allocate_order(order, self.customer, stores, inventory)

        self.assertEqual([item.model_dump() for item in stores], original_stores)
        self.assertEqual(
            [item.model_dump() for item in inventory],
            original_inventory,
        )

    def test_inventory_quantities_are_unchanged(self) -> None:
        original_quantities = [item.quantity for item in SAMPLE_INVENTORY]
        order = make_order(
            make_item("milk", 2, "litre"),
            make_item("milk", 2, "litre"),
        )

        allocate_order(order, self.customer, SAMPLE_STORES, SAMPLE_INVENTORY)

        self.assertEqual(
            [item.quantity for item in SAMPLE_INVENTORY],
            original_quantities,
        )

    def test_inactive_stores_and_unavailable_inventory_are_ignored(self) -> None:
        inactive_store = make_store("Inactive", is_active=False)
        active_store = make_store("Unavailable Stock")
        stores = [inactive_store, active_store]
        inventory = [
            make_inventory(inactive_store, quantity=10),
            make_inventory(active_store, quantity=10, availability_status="unavailable"),
        ]

        result = allocate_order(
            make_order(make_item("milk", 1, "litre")),
            self.customer,
            stores,
            inventory,
        )

        self.assertEqual(result.store_allocations, [])
        self.assertIn("No active store", result.unfulfilled_items[0].reason)

    def test_empty_lists_return_all_lines_unfulfilled(self) -> None:
        result = allocate_order(
            make_order(make_item("milk", 1, "litre")),
            self.customer,
            [],
            [],
        )

        self.assertEqual(result.store_allocations, [])
        self.assertEqual(len(result.unfulfilled_items), 1)
        self.assertEqual(result.unfulfilled_items[0].order_line.line_number, 1)

    def test_invalid_input_types_are_rejected(self) -> None:
        order = make_order(make_item("milk", 1, "litre"))
        store = make_store("Valid Store")

        with self.assertRaisesRegex(TypeError, "Order instance"):
            allocate_order(None, self.customer, [store], [])  # type: ignore[arg-type]
        with self.assertRaisesRegex(TypeError, "CustomerLocation instance"):
            allocate_order(order, None, [store], [])  # type: ignore[arg-type]
        with self.assertRaisesRegex(TypeError, "list of Store"):
            allocate_order(order, self.customer, (), [])  # type: ignore[arg-type]
        with self.assertRaisesRegex(TypeError, "list of Inventory"):
            allocate_order(order, self.customer, [store], ())  # type: ignore[arg-type]

    def test_empty_constructed_order_is_rejected(self) -> None:
        empty_order = Order.model_construct(items=[])

        with self.assertRaisesRegex(ValueError, "at least one item"):
            allocate_order(empty_order, self.customer, [], [])


if __name__ == "__main__":
    unittest.main()