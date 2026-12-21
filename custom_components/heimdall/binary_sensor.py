"""Binary sensors for the Heimdall integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HeimdallConfigEntry, HeimdallCoordinator
from .entity import HeimdallEntity, uptime_device_key


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HeimdallConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [HubConnectedSensor(coordinator)]
    entities += [
        AgentConnectedSensor(coordinator, agent_id, agent["hostname"])
        for agent_id, agent in coordinator.data.agents.items()
    ]
    entities += [UptimeStatusSensor(coordinator, name) for name in coordinator.data.uptime]
    async_add_entities(entities)


class HubConnectedSensor(HeimdallEntity, BinarySensorEntity):
    """On while the hub answers; stays available and turns off when it does not."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_name = "Connected"

    def __init__(self, coordinator: HeimdallCoordinator) -> None:
        super().__init__(coordinator, "hub", "Heimdall Hub", "connected")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success


class AgentConnectedSensor(HeimdallEntity, BinarySensorEntity):
    """On while the agent has reported in the last 45 seconds."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_name = "Connected"

    def __init__(self, coordinator: HeimdallCoordinator, agent_id: str, hostname: str) -> None:
        super().__init__(coordinator, f"agent_{agent_id}", hostname, "connected")
        self._agent_id = agent_id

    @property
    def available(self) -> bool:
        return super().available and self._agent_id in self.coordinator.data.agents

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.agents[self._agent_id].get("online"))


class UptimeStatusSensor(HeimdallEntity, BinarySensorEntity):
    """On while the uptime check is up."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_name = "Status"

    def __init__(self, coordinator: HeimdallCoordinator, check_name: str) -> None:
        super().__init__(coordinator, uptime_device_key(check_name), check_name, "status")
        self._check_name = check_name

    @property
    def available(self) -> bool:
        return super().available and self._check_name in self.coordinator.data.uptime

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.uptime[self._check_name].get("lastStatus") == "up"
