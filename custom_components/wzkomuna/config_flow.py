"""Config flow, options flow, reconfigure and reauth for komuna WZKO."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import (
    PortalReadingData,
    WzkomunaAuthError,
    WzkomunaClient,
    WzkomunaConnectionError,
    WzkomunaPortalClosedError,
    WzkomunaValidationError,
    normalize_portal_url,
)
from .const import (
    CONF_PORTAL_URL,
    CONF_ROUNDING_MODE,
    CONF_SCAN_INTERVAL_HOURS,
    CONF_SOURCE_SENSOR,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
    MAX_SCAN_INTERVAL_HOURS,
    MIN_SCAN_INTERVAL_HOURS,
    ROUNDING_FLOOR,
    ROUNDING_MODES,
)

_LOGGER = logging.getLogger(__name__)


async def _async_validate_credentials(
    hass: HomeAssistant, portal_url: str, username: str, password: str
) -> tuple[str, PortalReadingData]:
    """Normalize portal URL and validate credentials live against the portal."""
    normalized_url = normalize_portal_url(portal_url)
    client = WzkomunaClient(
        normalized_url,
        username,
        password,
        session=async_create_clientsession(hass),
    )
    data = await client.async_fetch_data(allow_closed=False)
    return normalized_url, data


def _build_entry_title(data: PortalReadingData, username: str) -> str:
    """Build a friendly config entry title from portal metadata."""
    if data.municipality and data.meter_number:
        return f"{data.municipality} ({data.meter_number})"
    if data.meter_number:
        return f"WZKO {data.meter_number}"
    if data.municipality:
        return f"{data.municipality} ({username})"
    return f"WZKO ({username})"


def _build_rounding_selector() -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=list(ROUNDING_MODES),
            mode=selector.SelectSelectorMode.DROPDOWN,
            translation_key="rounding_mode",
        )
    )


def _build_sensor_selector() -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor")
    )


class WzkomunaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for komuna Wasserzählerkarte Online."""

    VERSION = 1

    def __init__(self) -> None:
        self._reauth_entry: ConfigEntry | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial configuration step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_url = user_input[CONF_PORTAL_URL]
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]
            source_sensor = user_input.get(CONF_SOURCE_SENSOR) or ""
            rounding_mode = user_input.get(CONF_ROUNDING_MODE, ROUNDING_FLOOR)

            try:
                normalized_url, data = await _async_validate_credentials(
                    self.hass, raw_url, username, password
                )
            except WzkomunaValidationError:
                errors["base"] = "invalid_url"
            except WzkomunaAuthError:
                errors["base"] = "invalid_auth"
            except WzkomunaPortalClosedError:
                errors["base"] = "portal_closed"
            except WzkomunaConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # pragma: no cover
                _LOGGER.exception("Unexpected error validating komuna credentials")
                errors["base"] = "unknown"
            else:
                unique_id = f"{normalized_url.lower()}::{username.lower()}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                entry_data: dict[str, Any] = {
                    CONF_PORTAL_URL: normalized_url,
                    CONF_USERNAME: username,
                    CONF_PASSWORD: password,
                }
                entry_options: dict[str, Any] = {
                    CONF_SOURCE_SENSOR: source_sensor,
                    CONF_ROUNDING_MODE: rounding_mode,
                    CONF_SCAN_INTERVAL_HOURS: DEFAULT_SCAN_INTERVAL_HOURS,
                }
                return self.async_create_entry(
                    title=_build_entry_title(data, username),
                    data=entry_data,
                    options=entry_options,
                )

        defaults = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_PORTAL_URL,
                    default=defaults.get(
                        CONF_PORTAL_URL, "https://wzko.komuna.net/Citizen/370"
                    ),
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
                ),
                vol.Required(
                    CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")
                ): selector.TextSelector(),
                vol.Required(
                    CONF_PASSWORD, default=defaults.get(CONF_PASSWORD, "")
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Optional(
                    CONF_SOURCE_SENSOR,
                    description={
                        "suggested_value": defaults.get(CONF_SOURCE_SENSOR) or None
                    },
                ): _build_sensor_selector(),
                vol.Optional(
                    CONF_ROUNDING_MODE,
                    default=defaults.get(CONF_ROUNDING_MODE, ROUNDING_FLOOR),
                ): _build_rounding_selector(),
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication when yearly credentials change."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm updated credentials during reauth."""
        assert self._reauth_entry is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            portal_url = self._reauth_entry.data[CONF_PORTAL_URL]
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]
            try:
                normalized_url, _ = await _async_validate_credentials(
                    self.hass, portal_url, username, password
                )
            except WzkomunaAuthError:
                errors["base"] = "invalid_auth"
            except WzkomunaPortalClosedError:
                errors["base"] = "portal_closed"
            except WzkomunaConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # pragma: no cover
                _LOGGER.exception("Unexpected error during reauth")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    self._reauth_entry,
                    data_updates={
                        CONF_PORTAL_URL: normalized_url,
                        CONF_USERNAME: username,
                        CONF_PASSWORD: password,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_USERNAME,
                    default=(user_input or {}).get(
                        CONF_USERNAME, self._reauth_entry.data.get(CONF_USERNAME, "")
                    ),
                ): selector.TextSelector(),
                vol.Required(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "portal_url": self._reauth_entry.data.get(CONF_PORTAL_URL, "")
            },
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow updating portal URL and yearly credentials from the UI."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_url = user_input[CONF_PORTAL_URL]
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]
            try:
                normalized_url, data = await _async_validate_credentials(
                    self.hass, raw_url, username, password
                )
            except WzkomunaValidationError:
                errors["base"] = "invalid_url"
            except WzkomunaAuthError:
                errors["base"] = "invalid_auth"
            except WzkomunaPortalClosedError:
                errors["base"] = "portal_closed"
            except WzkomunaConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # pragma: no cover
                _LOGGER.exception("Unexpected error during reconfigure")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    title=_build_entry_title(data, username),
                    data_updates={
                        CONF_PORTAL_URL: normalized_url,
                        CONF_USERNAME: username,
                        CONF_PASSWORD: password,
                    },
                )

        defaults = user_input or entry.data
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_PORTAL_URL,
                    default=defaults.get(CONF_PORTAL_URL, ""),
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
                ),
                vol.Required(
                    CONF_USERNAME,
                    default=defaults.get(CONF_USERNAME, ""),
                ): selector.TextSelector(),
                vol.Required(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return WzkomunaOptionsFlow()


class WzkomunaOptionsFlow(OptionsFlow):
    """Handle options for komuna WZKO (source sensor, rounding, scan interval)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the integration options."""
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_SOURCE_SENSOR: user_input.get(CONF_SOURCE_SENSOR) or "",
                    CONF_ROUNDING_MODE: user_input.get(
                        CONF_ROUNDING_MODE, ROUNDING_FLOOR
                    ),
                    CONF_SCAN_INTERVAL_HOURS: int(
                        user_input.get(
                            CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS
                        )
                    ),
                },
            )

        current_sensor = self.config_entry.options.get(
            CONF_SOURCE_SENSOR, self.config_entry.data.get(CONF_SOURCE_SENSOR)
        )
        current_rounding = self.config_entry.options.get(
            CONF_ROUNDING_MODE,
            self.config_entry.data.get(CONF_ROUNDING_MODE, ROUNDING_FLOOR),
        )
        current_interval = int(
            self.config_entry.options.get(
                CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS
            )
        )

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SOURCE_SENSOR,
                    description={"suggested_value": current_sensor or None},
                ): _build_sensor_selector(),
                vol.Required(
                    CONF_ROUNDING_MODE,
                    default=current_rounding,
                ): _build_rounding_selector(),
                vol.Required(
                    CONF_SCAN_INTERVAL_HOURS,
                    default=current_interval,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL_HOURS,
                        max=MAX_SCAN_INTERVAL_HOURS,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="h",
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
