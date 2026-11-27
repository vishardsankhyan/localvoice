"""A small in-memory catalogue of products and their supported units."""

# Each product is stored under its canonical name with its allowed units and aliases.
PRODUCTS: dict[str, dict[str, list[str]]] = {
    "milk": {
        "units": ["litre", "ml"],
        "aliases": ["doodh"],
    },
    "bread": {
        "units": ["packet", "piece"],
        "aliases": ["pav"],
    },
    "apple": {
        "units": ["piece", "kg"],
        "aliases": ["seb"],
    },
    "rice": {
        "units": ["kg", "packet"],
        "aliases": ["chawal"],
    },
    "eggs": {
        "units": ["piece", "dozen"],
        "aliases": ["anda", "ande"],
    },
}


def find_product(product_name: str) -> str | None:
    """Return a product's canonical name, or None when it is not in the catalogue."""
    normalized_name = product_name.strip().lower()

    for canonical_name, details in PRODUCTS.items():
        if normalized_name == canonical_name or normalized_name in details["aliases"]:
            return canonical_name

    return None


def validate_unit(product_name: str, unit: str) -> tuple[bool, str]:
    """Check that a product exists and supports the requested unit."""
    canonical_name = find_product(product_name)

    if canonical_name is None:
        return False, f"Unknown product: {product_name.strip()!r}."

    normalized_unit = unit.strip().lower()
    supported_units = PRODUCTS[canonical_name]["units"]

    if normalized_unit not in supported_units:
        return (
            False,
            f"Unsupported unit {unit.strip()!r} for {canonical_name}. "
            f"Supported units: {', '.join(supported_units)}.",
        )

    return True, f"{canonical_name} supports {normalized_unit}."