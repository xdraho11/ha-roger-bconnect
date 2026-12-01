# Changelog

All notable changes to this project are documented here. Versions follow [Semantic Versioning](https://semver.org/).

## [0.3.0] – 2026-12-01
### Added
- **Reconfigure**: change host and PIN without removing the integration (refused for a different module).
- **Re-authentication**: Home Assistant asks for a new PIN after the module rejects the stored one 3× in a row; an empty PIN continues without admin data.
- **Diagnostics** download with host, PIN and serial number redacted.
- Integration **icon** (shown on Home Assistant 2026.3+).
- MIT license, GitHub Actions validation (hassfest, HACS, tests).

## [0.2.0] – 2026-12-01
### Added
- **Set position** for the gate cover. The device has no go-to-position command, so the integration sends OPEN/CLOSE and STOP at the target step (precision 1/15 of the travel). 0 % and 100 % always run to the limit switch. Any other command cancels the move; the move is abandoned when the gate stops or reverses by itself; 150 s safety timeout.
- **`roger_bconnect_event`** fired on the event bus for every new controller log entry (PIN required), with `source` (radio, terminal board, BConnect local/cloud, safety, …), command/input, gate status and active inputs.
- **Logbook** entries for controller log events, linked to the gate.
- **Last command** sensor showing the newest command and who sent it.
- `source` attribute on the *Last event* sensor.
- Home Assistant tests with a simulated gate.

### Changed
- Event log is polled every 10 s (was 30 s) and right after every command.

## [0.1.0] – 2026-12-01
### Added
- Gate cover (open / close / stop, position in %), *Pedestrian* and *Light* buttons.
- *Power supply*, *Gate state*, *Manoeuvres* sensors and *Alarm* binary sensor.
- Optional administrator PIN: safety input binary sensors (photocells, stop, safety edges, manual release, limit switches), alarm names, *Last event* sensor, motor current/speed diagnostics.
- Config flow (host + optional PIN), English and Czech translations.
- Protocol documentation.
