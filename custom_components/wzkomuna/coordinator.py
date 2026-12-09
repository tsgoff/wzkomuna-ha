"""DataUpdateCoordinator for the komuna Wasserzählerkarte Online integration."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    PortalReadingData,
    SubmissionResult,
    WzkomunaAuthError,
    WzkomunaClient,
    WzkomunaConnectionError,
    WzkomunaError,
)
from .const import (
    CONF_PORTAL_URL,
    CONF_ROUNDING_MODE,
    CONF_SCAN_INTERVAL_HOURS,
    CONF_SOURCE_SENSOR,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
    ROUNDING_FLOOR,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
)
from .conversion import ValueConversionError, convert_reading_to_m3_int

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class LastSubmissionInfo:
    """Persisted metadata about the most recent reading submitted via HA."""

    timestamp: datetime
    submitted_reading: int
    reading_date: date
    source: str
    source_entity_id: str | None
    portal_confirmed_reading: int | None
    message: str

    def as_dict(self) -> dict[str, Any]:
        """Serialize for persistent HA storage."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "submitted_reading": self.submitted_reading,
            "reading_date": self.reading_date.isoformat(),
            "source": self.source,
            "source_entity_id": self.source_entity_id,
            "portal_confirmed_reading": self.portal_confirmed_reading,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LastSubmissionInfo | None:
        """Deserialize from persistent HA storage."""
        try:
            ts = dt_util.parse_datetime(str(data["timestamp"]))
            rd = date.fromisoformat(str(data["reading_date"]))
            if ts is None:
                return None
            return cls(
                timestamp=ts,
                submitted_reading=int(data["submitted_reading"]),
                reading_date=rd,
                source=str(data.get("source", "manual")),
                source_entity_id=data.get("source_entity_id"),
                portal_confirmed_reading=(
                    int(data["portal_confirmed_reading"])
                    if data.get("portal_confirmed_reading") is not None
                    else None
                ),
                message=str(data.get("message", "")),
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass(slots=True)
class ResolvedReading:
    """A resolved integer meter reading ready to be submitted."""

    integer_m3: int
    float_m3: float
    raw_value: Any
    raw_unit: str | None
    source: str
    source_entity_id: str | None
    rounding_mode: str


class WzkomunaCoordinator(DataUpdateCoordinator[PortalReadingData]):
    """Coordinator managing portal refreshes and reading submissions."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: WzkomunaClient,
    ) -> None:
        scan_hours = int(
            entry.options.get(
                CONF_SCAN_INTERVAL_HOURS,
                entry.data.get(CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS),
            )
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(hours=max(1, scan_hours)),
            config_entry=entry,
        )
        self.client = client
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}_{entry.entry_id}"
        )
        self.last_submission: LastSubmissionInfo | None = None
        self.manual_reading: int | None = None

    @property
    def source_sensor(self) -> str | None:
        """Return the configured HA water meter sensor entity_id, if any."""
        sensor = self.config_entry.options.get(
            CONF_SOURCE_SENSOR, self.config_entry.data.get(CONF_SOURCE_SENSOR)
        )
        if isinstance(sensor, str) and sensor.strip():
            return sensor.strip()
        return None

    @property
    def rounding_mode(self) -> str:
        """Return configured rounding mode."""
        return str(
            self.config_entry.options.get(
                CONF_ROUNDING_MODE,
                self.config_entry.data.get(CONF_ROUNDING_MODE, ROUNDING_FLOOR),
            )
        )

    @property
    def device_info(self) -> DeviceInfo:
        """Return DeviceInfo shared by all entities of this config entry."""
        data = self.data
        meter_number = data.meter_number if data else None
        municipality = data.municipality if data else None
        name = (
            f"Wasserzähler {meter_number}"
            if meter_number
            else f"Wasserzähler ({self.client.username})"
        )
        return DeviceInfo(
            identifiers={(DOMAIN, self.config_entry.entry_id)},
            name=name,
            manufacturer="komuna GmbH",
            model=(
                f"Wasserzählerkarte Online ({municipality})"
                if municipality
                else "Wasserzählerkarte Online"
            ),
            serial_number=meter_number,
            configuration_url=self.config_entry.data.get(CONF_PORTAL_URL),
        )

    async def async_load_stored_state(self) -> None:
        """Load persisted manual reading and last submission metadata."""
        stored = await self._store.async_load()
        if not isinstance(stored, dict):
            return
        if "manual_reading" in stored and stored["manual_reading"] is not None:
            try:
                self.manual_reading = int(stored["manual_reading"])
            except (TypeError, ValueError):
                self.manual_reading = None
        if isinstance(stored.get("last_submission"), dict):
            self.last_submission = LastSubmissionInfo.from_dict(
                stored["last_submission"]
            )

    async def async_save_stored_state(self) -> None:
        """Persist manual reading and last submission metadata."""
        payload: dict[str, Any] = {
            "manual_reading": self.manual_reading,
            "last_submission": (
                self.last_submission.as_dict() if self.last_submission else None
            ),
        }
        await self._store.async_save(payload)

    async def async_set_manual_reading(self, value: int) -> None:
        """Update and persist the manual meter reading value."""
        self.manual_reading = int(value)
        await self.async_save_stored_state()
        self.async_update_listeners()

    async def _async_update_data(self) -> PortalReadingData:
        """Fetch latest data from the komuna portal."""
        try:
            new_data = await self.client.async_fetch_data(allow_closed=True)
        except WzkomunaAuthError as err:
            raise ConfigEntryAuthFailed(
                f"Zugangsdaten für {self.client.portal_url} ungültig: {err}"
            ) from err
        except WzkomunaConnectionError as err:
            raise UpdateFailed(f"Verbindung zum komuna-Portal fehlgeschlagen: {err}") from err
        except WzkomunaError as err:
            raise UpdateFailed(f"Fehler beim Abrufen der Portaldaten: {err}") from err

        # Preserve known meter metadata when the submission window is closed
        if not new_data.submission_window_open and self.data is not None:
            new_data = replace(
                new_data,
                meter_number=new_data.meter_number or self.data.meter_number,
                owner_name=new_data.owner_name or self.data.owner_name,
                location=new_data.location or self.data.location,
                current_reading=new_data.current_reading
                if new_data.current_reading is not None
                else self.data.current_reading,
                current_reading_date=new_data.current_reading_date
                or self.data.current_reading_date,
                previous_reading=new_data.previous_reading
                if new_data.previous_reading is not None
                else self.data.previous_reading,
                previous_consumption=new_data.previous_consumption
                if new_data.previous_consumption is not None
                else self.data.previous_consumption,
            )

        # Initialize manual reading once from portal if not yet set
        if self.manual_reading is None and new_data.current_reading is not None:
            self.manual_reading = new_data.current_reading

        return new_data

    def resolve_reading_from_sensor(
        self,
        entity_id: str,
        rounding_mode: str | None = None,
    ) -> ResolvedReading:
        """Read a Home Assistant sensor entity and convert its value to integer m³."""
        state = self.hass.states.get(entity_id)
        if state is None:
            raise HomeAssistantError(
                f"Sensor '{entity_id}' wurde in Home Assistant nicht gefunden."
            )
        unit = state.attributes.get("unit_of_measurement")
        mode = rounding_mode or self.rounding_mode
        try:
            int_m3, float_m3 = convert_reading_to_m3_int(
                state.state,
                unit_of_measurement=unit,
                rounding_mode=mode,
            )
        except ValueConversionError as err:
            raise HomeAssistantError(
                f"Sensor '{entity_id}' hat keinen gültigen Zählerstand ({state.state}): {err}"
            ) from err

        return ResolvedReading(
            integer_m3=int_m3,
            float_m3=float_m3,
            raw_value=state.state,
            raw_unit=unit,
            source="sensor",
            source_entity_id=entity_id,
            rounding_mode=mode,
        )

    def resolve_preview_reading(self) -> ResolvedReading | None:
        """Resolve the preview reading (configured sensor if valid, else manual)."""
        if self.source_sensor:
            try:
                return self.resolve_reading_from_sensor(self.source_sensor)
            except HomeAssistantError:
                return None
        if self.manual_reading is not None:
            return ResolvedReading(
                integer_m3=self.manual_reading,
                float_m3=float(self.manual_reading),
                raw_value=self.manual_reading,
                raw_unit="m³",
                source="manual",
                source_entity_id=None,
                rounding_mode=self.rounding_mode,
            )
        return None

    def resolve_reading_for_submission(
        self,
        *,
        reading: int | float | None = None,
        entity_id: str | None = None,
        rounding_mode: str | None = None,
        force_manual: bool = False,
    ) -> ResolvedReading:
        """Determine the exact integer m³ reading to submit."""
        mode = rounding_mode or self.rounding_mode

        if reading is not None:
            try:
                int_m3, float_m3 = convert_reading_to_m3_int(
                    reading, unit_of_measurement="m³", rounding_mode=mode
                )
            except ValueConversionError as err:
                raise HomeAssistantError(f"Ungültiger Zählerstand: {err}") from err
            return ResolvedReading(
                integer_m3=int_m3,
                float_m3=float_m3,
                raw_value=reading,
                raw_unit="m³",
                source="service_manual",
                source_entity_id=None,
                rounding_mode=mode,
            )

        if entity_id:
            return self.resolve_reading_from_sensor(entity_id, rounding_mode=mode)

        if not force_manual and self.source_sensor:
            return self.resolve_reading_from_sensor(
                self.source_sensor, rounding_mode=mode
            )

        if self.manual_reading is not None:
            return ResolvedReading(
                integer_m3=self.manual_reading,
                float_m3=float(self.manual_reading),
                raw_value=self.manual_reading,
                raw_unit="m³",
                source="manual",
                source_entity_id=None,
                rounding_mode=mode,
            )

        raise HomeAssistantError(
            "Kein Zählerstand verfügbar. Bitte manuell eingeben oder einen Wasserzähler-Sensor angeben."
        )

    async def async_submit_reading(
        self,
        *,
        reading: int | float | None = None,
        entity_id: str | None = None,
        reading_date: date | None = None,
        rounding_mode: str | None = None,
        dry_run: bool = False,
        force_manual: bool = False,
    ) -> SubmissionResult:
        """Submit a water meter reading to the komuna portal."""
        resolved = self.resolve_reading_for_submission(
            reading=reading,
            entity_id=entity_id,
            rounding_mode=rounding_mode,
            force_manual=force_manual,
        )

        target_date = reading_date or dt_util.now().date()

        try:
            result = await self.client.async_submit_reading(
                reading=resolved.integer_m3,
                reading_date=target_date,
                dry_run=dry_run,
            )
        except WzkomunaAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                f"Anmeldung am komuna-Portal fehlgeschlagen: {err}"
            ) from err
        except WzkomunaError as err:
            raise HomeAssistantError(str(err)) from err

        if not dry_run:
            self.last_submission = LastSubmissionInfo(
                timestamp=dt_util.utcnow(),
                submitted_reading=result.submitted_reading,
                reading_date=result.reading_date,
                source=resolved.source,
                source_entity_id=resolved.source_entity_id,
                portal_confirmed_reading=result.portal_confirmed_reading,
                message=result.message,
            )
            await self.async_save_stored_state()
            self.hass.bus.async_fire(
                f"{DOMAIN}_reading_submitted",
                {
                    "config_entry_id": self.config_entry.entry_id,
                    "meter_number": result.meter_number,
                    "submitted_reading": result.submitted_reading,
                    "reading_date": result.reading_date.isoformat(),
                    "source": resolved.source,
                    "source_entity_id": resolved.source_entity_id,
                    "portal_confirmed_reading": result.portal_confirmed_reading,
                    "message": result.message,
                },
            )
            await self.async_request_refresh()

        return result
