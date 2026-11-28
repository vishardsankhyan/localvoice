import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app, create_app
from app.order_service import confirm_store_order_collection
from app.order_store import CustomerOrderRegistry
from app.sample_data import SAMPLE_INVENTORY, SAMPLE_STORES
from app.schemas import (
    CustomerLocation,
    CustomerOrder,
    InventoryReservationLine,
    OrderItem,
    OrderLineReference,
    OrderPreviewRequest,
    StoreOrder,
    StoreOrderReservation,
    StoreOrderStatus,
)
from app.store_models import Inventory


def make_customer_order(
    order_id: UUID | None = None,
    store_order_statuses: tuple[StoreOrderStatus, ...] = ("pending_acceptance",),
) -> CustomerOrder:
    customer_order_id = order_id if order_id is not None else uuid4()
    items = [
        OrderItem(product="milk", quantity=2, unit="litre"),
        OrderItem(product="bread", quantity=1, unit="packet"),
    ][:len(store_order_statuses)]
    store_orders = [
        StoreOrder(
            customer_order_id=customer_order_id,
            store_id=uuid4(),
            store_name=f"API Test Store {line_number}",
            store_address=f"{line_number} Test Road",
            assigned_items=[
                OrderLineReference(line_number=line_number, item=item),
            ],
            status=status,
        )
        for line_number, (item, status) in enumerate(
            zip(items, store_order_statuses),
            start=1,
        )
    ]
    return CustomerOrder(
        order_id=customer_order_id,
        customer_location=CustomerLocation(latitude=0, longitude=0),
        requested_items=items,
        store_orders=store_orders,
    )


def make_collection_state(
    store_order_statuses: tuple[StoreOrderStatus, StoreOrderStatus] = (
        "ready_for_pickup",
        "ready_for_pickup",
    ),
) -> tuple[
    CustomerOrder,
    list[Inventory],
    list[StoreOrderReservation],
]:
    customer_order = make_customer_order(
        store_order_statuses=store_order_statuses,
    )
    inventories: list[Inventory] = []
    reservations: list[StoreOrderReservation] = []
    for store_order in customer_order.store_orders:
        assigned_item = store_order.assigned_items[0]
        inventory = Inventory(
            store_id=store_order.store_id,
            product=assigned_item.item.product,
            quantity=assigned_item.item.quantity + 5,
            unit=assigned_item.item.unit,
            availability_status="available",
        )
        inventories.append(inventory)
        reservations.append(
            StoreOrderReservation(
                store_order_id=store_order.store_order_id,
                reservation_lines=[
                    InventoryReservationLine(
                        inventory_id=inventory.inventory_id,
                        line_number=assigned_item.line_number,
                        quantity=assigned_item.item.quantity,
                    )
                ],
                status="active",
            )
        )
    return customer_order, inventories, reservations


def register_collection_state(
    application: FastAPI,
    store_order_statuses: tuple[StoreOrderStatus, StoreOrderStatus] = (
        "ready_for_pickup",
        "ready_for_pickup",
    ),
) -> CustomerOrder:
    customer_order, inventories, reservations = make_collection_state(
        store_order_statuses
    )
    application.state.customer_order_registry.register(customer_order)
    application.state.inventory_records = inventories
    application.state.reservations = reservations
    return customer_order


def make_submission_payload(
    items: list[dict[str, object]],
    latitude: float = 28.6139,
    longitude: float = 77.2090,
) -> dict[str, object]:
    return {
        "order": {"items": items},
        "customer_location": {
            "latitude": latitude,
            "longitude": longitude,
        },
    }


class AppFactoryTests(unittest.TestCase):
    def test_create_app_returns_a_working_fastapi_application(self) -> None:
        application = create_app()

        self.assertIsInstance(application, FastAPI)
        with TestClient(application) as client:
            self.assertEqual(
                client.get("/").json(),
                {
                    "application": "LocalVoice",
                    "message": "Welcome to LocalVoice!",
                    "status": "running",
                },
            )
            self.assertEqual(
                client.get("/health").json(),
                {"status": "healthy"},
            )
            preview_response = client.post(
                "/orders/preview",
                json={"text": "2 litre doodh"},
            )
        self.assertEqual(preview_response.status_code, 200)

    def test_each_app_instance_has_a_distinct_registry(self) -> None:
        first_app = create_app()
        second_app = create_app()

        first_registry = first_app.state.customer_order_registry
        second_registry = second_app.state.customer_order_registry
        self.assertIsInstance(first_registry, CustomerOrderRegistry)
        self.assertIsInstance(second_registry, CustomerOrderRegistry)
        self.assertIsNot(first_registry, second_registry)

    def test_create_app_initializes_all_runtime_state(self) -> None:
        application = create_app()

        self.assertIsInstance(
            application.state.customer_order_registry,
            CustomerOrderRegistry,
        )
        self.assertIsInstance(application.state.stores, list)
        self.assertIsInstance(application.state.inventory_records, list)
        self.assertIsInstance(application.state.reservations, list)
        self.assertEqual(
            [store.store_id for store in application.state.stores],
            [store.store_id for store in SAMPLE_STORES],
        )
        self.assertEqual(
            [inventory.inventory_id for inventory in application.state.inventory_records],
            [inventory.inventory_id for inventory in SAMPLE_INVENTORY],
        )
        self.assertEqual(application.state.reservations, [])

    def test_apps_receive_independent_seed_records_and_ledgers(self) -> None:
        first_app = create_app()
        second_app = create_app()

        self.assertIsNot(first_app.state.stores, second_app.state.stores)
        self.assertIsNot(
            first_app.state.inventory_records,
            second_app.state.inventory_records,
        )
        self.assertIsNot(first_app.state.reservations, second_app.state.reservations)
        for first_store, second_store in zip(
            first_app.state.stores,
            second_app.state.stores,
        ):
            self.assertIsNot(first_store, second_store)
        for application in (first_app, second_app):
            for store, sample_store in zip(
                application.state.stores,
                SAMPLE_STORES,
            ):
                self.assertIsNot(store, sample_store)
        for first_inventory, second_inventory in zip(
            first_app.state.inventory_records,
            second_app.state.inventory_records,
        ):
            self.assertIsNot(first_inventory, second_inventory)
        for application in (first_app, second_app):
            for inventory, sample_inventory in zip(
                application.state.inventory_records,
                SAMPLE_INVENTORY,
            ):
                self.assertIsNot(inventory, sample_inventory)

    def test_mutating_one_apps_inventory_does_not_affect_other_apps_or_seeds(
        self,
    ) -> None:
        first_app = create_app()
        second_app = create_app()
        original_quantity = SAMPLE_INVENTORY[0].quantity

        first_app.state.inventory_records[0].quantity = 99

        self.assertEqual(
            second_app.state.inventory_records[0].quantity,
            original_quantity,
        )
        self.assertEqual(SAMPLE_INVENTORY[0].quantity, original_quantity)

    def test_inventory_store_ids_reference_stores_in_each_app(self) -> None:
        for application in (create_app(), create_app()):
            store_ids = {
                store.store_id for store in application.state.stores
            }

            self.assertTrue(application.state.inventory_records)
            self.assertTrue(
                all(
                    inventory.store_id in store_ids
                    for inventory in application.state.inventory_records
                )
            )

    def test_registered_orders_are_isolated_between_app_instances(self) -> None:
        first_app = create_app()
        second_app = create_app()
        order = make_customer_order()

        first_app.state.customer_order_registry.register(order)

        self.assertEqual(
            first_app.state.customer_order_registry.list_orders(),
            [order],
        )
        self.assertEqual(
            second_app.state.customer_order_registry.list_orders(),
            [],
        )

    def test_exported_app_has_its_own_initialized_registry(self) -> None:
        exported_registry = app.state.customer_order_registry

        self.assertIsInstance(exported_registry, CustomerOrderRegistry)
        self.assertIsNot(
            exported_registry,
            create_app().state.customer_order_registry,
        )


class CustomerOrderTrackingApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.application = create_app()
        self.client = TestClient(self.application)

    def test_registered_order_returns_public_tracking_snapshot(self) -> None:
        order = make_customer_order(
            store_order_statuses=("preparing", "ready_for_pickup"),
        )
        self.application.state.customer_order_registry.register(order)

        response = self.client.get(f"/orders/{order.order_id}/tracking")

        self.assertEqual(response.status_code, 200)
        tracking = response.json()
        self.assertEqual(
            tracking,
            {
                "order_id": str(order.order_id),
                "customer_order_status": "partially_ready",
                "store_orders": [
                    {
                        "store_order_id": str(store_order.store_order_id),
                        "store_name": store_order.store_name,
                        "store_address": store_order.store_address,
                        "status": store_order.status,
                        "assigned_items": [
                            {
                                "line_number": line.line_number,
                                "item": {
                                    "product": line.item.product,
                                    "quantity": line.item.quantity,
                                    "unit": line.item.unit,
                                },
                            }
                            for line in store_order.assigned_items
                        ],
                    }
                    for store_order in order.store_orders
                ],
            },
        )
        self.assertNotIn("customer_location", tracking)
        self.assertNotIn("inventory", tracking)
        self.assertNotIn("reservations", tracking)
        for store_order in tracking["store_orders"]:
            self.assertNotIn("customer_order_id", store_order)
            self.assertNotIn("store_id", store_order)
            self.assertNotIn("created_at", store_order)

    def test_unknown_order_returns_404(self) -> None:
        response = self.client.get(f"/orders/{uuid4()}/tracking")

        self.assertEqual(response.status_code, 404)

    def test_malformed_order_uuid_returns_422(self) -> None:
        response = self.client.get("/orders/not-a-uuid/tracking")

        self.assertEqual(response.status_code, 422)

    def test_orders_are_isolated_between_app_instances(self) -> None:
        first_app = create_app()
        second_app = create_app()
        order = make_customer_order()
        first_app.state.customer_order_registry.register(order)

        with TestClient(first_app) as first_client, TestClient(
            second_app
        ) as second_client:
            first_response = first_client.get(
                f"/orders/{order.order_id}/tracking"
            )
            second_response = second_client.get(
                f"/orders/{order.order_id}/tracking"
            )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 404)

    def test_inconsistent_registered_order_fails_explicitly(self) -> None:
        order = make_customer_order()
        registry = self.application.state.customer_order_registry
        registry.register(order)
        registry._orders[order.order_id].store_orders[0].customer_order_id = (
            uuid4()
        )

        with self.assertRaises(ValidationError):
            self.client.get(f"/orders/{order.order_id}/tracking")

    def test_tracking_reflects_collection_service_updates(self) -> None:
        customer_order, inventories, reservations = make_collection_state()
        registry = self.application.state.customer_order_registry
        registry.register(customer_order)
        first_store_order_id = customer_order.store_orders[0].store_order_id
        second_store_order_id = customer_order.store_orders[1].store_order_id

        initial_response = self.client.get(
            f"/orders/{customer_order.order_id}/tracking"
        )
        self.assertEqual(initial_response.status_code, 200)
        self.assertEqual(
            initial_response.json()["customer_order_status"],
            "ready_for_pickup",
        )
        self.assertEqual(
            [order["status"] for order in initial_response.json()["store_orders"]],
            ["ready_for_pickup", "ready_for_pickup"],
        )

        first_collection = confirm_store_order_collection(
            customer_order,
            first_store_order_id,
            inventories,
            reservations,
        )
        registry.replace(first_collection.updated_customer_order)
        inventories = first_collection.updated_inventories
        reservations = first_collection.updated_reservations

        partial_response = self.client.get(
            f"/orders/{customer_order.order_id}/tracking"
        )
        self.assertEqual(partial_response.status_code, 200)
        self.assertEqual(
            partial_response.json()["customer_order_status"],
            "partially_collected",
        )
        self.assertEqual(
            [order["status"] for order in partial_response.json()["store_orders"]],
            ["collected", "ready_for_pickup"],
        )
        self.assertEqual(
            [inventory.quantity for inventory in inventories],
            [5, 6],
        )
        self.assertEqual(
            [reservation.status for reservation in reservations],
            ["consumed", "active"],
        )

        repeated_collection = confirm_store_order_collection(
            first_collection.updated_customer_order,
            first_store_order_id,
            inventories,
            reservations,
        )
        registry.replace(repeated_collection.updated_customer_order)
        inventories = repeated_collection.updated_inventories
        reservations = repeated_collection.updated_reservations
        self.assertEqual(
            [inventory.quantity for inventory in inventories],
            [5, 6],
        )
        self.assertEqual(
            [reservation.status for reservation in reservations],
            ["consumed", "active"],
        )

        final_collection = confirm_store_order_collection(
            repeated_collection.updated_customer_order,
            second_store_order_id,
            inventories,
            reservations,
        )
        registry.replace(final_collection.updated_customer_order)
        inventories = final_collection.updated_inventories
        reservations = final_collection.updated_reservations

        completed_response = self.client.get(
            f"/orders/{customer_order.order_id}/tracking"
        )
        self.assertEqual(completed_response.status_code, 200)
        self.assertEqual(
            completed_response.json()["customer_order_status"],
            "completed",
        )
        self.assertEqual(
            [order["status"] for order in completed_response.json()["store_orders"]],
            ["collected", "collected"],
        )
        self.assertEqual(
            [inventory.quantity for inventory in inventories],
            [5, 5],
        )
        self.assertEqual(
            [reservation.status for reservation in reservations],
            ["consumed", "consumed"],
        )

    def test_failed_collection_preserves_registered_tracking_snapshot(self) -> None:
        customer_order, inventories, reservations = make_collection_state()
        registry = self.application.state.customer_order_registry
        registry.register(customer_order)
        target_store_order_id = customer_order.store_orders[0].store_order_id

        initial_response = self.client.get(
            f"/orders/{customer_order.order_id}/tracking"
        )
        self.assertEqual(initial_response.status_code, 200)
        initial_tracking = initial_response.json()
        registry_snapshot_before = registry.list_orders()[0].model_dump(
            mode="json"
        )

        reservations = [
            reservation
            for reservation in reservations
            if reservation.store_order_id != target_store_order_id
        ]
        inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in inventories
        ]
        reservations_before = [
            reservation.model_dump(mode="json")
            for reservation in reservations
        ]

        with self.assertRaisesRegex(ValueError, "exactly one reservation"):
            confirm_store_order_collection(
                registry.list_orders()[0],
                target_store_order_id,
                inventories,
                reservations,
            )

        self.assertEqual(
            registry.list_orders()[0].model_dump(mode="json"),
            registry_snapshot_before,
        )
        subsequent_response = self.client.get(
            f"/orders/{customer_order.order_id}/tracking"
        )
        self.assertEqual(subsequent_response.status_code, 200)
        self.assertEqual(subsequent_response.json(), initial_tracking)
        self.assertEqual(
            [inventory.model_dump(mode="json") for inventory in inventories],
            inventories_before,
        )
        self.assertEqual(
            [reservation.model_dump(mode="json") for reservation in reservations],
            reservations_before,
        )


class OrderSubmissionApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.application = create_app()
        self.client = TestClient(self.application)

    def test_successful_single_store_submission(self) -> None:
        response = self.client.post(
            "/orders",
            json=make_submission_payload(
                [{"product": "milk", "quantity": 2, "unit": "litre"}]
            ),
        )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["customer_order_status"], "pending_acceptance")
        self.assertEqual(len(body["store_orders"]), 1)
        self.assertEqual(body["store_orders"][0]["store_name"], "Sharma Kirana")
        self.assertEqual(
            body["store_orders"][0]["assigned_items"][0]["item"]["product"],
            "milk",
        )
        self.assertEqual(body["unfulfilled_items"], [])

    def test_successful_multi_store_submission(self) -> None:
        response = self.client.post(
            "/orders",
            json=make_submission_payload(
                [
                    {"product": "milk", "quantity": 2, "unit": "litre"},
                    {"product": "rice", "quantity": 1, "unit": "kg"},
                ]
            ),
        )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(len(body["store_orders"]), 2)
        self.assertEqual(
            {
                line["item"]["product"]: store_order["store_name"]
                for store_order in body["store_orders"]
                for line in store_order["assigned_items"]
            },
            {
                "milk": "Sharma Kirana",
                "rice": "Gupta General Store",
            },
        )

    def test_partial_allocation_returns_unfulfilled_items(self) -> None:
        response = self.client.post(
            "/orders",
            json=make_submission_payload(
                [
                    {"product": "milk", "quantity": 2, "unit": "litre"},
                    {"product": "eggs", "quantity": 1, "unit": "dozen"},
                ]
            ),
        )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(len(body["store_orders"]), 1)
        self.assertEqual(
            body["unfulfilled_items"][0]["order_line"]["item"]["product"],
            "eggs",
        )
        self.assertTrue(body["unfulfilled_items"][0]["reason"])
        self.assertEqual(
            len(self.application.state.customer_order_registry.list_orders()),
            1,
        )

    def test_zero_allocation_returns_409_without_registering_order(self) -> None:
        response = self.client.post(
            "/orders",
            json=make_submission_payload(
                [{"product": "eggs", "quantity": 1, "unit": "dozen"}]
            ),
        )

        self.assertEqual(response.status_code, 409)
        body = response.json()
        self.assertIn("message", body)
        self.assertEqual(
            body["unfulfilled_items"][0]["order_line"]["item"]["product"],
            "eggs",
        )
        self.assertNotIn("order_id", body)
        self.assertEqual(
            self.application.state.customer_order_registry.list_orders(),
            [],
        )

    def test_invalid_order_returns_422(self) -> None:
        response = self.client.post(
            "/orders",
            json=make_submission_payload([]),
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            self.application.state.customer_order_registry.list_orders(),
            [],
        )

    def test_invalid_customer_location_returns_422(self) -> None:
        response = self.client.post(
            "/orders",
            json=make_submission_payload(
                [{"product": "milk", "quantity": 2, "unit": "litre"}],
                latitude=91,
            ),
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            self.application.state.customer_order_registry.list_orders(),
            [],
        )

    def test_submission_does_not_change_inventory_or_reservations(self) -> None:
        inventories_before = [
            inventory.model_dump(mode="json")
            for inventory in self.application.state.inventory_records
        ]

        response = self.client.post(
            "/orders",
            json=make_submission_payload(
                [
                    {"product": "milk", "quantity": 2, "unit": "litre"},
                    {"product": "rice", "quantity": 1, "unit": "kg"},
                ]
            ),
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            [
                inventory.model_dump(mode="json")
                for inventory in self.application.state.inventory_records
            ],
            inventories_before,
        )
        self.assertEqual(self.application.state.reservations, [])

    def test_submitted_order_is_immediately_available_for_tracking(self) -> None:
        submission_response = self.client.post(
            "/orders",
            json=make_submission_payload(
                [{"product": "bread", "quantity": 1, "unit": "packet"}]
            ),
        )
        order_id = submission_response.json()["order_id"]

        tracking_response = self.client.get(f"/orders/{order_id}/tracking")

        self.assertEqual(submission_response.status_code, 201)
        self.assertEqual(tracking_response.status_code, 200)
        self.assertEqual(tracking_response.json()["order_id"], order_id)
        self.assertEqual(
            tracking_response.json()["customer_order_status"],
            submission_response.json()["customer_order_status"],
        )
        self.assertEqual(
            tracking_response.json()["store_orders"],
            submission_response.json()["store_orders"],
        )

    def test_submission_response_contains_only_customer_facing_fields(self) -> None:
        response = self.client.post(
            "/orders",
            json=make_submission_payload(
                [
                    {"product": "milk", "quantity": 2, "unit": "litre"},
                    {"product": "eggs", "quantity": 1, "unit": "dozen"},
                ]
            ),
        )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(
            set(body),
            {
                "order_id",
                "customer_order_status",
                "store_orders",
                "unfulfilled_items",
            },
        )
        self.assertNotIn("customer_location", body)
        self.assertNotIn("inventory", body)
        self.assertNotIn("reservations", body)
        for store_order in body["store_orders"]:
            self.assertEqual(
                set(store_order),
                {
                    "store_order_id",
                    "store_name",
                    "store_address",
                    "status",
                    "assigned_items",
                },
            )
        self.assertEqual(
            set(body["unfulfilled_items"][0]),
            {"order_line", "reason"},
        )

    def test_response_validation_failure_does_not_register_order(self) -> None:
        client = TestClient(self.application, raise_server_exceptions=False)
        with patch(
            "app.main.derive_customer_order_status",
            return_value="invalid_status",
        ):
            response = client.post(
                "/orders",
                json=make_submission_payload(
                    [{"product": "milk", "quantity": 2, "unit": "litre"}]
                ),
            )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            self.application.state.customer_order_registry.list_orders(),
            [],
        )

    def test_submission_and_state_are_independent_between_apps(self) -> None:
        first_app = create_app()
        second_app = create_app()
        first_quantity = first_app.state.inventory_records[0].quantity
        second_quantity = second_app.state.inventory_records[0].quantity

        with TestClient(first_app) as first_client, TestClient(
            second_app
        ) as second_client:
            submission_response = first_client.post(
                "/orders",
                json=make_submission_payload(
                    [{"product": "milk", "quantity": 2, "unit": "litre"}]
                ),
            )
            order_id = submission_response.json()["order_id"]
            second_tracking_response = second_client.get(
                f"/orders/{order_id}/tracking"
            )

        self.assertEqual(submission_response.status_code, 201)
        self.assertEqual(second_tracking_response.status_code, 404)
        self.assertEqual(
            len(first_app.state.customer_order_registry.list_orders()),
            1,
        )
        self.assertEqual(second_app.state.customer_order_registry.list_orders(), [])
        self.assertIsNot(
            first_app.state.inventory_records[0],
            second_app.state.inventory_records[0],
        )
        self.assertEqual(
            first_app.state.inventory_records[0].quantity,
            first_quantity,
        )
        self.assertEqual(
            second_app.state.inventory_records[0].quantity,
            second_quantity,
        )


class CustomerCollectionApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.application = create_app()
        self.client = TestClient(self.application)

    def tearDown(self) -> None:
        self.client.close()

    @staticmethod
    def collection_url(
        customer_order: CustomerOrder,
        store_order_id: UUID,
    ) -> str:
        return (
            f"/orders/{customer_order.order_id}/store-orders/"
            f"{store_order_id}/collect"
        )

    @staticmethod
    def state_snapshots(application: FastAPI) -> tuple[list[dict], ...]:
        return (
            [
                order.model_dump(mode="json")
                for order in application.state.customer_order_registry.list_orders()
            ],
            [
                inventory.model_dump(mode="json")
                for inventory in application.state.inventory_records
            ],
            [
                reservation.model_dump(mode="json")
                for reservation in application.state.reservations
            ],
        )

    def test_collection_updates_tracking_and_preserves_other_state(self) -> None:
        customer_order = register_collection_state(self.application)
        unrelated_inventory = Inventory(
            store_id=uuid4(),
            product="rice",
            quantity=5,
            unit="kg",
            availability_status="available",
        )
        unrelated_reservation = StoreOrderReservation(
            store_order_id=uuid4(),
            reservation_lines=[
                InventoryReservationLine(
                    inventory_id=unrelated_inventory.inventory_id,
                    line_number=1,
                    quantity=2,
                )
            ],
            status="active",
        )
        self.application.state.inventory_records.append(unrelated_inventory)
        self.application.state.reservations.append(unrelated_reservation)
        sibling_before = customer_order.store_orders[1].model_dump(mode="json")

        response = self.client.post(
            self.collection_url(
                customer_order,
                customer_order.store_orders[0].store_order_id,
            )
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(
            set(body),
            {"order_id", "customer_order_status", "store_orders"},
        )
        self.assertEqual(body["customer_order_status"], "partially_collected")
        self.assertEqual(
            [store_order["status"] for store_order in body["store_orders"]],
            ["collected", "ready_for_pickup"],
        )
        self.assertEqual(
            set(body["store_orders"][0]),
            {
                "store_order_id",
                "store_name",
                "store_address",
                "status",
                "assigned_items",
            },
        )
        self.assertNotIn("inventory", response.text)
        self.assertNotIn("reservations", response.text)
        self.assertEqual(
            self.application.state.customer_order_registry.list_orders()[
                0
            ].store_orders[1].model_dump(mode="json"),
            sibling_before,
        )
        self.assertEqual(
            [inventory.quantity for inventory in self.application.state.inventory_records],
            [5, 6, 5],
        )
        self.assertEqual(
            [reservation.status for reservation in self.application.state.reservations],
            ["consumed", "active", "active"],
        )
        self.assertEqual(
            self.application.state.reservations[2],
            unrelated_reservation,
        )

        tracking = self.client.get(
            f"/orders/{customer_order.order_id}/tracking"
        )
        self.assertEqual(tracking.status_code, 200)
        self.assertEqual(
            tracking.json()["customer_order_status"],
            "partially_collected",
        )

        final_response = self.client.post(
            self.collection_url(
                customer_order,
                customer_order.store_orders[1].store_order_id,
            )
        )
        self.assertEqual(final_response.status_code, 200, final_response.text)
        self.assertEqual(
            final_response.json()["customer_order_status"],
            "completed",
        )
        self.assertEqual(
            [inventory.quantity for inventory in self.application.state.inventory_records],
            [5, 5, 5],
        )
        self.assertEqual(
            [reservation.status for reservation in self.application.state.reservations],
            ["consumed", "consumed", "active"],
        )

    def test_repeated_collection_is_idempotent(self) -> None:
        customer_order = register_collection_state(self.application)
        url = self.collection_url(
            customer_order,
            customer_order.store_orders[0].store_order_id,
        )

        first_response = self.client.post(url)
        self.assertEqual(first_response.status_code, 200, first_response.text)
        after_first_collection = self.state_snapshots(self.application)

        repeated_response = self.client.post(url)

        self.assertEqual(repeated_response.status_code, 200, repeated_response.text)
        self.assertEqual(
            repeated_response.json()["customer_order_status"],
            "partially_collected",
        )
        self.assertEqual(
            self.state_snapshots(self.application),
            after_first_collection,
        )

    def test_non_ready_collection_returns_conflict_without_mutation(self) -> None:
        for status in ("pending_acceptance", "accepted", "preparing"):
            with self.subTest(status=status):
                application = create_app()
                customer_order = register_collection_state(
                    application,
                    (status, "ready_for_pickup"),
                )
                before = self.state_snapshots(application)

                with TestClient(application) as client:
                    response = client.post(
                        self.collection_url(
                            customer_order,
                            customer_order.store_orders[0].store_order_id,
                        )
                    )

                self.assertEqual(response.status_code, 409)
                self.assertEqual(self.state_snapshots(application), before)

    def test_unknown_order_child_and_invalid_uuid(self) -> None:
        customer_order = register_collection_state(self.application)
        before = self.state_snapshots(self.application)

        unknown_order = self.client.post(
            f"/orders/{uuid4()}/store-orders/"
            f"{customer_order.store_orders[0].store_order_id}/collect"
        )
        unknown_child = self.client.post(
            self.collection_url(customer_order, uuid4())
        )
        invalid_uuid = self.client.post(
            f"/orders/not-a-uuid/store-orders/"
            f"{customer_order.store_orders[0].store_order_id}/collect"
        )

        self.assertEqual(unknown_order.status_code, 404)
        self.assertEqual(unknown_child.status_code, 404)
        self.assertEqual(invalid_uuid.status_code, 422)
        self.assertEqual(self.state_snapshots(self.application), before)

    def test_reservation_conflict_preserves_application_state(self) -> None:
        customer_order = register_collection_state(self.application)
        target_store_order_id = customer_order.store_orders[0].store_order_id
        self.application.state.reservations = [
            reservation
            for reservation in self.application.state.reservations
            if reservation.store_order_id != target_store_order_id
        ]
        before = self.state_snapshots(self.application)

        response = self.client.post(
            self.collection_url(customer_order, target_store_order_id)
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.state_snapshots(self.application), before)


class OrderPreviewApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_root_and_health_routes_keep_existing_responses(self) -> None:
        root_response = self.client.get("/")
        health_response = self.client.get("/health")

        self.assertEqual(root_response.status_code, 200)
        self.assertEqual(
            root_response.json(),
            {
                "application": "LocalVoice",
                "message": "Welcome to LocalVoice!",
                "status": "running",
            },
        )
        self.assertEqual(health_response.status_code, 200)
        self.assertEqual(health_response.json(), {"status": "healthy"})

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