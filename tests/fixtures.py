"""Fictional hub responses with the same shape as a live Heimdall hub."""

from __future__ import annotations

import copy
from typing import Any

ALL_TOOLS = {
    "heimdall_status",
    "heimdall_agents",
    "heimdall_agent",
    "heimdall_alerts",
    "heimdall_findings",
    "heimdall_uptime",
}

ALERT_SUDO = {
    "rule": "Log: Suspicious sudo",
    "host": "server-a",
    "source": "session-12.scope",
    "state": "open",
    "severity": "warning",
    "time": "2026-12-20T14:40:24.141Z",
    "message": "pam_unix(sudo:auth): authentication failure; user=alice",
}
ALERT_DISK = {
    "rule": "Disk full",
    "host": "k8s-node-01",
    "source": "metrics",
    "state": "open",
    "severity": "critical",
    "time": "2026-12-20T15:00:00.000Z",
    "message": "/data at 97%",
}
ALERT_NEW = {
    "rule": "Container restart loop",
    "host": "server-a",
    "source": "docker",
    "state": "open",
    "severity": "warning",
    "time": "2026-12-21T09:00:00.000Z",
    "message": "web restarted 6 times",
}

RESPONSES: dict[str, dict[str, Any]] = {
    "heimdall_status": {
        "ok": True,
        "setupComplete": True,
        "agents": {"total": 3, "online": 1, "revoked": 1},
        "openAlerts": 2,
    },
    "heimdall_agents": {
        "ok": True,
        "total": 3,
        "agents": [
            {
                "id": "agt_aaa",
                "hostname": "server-a",
                "version": "abc123",
                "lastSeenAt": "2026-12-21T14:16:30.653Z",
                "online": True,
                "revokedAt": None,
            },
            {
                "id": "agt_bbb",
                "hostname": "k8s-node-01",
                "version": "abc123",
                "lastSeenAt": "2026-12-21T13:00:00.000Z",
                "online": False,
                "revokedAt": None,
            },
            {
                "id": "agt_ccc",
                "hostname": "old-host",
                "version": "0ld",
                "lastSeenAt": "2026-11-09T22:05:38.275Z",
                "online": False,
                "revokedAt": "2026-11-09T22:05:47.394Z",
            },
        ],
    },
    "heimdall_alerts": {
        "ok": True,
        "open": 2,
        "byRule": [{"rule": "Log: Suspicious sudo", "count": 1}, {"rule": "Disk full", "count": 1}],
        "alerts": [ALERT_SUDO, ALERT_DISK],
    },
    "heimdall_findings": {
        "ok": True,
        "counts": {"critical": 2, "high": 1, "medium": 0, "low": 0, "unknown": 0},
        "findings": [],
    },
    "heimdall_uptime": {
        "ok": True,
        "summary": {"total": 3, "up": 1, "down": 1, "disabled": 1},
        "checks": [
            {
                "name": "Website",
                "kind": "http",
                "target": "https://example.com",
                "enabled": True,
                "lastStatus": "up",
                "lastLatencyMs": 120,
                "lastError": None,
                "lastRunAt": "2026-12-21T14:15:15.361Z",
                "consecutiveFailures": 0,
            },
            {
                "name": "API",
                "kind": "http",
                "target": "https://api.example.com/health",
                "enabled": True,
                "lastStatus": "down",
                "lastLatencyMs": None,
                "lastError": "timeout",
                "lastRunAt": "2026-12-21T14:15:15.361Z",
                "consecutiveFailures": 3,
            },
            {
                "name": "Old check",
                "kind": "tcp",
                "target": "example.com:22",
                "enabled": False,
                "lastStatus": None,
                "lastLatencyMs": None,
                "lastError": None,
                "lastRunAt": None,
                "consecutiveFailures": 0,
            },
        ],
    },
}


def responses() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(RESPONSES)
