import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import OrderPreviewRequest


class OrderPreviewApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_valid_single_item_order(self) -> None:
        response = self.client.post(
            "/orders/preview",
            json={"text": "2 litre doodh"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"items": [{"product": "milk", "quantity": 2.0, "unit": "litre"}]},
        )

    def test_valid_multi_item_order(self) -> None:
        response = self.client.post(
            "/orders/preview",
            json={"text": "2 litre doodh aur 1 packet bread"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "items": [
                    {"product": "milk", "quantity": 2.0, "unit": "litre"},
                    {"product": "bread", "quantity": 1.0, "unit": "packet"},
                ]
            },
        )

    def test_hinglish_aliases_return_canonical_products(self) -> None:
        response = self.client.post(
            "/orders/preview",
            json={"text": "ek litre doodh aur do packet pav"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["product"] for item in response.json()["items"]],
            ["milk", "bread"],
        )

    def test_empty_and_whitespace_text_return_422(self) -> None:
        for text in ("", "   \t\n"):
            with self.subTest(text=repr(text)):
                response = self.client.post("/orders/preview", json={"text": text})
                self.assertEqual(response.status_code, 422)
                details = response.json()["detail"]
                self.assertTrue(
                    any("Text must not be empty" in error["msg"] for error in details)
                )

    def test_missing_text_returns_422(self) -> None:
        response = self.client.post("/orders/preview", json={})

        self.assertEqual(response.status_code, 422)

    def test_non_string_text_returns_422(self) -> None:
        response = self.client.post("/orders/preview", json={"text": 42})

        self.assertEqual(response.status_code, 422)

    def test_unknown_product_returns_422(self) -> None:
        response = self.client.post(
            "/orders/preview",
            json={"text": "2 mangoes"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("Unknown product", response.json()["detail"])

    def test_incomplete_parser_result_returns_422(self) -> None:
        response = self.client.post(
            "/orders/preview",
            json={"text": "two doodh"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("Missing unit for milk", response.json()["detail"])

    def test_ambiguous_parser_result_returns_422(self) -> None:
        response = self.client.post(
            "/orders/preview",
            json={"text": "2 milk 3 bread"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("Ambiguous quantity '3'", response.json()["detail"])

    def test_unsupported_unit_returns_422(self) -> None:
        response = self.client.post(
            "/orders/preview",
            json={"text": "2 kg milk"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("Unsupported requested unit", response.json()["detail"])

    def test_request_model_preserves_original_text(self) -> None:
        text = "  2 litre doodh  "

        request = OrderPreviewRequest(text=text)

        self.assertEqual(request.text, text)


if __name__ == "__main__":
    unittest.main()