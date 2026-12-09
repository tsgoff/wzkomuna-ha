"""Number entity for entering a manual water meter reading."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import WzkomunaConfigEntry
from .coordinator import WzkomunaCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WzkomunaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the manual reading number entity."""
    coordinator = entry.runtime_data
    async_add_entities([WzkomunaManualReadingNumber(coordinator)])


class WzkomunaManualReadingNumber(
    CoordinatorEntity[WzkomunaCoordinator], NumberEntity
):
    """Editable integer cubic-meter reading for manual submissions."""

    _attr_has_entity_name = True
    _attr_translation_key = "manual_reading"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0.0
    _attr_native_step = 1.0
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
    _attr_icon = "mdi:form-textbox"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_manual_reading"
        self._attr_device_info = coordinator.device_info

    @property
    def native_max_value(self) -> float:
        digits = self.coordinator.data.max_digits if self.coordinator.data else 5
        return float((10 ** max(digits, 5)) - 1)

    @property
    def native_value(self) -> float | None:
        if self.coordinator.manual_reading is not None:
            return float(self.coordinator.manual_reading)
        if self.coordinator.data and self.coordinator.data.current_reading is not None:
            return float(self.coordinator.data.current_reading)
        return None

    async def async_set_native_value(self, value: float) -> None:
        """Persist the user-entered integer reading."""
        await self.coordinator.async_set_manual_reading(int(round(value)))
