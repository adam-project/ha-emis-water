"""Config flow for the eMIS water consumption integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import EmisAuthError, EmisClient, EmisError
from .const import CONF_BASE_URL, DEFAULT_BASE_URL, DEFAULT_PRICES, DOMAIN

_LOGGER = logging.getLogger(__name__)


class EmisConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the portal address and credentials, and check them by logging in."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> EmisOptionsFlow:
        """Return the options flow (prices)."""
        return EmisOptionsFlow()

    async def _try_login(self, base_url: str, username: str, password: str) -> str | None:
        """Return an error key, or None when the login works."""
        session = async_create_clientsession(
            self.hass,
            cookie_jar=aiohttp.CookieJar(),
            timeout=aiohttp.ClientTimeout(total=60),
        )
        try:
            await EmisClient(session, base_url, username, password).login()
        except EmisAuthError:
            return "invalid_auth"
        except (EmisError, aiohttp.ClientError, TimeoutError):
            _LOGGER.exception("Portal login failed")
            return "cannot_connect"
        finally:
            await session.close()
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """First step: portal address and credentials."""
        errors: dict[str, str] = {}
        if user_input is not None:
            base_url = user_input[CONF_BASE_URL].strip().rstrip("/")
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(f"{base_url.lower()}|{username.lower()}")
            self._abort_if_unique_id_configured()
            error = await self._try_login(base_url, username, user_input[CONF_PASSWORD])
            if error is None:
                return self.async_create_entry(
                    title=username,
                    data={
                        CONF_BASE_URL: base_url,
                        CONF_USERNAME: username,
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )
            errors["base"] = error

        schema = vol.Schema(
            {
                vol.Required(CONF_BASE_URL, default=DEFAULT_BASE_URL): str,
                vol.Required(CONF_USERNAME): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The portal refused the stored credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await self._try_login(
                entry.data[CONF_BASE_URL],
                entry.data[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )


class EmisOptionsFlow(OptionsFlow):
    """Edit the tariff the cost sensors are calculated from."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and store the prices (without VAT) and the VAT rate."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = {**DEFAULT_PRICES, **self.config_entry.options}
        schema = vol.Schema(
            {
                vol.Required(key, default=current[key]): vol.All(
                    vol.Coerce(float), vol.Range(min=0)
                )
                for key in DEFAULT_PRICES
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
