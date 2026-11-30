"""Pydantic models for validating parsed LocalVoice orders."""

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

from app.catalogue import find_product, validate_unit
from app.order_parser import OrderResult


class OrderItem(BaseModel):
    """One validated product and its requested quantity and unit."""

    product: str
    quantity: float = Field(gt=0, allow_inf_nan=False)
    unit: str

    @field_validator("product", mode="before")
    @classmethod
    def canonicalize_product(cls, value: Any) -> str:
        """Resolve product aliases to their canonical catalogue names."""
        if not isinstance(value, str):
            raise ValueError("Product name must be text.")

        canonical_name = find_product(value)
        if canonical_name is None:
            raise ValueError(f"Unknown product: {value.strip()!r}.")

        return canonical_name

    @field_validator("quantity", mode="before")
    @classmethod
    def reject_boolean_quantity(cls, value: Any) -> Any:
        """Reject bool explicitly because Python treats bool as a kind of int."""
        if isinstance(value, bool):
            raise ValueError("Quantity must be a number, not a Boolean.")
        return value

    @model_validator(mode="after")
    def validate_supported_unit(self) -> "OrderItem":
        """Require a canonical unit and confirm it is supported by the catalogue."""
        if self.unit != self.unit.strip().lower():
            raise ValueError(
                f"Unit {self.unit!r} must use its canonical lowercase spelling."
            )

        is_valid, message = validate_unit(self.product, self.unit)
        if not is_valid:
            raise ValueError(message)

        return self


class Order(BaseModel):
    """A validated order containing one or more items."""

    items: list[OrderItem] = Field(min_length=1)


class OrderPreviewRequest(BaseModel):
    """Customer text used to preview a parsed order."""

    text: str

    @field_validator("text")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        """Reject blank input without altering the customer's original text."""
        if not value.strip():
            raise ValueError("Text must not be empty.")
        return value


class CustomerLocation(BaseModel):
    """Validated customer coordinates used for allocation proximity."""

    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def reject_boolean_coordinates(cls, value: Any) -> Any:
        """Reject bool explicitly because Python treats bool as a number."""
        if isinstance(value, bool):
            raise ValueError("Coordinates must be numbers, not Booleans.")
        return value


class OrderSubmissionRequest(BaseModel):
    """A reviewed structured order and the customer's location."""

    order: Order
    customer_location: CustomerLocation


class OrderLineReference(BaseModel):
    """An original order item paired with its customer-facing line number."""

    line_number: int = Field(ge=1, strict=True)
    item: OrderItem


class InventoryReservationLine(BaseModel):
    """One order line reserved from a specific inventory record."""

    inventory_id: UUID
    line_number: int = Field(ge=1, strict=True)
    quantity: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("quantity", mode="before")
    @classmethod
    def reject_boolean_quantity(cls, value: Any) -> Any:
        """Reject bool explicitly because Python treats bool as a number."""
        if isinstance(value, bool):
            raise ValueError("Reservation quantity must be a number, not a Boolean.")
        return value


class StoreAllocation(BaseModel):
    """Provisional order lines grouped for one store."""

    store_id: UUID
    store_name: str
    assigned_items: list[OrderLineReference] = Field(min_length=1)

    @field_validator("store_name")
    @classmethod
    def reject_blank_store_name(cls, value: str) -> str:
        """Require a meaningful store name."""
        if not value.strip():
            raise ValueError("Store name must not be empty.")
        return value


class UnfulfilledItem(BaseModel):
    """An original order line that could not be assigned to a store."""

    order_line: OrderLineReference
    reason: str = Field(min_length=1)

    @field_validator("reason")
    @classmethod
    def reject_blank_reason(cls, value: str) -> str:
        """Require a meaningful explanation for an unfulfilled line."""
        if not value.strip():
            raise ValueError("Reason must not be empty.")
        return value


class OrderSubmissionConflictResponse(BaseModel):
    """Explain why no requested item could be assigned to a store."""

    message: str = Field(min_length=1)
    unfulfilled_items: list[UnfulfilledItem] = Field(min_length=1)


StoreOrderStatus = Literal[
    "pending_acceptance",
    "accepted",
    "rejected",
    "preparing",
    "ready_for_pickup",
    "collected",
    "cancelled",
]

StoreOrderReservationStatus = Literal["active", "released", "consumed"]

CustomerOrderStatus = Literal[
    "pending_acceptance",
    "partially_accepted",
    "confirmed",
    "preparing",
    "partially_ready",
    "ready_for_pickup",
    "partially_collected",
    "completed",
    "partially_cancelled",
    "cancelled",
    "not_accepted",
    "mixed_terminal",
]


def _validate_aware_utc_timestamp(value: datetime) -> datetime:
    """Require an aware timestamp and normalize it to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamp must be timezone-aware.")
    return value.astimezone(timezone.utc)


def _validate_order_line_item(
    line_number: int,
    item: OrderItem,
    requested_items: list[OrderItem],
    line_description: str,
) -> None:
    """Ensure a referenced line points to the matching original order item."""
    if not 1 <= line_number <= len(requested_items):
        raise ValueError(
            f"{line_description} line number {line_number} is outside the "
            "requested order."
        )
    if item != requested_items[line_number - 1]:
        raise ValueError(
            f"{line_description} item does not match requested order line "
            f"{line_number}."
        )


class StoreOrder(BaseModel):
    """One store's assigned portion of a customer order."""

    store_order_id: UUID = Field(default_factory=uuid4)
    customer_order_id: UUID
    store_id: UUID
    store_name: str
    store_address: str
    assigned_items: list[OrderLineReference] = Field(min_length=1)
    status: StoreOrderStatus = "pending_acceptance"
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @field_validator("store_name", "store_address")
    @classmethod
    def reject_blank_store_details(cls, value: str) -> str:
        """Require store details useful for identifying and collecting an order."""
        if not value.strip():
            raise ValueError("Store details must not be blank.")
        return value

    @field_validator("created_at")
    @classmethod
    def require_aware_utc_timestamp(cls, value: datetime) -> datetime:
        return _validate_aware_utc_timestamp(value)


class StoreOrderTrackingResponse(BaseModel):
    """Public store-order details included in customer tracking responses."""

    store_order_id: UUID
    store_name: str
    store_address: str
    status: StoreOrderStatus
    assigned_items: list[OrderLineReference] = Field(min_length=1)


class ShopkeeperStoreResponse(BaseModel):
    """Public details used to select a seeded demo store."""

    store_id: UUID
    name: str
    address: str
    neighbourhood: str


class ShopkeeperInventoryQuantityUpdateRequest(BaseModel):
    """A physical stock quantity update for one existing inventory record."""

    physical_quantity: float = Field(ge=0, allow_inf_nan=False)

    @field_validator("physical_quantity", mode="before")
    @classmethod
    def reject_boolean_quantity(cls, value: Any) -> Any:
        """Reject bool explicitly because Python treats bool as a number."""
        if isinstance(value, bool):
            raise ValueError("Physical quantity must be a number, not a Boolean.")
        return value


class ShopkeeperInventoryResponse(BaseModel):
    """Inventory quantities and reservation summary for the shopkeeper demo."""

    inventory_id: UUID
    store_id: UUID
    product: str
    unit: str
    physical_quantity: float
    reserved_quantity: float
    available_quantity: float
    availability_status: Literal["available", "unavailable"]


class ShopkeeperStoreOrderResponse(BaseModel):
    """Store-order details needed for shopkeeper operations."""

    customer_order_id: UUID
    customer_order_status: CustomerOrderStatus
    store_order_id: UUID
    store_name: str
    store_address: str
    status: StoreOrderStatus
    assigned_items: list[OrderLineReference] = Field(min_length=1)


class OrderSubmissionResponse(BaseModel):
    """Customer-safe result of submitting a reviewed structured order."""

    order_id: UUID
    customer_order_status: CustomerOrderStatus
    store_orders: list[StoreOrderTrackingResponse] = Field(min_length=1)
    unfulfilled_items: list[UnfulfilledItem] = Field(default_factory=list)


class CustomerOrderTrackingResponse(BaseModel):
    """Public customer-order status and its store-specific order statuses."""

    order_id: UUID
    customer_order_status: CustomerOrderStatus
    store_orders: list[StoreOrderTrackingResponse] = Field(min_length=1)


class StoreOrderReservation(BaseModel):
    """The inventory reservation associated with one store order."""

    reservation_id: UUID = Field(default_factory=uuid4)
    store_order_id: UUID
    reservation_lines: list[InventoryReservationLine] = Field(min_length=1)
    status: StoreOrderReservationStatus

    @model_validator(mode="after")
    def validate_unique_line_numbers(self) -> "StoreOrderReservation":
        """A store-order line can only reserve one inventory record."""
        line_numbers = [
            reservation_line.line_number
            for reservation_line in self.reservation_lines
        ]
        if len(line_numbers) != len(set(line_numbers)):
            raise ValueError(
                "Reservation line numbers must be unique within a store order."
            )
        return self


class StoreOrderReservationPlan(BaseModel):
    """A provisional stock plan that has not reserved inventory."""

    store_order_id: UUID
    reservation_lines: list[InventoryReservationLine] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_line_numbers(self) -> "StoreOrderReservationPlan":
        """A planned order line can only use one inventory record."""
        line_numbers = [
            reservation_line.line_number
            for reservation_line in self.reservation_lines
        ]
        if len(line_numbers) != len(set(line_numbers)):
            raise ValueError(
                "Reservation plan line numbers must be unique within a store order."
            )
        return self


class CustomerOrder(BaseModel):
    """A customer order split into store-specific orders."""

    order_id: UUID = Field(default_factory=uuid4)
    customer_location: CustomerLocation
    requested_items: list[OrderItem] = Field(min_length=1)
    store_orders: list[StoreOrder] = Field(min_length=1)
    unfulfilled_items: list[UnfulfilledItem] = Field(default_factory=list)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @field_validator("created_at")
    @classmethod
    def require_aware_utc_timestamp(cls, value: datetime) -> datetime:
        return _validate_aware_utc_timestamp(value)

    @model_validator(mode="after")
    def validate_store_orders_and_line_coverage(self) -> "CustomerOrder":
        """Keep child orders linked and partition requested lines exactly once."""
        store_ids: set[UUID] = set()
        store_order_ids: set[UUID] = set()
        assigned_line_numbers: set[int] = set()

        for store_order in self.store_orders:
            if store_order.customer_order_id != self.order_id:
                raise ValueError(
                    "Every store order must reference this customer order."
                )
            if store_order.store_id in store_ids:
                raise ValueError(
                    "A customer order cannot contain multiple orders for one store."
                )
            store_ids.add(store_order.store_id)
            if store_order.store_order_id in store_order_ids:
                raise ValueError("Store order IDs must be unique within the order.")
            store_order_ids.add(store_order.store_order_id)

            for order_line in store_order.assigned_items:
                _validate_order_line_item(
                    order_line.line_number,
                    order_line.item,
                    self.requested_items,
                    "Assigned",
                )
                if order_line.line_number in assigned_line_numbers:
                    raise ValueError(
                        f"Requested line {order_line.line_number} is assigned "
                        "more than once."
                    )
                assigned_line_numbers.add(order_line.line_number)

        unfulfilled_line_numbers: set[int] = set()
        for unfulfilled_item in self.unfulfilled_items:
            order_line = unfulfilled_item.order_line
            _validate_order_line_item(
                order_line.line_number,
                order_line.item,
                self.requested_items,
                "Unfulfilled",
            )
            if order_line.line_number in assigned_line_numbers:
                raise ValueError(
                    f"Requested line {order_line.line_number} cannot be both "
                    "assigned and unfulfilled."
                )
            if order_line.line_number in unfulfilled_line_numbers:
                raise ValueError(
                    f"Requested line {order_line.line_number} is unfulfilled "
                    "more than once."
                )
            unfulfilled_line_numbers.add(order_line.line_number)

        covered_line_numbers = assigned_line_numbers | unfulfilled_line_numbers
        expected_line_numbers = set(range(1, len(self.requested_items) + 1))
        missing_line_numbers = expected_line_numbers - covered_line_numbers
        if missing_line_numbers:
            raise ValueError(
                "Every requested order line must be assigned or unfulfilled "
                "exactly once; missing lines: "
                f"{sorted(missing_line_numbers)}."
            )

        return self


class AllocationResult(BaseModel):
    """A provisional allocation result that does not reserve inventory."""

    store_allocations: list[StoreAllocation] = Field(default_factory=list)
    unfulfilled_items: list[UnfulfilledItem] = Field(default_factory=list)
    status: Literal["provisional"] = "provisional"
    inventory_reserved: Literal[False] = False


def order_from_parse_result(parse_result: OrderResult) -> Order:
    """Convert a complete parser result into an order, applying Pydantic validation."""
    issues = parse_result["issues"]
    if not parse_result["is_complete"] or issues:
        issue_message = "; ".join(issues) or "Parser marked the order incomplete."
        raise ValueError(f"Cannot create order from parser result: {issue_message}")

    return Order(items=parse_result["items"])