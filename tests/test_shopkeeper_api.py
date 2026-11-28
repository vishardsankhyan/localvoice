import unittest
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas import (
    CustomerLocation,
    CustomerOrder,
    OrderItem,
    OrderLineReference,
    StoreOrder,
)


def make_demo_order(application) -> CustomerOrder:
    first_store, second_store = application.state.stores[:2]
    order_id = uuid4()
    items = [
        OrderItem(product="milk", quantity=2, unit="litre"),
        OrderItem(product="bread", quantity=3, unit="packet"),
        OrderItem(product="rice", quantity=4, unit="kg"),
    ]
    return CustomerOrder(
        order_id=order_id,
        customer_location=CustomerLocation(latitude=28.6, longitude=77.2),
        requested_items=items,
        store_orders=[
            StoreOrder(
                customer_order_id=order_id,
                store_id=first_store.store_id,
                store_name=first_store.name,
                store_address=first_store.address,
                assigned_items=[
                    OrderLineReference(line_number=1, item=items[0]),
                    OrderLineReference(line_number=2, item=items[1]),
                ],
            ),
            StoreOrder(
                customer_order_id=order_id,
                store_id=second_store.store_id,
                store_name=second_store.name,
                store_address=second_store.address,
                assigned_items=[
                    OrderLineReference(line_number=3, item=items[2]),
                ],
            ),
        ],
    )


def register_demo_order(application) -> CustomerOrder:
    customer_order = make_demo_order(application)
    application.state.customer_order_registry.register(customer_order)
    return customer_order


def action_url(store_order, action: str) -> str:
    return (
        f"/shopkeeper/stores/{store_order.store_id}/orders/"
        f"{store_order.store_order_id}/{action}"
    )


class ShopkeeperApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.application = create_app()
        self.client = TestClient(self.application)
        self.customer_order = register_demo_order(self.application)
        self.first_store_order, self.second_store_order = (
            self.customer_order.store_orders
        )

    def tearDown(self) -> None:
        self.client.close()

    def test_lists_seeded_stores_and_only_orders_for_selected_store(self) -> None:
        stores_response = self.client.get("/shopkeeper/stores")
        self.assertEqual(stores_response.status_code, 200)
        self.assertEqual(
            {store["store_id"] for store in stores_response.json()},
            {str(store.store_id) for store in self.application.state.stores},
        )
        self.assertNotIn("inventory", stores_response.text.lower())
        self.assertNotIn("reservation", stores_response.text.lower())

        response = self.client.get(
            f"/shopkeeper/stores/{self.first_store_order.store_id}/orders"
        )
        self.assertEqual(response.status_code, 200)
        orders = response.json()
        self.assertEqual(len(orders), 1)
        self.assertEqual(
            orders[0]["store_order_id"],
            str(self.first_store_order.store_order_id),
        )
        self.assertEqual(
            [line["item"]["product"] for line in orders[0]["assigned_items"]],
            ["milk", "bread"],
        )
        self.assertNotIn("inventory", response.text.lower())
        self.assertNotIn("reservation", response.text.lower())

    def test_accept_reserves_all_assigned_items_without_deducting_inventory(self) -> None:
        inventory_before = [
            item.model_copy(deep=True)
            for item in self.application.state.inventory_records
        ]

        response = self.client.post(
            action_url(self.first_store_order, "accept")
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "accepted")
        self.assertEqual(
            set(response.json()),
            {
                "customer_order_id",
                "customer_order_status",
                "store_order_id",
                "store_name",
                "store_address",
                "status",
                "assigned_items",
            },
        )
        self.assertEqual(
            response.json()["customer_order_status"],
            "partially_accepted",
        )
        self.assertEqual(self.application.state.inventory_records, inventory_before)
        self.assertEqual(len(self.application.state.reservations), 1)
        reservation = self.application.state.reservations[0]
        self.assertEqual(reservation.status, "active")
        self.assertEqual(
            {line.line_number for line in reservation.reservation_lines},
            {1, 2},
        )

        updated_order = self.application.state.customer_order_registry.list_orders()[0]
        self.assertEqual(updated_order.store_orders[0].status, "accepted")
        self.assertEqual(updated_order.store_orders[1], self.second_store_order)

    def test_rejecting_does_not_reserve_or_deduct_inventory(self) -> None:
        inventory_before = [
            item.model_copy(deep=True)
            for item in self.application.state.inventory_records
        ]
        reservations_before = list(self.application.state.reservations)

        response = self.client.post(
            action_url(self.first_store_order, "reject")
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "rejected")
        self.assertEqual(self.application.state.reservations, reservations_before)
        self.assertEqual(self.application.state.inventory_records, inventory_before)
        updated_order = self.application.state.customer_order_registry.list_orders()[0]
        self.assertEqual(updated_order.store_orders[1], self.second_store_order)

    def test_preparing_and_ready_transitions_update_parent_tracking(self) -> None:
        accept_response = self.client.post(
            action_url(self.first_store_order, "accept")
        )
        self.assertEqual(accept_response.status_code, 200, accept_response.text)

        preparing_response = self.client.post(
            action_url(self.first_store_order, "preparing")
        )
        self.assertEqual(preparing_response.status_code, 200, preparing_response.text)
        self.assertEqual(preparing_response.json()["status"], "preparing")
        self.assertEqual(preparing_response.json()["customer_order_status"], "preparing")

        ready_response = self.client.post(
            action_url(self.first_store_order, "ready-for-pickup")
        )
        self.assertEqual(ready_response.status_code, 200, ready_response.text)
        self.assertEqual(ready_response.json()["status"], "ready_for_pickup")
        self.assertEqual(
            ready_response.json()["customer_order_status"],
            "partially_ready",
        )
        self.assertEqual(len(self.application.state.reservations), 1)
        self.assertEqual(self.application.state.reservations[0].status, "active")

        tracking = self.client.get(
            f"/orders/{self.customer_order.order_id}/tracking"
        )
        self.assertEqual(tracking.status_code, 200)
        self.assertEqual(
            tracking.json()["customer_order_status"],
            "partially_ready",
        )
        self.assertEqual(
            tracking.json()["store_orders"][1]["status"],
            "pending_acceptance",
        )
        active_orders = self.client.get(
            f"/shopkeeper/stores/{self.first_store_order.store_id}/orders"
        )
        self.assertEqual(active_orders.status_code, 200)
        self.assertEqual(active_orders.json()[0]["status"], "ready_for_pickup")

    def test_invalid_transition_does_not_mutate_any_application_state(self) -> None:
        orders_before = self.application.state.customer_order_registry.list_orders()
        inventory_before = [
            item.model_copy(deep=True)
            for item in self.application.state.inventory_records
        ]
        reservations_before = list(self.application.state.reservations)

        response = self.client.post(
            action_url(self.first_store_order, "preparing")
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            self.application.state.customer_order_registry.list_orders(),
            orders_before,
        )
        self.assertEqual(self.application.state.inventory_records, inventory_before)
        self.assertEqual(self.application.state.reservations, reservations_before)

    def test_insufficient_stock_on_one_line_leaves_all_state_unchanged(self) -> None:
        bread_inventory = next(
            inventory
            for inventory in self.application.state.inventory_records
            if inventory.store_id == self.first_store_order.store_id
            and inventory.product == "bread"
        )
        bread_inventory.quantity = 2
        orders_before = self.application.state.customer_order_registry.list_orders()
        inventory_before = [
            item.model_copy(deep=True)
            for item in self.application.state.inventory_records
        ]
        reservations_before = list(self.application.state.reservations)

        response = self.client.post(
            action_url(self.first_store_order, "accept")
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            self.application.state.customer_order_registry.list_orders(),
            orders_before,
        )
        self.assertEqual(self.application.state.inventory_records, inventory_before)
        self.assertEqual(self.application.state.reservations, reservations_before)

    def test_store_order_not_found_for_other_store(self) -> None:
        wrong_store_id = self.application.state.stores[2].store_id
        response = self.client.post(
            f"/shopkeeper/stores/{wrong_store_id}/orders/"
            f"{self.first_store_order.store_order_id}/accept"
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.application.state.reservations, [])
        self.assertEqual(
            self.application.state.customer_order_registry.list_orders(),
            [self.customer_order],
        )

    def test_app_instances_keep_shopkeeper_orders_and_reservations_isolated(self) -> None:
        second_app = create_app()
        first_client = self.client
        second_client = TestClient(second_app)
        try:
            response = first_client.post(
                action_url(self.first_store_order, "accept")
            )
            self.assertEqual(response.status_code, 200, response.text)

            second_store_id = second_app.state.stores[0].store_id
            second_response = second_client.get(
                f"/shopkeeper/stores/{second_store_id}/orders"
            )
            self.assertEqual(second_response.status_code, 200)
            self.assertEqual(second_response.json(), [])
            self.assertEqual(second_app.state.reservations, [])
            self.assertEqual(
                second_app.state.customer_order_registry.list_orders(),
                [],
            )
            self.assertEqual(len(self.application.state.reservations), 1)
        finally:
            second_client.close()


class ShopkeeperStaticPageTests(unittest.TestCase):
    def test_shopkeeper_page_and_assets_are_served(self) -> None:
        with TestClient(create_app()) as client:
            page = client.get("/shopkeeper/")
            stylesheet = client.get("/shopkeeper/styles.css")
            script = client.get("/shopkeeper/app.js")

        self.assertEqual(page.status_code, 200)
        self.assertIn("Store selection is for this demonstration only", page.text)
        self.assertEqual(stylesheet.status_code, 200)
        self.assertIn("text/css", stylesheet.headers["content-type"])
        self.assertEqual(script.status_code, 200)
        self.assertIn("javascript", script.headers["content-type"])
