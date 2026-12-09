"""Sensor entities for komuna Wasserzählerkarte Online."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfVolume
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import WzkomunaConfigEntry
from .coordinator import WzkomunaCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WzkomunaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up komuna WZKO sensor entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            WzkomunaPortalReadingSensor(coordinator),
            WzkomunaPreviousReadingSensor(coordinator),
            WzkomunaPreviousConsumptionSensor(coordinator),
            WzkomunaCurrentConsumptionSensor(coordinator),
            WzkomunaPreparedReadingSensor(coordinator),
            WzkomunaSubmissionPeriodSensor(coordinator),
            WzkomunaLastSubmissionSensor(coordinator),
        ]
    )


class _WzkomunaBaseSensor(CoordinatorEntity[WzkomunaCoordinator], SensorEntity):
    """Base sensor for komuna WZKO."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WzkomunaCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = coordinator.device_info


class WzkomunaPortalReadingSensor(_WzkomunaBaseSensor):
    """Current meter reading stored/prefilled in the komuna portal."""

    _attr_device_class = SensorDeviceClass.WATER
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
    _attr_icon = "mdi:water-pump"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "portal_reading")

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.current_reading if self.coordinator.data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if not data:
            return {}
        return {
            "meter_number": data.meter_number,
            "reading_date": (
                data.current_reading_date.isoformat()
                if data.current_reading_date
                else None
            ),
            "municipality": data.municipality,
            "location": data.location,
            "min_reading_date": (
                data.min_reading_date.isoformat() if data.min_reading_date else None
            ),
            "max_reading_date": (
                data.max_reading_date.isoformat() if data.max_reading_date else None
            ),
            "max_digits": data.max_digits,
        }


class WzkomunaPreviousReadingSensor(_WzkomunaBaseSensor):
    """Previous year's baseline water meter reading."""

    _attr_device_class = SensorDeviceClass.WATER
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
    _attr_icon = "mdi:history"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "previous_reading")

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.previous_reading if self.coordinator.data else None


class WzkomunaPreviousConsumptionSensor(_WzkomunaBaseSensor):
    """Previous year's water consumption reported by the portal."""

    _attr_device_class = SensorDeviceClass.WATER
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
    _attr_icon = "mdi:water-outline"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "previous_consumption")

    @property
    def native_value(self) -> int | None:
        return (
            self.coordinator.data.previous_consumption
            if self.coordinator.data
            else None
        )


class WzkomunaCurrentConsumptionSensor(_WzkomunaBaseSensor):
    """Calculated consumption since previous year's reading."""

    _attr_device_class = SensorDeviceClass.WATER
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
    _attr_icon = "mdi:water"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "current_consumption")

    @property
    def native_value(self) -> int | None:
        data = self.coordinator.data
        if not data or data.previous_reading is None:
            return None
        if data.current_reading is not None:
            return data.current_reading - data.previous_reading
        return None


class WzkomunaPreparedReadingSensor(_WzkomunaBaseSensor):
    """Preview of the exact integer m³ reading ready for submission."""

    _attr_device_class = SensorDeviceClass.WATER
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
    _attr_icon = "mdi:counter"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "prepared_reading")

    async def async_added_to_hass(self) -> None:
        """Track live changes of the configured HA water meter sensor."""
        await super().async_added_to_hass()
        if self.coordinator.source_sensor:

            @callback
            def _handle_source_change(_event: Event) -> None:
                self.async_write_ha_state()

            self.async_on_remove(
                async_track_state_change_event(
                    self.hass,
                    [self.coordinator.source_sensor],
                    _handle_source_change,
                )
            )

    @property
    def native_value(self) -> int | None:
        resolved = self.coordinator.resolve_preview_reading()
        return resolved.integer_m3 if resolved else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        resolved = self.coordinator.resolve_preview_reading()
        if not resolved:
            return {
                "source": "sensor" if self.coordinator.source_sensor else "manual",
                "source_entity_id": self.coordinator.source_sensor,
                "rounding_mode": self.coordinator.rounding_mode,
            }
        prev = (
            self.coordinator.data.previous_reading if self.coordinator.data else None
        )
        return {
            "source": resolved.source,
            "source_entity_id": resolved.source_entity_id,
            "raw_value": resolved.raw_value,
            "raw_unit": resolved.raw_unit,
            "value_m3_exact": round(resolved.float_m3, 4),
            "rounding_mode": resolved.rounding_mode,
            "expected_consumption_m3": (
                resolved.integer_m3 - prev if prev is not None else None
            ),
        }


class WzkomunaSubmissionPeriodSensor(_WzkomunaBaseSensor):
    """Human-readable submission period shown on the portal."""

    _attr_icon = "mdi:calendar-range"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "submission_period")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.period_raw if self.coordinator.data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if not data:
            return {}
        return {
            "period_start": (
                data.period_start.isoformat() if data.period_start else None
            ),
            "period_end": data.period_end.isoformat() if data.period_end else None,
            "min_reading_date": (
                data.min_reading_date.isoformat() if data.min_reading_date else None
            ),
            "max_reading_date": (
                data.max_reading_date.isoformat() if data.max_reading_date else None
            ),
        }


class WzkomunaLastSubmissionSensor(_WzkomunaBaseSensor):
    """Timestamp and details of the last reading submitted through Home Assistant."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "last_submission")

    @property
    def native_value(self) -> datetime | None:
        info = self.coordinator.last_submission
        return info.timestamp if info else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        info = self.coordinator.last_submission
        if not info:
            return {}
        return {
            "submitted_reading": info.submitted_reading,
            "reading_date": info.reading_date.isoformat(),
            "source": info.source,
            "source_entity_id": info.source_entity_id,
            "portal_confirmed_reading": info.portal_confirmed_reading,
            "message": info.message,
        }
