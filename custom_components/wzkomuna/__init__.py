"""The komuna Wasserzählerkarte Online (WZKO) Home Assistant integration."""

from __future__ import annotations

from datetime import date
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import WzkomunaClient
from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DRY_RUN,
    ATTR_ENTITY_ID,
    ATTR_READING,
    ATTR_READING_DATE,
    ATTR_ROUNDING_MODE,
    CONF_PORTAL_URL,
    DOMAIN,
    ROUNDING_MODES,
    SERVICE_REFRESH,
    SERVICE_SUBMIT_READING,
)
from .coordinator import WzkomunaCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SENSOR,
]

type WzkomunaConfigEntry = ConfigEntry[WzkomunaCoordinator]

SERVICE_SUBMIT_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_READING): vol.Coerce(float),
        vol.Optional(ATTR_ENTITY_ID): cv.entity_id,
        vol.Optional(ATTR_READING_DATE): cv.date,
        vol.Optional(ATTR_ROUNDING_MODE): vol.In(ROUNDING_MODES),
        vol.Optional(ATTR_DRY_RUN, default=False): cv.boolean,
    }
)

SERVICE_REFRESH_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    }
)


def _resolve_coordinator(
    hass: HomeAssistant, config_entry_id: str | None
) -> WzkomunaCoordinator:
    """Locate the target coordinator for a service call."""
    entries: list[WzkomunaConfigEntry] = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if getattr(entry, "runtime_data", None) is not None
    ]
    if not entries:
        raise HomeAssistantError("Keine aktive komuna WZKO Integration gefunden.")

    if config_entry_id:
        for entry in entries:
            if entry.entry_id == config_entry_id:
                return entry.runtime_data
        raise HomeAssistantError(
            f"Komuna WZKO Konfiguration '{config_entry_id}' nicht gefunden."
        )

    if len(entries) == 1:
        return entries[0].runtime_data

    raise HomeAssistantError(
        "Mehrere komuna WZKO Integrationen konfiguriert. "
        "Bitte 'config_entry_id' im Service-Aufruf angeben."
    )


def _register_services(hass: HomeAssistant) -> None:
    """Register domain services once."""
    if hass.services.has_service(DOMAIN, SERVICE_SUBMIT_READING):
        return

    async def handle_submit_reading(call: ServiceCall) -> ServiceResponse:
        coordinator = _resolve_coordinator(
            hass, call.data.get(ATTR_CONFIG_ENTRY_ID)
        )
        reading_date: date | None = call.data.get(ATTR_READING_DATE)
        result = await coordinator.async_submit_reading(
            reading=call.data.get(ATTR_READING),
            entity_id=call.data.get(ATTR_ENTITY_ID),
            reading_date=reading_date,
            rounding_mode=call.data.get(ATTR_ROUNDING_MODE),
            dry_run=bool(call.data.get(ATTR_DRY_RUN, False)),
        )
        response: dict[str, Any] = {
            "success": result.success,
            "dry_run": result.dry_run,
            "meter_number": result.meter_number,
            "submitted_reading": result.submitted_reading,
            "reading_date": result.reading_date.isoformat(),
            "previous_reading": result.previous_reading,
            "calculated_consumption": result.calculated_consumption,
            "portal_confirmed_reading": result.portal_confirmed_reading,
            "message": result.message,
        }
        return response

    async def handle_refresh(call: ServiceCall) -> None:
        coordinator = _resolve_coordinator(
            hass, call.data.get(ATTR_CONFIG_ENTRY_ID)
        )
        await coordinator.async_request_refresh()

    hass.services.async_register(
        DOMAIN,
        SERVICE_SUBMIT_READING,
        handle_submit_reading,
        schema=SERVICE_SUBMIT_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH,
        handle_refresh,
        schema=SERVICE_REFRESH_SCHEMA,
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: WzkomunaConfigEntry
) -> bool:
    """Set up komuna Wasserzählerkarte Online from a config entry."""
    client = WzkomunaClient(
        portal_url=entry.data[CONF_PORTAL_URL],
        username=entry.data[CONF_USERNAME],
        password=entry.data[CONF_PASSWORD],
        session=async_create_clientsession(hass),
    )
    coordinator = WzkomunaCoordinator(hass, entry, client)
    await coordinator.async_load_stored_state()
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    _register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload_entry(
    hass: HomeAssistant, entry: WzkomunaConfigEntry
) -> None:
    """Reload entry when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant, entry: WzkomunaConfigEntry
) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        remaining = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.entry_id != entry.entry_id
        ]
        if not remaining:
            hass.services.async_remove(DOMAIN, SERVICE_SUBMIT_READING)
            hass.services.async_remove(DOMAIN, SERVICE_REFRESH)
    return unload_ok
