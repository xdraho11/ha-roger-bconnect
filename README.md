<img src="docs/icon.svg" alt="" width="96" align="right">

# Roger Technology BConnect for Home Assistant

[![Validate](https://github.com/xdraho11/ha-roger-bconnect/actions/workflows/validate.yml/badge.svg)](https://github.com/xdraho11/ha-roger-bconnect/actions/workflows/validate.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Local-polling Home Assistant integration for gate operators by **Roger Technology** controlled through the **B74/BConnect** Wi-Fi/LAN module.

No cloud, no extra hardware: the integration talks to the module's built-in web interface (`management.html`) over your LAN.

**Tested with:** B74/BConnect (module FW `0.72.033`) + B70/1DCHP control unit (FW `P3.00`), sliding gate, single leaf.

> The official HTTP API from Roger (`/expeth/*`, documented for BConnect HW2) is **not** available on this firmware. This integration uses the web UI protocol instead – see [docs/protocol.md](docs/protocol.md).

## Contents
- [Access levels (PIN)](#access-levels-pin)
- [What the integration exposes](#what-the-integration-exposes)
- [Position and "go to position"](#position-and-go-to-position)
- [Events and logbook](#events-and-logbook)
- [Automation examples](#automation-examples)
- [Installation](#installation) · [Configuration](#configuration)
- [Troubleshooting](#troubleshooting) · [Limitations](#limitations) · [Security note](#security-note)
- [Development](#development) · [Changelog](CHANGELOG.md) · [License](#license)

## Access levels (PIN)
The module has two interfaces:

| Interface | PIN | Provides |
|---|---|---|
| Control | not required | gate state, position, commands, power supply, manoeuvre counter, alarm flag |
| Administrator | required | safety inputs (photocells, …), alarm names, event log, motor diagnostics |

The PIN is **optional** in the integration. Without it you get gate control and basic state; with it also everything from the administrator interface. If admin data cannot be read (wrong PIN, timeout), gate control keeps working and only the admin entities become unavailable. When the module rejects the stored PIN repeatedly, Home Assistant shows a *re-authentication* request where you can enter the new PIN (or leave it empty to continue without admin data).

## What the integration exposes
One device per gate, named after the control unit (e.g. *Roger B70/1DCHP*). Entity names below are the English ones (Czech translation included).

### Cover
| Entity | Description |
|---|---|
| **Gate** (`cover`, device class `gate`) | open / close / stop / **set position**; states `open`, `closed`, `opening`, `closing`; attribute `current_position` (0 = closed, 100 = open). Stopped mid-way is reported as `open`. |

### Buttons
| Entity | PIN | Description |
|---|---|---|
| **Pedestrian** | – | partial opening (opening width is set by the controller, parameter 15) |
| **Light** | – | courtesy light; *disabled by default* |

### Sensors
| Entity | PIN | State | Attributes |
|---|---|---|---|
| **Power supply** | – | `mains`, `battery`, `low_battery`, `exhausted_battery` | |
| **Gate state** *(diagnostic)* | – | `opening`, `closing`, `open`, `closed`, `stopped_opening`, `stopped_closing`, `unblocked`, `unknown`, `none` | `raw_action`, `raw_position` (device value 0–15) |
| **Manoeuvres** | – | total manoeuvre counter (`total_increasing`) | |
| **Last event** | ✓ | newest important log entry (commands, alarms, mode changes, ST/COS/SB), e.g. `Radio command: RX1`; routine photocell / limit switch entries are only in `recent` | `sequence`, `source`, `gate_status`, `command_inputs`, `safety_inputs`, `recent` (last 10 entries incl. routine) |
| **Last command** | ✓ | newest command in the log, e.g. `Radio command: RX1` | `sequence`, `source`, `command`, `gate_status` |
| **Passages** | ✓ | passages through the photocell (`total_increasing`), see [Passages](#passages) | |
| **Motor current** *(diagnostic)* | ✓ | A, while the gate moves (0 when idle); *disabled by default* | |
| **Motor speed** *(diagnostic)* | ✓ | rpm, while the gate moves (0 when idle); *disabled by default* | |

### Binary sensors
| Entity | PIN | Device class | `on` means |
|---|---|---|---|
| **Alarm** | – / ✓ | `problem` | controller reports an alarm; with PIN the attribute `alarms` lists names (e.g. `PROT`) |
| **Photocell FT1 / FT2** | ✓ | `occupancy` | beam interrupted; *disabled by default* – polled every 5 s, it misses short interruptions (use *Passage*) |
| **Stop input** | ✓ | `safety` | STOP input triggered |
| **Safety edge COS1 / COS2** | ✓ | `safety` | safety edge triggered |
| **Manual release** | ✓ | `lock` | release system engaged (gate mechanically unlocked) |
| **Open / Closed limit switch** *(diagnostic)* | ✓ | – | limit switch engaged |

Input sensors are created **only for inputs enabled in the control unit** (detected at setup).

### Event
| Entity | PIN | Event type | Attributes |
|---|---|---|---|
| **Passage** | ✓ | `passage` (device class `motion`) | `activations` – photocell interruptions in that log read |

## Passages
The *Passage* event and the *Passages* counter come from the controller log, not from polling the photocell, so short interruptions (a person walking through) are not missed. The log has no timestamps and is read every ~5 s: all FT1/FT2 interruptions of one read count as **one passage** – a car with a trailer or a person lingering in the beam counts once, two people within the same 5 s count once too.

A photocell cannot tell a car from a person. For daily or weekly totals add a *Utility Meter* helper on the *Passages* sensor. The counter is kept by Home Assistant and survives restarts.

### Update intervals
| Data | Interval |
|---|---|
| Gate state / position | 5 s idle, 1 s while moving |
| Inputs and alarms (PIN) | with every state update |
| Event log (PIN) | ~5 s, and right after every command |
| Device info, manoeuvre counter | 60 s |

The module has no push mechanism – polling is the only option (its own web UI polls every 400 ms).

## Position and "go to position"
The device reports position in 16 steps (0–15) but has **no "go to position" command**. *Set position* is implemented as:

1. `OPEN` or `CLOSE` depending on the current position,
2. `STOP` as soon as the target step is reached.

- Precision: one step = 1/15 of the travel (≈ 6.7 %). One step takes ~6.5 s on a typical sliding gate.
- **0 % and 100 % never use STOP** – the gate always runs to its limit switch.
- Any other command (open / close / stop / pedestrian) cancels a running position move.
- If the gate stops or reverses by itself (photocell, obstacle, remote control), the move is abandoned and nothing else is sent.
- Safety timeout 150 s, then STOP.
- Requires a known position (after a power loss, do one full open/close first).

## Events and logbook
With a PIN, every **new** entry of the controller event log is fired on the Home Assistant event bus as **`roger_bconnect_event`** and shown in the **Logbook** next to the gate. On startup the current log only sets a baseline – old entries are not replayed.

Routine photocell and limit switch activations (FT1, FT2, FCA, FCC) are frequent – every passage through an open gate logs FT1 followed by FCA1 – so they are fired as **`roger_bconnect_routine_event`** instead (same fields) and stay out of the logbook.

| Field | Example | Description |
|---|---|---|
| `text` | `Radio command: RX1` | human readable |
| `source` | `radio` | `terminal_board`, `radio`, `bconnect_local`, `bconnect_cloud`, `alarm`, `safety`, `mode_change` |
| `type`, `type_text` | `1`, `Radio command` | event type |
| `value`, `value_text` | `7`, `RX1` | command / input / alarm / mode, depending on type |
| `status`, `status_text` | `2`, `Opening` | gate status when the event happened |
| `command_inputs`, `safety_inputs` | `[]`, `["FT1"]` | inputs active at that moment |
| `seq` | `66` | log sequence number |
| `device_id`, `entity_id`, `config_entry_id`, `name` | | the gate device / cover entity |

The controller log has **no usable timestamps** – the Home Assistant event time is when the integration noticed the entry (within ~5 s).

## Automation examples
Entity IDs below assume the device name *Roger B70/1DCHP* – yours may differ.

Notify when someone passes the gate photocell:
```yaml
triggers:
  - trigger: state
    entity_id: event.roger_b70_1dchp_passage
    not_from: unavailable
actions:
  - action: notify.notify
    data:
      message: Something passed the gate photocell
```

Log who opened the gate (uses the event – remote control, keypad, BConnect app…):
```yaml
triggers:
  - trigger: event
    event_type: roger_bconnect_event
    event_data:
      source: radio
actions:
  - action: notify.notify
    data:
      message: "Gate: {{ trigger.event.data.text }} ({{ trigger.event.data.status_text }})"
```

Open the gate to 50 %:
```yaml
actions:
  - action: cover.set_cover_position
    target:
      entity_id: cover.roger_b70_1dchp
    data:
      position: 50
```

## Installation

### HACS (custom repository)
1. HACS → ⋮ → **Custom repositories** → add `https://github.com/xdraho11/ha-roger-bconnect`, type **Integration**
2. Install **Roger Technology BConnect**, restart Home Assistant

The integration icon is shown on Home Assistant 2026.3 and newer.

### Manual
Copy `custom_components/roger_bconnect/` into `<config>/custom_components/` and restart Home Assistant.

## Configuration
Settings → Devices & services → **Add integration** → *Roger Technology BConnect*

- **Host** – IP address of the BConnect module (give it a DHCP reservation)
- **PIN** – optional, the PIN of the web administrator interface

To change the address or PIN later: Settings → Devices & services → *Roger Technology BConnect* → ⋮ → **Reconfigure**. The entities and their history are kept; pointing it to a different module is refused.

## Troubleshooting
| Symptom | Cause / fix |
|---|---|
| Entities unavailable, commands fail | The module answers `result: false` when the control unit is in standby/sleep. Check the standby settings of the control unit. |
| Admin entities unavailable | Wrong PIN, or the PIN was changed – use the re-authentication prompt or **Reconfigure**. |
| Slow responses | The module handles one request at a time and its web UI polls every 400 ms – close `management.html` when not needed. |
| Position / state `unknown` | The controller reports an unknown position – do one full open/close. |

When reporting an issue, attach the diagnostics file (device page → ⋮ → **Download diagnostics**). Host, PIN and serial number are removed from it automatically.

Debug logging:
```yaml
logger:
  logs:
    custom_components.roger_bconnect: debug
```

## Limitations
- Single leaf only (second leaf values are read but not exposed).
- Position resolution 1/15 of the travel, updated roughly every 6 s while moving.
- Event log keeps only the last ~21 entries and has no timestamps.
- Parameters of the control unit are not exposed (read-only access exists, see protocol docs).

## Security note
By design of the module, the control interface (gate state and **open/close/stop commands**) is available on the LAN **without authentication**. Anyone who can reach the module over the network can move the gate. Put it on an isolated IoT network and allow access to port 80 only from Home Assistant.

## Development
The integration is developed in a separate (private) repository together with hardware test tools; this repository receives releases. Pull requests are still welcome.

```bash
# client and logic tests – no Home Assistant needed
python3 -m unittest discover -s tests -v

# Home Assistant tests with a simulated gate (Python 3.13)
uv venv -p 3.13 .venv && uv pip install -p .venv/bin/python -r requirements_test.txt
.venv/bin/python -m pytest
```

## Disclaimer
Not affiliated with or endorsed by Roger Technology. Use at your own risk – this integration moves a physical gate.

## License
[MIT](LICENSE)
