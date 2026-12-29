"""Climate entities for a Green Mountain Grills pellet grill.

Three entities per grill: the grill itself, and one for each food probe. All of
them read from the shared coordinator and none of them touch the network on
their own - the grill answers a single client at a time, so concurrent
conversations lose messages.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import GmgEntity

_LOGGER = logging.getLogger(__name__)

# The controller itself moves in 5-degree steps, so a 1-degree dial invites
# setpoints it will silently round. Probes are different: a food target is an
# exact number (203 F brisket), not a coarse dial.
STEP_GRILL = 5
STEP_PROBE = 1

# The grill refuses setpoint changes until it is up to temperature; its manual
# puts that at 150 F. A few degrees of slack avoids fighting sensor jitter.
SETPOINT_FLOOR_F = 145
SETPOINT_FLOOR_STATED_F = 150

# powerState byte: 0 off, 1 on, 2 fan-only.
_POWER_OFF = 0
_POWER_ON = 1
_POWER_FAN = 2


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Hand a legacy ``climate: - platform: gmg`` block to the config flow."""
    hass.async_create_task(
        hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_IMPORT}, data={}
        )
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Build one grill entity and two probe entities per discovered grill."""
    entities: list[ClimateEntity] = []
    for coordinator in hass.data[DOMAIN][entry.entry_id]:
        entities.append(GmgGrill(coordinator))
        entities.extend(GmgGrillProbe(coordinator, n) for n in (1, 2))
    async_add_entities(entities)


class _GmgClimateBase(GmgEntity, ClimateEntity):
    """Shared plumbing: read the coordinator, never poll.

    Both report Fahrenheit - the wire format is Fahrenheit regardless of what
    the app displays.
    """

    _attr_temperature_unit = UnitOfTemperature.FAHRENHEIT
    _enable_turn_on_off_backwards_compatibility = False

    async def _push(self, func, *args) -> None:
        """Run a blocking grill call off the event loop, then refresh.

        A call that raises becomes a ``HomeAssistantError``, so the action
        fails visibly - in the UI and to an automation - instead of looking
        like it worked. The refresh and any read-back are skipped, since they
        would only report the same failure twice.
        """
        try:
            await self.hass.async_add_executor_job(func, *args)
        except Exception as err:  # noqa: BLE001 - surface whatever the grill throws
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={
                    "command": func.__name__,
                    "error": str(err) or type(err).__name__,
                },
            ) from err
        await self.coordinator.async_request_refresh()


class GmgGrill(_GmgClimateBase):
    """The grill itself - target temperature, and on / fan / off."""

    _attr_icon = "mdi:grill"
    _attr_target_temperature_step = STEP_GRILL
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.FAN_ONLY, HVACMode.OFF]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    # The primary entity of the device: `None` means "just the device name",
    # so this reads as "Green Mountain Grill" rather than "... Grill Grill".
    _attr_name = None

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator)

    # --- what the grill is doing ------------------------------------------

    @property
    def hvac_mode(self) -> HVACMode:
        if self._power == _POWER_ON:
            return HVACMode.HEAT
        if self._power == _POWER_FAN:
            return HVACMode.FAN_ONLY
        return HVACMode.OFF

    @property
    def current_temperature(self) -> float | None:
        return self._status.get("temp")

    @property
    def target_temperature(self) -> float | None:
        return self._status.get("grill_set_temp")

    @property
    def min_temp(self) -> float:
        return self._grill.MIN_TEMP_F

    @property
    def max_temp(self) -> float:
        return self._grill.MAX_TEMP_F

    # --- changing it -------------------------------------------------------

    def _check_setpoint(self, wanted: float) -> None:
        """Raise ``ServiceValidationError`` if the grill would not take this.

        Checked before sending rather than after, because the grill
        acknowledges nothing - on the wire a refused write looks exactly like
        an accepted one.
        """
        if self._power == _POWER_OFF:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="grill_off_setpoint",
                translation_placeholders={"wanted": str(int(wanted))},
            )
        reading = self._status.get("temp", 0)
        if reading < SETPOINT_FLOOR_F:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="grill_not_hot",
                translation_placeholders={
                    "wanted": str(int(wanted)),
                    "reading": str(reading),
                    "floor": str(SETPOINT_FLOOR_STATED_F),
                },
            )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        wanted = kwargs.get(ATTR_TEMPERATURE)
        # Asking for the setpoint the grill already has is not an error -
        # there is simply nothing to send.
        if wanted is None or wanted == self._status.get("grill_set_temp"):
            return

        self._check_setpoint(wanted)
        await self._push(self._grill.set_temp, int(wanted))

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        command = {
            HVACMode.HEAT: self._grill.power_on,
            HVACMode.FAN_ONLY: self._grill.power_on_cool,
            HVACMode.OFF: self._grill.power_off,
        }.get(hvac_mode)

        if command is None:
            _LOGGER.error("Cannot put the grill into %s", hvac_mode)
            return

        await self._push(command)

    async def async_turn_on(self) -> None:
        await self._push(self._grill.power_on)

    async def async_turn_off(self) -> None:
        await self._push(self._grill.power_off)


class GmgGrillProbe(_GmgClimateBase):
    """One food probe: a target temperature, and whether it is plugged in.

    Modeled as a climate entity because it carries a setpoint, but it has no
    modes of its own - the grill decides whether anything is cooking.
    """

    _attr_icon = "mdi:thermometer-lines"
    _attr_target_temperature_step = STEP_PROBE
    _attr_hvac_modes = [HVACMode.OFF]
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE

    def __init__(self, coordinator, number: int) -> None:
        super().__init__(coordinator, f"probe_{number}")
        self._attr_name = f"Probe {number}"
        self._number = number

    # --- reading -----------------------------------------------------------

    @property
    def _temp_key(self) -> str:
        return f"probe{self._number}_temp"

    @property
    def _target_key(self) -> str:
        return f"probe{self._number}_set_temp"

    def _is_connected(self) -> bool:
        """Unplugged probes read a sentinel well above their rated maximum."""
        reading = self._status.get(self._temp_key)
        return reading is not None and reading <= self._grill.MAX_TEMP_F_PROBE

    @property
    def hvac_mode(self) -> HVACMode:
        if self._power == _POWER_ON and self._is_connected():
            return HVACMode.HEAT
        return HVACMode.OFF

    @property
    def current_temperature(self) -> float | None:
        """None while unplugged, rather than the sentinel value."""
        return self._status.get(self._temp_key) if self._is_connected() else None

    @property
    def target_temperature(self) -> float | None:
        return self._status.get(self._target_key)

    @property
    def min_temp(self) -> float:
        """Zero, not the probe's 32 F floor, so the dial can clear the target.

        Whether the grill actually treats 0 as "no target" is UNVERIFIED
        against hardware.
        """
        return self._grill.PROBE_TARGET_CLEAR

    @property
    def max_temp(self) -> float:
        return self._grill.MAX_TEMP_F_PROBE

    # --- writing -----------------------------------------------------------

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Send a probe target, then confirm the grill actually took it.

        The grill **silently discards probe writes while it is off** - verified
        against hardware 2026-07-24, when a write of 203 read back as 0 with no
        error. Refusing up front is honest; sending anyway would leave the dial
        showing a target the grill never accepted.

        That test could not separate "grill off" from "probe unplugged", since
        both were true at the time. If it turns out only the probe must be
        connected, this guard can relax to :meth:`_is_connected`.
        """
        wanted = kwargs.get(ATTR_TEMPERATURE)
        if wanted is None or wanted == self._status.get(self._target_key):
            return

        if self._power == _POWER_OFF:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="grill_off_probe",
                translation_placeholders={
                    "probe": str(self._number),
                    "wanted": str(int(wanted)),
                },
            )

        before = self.coordinator.data
        await self._push(self._grill.set_temp_probe, int(wanted), self._number)

        # The refresh request is debounced: inside its cooldown it is deferred
        # and the status is unchanged, so there is nothing to read back yet.
        # Comparing against that stale status would report a failure that may
        # not have happened.
        if self.coordinator.data is before:
            _LOGGER.debug(
                "Probe %d target %d sent; read-back deferred to the next poll",
                self._number,
                int(wanted),
            )
            return

        # The grill acknowledges nothing, so the read-back is the only
        # acknowledgement available.
        accepted = self._status.get(self._target_key)
        if accepted != int(wanted):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="probe_target_not_accepted",
                translation_placeholders={
                    "probe": str(self._number),
                    "wanted": str(int(wanted)),
                    "accepted": "nothing" if accepted is None else str(accepted),
                },
            )
