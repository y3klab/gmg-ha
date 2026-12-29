"""The integration's actions: start and stop a cook profile.

Each action names one grill by its device. A config entry can hold more than
one grill, so the device - one per serial number - is the only target that
always means exactly one.

The command goes through the grill's own coordinator, then that coordinator
refreshes, as a setpoint change does: the grill acknowledges nothing, so the
status read that follows is what shows whether a profile is now running.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from gmg_local import (
    PROFILE_END_KEEP_WARM,
    PROFILE_END_TURN_OFF,
    ProfileStep,
    validate_profile,
)

from .const import DOMAIN
from .coordinator import GmgCoordinator

SERVICE_START_PROFILE = "start_profile"
SERVICE_STOP_PROFILE = "stop_profile"

ATTR_STEPS = "steps"
ATTR_END_MODE = "end_mode"
ATTR_PROFILE_ID = "profile_id"
ATTR_GRILL_TEMP = "grill_temp"
ATTR_MINUTES = "minutes"
ATTR_FOOD_TEMP = "food_temp"

END_MODES = {
    "keep_warm": PROFILE_END_KEEP_WARM,
    "turn_off": PROFILE_END_TURN_OFF,
}

# The grill's own limits (temperatures, minutes, step count, profile id) live in
# gmg-local, so the two can never disagree about a number. That includes the
# grill temperature ceiling, which depends on the grill type: the action's UI
# offers up to 550 F, and gmg-local refuses a step above what the connected
# grill allows. Only the shape is checked here, plus a food temperature of 0:
# gmg-local lets that through, but what a grill does with it is unknown.


def _whole_number(value: Any) -> int:
    """A whole number, from an int, an integral float or a numeric string.

    The UI's number selector can hand over 225.0. A fractional value is refused
    rather than rounded, as the library does: these go into fixed-width wire
    fields.
    """
    if isinstance(value, bool):
        raise vol.Invalid(f"expected a whole number, got {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as err:
        raise vol.Invalid(f"expected a whole number, got {value!r}") from err
    if not number.is_integer():
        raise vol.Invalid(f"expected a whole number, got {value!r}")
    return int(number)


def _one_step_end(step: dict[str, Any]) -> dict[str, Any]:
    """A step ends after some minutes or at a food temperature, never both."""
    if (ATTR_MINUTES in step) == (ATTR_FOOD_TEMP in step):
        raise vol.Invalid(
            f"each step needs exactly one of {ATTR_MINUTES} or {ATTR_FOOD_TEMP}"
        )
    return step


STEP_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Required(ATTR_GRILL_TEMP): _whole_number,
            vol.Optional(ATTR_MINUTES): _whole_number,
            vol.Optional(ATTR_FOOD_TEMP): vol.All(
                _whole_number, vol.NotIn([0], msg="food_temp cannot be 0")
            ),
        }
    ),
    _one_step_end,
)

START_PROFILE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Required(ATTR_STEPS): vol.All(cv.ensure_list, [STEP_SCHEMA]),
        vol.Optional(ATTR_END_MODE, default="keep_warm"): vol.In(END_MODES),
        vol.Optional(ATTR_PROFILE_ID, default=0): _whole_number,
    }
)

STOP_PROFILE_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): cv.string})


def _coordinator_for(hass: HomeAssistant, device_id: str) -> GmgCoordinator:
    """The coordinator of the grill behind a device, or a validation error."""
    device = dr.async_get(hass).async_get(device_id)
    serials = (
        {ident for domain, ident in device.identifiers if domain == DOMAIN}
        if device
        else set()
    )
    if not serials:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="not_a_grill",
            translation_placeholders={"device_id": device_id},
        )

    for coordinators in hass.data.get(DOMAIN, {}).values():
        for coordinator in coordinators:
            if coordinator.grill.serial_number in serials:
                return coordinator

    # A known grill whose entry is not loaded - not set up yet, or failed to.
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="grill_not_loaded",
        translation_placeholders={
            "device": device.name_by_user or device.name or device_id
        },
    )


def _check_profile_active(
    coordinator: GmgCoordinator, command: str, expected: bool
) -> None:
    """Raise unless the refreshed status shows the command took effect."""
    if coordinator.data.get("profileActive") is not expected:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="profile_change_not_accepted",
            translation_placeholders={"command": command},
        )


async def _async_start_profile(call: ServiceCall) -> None:
    coordinator = _coordinator_for(call.hass, call.data[ATTR_DEVICE_ID])
    profile = (
        call.data[ATTR_PROFILE_ID],
        [
            ProfileStep(
                grill_temp=step[ATTR_GRILL_TEMP],
                minutes=step.get(ATTR_MINUTES),
                food_temp=step.get(ATTR_FOOD_TEMP),
            )
            for step in call.data[ATTR_STEPS]
        ],
        END_MODES[call.data[ATTR_END_MODE]],
    )
    try:
        # The ceiling for this grill's type, from the status the coordinator
        # last read. start_profile checks again against a fresh status.
        validate_profile(*profile, max_grill_temp=coordinator.grill.max_grill_temp)
    except ValueError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="profile_invalid",
            translation_placeholders={"error": str(err)},
        ) from err

    await coordinator.async_send_command(coordinator.grill.start_profile, *profile)
    _check_profile_active(coordinator, SERVICE_START_PROFILE, True)


async def _async_stop_profile(call: ServiceCall) -> None:
    coordinator = _coordinator_for(call.hass, call.data[ATTR_DEVICE_ID])
    await coordinator.async_send_command(coordinator.grill.stop_profile)
    _check_profile_active(coordinator, SERVICE_STOP_PROFILE, False)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions once, for every grill, when the integration loads."""
    hass.services.async_register(
        DOMAIN, SERVICE_START_PROFILE, _async_start_profile, schema=START_PROFILE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_STOP_PROFILE, _async_stop_profile, schema=STOP_PROFILE_SCHEMA
    )
