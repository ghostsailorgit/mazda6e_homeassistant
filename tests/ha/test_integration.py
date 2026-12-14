"""Config flow and setup tests against a real Home Assistant core."""

from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mazda6e.api import (
    MazdaAuthError,
    MazdaMqttStatusError,
    MazdaNotFoundError,
    MazdaRefreshError,
)
from custom_components.mazda6e.const import (
    CONF_DEVICE_ID,
    CONF_REFRESH_TOKEN,
    CONF_REGION,
    CONF_STORE_PASSWORD,
    CONF_TOKEN,
    DOMAIN,
)
from custom_components.mazda6e.coordinator import REFRESH_GRACE
from custom_components.mazda6e.models import Vehicle, VehicleStatus

CLIENT = "custom_components.mazda6e.api.Mazda6eClient"

STATUS = VehicleStatus.from_api(
    {
        "vehicleStatus": {"soc": 81, "drvMileage": 400, "status": 2},
        "charge": {"chargeStatus": 6, "chargeConStatus": 1, "chargeCurrent": 16},
        "door": {"doors": [0, 0, 0, 0], "trunk": 1, "driverLock": 0, "passengerLock": 0},
        "window": {"windows": [0, 0, 0, 0]},
    }
)
VEHICLE = Vehicle(vehicle_id="42", vin="VIN0001", model_name="MAZDA 6e")


async def test_config_flow_with_email_code(hass: HomeAssistant) -> None:
    with (
        patch(f"{CLIENT}.login", AsyncMock(return_value=True)) as login,
        patch(f"{CLIENT}.request_device_code", AsyncMock()) as request_code,
        patch(f"{CLIENT}.verify_device_code", AsyncMock()) as verify,
        patch("custom_components.mazda6e.async_setup_entry", AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_EMAIL: "Me@Example.com", CONF_PASSWORD: "pw", CONF_REGION: "europe"},
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "verify"
        login.assert_awaited_once()
        request_code.assert_awaited_once_with("Me@Example.com")

        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "123456"})
        verify.assert_awaited_once_with("Me@Example.com", "123456")

    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.unique_id == "me@example.com"
    assert entry.data[CONF_DEVICE_ID]
    assert CONF_PASSWORD not in entry.data  # opt-in only


async def test_config_flow_stores_password_when_asked(hass: HomeAssistant) -> None:
    with (
        patch(f"{CLIENT}.login", AsyncMock(return_value=False)),
        patch("custom_components.mazda6e.async_setup_entry", AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_EMAIL: "a@b.c",
                CONF_PASSWORD: "pw",
                CONF_REGION: "europe",
                CONF_STORE_PASSWORD: True,
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].data[CONF_PASSWORD] == "pw"


async def test_config_flow_invalid_auth(hass: HomeAssistant) -> None:
    with patch(f"{CLIENT}.login", AsyncMock(side_effect=MazdaAuthError("no"))):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_EMAIL: "a@b.c", CONF_PASSWORD: "bad", CONF_REGION: "europe"},
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


def _entry(password: str | None = "pw") -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="a@b.c",
        data={
            CONF_EMAIL: "a@b.c",
            CONF_PASSWORD: password,
            CONF_REGION: "europe",
            CONF_DEVICE_ID: "dev",
            CONF_TOKEN: "t",
            CONF_REFRESH_TOKEN: "r",
        },
    )


async def test_setup_creates_entities(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(f"{CLIENT}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{CLIENT}.get_status", AsyncMock(return_value=STATUS)),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert hass.states.get("sensor.mazda_6e_battery_level").state == "81"
    assert hass.states.get("sensor.mazda_6e_charging_current_sum_of_phases").state == "16.0"
    assert hass.states.get("sensor.mazda_6e_charging_status").state == "charging"
    assert hass.states.get("binary_sensor.mazda_6e_lock").state == "off"  # locked
    assert hass.states.get("binary_sensor.mazda_6e_trunk").state == "on"
    assert hass.states.get("binary_sensor.mazda_6e_doors").state == "on"
    assert hass.states.get("binary_sensor.mazda_6e_windows").state == "off"
    assert hass.states.get("binary_sensor.mazda_6e_charging").state == "on"


async def test_setup_without_condition_endpoint(hass: HomeAssistant, caplog) -> None:
    """Asia/Pacific: condition/v2 is 404; the car is set up without status (issue #34)."""
    entry = _entry()
    entry.add_to_hass(hass)
    get_status = AsyncMock(side_effect=MazdaNotFoundError("HTTP 404 for condition/v2"))
    with (
        patch(f"{CLIENT}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{CLIENT}.get_status", get_status),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.LOADED
        assert hass.states.get("sensor.mazda_6e_battery_level").state == "unknown"
        coordinator = entry.runtime_data
        assert coordinator.data["42"].status_available is False
        assert caplog.text.count("has no vehicle status") == 1

        # warned once, not on every poll
        await coordinator.async_refresh()
        assert caplog.text.count("has no vehicle status") == 1

        # status comes back once the backend offers it
        get_status.side_effect = None
        get_status.return_value = STATUS
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert coordinator.data["42"].status_available is True
    assert hass.states.get("sensor.mazda_6e_battery_level").state == "81"


async def test_mqtt_status_failure(hass: HomeAssistant) -> None:
    """Asia/Pacific over MQTT: a failed read does not block setup, later it keeps values."""
    entry = _entry()
    entry.add_to_hass(hass)
    get_status = AsyncMock(side_effect=MazdaMqttStatusError("MQTT status timed out"))
    with (
        patch(f"{CLIENT}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{CLIENT}.get_status", get_status),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.LOADED
        coordinator = entry.runtime_data
        assert coordinator.data["42"].status_available is False

        get_status.side_effect = None
        get_status.return_value = STATUS
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get("sensor.mazda_6e_battery_level").state == "81"
        assert coordinator.data["42"].status_available is True

        # once there are values, a failed read is a normal failed update
        get_status.side_effect = MazdaMqttStatusError("MQTT status timed out")
        await coordinator.async_refresh()
        assert coordinator.last_update_success is False
        assert coordinator.data["42"].status.soc == 81


async def test_entry_without_password_needs_no_login(hass: HomeAssistant) -> None:
    entry = _entry(password=None)
    entry.add_to_hass(hass)
    with (
        patch(f"{CLIENT}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{CLIENT}.get_status", AsyncMock(return_value=STATUS)),
        patch(f"{CLIENT}.get_functions", AsyncMock(return_value=set())),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert not hass.config_entries.flow.async_progress()


async def test_reconfigure_turns_on_stored_password(hass: HomeAssistant) -> None:
    entry = _entry(password=None)
    entry.add_to_hass(hass)
    with (
        patch(f"{CLIENT}.login", _fake_login),
        patch("custom_components.mazda6e.async_setup_entry", AsyncMock(return_value=True)),
    ):
        result = await entry.start_reconfigure_flow(hass)
        assert result["step_id"] == "user"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_EMAIL: "a@b.c",
                CONF_PASSWORD: "pw",
                CONF_REGION: "europe",
                CONF_STORE_PASSWORD: True,
            },
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_PASSWORD] == "pw"
    assert entry.data[CONF_DEVICE_ID] == "dev"  # same device, no new e-mail code


async def test_reconfigure_with_other_account_aborts(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with patch(f"{CLIENT}.login", _fake_login):
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_EMAIL: "other@b.c", CONF_PASSWORD: "pw", CONF_REGION: "europe"},
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unique_id_mismatch"
    assert entry.data[CONF_TOKEN] == "t"


async def test_reauth_can_turn_off_stored_password(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(f"{CLIENT}.login", _fake_login),
        patch("custom_components.mazda6e.async_setup_entry", AsyncMock(return_value=True)),
    ):
        result = await entry.start_reauth_flow(hass)
        # the checkbox shows what the entry has
        schema = result["data_schema"].schema
        key = next(k for k in schema if k == CONF_STORE_PASSWORD)
        assert key.default() is True
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_EMAIL: "a@b.c",
                CONF_PASSWORD: "pw",
                CONF_REGION: "europe",
                CONF_STORE_PASSWORD: False,
            },
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert CONF_PASSWORD not in entry.data


async def test_expired_login_starts_reauth(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with patch(f"{CLIENT}.get_vehicles", AsyncMock(side_effect=MazdaAuthError("expired"))):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == config_entries.SOURCE_REAUTH for f in flows)


async def test_refused_refresh_retries_before_reauth(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    status = AsyncMock(return_value=STATUS)
    with (
        patch(f"{CLIENT}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{CLIENT}.get_status", status),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = entry.runtime_data

        def reauth_flows() -> list:
            return [
                f
                for f in hass.config_entries.flow.async_progress()
                if f["context"]["source"] == config_entries.SOURCE_REAUTH
            ]

        status.side_effect = MazdaRefreshError("Token refresh failed: X busy", "X")
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert not coordinator.last_update_success
        assert not reauth_flows()

        # backend is back: the counter resets
        status.side_effect = None
        await coordinator.async_refresh()
        assert coordinator.last_update_success
        assert coordinator._refresh_failed_since is None

        # refused for longer than the grace period: ask for a new login
        status.side_effect = MazdaRefreshError("Token refresh failed: X revoked", "X")
        await coordinator.async_refresh()
        coordinator._refresh_failed_since -= REFRESH_GRACE
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert reauth_flows()


async def test_token_update_does_not_reload(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(f"{CLIENT}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{CLIENT}.get_status", AsyncMock(return_value=STATUS)),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = entry.runtime_data
        await coordinator.client._store_tokens({"token": "t2", "refreshToken": "r2"})
        await hass.async_block_till_done()
        assert entry.data[CONF_TOKEN] == "t2"
        assert entry.runtime_data is coordinator

        hass.config_entries.async_update_entry(entry, options={CONF_SCAN_INTERVAL: 10})
        await hass.async_block_till_done()
        assert coordinator.update_interval.total_seconds() == 600


async def _fake_login(self, email: str, password: str, public_key: str) -> bool:
    self.token, self.refresh_token = "t-new", "r-new"
    return False  # known device, no e-mail code


async def _reauth(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    with patch(f"{CLIENT}.login", _fake_login):
        result = await entry.start_reauth_flow(hass)
        assert result["step_id"] == "user"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_EMAIL: "a@b.c", CONF_PASSWORD: "pw", CONF_REGION: "europe"},
        )
        await hass.async_block_till_done()
    return result


async def test_reauth_of_loaded_entry_reloads_via_listener(hass: HomeAssistant, caplog) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(f"{CLIENT}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{CLIENT}.get_status", AsyncMock(return_value=STATUS)),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        old = entry.runtime_data
        result = await _reauth(hass, entry)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.state is config_entries.ConfigEntryState.LOADED
    # reloaded with the new login
    assert entry.runtime_data is not old
    assert entry.runtime_data.client.token == "t-new"
    assert entry.data[CONF_TOKEN] == "t-new"
    # HA 2026.12 drops the reload of entries with an update listener
    assert "should use it for scheduling a reload" not in caplog.text


async def test_reauth_after_failed_setup_loads_entry(hass: HomeAssistant, caplog) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with patch(f"{CLIENT}.get_vehicles", AsyncMock(side_effect=MazdaAuthError("expired"))):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR

    with (
        patch(f"{CLIENT}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{CLIENT}.get_status", AsyncMock(return_value=STATUS)),
    ):
        result = await _reauth(hass, entry)

    assert result["reason"] == "reauth_successful"
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.runtime_data.client.token == "t-new"
    assert "should use it for scheduling a reload" not in caplog.text
