"""User-contributed protocol for Huawei product KX01.

Device: 华为家庭存储 / MemoSpace (deviceModel ``AS6020-00``, prodId ``KX01``).
Profile: https://smarthome-drcn.dbankcdn.com/device/guide/KX01/KX01.json

The public Profile of this product is *empty* on purpose: it ships
``"uiType": "PLUGIN"`` with ``"pluginTag": "routerStoragePlugin"``, so the
vendor renders the whole UI from a private plugin instead of declaring the
services in the standard Profile.  Every entity below is therefore derived
from the fields the device actually reports over the cloud, and the mapping is
documented next to each entity.

Reported services (2026-11-20 snapshot) and what is exposed:

  * ``diskChange``  -> two disk slots with total/used size, serial number,
    availability and expansion level; plus the UPS state.
  * ``devErr``     -> device error code / flag.
  * ``deviceState``-> the device's own power state.
  * ``get_user_list`` -> the shared accounts and their access level.
  * ``powerScheduled`` -> the scheduled power-on / power-off times.
  * ``netInfo``    -> reported empty for this product, so no network entity.

Deliberately not exposed:

  * ``tunnelCreate`` / ``tunnelDelete`` / ``tunnelId`` / ``gettunnelid`` /
    ``posttunnelinfo`` / ``deltunnelinfo`` -- the cloud tunnel that the vendor
    app uses to reach the storage over the internet.  It is a transport
    handshake with request/match identifiers, not a user-facing state, and
    creating or tearing it down from Home Assistant would fight the app.
  * ``devReboot`` / ``deviceReboot`` / ``deviceRestoreFactory`` /
    ``diskFormat`` / ``format`` / ``repairModeSwitch`` / ``restore`` /
    ``dataDel`` / ``cancelExpand`` -- destructive maintenance actions.
  * ``fileService`` / ``fileChange`` / ``galleryChange`` / ``startService`` /
    ``devCap`` / ``userDesc`` / ``set_user_desc`` -- file and permission
    plumbing whose state the vendor app owns.
  * ``update`` / ``logReport`` / ``diagnose`` / ``feedBack`` / ``gdpr*`` --
    firmware, logs and privacy consent.

This adapter is **strictly read-only**.  The storage keeps the user's
personal files, so every entity below declares a state reader and no
actions at all -- there is no ``turn_on`` / ``turn_off`` / ``press`` path
from Home Assistant back to the device.  ``_assert_read_only`` checks this
invariant at runtime, so a future edit that adds an action fails loudly
instead of silently exposing a write path to the storage.

⚠️ 待真机确认
  1. The disk size unit is derived from the reported values: slot 0 reports
     ``totalSize=4000787`` for a WD-WX32D522SVS1 (3.2 TB drive) and slot 1
     reports ``8001563`` for a WD-CA2RDUJK (8 TB drive), which matches the
     drive markings when the raw value is read as **MB**.  Please confirm the
     App shows the same numbers.
  2. ``upsStatus`` is exposed as a binary sensor named "UPS 状态".  The value
     ``1`` is reported for this unit; whether ``1`` means "UPS present" or
     "UPS working" is not stated by the vendor, so the sensor only reports the
     raw state as "正常"/"异常" rather than claiming a specific meaning.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_PROD_ID = "KX01"

_DISK_CHANGE_SID = "diskChange"
_DEV_ERR_SID = "devErr"
_DEVICE_STATE_SID = "deviceState"
_USER_LIST_SID = "get_user_list"
_POWER_SCHEDULE_SID = "powerScheduled"

# The cloud reports disk sizes in MB; convert to bytes for Home Assistant.
_MB_TO_BYTES = 1024 * 1024

# The vendor reports the number of shared accounts and their access level.
_USER_LEVELS = {1: "拥有者", 2: "共享用户"}


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _mb_to_bytes(value: Any) -> int | None:
    """Convert a reported megabyte count to bytes."""

    number = _as_int(value)
    return None if number is None else number * _MB_TO_BYTES


def _disk_slots(device: DeviceContext) -> list[Mapping[str, Any]]:
    """Return the reported disk slots as a list of mappings."""

    data = device.service_state(_DISK_CHANGE_SID)
    slots = data.get("diskChangeInfo")
    if not isinstance(slots, list):
        return []
    return [slot for slot in slots if isinstance(slot, Mapping)]


def _slot_label(slot: Mapping[str, Any], index: int) -> str:
    """Name one disk slot after its bay number."""

    bay = _as_int(slot.get("slot"))
    return f"硬盘 {bay + 1}" if bay is not None else f"硬盘 {index + 1}"


def _disk_specs(device: DeviceContext) -> list[EntitySpec]:
    """One set of entities per installed disk slot."""

    specs: list[EntitySpec] = []
    for index, slot in enumerate(_disk_slots(device)):
        label = _slot_label(slot, index)
        total = _mb_to_bytes(slot.get("totalSize"))
        used = _mb_to_bytes(slot.get("usedSize"))
        serial = slot.get("sn")
        exists = _as_int(slot.get("isExist"))

        def total_state(device: DeviceContext, _slot=slot) -> Mapping[str, Any]:
            return {"native_value": _mb_to_bytes(_slot.get("totalSize"))}

        def used_state(device: DeviceContext, _slot=slot) -> Mapping[str, Any]:
            return {"native_value": _mb_to_bytes(_slot.get("usedSize"))}

        def free_state(device: DeviceContext, _slot=slot) -> Mapping[str, Any]:
            total_bytes = _mb_to_bytes(_slot.get("totalSize"))
            used_bytes = _mb_to_bytes(_slot.get("usedSize"))
            if total_bytes is None or used_bytes is None:
                return {"native_value": None}
            return {"native_value": max(total_bytes - used_bytes, 0)}

        def serial_state(device: DeviceContext, _slot=slot) -> Mapping[str, Any]:
            value = _slot.get("sn")
            return {"native_value": value if isinstance(value, str) and value else None}

        specs.append(
            EntitySpec(
                platform="sensor",
                key=f"disk_{index}_total",
                name=f"{label} 总容量",
                state=total_state,
                metadata={
                    "unit": "B",
                    "device_class": "data_size",
                    "state_class": "total",
                    "suggested_display_precision": 0,
                },
            )
        )
        specs.append(
            EntitySpec(
                platform="sensor",
                key=f"disk_{index}_used",
                name=f"{label} 已用容量",
                state=used_state,
                metadata={
                    "unit": "B",
                    "device_class": "data_size",
                    "state_class": "measurement",
                    "suggested_display_precision": 0,
                },
            )
        )
        specs.append(
            EntitySpec(
                platform="sensor",
                key=f"disk_{index}_free",
                name=f"{label} 剩余容量",
                state=free_state,
                metadata={
                    "unit": "B",
                    "device_class": "data_size",
                    "state_class": "measurement",
                    "suggested_display_precision": 0,
                },
            )
        )
        specs.append(
            EntitySpec(
                platform="sensor",
                key=f"disk_{index}_serial",
                name=f"{label} 序列号",
                state=serial_state,
                metadata={
                    "entity_category": "diagnostic",
                    "icon": "mdi:harddisk",
                },
            )
        )
        specs.append(
            EntitySpec(
                platform="binary_sensor",
                key=f"disk_{index}_available",
                name=f"{label} 可用",
                state=lambda device, _slot=slot: {
                    "is_on": _as_int(_slot.get("availableState")) == 1
                },
                metadata={
                    "device_class": "problem",
                    "entity_category": "diagnostic",
                },
            )
        )
        specs.append(
            EntitySpec(
                platform="binary_sensor",
                key=f"disk_{index}_present",
                name=f"{label} 已插入",
                state=lambda device, _slot=slot: {
                    "is_on": _as_int(_slot.get("isExist")) == 1
                },
                metadata={"entity_category": "diagnostic"},
            )
        )
    return specs


def _ups_spec(device: DeviceContext) -> EntitySpec | None:
    """UPS state reported next to the disk information."""

    data = device.service_state(_DISK_CHANGE_SID)
    if "upsStatus" not in data:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        raw = _as_int(device.value(_DISK_CHANGE_SID, "upsStatus"))
        if raw is None:
            return {"is_on": None}
        return {"is_on": raw == 1}

    return EntitySpec(
        platform="binary_sensor",
        key="ups",
        name="UPS 状态",
        state=state,
        metadata={
            "device_class": "problem",
            "entity_category": "diagnostic",
        },
    )


def _error_specs(device: DeviceContext) -> list[EntitySpec]:
    """Device error code and a problem flag."""

    data = device.service_state(_DEV_ERR_SID)
    specs: list[EntitySpec] = []

    if "devErr" in data:

        def error_state(device: DeviceContext) -> Mapping[str, Any]:
            return {"is_on": _as_int(device.value(_DEV_ERR_SID, "devErr")) == 1}

        specs.append(
            EntitySpec(
                platform="binary_sensor",
                key="error",
                name="设备异常",
                state=error_state,
                metadata={
                    "device_class": "problem",
                    "entity_category": "diagnostic",
                },
            )
        )

    if "errorCode" in data:

        def code_state(device: DeviceContext) -> Mapping[str, Any]:
            raw = _as_int(device.value(_DEV_ERR_SID, "errorCode"))
            return {"native_value": None if raw is None else raw}

        specs.append(
            EntitySpec(
                platform="sensor",
                key="error_code",
                name="错误码",
                state=code_state,
                metadata={"entity_category": "diagnostic"},
            )
        )
    return specs


def _device_state_spec(device: DeviceContext) -> EntitySpec | None:
    """The device's own power state."""

    data = device.service_state(_DEVICE_STATE_SID)
    if "state" not in data:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        raw = _as_int(device.value(_DEVICE_STATE_SID, "state"))
        if raw is None:
            return {"is_on": None}
        return {"is_on": raw == 1}

    return EntitySpec(
        platform="binary_sensor",
        key="device_state",
        name="设备状态",
        state=state,
        metadata={
            "device_class": "power",
            "entity_category": "diagnostic",
        },
    )


def _user_count_spec(device: DeviceContext) -> EntitySpec | None:
    """Number of accounts that can reach the storage."""

    data = device.service_state(_USER_LIST_SID)
    users = data.get("userlist")
    if not isinstance(users, list):
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        raw = device.service_state(_USER_LIST_SID).get("userlist")
        if not isinstance(raw, list):
            return {"native_value": None}
        return {"native_value": len(raw)}

    return EntitySpec(
        platform="sensor",
        key="user_count",
        name="共享用户数",
        state=state,
        metadata={
            "state_class": "measurement",
            "entity_category": "diagnostic",
            "icon": "mdi:account-multiple",
        },
    )


def _user_level_spec(device: DeviceContext) -> EntitySpec | None:
    """Access level of the account that owns this integration."""

    data = device.service_state(_USER_LIST_SID)
    users = data.get("userlist")
    if not isinstance(users, list) or not users:
        return None

    def state(device: DeviceContext) -> Mapping[str, Any]:
        raw = device.service_state(_USER_LIST_SID).get("userlist")
        if not isinstance(raw, list):
            return {"native_value": None}
        levels = {
            _as_int(user.get("level"))
            for user in raw
            if isinstance(user, Mapping)
        }
        levels.discard(None)
        if not levels:
            return {"native_value": None}
        lowest = min(levels)
        return {"native_value": _USER_LEVELS.get(lowest, str(lowest))}

    return EntitySpec(
        platform="sensor",
        key="access_level",
        name="访问权限",
        state=state,
        metadata={"entity_category": "diagnostic"},
    )


def _schedule_specs(device: DeviceContext) -> list[EntitySpec]:
    """The scheduled power-on and power-off time."""

    data = device.service_state(_POWER_SCHEDULE_SID)
    specs: list[EntitySpec] = []
    for key, name in (("powerOn", "定时开机"), ("powerOff", "定时关机")):
        if key not in data:

            def missing_state(device: DeviceContext) -> Mapping[str, Any]:
                return {"native_value": None}

            specs.append(
                EntitySpec(
                    platform="sensor",
                    key=key.lower(),
                    name=name,
                    state=missing_state,
                    metadata={"entity_category": "diagnostic"},
                )
            )
            continue

        def state(device: DeviceContext, _key=key) -> Mapping[str, Any]:
            raw = _as_int(device.value(_POWER_SCHEDULE_SID, _key))
            if raw is None:
                return {"native_value": None}
            # The cloud reports the time as minutes since midnight.
            return {"native_value": f"{raw // 60:02d}:{raw % 60:02d}"}

        specs.append(
            EntitySpec(
                platform="sensor",
                key=key.lower(),
                name=name,
                state=state,
                metadata={"entity_category": "diagnostic"},
            )
        )
    return specs


class ProductKX01Adapter:
    """Keep all KX01 entity choices in this file.

    This adapter is **read-only by construction**.  The storage holds the
    user's personal files, so every entity it declares carries a state reader
    and no actions: there is no ``turn_on`` / ``turn_off`` / ``press`` entry
    point that could reach the device.  ``_assert_read_only`` enforces that
    at runtime, so a later edit that adds an action to one of these entities
    fails loudly instead of quietly exposing a write path to the storage.
    """

    prod_id = _PROD_ID

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        specs: list[EntitySpec] = []
        specs.extend(_disk_specs(context))
        ups = _ups_spec(context)
        if ups is not None:
            specs.append(ups)
        specs.extend(_error_specs(context))
        device_state = _device_state_spec(context)
        if device_state is not None:
            specs.append(device_state)
        user_count = _user_count_spec(context)
        if user_count is not None:
            specs.append(user_count)
        user_level = _user_level_spec(context)
        if user_level is not None:
            specs.append(user_level)
        specs.extend(_schedule_specs(context))
        _assert_read_only(specs)
        return tuple(specs)


def _assert_read_only(specs: list[EntitySpec]) -> None:
    """Fail fast if any KX01 entity gained a write action.

    The storage device keeps the user's personal data.  Its cloud protocol
    also exposes destructive maintenance services (``format``,
    ``diskFormat``, ``deviceRestoreFactory``, ``dataDel``, ``restore``,
    ``devReboot``, ...) which must never be reachable from an automation.
    This guard makes the read-only promise a checked invariant rather than a
    convention.
    """

    for spec in specs:
        if spec.actions:
            raise RuntimeError(
                f"KX01 entity {spec.platform}.{spec.key} declares actions "
                f"{sorted(spec.actions)}; the storage adapter is read-only"
            )


ADAPTER = ProductKX01Adapter()
