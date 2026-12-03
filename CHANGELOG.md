# Changelog

All notable changes to this project are documented here. Versions follow [Semantic Versioning](https://semver.org/).

## [0.4.1] – 2026-12-03
### Changed
- **Last event** shows only important entries (commands, alarms, mode changes, ST/COS/SB). Routine photocell / limit switch entries no longer change its state, so they stay out of the logbook; all entries remain in the `recent` attribute.

### Fixed
- **Last event** and **Last command** keep their value when the entry is pushed out of the controller's short log by newer ones (previously fell back to *unknown*).

## [0.4.0] – 2026-12-03
### Added
- **Passage** event entity and **Passages** counter (PIN required): photocell (FT1/FT2) interruptions from the controller log, counted once per log read (~5 s), so a car with a trailer or a person lingering in the beam counts once. The event carries `activations` (interruptions in that read). The counter is kept by Home Assistant and survives restarts.

### Changed
- Photocell and limit switch activations (FT1, FT2, FCA, FCC) are fired as **`roger_bconnect_routine_event`** and no longer appear in the logbook. Commands, alarms, mode changes and other safety events stay on `roger_bconnect_event`. Automations triggered by `roger_bconnect_event` with a photocell or limit switch must switch to the new event type (or use the *Passage* entity).
- Event log is read every ~5 s (was 10 s).
- Photocell binary sensors are disabled by default for new installations: polled every 5 s they miss short interruptions. Existing entities keep their setting.

### Fixed
- Limit switches: an engaged switch (gate at the end position) now shows *on*; previously it was always *off*, and a switch engaged at startup (e.g. *Closed limit switch* on a closed gate) was not created and stayed unavailable.
- Deprecation warning about `device_registry.async_get_device` on Home Assistant 2026.x.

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
