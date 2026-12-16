"""The Ingenium integration."""
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from ingeniumpy import IngeniumAPI

from .aucore import discover_zones
from .presence import register as register_presence
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = ["switch", "binary_sensor", "cover", "sensor", "light", "climate"]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Ingenium component."""
    hass.data[DOMAIN] = {}
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Ingenium from a config entry."""
    api = IngeniumAPI()
    api.local(entry.data[CONF_HOST])

    await api.load(debug=False)

    hass.data[DOMAIN][entry.entry_id] = api
    try:
        zones = await discover_zones(api, entry.data[CONF_HOST], async_get_clientsession(hass))
    except Exception:  # noqa: BLE001 - climate zones are optional, never block the rest
        _LOGGER.exception("Ingenium AUCORE: zone discovery failed")
        zones = []
    hass.data[DOMAIN][f"{entry.entry_id}_aucore"] = zones
    try:
        presence = await register_presence(api, entry.data[CONF_HOST], async_get_clientsession(hass))
    except Exception:  # noqa: BLE001 - optional, never block the rest
        _LOGGER.exception("Ingenium presence detectors: detection failed")
        presence = None
    hass.data[DOMAIN][f"{entry.entry_id}_presence"] = presence

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    api: IngeniumAPI = hass.data[DOMAIN][entry.entry_id]

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
        hass.data[DOMAIN].pop(f"{entry.entry_id}_aucore", None)
        hass.data[DOMAIN].pop(f"{entry.entry_id}_presence", None)

    await api.close()

    return unload_ok
