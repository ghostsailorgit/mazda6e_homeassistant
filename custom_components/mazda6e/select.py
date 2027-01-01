"""Selects: seat heating / ventilation levels, pre-conditioning seat heating."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import Mazda6eConfigEntry, VehicleData
from .entity import Mazda6eControlEntity, Mazda6ePlanEntity, has_control, plan_entities
from .precondition import NO_WEATHER_ENTITY

LEVELS = ["off", "1", "2", "3"]


def _level(option: str) -> int:
    return 0 if option == "off" else int(option)


def _option(level: int | None) -> str | None:
    if level is None:
        return None
    return "off" if level == 0 else str(min(level, 3))


@dataclass(frozen=True, kw_only=True)
class Mazda6eSeatDescription(SelectEntityDescription):
    kind: str  # "heat" or "wind"
    seat: str  # "driver" or "passenger"
    field: str
    function: str  # function-config code


@dataclass(frozen=True, kw_only=True)
class Mazda6ePlanSeatHeatDescription(SelectEntityDescription):
    setting: str


SEATS: tuple[Mazda6eSeatDescription, ...] = (
    Mazda6eSeatDescription(
        key="seat_heat_driver",
        translation_key="seat_heat_driver",
        icon="mdi:car-seat-heater",
        options=LEVELS,
        kind="heat",
        seat="driver",
        field="seat_heat_driver",
        function="#driverSeatHeat",
    ),
    Mazda6eSeatDescription(
        key="seat_heat_passenger",
        translation_key="seat_heat_passenger",
        icon="mdi:car-seat-heater",
        options=LEVELS,
        kind="heat",
        seat="passenger",
        field="seat_heat_passenger",
        function="#passengerSeatHeat",
    ),
    Mazda6eSeatDescription(
        key="seat_vent_driver",
        translation_key="seat_vent_driver",
        icon="mdi:car-seat-cooler",
        options=LEVELS,
        kind="wind",
        seat="driver",
        field="seat_vent_driver",
        function="#driverSeatVent",
    ),
    Mazda6eSeatDescription(
        key="seat_vent_passenger",
        translation_key="seat_vent_passenger",
        icon="mdi:car-seat-cooler",
        options=LEVELS,
        kind="wind",
        seat="passenger",
        field="seat_vent_passenger",
        function="#passengerSeatVent",
    ),
)

SEAT_FUNCTIONS = frozenset(description.function for description in SEATS)
SEAT_HEAT_DRIVER = SEATS[0]
SEAT_HEAT_PASSENGER = SEATS[1]


def seat_supported(data: VehicleData, description: Mazda6eSeatDescription) -> bool:
    """Whether the car has this seat function.

    Normally the car's function-config decides. Some cars (e.g. a European
    Mazda 6e) list none of the seat codes there, yet report seat heating and
    ventilation in their status and accept both commands. For those, a seat
    function is offered when the status reports it.
    """
    if data.supports(description.function):
        return True
    if data.functions & SEAT_FUNCTIONS:
        return False
    return getattr(data.status, description.field) is not None


PLAN_SEAT_HEAT = Mazda6ePlanSeatHeatDescription(
    key="precondition_seat_heat",
    translation_key="precondition_seat_heat",
    icon="mdi:car-seat-heater",
    options=LEVELS,
    entity_category=EntityCategory.CONFIG,
    setting="seat_heat",
)

PLAN_SEAT_HEAT_PASSENGER = Mazda6ePlanSeatHeatDescription(
    key="precondition_seat_heat_passenger",
    translation_key="precondition_seat_heat_passenger",
    icon="mdi:car-seat-heater",
    options=LEVELS,
    entity_category=EntityCategory.CONFIG,
    setting="seat_heat_passenger",
)

PLAN_WEATHER_ENTITY = SelectEntityDescription(
    key="precondition_weather_entity",
    translation_key="precondition_weather_entity",
    icon="mdi:weather-partly-cloudy",
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Mazda6eConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    if not has_control(entry):
        return
    coordinator = entry.runtime_data
    async_add_entities(
        Mazda6eSeatSelect(coordinator, vid, description)
        for vid, data in coordinator.data.items()
        for description in SEATS
        if seat_supported(data, description)
    )
    async_add_entities(
        plan_entities(
            entry,
            lambda vid, p: [
                Mazda6ePlanSeatHeat(coordinator, vid, description, p)
                for description, seat in (
                    (PLAN_SEAT_HEAT, SEAT_HEAT_DRIVER),
                    (PLAN_SEAT_HEAT_PASSENGER, SEAT_HEAT_PASSENGER),
                )
                if seat_supported(coordinator.data[vid], seat)
            ],
        )
    )
    async_add_entities(
        plan_entities(
            entry,
            lambda vid, p: [Mazda6ePlanWeatherEntity(coordinator, vid, PLAN_WEATHER_ENTITY, p)],
        )
    )


class Mazda6eSeatSelect(Mazda6eControlEntity, SelectEntity):
    entity_description: Mazda6eSeatDescription

    @property
    def current_option(self) -> str | None:
        return _option(self._value(self.entity_description.field))

    async def async_select_option(self, option: str) -> None:
        description = self.entity_description
        level = _level(option)
        await self._async_command(
            self.coordinator.client.set_seat(self._vehicle_id, description.kind, description.seat, level),
            {description.field: level},
        )


class Mazda6ePlanSeatHeat(Mazda6ePlanEntity, SelectEntity):
    entity_description: Mazda6ePlanSeatHeatDescription

    @property
    def current_option(self) -> str | None:
        return _option(self.preconditioner.settings[self.entity_description.setting])

    async def async_select_option(self, option: str) -> None:
        await self.preconditioner.async_update(
            **{self.entity_description.setting: _level(option)}
        )


class Mazda6ePlanWeatherEntity(Mazda6ePlanEntity, SelectEntity):
    """Weather entity that gates the departure plans by forecast temperature."""

    @property
    def options(self) -> list[str]:
        return [NO_WEATHER_ENTITY, *sorted(self.hass.states.async_entity_ids("weather"))]

    @property
    def current_option(self) -> str | None:
        return self.preconditioner.settings.get("weather_entity") or NO_WEATHER_ENTITY

    async def async_select_option(self, option: str) -> None:
        value = None if option == NO_WEATHER_ENTITY else option
        await self.preconditioner.async_update(weather_entity=value)
