"""Diagnostics download for the Green Mountain Grill integration.

Built from what the coordinator already holds: downloading it sends nothing to
the grill. The grill's address is redacted and its serial number is left out.
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import DOMAIN

TO_REDACT = {CONF_HOST}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "grills": [
            {
                "firmware": coordinator.grill.firmware_version or None,
                "last_update_success": coordinator.last_update_success,
                "status": coordinator.data,
                # The raw reply behind the status, so a field this version
                # does not decode can still be read from a report.
                "last_frame": (
                    frame.hex(" ")
                    if (frame := coordinator.grill.last_frame) is not None
                    else None
                ),
            }
            # Empty when setup failed, so the download still works then.
            for coordinator in hass.data.get(DOMAIN, {}).get(entry.entry_id, [])
        ],
    }
