"""Motion binary sensors for Ingenium presence detectors discovered via scene "ON"."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .presence import PresenceDetectors


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Ingenium presence detector binary sensors."""
    presence: PresenceDetectors | None = hass.data[DOMAIN].get(f"{entry.entry_id}_presence")
    if presence is None:
        return
    async_add_entities(
        PresenceMotionSensor(presence, entry.entry_id, addr)
        for addr in presence.detectors
    )


class PresenceMotionSensor(BinarySensorEntity):
    """Motion binary sensor for one Ingenium presence detector address."""

    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.MOTION

    def __init__(self, presence: PresenceDetectors, entry_id: str, address: int) -> None:
        self._presence = presence
        self._address = address
        self._attr_name = f"Detector de presencia {address}"
        self._attr_unique_id = f"{DOMAIN}.{entry_id}.presence_{address}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._presence.add_update_notify(self.async_schedule_update_ha_state))

    @property
    def is_on(self) -> bool:
        """Return True while the detector reports active motion."""
        return self._presence.motion.get(self._address, False)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose detector bus address, armed state, and gateway alarm name if observed."""
        attrs: dict[str, Any] = {"address": self._address, "armed": self._presence.armed}
        if (alarm_id := self._presence.detector_alarms.get(self._address)) is not None:
            attrs["alarm_id"] = alarm_id
        if (alarm_name := self._presence.alarm_name(self._address)) is not None:
            attrs["alarm_name"] = alarm_name
        return attrs
