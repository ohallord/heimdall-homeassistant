"""Config flow for the Heimdall integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import HeimdallApiClient, HeimdallAuthError, HeimdallConnectionError, HeimdallError
from .const import (
    CONF_HUB_URL,
    CONF_INCLUDE_UPTIME,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_VERIFY_SSL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    REQUIRED_TOOLS,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HUB_URL): str,
        vol.Required(CONF_TOKEN): str,
        vol.Optional(CONF_VERIFY_SSL, default=True): bool,
    }
)


def normalize_url(url: str) -> str:
    return url.strip().rstrip("/").lower()


async def validate(hass: HomeAssistant, hub_url: str, token: str, verify_ssl: bool) -> str | None:
    """Return an error key, or None when the hub accepts the token with the needed scopes."""
    client = HeimdallApiClient(
        async_get_clientsession(hass, verify_ssl=verify_ssl), hub_url, token, verify_ssl
    )
    try:
        tools = await client.list_tools()
        if not REQUIRED_TOOLS <= tools:
            return "missing_scope"
        await client.call_tool("heimdall_status")
    except HeimdallAuthError:
        return "invalid_auth"
    except HeimdallConnectionError:
        return "cannot_connect"
    except HeimdallError:
        _LOGGER.exception("Unexpected response from Heimdall hub")
        return "unknown"
    return None


class HeimdallConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Heimdall."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            hub_url = normalize_url(user_input[CONF_HUB_URL])
            await self.async_set_unique_id(hub_url)
            self._abort_if_unique_id_configured()
            error = await validate(
                self.hass, hub_url, user_input[CONF_TOKEN], user_input[CONF_VERIFY_SSL]
            )
            if error is None:
                return self.async_create_entry(
                    title="Heimdall",
                    data={**user_input, CONF_HUB_URL: hub_url},
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            error = await validate(
                self.hass,
                entry.data[CONF_HUB_URL],
                user_input[CONF_TOKEN],
                entry.data.get(CONF_VERIFY_SSL, True),
            )
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: user_input[CONF_TOKEN]}
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): str}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> HeimdallOptionsFlow:
        return HeimdallOptionsFlow()


class HeimdallOptionsFlow(OptionsFlowWithReload):
    """Poll interval and uptime check options."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)),
                vol.Required(
                    CONF_INCLUDE_UPTIME,
                    default=options.get(CONF_INCLUDE_UPTIME, True),
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
