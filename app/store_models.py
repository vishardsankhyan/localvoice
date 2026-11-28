"""Pydantic models for stores and their in-memory inventory records."""

from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

from app.catalogue import find_product, validate_unit


class Store(BaseModel):
    """A neighbourhood store with a generated unique identifier."""

    store_id: UUID = Field(default_factory=uuid4)
    name: str
    address: str
    neighbourhood: str
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    is_active: bool = True

    @field_validator("name", "address", "neighbourhood")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        """Require useful text while leaving the supplied value unchanged."""
        if not value.strip():
            raise ValueError("This field must not be empty.")
        return value


class Inventory(BaseModel):
    """One product's stock record for a particular store."""

    inventory_id: UUID = Field(default_factory=uuid4)
    store_id: UUID
    product: str
    quantity: float = Field(ge=0, allow_inf_nan=False)
    unit: str
    availability_status: Literal["available", "unavailable"]

    @field_validator("product", mode="before")
    @classmethod
    def canonicalize_product(cls, value: Any) -> str:
        """Resolve product aliases to the canonical catalogue name."""
        if not isinstance(value, str):
            raise ValueError("Product name must be text.")

        canonical_name = find_product(value)
        if canonical_name is None:
            raise ValueError(f"Unknown product: {value.strip()!r}.")

        return canonical_name

    @field_validator("quantity", mode="before")
    @classmethod
    def reject_boolean_quantity(cls, value: Any) -> Any:
        """Reject bool explicitly because Python treats bool as an integer."""
        if isinstance(value, bool):
            raise ValueError("Inventory quantity must be a number, not a Boolean.")
        return value

    @model_validator(mode="after")
    def validate_inventory(self) -> "Inventory":
        """Check the canonical unit and keep availability consistent with stock."""
        if self.unit != self.unit.strip().lower():
            raise ValueError(
                f"Unit {self.unit!r} must use its canonical lowercase spelling."
            )

        is_valid, message = validate_unit(self.product, self.unit)
        if not is_valid:
            raise ValueError(message)

        if self.availability_status == "available" and self.quantity == 0:
            raise ValueError("Zero inventory quantity cannot be marked available.")

        return self