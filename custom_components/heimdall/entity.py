"""Base entities for the Heimdall integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN
from .coordinator import HeimdallCoordinator


class HeimdallEntity(CoordinatorEntity[HeimdallCoordinator]):
    """Entity attached to a Heimdall device."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: HeimdallCoordinator,
        device_key: str,
        device_name: str,
        key: str,
    ) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{device_key}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{device_key}")},
            name=device_name,
            manufacturer="Heimdall",
            via_device=None if device_key == "hub" else (DOMAIN, f"{entry_id}_hub"),
        )


def uptime_device_key(check_name: str) -> str:
    return f"uptime_{slugify(check_name)}"
