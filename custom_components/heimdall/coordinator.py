"""Polling coordinator for the Heimdall integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import hashlib
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import HeimdallApiClient, HeimdallAuthError, HeimdallConnectionError, HeimdallError
from .const import (
    CONF_HUB_URL,
    CONF_INCLUDE_UPTIME,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_VERIFY_SSL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_ALERT_OPENED,
    EVENT_ALERT_RESOLVED,
)

_LOGGER = logging.getLogger(__name__)

EVENT_FIELDS = ("rule", "severity", "host", "source", "time")


def _alert_key(alert: dict[str, Any]) -> str:
    """Stable key for an alert; the hub does not return alert ids."""
    raw = "|".join(str(alert.get(k) or "") for k in ("rule", "host", "source", "time"))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


@dataclass
class HeimdallData:
    """One poll of hub state."""

    status: dict[str, Any]
    agents: dict[str, dict[str, Any]]
    alerts: dict[str, dict[str, Any]]
    findings: dict[str, int]
    uptime: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def open_alerts(self) -> int:
        return int(self.status.get("openAlerts", len(self.alerts)))

    @property
    def open_critical_alerts(self) -> int:
        return sum(1 for a in self.alerts.values() if a.get("severity") == "critical")


type HeimdallConfigEntry = ConfigEntry[HeimdallCoordinator]


class HeimdallCoordinator(DataUpdateCoordinator[HeimdallData]):
    """Fetch Heimdall status, agents, alerts, findings and uptime once per interval."""

    config_entry: HeimdallConfigEntry

    def __init__(self, hass: HomeAssistant, entry: HeimdallConfigEntry) -> None:
        interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.include_uptime: bool = entry.options.get(CONF_INCLUDE_UPTIME, True)
        self.client = HeimdallApiClient(
            async_get_clientsession(hass, verify_ssl=entry.data.get(CONF_VERIFY_SSL, True)),
            entry.data[CONF_HUB_URL],
            entry.data[CONF_TOKEN],
            entry.data.get(CONF_VERIFY_SSL, True),
        )
        self._alert_keys: set[str] | None = None
        self._tools: set[str] = set()

    async def _async_setup(self) -> None:
        try:
            self._tools = await self.client.list_tools()
        except HeimdallAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HeimdallError as err:
            raise UpdateFailed(f"Heimdall hub is unreachable: {err}") from err

    async def _call_if_allowed(self, tool: str) -> dict[str, Any]:
        """Tools outside the token's scopes are skipped instead of failing the poll."""
        return await self.client.call_tool(tool) if tool in self._tools else {}

    async def _async_update_data(self) -> HeimdallData:
        try:
            status = await self.client.call_tool("heimdall_status")
            agents = await self.client.call_tool("heimdall_agents")
            alerts = await self._call_if_allowed("heimdall_alerts")
            findings = await self._call_if_allowed("heimdall_findings")
            uptime = (
                await self._call_if_allowed("heimdall_uptime") if self.include_uptime else {}
            )
        except HeimdallAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HeimdallConnectionError as err:
            raise UpdateFailed(f"Heimdall hub is unreachable: {err}") from err
        except HeimdallError as err:
            raise UpdateFailed(str(err)) from err

        data = HeimdallData(
            status=status,
            agents={
                a["id"]: a for a in agents.get("agents", []) if not a.get("revokedAt")
            },
            alerts={_alert_key(a): a for a in alerts.get("alerts", [])},
            findings=findings.get("counts", {}),
            uptime={
                c["name"]: c for c in uptime.get("checks", []) if c.get("enabled", True)
            },
        )
        self._fire_alert_events(data.alerts)
        return data

    def _fire_alert_events(self, alerts: dict[str, dict[str, Any]]) -> None:
        current = set(alerts)
        previous = self._alert_keys
        self._alert_keys = current
        if previous is None:
            return
        old = self.data.alerts if self.data else {}
        for key in current - previous:
            self.hass.bus.async_fire(EVENT_ALERT_OPENED, _event_data(key, alerts[key]))
        for key in previous - current:
            self.hass.bus.async_fire(EVENT_ALERT_RESOLVED, _event_data(key, old.get(key, {})))


def _event_data(key: str, alert: dict[str, Any]) -> dict[str, Any]:
    return {"key": key, **{f: alert.get(f) for f in EVENT_FIELDS}}
