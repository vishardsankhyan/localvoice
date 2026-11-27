"""Pydantic models for validating parsed LocalVoice orders."""

from typing import Any, Literal
from uuid import UUID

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


class OrderLineReference(BaseModel):
    """An original order item paired with its customer-facing line number."""

    line_number: int = Field(ge=1, strict=True)
    item: OrderItem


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