import unittest
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.store_models import Inventory, Store


class StoreModelTests(unittest.TestCase):
    def test_store_creation_generates_uuid(self) -> None:
        store = Store(
            name="Corner Shop",
            address="10 Main Street",
            neighbourhood="Northside",
            latitude=43.65,
            longitude=-79.38,
        )

        self.assertIsInstance(store.store_id, UUID)
        self.assertTrue(store.is_active)

    def test_separate_stores_receive_different_uuids(self) -> None:
        store_details = {
            "name": "Corner Shop",
            "address": "10 Main Street",
            "neighbourhood": "Northside",
            "latitude": 43.65,
            "longitude": -79.38,
        }

        first_store = Store(**store_details)
        second_store = Store(**store_details)

        self.assertNotEqual(first_store.store_id, second_store.store_id)

    def test_store_rejects_invalid_latitude_and_longitude(self) -> None:
        store_data = {
            "name": "Corner Shop",
            "address": "10 Main Street",
            "neighbourhood": "Northside",
            "latitude": 43.65,
            "longitude": -79.38,
        }

        for field, value in (
            ("latitude", 91),
            ("latitude", -91),
            ("longitude", 181),
            ("longitude", -181),
        ):
            with self.subTest(field=field, value=value):
                invalid_data = {**store_data, field: value}
                with self.assertRaises(ValidationError):
                    Store.model_validate(invalid_data)

    def test_store_rejects_nonfinite_latitude_and_longitude(self) -> None:
        store_data = {
            "name": "Corner Shop",
            "address": "10 Main Street",
            "neighbourhood": "Northside",
            "latitude": 43.65,
            "longitude": -79.38,
        }
        nonfinite_values = (float("nan"), float("inf"), -float("inf"))

        for field in ("latitude", "longitude"):
            for value in nonfinite_values:
                with self.subTest(field=field, value=value):
                    invalid_data = {**store_data, field: value}
                    with self.assertRaises(ValidationError):
                        Store.model_validate(invalid_data)

    def test_store_requires_nonblank_name_address_and_neighbourhood(self) -> None:
        store_data = {
            "name": "Corner Shop",
            "address": "10 Main Street",
            "neighbourhood": "Northside",
            "latitude": 43.65,
            "longitude": -79.38,
        }

        for field in ("name", "address", "neighbourhood"):
            with self.subTest(field=field):
                invalid_data = {**store_data, field: " \t "}
                with self.assertRaises(ValidationError):
                    Store.model_validate(invalid_data)

    def test_store_requires_name_address_and_neighbourhood(self) -> None:
        with self.assertRaises(ValidationError):
            Store.model_validate(
                {
                    "address": "10 Main Street",
                    "neighbourhood": "Northside",
                    "latitude": 43.65,
                    "longitude": -79.38,
                }
            )


class InventoryModelTests(unittest.TestCase):
    def make_inventory(self, **overrides: object) -> Inventory:
        values: dict[str, object] = {
            "store_id": str(uuid4()),
            "product": "milk",
            "quantity": 5,
            "unit": "litre",
            "availability_status": "available",
        }
        values.update(overrides)
        return Inventory.model_validate(values)

    def test_valid_inventory_creation(self) -> None:
        inventory = self.make_inventory()

        self.assertEqual(inventory.product, "milk")
        self.assertEqual(inventory.quantity, 5)
        self.assertIsInstance(inventory.store_id, UUID)
        self.assertIsInstance(inventory.inventory_id, UUID)

    def test_separate_inventory_records_receive_different_uuids(self) -> None:
        store_id = uuid4()

        first_record = self.make_inventory(store_id=store_id)
        second_record = self.make_inventory(store_id=store_id)

        self.assertNotEqual(first_record.inventory_id, second_record.inventory_id)

    def test_supplied_inventory_uuid_is_preserved(self) -> None:
        inventory_id = uuid4()

        inventory = self.make_inventory(inventory_id=inventory_id)

        self.assertEqual(inventory.inventory_id, inventory_id)

    def test_invalid_inventory_uuid_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.make_inventory(inventory_id="not-a-uuid")

    def test_product_alias_is_canonicalized(self) -> None:
        inventory = self.make_inventory(product="doodh")

        self.assertEqual(inventory.product, "milk")

    def test_unknown_product_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "Unknown product"):
            self.make_inventory(product="mango")

    def test_unsupported_unit_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "Unsupported unit"):
            self.make_inventory(unit="kg")

    def test_noncanonical_unit_is_rejected(self) -> None:
        for unit in ("LITRE", " litre ", "liter"):
            with self.subTest(unit=unit):
                with self.assertRaises(ValidationError):
                    self.make_inventory(unit=unit)

    def test_invalid_inventory_quantities_are_rejected(self) -> None:
        for quantity in (-1, True, False, float("nan"), float("inf"), -float("inf")):
            with self.subTest(quantity=quantity):
                with self.assertRaises(ValidationError):
                    self.make_inventory(quantity=quantity)

    def test_zero_quantity_is_valid_when_unavailable(self) -> None:
        inventory = self.make_inventory(
            quantity=0,
            availability_status="unavailable",
        )

        self.assertEqual(inventory.quantity, 0)
        self.assertEqual(inventory.availability_status, "unavailable")

    def test_zero_quantity_cannot_be_available(self) -> None:
        with self.assertRaisesRegex(ValidationError, "cannot be marked available"):
            self.make_inventory(quantity=0, availability_status="available")

    def test_invalid_availability_status_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.make_inventory(availability_status="in_stock")

    def test_inventory_requires_all_fields(self) -> None:
        with self.assertRaises(ValidationError):
            Inventory.model_validate({"product": "milk"})

    def test_inventory_rejects_blank_product_and_unit(self) -> None:
        for field in ("product", "unit"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    self.make_inventory(**{field: "  "})

    def test_invalid_store_uuid_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.make_inventory(store_id="not-a-uuid")


if __name__ == "__main__":
    unittest.main()