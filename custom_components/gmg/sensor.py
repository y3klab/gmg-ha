"""Green Mountain Grill diagnostic sensors.

Surfaces grill health fields the API returns but the climate entities don't:
fire state, fire percentage, warning code, and power state. Fire and power
state meanings are from the reverse-engineered GMG UDP protocol
(ref: github.com/brandenc40/green-mountain-grill).

The warning sensor names only codes observed on a real grill (see
``WARN_LOW_PELLET`` in const.py). Any other code is Home Assistant's unknown
state rather than a guessed label, and the raw value is published alongside
it so an owner can report exactly what the grill sent.

Two more sensors follow a cook profile: the step it is on and that step's
countdown. Whether one is running at all is a binary sensor.
"""
from __future__ import annotations

import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    PERCENTAGE,
    UnitOfTemperature,
    UnitOfTime,
)

from .entity import GmgEntity
from .const import DOMAIN, WARN_LOW_PELLET, WARN_NONE

_LOGGER = logging.getLogger(__name__)

# raw byte value -> human label
FIRE_STATE = {0: "Default", 1: "Off", 2: "Startup", 3: "Running",
              4: "Cool Down", 5: "Fail", 198: "Cold Smoke"}
WARN_CODE = {WARN_NONE: "None", WARN_LOW_PELLET: "Low Pellet"}
POWER_STATE = {0: "Off", 1: "On", 2: "Fan", 3: "Cold Smoke"}


def _build_entities(coordinator):
    """Build sensor entities for one grill's coordinator."""
    return [
        GmgTempSensor(coordinator, "Temperature", "temperature",
                      "temp", is_probe=False),
        GmgTempSensor(coordinator, "Probe 1 Temperature",
                      "probe_1_temperature", "probe1_temp", is_probe=True),
        GmgTempSensor(coordinator, "Probe 2 Temperature",
                      "probe_2_temperature", "probe2_temp", is_probe=True),
        GmgEnumSensor(coordinator, "Fire State", "fire_state",
                      "fireState", FIRE_STATE, "mdi:fire"),
        GmgEnumSensor(coordinator, "Warning", "warn_code",
                      "warnState", WARN_CODE, "mdi:alert",
                      entity_category=EntityCategory.DIAGNOSTIC),
        GmgWarnCodeSensor(coordinator),
        GmgEnumSensor(coordinator, "Power State", "power_state",
                      "powerState", POWER_STATE, "mdi:power"),
        GmgFirePercentSensor(coordinator),
        GmgProfileStepSensor(coordinator),
        GmgStepTimeRemainingSensor(coordinator),
    ]


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up Green Mountain Grill sensors from the shared coordinators."""
    entities = []
    for coordinator in hass.data[DOMAIN][entry.entry_id]:
        entities.extend(_build_entities(coordinator))
    async_add_entities(entities)


class _GmgSensorBase(GmgEntity, SensorEntity):
    """Shared plumbing: read the coordinator's shared status, never poll."""

    def __init__(self, coordinator, label, key_suffix, icon) -> None:
        super().__init__(coordinator, key_suffix)
        self._attr_name = label
        self._attr_icon = icon

    @property
    def _state(self) -> dict:
        """Latest shared status from the coordinator."""
        return self._status


class GmgEnumSensor(_GmgSensorBase):
    """An enum sensor mapping a raw status byte to a human label.

    A raw value with no mapping is None - Home Assistant's own unknown state -
    never an invented option.
    """

    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, coordinator, label, key_suffix, state_key, mapping, icon,
                 entity_category=None) -> None:
        self._state_key = state_key
        self._mapping = mapping
        self._attr_options = list(mapping.values())
        self._attr_entity_category = entity_category
        super().__init__(coordinator, label, key_suffix, icon)

    @property
    def native_value(self):
        return self._mapping.get(self._state.get(self._state_key))


class GmgWarnCodeSensor(_GmgSensorBase):
    """The raw warning code (bytes 24..27), exactly as the grill sent it.

    The Warning sensor names only the codes that have been observed; this one
    reports every value, 0 included, so an owner who sees an unknown warning
    can report the number behind it. A code, not a quantity: no unit and no
    state class.
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(
            coordinator, "Warning Code", "warn_code_raw", "mdi:alert-outline"
        )

    @property
    def native_value(self):
        return self._state.get("warnState")


class GmgFirePercentSensor(_GmgSensorBase):
    """Progress through the current fire state, in four 25% steps (byte 33).

    GMG's own cloud API names this field `fireStateProgress`, which is what it
    is: it steps 25/50/75/100 up through Startup, lands on 100 at the exact
    Startup -> Running edge, and steps back down to 0 through Cool Down. It is
    NOT a continuous fan/fire drive percentage, and it is NOT a pellet-hopper
    level. See the README's "Fire state progress".

    What each step physically means is still unsourced - show the step number,
    not an invented label.
    """

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator) -> None:
        super().__init__(
            coordinator, "Fire State Progress", "fire_state_progress", "mdi:fire"
        )

    @property
    def native_value(self):
        return self._state.get("fireStatePercentage")


class GmgProfileStepSensor(_GmgSensorBase):
    """The cook profile step the grill is on, counting from 1.

    The grill counts from 0 and also reads 0 when no profile runs, so the
    value is None unless one is running. It is None on Prime firmware too,
    where the library does not read the step.
    """

    def __init__(self, coordinator) -> None:
        super().__init__(
            coordinator, "Profile Step", "profile_step", "mdi:format-list-numbered"
        )

    @property
    def native_value(self):
        step = self._state.get("profileStep")
        if step is None or not self._state.get("profileActive"):
            return None
        return step + 1


class GmgStepTimeRemainingSensor(_GmgSensorBase):
    """Time left on the current profile step - not on the whole profile.

    None when there is no countdown: no profile is running, or the grill has
    not yet reached the step's temperature, which is what starts the timer.
    """

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator) -> None:
        super().__init__(
            coordinator, "Step Time Remaining", "step_time_remaining",
            "mdi:timer-sand",
        )

    @property
    def native_value(self):
        return self._state.get("stepTimeRemaining")


class GmgTempSensor(_GmgSensorBase):
    """Grill / probe temperature as a graphable, gauge-able sensor (F).

    Mirrors the climate entities' current_temperature but as a first-class
    numeric sensor so it can drive gauges, history graphs, and threshold
    automations. Probes report None when unplugged (>257 F sentinel).
    """

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.FAHRENHEIT
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, label, key_suffix, state_key, is_probe=False) -> None:
        self._state_key = state_key
        self._is_probe = is_probe
        super().__init__(coordinator, label, key_suffix, "mdi:thermometer")

    @property
    def native_value(self):
        temp = self._state.get(self._state_key)
        if temp is None:
            return None
        if self._is_probe and temp > self._grill.MAX_TEMP_F_PROBE:
            return None  # probe unplugged
        return temp
