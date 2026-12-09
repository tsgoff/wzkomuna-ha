"""Helpers for converting water meter values to integer cubic meters."""

from __future__ import annotations

import math

from .const import (
    CUBIC_METER_UNITS,
    LITER_UNITS,
    ROUNDING_CEIL,
    ROUNDING_FLOOR,
    ROUNDING_MODES,
    ROUNDING_ROUND,
)


class ValueConversionError(ValueError):
    """Raised when a sensor or manual value cannot be converted to integer m³."""


def convert_reading_to_m3_int(
    raw_value: str | int | float,
    unit_of_measurement: str | None = None,
    rounding_mode: str = ROUNDING_FLOOR,
) -> tuple[int, float]:
    """Convert a water meter reading to whole cubic meters (integer m³).

    Returns ``(integer_m3, float_m3)``.
    If ``unit_of_measurement`` is liters (e.g. ``L``), divides by 1000 first.
    """
    if rounding_mode not in ROUNDING_MODES:
        raise ValueConversionError(f"Unsupported rounding mode: {rounding_mode}")

    if isinstance(raw_value, bool):
        raise ValueConversionError("Boolean value is not a valid meter reading")

    if isinstance(raw_value, str):
        cleaned = raw_value.strip().replace(",", ".")
        if not cleaned or cleaned.lower() in {"unknown", "unavailable", "none", "nan"}:
            raise ValueConversionError(f"Sensor value is not available: {raw_value!r}")
        try:
            numeric = float(cleaned)
        except ValueError as err:
            raise ValueConversionError(
                f"Cannot parse meter reading {raw_value!r} as number"
            ) from err
    else:
        numeric = float(raw_value)

    if math.isnan(numeric) or math.isinf(numeric):
        raise ValueConversionError(f"Invalid numeric meter reading: {raw_value!r}")

    if numeric < 0:
        raise ValueConversionError(f"Meter reading must not be negative: {numeric}")

    normalized_unit = (unit_of_measurement or "").strip().lower()
    if normalized_unit in LITER_UNITS:
        value_m3 = numeric / 1000.0
    elif normalized_unit in CUBIC_METER_UNITS:
        value_m3 = numeric
    else:
        # Unknown custom unit: treat as m³ unless clearly liters
        value_m3 = numeric

    if rounding_mode == ROUNDING_FLOOR:
        integer_m3 = math.floor(value_m3)
    elif rounding_mode == ROUNDING_ROUND:
        # Commercial half-up rounding (not Python's banker's rounding)
        integer_m3 = int(math.floor(value_m3 + 0.5))
    elif rounding_mode == ROUNDING_CEIL:
        integer_m3 = math.ceil(value_m3)
    else:  # pragma: no cover
        raise ValueConversionError(f"Unsupported rounding mode: {rounding_mode}")

    return integer_m3, value_m3
