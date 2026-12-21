#!/usr/bin/env python3
"""Add the Heimdall integration to Home Assistant and create alert automations.

Run it from any machine that can reach Home Assistant:

    python3 scripts/setup_home_assistant.py

It asks for what it needs (or reads them from the environment):

    HA_URL            Home Assistant URL, default http://homeassistant.local:8123
    HA_TOKEN          Home Assistant long-lived access token
                      (your profile -> Security -> Long-lived access tokens -> Create token)
    HEIMDALL_URL      Heimdall hub URL, for example https://heimdall.example.com
    HEIMDALL_TOKEN    Heimdall MCP token (Heimdall -> Settings -> MCP -> Create token,
                      scopes fleet, alerts, uptime)
    NOTIFY_SERVICE    Optional, for example notify.mobile_app_pixel_9

Tokens are only sent to Home Assistant; nothing is written to disk.
Re-running is safe: an existing Heimdall entry is reused and automations are overwritten.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

AUTOMATION_PREFIX = "heimdall_"


class HA:
    def __init__(self, url: str, token: str) -> None:
        self.url = url.rstrip("/")
        self.token = token

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            f"{self.url}{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode()
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")[:300]
            raise SystemExit(f"Home Assistant {method} {path} failed: HTTP {err.code} {detail}")
        except urllib.error.URLError as err:
            raise SystemExit(f"Cannot reach Home Assistant at {self.url}: {err.reason}")
        return json.loads(raw) if raw else None

    def template(self, tpl: str) -> str:
        data = json.dumps({"template": tpl}).encode()
        req = urllib.request.Request(
            f"{self.url}/api/template",
            data=data,
            method="POST",
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode()


def ask(env: str, prompt: str, default: str | None = None, secret: bool = False) -> str:
    value = os.environ.get(env, "").strip()
    if value:
        return value
    label = f"{prompt} [{default}]: " if default else f"{prompt}: "
    value = (getpass.getpass(label) if secret else input(label)).strip()
    if not value and default:
        return default
    if not value:
        raise SystemExit(f"{prompt} is required.")
    return value


def step(msg: str) -> None:
    print(f"\n==> {msg}")


def ensure_integration(ha: HA) -> None:
    entries = ha.call("GET", "/api/config/config_entries/entry?domain=heimdall") or []
    loaded = [e for e in entries if e.get("state") == "loaded"]
    if loaded:
        print(f"    Heimdall is already set up ({loaded[0]['title']}); keeping it.")
        return
    if entries:
        states = ", ".join(e.get("state", "?") for e in entries)
        raise SystemExit(
            f"A Heimdall entry exists but is not loaded ({states}). "
            "Fix or delete it in Settings -> Devices & services, then re-run."
        )

    hub_url = ask("HEIMDALL_URL", "Heimdall hub URL (e.g. https://heimdall.example.com)")
    hub_token = ask("HEIMDALL_TOKEN", "Heimdall MCP token (hmcp_...)", secret=True)
    if not hub_token.startswith("hmcp_"):
        print("    Warning: token does not start with hmcp_; continuing anyway.")

    flow = ha.call("POST", "/api/config/config_entries/flow", {"handler": "heimdall"})
    if flow.get("type") == "abort":
        raise SystemExit(f"Home Assistant refused to start setup: {flow.get('reason')}")
    result = ha.call(
        "POST",
        f"/api/config/config_entries/flow/{flow['flow_id']}",
        {"hub_url": hub_url, "token": hub_token, "verify_ssl": True},
    )
    if result.get("type") == "create_entry":
        print("    Heimdall integration added.")
        return
    errors = result.get("errors") or {}
    reason = errors.get("base") or result.get("reason") or result
    hints = {
        "invalid_auth": "The hub rejected the token. Check it, and that the hub URL host is allowed "
        "(HEIMDALL_MCP_ALLOWED_HOSTS).",
        "cannot_connect": "Home Assistant could not reach the hub URL. Try the URL in a browser on your network.",
        "missing_scope": "The token needs the fleet scope (plus alerts and uptime).",
    }
    ha.call("DELETE", f"/api/config/config_entries/flow/{flow['flow_id']}")
    raise SystemExit(f"Setup failed: {reason}. {hints.get(reason, '')}")


def heimdall_entities(ha: HA) -> list[str]:
    raw = ha.template("{{ integration_entities('heimdall') | list | tojson }}")
    return json.loads(raw)


def pick_notify(ha: HA) -> str:
    chosen = os.environ.get("NOTIFY_SERVICE", "").strip()
    if chosen:
        return chosen.removeprefix("notify.")
    services = ha.call("GET", "/api/services")
    notify = next((d["services"] for d in services if d["domain"] == "notify"), {})
    phones = sorted(s for s in notify if s.startswith("mobile_app_"))
    if len(phones) == 1:
        print(f"    Using notify.{phones[0]}")
        return phones[0]
    if not phones:
        raise SystemExit(
            "No phone found. Install the Home Assistant Companion app, sign in to this "
            "Home Assistant, then re-run (or set NOTIFY_SERVICE)."
        )
    print("    Phones found:")
    for i, name in enumerate(phones, 1):
        print(f"      {i}. notify.{name}")
    choice = input("    Pick a number: ").strip()
    try:
        return phones[int(choice) - 1]
    except (ValueError, IndexError):
        raise SystemExit("Invalid choice.")


def automations(notify: str, entities: list[str]) -> list[dict[str, Any]]:
    hub = next((e for e in entities if e.startswith("binary_sensor.") and e.endswith("hub_connected")), None)
    if hub is None:
        raise SystemExit("Could not find the Heimdall hub sensor. Is the integration loaded?")
    hosts = sorted(e for e in entities if e.startswith("binary_sensor.") and e.endswith("_connected") and e != hub)
    checks = sorted(e for e in entities if e.startswith("binary_sensor.") and e.endswith("_status"))
    action = f"notify.{notify}"

    def push(title: str, message: str) -> dict[str, Any]:
        return {"action": action, "data": {"title": title, "message": message}}

    items = [
        {
            "id": f"{AUTOMATION_PREFIX}hub_down",
            "alias": "Heimdall: hub down",
            "description": "Created by heimdall-homeassistant setup script.",
            "mode": "single",
            "triggers": [{"trigger": "state", "entity_id": hub, "to": "off", "for": "00:02:00"}],
            "actions": [push("Heimdall hub is down", "Home Assistant cannot reach the Heimdall hub.")],
        },
        {
            "id": f"{AUTOMATION_PREFIX}hub_back",
            "alias": "Heimdall: hub back up",
            "description": "Created by heimdall-homeassistant setup script.",
            "mode": "single",
            "triggers": [{"trigger": "state", "entity_id": hub, "from": "off", "to": "on"}],
            "actions": [push("Heimdall hub is back", "Home Assistant can reach the Heimdall hub again.")],
        },
        {
            "id": f"{AUTOMATION_PREFIX}critical_alert",
            "alias": "Heimdall: critical alert",
            "description": "Created by heimdall-homeassistant setup script.",
            "mode": "queued",
            "triggers": [
                {"trigger": "event", "event_type": "heimdall_alert_opened", "event_data": {"severity": "critical"}}
            ],
            "actions": [
                push(
                    "Heimdall: {{ trigger.event.data.rule }}",
                    "Critical alert on {{ trigger.event.data.host or 'the hub' }}.",
                )
            ],
        },
    ]
    if hosts:
        items.append(
            {
                "id": f"{AUTOMATION_PREFIX}host_offline",
                "alias": "Heimdall: host offline",
                "description": "Created by heimdall-homeassistant setup script.",
                "mode": "queued",
                "triggers": [{"trigger": "state", "entity_id": hosts, "to": "off", "for": "00:05:00"}],
                "conditions": [{"condition": "state", "entity_id": hub, "state": "on"}],
                "actions": [push("Heimdall: host offline", "{{ trigger.to_state.name }} stopped reporting.")],
            }
        )
    if checks:
        items.append(
            {
                "id": f"{AUTOMATION_PREFIX}uptime_down",
                "alias": "Heimdall: uptime check down",
                "description": "Created by heimdall-homeassistant setup script.",
                "mode": "queued",
                "triggers": [{"trigger": "state", "entity_id": checks, "to": "off", "for": "00:02:00"}],
                "conditions": [{"condition": "state", "entity_id": hub, "state": "on"}],
                "actions": [push("Heimdall: service down", "{{ trigger.to_state.name }} is failing.")],
            }
        )
    return items


def main() -> None:
    print("Heimdall -> Home Assistant setup")
    ha = HA(
        ask("HA_URL", "Home Assistant URL", "http://homeassistant.local:8123"),
        ask("HA_TOKEN", "Home Assistant long-lived access token", secret=True),
    )

    step("Checking Home Assistant")
    info = ha.call("GET", "/api/config")
    print(f"    Home Assistant {info.get('version')} at {info.get('location_name')}")

    step("Heimdall integration")
    ensure_integration(ha)

    step("Finding Heimdall entities")
    entities = heimdall_entities(ha)
    if not entities:
        raise SystemExit("The integration has no entities yet. Wait a minute and re-run.")
    print(f"    {len(entities)} entities")

    step("Finding your phone")
    notify = pick_notify(ha)

    step("Creating automations")
    for item in automations(notify, entities):
        ha.call("POST", f"/api/config/automation/config/{item['id']}", item)
        print(f"    {item['alias']}")
    ha.call("POST", "/api/services/automation/reload", {})

    step("Sending a test notification")
    ha.call(
        "POST",
        f"/api/services/notify/{notify}",
        {"title": "Heimdall is connected", "message": "Home Assistant will alert you if the hub goes down."},
    )

    print("\nDone. Check your phone for the test notification.")
    print("Automations: Settings -> Automations & scenes (names start with 'Heimdall:').")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
