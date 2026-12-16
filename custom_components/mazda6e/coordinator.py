"""Polling coordinator for the Mazda 6e integration."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, TypeVar

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Mazda6eClient,
    MazdaApiError,
    MazdaAuthError,
    MazdaError,
    MazdaMqttStatusError,
    MazdaNotFoundError,
    MazdaRefreshError,
)
from .const import DOMAIN
from .models import Vehicle, VehicleStatus

if TYPE_CHECKING:
    from .precondition import Preconditioner

_LOGGER = logging.getLogger(__name__)

_T = TypeVar("_T")

# A refused token refresh is retried this long before a new login is requested.
# The backend sometimes refuses refreshes for a few minutes (seen at night);
# asking for a login right away left the integration dead until the next morning.
REFRESH_GRACE = timedelta(hours=1)


@dataclass
class VehicleData:
    vehicle: Vehicle
    status: VehicleStatus
    # function codes from function-config; empty = unknown, assume everything
    functions: set[str] = field(default_factory=set)
    battery_preheat_plan: dict[str, Any] | None = None
    # False while the backend has no condition endpoint for this car/region:
    # the car is set up anyway, status values stay unknown, commands work.
    status_available: bool = True

    def supports(self, *codes: str) -> bool:
        return not self.functions or any(code in self.functions for code in codes)


type Mazda6eConfigEntry = ConfigEntry[Mazda6eCoordinator]


class Mazda6eCoordinator(DataUpdateCoordinator[dict[str, VehicleData]]):
    """Fetches the vehicle list once and the status of every car on each poll."""

    config_entry: Mazda6eConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: Mazda6eConfigEntry,
        client: Mazda6eClient,
        interval: timedelta,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=interval,
        )
        self.client = client
        self._vehicles: list[Vehicle] | None = None
        self._functions: dict[str, set[str]] = {}
        # vehicle_id -> Preconditioner, filled in async_setup_entry
        self.preconditioners: dict[str, Preconditioner] = {}
        # departure plan subentry id -> title, as the entities were set up
        self.plan_titles: dict[str, str] = {}
        # vehicle_id -> device registry id of the car, filled in async_setup_entry
        self.car_device_ids: dict[str, str] = {}
        # first refused token refresh in a row, None while refreshes work
        self._refresh_failed_since: datetime | None = None
        # cars whose condition endpoint answered 404 (warned once)
        self._status_missing: set[str] = set()
        # (vehicle_id, feature) of optional endpoints that answered 404 (warned once)
        self._optional_missing: set[tuple[str, str]] = set()
        # an optional endpoint came back with data that adds entities
        self._reload_needed = False

    async def _async_update_data(self) -> dict[str, VehicleData]:
        try:
            if self._vehicles is None:
                self._vehicles = await self.client.get_vehicles()
                if not self._vehicles:
                    raise UpdateFailed("No vehicle found on this Mazda account")

            result: dict[str, VehicleData] = {}
            for vehicle in self._vehicles:
                vid = vehicle.vehicle_id
                functions = self._functions.get(vid)
                if functions is None:
                    functions = await self._async_optional(
                        vid, "function config", lambda: self.client.get_functions(vid), None
                    )
                    if functions is not None:
                        self._functions[vid] = functions
                    elif (vid, "function config") not in self._optional_missing:
                        # rejected by the backend (API error): unknown for good
                        self._functions[vid] = functions = set()
                    else:
                        # missing in this region: assume everything, ask again next poll
                        functions = set()
                data = VehicleData(vehicle, await self._async_get_status(vid), functions)
                data.status_available = vid not in self._status_missing
                if data.supports("#batteryScheduleHeating"):
                    data.battery_preheat_plan = await self._async_optional(
                        vid,
                        "battery preheat plan",
                        lambda: self.client.get_battery_preheat_plan(vid),
                        None,
                    )
                result[vid] = data
            self._refresh_failed_since = None
            if self._reload_needed:
                # Entities for optional features are created at setup only.
                self._reload_needed = False
                _LOGGER.info("Reloading to add the entities of the recovered features")
                self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
            return result
        except MazdaRefreshError as err:
            now = dt_util.utcnow()
            if self._refresh_failed_since is None:
                self._refresh_failed_since = now
            # During setup there is no data to keep; HA would retry setup forever.
            if self.data is None or now - self._refresh_failed_since >= REFRESH_GRACE:
                raise ConfigEntryAuthFailed(str(err)) from err
            raise UpdateFailed(f"{err}; retrying before asking for a new login") from err
        except MazdaAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except MazdaError as err:
            raise UpdateFailed(str(err)) from err

    async def _async_optional(
        self,
        vehicle_id: str,
        feature: str,
        fetch: Callable[[], Awaitable[_T]],
        default: _T,
    ) -> _T:
        """Fetch auxiliary data that the car can be set up without.

        Regional gateways lack some endpoints (Asia/Pacific answers HTTP 404
        for heating-plans/query/list, issue #34). A 404 must not keep the
        entry from loading: the feature stays unavailable, the warning is
        logged once per car and feature, and the data comes back by itself
        once the endpoint answers. An API error (the backend knows the route
        but refuses it for this car) is logged at debug level only.
        """
        key = (vehicle_id, feature)
        try:
            value = await fetch()
        except MazdaNotFoundError as err:
            if key not in self._optional_missing:
                self._optional_missing.add(key)
                _LOGGER.warning(
                    "The Mazda backend for this region does not offer the %s (%s); "
                    "the related entities stay unavailable",
                    feature,
                    err,
                )
            return default
        except MazdaApiError as err:
            _LOGGER.debug("No %s for %s: %s", feature, vehicle_id, err)
            return default
        if key in self._optional_missing:
            self._optional_missing.discard(key)
            _LOGGER.info("The %s is available again", feature)
            if self.data is not None and value:
                self._reload_needed = True
        return value

    async def _async_get_status(self, vehicle_id: str) -> VehicleStatus:
        """Status of one car; empty if the backend cannot deliver it.

        A missing condition endpoint (HTTP 404) or a failed MQTT read during
        setup kept the whole entry from loading, so the car is set up without
        status (unknown values) and remote commands still work.
        """
        try:
            status = await self.client.get_status(vehicle_id)
        except MazdaMqttStatusError as err:
            # Asia/Pacific (experimental): keep the last values once there are
            # some; during setup do not block the car (commands work without).
            if self.data and vehicle_id in self.data:
                raise
            self._status_missing.add(vehicle_id)
            _LOGGER.warning(
                "Could not read the vehicle status over MQTT (%s); "
                "setting the car up without status values for now",
                err,
            )
            return VehicleStatus()
        except MazdaNotFoundError as err:
            if vehicle_id not in self._status_missing:
                self._status_missing.add(vehicle_id)
                _LOGGER.warning(
                    "The Mazda backend for this region has no vehicle status (%s); "
                    "the car is set up without status values, remote commands still work",
                    err,
                )
            return VehicleStatus()
        if vehicle_id in self._status_missing:
            self._status_missing.discard(vehicle_id)
            _LOGGER.info("Vehicle status is available again")
        return status
