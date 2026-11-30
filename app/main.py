
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from app.allocation import allocate_order
from app.availability import (
    calculate_inventory_quantities,
    validate_reservation_ledger,
)
from app.order_parser import parse_order
from app.order_service import (
    accept_store_order,
    confirm_store_order_collection,
    create_customer_order,
    derive_customer_order_status,
    get_customer_order_tracking,
    transition_store_order,
)
from app.order_store import CustomerOrderRegistry
from app.sample_data import SAMPLE_INVENTORY, SAMPLE_STORES
from app.schemas import (
    CustomerOrder,
    CustomerOrderTrackingResponse,
    Order,
    OrderPreviewRequest,
    OrderSubmissionConflictResponse,
    OrderSubmissionRequest,
    OrderSubmissionResponse,
    ShopkeeperInventoryQuantityUpdateRequest,
    ShopkeeperInventoryResponse,
    ShopkeeperStoreOrderResponse,
    ShopkeeperStoreResponse,
    StoreOrder,
    StoreOrderStatus,
    StoreOrderTrackingResponse,
    order_from_parse_result,
)
from app.store_models import Inventory


def create_app() -> FastAPI:
    """Create a FastAPI application with its own in-memory order registry."""
    application = FastAPI(
        title="LocalVoice API",
        description="Voice-first neighbourhood commerce platform",
        version="0.1.0",
    )
    application.state.customer_order_registry = CustomerOrderRegistry()
    application.state.stores = [
        store.model_copy(deep=True) for store in SAMPLE_STORES
    ]
    application.state.inventory_records = [
        inventory.model_copy(deep=True)
        for inventory in SAMPLE_INVENTORY
    ]
    application.state.reservations = []

    @application.get("/")
    def read_root():
        return {
            "application": "LocalVoice",
            "message": "Welcome to LocalVoice!",
            "status": "running",
        }

    @application.get("/health")
    def health_check():
        return {"status": "healthy"}

    @application.get(
        "/orders/{order_id}/tracking",
        response_model=CustomerOrderTrackingResponse,
    )
    def track_customer_order(
        order_id: UUID,
        request: Request,
    ) -> CustomerOrderTrackingResponse:
        """Return the public tracking snapshot for one customer order."""
        registry = request.app.state.customer_order_registry
        tracking_result = get_customer_order_tracking(
            registry.list_orders(),
            order_id,
        )
        if tracking_result is None:
            raise HTTPException(
                status_code=404,
                detail="Customer order not found.",
            )

        customer_order = tracking_result.customer_order
        return CustomerOrderTrackingResponse(
            order_id=customer_order.order_id,
            customer_order_status=tracking_result.customer_order_status,
            store_orders=[
                StoreOrderTrackingResponse(
                    store_order_id=store_order.store_order_id,
                    store_name=store_order.store_name,
                    store_address=store_order.store_address,
                    status=store_order.status,
                    assigned_items=store_order.assigned_items,
                )
                for store_order in customer_order.store_orders
            ],
        )

    @application.post(
        "/orders/{order_id}/store-orders/{store_order_id}/collect",
        response_model=CustomerOrderTrackingResponse,
    )
    def collect_customer_store_order(
        order_id: UUID,
        store_order_id: UUID,
        request: Request,
    ) -> CustomerOrderTrackingResponse:
        """Confirm collection of one ready store order."""
        registry = request.app.state.customer_order_registry
        tracking_result = get_customer_order_tracking(
            registry.list_orders(),
            order_id,
        )
        if tracking_result is None:
            raise HTTPException(
                status_code=404,
                detail="Customer order not found.",
            )

        customer_order = tracking_result.customer_order
        store_order = next(
            (
                candidate
                for candidate in customer_order.store_orders
                if candidate.store_order_id == store_order_id
            ),
            None,
        )
        if store_order is None:
            raise HTTPException(
                status_code=404,
                detail="Store order not found for this customer order.",
            )
        if store_order.status not in {"ready_for_pickup", "collected"}:
            raise HTTPException(
                status_code=409,
                detail="Only ready_for_pickup store orders can be collected.",
            )

        try:
            collection_result = confirm_store_order_collection(
                customer_order,
                store_order_id,
                request.app.state.inventory_records,
                request.app.state.reservations,
            )
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

        updated_customer_order = collection_result.updated_customer_order
        response = CustomerOrderTrackingResponse(
            order_id=updated_customer_order.order_id,
            customer_order_status=collection_result.customer_order_status,
            store_orders=[
                StoreOrderTrackingResponse(
                    store_order_id=updated_store_order.store_order_id,
                    store_name=updated_store_order.store_name,
                    store_address=updated_store_order.store_address,
                    status=updated_store_order.status,
                    assigned_items=updated_store_order.assigned_items,
                )
                for updated_store_order in updated_customer_order.store_orders
            ],
        )

        registry.replace(updated_customer_order)
        request.app.state.inventory_records = (
            collection_result.updated_inventories
        )
        request.app.state.reservations = collection_result.updated_reservations
        return response

    @application.post(
        "/orders",
        status_code=201,
        response_model=OrderSubmissionResponse,
        responses={409: {"model": OrderSubmissionConflictResponse}},
    )
    def submit_order(
        submission: OrderSubmissionRequest,
        request: Request,
    ) -> OrderSubmissionResponse | JSONResponse:
        """Allocate a reviewed order and register its customer-facing snapshot."""
        stores = request.app.state.stores
        inventory_records = request.app.state.inventory_records
        allocation_result = allocate_order(
            submission.order,
            submission.customer_location,
            stores,
            inventory_records,
        )
        if not allocation_result.store_allocations:
            conflict_response = OrderSubmissionConflictResponse(
                message="No requested items could be assigned to any store.",
                unfulfilled_items=allocation_result.unfulfilled_items,
            )
            return JSONResponse(
                status_code=409,
                content=conflict_response.model_dump(mode="json"),
            )

        customer_order = create_customer_order(
            submission.order,
            submission.customer_location,
            allocation_result,
            stores,
        )
        response = OrderSubmissionResponse(
            order_id=customer_order.order_id,
            customer_order_status=derive_customer_order_status(
                customer_order.store_orders
            ),
            store_orders=[
                StoreOrderTrackingResponse(
                    store_order_id=store_order.store_order_id,
                    store_name=store_order.store_name,
                    store_address=store_order.store_address,
                    status=store_order.status,
                    assigned_items=store_order.assigned_items,
                )
                for store_order in customer_order.store_orders
            ],
            unfulfilled_items=customer_order.unfulfilled_items,
        )
        request.app.state.customer_order_registry.register(customer_order)
        return response

    @application.post("/orders/preview", response_model=Order)
    def preview_order(request: OrderPreviewRequest) -> Order:
        """Parse and validate a customer's order preview."""
        parse_result = parse_order(request.text)

        try:
            return order_from_parse_result(parse_result)
        except (ValueError, ValidationError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from None

    def require_shopkeeper_store(request: Request, store_id: UUID):
        store = next(
            (
                candidate
                for candidate in request.app.state.stores
                if candidate.store_id == store_id and candidate.is_active
            ),
            None,
        )
        if store is None:
            raise HTTPException(status_code=404, detail="Store not found.")
        return store

    def shopkeeper_inventory_response(
        request: Request,
        inventory: Inventory,
    ) -> ShopkeeperInventoryResponse:
        try:
            quantities = calculate_inventory_quantities(
                inventory,
                request.app.state.reservations,
            )
        except (TypeError, ValueError) as error:
            raise HTTPException(
                status_code=409,
                detail=f"Inventory reservation state is invalid: {error}",
            ) from None

        return ShopkeeperInventoryResponse(
            inventory_id=inventory.inventory_id,
            store_id=inventory.store_id,
            product=inventory.product,
            unit=inventory.unit,
            physical_quantity=quantities.on_hand_quantity,
            reserved_quantity=quantities.reserved_quantity,
            available_quantity=quantities.available_quantity,
            availability_status=inventory.availability_status,
        )

    def find_shopkeeper_store_order(
        request: Request,
        store_id: UUID,
        store_order_id: UUID,
    ) -> tuple[CustomerOrder, StoreOrder]:
        matches: list[tuple[CustomerOrder, StoreOrder]] = []
        for snapshot in request.app.state.customer_order_registry.list_orders():
            customer_order = CustomerOrder.model_validate(snapshot.model_dump())
            for store_order in customer_order.store_orders:
                if (
                    store_order.store_id == store_id
                    and store_order.store_order_id == store_order_id
                ):
                    matches.append((customer_order, store_order))

        if not matches:
            raise HTTPException(
                status_code=404,
                detail="Store order not found for this store.",
            )
        if len(matches) > 1:
            raise HTTPException(
                status_code=409,
                detail="Store order ID is ambiguous across customer orders.",
            )
        return matches[0]

    def shopkeeper_order_response(
        customer_order: CustomerOrder,
        store_order: StoreOrder,
    ) -> ShopkeeperStoreOrderResponse:
        return ShopkeeperStoreOrderResponse(
            customer_order_id=customer_order.order_id,
            customer_order_status=derive_customer_order_status(
                customer_order.store_orders
            ),
            store_order_id=store_order.store_order_id,
            store_name=store_order.store_name,
            store_address=store_order.store_address,
            status=store_order.status,
            assigned_items=store_order.assigned_items,
        )

    def change_shopkeeper_store_order(
        request: Request,
        store_id: UUID,
        store_order_id: UUID,
        new_status: StoreOrderStatus,
    ) -> ShopkeeperStoreOrderResponse:
        require_shopkeeper_store(request, store_id)
        customer_order, store_order = find_shopkeeper_store_order(
            request,
            store_id,
            store_order_id,
        )

        try:
            reservations = validate_reservation_ledger(
                request.app.state.reservations
            )
        except (TypeError, ValueError) as error:
            raise HTTPException(
                status_code=409,
                detail=f"Reservation state is invalid: {error}",
            ) from None

        matching_reservations = [
            reservation
            for reservation in reservations
            if reservation.store_order_id == store_order_id
        ]
        updated_reservations = None

        if new_status == "accepted":
            try:
                acceptance_result = accept_store_order(
                    store_order,
                    request.app.state.inventory_records,
                    reservations,
                )
            except ValueError as error:
                raise HTTPException(
                    status_code=409,
                    detail=f"Store order could not be accepted: {error}",
                ) from None
            updated_store_order = acceptance_result.accepted_store_order
            updated_reservations = [
                *reservations,
                acceptance_result.reservation,
            ]
            try:
                validate_reservation_ledger(updated_reservations)
            except (TypeError, ValueError) as error:
                raise HTTPException(
                    status_code=409,
                    detail=f"Reservation state is invalid: {error}",
                ) from None
        else:
            if new_status == "rejected" and matching_reservations:
                raise HTTPException(
                    status_code=409,
                    detail="A pending store order cannot have a reservation.",
                )
            if new_status in {"preparing", "ready_for_pickup"} and (
                len(matching_reservations) != 1
                or matching_reservations[0].status != "active"
            ):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"A {new_status} transition requires one active "
                        "reservation."
                    ),
                )
            try:
                updated_store_order = transition_store_order(
                    store_order,
                    new_status,
                )
            except ValueError as error:
                raise HTTPException(
                    status_code=409,
                    detail=str(error),
                ) from None

        updated_order_data = customer_order.model_dump()
        updated_order_data["store_orders"] = [
            (
                updated_store_order.model_dump()
                if current.store_order_id == store_order_id
                else current.model_dump()
            )
            for current in customer_order.store_orders
        ]
        updated_customer_order = CustomerOrder.model_validate(updated_order_data)
        response = shopkeeper_order_response(
            updated_customer_order,
            updated_store_order,
        )

        registry = request.app.state.customer_order_registry
        registry.replace(updated_customer_order)
        if updated_reservations is not None:
            request.app.state.reservations = updated_reservations
        return response

    @application.get(
        "/shopkeeper/stores",
        response_model=list[ShopkeeperStoreResponse],
    )
    def list_shopkeeper_stores(request: Request) -> list[ShopkeeperStoreResponse]:
        """Return active seeded stores available in the demo selector."""
        return [
            ShopkeeperStoreResponse(
                store_id=store.store_id,
                name=store.name,
                address=store.address,
                neighbourhood=store.neighbourhood,
            )
            for store in request.app.state.stores
            if store.is_active
        ]

    @application.get(
        "/shopkeeper/stores/{store_id}/inventory",
        response_model=list[ShopkeeperInventoryResponse],
    )
    def list_shopkeeper_store_inventory(
        store_id: UUID,
        request: Request,
    ) -> list[ShopkeeperInventoryResponse]:
        """List physical and reserved stock for the requested demo store."""
        require_shopkeeper_store(request, store_id)
        return [
            shopkeeper_inventory_response(request, inventory)
            for inventory in request.app.state.inventory_records
            if inventory.store_id == store_id
        ]

    @application.patch(
        "/shopkeeper/stores/{store_id}/inventory/{inventory_id}",
        response_model=ShopkeeperInventoryResponse,
    )
    def update_shopkeeper_inventory(
        store_id: UUID,
        inventory_id: UUID,
        update: ShopkeeperInventoryQuantityUpdateRequest,
        request: Request,
    ) -> ShopkeeperInventoryResponse:
        """Update physical stock without changing status or reservations."""
        require_shopkeeper_store(request, store_id)
        inventory_records = request.app.state.inventory_records
        inventory_index = next(
            (
                index
                for index, inventory in enumerate(inventory_records)
                if inventory.store_id == store_id
                and inventory.inventory_id == inventory_id
            ),
            None,
        )
        if inventory_index is None:
            raise HTTPException(
                status_code=404,
                detail="Inventory record not found for this store.",
            )

        current_inventory = inventory_records[inventory_index]
        current_quantities = shopkeeper_inventory_response(
            request,
            current_inventory,
        )
        if update.physical_quantity < current_quantities.reserved_quantity:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Physical quantity cannot be lower than active reserved "
                    f"quantity ({current_quantities.reserved_quantity:g})."
                ),
            )
        if (
            update.physical_quantity == 0
            and current_inventory.availability_status == "available"
        ):
            raise HTTPException(
                status_code=409,
                detail=(
                    "An available inventory record must keep a positive "
                    "physical quantity."
                ),
            )

        updated_data = current_inventory.model_dump()
        updated_data["quantity"] = update.physical_quantity
        try:
            updated_inventory = Inventory.model_validate(updated_data)
        except ValidationError as error:
            raise HTTPException(
                status_code=409,
                detail=f"Inventory update is invalid: {error}",
            ) from None

        response = shopkeeper_inventory_response(request, updated_inventory)
        updated_records = list(inventory_records)
        updated_records[inventory_index] = updated_inventory
        request.app.state.inventory_records = updated_records
        return response

    @application.get(
        "/shopkeeper/stores/{store_id}/orders",
        response_model=list[ShopkeeperStoreOrderResponse],
    )
    def list_shopkeeper_store_orders(
        store_id: UUID,
        request: Request,
    ) -> list[ShopkeeperStoreOrderResponse]:
        """List pending and active orders assigned to the selected store."""
        require_shopkeeper_store(request, store_id)
        visible_statuses = {
            "pending_acceptance",
            "accepted",
            "preparing",
            "ready_for_pickup",
        }
        responses: list[ShopkeeperStoreOrderResponse] = []
        for snapshot in request.app.state.customer_order_registry.list_orders():
            customer_order = CustomerOrder.model_validate(snapshot.model_dump())
            customer_order_status = derive_customer_order_status(
                customer_order.store_orders
            )
            for store_order in customer_order.store_orders:
                if (
                    store_order.store_id == store_id
                    and store_order.status in visible_statuses
                ):
                    responses.append(
                        ShopkeeperStoreOrderResponse(
                            customer_order_id=customer_order.order_id,
                            customer_order_status=customer_order_status,
                            store_order_id=store_order.store_order_id,
                            store_name=store_order.store_name,
                            store_address=store_order.store_address,
                            status=store_order.status,
                            assigned_items=store_order.assigned_items,
                        )
                    )
        return responses

    @application.post(
        "/shopkeeper/stores/{store_id}/orders/{store_order_id}/accept",
        response_model=ShopkeeperStoreOrderResponse,
    )
    def accept_shopkeeper_store_order(
        store_id: UUID,
        store_order_id: UUID,
        request: Request,
    ) -> ShopkeeperStoreOrderResponse:
        """Accept a pending store order and create its active reservation."""
        return change_shopkeeper_store_order(
            request,
            store_id,
            store_order_id,
            "accepted",
        )

    @application.post(
        "/shopkeeper/stores/{store_id}/orders/{store_order_id}/reject",
        response_model=ShopkeeperStoreOrderResponse,
    )
    def reject_shopkeeper_store_order(
        store_id: UUID,
        store_order_id: UUID,
        request: Request,
    ) -> ShopkeeperStoreOrderResponse:
        """Reject a pending store order without reserving inventory."""
        return change_shopkeeper_store_order(
            request,
            store_id,
            store_order_id,
            "rejected",
        )

    @application.post(
        "/shopkeeper/stores/{store_id}/orders/{store_order_id}/preparing",
        response_model=ShopkeeperStoreOrderResponse,
    )
    def start_preparing_shopkeeper_store_order(
        store_id: UUID,
        store_order_id: UUID,
        request: Request,
    ) -> ShopkeeperStoreOrderResponse:
        """Move an accepted store order to preparing."""
        return change_shopkeeper_store_order(
            request,
            store_id,
            store_order_id,
            "preparing",
        )

    @application.post(
        "/shopkeeper/stores/{store_id}/orders/{store_order_id}/ready-for-pickup",
        response_model=ShopkeeperStoreOrderResponse,
    )
    def mark_shopkeeper_store_order_ready(
        store_id: UUID,
        store_order_id: UUID,
        request: Request,
    ) -> ShopkeeperStoreOrderResponse:
        """Move a preparing store order to ready for pickup."""
        return change_shopkeeper_store_order(
            request,
            store_id,
            store_order_id,
            "ready_for_pickup",
        )

    static_directory = Path(__file__).resolve().parent / "static"
    application.mount(
        "/customer",
        StaticFiles(directory=static_directory, html=True),
        name="customer",
    )
    shopkeeper_static_directory = static_directory / "shopkeeper"
    application.mount(
        "/shopkeeper",
        StaticFiles(directory=shopkeeper_static_directory, html=True),
        name="shopkeeper-ui",
    )

    return application


app = create_app()
