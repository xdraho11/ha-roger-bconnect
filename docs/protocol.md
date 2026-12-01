# B74/BConnect web UI protocol

Reverse-engineered from the module's web interface (`management.html` / `management.js`) for interoperability. Verified on module FW `0.72.033` with a B70/1DCHP control unit.

## Transport
- `POST http://<host>/ajax/<endpoint>`, body `application/x-www-form-urlencoded`, JSON response.
- The server (`NetSoftware-httpd/0.3`) sometimes answers **without an HTTP status line** (HTTP/0.9 style), e.g. `File: '/x' Not Found!`. Standard HTTP clients may reject that; `curl` needs `--http0.9`.
- Sessions are tied to the **client IP** (no cookie). A browser login on the same machine also logs in other programs.

## Login
`POST /ajax/login` with `pin=<PIN>&pwd=00000000` (empty PIN is sent as `---`).
Response `{"logged": true|false, "error": n}` – 1 invalid PIN, 2 invalid password, 3 wrong password, 4 wrong PIN, 5 PIN reset to default.
`POST /ajax/login` without a body returns the current login state. `POST /ajax/logout` logs out.

## Control interface (no PIN)

### Gate state – `get-registers key=034`
```json
{"result":true,"actionMot1":5,"unknownPosMot1":false,"actionMot2":0,"unknownPosMot2":false,"posMot1":0,"posMot2":0,"powerStatus":0}
```
| `actionMotN` | Meaning |
|---|---|
| 0 | leaf not present |
| 1 | opening |
| 2 / 4 | stopped (2 was also observed after stopping while closing) |
| 3 | closing |
| 5 | open |
| 6 | closed |
| 7 | unblocked (manual release) |
| 8 | unknown (web UI shows this when `unknownPosMotN` is true and the leaf is not moving) |

- `posMotN`: 0–15, **0 = fully open, 15 = fully closed** (inverse of the vendor's HW2 documentation). Updates roughly every 6 s while moving; a full stroke took ~95 s.
- `powerStatus`: 0 mains, 1 battery, 2 low battery, 3 exhausted battery.
- `{"result": false}` was returned while the control unit was in a sleep/standby state.

### Commands – `set-register key=201&index=65535&value=N`
| value | Command |
|---|---|
| 1 | open |
| 2 | close |
| 3 | stop |
| 4 | pedestrian (partial opening) |
| 5 | courtesy light |

Response `{"key":10,"result":true|false}` (`key` is always 10).

### System config – `get-registers key=001` (`full=1&timeZoneOffset=0`)
`model`, `serial`, `wifiFw` (module FW), `info[0]` (control unit FW), `alrs` (0 = no alarm), `cntrs[0]` = manoeuvre counter, `security` / `commands` (input names).

## Administrator interface (PIN required, otherwise `{"result": false}`)

| key | Content |
|---|---|
| 009 | inputs + active alarms |
| 017 / 032 | motor runtime values (`CNT`, `LUN`, `RPM`, `AMP`, …; scaled by `10^p[8]`, 32767 = n/a) |
| 027 | active alarms |
| 040 | event log (last ~21 entries) |
| 004 | parameter categories |
| 003 | parameters in a category (`category=N`) |

### `009` inputs
Each item: `[terminal, …, name (idx 9), state (idx 10), enabled (idx 11, safety inputs only)]`.
- `cmdIO`: AP, CH, PP, PED, ORO, RX1, RX2 – state 0 rest, 1 active.
- `securityIO`: ST, COS1, COS2, FT1, FT2, FA, FC, SB – state 0 OK, 1 triggered, 2 not applicable; `enabled` 0 = input disabled by parameters.
- `alarms[i] = [code, number, flag, name]`, first `count` entries valid, 254 = no alarm.

### `040` event log
Row: `[i, seq, cmd_bits, safety_bits, status, date_flag, value, type, ss, mm, hh, dd, MM, YY]`.
- type: 0 terminal board command, 1 radio, 2 BConnect local, 3 BConnect cloud, 4/5 alarm, 6 safety activation, 7 operating mode change.
- value is interpreted per type (command name, alarm code, safety input, mode change).
- status: 1 closed, 2 opening, 3 stopped in opening, 4 open, 5 closing, 6 stopped in closing, 7–12 reversing after photocell/edge/anti-crush.
- safety bits: 1 release, 2 STOP, 4 COS1, 8 COS2, 16 FT1, 32 FT2, 64 FCA1, 128 FCC1, 256 FCA2, 512 FCC2.

## ⚠️ Registers that WRITE although they use `get-registers`
Never call these from tooling or integrations:

| key | Effect |
|---|---|
| 019 | save configuration backup |
| 020 | delete configuration backup |
| 022 | restore configuration backup |
| 028 | **reset parameters to factory defaults** |
| 053 | save application/contact data |

Writes via `set-register(s)`: 023 password, 029, 035 password activation, 038 wizard, 056 reset logs, 057/058 emergency movement, 059, 201 commands.

## Go to position (not supported by the device)
There is no "go to position" command. The integration emulates it with OPEN/CLOSE and STOP when `posMot1` reaches the target step.
Measured on a sliding gate: one step ≈ 6.5–7 s, gate stops within ≤ 0.7 s after STOP (position did not change), first step after leaving the fully open position arrives ~0.5 s after start, last step towards open ~9 s (deceleration). End positions are always reached by running to the limit switch.

## Firmware quirks
- `key=033` (managed alarms) returns invalid JSON (unterminated array, truncated strings).
- Event log timestamps do not match the device clock (date fields are zero).
