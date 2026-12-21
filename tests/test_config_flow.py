"""Config flow tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.heimdall.api import HeimdallAuthError, HeimdallConnectionError
from custom_components.heimdall.const import CONF_HUB_URL, CONF_TOKEN, CONF_VERIFY_SSL, DOMAIN

from .conftest import HUB_URL, TOKEN
from .fixtures import ALL_TOOLS

USER_INPUT = {CONF_HUB_URL: "https://Heimdall.example.com/", CONF_TOKEN: TOKEN, CONF_VERIFY_SSL: True}


def flow_client(tools=ALL_TOOLS, error: Exception | None = None):
    client = AsyncMock()
    client.list_tools.return_value = set(tools)
    client.call_tool.return_value = {"ok": True}
    if error:
        client.list_tools.side_effect = error
    return patch("custom_components.heimdall.config_flow.HeimdallApiClient", return_value=client)


@pytest.fixture(autouse=True)
def skip_setup():
    with patch("custom_components.heimdall.async_setup_entry", return_value=True):
        yield


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    with flow_client():
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HUB_URL] == HUB_URL
    assert result["result"].unique_id == HUB_URL


@pytest.mark.parametrize(
    ("tools", "error", "expected"),
    [
        ({"heimdall_alerts", "heimdall_uptime"}, None, "missing_scope"),
        (ALL_TOOLS, HeimdallAuthError("401"), "invalid_auth"),
        (ALL_TOOLS, HeimdallConnectionError("refused"), "cannot_connect"),
    ],
)
async def test_user_flow_errors(hass: HomeAssistant, tools, error, expected) -> None:
    with flow_client(tools, error):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}


async def test_duplicate_hub_aborts(hass: HomeAssistant, config_entry) -> None:
    config_entry.add_to_hass(hass)
    with flow_client():
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_updates_token(hass: HomeAssistant, config_entry) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    with flow_client():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: "hmcp_new"}
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_TOKEN] == "hmcp_new"
