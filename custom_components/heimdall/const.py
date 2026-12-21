"""Constants for the Heimdall integration."""

from typing import Final

DOMAIN: Final = "heimdall"

CONF_HUB_URL: Final = "hub_url"
CONF_TOKEN: Final = "token"
CONF_VERIFY_SSL: Final = "verify_ssl"
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_INCLUDE_UPTIME: Final = "include_uptime"

DEFAULT_SCAN_INTERVAL: Final = 60
MIN_SCAN_INTERVAL: Final = 30
MAX_SCAN_INTERVAL: Final = 300

REQUIRED_TOOLS: Final = frozenset({"heimdall_status", "heimdall_agents"})

EVENT_ALERT_OPENED: Final = "heimdall_alert_opened"
EVENT_ALERT_RESOLVED: Final = "heimdall_alert_resolved"
