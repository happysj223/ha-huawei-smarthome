"""User-contributed protocol for Huawei product ZG24.

Device: 华为蓝牙网关 / Bluetooth Mesh gateway (deviceModel ``WS3300-11``,
prodId ``ZG24``).
Profile: https://smarthome-drcn.dbankcdn.com/device/guide/ZG24/ZG24.json

The gateway itself is a bridge for Bluetooth Mesh sub-devices.  Most of its
services are the vendor's internal plumbing (Mesh groups, scene tables, the
sub-device list, the beacon list), which carries no state a Home Assistant
user can act on.  Only the parts with a clear meaning are exposed.

Exposed entities:

  * ``switch``   指示灯        <- ``ledControl.action`` (0 关闭 / 1 常亮 /
                               2 闪烁), verified against the cloud ACK.
  * ``sensor``   固件版本      <- ``os.version`` (HarmonyOS version)
  * ``sensor``   指示灯状态    <- ``ledControl.action``
  * ``sensor``   子设备数量    <- ``linkedDevicesList.linkedDevicesList``
  * ``sensor``   信号强度 / RSSI <- ``netInfo.intensity`` / ``netInfo.RSSI``
  * ``binary_sensor`` 设备异常 <- ``faultDetection.status``
  * ``binary_sensor`` 批控启用 <- ``batchCmd.enable``

Deliberately not exposed:

  * ``reboot`` / ``update`` -- rebooting the gateway would drop every
    Bluetooth Mesh sub-device; ``update.action`` also drives firmware
    installation.  ``reboot.rebootCapability`` is read-only and harmless, so
    it is not turned into an action either.
  * ``group1`` ~ ``group25``, ``autoScene``, ``manualScene``,
    ``sceneOperation`` -- Mesh scene and group tables.  Their payload
    structures (``triggers`` / ``actions`` arrays) are not documented in the
    Profile, and a wrong write would silently reconfigure the user's Mesh
    network.
  * ``addDevice`` / ``netTest`` / ``rssiData`` -- sub-device pairing and
    diagnostics.  ``addDevice.devList`` is an array of objects whose schema
    is not published, so a malformed write could unpair a device.
  * ``BleGateway`` / ``hiBeaconSync`` / ``homeGatewayCap`` /
    ``networkDiagnosis`` / ``msgRsp`` / ``meshNetwork`` / ``diagnoseTag`` /
    ``deviceType`` -- internal protocol and capability flags; the cloud
    rejects commands for them with ``errcode=500000400``.
  * ``update`` / ``logReport`` / ``diagnose`` -- firmware and logs.

⚠️ 待真机确认
  1. ``ledControl.action`` accepts 0, 1 and 2 and the cloud answers every
     one of them with ``errcode=0``, but the vendor does not publish which
     value means "off" / "steady" / "blink".  The values are exposed as the
     raw numbers so the App can be used to confirm the mapping; the switch
     entity treats 1 as on and everything else as off.
  2. The gateway currently reports an empty sub-device list, so the
     "子设备数量" sensor reads 0 until a Mesh device is paired.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_PROD_ID = "ZG24"

_LED_SID = "ledControl"
_OS_SID = "os"
_LINKED_SID = "linkedDevicesList"
_NET_INFO_SID = "netInfo"
_FAULT_SID = "faultDetection"
_BATCH_SID = "batchCmd"

# The three LED modes the cloud accepts for ``ledControl.action``.
_LED_OFF = 0
_LED_ON = 1
_LED_BLINK = 2

_LED_OPTIONS = ["关闭", "常亮", "闪烁"]


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _led_spec(device: DeviceContext) -> EntitySpec | None:
    """The indicator LED, as a switch."""

    if "action" not in device.service_state(_LED_SID):
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        action = _as_int(device.value(_LED_SID, "action"))
        return {"is_on": None if action is None else action == _LED_ON}

    async def turn_on(device: DeviceContext, _data: Mapping[str, Any]) -> None:
        await device.async_send_service(_LED_SID, {"action": _LED_ON})

    async def turn_off(device: DeviceContext, _data: Mapping[str, Any]) -> None:
        await device.async_send_service(_LED_SID, {"action": _LED_OFF})

    return EntitySpec(
        platform="switch",
        key="led",
        name="指示灯",
        state=state,
        actions={"turn_on": turn_on, "turn_off": turn_off},
    )


def _led_mode_spec(device: DeviceContext) -> EntitySpec | None:
    """The raw LED mode, so the blink mode is visible as well."""

    if "action" not in device.service_state(_LED_SID):
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        action = _as_int(device.value(_LED_SID, "action"))
        if action is None:
            return {"current_option": None}
        if 0 <= action < len(_LED_OPTIONS):
            return {"current_option": _LED_OPTIONS[action]}
        return {"current_option": str(action)}

    async def select_option(device: DeviceContext, data: Mapping[str, Any]) -> None:
        label = str(data.get("option"))
        if label not in _LED_OPTIONS:
            raise ValueError(f"unsupported option: {label}")
        await device.async_send_service(
            _LED_SID, {"action": _LED_OPTIONS.index(label)}
        )

    return EntitySpec(
        platform="select",
        key="led_mode",
        name="指示灯模式",
        state=state,
        metadata={"options": _LED_OPTIONS},
        actions={"select_option": select_option},
    )


def _os_version_spec(device: DeviceContext) -> EntitySpec | None:
    """The gateway's operating-system version."""

    if "version" not in device.service_state(_OS_SID):
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        value = device.value(_OS_SID, "version")
        return {"native_value": value if isinstance(value, str) and value else None}

    return EntitySpec(
        platform="sensor",
        key="os_version",
        name="固件版本",
        state=state,
        metadata={"entity_category": "diagnostic", "icon": "mdi:chip"},
    )


def _sub_device_count_spec(device: DeviceContext) -> EntitySpec | None:
    """How many Bluetooth Mesh sub-devices are paired."""

    data = device.service_state(_LINKED_SID)
    if "linkedDevicesList" not in data:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        raw = device.service_state(_LINKED_SID).get("linkedDevicesList")
        if not isinstance(raw, list):
            return {"native_value": None}
        return {"native_value": len(raw)}

    return EntitySpec(
        platform="sensor",
        key="sub_device_count",
        name="子设备数量",
        state=state,
        metadata={
            "state_class": "measurement",
            "entity_category": "diagnostic",
            "icon": "mdi:bluetooth-connect",
        },
    )


def _signal_specs(device: DeviceContext) -> list[EntitySpec]:
    """Signal strength and RSSI of the gateway's own Wi-Fi link."""

    data = device.service_state(_NET_INFO_SID)
    specs: list[EntitySpec] = []

    if "intensity" in data:

        def intensity_state(device: DeviceContext) -> Mapping[str, Any]:
            raw = device.value(_NET_INFO_SID, "intensity")
            try:
                return {"native_value": int(raw)}
            except (TypeError, ValueError):
                return {"native_value": None}

        specs.append(
            EntitySpec(
                platform="sensor",
                key="signal_strength",
                name="信号强度",
                state=intensity_state,
                metadata={
                    "unit": "%",
                    "state_class": "measurement",
                    "entity_category": "diagnostic",
                },
            )
        )

    if "RSSI" in data:

        def rssi_state(device: DeviceContext) -> Mapping[str, Any]:
            raw = device.value(_NET_INFO_SID, "RSSI")
            try:
                return {"native_value": int(raw)}
            except (TypeError, ValueError):
                return {"native_value": None}

        specs.append(
            EntitySpec(
                platform="sensor",
                key="rssi",
                name="RSSI",
                state=rssi_state,
                metadata={
                    "unit": "dBm",
                    "state_class": "measurement",
                    "entity_category": "diagnostic",
                    "icon": "mdi:signal",
                },
            )
        )
    return specs


def _fault_spec(device: DeviceContext) -> EntitySpec | None:
    """The gateway's own fault flag."""

    data = device.service_state(_FAULT_SID)
    if "status" not in data:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        raw = device.value(_FAULT_SID, "status")
        try:
            return {"is_on": int(raw) == 1}
        except (TypeError, ValueError):
            return {"is_on": None}

    return EntitySpec(
        platform="binary_sensor",
        key="fault",
        name="设备异常",
        state=state,
        metadata={
            "device_class": "problem",
            "entity_category": "diagnostic",
        },
    )


def _batch_cmd_spec(device: DeviceContext) -> EntitySpec | None:
    """Whether the gateway accepts batch (group) commands."""

    data = device.service_state(_BATCH_SID)
    if "enable" not in data:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        raw = device.value(_BATCH_SID, "enable")
        try:
            return {"is_on": int(raw) == 1}
        except (TypeError, ValueError):
            return {"is_on": None}

    return EntitySpec(
        platform="binary_sensor",
        key="batch_command",
        name="批控启用",
        state=state,
        metadata={"entity_category": "diagnostic"},
    )


class ProductZG24Adapter:
    """Keep all ZG24 entity and command choices in this file."""

    prod_id = _PROD_ID

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        specs: list[EntitySpec] = []
        led = _led_spec(context)
        if led is not None:
            specs.append(led)
        led_mode = _led_mode_spec(context)
        if led_mode is not None:
            specs.append(led_mode)
        os_version = _os_version_spec(context)
        if os_version is not None:
            specs.append(os_version)
        sub_count = _sub_device_count_spec(context)
        if sub_count is not None:
            specs.append(sub_count)
        specs.extend(_signal_specs(context))
        fault = _fault_spec(context)
        if fault is not None:
            specs.append(fault)
        batch = _batch_cmd_spec(context)
        if batch is not None:
            specs.append(batch)
        return tuple(specs)


ADAPTER = ProductZG24Adapter()
