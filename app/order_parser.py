"""Deterministic parsing of short customer shopping requests."""

import re
from typing import TypedDict

from app.catalogue import PRODUCTS, find_product, validate_unit


class OrderItem(TypedDict):
    product: str
    quantity: int | float | None
    unit: str | None


class OrderResult(TypedDict):
    original_text: str
    items: list[OrderItem]
    issues: list[str]
    is_complete: bool


TOKEN_PATTERN = re.compile(
    r"\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?|[a-z]+", re.IGNORECASE
)
CLAUSE_PATTERN = re.compile(
    r"[,;!?]+|\b(?:and|aur)\b|(?<=[a-z])\.(?=\s|$)", re.IGNORECASE
)

NUMBER_WORDS: dict[str, int | float] = {
    "ek": 1,
    "one": 1,
    "do": 2,
    "two": 2,
    "teen": 3,
    "three": 3,
    "chaar": 4,
    "four": 4,
    "aadha": 0.5,
    "half": 0.5,
    "paav": 0.25,
}

UNIT_NORMALIZATION: dict[str, str] = {
    "litre": "litre",
    "liter": "litre",
    "litres": "litre",
    "ml": "ml",
    "millilitre": "ml",
    "kilo": "kg",
    "kilogram": "kg",
    "kg": "kg",
    "packet": "packet",
    "packets": "packet",
    "piece": "piece",
    "pieces": "piece",
    "dozen": "dozen",
}

FILLER_WORDS = {
    "a",
    "an",
    "chahiye",
    "for",
    "i",
    "like",
    "me",
    "mujhe",
    "need",
    "of",
    "please",
    "the",
    "to",
    "want",
}


def _tokenize(text: str) -> list[str]:
    """Return lowercase words and numeric expressions, dropping punctuation."""
    return TOKEN_PATTERN.findall(text.lower())


def _number_value(token: str) -> int | float | None:
    """Convert a supported number token to a number."""
    if token in NUMBER_WORDS:
        return NUMBER_WORDS[token]

    try:
        if "/" in token:
            numerator_text, denominator_text = token.split("/", maxsplit=1)
            denominator = float(denominator_text)
            if denominator == 0:
                return None
            value = float(numerator_text) / denominator
        else:
            value = float(token)
    except ValueError:
        return None

    return int(value) if value.is_integer() else value


def _product_patterns() -> list[tuple[list[str], str]]:
    """Build whole-word and phrase patterns from the catalogue."""
    patterns: list[tuple[list[str], str]] = []

    for canonical_name, details in PRODUCTS.items():
        for name in [canonical_name, *details["aliases"]]:
            name_tokens = _tokenize(name)
            resolved_name = find_product(" ".join(name_tokens))
            if resolved_name is not None:
                patterns.append((name_tokens, resolved_name))

    return sorted(patterns, key=lambda pattern: len(pattern[0]), reverse=True)


def _find_product_matches(
    tokens: list[str], patterns: list[tuple[list[str], str]]
) -> list[tuple[int, int, str]]:
    """Find non-overlapping product names and aliases in the token list."""
    matches: list[tuple[int, int, str]] = []
    token_index = 0

    while token_index < len(tokens):
        for pattern_tokens, canonical_name in patterns:
            end_index = token_index + len(pattern_tokens)
            if tokens[token_index:end_index] == pattern_tokens:
                matches.append((token_index, end_index, canonical_name))
                token_index = end_index
                break
        else:
            token_index += 1

    return matches


def _distance_to_product(token_index: int, match: tuple[int, int, str]) -> int:
    """Measure how close a token is to a matched product phrase."""
    start_index, end_index, _ = match
    if token_index < start_index:
        return start_index - token_index
    if token_index >= end_index:
        return token_index - end_index + 1
    return 0


def _nearest_product_matches(
    token_index: int, matches: list[tuple[int, int, str]]
) -> list[int]:
    """Return every product match tied for the shortest token distance."""
    distances = [
        _distance_to_product(token_index, match)
        for match in matches
    ]
    shortest_distance = min(distances)
    return [
        match_index
        for match_index, distance in enumerate(distances)
        if distance == shortest_distance
    ]


def _direct_pair_owner(
    quantity_index: int, matches: list[tuple[int, int, str]]
) -> int | None:
    """Prefer the product immediately after a quantity-unit pair, if present."""
    following_products = [
        match_index
        for match_index, (start_index, _, _) in enumerate(matches)
        if start_index == quantity_index + 2
    ]
    if len(following_products) == 1:
        return following_products[0]

    preceding_products = [
        match_index
        for match_index, (_, end_index, _) in enumerate(matches)
        if end_index == quantity_index
    ]
    if len(preceding_products) == 1:
        return preceding_products[0]

    return None


def _validate_requested_unit(
    canonical_name: str,
    normalized_unit: str,
    original_unit: str,
    issues: list[str],
) -> None:
    """Validate a normalized unit while keeping its original spelling in errors."""
    is_valid, message = validate_unit(canonical_name, normalized_unit)
    if not is_valid:
        issues.append(
            f"Unsupported requested unit {original_unit!r} for {canonical_name}. "
            f"{message}"
        )


def _unknown_words(tokens: list[str], matches: list[tuple[int, int, str]]) -> list[str]:
    """Find likely product words not covered by the catalogue or parser vocabulary."""
    product_positions = {
        position
        for start_index, end_index, _ in matches
        for position in range(start_index, end_index)
    }
    unknown: list[str] = []

    for index, token in enumerate(tokens):
        if index in product_positions or token in FILLER_WORDS:
            continue
        if _number_value(token) is not None or token in UNIT_NORMALIZATION:
            continue
        unknown.append(token)

    return unknown


def parse_order(text: str) -> OrderResult:
    """Parse shopping text into items, issues, and a completeness flag."""
    result: OrderResult = {
        "original_text": text,
        "items": [],
        "issues": [],
        "is_complete": False,
    }

    if not text.strip():
        result["issues"].append("Order text is empty.")
        return result

    patterns = _product_patterns()
    clauses = [clause for clause in CLAUSE_PATTERN.split(text) if clause.strip()]

    for clause in clauses:
        original_tokens = TOKEN_PATTERN.findall(clause)
        tokens = [token.lower() for token in original_tokens]
        matches = _find_product_matches(tokens, patterns)

        if not matches:
            unknown = _unknown_words(tokens, matches)
            if unknown:
                result["issues"].append(
                    f"Unknown product or phrase: {' '.join(unknown)!r}."
                )
            continue

        quantities: list[list[int | float]] = [[] for _ in matches]
        units: list[list[tuple[str, str]]] = [[] for _ in matches]
        assigned_token_indices: set[int] = set()

        # A quantity followed by a unit immediately before a product belongs to it.
        for token_index in range(len(tokens) - 1):
            quantity = _number_value(tokens[token_index])
            normalized_unit = UNIT_NORMALIZATION.get(tokens[token_index + 1])
            if quantity is None or normalized_unit is None:
                continue

            owner = _direct_pair_owner(token_index, matches)
            if owner is None:
                continue

            quantities[owner].append(quantity)
            units[owner].append(
                (normalized_unit, original_tokens[token_index + 1])
            )
            assigned_token_indices.update((token_index, token_index + 1))

        # Remaining fields are assigned only when one product is uniquely nearest.
        for token_index, token in enumerate(tokens):
            if token_index in assigned_token_indices:
                continue

            quantity = _number_value(token)
            normalized_unit = UNIT_NORMALIZATION.get(token)
            if quantity is None and normalized_unit is None:
                continue

            nearest_matches = _nearest_product_matches(token_index, matches)
            if len(nearest_matches) > 1:
                nearby_products = ", ".join(
                    matches[match_index][2] for match_index in nearest_matches
                )
                if quantity is not None:
                    result["issues"].append(
                        f"Ambiguous quantity {original_tokens[token_index]!r}: "
                        f"equally close to {nearby_products}."
                    )
                else:
                    original_unit = original_tokens[token_index]
                    result["issues"].append(
                        f"Ambiguous unit {original_unit!r}: equally close to "
                        f"{nearby_products}."
                    )
                    for match_index in nearest_matches:
                        _validate_requested_unit(
                            matches[match_index][2],
                            normalized_unit,
                            original_unit,
                            result["issues"],
                        )
                continue

            owner = nearest_matches[0]
            if quantity is not None:
                quantities[owner].append(quantity)
            if normalized_unit is not None:
                units[owner].append((normalized_unit, original_tokens[token_index]))

        for match_index, (_, _, canonical_name) in enumerate(matches):
            item: OrderItem = {
                "product": canonical_name,
                "quantity": None,
                "unit": None,
            }

            distinct_quantities = list(dict.fromkeys(quantities[match_index]))
            if len(distinct_quantities) == 1:
                item["quantity"] = distinct_quantities[0]
            elif len(distinct_quantities) > 1:
                result["issues"].append(
                    f"Ambiguous quantity for {canonical_name}."
                )
            else:
                result["issues"].append(f"Missing quantity for {canonical_name}.")

            distinct_units: list[tuple[str, str]] = []
            for requested_unit in units[match_index]:
                if requested_unit[0] not in [unit[0] for unit in distinct_units]:
                    distinct_units.append(requested_unit)

            for normalized_unit, original_unit in distinct_units:
                _validate_requested_unit(
                    canonical_name,
                    normalized_unit,
                    original_unit,
                    result["issues"],
                )

            if len(distinct_units) == 1:
                item["unit"] = distinct_units[0][0]
            elif len(distinct_units) > 1:
                result["issues"].append(f"Ambiguous unit for {canonical_name}.")
            else:
                result["issues"].append(f"Missing unit for {canonical_name}.")

            result["items"].append(item)

        unknown = _unknown_words(tokens, matches)
        if unknown:
            result["issues"].append(
                f"Unrecognized words near a product: {' '.join(unknown)!r}."
            )

    result["is_complete"] = bool(result["items"]) and not result["issues"]
    return result