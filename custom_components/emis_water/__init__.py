"""eMIS water consumption: hourly data from the SUEZ eMIS customer portal."""

from __future__ import annotations

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import EmisClient
from .const import CONF_BASE_URL
from .coordinator import EmisCoordinator

PLATFORMS = [Platform.SENSOR]

type EmisConfigEntry = ConfigEntry[EmisCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: EmisConfigEntry) -> bool:
    """Set up the integration from a config entry."""
    # A dedicated session: the portal login is kept in this session's cookies.
    session = async_create_clientsession(
        hass, cookie_jar=aiohttp.CookieJar(), timeout=aiohttp.ClientTimeout(total=60)
    )
    client = EmisClient(
        session,
        entry.data[CONF_BASE_URL],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    coordinator = EmisCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload(hass: HomeAssistant, entry: EmisConfigEntry) -> None:
    """Reload after the prices were changed in the options."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: EmisConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
