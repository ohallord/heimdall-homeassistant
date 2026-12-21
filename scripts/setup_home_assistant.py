#!/usr/bin/env python3
"""Add the Heimdall integration to Home Assistant, create alert automations and a dashboard.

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
    ADD_TO_VIEWS      Optional, view numbers from the list the script prints, e.g. 1,3

It can also put a Heimdall summary card at the top of views you pick on your existing
dashboards. Each dashboard it changes is backed up to heimdall-backup-<dashboard>.json
in the current directory first.

Tokens are only sent to Home Assistant; nothing is written to disk.
Re-running is safe: an existing Heimdall entry is reused, and the automations and the
Heimdall dashboard are overwritten (re-run after adding hosts or uptime checks).
"""

from __future__ import annotations

import base64
import getpass
import json
import os
import socket
import ssl
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

AUTOMATION_PREFIX = "heimdall_"
DASHBOARD_PATH = "heimdall-fleet"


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


class HAWebSocket:
    """Minimal client for the Home Assistant websocket API (dashboards are not on REST)."""

    def __init__(self, url: str, token: str) -> None:
        parsed = urllib.parse.urlparse(url)
        secure = parsed.scheme == "https"
        host = parsed.hostname or "localhost"
        port = parsed.port or (443 if secure else 80)
        sock = socket.create_connection((host, port), timeout=30)
        if secure:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        self.sock = sock
        self.buf = b""
        self.next_id = 1

        key = base64.b64encode(os.urandom(16)).decode()
        path = parsed.path.rstrip("/") + "/api/websocket"
        self.sock.sendall(
            (
                f"GET {path} HTTP/1.1\r\nHost: {parsed.netloc}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        while b"\r\n\r\n" not in self.buf:
            self.buf += self._recv()
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status:
            raise SystemExit(f"Websocket upgrade failed: {status.decode(errors='replace')}")

        if self._read().get("type") != "auth_required":
            raise SystemExit("Unexpected websocket greeting from Home Assistant.")
        self._send({"type": "auth", "access_token": token})
        if self._read().get("type") != "auth_ok":
            raise SystemExit("Home Assistant rejected the token on the websocket.")

    def _recv(self) -> bytes:
        chunk = self.sock.recv(65536)
        if not chunk:
            raise SystemExit("Home Assistant closed the websocket.")
        return chunk

    def _take(self, n: int) -> bytes:
        while len(self.buf) < n:
            self.buf += self._recv()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self, opcode: int, payload: bytes) -> None:
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", n)
        mask = os.urandom(4)
        self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _send(self, msg: dict[str, Any]) -> None:
        self._frame(0x1, json.dumps(msg).encode())

    def _read(self) -> dict[str, Any]:
        message = b""
        while True:
            b0, b1 = self._take(2)
            opcode, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._take(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._take(8))[0]
            payload = self._take(n)
            if opcode == 0x9:
                self._frame(0xA, payload)
                continue
            if opcode == 0x8:
                raise SystemExit("Home Assistant closed the websocket.")
            if opcode in (0x1, 0x0):
                message += payload
                if b0 & 0x80:
                    return json.loads(message)

    def call(self, msg_type: str, **fields: Any) -> Any:
        msg_id = self.next_id
        self.next_id += 1
        self._send({"id": msg_id, "type": msg_type, **fields})
        while True:
            reply = self._read()
            if reply.get("id") != msg_id or reply.get("type") != "result":
                continue
            if not reply.get("success"):
                err = reply.get("error") or {}
                raise RuntimeError(f"{msg_type}: {err.get('code')} {err.get('message')}")
            return reply.get("result")

    def close(self) -> None:
        try:
            self._frame(0x8, b"")
        finally:
            self.sock.close()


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


def dashboard(entities: list[str]) -> dict[str, Any]:
    hub_tiles = [
        e
        for e in entities
        if e.startswith(("binary_sensor.heimdall_hub_", "sensor.heimdall_hub_"))
    ]
    hosts = sorted(
        e for e in entities if e.startswith("binary_sensor.") and e.endswith("_connected") and e not in hub_tiles
    )
    checks = sorted(e for e in entities if e.startswith("binary_sensor.") and e.endswith("_status"))
    counts = [e for e in hub_tiles if e.startswith("sensor.")]

    def section(title: str, icon: str, items: list[str], empty: str) -> dict[str, Any]:
        cards: list[dict[str, Any]] = [{"type": "heading", "heading": title, "icon": icon}]
        if items:
            cards += [{"type": "tile", "entity": e} for e in items]
        else:
            cards.append({"type": "markdown", "content": empty})
        return {"type": "grid", "cards": cards}

    sections = [
        section("Hub", "mdi:shield-check", hub_tiles, "No hub entities found."),
        section("Hosts", "mdi:server", hosts, "No hosts reported yet."),
        section("Uptime checks", "mdi:web-check", checks, "No uptime checks, or uptime is turned off in options."),
    ]
    if counts:
        sections.append(
            {
                "type": "grid",
                "cards": [
                    {"type": "heading", "heading": "Last 24 hours", "icon": "mdi:chart-line"},
                    {"type": "history-graph", "hours_to_show": 24, "entities": counts},
                    {
                        "type": "logbook",
                        "hours_to_show": 24,
                        "entities": [e for e in hub_tiles if e.startswith("binary_sensor.")] + hosts + checks,
                    },
                ],
            }
        )
    return {
        "title": "Heimdall",
        "views": [{"title": "Fleet", "path": "fleet", "type": "sections", "max_columns": 4, "sections": sections}],
    }


FLEET_LINK = f"/{DASHBOARD_PATH}/fleet"


def summary_cards(entities: list[str]) -> list[dict[str, Any]]:
    order = ("connected", "open_alerts", "open_critical_alerts", "critical_findings")
    hub = [
        e
        for suffix in order
        for e in entities
        if e.startswith(("binary_sensor.heimdall_hub_", "sensor.heimdall_hub_")) and e.endswith(suffix)
    ]
    cards: list[dict[str, Any]] = [{"type": "tile", "entity": e} for e in dict.fromkeys(hub)]
    cards.append(
        {
            "type": "button",
            "name": "Open Heimdall",
            "icon": "mdi:shield-eye",
            "show_state": False,
            "tap_action": {"action": "navigate", "navigation_path": FLEET_LINK},
        }
    )
    return cards


def _is_ours(node: Any) -> bool:
    """True if a card or section links to the Heimdall dashboard (so re-runs replace it)."""
    return FLEET_LINK in json.dumps(node)


def add_to_view(view: dict[str, Any], entities: list[str]) -> str:
    cards = summary_cards(entities)
    kind = view.get("type", "masonry")
    if kind == "panel":
        return "skipped (panel views hold a single card)"
    if kind == "sections":
        sections = [s for s in view.get("sections", []) if not _is_ours(s)]
        sections.insert(0, {"type": "grid", "cards": [{"type": "heading", "heading": "Heimdall", "icon": "mdi:shield-eye"}, *cards]})
        view["sections"] = sections
    else:
        existing = [c for c in view.get("cards", []) if not _is_ours(c)]
        existing.insert(0, {"type": "grid", "title": "Heimdall", "columns": 2, "square": False, "cards": cards})
        view["cards"] = existing
    return "added"


def add_to_existing_views(ws: HAWebSocket, entities: list[str]) -> None:
    dashboards = [{"url_path": None, "title": "Overview (default)"}] + [
        d for d in ws.call("lovelace/dashboards/list") or [] if d.get("url_path") != DASHBOARD_PATH
    ]
    choices: list[tuple[dict[str, Any], dict[str, Any], int]] = []
    configs: dict[str | None, dict[str, Any]] = {}
    for d in dashboards:
        try:
            config = ws.call("lovelace/config", url_path=d["url_path"])
        except RuntimeError:
            continue
        if not isinstance(config, dict) or d.get("mode") == "yaml":
            continue
        configs[d["url_path"]] = config
        for i, view in enumerate(config.get("views", [])):
            choices.append((d, config, i))
    if not choices:
        print("    No editable dashboards found (auto-generated or YAML dashboards can't be edited by script).")
        return

    print("    Add a Heimdall summary card to which views?")
    for n, (d, config, i) in enumerate(choices, 1):
        view = config["views"][i]
        name = view.get("title") or view.get("path") or f"view {i + 1}"
        print(f"      {n}. {d.get('title') or d['url_path']} -> {name}")
    raw = os.environ.get("ADD_TO_VIEWS") or input("    Numbers separated by commas (Enter to skip): ")
    picked = {int(x) for x in raw.replace(" ", "").split(",") if x.isdigit() and 1 <= int(x) <= len(choices)}
    if not picked:
        print("    Skipped.")
        return

    touched: set[str | None] = set()
    for n in sorted(picked):
        d, config, i = choices[n - 1]
        if d["url_path"] not in touched:
            backup = f"heimdall-backup-{d['url_path'] or 'overview'}.json"
            with open(backup, "w", encoding="utf-8") as fh:
                json.dump(config, fh, indent=2)
            print(f"    Backed up {d.get('title')} to {os.path.abspath(backup)}")
            touched.add(d["url_path"])
        view = config["views"][i]
        print(f"    {view.get('title') or view.get('path')}: {add_to_view(view, entities)}")
    for url_path in touched:
        ws.call("lovelace/config/save", url_path=url_path, config=configs[url_path])


def ensure_dashboard(url: str, token: str, entities: list[str]) -> None:
    ws = HAWebSocket(url, token)
    try:
        existing = ws.call("lovelace/dashboards/list") or []
        if any(d.get("url_path") == DASHBOARD_PATH for d in existing):
            print("    Dashboard exists; refreshing its cards.")
        else:
            ws.call(
                "lovelace/dashboards/create",
                url_path=DASHBOARD_PATH,
                title="Heimdall",
                icon="mdi:shield-eye",
                mode="storage",
                show_in_sidebar=True,
                require_admin=False,
            )
            print("    Dashboard created.")
        ws.call("lovelace/config/save", url_path=DASHBOARD_PATH, config=dashboard(entities))
        print(f"    {url.rstrip('/')}{FLEET_LINK}")
        add_to_existing_views(ws, entities)
    finally:
        ws.close()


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

    step("Building the Heimdall dashboard")
    ensure_dashboard(ha.url, ha.token, entities)

    step("Sending a test notification")
    ha.call(
        "POST",
        f"/api/services/notify/{notify}",
        {"title": "Heimdall is connected", "message": "Home Assistant will alert you if the hub goes down."},
    )

    print("\nDone. Check your phone for the test notification.")
    print("Automations: Settings -> Automations & scenes (names start with 'Heimdall:').")
    print("Dashboard: 'Heimdall' in the sidebar.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
