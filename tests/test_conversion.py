"""Unit tests for water meter reading conversion."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import types

import pytest

# Load conversion module without importing Home Assistant
_COMPONENT_DIR = (
    Path(__file__).resolve().parents[1] / "custom_components" / "wzkomuna"
)


def _load_module(name: str, file_path: Path):
    pkg_name = "custom_components.wzkomuna"
    if "custom_components" not in sys.modules:
        pkg = types.ModuleType("custom_components")
        pkg.__path__ = [str(_COMPONENT_DIR.parent)]
        sys.modules["custom_components"] = pkg
    if pkg_name not in sys.modules:
        subpkg = types.ModuleType(pkg_name)
        subpkg.__path__ = [str(_COMPONENT_DIR)]
        sys.modules[pkg_name] = subpkg
    full_name = f"{pkg_name}.{name}"
    if full_name in sys.modules:
        return sys.modules[full_name]
    spec = importlib.util.spec_from_file_location(full_name, file_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = mod
    spec.loader.exec_module(mod)
    return mod


_load_module("const", _COMPONENT_DIR / "const.py")
conversion = _load_module("conversion", _COMPONENT_DIR / "conversion.py")


def test_convert_m3_floor_default() -> None:
    int_m3, float_m3 = conversion.convert_reading_to_m3_int("269.87", "m³")
    assert int_m3 == 269
    assert pytest.approx(float_m3) == 269.87


def test_convert_m3_comma_decimal() -> None:
    int_m3, float_m3 = conversion.convert_reading_to_m3_int("269,50", "m³", "round")
    assert int_m3 == 270
    assert pytest.approx(float_m3) == 269.5


def test_convert_m3_ceil() -> None:
    int_m3, _ = conversion.convert_reading_to_m3_int(269.01, "m3", "ceil")
    assert int_m3 == 270


def test_convert_liters_to_m3() -> None:
    int_m3, float_m3 = conversion.convert_reading_to_m3_int("269850", "L", "floor")
    assert int_m3 == 269
    assert pytest.approx(float_m3) == 269.85

    int_m3_round, _ = conversion.convert_reading_to_m3_int(269850, "Liter", "round")
    assert int_m3_round == 270


@pytest.mark.parametrize("bad_value", ["unknown", "unavailable", "", "abc", -5, True])
def test_convert_invalid_values(bad_value) -> None:
    with pytest.raises(conversion.ValueConversionError):
        conversion.convert_reading_to_m3_int(bad_value, "m³")


def test_convert_invalid_rounding_mode() -> None:
    with pytest.raises(conversion.ValueConversionError):
        conversion.convert_reading_to_m3_int(100, "m³", "invalid_mode")
