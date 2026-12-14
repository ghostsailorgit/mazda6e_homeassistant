"""Diagnostics: dump the raw backend data to help map unknown fields."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .const import (
    CONF_CONTROL_PIN,
    CONF_CONTROL_PRIVATE_KEY,
    CONF_DEVICE_ID,
    CONF_REFRESH_TOKEN,
    CONF_TOKEN,
)
from .coordinator import Mazda6eConfigEntry

TO_REDACT = {
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_TOKEN,
    CONF_REFRESH_TOKEN,
    CONF_DEVICE_ID,
    CONF_CONTROL_PRIVATE_KEY,
    CONF_CONTROL_PIN,
    "vin",
    "plate_number",
    "latitude",
    "longitude",
    "lat",
    "lng",
    "lon",
    "gpsLatitude",
    "gpsLongitude",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: Mazda6eConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    vehicles = {
        f"vehicle_{i}": {
            "model_name": data.vehicle.model_name,
            "series_name": data.vehicle.series_name,
            "raw_status": data.status.raw,
            "status_available": data.status_available,
            # function-config codes that decide which entities are created
            "functions": sorted(data.functions),
        }
        for i, data in enumerate((coordinator.data or {}).values())
    }
    return async_redact_data(
        {"entry": dict(entry.data), "options": dict(entry.options), "vehicles": vehicles},
        TO_REDACT,
    )
