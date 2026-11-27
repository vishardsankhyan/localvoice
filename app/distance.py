"""Geographic distance helpers for LocalVoice models."""

import math

from app.schemas import CustomerLocation
from app.store_models import Store


EARTH_MEAN_RADIUS_KM = 6371.0088


def haversine_distance_km(
    customer_location: CustomerLocation,
    store: Store,
) -> float:
    """Return the great-circle distance from a customer to a store in kilometres."""
    if not isinstance(customer_location, CustomerLocation):
        raise TypeError("customer_location must be a CustomerLocation instance.")
    if not isinstance(store, Store):
        raise TypeError("store must be a Store instance.")

    customer_latitude = math.radians(customer_location.latitude)
    store_latitude = math.radians(store.latitude)
    latitude_difference = store_latitude - customer_latitude
    longitude_difference = math.radians(store.longitude - customer_location.longitude)

    haversine_value = (
        math.sin(latitude_difference / 2) ** 2
        + math.cos(customer_latitude)
        * math.cos(store_latitude)
        * math.sin(longitude_difference / 2) ** 2
    )
    haversine_value = max(0.0, min(1.0, haversine_value))

    central_angle = 2 * math.asin(math.sqrt(haversine_value))
    return EARTH_MEAN_RADIUS_KM * central_angle