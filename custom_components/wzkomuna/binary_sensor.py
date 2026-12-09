"""Binary sensor entities for komuna Wasserzählerkarte Online."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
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
    """Set up komuna WZKO binary sensor entities."""
    coordinator = entry.runtime_data
    async_add_entities([WzkomunaSubmissionWindowBinarySensor(coordinator)])


class WzkomunaSubmissionWindowBinarySensor(
    CoordinatorEntity[WzkomunaCoordinator], BinarySensorEntity
):
    """Indicates whether the portal's online submission window is currently open."""

    _attr_has_entity_name = True
    _attr_translation_key = "submission_window_open"
    _attr_icon = "mdi:calendar-check"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_submission_window_open"
        )
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.submission_window_open
