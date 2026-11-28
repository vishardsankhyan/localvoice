"""Process-local storage for customer-order snapshots."""

from uuid import UUID

from app.schemas import CustomerOrder


class CustomerOrderRegistry:
    """Keep independent CustomerOrder snapshots in memory."""

    def __init__(self) -> None:
        self._orders: dict[UUID, CustomerOrder] = {}

    @staticmethod
    def _validated_copy(customer_order: CustomerOrder) -> CustomerOrder:
        """Validate the complete order and return an independent snapshot."""
        if not isinstance(customer_order, CustomerOrder):
            raise TypeError("customer_order must be a CustomerOrder instance.")
        return CustomerOrder.model_validate(customer_order.model_dump())

    def register(self, customer_order: CustomerOrder) -> None:
        """Store a new order, rejecting an ID that is already registered."""
        snapshot = self._validated_copy(customer_order)
        if snapshot.order_id in self._orders:
            raise ValueError(
                f"Customer order {snapshot.order_id} already exists."
            )
        self._orders[snapshot.order_id] = snapshot

    def replace(self, customer_order: CustomerOrder) -> None:
        """Replace an existing order snapshot without changing its identity."""
        snapshot = self._validated_copy(customer_order)
        if snapshot.order_id not in self._orders:
            raise ValueError(
                f"Customer order {snapshot.order_id} is not registered."
            )
        self._orders[snapshot.order_id] = snapshot

    def list_orders(self) -> list[CustomerOrder]:
        """Return independent copies of all registered orders."""
        return [
            customer_order.model_copy(deep=True)
            for customer_order in self._orders.values()
        ]
