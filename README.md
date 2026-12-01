# Roger Technology BConnect for Home Assistant

Local-polling Home Assistant integration for gate operators by **Roger Technology** controlled through the **B74/BConnect** Wi-Fi/LAN module.

No cloud, no extra hardware: the integration talks to the module's built-in web interface (`management.html`) over your LAN.

Tested with: B74/BConnect (module FW `0.72.033`) + B70/1DCHP control unit (FW `P3.00`), sliding gate.

> The official HTTP API from Roger (`/expeth/*`, BConnect HW2) is **not** available on this firmware. This integration uses the web UI protocol instead – see [docs/protocol.md](docs/protocol.md).

## Features

The **PIN is optional**. The module has two access levels: the *control* interface needs no PIN, the *administrator* interface does.

| Entity | PIN | Description |
|---|---|---|
| Cover (device class `gate`) | – | open / close / stop, opening/closing state, position in % |
| Button *Pedestrian* | – | partial opening |
| Button *Light* | – | courtesy light (disabled by default) |
| Sensor *Power supply* | – | mains / battery / low battery / exhausted battery |
| Sensor *Gate state* | – | detailed controller state (diagnostic) |
| Sensor *Manoeuvres* | – | total manoeuvre counter |
| Binary sensor *Alarm* | – / ✓ | alarm flag; with PIN also alarm names |
| Binary sensors for safety inputs | ✓ | photocells, stop, safety edges, manual release, limit switch – only inputs enabled in the control unit |
| Sensor *Last event* | ✓ | newest entry of the controller event log, last 10 as attribute |
| Sensors *Motor current / speed* | ✓ | diagnostic, disabled by default |

Polling: 5 s idle, 1 s while the gate moves. If admin data fails (e.g. wrong PIN), gate control keeps working.

## Installation

### HACS (custom repository)
1. HACS → ⋮ → **Custom repositories** → add `https://github.com/xdraho11/ha-roger-bconnect`, type **Integration**
2. Install **Roger Technology BConnect**, restart Home Assistant

### Manual
Copy `custom_components/roger_bconnect/` into `<config>/custom_components/` and restart Home Assistant.

## Configuration
Settings → Devices & services → **Add integration** → *Roger Technology BConnect*

- **Host** – IP address of the BConnect module (give it a DHCP reservation)
- **PIN** – optional, the PIN of the web administrator interface

## Security note
By design of the module, the control interface (gate state and **open/close/stop commands**) is available on the LAN **without authentication**. Anyone who can reach the module over the network can move the gate. Put it on an isolated IoT network and allow access to port 80 only from Home Assistant.

## Development
```bash
python3 -m unittest discover -s tests -v   # client tests, Home Assistant not required
```

## Disclaimer
Not affiliated with or endorsed by Roger Technology. Use at your own risk – this integration moves a physical gate.
