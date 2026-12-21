# Heimdall for Home Assistant

Custom Home Assistant integration for [Heimdall](https://github.com/ohallord/heimdall), a self-hosted monitoring hub. It turns Heimdall state into Home Assistant entities, so automations can react to alerts and to the hub itself going down.

## What you get

| Device | Entity | Meaning |
| --- | --- | --- |
| Heimdall Hub | `binary_sensor.heimdall_hub_connected` | On while the hub answers. Turns **off** (it never goes unavailable) when the hub cannot be reached, so one automation covers a hub crash. |
| Heimdall Hub | `sensor.heimdall_hub_open_alerts` | Open alert count |
| Heimdall Hub | `sensor.heimdall_hub_open_critical_alerts` | Open alerts with severity `critical` (from the first page of open alerts) |
| Heimdall Hub | `sensor.heimdall_hub_critical_findings` | Open critical security findings |
| One per host | `binary_sensor.<host>_connected` | On while the host's agent reported in the last 45 seconds. Revoked agents are skipped. |
| One per uptime check | `binary_sensor.<check>_status` | On while the check is up. Disabled checks are skipped. |

Events for automations:

- `heimdall_alert_opened` and `heimdall_alert_resolved`, with `key`, `rule`, `severity`, `host`, `source` and `time`. Alert messages are never included, because they can contain raw log lines. No events fire for alerts that were already open when Home Assistant started.

When the hub is unreachable, every entity except the hub sensor becomes unavailable.

## Install

1. In HACS, open the menu → **Custom repositories**, add `https://github.com/ohallord/heimdall-homeassistant` with category **Integration**, then install **Heimdall** and restart Home Assistant.
2. In Heimdall, go to **Settings → MCP → Create token**. Name it after this Home Assistant install and tick only **fleet**, **alerts** and **uptime**. Copy the token; it is shown once. Keep a copy in your password manager.
3. In Home Assistant, go to **Settings → Devices & services → Add integration → Heimdall**. Enter the hub URL (for example `https://heimdall.example.com`) and the token.

A token with only the **fleet** scope works too; alert, finding and uptime entities then stay at zero or are not created.

If the token is revoked or rotated, Home Assistant asks for a new one (Settings → Devices & services shows a reauthentication notice).

## Options

- **Poll interval**: 30–300 seconds, default 60.
- **Create sensors for uptime checks**: default on.

## Example: phone push when the hub goes down

```yaml
automation:
  - alias: Heimdall hub down
    triggers:
      - trigger: state
        entity_id: binary_sensor.heimdall_hub_connected
        to: "off"
        for: "00:02:00"
    actions:
      - action: notify.mobile_app_your_phone
        data:
          title: Heimdall hub is down
          message: Home Assistant cannot reach the Heimdall hub.
```

## Example: announce critical alerts

```yaml
automation:
  - alias: Heimdall critical alert
    triggers:
      - trigger: event
        event_type: heimdall_alert_opened
        event_data:
          severity: critical
    actions:
      - action: notify.mobile_app_your_phone
        data:
          title: "Heimdall: {{ trigger.event.data.rule }}"
          message: "Host {{ trigger.event.data.host or 'n/a' }}"
```

## Limits in 0.1

- Hosts and uptime checks are read once at startup. A new host or check appears after reloading the integration.
- Uptime checks are keyed by name, so renaming a check in Heimdall creates a new entity.
- No per-host CPU, memory or disk sensors yet.

## How it talks to the hub

Each poll makes a few read-only calls to the hub's MCP endpoint (`POST /mcp`, JSON-RPC `tools/call`) with the token as a bearer token. Nothing is written to the hub.

## Development

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m pytest
```

## License

Apache License 2.0. See [`LICENSE`](LICENSE).
