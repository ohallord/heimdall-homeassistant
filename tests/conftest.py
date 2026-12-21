"""Shared fixtures for Heimdall tests."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.heimdall.const import CONF_HUB_URL, CONF_TOKEN, CONF_VERIFY_SSL, DOMAIN

from .fixtures import ALL_TOOLS, responses

HUB_URL = "https://heimdall.example.com"
TOKEN = "hmcp_test_token"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: Any) -> None:
    """Load custom_components/ in every test."""


@pytest.fixture
def hub_responses() -> dict[str, dict[str, Any]]:
    return responses()


@pytest.fixture
def mock_client(hub_responses: dict[str, dict[str, Any]]) -> Generator[AsyncMock]:
    """Patch the API client used by the coordinator; tests mutate hub_responses."""

    async def call_tool(name: str) -> dict[str, Any]:
        return hub_responses[name]

    client = AsyncMock()
    client.list_tools.return_value = set(ALL_TOOLS)
    client.call_tool.side_effect = call_tool
    with patch(
        "custom_components.heimdall.coordinator.HeimdallApiClient", return_value=client
    ):
        yield client


@pytest.fixture
def config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Heimdall",
        unique_id=HUB_URL,
        data={CONF_HUB_URL: HUB_URL, CONF_TOKEN: TOKEN, CONF_VERIFY_SSL: True},
    )
