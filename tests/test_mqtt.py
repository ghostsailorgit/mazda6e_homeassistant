"""Asia/Pacific status over MQTT: protocol, crypto, mapping and bootstrap."""

import asyncio
import json
import struct
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from mazda6e import api as api_mod
from mazda6e import const, mqtt
from mazda6e.models import VehicleStatus

from test_api import FakeBackend

KEY = "0123456789abcdef"
PASSWORD = "mqtt-password"


def connection_config(port: int = 8883) -> dict:
    return {
        "mqttConnectionInfos": [
            {
                "clusterInfos": [{"brokerUrl": "ssl://broker.example", "brokerPort": str(port)}],
                "topicInfos": [
                    {
                        "msgType": "loginout",
                        "pubTopics": ["$vdp/login-dev/loginout/req"],
                        "subTopics": ["$vdp/login-dev/loginout/res"],
                    },
                    {
                        "msgType": "properties",
                        "pubTopics": [
                            "$vdp/car-dev/properties/set/req",
                            "$vdp/car-dev/properties/get/req",
                        ],
                        "subTopics": [
                            "$vdp/car-dev/properties/get/res",
                            "$vdp/car-dev/properties/report",
                        ],
                    },
                    {
                        "msgType": "commands",
                        "pubTopics": ["$vdp/car-dev/commands/req"],
                        "subTopics": ["$vdp/car-dev/commands/res"],
                    },
                ],
            }
        ]
    }


CAR_VALUES = {
    "socDsp": "72",
    "remainedPowerMile": "310",
    "totalOdometer": "1200.5",
    "driverDoor": 1,
    "passengerDoor": 0,
    "leftRearDoor": 0,
    "rightRearDoor": 0,
    "trunk": 0,
    "driverDoorLock": 0,
    "passengerDoorLock": 0,
    "diverWindow": 0,
    "passengerWindow": 1,
    "leftRearWindow": 0,
    "rightRearWindow": 0,
    "vehicleTemperature": "23.5",
    "airConditioningSetTemperature": 21,
    "airStatus": 1,
    "batteryChargeStatus": 1,
    "acChargeGunConnectionState": 1,
    "chargeSoc": 90,
    "chargDeltMins": 45,
    "lfTyrePressure": 250,
    "lastUpdatedAt": 1765720000000,
}


# --------------------------------------------------------------- fake broker


def _packet(first: int, body: bytes) -> bytes:
    return bytes([first]) + mqtt._remaining_length(len(body)) + body


def _publish(topic: str, payload: dict, packet_id: int | None = None) -> bytes:
    body = mqtt._mqtt_string(topic)
    if packet_id is not None:
        body += struct.pack("!H", packet_id)
    body += b"\x00" + json.dumps(payload).encode()
    return _packet(0x32 if packet_id is not None else 0x30, body)


def _read_published(body: bytes) -> tuple[str, dict]:
    topic_length = struct.unpack("!H", body[:2])[0]
    topic = body[2 : 2 + topic_length].decode()
    return topic, json.loads(body[2 + topic_length + 1 :])


class FakeBroker:
    """Plays the Mazda broker for one exchange and records what it saw."""

    def __init__(self, values: dict | None = CAR_VALUES, login_ok: bool = True) -> None:
        self.values = values
        self.login_ok = login_ok
        self.seen: dict = {"publish_topics": [], "pubacks": 0}

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            first, body = await mqtt._read_packet(reader)
            assert first == 0x10
            self.seen["connect"] = body
            writer.write(_packet(0x20, b"\x00\x00\x00"))
            first, body = await mqtt._read_packet(reader)
            assert first == 0x82
            self.seen["subscribe"] = body
            writer.write(_packet(0x90, b"\x00\x01\x00\x01\x01"))
            # a stray report before the login answer must be skipped
            writer.write(_publish("$vdp/car-dev/properties/report", {"r": "x"}))

            while True:
                first, body = await mqtt._read_packet(reader)
                kind = first >> 4
                if kind == 14:
                    self.seen["disconnect"] = True
                    break
                if kind == 4:
                    self.seen["pubacks"] += 1
                    continue
                topic, payload = _read_published(body)
                self.seen["publish_topics"].append(topic)
                if topic.endswith("/loginout/req"):
                    rs = [{"params": {"secretKey": KEY}}] if self.login_ok else [{"params": {}}]
                    writer.write(_publish("$vdp/login-dev/loginout/res", {"r": payload["r"], "rs": rs}, 7))
                elif topic.endswith("/properties/get/req"):
                    services = mqtt._decrypt_services(payload["sers"], KEY, payload["r"])
                    self.seen["request_services"] = services
                    answer = [{"service_code": "car_condition", "data": self.values or {}}]
                    # an answer to another request first: must be ignored
                    writer.write(
                        _publish(
                            "$vdp/car-dev/properties/get/res",
                            {"r": "other", "sers": mqtt._encrypt_services(answer, KEY, "other")},
                        )
                    )
                    writer.write(
                        _publish(
                            "$vdp/car-dev/properties/get/res",
                            {"r": payload["r"], "sers": mqtt._encrypt_services(answer, KEY, payload["r"])},
                        )
                    )
                await writer.drain()
        except asyncio.IncompleteReadError:
            pass
        finally:
            writer.close()


async def _with_broker(broker: FakeBroker, monkeypatch, coro_fn):
    server = await asyncio.start_server(broker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    async def plain_tcp(host, port_):
        assert (host, port_) == ("broker.example", 8883)
        return await asyncio.open_connection("127.0.0.1", port)

    monkeypatch.setattr(mqtt, "_open_connection", plain_tcp)
    try:
        return await coro_fn()
    finally:
        server.close()
        await server.wait_closed()


# --------------------------------------------------------------------- tests


def test_crypto_round_trip():
    services = [{"service_code": "car_condition", "params": {"soc": 72}}]
    encrypted = mqtt._encrypt_services(services, KEY, "request-id")
    assert mqtt._decrypt_services(encrypted, KEY, "request-id") == services


def test_topic_groups_only_read_topics():
    login_pub, login_sub, properties = mqtt._topic_groups(connection_config())
    assert login_pub == "$vdp/login-dev/loginout/req"
    assert login_sub == "$vdp/login-dev/loginout/res"
    assert properties == [("$vdp/car-dev/properties/get/req", "$vdp/car-dev/properties/get/res")]


def test_broker_must_be_tls_port():
    with pytest.raises(mqtt.MazdaMqttError):
        mqtt._broker(connection_config(port=1883))


def test_normalized_status_fits_the_model():
    status = VehicleStatus.from_api(mqtt.normalize_status(CAR_VALUES))
    assert status.soc == 72
    assert status.range_km == 310
    assert status.odometer_km == 1200.5
    assert status.doors_open["front_left"] is True
    assert status.windows_open == {
        "rear_left": False, "rear_right": False, "front_left": False, "front_right": True
    }
    assert status.driver_locked is True
    assert status.trunk_open is False
    assert status.inside_temperature == 23.5
    assert status.target_temperature == 21
    assert status.climate_on is True
    assert status.charge_status == "charging"
    assert status.plugged_in is True
    assert status.charge_limit == 90
    assert status.remaining_charge_minutes == 45
    assert status.tire_pressure_bar["front_left"] == 2.5
    assert status.last_update is not None


def test_unknown_enums_stay_unknown():
    status = mqtt.normalize_status({"driverDoorLock": 2, "ChrgSts": 6})
    assert status["door"]["driverLock"] is None
    assert status["charge"]["chargeStatus"] is None


def test_read_status_against_fake_broker(monkeypatch):
    broker = FakeBroker()

    async def run():
        return await mqtt.async_read_status(connection_config(), PASSWORD)

    status = asyncio.run(_with_broker(broker, monkeypatch, run))

    assert status["vehicleStatus"]["soc"] == 72
    assert b"login-dev" in broker.seen["connect"] and PASSWORD.encode() in broker.seen["connect"]
    assert broker.seen["request_services"] == [
        {"service_code": "car_condition", "params": {"fetchPropertyType": 0}}
    ]
    # never writes or commands
    assert all("/set/" not in t and "/commands/" not in t for t in broker.seen["publish_topics"])
    assert broker.seen["pubacks"] == 1  # the QoS 1 login answer
    assert broker.seen.get("disconnect") is True


def test_rejected_application_login(monkeypatch):
    broker = FakeBroker(login_ok=False)

    async def run():
        return await mqtt.async_read_status(connection_config(), PASSWORD)

    with pytest.raises(mqtt.MazdaMqttError, match="login"):
        asyncio.run(_with_broker(broker, monkeypatch, run))


def test_empty_answer_is_an_error(monkeypatch):
    broker = FakeBroker(values=None)

    async def run():
        return await mqtt.async_read_status(connection_config(), PASSWORD)

    with pytest.raises(mqtt.MazdaMqttError, match="no vehicle status"):
        asyncio.run(_with_broker(broker, monkeypatch, run))


def test_silent_broker_times_out(monkeypatch):
    async def silent(reader, writer):
        await reader.read()

    async def run():
        server = await asyncio.start_server(silent, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]

        async def plain_tcp(host, port_):
            return await asyncio.open_connection("127.0.0.1", port)

        monkeypatch.setattr(mqtt, "_open_connection", plain_tcp)
        try:
            await mqtt.async_read_status(connection_config(), PASSWORD, timeout=0.3)
        finally:
            server.close()

    with pytest.raises(mqtt.MazdaMqttError, match="timed out"):
        asyncio.run(run())


# ---------------------------------------------------------- client bootstrap


class FakeCaBackend(FakeBackend):
    """Adds the CA gateway that hands out the broker config and password."""

    def __init__(self, bootstrap_ok: bool = True) -> None:
        super().__init__()
        self.bootstrap_ok = bootstrap_ok
        self.ca_requests: list[tuple[str, dict, str | None]] = []

    async def handle(self, request: web.Request) -> web.Response:
        path = request.match_info["path"]
        if not path.startswith("ca/"):
            return await super().handle(request)
        self.calls.append(path)
        if request.headers.get("authorization") != self.valid_token:
            return web.json_response({"success": False, "code": api_mod.CODE_TOKEN_EXPIRED})
        body = await request.json()
        self.ca_requests.append((path, body, request.headers.get("X-Tsp-User-Token")))
        if not self.bootstrap_ok:
            return web.json_response({"success": False, "code": "X", "msg": "nope"})
        if path.endswith("getConnConf"):
            return web.json_response({"success": True, "data": connection_config()})
        if path.endswith("getAuthTokenByUserId"):
            return web.json_response({"success": True, "data": {"authToken": PASSWORD}})
        return web.Response(status=404)


async def _with_asia_client(backend: FakeCaBackend, fn, **kwargs):
    server = TestServer(backend.app())
    await server.start_server()
    base = str(server.make_url("")).rstrip("/")
    try:
        const.BASE_URLS["test-asia"] = base
        const.MQTT_STATUS_URLS["test-asia"] = f"{base}/ca"
        async with aiohttp.ClientSession() as session:
            client = api_mod.Mazda6eClient(session, "test-asia", "dev-1", **kwargs)
            return await fn(client)
    finally:
        const.BASE_URLS.pop("test-asia", None)
        const.MQTT_STATUS_URLS.pop("test-asia", None)
        await server.close()


def test_asia_status_uses_bootstrap_and_mqtt(monkeypatch):
    backend = FakeCaBackend()
    read = AsyncMock(return_value=mqtt.normalize_status(CAR_VALUES))
    monkeypatch.setattr(api_mod, "async_read_status", read)

    async def run(client):
        return await client.get_status("42")

    # expired token: refreshed once, then the bootstrap goes through
    status = asyncio.run(
        _with_asia_client(backend, run, token="old|tsp-old", refresh_token="r1")
    )

    assert status.soc == 72
    assert not any("condition/v2" in call for call in backend.calls)
    paths = [path for path, _, _ in backend.ca_requests]
    assert paths == [
        "ca/vot-connect-conf-center/api/device/getConnConf",
        "ca/vot-connect-auth-center/api/auth/getAuthTokenByUserId",
    ]
    conn_body = backend.ca_requests[0][1]
    assert conn_body == {"tuid": "", "carId": "42", "deviceId": "dev1", "deviceType": "1"}
    # token t2 after the refresh has no "|": the whole token is the TSP part
    assert backend.ca_requests[0][2] == "t2"
    read.assert_awaited_once_with(connection_config(), PASSWORD)


def test_tsp_header_is_the_last_token_part():
    client = api_mod.Mazda6eClient(None, "asia", "dev-1", token="first|tsp-token")
    assert client._headers(tsp=True)["X-Tsp-User-Token"] == "tsp-token"
    assert "X-Tsp-User-Token" not in client._headers()


def test_asia_bootstrap_error_is_an_mqtt_status_error(monkeypatch):
    backend = FakeCaBackend(bootstrap_ok=False)
    monkeypatch.setattr(api_mod, "async_read_status", AsyncMock())

    async def run(client):
        with pytest.raises(api_mod.MazdaMqttStatusError):
            await client.get_status("42")

    asyncio.run(_with_asia_client(backend, run, token="t1"))


def test_asia_mqtt_failure_is_an_mqtt_status_error(monkeypatch):
    backend = FakeCaBackend()
    monkeypatch.setattr(
        api_mod, "async_read_status", AsyncMock(side_effect=mqtt.MazdaMqttError("timed out"))
    )

    async def run(client):
        with pytest.raises(api_mod.MazdaMqttStatusError, match="timed out"):
            await client.get_status("42")

    asyncio.run(_with_asia_client(backend, run, token="t1"))


def test_europe_keeps_rest_status():
    assert "europe" not in const.MQTT_STATUS_URLS
    assert const.REGION_ASIA in const.MQTT_STATUS_URLS
