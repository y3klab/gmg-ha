"""Green Mountain Grill cook profile event.

The grill has no "finished" field. A profile has ended when its profile flag
goes from set to clear, so this compares each good status with the last one.
The grill sends nothing that tells a completed profile from one stopped early
or by turning the grill off: the event means only that the profile is no
longer running.
"""
from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import callback

from .entity import GmgEntity
from .const import DOMAIN

EVENT_FINISHED = "finished"


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the profile event from the shared coordinators."""
    async_add_entities(
        GmgProfileEvent(coordinator)
        for coordinator in hass.data[DOMAIN][entry.entry_id]
    )


class GmgProfileEvent(GmgEntity, EventEntity):
    """Fires "finished" when a cook profile is no longer running."""

    _attr_event_types = [EVENT_FINISHED]
    _attr_icon = "mdi:flag-checkered"
    _attr_translation_key = "profile"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "profile")
        self._attr_name = "Profile"
        # The last good status that reported the profile flag. Starting from
        # what the coordinator already holds means setup never fires.
        self._last = self._status

    @property
    def available(self) -> bool:
        """Stay available when a poll fails.

        The state is the time of the last event, which a silent grill does not
        change. Going unavailable and back would look like a new event to a
        plain state trigger every time the grill missed a poll.
        """
        return True

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fire if the profile flag went from set to clear."""
        # After a failed poll the coordinator still holds the old status. Skip
        # it, and keep comparing with the last good one: a gap is not an end,
        # and an end during a gap is reported by the next good status.
        if not self.coordinator.last_update_success:
            return
        status = self._status
        if status.get("profileActive") is None:
            return

        last, self._last = self._last, status
        if not last.get("profileActive") or status["profileActive"]:
            return

        # From the last status with the profile still running: the grill reads
        # step 0 once it ends. Both are None on Prime firmware.
        attributes = {}
        if (profile_id := last.get("profileId")) is not None:
            attributes["profile_id"] = profile_id
        if (step := last.get("profileStep")) is not None:
            attributes["profile_step"] = step + 1  # the grill counts from 0
        self._trigger_event(EVENT_FINISHED, attributes)
        self.async_write_ha_state()
