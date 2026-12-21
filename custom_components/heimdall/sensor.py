"""Sensors for the Heimdall integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HeimdallConfigEntry, HeimdallCoordinator, HeimdallData
from .entity import HeimdallEntity


@dataclass(frozen=True, kw_only=True)
class HeimdallSensorDescription(SensorEntityDescription):
    value_fn: Callable[[HeimdallData], int]


SENSORS: tuple[HeimdallSensorDescription, ...] = (
    HeimdallSensorDescription(
        key="open_alerts",
        name="Open Alerts",
        icon="mdi:bell-alert",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.open_alerts,
    ),
    HeimdallSensorDescription(
        key="open_critical_alerts",
        name="Open Critical Alerts",
        icon="mdi:alert-octagon",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.open_critical_alerts,
    ),
    HeimdallSensorDescription(
        key="critical_findings",
        name="Critical Findings",
        icon="mdi:shield-alert",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: int(d.findings.get("critical", 0)),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HeimdallConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(HubCountSensor(coordinator, d) for d in SENSORS)


class HubCountSensor(HeimdallEntity, SensorEntity):
    """A hub-wide count."""

    entity_description: HeimdallSensorDescription

    def __init__(
        self, coordinator: HeimdallCoordinator, description: HeimdallSensorDescription
    ) -> None:
        super().__init__(coordinator, "hub", "Heimdall Hub", description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int:
        return self.entity_description.value_fn(self.coordinator.data)
