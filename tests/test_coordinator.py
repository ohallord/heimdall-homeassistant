"""Setup, entity and coordinator tests."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.heimdall.api import HeimdallAuthError, HeimdallConnectionError
from custom_components.heimdall.const import (
    DOMAIN,
    EVENT_ALERT_OPENED,
    EVENT_ALERT_RESOLVED,
)
from custom_components.heimdall.coordinator import _alert_key
from custom_components.heimdall.diagnostics import async_get_config_entry_diagnostics

from .conftest import HUB_URL, TOKEN
from .fixtures import ALERT_DISK, ALERT_NEW, ALERT_SUDO


async def setup(hass: HomeAssistant, entry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def refresh(hass: HomeAssistant, entry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_entities_from_first_poll(hass: HomeAssistant, mock_client, config_entry) -> None:
    await setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    assert hass.states.get("binary_sensor.heimdall_hub_connected").state == STATE_ON
    assert hass.states.get("binary_sensor.server_a_connected").state == STATE_ON
    assert hass.states.get("binary_sensor.k8s_node_01_connected").state == STATE_OFF
    assert hass.states.get("binary_sensor.old_host_connected") is None

    assert hass.states.get("binary_sensor.website_status").state == STATE_ON
    assert hass.states.get("binary_sensor.api_status").state == STATE_OFF
    assert hass.states.get("binary_sensor.old_check_status") is None

    assert hass.states.get("sensor.heimdall_hub_open_alerts").state == "2"
    assert hass.states.get("sensor.heimdall_hub_open_critical_alerts").state == "1"
    assert hass.states.get("sensor.heimdall_hub_critical_findings").state == "2"

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), config_entry.entry_id)
    assert {d.name for d in devices} == {"Heimdall Hub", "server-a", "k8s-node-01", "Website", "API"}


async def test_unreachable_hub_turns_hub_sensor_off(
    hass: HomeAssistant, mock_client, config_entry
) -> None:
    await setup(hass, config_entry)
    mock_client.call_tool.side_effect = HeimdallConnectionError("refused")
    await refresh(hass, config_entry)

    assert hass.states.get("binary_sensor.heimdall_hub_connected").state == STATE_OFF
    assert hass.states.get("binary_sensor.server_a_connected").state == STATE_UNAVAILABLE
    assert hass.states.get("binary_sensor.website_status").state == STATE_UNAVAILABLE
    assert hass.states.get("sensor.heimdall_hub_open_alerts").state == STATE_UNAVAILABLE


async def test_hub_recovers(hass: HomeAssistant, mock_client, hub_responses, config_entry) -> None:
    await setup(hass, config_entry)
    side_effect = mock_client.call_tool.side_effect
    mock_client.call_tool.side_effect = HeimdallConnectionError("refused")
    await refresh(hass, config_entry)
    mock_client.call_tool.side_effect = side_effect
    await refresh(hass, config_entry)

    assert hass.states.get("binary_sensor.heimdall_hub_connected").state == STATE_ON
    assert hass.states.get("binary_sensor.server_a_connected").state == STATE_ON


async def test_rejected_token_starts_reauth(
    hass: HomeAssistant, mock_client, config_entry
) -> None:
    await setup(hass, config_entry)
    mock_client.call_tool.side_effect = HeimdallAuthError("401")
    await refresh(hass, config_entry)

    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


async def test_alert_events_without_message(
    hass: HomeAssistant, mock_client, hub_responses, config_entry
) -> None:
    opened = async_capture_events(hass, EVENT_ALERT_OPENED)
    resolved = async_capture_events(hass, EVENT_ALERT_RESOLVED)
    await setup(hass, config_entry)
    assert opened == [] and resolved == []

    hub_responses["heimdall_alerts"]["alerts"] = [ALERT_SUDO, ALERT_NEW]
    await refresh(hass, config_entry)

    assert [e.data["key"] for e in opened] == [_alert_key(ALERT_NEW)]
    assert [e.data["key"] for e in resolved] == [_alert_key(ALERT_DISK)]
    assert opened[0].data == {
        "key": _alert_key(ALERT_NEW),
        "rule": "Container restart loop",
        "severity": "warning",
        "host": "server-a",
        "source": "docker",
        "time": "2026-12-21T09:00:00.000Z",
    }
    assert resolved[0].data["rule"] == "Disk full"
    for event in opened + resolved:
        assert "message" not in event.data


async def test_fleet_only_token_skips_other_tools(
    hass: HomeAssistant, mock_client, config_entry
) -> None:
    mock_client.list_tools.return_value = {"heimdall_status", "heimdall_agents"}
    await setup(hass, config_entry)

    called = {c.args[0] for c in mock_client.call_tool.call_args_list}
    assert called == {"heimdall_status", "heimdall_agents"}
    assert hass.states.get("binary_sensor.heimdall_hub_connected").state == STATE_ON
    assert hass.states.get("binary_sensor.website_status") is None


async def test_diagnostics_redact_url_token_and_messages(
    hass: HomeAssistant, mock_client, config_entry
) -> None:
    await setup(hass, config_entry)
    diag = await async_get_config_entry_diagnostics(hass, config_entry)
    text = repr(diag)

    assert HUB_URL not in text
    assert TOKEN not in text
    assert "pam_unix" not in text
    assert "example.com" not in text


async def test_unload(hass: HomeAssistant, mock_client, config_entry) -> None:
    await setup(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert DOMAIN not in hass.data or not hass.data[DOMAIN]
