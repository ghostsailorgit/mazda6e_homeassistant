"""Direct remote controls: buttons, number, switches, selects, covers, times."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_EMAIL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mazda6e.api import (
    FLASH_AND_HONK,
    FLASH_ONLY,
    MazdaNotFoundError,
    MazdaPinError,
)
from custom_components.mazda6e.button import STATUS_UPLOAD_DELAY
from custom_components.mazda6e.const import (
    CONF_CONTROL_PRIVATE_KEY,
    CONF_DEVICE_ID,
    CONF_REFRESH_TOKEN,
    CONF_REGION,
    CONF_TOKEN,
    DOMAIN,
)
from custom_components.mazda6e.diagnostics import async_get_config_entry_diagnostics
from custom_components.mazda6e.models import Vehicle, VehicleStatus

CLIENT = "custom_components.mazda6e.api.Mazda6eClient"
VEHICLE = Vehicle(vehicle_id="42", vin="VIN0001", model_name="MAZDA 6e")
# As a real car reports it: no time zone or time format.
CHARGE_PLAN = {
    "planId": 5,
    "planType": 1,
    "isValid": 1,
    "startTime": "2300",
    "startSwitch": 1,
    "endTime": "0600",
    "endSwitch": 1,
}
COMMANDS = (
    "request_status_update",
    "flash_and_honk",
    "set_charge_limit",
    "set_seat",
    "set_steering_wheel_heat",
    "set_defrost",
    "set_windows",
    "set_trunk",
    "set_battery_preheat",
    "set_charge_plan",
    "set_charge_plan_enabled",
)


def _status() -> VehicleStatus:
    return VehicleStatus.from_api(
        {
            "charge": {"maxSocPercent": 80, "chargePlanList": [dict(CHARGE_PLAN)]},
            "seat": {"leftFront": {"heatStatus": 0, "ventStatus": 0}},
            "hvac": {"defrostStatus": 0},
            "window": {"windows": [0, 0, 0, 0]},
            "door": {"trunk": 0},
        }
    )


@pytest.fixture
def client():
    mocks = {name: AsyncMock() for name in COMMANDS}
    with (
        patch(f"{CLIENT}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{CLIENT}.get_status", AsyncMock(side_effect=lambda _v: _status())),
        patch(
            f"{CLIENT}.get_battery_preheat_plan",
            AsyncMock(return_value={"planId": 7, "planType": 0, "isValid": 0, "endData": "20260928060000"}),
        ),
        patch.multiple(CLIENT, **mocks),
    ):
        yield mocks


def _entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="a@b.c",
        data={
            CONF_EMAIL: "a@b.c",
            CONF_REGION: "europe",
            CONF_DEVICE_ID: "dev",
            CONF_TOKEN: "t",
            CONF_REFRESH_TOKEN: "r",
            CONF_CONTROL_PRIVATE_KEY: "KEY",
        },
    )


async def _setup(hass: HomeAssistant, functions: set[str] | None = None) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with patch(f"{CLIENT}.get_functions", AsyncMock(return_value=functions or set())):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


async def _call(hass, domain, service, entity_id, **data):
    await hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True)


async def test_buttons(hass: HomeAssistant, client) -> None:
    await _setup(hass)
    await _call(hass, "button", "press", "button.mazda_6e_request_status_update")
    client["request_status_update"].assert_awaited_once_with("42")
    async_fire_time_changed(hass, dt_util.utcnow() + STATUS_UPLOAD_DELAY)
    await hass.async_block_till_done()
    await _call(hass, "button", "press", "button.mazda_6e_flash_lights")
    await _call(hass, "button", "press", "button.mazda_6e_flash_and_honk")
    assert [c.args for c in client["flash_and_honk"].await_args_list] == [("42", FLASH_ONLY), ("42", FLASH_AND_HONK)]


async def test_charge_limit(hass: HomeAssistant, client) -> None:
    await _setup(hass)
    assert hass.states.get("number.mazda_6e_set_charge_limit").state == "80"
    await _call(hass, "number", "set_value", "number.mazda_6e_set_charge_limit", value=90)
    client["set_charge_limit"].assert_awaited_once_with("42", 90)
    assert hass.states.get("number.mazda_6e_set_charge_limit").state == "90"


async def test_seat_and_switches(hass: HomeAssistant, client) -> None:
    await _setup(hass)
    await _call(hass, "select", "select_option", "select.mazda_6e_seat_heating_driver", option="3")
    await _call(hass, "select", "select_option", "select.mazda_6e_seat_ventilation_passenger", option="off")
    assert [c.args for c in client["set_seat"].await_args_list] == [
        ("42", "heat", "driver", 3),
        ("42", "wind", "passenger", 0),
    ]
    assert hass.states.get("select.mazda_6e_seat_heating_driver").state == "3"

    await _call(hass, "switch", "turn_on", "switch.mazda_6e_defrost_windscreen")
    client["set_defrost"].assert_awaited_once_with("42", True)
    await _call(hass, "switch", "turn_on", "switch.mazda_6e_steering_wheel_heating")
    client["set_steering_wheel_heat"].assert_awaited_once_with("42", True)


async def test_seats_follow_function_config(hass: HomeAssistant, client) -> None:
    await _setup(hass, functions={"#driverSeatHeat", "ACSW"})
    assert hass.states.get("select.mazda_6e_seat_heating_driver") is not None
    assert hass.states.get("select.mazda_6e_seat_heating_passenger") is None
    assert hass.states.get("select.mazda_6e_seat_ventilation_driver") is None
    assert hass.states.get("button.mazda_6e_flash_and_honk") is None  # no #findCar


async def test_seat_heating_from_status_without_seat_codes(hass: HomeAssistant, client) -> None:
    # A European Mazda 6e lists no seat code in its function-config, but reports
    # seat heating and ventilation in its status and accepts both commands.
    await _setup(hass, functions={"#findCar", "ACSW"})
    assert hass.states.get("select.mazda_6e_seat_heating_driver") is not None
    assert hass.states.get("select.mazda_6e_seat_ventilation_driver") is not None
    assert hass.states.get("select.mazda_6e_pre_conditioning_driver_seat_heating") is not None
    # The status reports nothing for the passenger seat.
    assert hass.states.get("select.mazda_6e_seat_heating_passenger") is None
    assert hass.states.get("select.mazda_6e_seat_ventilation_passenger") is None

    await _call(hass, "select", "select_option", "select.mazda_6e_seat_heating_driver", option="1")
    await _call(hass, "select", "select_option", "select.mazda_6e_seat_ventilation_driver", option="2")
    assert [c.args for c in client["set_seat"].await_args_list] == [
        ("42", "heat", "driver", 1),
        ("42", "wind", "driver", 2),
    ]


async def test_diagnostics_list_function_codes(hass: HomeAssistant, client) -> None:
    await _setup(hass, functions={"ACSW", "#findCar"})
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["vehicles"]["vehicle_0"]["functions"] == ["#findCar", "ACSW"]


async def test_covers_need_pin(hass: HomeAssistant, client) -> None:
    await _setup(hass)
    assert hass.states.get("cover.mazda_6e_windows_ventilation").state == "closed"
    await _call(hass, "cover", "open_cover", "cover.mazda_6e_windows_ventilation")
    client["set_windows"].assert_awaited_once_with("42", True)
    assert hass.states.get("cover.mazda_6e_windows_ventilation").state == "open"

    client["set_trunk"].side_effect = MazdaPinError("no pin")
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "cover", "open_cover", "cover.mazda_6e_tailgate")
    assert err.value.translation_key == "pin_missing"
    assert hass.states.get("cover.mazda_6e_tailgate").state == "closed"


async def test_car_plans(hass: HomeAssistant, client) -> None:
    await _setup(hass)
    await _call(hass, "time", "set_value", "time.mazda_6e_charging_schedule_start", time="22:30")
    _, plan = client["set_charge_plan"].await_args.args
    assert plan["planId"] == 5
    assert client["set_charge_plan"].await_args.kwargs == {"start": "2230", "end": "0600"}

    assert hass.states.get("switch.mazda_6e_end_charging_at_end_time").state == "on"
    await _call(hass, "switch", "turn_off", "switch.mazda_6e_end_charging_at_end_time")
    _, plan = client["set_charge_plan"].await_args.args
    assert plan["planId"] == 5
    # the reported times are sent again, only endSwitch changes
    assert client["set_charge_plan"].await_args.kwargs == {"start": "2300", "end": "0600", "end_enabled": False}
    await _call(hass, "switch", "turn_on", "switch.mazda_6e_end_charging_at_end_time")
    assert client["set_charge_plan"].await_args.kwargs["end_enabled"] is True

    assert hass.states.get("switch.mazda_6e_charging_schedule_car_plan").state == "on"
    await _call(hass, "switch", "turn_off", "switch.mazda_6e_charging_schedule_car_plan")
    client["set_charge_plan_enabled"].assert_awaited_once_with("42", 5, False)
    assert hass.states.get("switch.mazda_6e_charging_schedule_car_plan").state == "off"

    await _call(hass, "switch", "turn_on", "switch.mazda_6e_battery_preheating_car_plan")
    vid, plan, end = client["set_battery_preheat"].await_args.args
    assert (vid, plan["planId"], end) == ("42", 7, "20260928060000")
    await _call(hass, "switch", "turn_off", "switch.mazda_6e_battery_preheating_car_plan")
    assert client["set_battery_preheat"].await_args.args[2] is None


PREHEAT_PLAN = {"planId": 7, "planType": 0, "isValid": 0, "endData": "20260928060000"}


async def test_optional_endpoints_missing_in_region(hass: HomeAssistant, client, caplog) -> None:
    """Asia/Pacific: heating plans and function config answer 404 (issue #34).

    The car is set up anyway, the preheat entities are left out, each warning
    is logged once, and the entities appear once the endpoint answers.
    """
    get_functions = AsyncMock(side_effect=MazdaNotFoundError("HTTP 404 for function-config"))
    get_plan = AsyncMock(side_effect=MazdaNotFoundError("HTTP 404 for heating-plans/query/list"))
    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(f"{CLIENT}.get_functions", get_functions),
        patch(f"{CLIENT}.get_battery_preheat_plan", get_plan),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        coordinator = entry.runtime_data
        assert coordinator.data["42"].battery_preheat_plan is None
        assert coordinator.data["42"].functions == set()
        # status-based entities and commands are unaffected
        assert hass.states.get("switch.mazda_6e_charging_schedule_car_plan").state == "on"
        assert hass.states.get("switch.mazda_6e_battery_preheating_car_plan") is None
        assert caplog.text.count("does not offer the battery preheat plan") == 1
        assert caplog.text.count("does not offer the function config") == 1

        # warned once per car and endpoint, not on every poll
        await coordinator.async_refresh()
        assert coordinator.last_update_success is True
        assert caplog.text.count("does not offer the battery preheat plan") == 1
        assert caplog.text.count("does not offer the function config") == 1
        # a missing function config is asked again, a missing plan too
        assert get_functions.await_count == 2
        assert get_plan.await_count == 2

        # the endpoint answers later: the entry reloads and adds the entities
        get_functions.side_effect = None
        get_functions.return_value = set()
        get_plan.side_effect = None
        get_plan.return_value = dict(PREHEAT_PLAN)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert "battery preheat plan is available again" in caplog.text
        assert entry.state is ConfigEntryState.LOADED
        assert entry.runtime_data.data["42"].battery_preheat_plan["planId"] == 7
        assert hass.states.get("switch.mazda_6e_battery_preheating_car_plan") is not None


async def test_optional_endpoint_back_without_data_does_not_reload(hass: HomeAssistant, client) -> None:
    """A heating plan list that answers but holds no plan adds no entities: no reload."""
    get_plan = AsyncMock(side_effect=MazdaNotFoundError("HTTP 404 for heating-plans/query/list"))
    entry = _entry()
    entry.add_to_hass(hass)
    with patch(f"{CLIENT}.get_battery_preheat_plan", get_plan):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = entry.runtime_data
        get_plan.side_effect = None
        get_plan.return_value = None
        with patch.object(hass.config_entries, "async_schedule_reload") as reload:
            await coordinator.async_refresh()
        reload.assert_not_called()
        assert entry.runtime_data is coordinator
