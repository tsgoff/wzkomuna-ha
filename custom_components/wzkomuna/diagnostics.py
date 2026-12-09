"""Diagnostics support for komuna Wasserzählerkarte Online."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from . import WzkomunaConfigEntry
from .api import redact_url

TO_REDACT = {
    CONF_PASSWORD,
    CONF_USERNAME,
    "csrf_token",
    "owner_name",
    "location",
    "form_action_url",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: WzkomunaConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry with sensitive fields redacted."""
    coordinator = entry.runtime_data
    portal_data: dict[str, Any] | None = None
    if coordinator.data is not None:
        raw = asdict(coordinator.data)
        if raw.get("form_action_url"):
            raw["form_action_url"] = redact_url(str(raw["form_action_url"]))
        portal_data = async_redact_data(raw, TO_REDACT)

    return {
        "entry_data": async_redact_data(dict(entry.data), TO_REDACT),
        "entry_options": dict(entry.options),
        "portal_data": portal_data,
        "manual_reading": coordinator.manual_reading,
        "last_submission": (
            coordinator.last_submission.as_dict()
            if coordinator.last_submission
            else None
        ),
    }
