import unittest

from app.order_parser import parse_order


class ParseOrderTests(unittest.TestCase):
    def test_english_input(self) -> None:
        result = parse_order("I need 2 packets of bread and 3 pieces of apple.")

        self.assertEqual(
            result["items"],
            [
                {"product": "bread", "quantity": 2, "unit": "packet"},
                {"product": "apple", "quantity": 3, "unit": "piece"},
            ],
        )
        self.assertTrue(result["is_complete"])

    def test_hinglish_input_and_multiple_products(self) -> None:
        text = "Mujhe ek litre doodh, do packet bread aur aadha kilo chawal chahiye."
        result = parse_order(text)

        self.assertEqual(result["original_text"], text)
        self.assertEqual(
            result["items"],
            [
                {"product": "milk", "quantity": 1, "unit": "litre"},
                {"product": "bread", "quantity": 2, "unit": "packet"},
                {"product": "rice", "quantity": 0.5, "unit": "kg"},
            ],
        )
        self.assertTrue(result["is_complete"])

    def test_aliases_and_unit_variants(self) -> None:
        result = parse_order("one liter doodh and two packets pav")

        self.assertEqual(
            result["items"],
            [
                {"product": "milk", "quantity": 1, "unit": "litre"},
                {"product": "bread", "quantity": 2, "unit": "packet"},
            ],
        )

    def test_decimal_and_fractional_quantities(self) -> None:
        result = parse_order("0.5 kg rice and 1/2 dozen eggs")

        self.assertEqual(
            result["items"],
            [
                {"product": "rice", "quantity": 0.5, "unit": "kg"},
                {"product": "eggs", "quantity": 0.5, "unit": "dozen"},
            ],
        )
        self.assertTrue(result["is_complete"])

    def test_remaining_number_words_and_unit_variants(self) -> None:
        cases = [
            ("teen pieces apple", 3, "piece"),
            ("three pieces apple", 3, "piece"),
            ("chaar kilogram rice", 4, "kg"),
            ("four kilo rice", 4, "kg"),
            ("half millilitre milk", 0.5, "ml"),
            ("paav kg rice", 0.25, "kg"),
            ("one litres milk", 1, "litre"),
            ("one ml milk", 1, "ml"),
            ("one packet bread", 1, "packet"),
            ("one dozen eggs", 1, "dozen"),
        ]

        for text, quantity, unit in cases:
            with self.subTest(text=text):
                result = parse_order(text)
                self.assertEqual(
                    result["items"][0]["quantity"],
                    quantity,
                )
                self.assertEqual(result["items"][0]["unit"], unit)
                self.assertTrue(result["is_complete"])

    def test_wispr_flow_litre_spellings_and_quantity_articles(self) -> None:
        cases = [
            ("2 L milk", 2, "litre", "milk"),
            ("2 l milk", 2, "litre", "milk"),
            ("2 L doodh", 2, "litre", "milk"),
            ("a packet of bread", 1, "packet", "bread"),
            ("an apple", 1, "piece", "apple"),
            ("a litre of milk", 1, "litre", "milk"),
            ("one litre of milk", 1, "litre", "milk"),
            ("1 litre of milk", 1, "litre", "milk"),
        ]

        for text, quantity, unit, product in cases:
            with self.subTest(text=text):
                result = parse_order(text)
                self.assertEqual(
                    result["items"],
                    [{"product": product, "quantity": quantity, "unit": unit}],
                )
                self.assertTrue(result["is_complete"])

    def test_devanagari_and_mixed_script_orders(self) -> None:
        cases = [
            (
                "2 लीटर दूध",
                [{"product": "milk", "quantity": 2, "unit": "litre"}],
                True,
            ),
            (
                "एक लीटर दूध",
                [{"product": "milk", "quantity": 1, "unit": "litre"}],
                True,
            ),
            (
                "दो लीटर दूध",
                [{"product": "milk", "quantity": 2, "unit": "litre"}],
                True,
            ),
            (
                "एक packet bread",
                [{"product": "bread", "quantity": 1, "unit": "packet"}],
                True,
            ),
            (
                "एक पैकेट ब्रेड",
                [{"product": "bread", "quantity": 1, "unit": "packet"}],
                True,
            ),
            (
                "एक सेब",
                [{"product": "apple", "quantity": 1, "unit": None}],
                False,
            ),
            (
                "एक piece सेब",
                [{"product": "apple", "quantity": 1, "unit": "piece"}],
                True,
            ),
            (
                "तीन किलो चावल",
                [{"product": "rice", "quantity": 3, "unit": "kg"}],
                True,
            ),
            (
                "तीन piece अंडा",
                [{"product": "eggs", "quantity": 3, "unit": "piece"}],
                True,
            ),
            (
                "चार piece अंडे",
                [{"product": "eggs", "quantity": 4, "unit": "piece"}],
                True,
            ),
            (
                "दो पैकेट ब्रेड और एक लीटर दूध",
                [
                    {"product": "bread", "quantity": 2, "unit": "packet"},
                    {"product": "milk", "quantity": 1, "unit": "litre"},
                ],
                True,
            ),
            (
                "2 लीटर दूध and 1 packet bread",
                [
                    {"product": "milk", "quantity": 2, "unit": "litre"},
                    {"product": "bread", "quantity": 1, "unit": "packet"},
                ],
                True,
            ),
        ]

        for text, expected_items, expected_complete in cases:
            with self.subTest(text=text):
                result = parse_order(text)
                self.assertEqual(result["items"], expected_items)
                self.assertEqual(result["is_complete"], expected_complete)

    def test_devanagari_unsupported_units_remain_invalid(self) -> None:
        cases = [
            ("2 किलो दूध", "milk", "kg", "किलो"),
            ("2 लीटर चावल", "rice", "litre", "लीटर"),
        ]

        for text, product, unit, original_unit in cases:
            with self.subTest(text=text):
                result = parse_order(text)
                self.assertEqual(
                    result["items"],
                    [{"product": product, "quantity": 2, "unit": unit}],
                )
                self.assertTrue(
                    any(
                        f"Unsupported requested unit '{original_unit}'" in issue
                        for issue in result["issues"]
                    )
                )
                self.assertFalse(result["is_complete"])

    def test_unknown_devanagari_product_and_unit_are_reported(self) -> None:
        unknown_product = parse_order("2 लीटर आम")

        self.assertEqual(unknown_product["items"], [])
        self.assertTrue(
            any("आम" in issue for issue in unknown_product["issues"])
        )
        self.assertFalse(unknown_product["is_complete"])

        unknown_unit = parse_order("2 गैलन दूध")

        self.assertEqual(
            unknown_unit["items"],
            [{"product": "milk", "quantity": 2, "unit": None}],
        )
        self.assertTrue(
            any("गैलन" in issue for issue in unknown_unit["issues"])
        )
        self.assertFalse(unknown_unit["is_complete"])

    def test_article_does_not_make_unknown_or_unsupported_order_valid(self) -> None:
        unknown = parse_order("a mango")

        self.assertEqual(unknown["items"], [])
        self.assertTrue(any("Unknown product" in issue for issue in unknown["issues"]))
        self.assertFalse(unknown["is_complete"])

        unsupported = parse_order("a packet of apple")

        self.assertEqual(
            unsupported["items"],
            [{"product": "apple", "quantity": None, "unit": "packet"}],
        )
        self.assertTrue(
            any("Unsupported requested unit 'packet'" in issue for issue in unsupported["issues"])
        )
        self.assertTrue(
            any("Missing quantity for apple" in issue for issue in unsupported["issues"])
        )
        self.assertFalse(unsupported["is_complete"])

        incomplete = parse_order("a milk")

        self.assertEqual(
            incomplete["items"],
            [{"product": "milk", "quantity": None, "unit": None}],
        )
        self.assertTrue(
            any("Missing quantity for milk" in issue for issue in incomplete["issues"])
        )
        self.assertFalse(incomplete["is_complete"])

    def test_unknown_product(self) -> None:
        result = parse_order("two mangoes")

        self.assertEqual(result["items"], [])
        self.assertTrue(any("Unknown product" in issue for issue in result["issues"]))
        self.assertFalse(result["is_complete"])

    def test_missing_quantity_preserves_product(self) -> None:
        result = parse_order("litre doodh")

        self.assertEqual(
            result["items"],
            [{"product": "milk", "quantity": None, "unit": "litre"}],
        )
        self.assertTrue(any("Missing quantity" in issue for issue in result["issues"]))
        self.assertFalse(result["is_complete"])

    def test_missing_unit_preserves_product(self) -> None:
        result = parse_order("two doodh")

        self.assertEqual(
            result["items"],
            [{"product": "milk", "quantity": 2, "unit": None}],
        )
        self.assertTrue(any("Missing unit" in issue for issue in result["issues"]))
        self.assertFalse(result["is_complete"])

    def test_unsupported_unit(self) -> None:
        result = parse_order("2 KILO milk")

        self.assertEqual(
            result["items"],
            [{"product": "milk", "quantity": 2, "unit": "kg"}],
        )
        self.assertTrue(
            any("Unsupported requested unit 'KILO'" in issue for issue in result["issues"])
        )
        self.assertFalse(result["is_complete"])

    def test_tied_quantity_is_not_assigned(self) -> None:
        result = parse_order("2 milk 3 bread")

        self.assertEqual(
            result["items"],
            [
                {"product": "milk", "quantity": 2, "unit": None},
                {"product": "bread", "quantity": None, "unit": None},
            ],
        )
        self.assertTrue(
            any("Ambiguous quantity '3'" in issue for issue in result["issues"])
        )
        self.assertFalse(result["is_complete"])

    def test_quantity_unit_pairs_stay_with_following_product(self) -> None:
        result = parse_order("2 packet bread 3 piece apple")

        self.assertEqual(
            result["items"],
            [
                {"product": "bread", "quantity": 2, "unit": "packet"},
                {"product": "apple", "quantity": 3, "unit": "piece"},
            ],
        )
        self.assertTrue(result["is_complete"])

    def test_aliases_across_hinglish_separator(self) -> None:
        result = parse_order("1 litre doodh aur 2 packet bread")

        self.assertEqual(
            result["items"],
            [
                {"product": "milk", "quantity": 1, "unit": "litre"},
                {"product": "bread", "quantity": 2, "unit": "packet"},
            ],
        )
        self.assertTrue(result["is_complete"])

    def test_multiple_products_with_missing_units(self) -> None:
        result = parse_order("2 milk and 3 bread")

        self.assertEqual(
            result["items"],
            [
                {"product": "milk", "quantity": 2, "unit": None},
                {"product": "bread", "quantity": 3, "unit": None},
            ],
        )
        self.assertEqual(
            sum("Missing unit" in issue for issue in result["issues"]),
            2,
        )
        self.assertFalse(result["is_complete"])

    def test_tied_unit_is_not_assigned(self) -> None:
        result = parse_order("milk kg bread")

        self.assertEqual(
            result["items"],
            [
                {"product": "milk", "quantity": None, "unit": None},
                {"product": "bread", "quantity": None, "unit": None},
            ],
        )
        self.assertTrue(any("Ambiguous unit 'kg'" in issue for issue in result["issues"]))
        self.assertFalse(result["is_complete"])

    def test_empty_input(self) -> None:
        result = parse_order("   ")

        self.assertEqual(result["items"], [])
        self.assertTrue(any("empty" in issue.lower() for issue in result["issues"]))
        self.assertFalse(result["is_complete"])


if __name__ == "__main__":
    unittest.main()