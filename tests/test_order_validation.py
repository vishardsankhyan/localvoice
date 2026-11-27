import unittest

from pydantic import ValidationError

from app.order_parser import parse_order
from app.schemas import Order, OrderItem, order_from_parse_result


class OrderValidationTests(unittest.TestCase):
    def test_valid_single_item(self) -> None:
        item = OrderItem(product="milk", quantity=1, unit="litre")

        self.assertEqual(item.product, "milk")
        self.assertEqual(item.quantity, 1)
        self.assertEqual(item.unit, "litre")

    def test_valid_multiple_items(self) -> None:
        order = Order(
            items=[
                {"product": "milk", "quantity": 1, "unit": "litre"},
                {"product": "bread", "quantity": 2, "unit": "packet"},
            ]
        )

        self.assertEqual(len(order.items), 2)

    def test_empty_order_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Order(items=[])

    def test_product_alias_is_canonicalized(self) -> None:
        item = OrderItem(product=" Doodh ", quantity=1, unit="ml")

        self.assertEqual(item.product, "milk")

    def test_unknown_product_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "Unknown product"):
            OrderItem(product="mango", quantity=1, unit="kg")

    def test_unsupported_unit_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "Unsupported unit"):
            OrderItem(product="milk", quantity=1, unit="kg")

    def test_noncanonical_unit_spelling_is_rejected(self) -> None:
        for unit in ("liter", "KILO", " litre "):
            with self.subTest(unit=unit):
                with self.assertRaises(ValidationError):
                    OrderItem(product="milk", quantity=1, unit=unit)

    def test_zero_negative_and_boolean_quantities_are_rejected(self) -> None:
        for quantity in (0, -1, True, False):
            with self.subTest(quantity=quantity):
                with self.assertRaises(ValidationError):
                    OrderItem(product="milk", quantity=quantity, unit="litre")

    def test_positive_infinity_quantity_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            OrderItem(product="milk", quantity=float("inf"), unit="litre")

    def test_nan_quantity_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            OrderItem(product="milk", quantity=float("nan"), unit="litre")

    def test_missing_required_fields_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            OrderItem(product="milk", quantity=1)  # type: ignore[call-arg]

        with self.assertRaises(ValidationError):
            Order()  # type: ignore[call-arg]

    def test_incomplete_parser_result_is_rejected_with_issues(self) -> None:
        parse_result = parse_order("two doodh")

        with self.assertRaisesRegex(ValueError, "Missing unit for milk"):
            order_from_parse_result(parse_result)

    def test_ambiguous_parser_result_is_rejected_with_issues(self) -> None:
        parse_result = parse_order("2 milk 3 bread")

        with self.assertRaisesRegex(ValueError, "Ambiguous quantity '3'"):
            order_from_parse_result(parse_result)

    def test_complete_parser_result_is_validated_and_serializable(self) -> None:
        parse_result = parse_order("1 litre doodh aur 2 packet bread")

        order = order_from_parse_result(parse_result)

        self.assertEqual(
            order.model_dump(),
            {
                "items": [
                    {"product": "milk", "quantity": 1.0, "unit": "litre"},
                    {"product": "bread", "quantity": 2.0, "unit": "packet"},
                ]
            },
        )


if __name__ == "__main__":
    unittest.main()