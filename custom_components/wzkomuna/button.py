"""Button entities for submitting readings and refreshing portal data."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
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
    """Set up komuna WZKO button entities."""
    coordinator = entry.runtime_data
    entities: list[ButtonEntity] = [
        WzkomunaSubmitManualButton(coordinator),
        WzkomunaRefreshButton(coordinator),
    ]
    if coordinator.source_sensor:
        entities.insert(0, WzkomunaSubmitSensorButton(coordinator))
    async_add_entities(entities)


class _WzkomunaBaseButton(CoordinatorEntity[WzkomunaCoordinator], ButtonEntity):
    """Base button for komuna WZKO."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WzkomunaCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = coordinator.device_info


class WzkomunaSubmitSensorButton(_WzkomunaBaseButton):
    """Submit the current value of the configured Home Assistant water meter sensor."""

    _attr_icon = "mdi:send-check"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "submit_sensor_reading")

    async def async_press(self) -> None:
        """Submit the reading from the configured HA water meter sensor."""
        await self.coordinator.async_submit_reading(
            entity_id=self.coordinator.source_sensor
        )


class WzkomunaSubmitManualButton(_WzkomunaBaseButton):
    """Submit the value currently set in the manual reading number entity."""

    _attr_icon = "mdi:send"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "submit_manual_reading")

    async def async_press(self) -> None:
        """Submit the manual meter reading."""
        await self.coordinator.async_submit_reading(force_manual=True)


class WzkomunaRefreshButton(_WzkomunaBaseButton):
    """Refresh portal status and stored meter reading immediately."""

    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator: WzkomunaCoordinator) -> None:
        super().__init__(coordinator, "refresh_portal")

    async def async_press(self) -> None:
        """Trigger an immediate coordinator refresh."""
        await self.coordinator.async_request_refresh()
