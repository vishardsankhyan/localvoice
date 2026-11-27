import unittest

from app.availability import find_available_stores
from app.sample_data import SAMPLE_INVENTORY, SAMPLE_STORES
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
) -> Inventory:
    return Inventory(
        store_id=store.store_id,
        product=product,
        quantity=quantity,
        unit=unit,
        availability_status=availability_status,
    )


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


if __name__ == "__main__":
    unittest.main()