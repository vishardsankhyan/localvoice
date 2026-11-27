import unittest
from typing import cast

from app.distance import haversine_distance_km
from app.schemas import CustomerLocation
from app.store_models import Store


def make_store(latitude: float, longitude: float, name: str = "Test Store") -> Store:
    return Store(
        name=name,
        address="1 Test Road",
        neighbourhood="Test District",
        latitude=latitude,
        longitude=longitude,
    )


class HaversineDistanceTests(unittest.TestCase):
    def test_identical_coordinates_return_zero(self) -> None:
        customer = CustomerLocation(latitude=43.65, longitude=-79.38)
        store = make_store(latitude=43.65, longitude=-79.38)

        distance = haversine_distance_km(customer, store)

        self.assertAlmostEqual(distance, 0.0, delta=1e-9)

    def test_small_coordinate_difference_returns_small_positive_distance(self) -> None:
        customer = CustomerLocation(latitude=0, longitude=0)
        store = make_store(latitude=0.01, longitude=0)

        distance = haversine_distance_km(customer, store)

        self.assertGreater(distance, 0)
        self.assertLess(distance, 2)

    def test_new_york_to_los_angeles_distance(self) -> None:
        new_york = CustomerLocation(latitude=40.7128, longitude=-74.0060)
        los_angeles = make_store(latitude=34.0522, longitude=-118.2437)

        distance = haversine_distance_km(new_york, los_angeles)

        self.assertAlmostEqual(distance, 3936, delta=2)

    def test_distance_is_symmetric(self) -> None:
        new_york = CustomerLocation(latitude=40.7128, longitude=-74.0060)
        los_angeles = make_store(latitude=34.0522, longitude=-118.2437)
        los_angeles_location = CustomerLocation(
            latitude=los_angeles.latitude,
            longitude=los_angeles.longitude,
        )
        new_york_store = make_store(
            latitude=new_york.latitude,
            longitude=new_york.longitude,
        )

        forward_distance = haversine_distance_km(new_york, los_angeles)
        reverse_distance = haversine_distance_km(los_angeles_location, new_york_store)

        self.assertAlmostEqual(forward_distance, reverse_distance, places=9)

    def test_antipodal_coordinates_return_half_circumference(self) -> None:
        customer = CustomerLocation(latitude=0, longitude=0)
        antipodal_store = make_store(latitude=0, longitude=180)

        distance = haversine_distance_km(customer, antipodal_store)

        self.assertAlmostEqual(distance, 20015, delta=1)

    def test_invalid_customer_location_type_raises_type_error(self) -> None:
        store = make_store(latitude=0, longitude=0)

        with self.assertRaisesRegex(TypeError, "customer_location"):
            haversine_distance_km(cast(CustomerLocation, object()), store)

    def test_invalid_store_type_raises_type_error(self) -> None:
        customer = CustomerLocation(latitude=0, longitude=0)

        with self.assertRaisesRegex(TypeError, "store"):
            haversine_distance_km(customer, cast(Store, object()))


if __name__ == "__main__":
    unittest.main()