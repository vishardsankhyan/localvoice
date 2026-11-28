import unittest

from fastapi.testclient import TestClient

from app.main import create_app


class CustomerInterfaceStaticTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app())

    def test_customer_page_is_served(self) -> None:
        response = self.client.get("/customer/")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/html"))
        self.assertIn("Describe your order", response.text)
        self.assertIn("Order tracking", response.text)
        self.assertIn("Use Wispr Flow to speak your shopping list.", response.text)
        for control_id in (
            "order-request",
            "preview-order",
            "review-items",
            "original-request",
            "latitude",
            "longitude",
            "submit-order",
            "store-results",
            "unfulfilled-results",
            "refresh-tracking",
        ):
            self.assertIn(f'id="{control_id}"', response.text)

    def test_css_asset_is_served(self) -> None:
        response = self.client.get("/customer/styles.css")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/css"))
        self.assertIn(".workflow", response.text)

    def test_javascript_asset_is_served(self) -> None:
        response = self.client.get("/customer/app.js")

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "javascript",
            response.headers["content-type"].lower(),
        )
        self.assertIn("use strict", response.text)
        self.assertNotIn("innerHTML", response.text)
        self.assertNotIn("navigator.geolocation", response.text)
        self.assertNotIn("SpeechRecognition", response.text)

    def test_root_response_is_unchanged(self) -> None:
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "application": "LocalVoice",
                "message": "Welcome to LocalVoice!",
                "status": "running",
            },
        )
