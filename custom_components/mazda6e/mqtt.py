"""Vehicle status over the car's MQTT channel (Asia/Pacific).

The Asia/Pacific gateway has no REST condition endpoint (condition/v2 answers
HTTP 404). The app reads the status over MQTT instead: a REST bootstrap on the
regional "CA" gateway returns the broker, the topics and a password; the status
request and answer are AES-encrypted with a key handed out by an application
login on the broker.

This module opens one short MQTT 5 connection per read (no persistent
listener) and maps the answer onto the condition/v2 layout, so
``VehicleStatus.from_api`` works for both regions.

Protocol handling and field mapping are adapted from
fano0001/home-assistant-mazda-6e (Apache License 2.0), which builds on
Sunek0/ha-deepal-alternative (MIT License, see LICENSE-MIT-Sunek0.txt).
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import json
import math
import ssl
import struct
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MQTT_PORT = 8883
READ_TIMEOUT = 25  # seconds for the whole exchange
MAX_PACKET = 4 * 1024 * 1024


class MazdaMqttError(Exception):
    """The MQTT status exchange failed."""


# ------------------------------------------------------------------ packets


def _mqtt_string(value: str) -> bytes:
    encoded = value.encode()
    return struct.pack("!H", len(encoded)) + encoded


def _remaining_length(length: int) -> bytes:
    result = bytearray()
    while True:
        byte = length % 128
        length //= 128
        if length:
            byte |= 0x80
        result.append(byte)
        if not length:
            return bytes(result)


def _connect_packet(client_id: str, username: str, password: str) -> bytes:
    # MQTT 5, flags: username + password + clean start, keep-alive 60 s, no properties
    payload = _mqtt_string(client_id) + _mqtt_string(username) + _mqtt_string(password)
    variable = _mqtt_string("MQTT") + bytes((5, 0xC2)) + struct.pack("!H", 60) + b"\x00"
    body = variable + payload
    return b"\x10" + _remaining_length(len(body)) + body


def _subscribe_packet(packet_id: int, topics: list[str]) -> bytes:
    payload = b"".join(_mqtt_string(topic) + b"\x01" for topic in topics)
    body = struct.pack("!H", packet_id) + b"\x00" + payload
    return b"\x82" + _remaining_length(len(body)) + body


def _publish_packet(topic: str, payload: Mapping[str, Any]) -> bytes:
    body = (
        _mqtt_string(topic)
        + b"\x00"  # no properties
        + json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    )
    return b"\x30" + _remaining_length(len(body)) + body


def _puback_packet(packet_id: int) -> bytes:
    return b"\x40\x04" + struct.pack("!H", packet_id) + b"\x00\x00"


DISCONNECT_PACKET = b"\xe0\x02\x00\x00"


async def _read_packet(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    first = (await reader.readexactly(1))[0]
    multiplier = 1
    length = 0
    while True:
        byte = (await reader.readexactly(1))[0]
        length += (byte & 0x7F) * multiplier
        if not byte & 0x80:
            break
        multiplier *= 128
        if multiplier > 128**3:
            raise MazdaMqttError("Invalid MQTT packet length")
    if length > MAX_PACKET:
        raise MazdaMqttError("MQTT packet is too large")
    return first, await reader.readexactly(length)


def _variable_integer(data: bytes, pos: int) -> tuple[int, int]:
    multiplier = 1
    value = 0
    while pos < len(data):
        byte = data[pos]
        pos += 1
        value += (byte & 0x7F) * multiplier
        if not byte & 0x80:
            return value, pos
        multiplier *= 128
        if multiplier > 128**3:
            raise MazdaMqttError("Invalid MQTT property length")
    raise MazdaMqttError("Truncated MQTT property length")


def _parse_publish(first: int, body: bytes) -> tuple[str, dict[str, Any], int | None]:
    if len(body) < 2:
        raise MazdaMqttError("Invalid MQTT publish packet")
    topic_length = struct.unpack("!H", body[:2])[0]
    qos = (first >> 1) & 0x03
    if not topic_length or qos > 1 or 2 + topic_length >= len(body):
        raise MazdaMqttError("Invalid MQTT publish header")
    pos = 2
    topic = body[pos : pos + topic_length].decode()
    pos += topic_length
    packet_id = None
    if qos:
        if pos + 2 >= len(body):
            raise MazdaMqttError("Truncated MQTT packet identifier")
        packet_id = struct.unpack("!H", body[pos : pos + 2])[0]
        pos += 2
    property_length, pos = _variable_integer(body, pos)
    pos += property_length
    if pos >= len(body):
        raise MazdaMqttError("Truncated MQTT payload")
    try:
        value = json.loads(body[pos:].decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise MazdaMqttError("Invalid MQTT payload") from err
    if not isinstance(value, dict):
        raise MazdaMqttError("Invalid MQTT payload")
    return topic, value, packet_id


# ------------------------------------------------------------------- config


def _topic_device_id(topic: str) -> str | None:
    parts = topic.split("/")
    return parts[1] if len(parts) > 2 and parts[0] == "$vdp" else None


def _topic_groups(config: Mapping[str, Any]) -> tuple[str, str, list[tuple[str, str]]]:
    """Login request/response topics and (request, response) pairs for reads."""
    infos = config.get("mqttConnectionInfos")
    if not isinstance(infos, list) or not infos or not isinstance(infos[0], dict):
        raise MazdaMqttError("MQTT configuration is incomplete")
    topic_infos = infos[0].get("topicInfos")
    if not isinstance(topic_infos, list):
        raise MazdaMqttError("MQTT topics are missing")

    login_publish = login_subscribe = None
    properties: list[tuple[str, str]] = []
    for entry in topic_infos:
        if not isinstance(entry, dict):
            continue
        msg_type = str(entry.get("msgType", "")).lower()
        pubs = [item for item in entry.get("pubTopics") or [] if isinstance(item, str)]
        subs = [item for item in entry.get("subTopics") or [] if isinstance(item, str)]
        if msg_type == "loginout":
            login_publish = next((t for t in pubs if t.endswith("/loginout/req")), None)
            login_subscribe = next((t for t in subs if t.endswith("/loginout/res")), None)
        elif msg_type == "properties":
            # only reads; set/req and command topics are never used here
            requests = [t for t in pubs if t.endswith("/properties/get/req")]
            responses = {_topic_device_id(t): t for t in subs if t.endswith("/properties/get/res")}
            for request in requests:
                response = responses.get(_topic_device_id(request))
                if response and (request, response) not in properties:
                    properties.append((request, response))

    if not login_publish or not login_subscribe or not properties:
        raise MazdaMqttError("MQTT read topics are missing")
    return login_publish, login_subscribe, properties


def _broker(config: Mapping[str, Any]) -> tuple[str, int]:
    infos = config.get("mqttConnectionInfos")
    info = infos[0] if isinstance(infos, list) and infos else None
    clusters = info.get("clusterInfos") if isinstance(info, dict) else None
    cluster = clusters[0] if isinstance(clusters, list) and clusters else None
    if not isinstance(cluster, dict):
        raise MazdaMqttError("MQTT broker configuration is missing")
    host = str(cluster.get("brokerUrl") or "").removeprefix("ssl://")
    try:
        port = int(cluster.get("brokerPort") or MQTT_PORT)
    except (TypeError, ValueError) as err:
        raise MazdaMqttError("Invalid MQTT broker port") from err
    # TLS only, to the port the app uses
    if not host or port != MQTT_PORT:
        raise MazdaMqttError("Invalid MQTT broker configuration")
    return host, port


# ------------------------------------------------------------------ payload


def _request_id(device_id: str) -> str:
    return f"{device_id}_{datetime.now(UTC).timestamp() * 1_000_000:.0f}"


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _login_payload(device_id: str, request_id: str) -> dict[str, Any]:
    return {
        "did": device_id,
        "r": request_id,
        "v": "v1.0.0",
        "mt": "loginout",
        "e": 0,
        "z": "unzip",
        "tf": 0,
        "dt": _now(),
        "sers": [
            {
                "service_code": "login",
                "params": {
                    "encryptEnable": 1,
                    "zipType": "gzip",
                    "ts": int(datetime.now(UTC).timestamp() * 1000),
                },
            }
        ],
        "b": {"ruid": device_id},
    }


def _decode_base64(value: str) -> bytes:
    return base64.b64decode(value + "=" * ((4 - len(value) % 4) % 4))


def _cipher(key: str, request_id: str) -> Cipher:
    # AES-CBC, the IV is the MD5 of the request id
    return Cipher(algorithms.AES(key.encode()), modes.CBC(hashlib.md5(request_id.encode()).digest()))


def _encrypt_services(services: list[dict[str, Any]], key: str, request_id: str) -> str:
    compressed = base64.b64encode(
        gzip.compress(json.dumps(services, separators=(",", ":"), ensure_ascii=False).encode())
    )
    padder = padding.PKCS7(128).padder()
    padded = padder.update(compressed) + padder.finalize()
    encryptor = _cipher(key, request_id).encryptor()
    return base64.b64encode(encryptor.update(padded) + encryptor.finalize()).decode()


def _decrypt_services(value: str, key: str, request_id: str) -> list[dict[str, Any]]:
    decryptor = _cipher(key, request_id).decryptor()
    padded = decryptor.update(_decode_base64(value)) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    compressed = _decode_base64((unpadder.update(padded) + unpadder.finalize()).decode())
    decoded = json.loads(gzip.decompress(compressed).decode())
    return decoded if isinstance(decoded, list) else []


def _secret(payload: Mapping[str, Any]) -> str | None:
    for item in payload.get("rs") or []:
        if not isinstance(item, dict):
            continue
        for field in ("params", "data"):
            value = item.get(field)
            if isinstance(value, dict) and isinstance(value.get("secretKey"), str):
                return value["secretKey"]
    return None


def _condition_payload(device_id: str, login_id: str, key: str, request_id: str) -> dict[str, Any]:
    services = [{"service_code": "car_condition", "params": {"fetchPropertyType": 0}}]
    return {
        "did": device_id,
        "r": request_id,
        "v": "v1.0.0",
        "mt": "properties",
        "e": 1,
        "z": "gzip",
        "tf": 0,
        "dt": _now(),
        "rt": "",
        "b": {"ruid": login_id},
        "sers": _encrypt_services(services, key, request_id),
    }


def _params(payload: Mapping[str, Any], key: str) -> dict[str, Any]:
    """Merged values of all successful services in an answer."""
    request_id = payload.get("r")
    if not isinstance(request_id, str):
        return {}
    result: dict[str, Any] = {}
    for field in ("rs", "sers"):
        encoded = payload.get(field)
        if isinstance(encoded, list):
            services = encoded
        elif isinstance(encoded, str):
            try:
                services = _decrypt_services(encoded, key, request_id)
            except (ValueError, OSError, json.JSONDecodeError):
                continue
        else:
            continue
        for service in services:
            if not isinstance(service, dict) or service.get("success") is False:
                continue
            for name in ("data", "params"):
                values = service.get(name)
                if isinstance(values, dict):
                    result.update(values)
    return result


# ------------------------------------------------------------------ mapping


def _number(value: Any) -> int | float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return int(number) if number.is_integer() else number


def _first(values: Mapping[str, Any], *keys: str) -> Any:
    return next((values[key] for key in keys if values.get(key) is not None), None)


def _enum(value: Any, mapping: Mapping[int, int]) -> int | None:
    return mapping.get(_number(value))  # type: ignore[arg-type]


def normalize_status(values: Mapping[str, Any]) -> dict[str, Any]:
    """Map MQTT car_condition fields onto the condition/v2 layout.

    Enums are only mapped where the meaning is known; anything else stays None.
    """
    updated = _first(values, "lastUpdatedTime", "lastUpdatedAt", "latestDate")
    if isinstance(updated, str):
        numeric = _number(updated)
        if numeric is not None:
            updated = numeric
        else:
            try:
                updated = int(datetime.fromisoformat(updated.replace("Z", "+00:00")).timestamp() * 1000)
            except ValueError:
                updated = None
    inside = _number(values.get("vehicleTemperature"))
    target = _number(values.get("airConditioningSetTemperature"))
    humidity = _number(values.get("innerHumidity"))
    defrost = _enum(values.get("frontDefrostStatus"), {1: 0, 2: 1})
    if values.get("frontDefrosterSwitch") is not None:
        switch = _enum(values["frontDefrosterSwitch"], {0: 0, 1: 1})
        defrost = switch if defrost is None or switch == defrost else None

    tires = {}
    for position, field, warning in (
        ("leftFront", "lfTyrePressure", "lfPressureWarning"),
        ("rightFront", "rfTyrePressure", "rfPressureWarning"),
        ("leftBack", "lrTyrePressure", "lrPressureWarning"),
        ("rightBack", "rrTyrePressure", "rrPressureWarning"),
    ):
        pressure = _number(values.get(field))
        tires[position] = {
            "pressure": int(pressure) if pressure is not None else None,
            "status": _enum(values.get(warning), {0: 0, 1: 1, 2: 2}),
        }

    seats = {}
    for position, heat_field, vent_field in (
        ("leftFront", "driverSeatHeatStatus", "driverSeatAirStatus"),
        ("rightFront", "passengerSeatHeatStatus", "passengerSeatAirStatus"),
        ("leftBack", "leftBackSeatHeatStatus", "leftBackSeatVentilateStatus"),
        ("rightBack", "rightBackSeatHeatStatus", "rightBackSeatVentilateStatus"),
    ):
        levels = {0: 0, 1: 1, 2: 2, 3: 3}
        seats[position] = {
            "heatStatus": _enum(values.get(heat_field), levels),
            "ventStatus": _enum(values.get(vent_field), levels),
        }

    charge_status = _enum(values.get("batteryChargeStatus"), {0: 0, 1: 6, 2: 4, 3: 7, 4: 1})
    if values.get("batteryChargeStatus") is None:
        charge_status = _enum(values.get("chargeStatus"), {1: 6})
    ac_plug = _enum(values.get("acChargeGunConnectionState"), {0: 0, 1: 1})
    dc_plug = _enum(values.get("dcDhargeGunConnectionState"), {0: 0, 1: 1})  # sic
    if ac_plug == 1 or dc_plug == 1:
        plugged = 1
    elif ac_plug == 0 and dc_plug == 0:
        plugged = 0
    else:
        plugged = None

    return {
        "lastUpdatedAt": _number(updated),
        "vehicleStatus": {
            "connectStatus": _enum(values.get("connectStatus"), {0: 0, 1: 1}),
            "soc": _number(_first(values, "soc", "socDsp", "remainPower")),
            "drvMileage": _number(_first(values, "remainedPowerMile", "totalResidualMileage")),
            "totalMileage": _number(values.get("totalOdometer")),
            "powerStatus": _enum(values.get("powerStatusFeedBack"), {0: 0, 2: 2}),
            "steeringWheelHeater": _enum(values.get("steeringWheelHeating"), {1: 0, 2: 1}),
            "status": _enum(values.get("carStatus"), {1: 1, 2: 2}),
        },
        "door": {
            "doors": [
                _number(values.get("driverDoor")),
                _number(values.get("passengerDoor")),
                _number(values.get("leftRearDoor")),
                _number(values.get("rightRearDoor")),
            ],
            "trunk": _number(values.get("trunk")),
            "driverLock": _enum(values.get("driverDoorLock"), {0: 0, 1: 1}),
            "passengerLock": _enum(values.get("passengerDoorLock"), {0: 0, 1: 1}),
        },
        # condition/v2 lists the rear windows first (models.WINDOW_POSITIONS);
        # the MQTT fields are named, so put them in that order.
        "window": {
            "windows": [
                _number(values.get("leftRearWindow")),
                _number(values.get("rightRearWindow")),
                _number(values.get("diverWindow")),  # sic
                _number(values.get("passengerWindow")),
            ],
            "openDegree": [
                _number(values.get("leftRearWindowDegree")),
                _number(values.get("rightRearWindowDegree")),
                _number(values.get("leftAnteriorWindowDegree")),
                _number(values.get("rightAnteriorWindowDegree")),
            ],
        },
        "tire": tires,
        "seat": seats,
        "lamp": {
            target_key: _enum(values.get(source), {0: 0, 1: 1})
            for target_key, source in (
                ("lowBeam", "lowBeam"),
                ("highBeam", "highBeam"),
                ("positionLamp", "positionLamp"),
                ("leftTurn", "turnLndicatorLeft"),  # sic
                ("rightTurn", "turnLndicatorRight"),
            )
        },
        "hvac": {
            # condition/v2 reports tenths of a degree
            "insideTemp": inside * 10 if inside is not None else None,
            "remoteTemp": target * 10 if target is not None else None,
            "acStatus": _number(values.get("airStatus")),
            "defrostStatus": defrost,
            "insideHumidity": int(humidity) if humidity is not None else None,
            "insidePm25": _number(values.get("pm25")),
        },
        "charge": {
            "chargeStatus": charge_status,
            "maxSocPercent": _number(values.get("chargeSoc")),
            "chargeConStatus": plugged,
            "chargeCurrent": _number(values.get("chargeCurrentVal")),
            "dcChargeGunConnectStatus": dc_plug,
            "acChargeCurrent": _number(_first(values, "BattACChrgInCurr", "battACChrgInCurr")),
            "dcChargeCurrent": _number(
                _first(values, "BattDCChrgInCurr", "battDCChrgInCurr", "totalCurrent")
            ),
            "remainChargeTime": _number(values.get("chargDeltMins")),
        },
    }


# ----------------------------------------------------------------- exchange


async def _open_connection(host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    context = await asyncio.to_thread(ssl.create_default_context)
    return await asyncio.open_connection(host, port, ssl=context, server_hostname=host)


async def _next_publish(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> tuple[str, dict[str, Any]]:
    """Next PUBLISH from the broker (acknowledged); other packets are skipped."""
    while True:
        first, body = await _read_packet(reader)
        if first >> 4 == 14:
            raise MazdaMqttError("MQTT broker disconnected")
        if first >> 4 != 3:
            continue
        topic, payload, packet_id = _parse_publish(first, body)
        if packet_id is not None:
            writer.write(_puback_packet(packet_id))
            await writer.drain()
        return topic, payload


async def _exchange(config: Mapping[str, Any], password: str) -> dict[str, Any]:
    host, port = _broker(config)
    login_pub, login_sub, properties = _topic_groups(config)
    login_id = _topic_device_id(login_pub)
    if not login_id:
        raise MazdaMqttError("MQTT login identity is missing")

    reader, writer = await _open_connection(host, port)
    try:
        writer.write(_connect_packet(login_id, login_id, password))
        await writer.drain()
        first, body = await _read_packet(reader)
        if first != 0x20 or len(body) < 2 or body[1] != 0:
            raise MazdaMqttError("MQTT connection was rejected")

        writer.write(_subscribe_packet(1, [login_sub, *(response for _, response in properties)]))
        await writer.drain()

        login_request = _request_id(login_id)
        writer.write(_publish_packet(login_pub, _login_payload(login_id, login_request)))
        await writer.drain()
        secret = None
        while secret is None:
            topic, payload = await _next_publish(reader, writer)
            if topic == login_sub and payload.get("r") == login_request:
                secret = _secret(payload)
                if secret is None:
                    raise MazdaMqttError("MQTT application login was rejected")

        for request_topic, response_topic in properties:
            device_id = _topic_device_id(request_topic)
            if not device_id:
                continue
            request_id = _request_id(device_id)
            writer.write(
                _publish_packet(request_topic, _condition_payload(device_id, login_id, secret, request_id))
            )
            await writer.drain()
            while True:
                topic, payload = await _next_publish(reader, writer)
                if topic == response_topic and payload.get("r") == request_id:
                    break
            values = _params(payload, secret)
            if values:
                return normalize_status(values)
        raise MazdaMqttError("MQTT returned no vehicle status")
    finally:
        try:
            writer.write(DISCONNECT_PACKET)
            await writer.drain()
        except (OSError, ConnectionError):
            pass
        writer.close()
        try:
            await writer.wait_closed()
        except (OSError, ConnectionError, ssl.SSLError):
            pass


async def async_read_status(
    config: Mapping[str, Any], password: str, *, timeout: float = READ_TIMEOUT
) -> dict[str, Any]:
    """Read one status snapshot, in the condition/v2 layout."""
    try:
        async with asyncio.timeout(timeout):
            return await _exchange(config, password)
    except TimeoutError as err:
        raise MazdaMqttError("MQTT status timed out") from err
    except (OSError, asyncio.IncompleteReadError, ssl.SSLError) as err:
        raise MazdaMqttError(f"MQTT connection failed: {err}") from err
