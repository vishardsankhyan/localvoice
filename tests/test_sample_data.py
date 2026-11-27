import unittest

from app.catalogue import validate_unit
from app.sample_data import SAMPLE_INVENTORY, SAMPLE_STORES


class SampleDataTests(unittest.TestCase):
    def test_exactly_three_stores_have_expected_names(self) -> None:
        self.assertEqual(
            [store.name for store in SAMPLE_STORES],
            ["Sharma Kirana", "Gupta General Store", "Fresh Mart"],
        )

    def test_store_uuids_are_unique(self) -> None:
        store_ids = [store.store_id for store in SAMPLE_STORES]

        self.assertEqual(len(store_ids), len(set(store_ids)))

    def test_every_inventory_record_references_a_sample_store(self) -> None:
        store_ids = {store.store_id for store in SAMPLE_STORES}

        self.assertTrue(SAMPLE_INVENTORY)
        self.assertTrue(
            all(item.store_id in store_ids for item in SAMPLE_INVENTORY)
        )

    def test_inventory_products_and_units_are_supported(self) -> None:
        for item in SAMPLE_INVENTORY:
            with self.subTest(product=item.product, unit=item.unit):
                is_valid, message = validate_unit(item.product, item.unit)
                self.assertTrue(is_valid, message)

    def test_both_availability_statuses_are_present(self) -> None:
        statuses = {item.availability_status for item in SAMPLE_INVENTORY}

        self.assertEqual(statuses, {"available", "unavailable"})

    def test_zero_quantity_unavailable_inventory_is_present(self) -> None:
        self.assertTrue(
            any(
                item.quantity == 0 and item.availability_status == "unavailable"
                for item in SAMPLE_INVENTORY
            )
        )

    def test_expected_inventory_records(self) -> None:
        store_names = {store.store_id: store.name for store in SAMPLE_STORES}
        actual_records = [
            (
                store_names[item.store_id],
                item.product,
                item.quantity,
                item.unit,
                item.availability_status,
            )
            for item in SAMPLE_INVENTORY
        ]

        self.assertEqual(
            actual_records,
            [
                ("Sharma Kirana", "milk", 8, "litre", "available"),
                ("Sharma Kirana", "bread", 14, "packet", "available"),
                ("Sharma Kirana", "eggs", 0, "dozen", "unavailable"),
                ("Gupta General Store", "rice", 25, "kg", "available"),
                ("Gupta General Store", "apple", 0, "piece", "unavailable"),
                ("Gupta General Store", "bread", 6, "packet", "available"),
                ("Fresh Mart", "milk", 12, "litre", "available"),
                ("Fresh Mart", "apple", 18, "piece", "available"),
                ("Fresh Mart", "rice", 0, "kg", "unavailable"),
            ],
        )


if __name__ == "__main__":
    unittest.main()