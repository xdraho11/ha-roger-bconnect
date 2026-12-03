"""Async client for the Roger B74/BConnect local web API (``/ajax/*``).

This module has no Home Assistant dependency so it can be tested standalone.

Protocol notes (see the protocol documentation in docs/):
- All requests are ``POST`` with ``application/x-www-form-urlencoded`` body.
- The embedded server (NetSoftware-httpd/0.3) sometimes answers without an
  HTTP status line (HTTP/0.9 style), which breaks regular HTTP clients, so a
  minimal HTTP/1.1 client over asyncio streams is used instead.
- ``posMot`` is 0 = fully open, 15 = fully closed (inverse of vendor docs).
"""

from __future__ import annotations

import asyncio
import gzip
import json
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any
from urllib.parse import urlencode

DEFAULT_PORT = 80
DEFAULT_TIMEOUT = 5.0
EMPTY_PIN = "---"
DEFAULT_PWD = "00000000"
POSITION_MAX = 15

KEY_SYSTEM_CONFIG = "001"
KEY_IO = "009"
KEY_RUNTIME = "017"
KEY_EVENTS = "040"
KEY_STATUS = "034"
KEY_COMMAND = "201"
COMMAND_INDEX = 65535


class GateCommand(IntEnum):
    """Movement commands (``set-register key=201 value=N``)."""

    OPEN = 1
    CLOSE = 2
    STOP = 3
    PEDESTRIAN = 4
    LIGHT = 5


class GateAction(IntEnum):
    """Values of ``actionMot1``/``actionMot2``."""

    NONE = 0
    OPENING = 1
    STOPPED_OPENING = 2
    CLOSING = 3
    STOPPED_CLOSING = 4
    OPEN = 5
    CLOSED = 6
    UNBLOCKED = 7
    UNKNOWN = 8


class PowerStatus(IntEnum):
    """Values of ``powerStatus``."""

    MAINS = 0
    BATTERY = 1
    LOW_BATTERY = 2
    EXHAUSTED_BATTERY = 3


class RogerError(Exception):
    """Base error."""


class RogerConnectionError(RogerError):
    """Device unreachable or garbled response."""


class RogerCommandError(RogerError):
    """Device refused the request (``result: false``), e.g. control unit asleep."""


class RogerAuthError(RogerError):
    """Login failed (wrong PIN) or PIN required but not configured."""


# --- Decoding tables (texts taken from the device web UI, management.js) ---

EVENT_TYPES = {
    0: "Terminal board command",
    1: "Radio command",
    2: "BConnect local command",
    3: "BConnect cloud command",
    4: "Alarm",
    5: "Alarm",
    6: "Safety activation",
    7: "Operating mode change",
}
EVENT_COMMANDS = {1: "Optional", 2: "AP", 3: "CH", 4: "PP", 5: "PED", 6: "ORO", 7: "RX1", 8: "RX2", 9: "ST"}
EVENT_SAFETY = {
    1: "Release system", 2: "ST", 3: "COS1", 4: "COS2", 5: "FT1", 6: "FT2",
    7: "FCA1", 8: "FCC1", 9: "FCA2", 10: "FCC2", 11: "SB alarm (release key open)",
}
EVENT_ALARMS_4 = {
    0: "FUSE", 1: "OFST", 2: "PROT", 3: "SECO", 4: "DATA", 5: "MOT1", 6: "MOT2", 7: "STOP",
    8: "ENE1", 9: "ENE2", 10: "ENE3", 11: "ENE4", 12: "ENE5", 13: "ENE6", 14: "ENE7", 15: "ENE8",
    16: "EN11", 17: "EN12", 18: "EN13", 19: "EN14", 20: "EN15", 21: "EN21", 22: "EN22",
    23: "EN23", 24: "EN24", 25: "EN25", 26: "ASST", 27: "TEMP", 30: "COM1", 31: "COM2",
}
EVENT_ALARMS_5 = {
    0: "COM3", 1: "COM4", 2: "COM5", 3: "NOPH", 4: "SENS", 8: "FE", 9: "UNDERVOLTAGE",
    10: "STFAIL1", 11: "FCFAIL1", 12: "OVTRQ1", 13: "SPSLOW1", 14: "SPERR1", 15: "STFAIL2",
    16: "FCFAIL2", 17: "OVTRQ2", 18: "SPSLOW2", 19: "SPERR2",
}
EVENT_MODES = {
    1: "Power-on reset", 2: "SW reset", 3: "Mains to battery", 4: "Low battery",
    5: "Exhausted battery", 6: "Battery to mains", 7: "Travel acquisition procedure",
    8: "Loss of position control", 9: "Repositioning procedure",
    10: "Forced opening due to low battery", 11: "Phasing started", 12: "Phasing completed",
    13: "Phasing failed", 14: "Travel acquisition started", 15: "Travel acquisition failed",
    16: "Travel acquisition completed", 17: "Regular maintenance request",
    18: "Password stored / changed", 19: "Password unlock", 20: "Password reactivation",
    21: "Factory reset of parameters", 22: "Local emergency movement on",
    23: "Cloud emergency movement on", 24: "Local emergency movement off",
    25: "Cloud emergency movement off",
}
EVENT_STATUS = {
    1: "Completely closed", 2: "Opening", 3: "Stopped in opening", 4: "Completely open",
    5: "Closing", 6: "Stopped in closing", 7: "Re-opening after photocell",
    8: "Re-opening after sensing edge", 9: "Re-opening after anti-crush",
    10: "Re-closing after photocell", 11: "Re-closing after sensing edge",
    12: "Re-closing after anti-crush", 16: "Motor 1 known position",
    32: "Motor 2 known position", 48: "Motor 1 and 2 unknown positions",
}
CMD_BITS = {1: "Optional", 2: "AP", 4: "CH", 8: "PP", 16: "PE", 32: "OR"}
SAFETY_BITS = {
    1: "Release system", 2: "STOP", 4: "COS1", 8: "COS2", 16: "FT1", 32: "FT2",
    64: "FCA1", 128: "FCC1", 256: "FCA2", 512: "FCC2",
}
NO_ALARM = 254

EVENT_SOURCES = {
    0: "terminal_board",
    1: "radio",
    2: "bconnect_local",
    3: "bconnect_cloud",
    4: "alarm",
    5: "alarm",
    6: "safety",
    7: "mode_change",
}
COMMAND_EVENT_TYPES = (0, 1, 2, 3)
SAFETY_EVENT_TYPE = 6
# Photocell interruptions (FT1, FT2): every passage through the gate.
PHOTOCELL_EVENT_VALUES = frozenset({5, 6})
# Photocells + limit switches (FCA/FCC follow each photocell activation on an open
# gate): routine, high-volume entries kept out of the logbook.
ROUTINE_SAFETY_EVENT_VALUES = frozenset({5, 6, 7, 8, 9, 10})


def _bits(value: int, table: dict[int, str]) -> list[str]:
    return [name for bit, name in table.items() if value & bit]


@dataclass(slots=True)
class GateStatus:
    """Parsed ``get-registers key=034`` response for one leaf."""

    action: GateAction
    raw_action: int
    raw_position: int | None
    unknown_position: bool
    power: PowerStatus | None
    raw_power: int | None

    @property
    def position(self) -> int | None:
        """Home Assistant position: 0 = closed, 100 = open."""
        if self.unknown_position or self.raw_position is None:
            return None
        pos = min(max(self.raw_position, 0), POSITION_MAX)
        return round((POSITION_MAX - pos) / POSITION_MAX * 100)

    @property
    def is_opening(self) -> bool:
        return self.action == GateAction.OPENING

    @property
    def is_closing(self) -> bool:
        return self.action == GateAction.CLOSING

    @property
    def is_closed(self) -> bool | None:
        if self.action == GateAction.CLOSED:
            return True
        if self.action in (
            GateAction.OPEN,
            GateAction.OPENING,
            GateAction.CLOSING,
            GateAction.STOPPED_OPENING,
            GateAction.STOPPED_CLOSING,
        ):
            return False
        return None

    @property
    def is_moving(self) -> bool:
        return self.action in (GateAction.OPENING, GateAction.CLOSING)

    @classmethod
    def from_payload(cls, data: dict[str, Any], leaf: int = 1) -> GateStatus:
        raw_action = int(data.get(f"actionMot{leaf}", 0))
        unknown = bool(data.get(f"unknownPosMot{leaf}", False))
        # Mirror web UI: unknown position while not moving => UNKNOWN.
        if unknown and raw_action not in (GateAction.OPENING, GateAction.CLOSING):
            action = GateAction.UNKNOWN
        else:
            try:
                action = GateAction(raw_action)
            except ValueError:
                action = GateAction.UNKNOWN
        raw_pos = data.get(f"posMot{leaf}")
        raw_power = data.get("powerStatus")
        try:
            power = PowerStatus(int(raw_power)) if raw_power is not None else None
        except ValueError:
            power = None
        return cls(
            action=action,
            raw_action=raw_action,
            raw_position=int(raw_pos) if raw_pos is not None else None,
            unknown_position=unknown,
            power=power,
            raw_power=int(raw_power) if raw_power is not None else None,
        )


@dataclass(slots=True)
class DeviceInfo:
    """Parsed ``get-registers key=001`` (system config) response."""

    model: str | None
    serial: str | None
    module_fw: str | None
    control_unit_fw: str | None
    alarm_state: int
    maneuvers: int | None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> DeviceInfo:
        info = data.get("info") or []
        counters = data.get("cntrs") or []
        return cls(
            model=data.get("model"),
            serial=data.get("serial"),
            module_fw=data.get("wifiFw"),
            control_unit_fw=info[0] if info else None,
            alarm_state=int(data.get("alrs", 0) or 0),
            maneuvers=int(counters[0]) if counters else None,
            raw=data,
        )


@dataclass(slots=True, frozen=True)
class IOInput:
    """One terminal board input from ``key=009``."""

    name: str
    terminal: int | None
    active: bool
    enabled: bool
    raw_state: int


@dataclass(slots=True)
class IOState:
    """Parsed ``key=009`` (admin, needs PIN): inputs + active alarms."""

    commands: dict[str, IOInput]
    safety: dict[str, IOInput]
    alarms: list[str]

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> IOState:
        def parse(items: list, is_safety: bool) -> dict[str, IOInput]:
            out = {}
            for it in items or []:
                name = str(it[9])
                state = int(it[10])
                out[name] = IOInput(
                    name=name,
                    terminal=int(it[0]) or None,
                    active=state == 1,
                    # cmdIO has no enabled flag; securityIO idx 11 = enabled.
                    enabled=bool(it[11]) if is_safety else True,
                    raw_state=state,
                )
            return out

        count = int(data.get("count", 0) or 0)
        alarms = [
            str(a[3]) for a in (data.get("alarms") or [])[:count] if a and a[0] not in (255, NO_ALARM)
        ]
        return cls(
            commands=parse(data.get("cmdIO"), False),
            safety=parse(data.get("securityIO"), True),
            alarms=alarms,
        )


@dataclass(slots=True, frozen=True)
class LogEvent:
    """One entry of the event log (``key=040``)."""

    seq: int
    type: int
    value: int
    status: int
    commands: int
    safety: int

    @property
    def type_text(self) -> str:
        return EVENT_TYPES.get(self.type, f"Unknown type {self.type}")

    @property
    def value_text(self) -> str:
        table = {
            4: EVENT_ALARMS_4, 5: EVENT_ALARMS_5, 6: EVENT_SAFETY, 7: EVENT_MODES
        }.get(self.type, EVENT_COMMANDS)
        return table.get(self.value, str(self.value))

    @property
    def text(self) -> str:
        return f"{self.type_text}: {self.value_text}"

    @property
    def status_text(self) -> str:
        return EVENT_STATUS.get(self.status, str(self.status))

    @property
    def source(self) -> str:
        """Who/what caused the event: radio, terminal_board, bconnect_local, ..."""
        return EVENT_SOURCES.get(self.type, "unknown")

    @property
    def is_command(self) -> bool:
        return self.type in COMMAND_EVENT_TYPES

    @property
    def is_photocell(self) -> bool:
        return self.type == SAFETY_EVENT_TYPE and self.value in PHOTOCELL_EVENT_VALUES

    @property
    def is_routine(self) -> bool:
        """Photocell / limit switch activation: frequent, not worth a logbook entry."""
        return self.type == SAFETY_EVENT_TYPE and self.value in ROUTINE_SAFETY_EVENT_VALUES

    def as_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "type": self.type,
            "type_text": self.type_text,
            "value": self.value,
            "value_text": self.value_text,
            "text": self.text,
            "source": self.source,
            "status": self.status,
            "status_text": self.status_text,
            "command_inputs": self.command_inputs,
            "safety_inputs": self.safety_inputs,
        }

    @property
    def command_inputs(self) -> list[str]:
        return _bits(self.commands, CMD_BITS)

    @property
    def safety_inputs(self) -> list[str]:
        return _bits(self.safety, SAFETY_BITS)

    @classmethod
    def from_row(cls, e: list) -> LogEvent:
        # Web UI: DecodeLogEvtType(type=e[7], value=e[6]).
        return cls(seq=int(e[1]), type=int(e[7]), value=int(e[6]), status=int(e[4]),
                   commands=int(e[2]), safety=int(e[3]))


def parse_events(data: dict[str, Any]) -> list[LogEvent]:
    """Events newest first; empty slots (value 0) skipped like the web UI."""
    events = [LogEvent.from_row(e) for e in data.get("events") or [] if len(e) >= 8 and e[6] != 0]
    return sorted(events, key=lambda ev: ev.seq, reverse=True)


def new_events(events: list[LogEvent], last_seq: int | None) -> tuple[list[LogEvent], int | None]:
    """Return (events newer than ``last_seq`` oldest first, new last_seq).

    First call (``last_seq`` None) only sets the baseline. If the sequence goes
    backwards (log reset), the baseline is reset without reporting anything.
    """
    if not events:
        return [], last_seq
    newest = max(e.seq for e in events)
    if last_seq is None or newest < last_seq:
        return [], newest
    fresh = sorted((e for e in events if e.seq > last_seq), key=lambda e: e.seq)
    return fresh, newest


# --- Position drive (device has no "go to position" command) ---


def position_to_raw(percent_open: float) -> int:
    """HA position (0 closed .. 100 open) -> device posMot (0 open .. 15 closed), half up."""
    pct = min(max(percent_open, 0), 100)
    return int((100 - pct) * POSITION_MAX / 100 + 0.5)


@dataclass(slots=True, frozen=True)
class MovePlan:
    command: GateCommand
    target_raw: int
    stop_at_target: bool  # False for end positions: let the gate run to the limit switch

    @property
    def closing(self) -> bool:
        return self.command == GateCommand.CLOSE

    def reached(self, raw_position: int | None) -> bool:
        if raw_position is None:
            return False
        return raw_position >= self.target_raw if self.closing else raw_position <= self.target_raw

    def moving_as_planned(self, action: GateAction) -> bool:
        return action == (GateAction.CLOSING if self.closing else GateAction.OPENING)


def plan_move(status: GateStatus, percent_open: float) -> MovePlan | None:
    """Plan OPEN/CLOSE (+ STOP at target). None = nothing to do.

    Fully open/closed targets never use STOP – the gate runs to its limit switch.
    """
    target = position_to_raw(percent_open)
    if target == 0:
        return None if status.action == GateAction.OPEN else MovePlan(GateCommand.OPEN, 0, False)
    if target == POSITION_MAX:
        if status.action == GateAction.CLOSED:
            return None
        return MovePlan(GateCommand.CLOSE, POSITION_MAX, False)
    if status.unknown_position or status.raw_position is None:
        raise RogerCommandError("Gate position unknown – run a full open/close first")
    if status.raw_position == target and not status.is_moving:
        return None
    command = GateCommand.CLOSE if target > status.raw_position else GateCommand.OPEN
    return MovePlan(command, target, True)


_SCALE = {1: 10, 2: 100, 3: 1000}


def parse_runtime(data: dict[str, Any]) -> dict[str, float | None]:
    """Runtime info (``key=017``) as {name: value}; 32767 = not available."""
    out: dict[str, float | None] = {}
    for p in data.get("parameters") or []:
        raw = int(p[1])
        out[str(p[0])] = None if raw == 32767 else raw / _SCALE.get(int(p[8]), 1)
    return out


class RogerBConnectClient:
    """Minimal async client."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        pin: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.host = host
        self.port = port
        self.pin = pin or None
        self.timeout = timeout
        # The device handles one request at a time; serialize ours.
        self._lock = asyncio.Lock()

    async def _post(self, path: str, form: dict[str, Any] | None = None) -> dict[str, Any]:
        body = urlencode(form or {}).encode()
        request = (
            f"POST {path} HTTP/1.1\r\n"
            f"Host: {self.host}\r\n"
            "Content-Type: application/x-www-form-urlencoded\r\n"
            "Accept-Encoding: identity\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode() + body
        async with self._lock:
            try:
                raw = await asyncio.wait_for(self._exchange(request), self.timeout)
            except (OSError, asyncio.TimeoutError) as err:
                raise RogerConnectionError(f"{self.host}: {err!r}") from err
        return self._parse(raw)

    async def _exchange(self, request: bytes) -> bytes:
        reader, writer = await asyncio.open_connection(self.host, self.port)
        try:
            writer.write(request)
            await writer.drain()
            return await reader.read()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    @staticmethod
    def _parse(raw: bytes) -> dict[str, Any]:
        headers = b""
        body = raw
        if raw.startswith(b"HTTP/"):
            headers, _, body = raw.partition(b"\r\n\r\n")
            status_line = headers.split(b"\r\n", 1)[0]
            parts = status_line.split()
            if len(parts) >= 2 and parts[1] != b"200":
                raise RogerConnectionError(f"HTTP {status_line.decode(errors='replace')}")
        if b"content-encoding: gzip" in headers.lower():
            body = gzip.decompress(body)
        text = body.decode("utf-8-sig", errors="replace").strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError as err:
            raise RogerConnectionError(f"Invalid response: {text[:120]!r}") from err
        if not isinstance(data, dict):
            raise RogerConnectionError(f"Unexpected response: {text[:120]!r}")
        return data

    async def get_registers(self, key: str, **extra: Any) -> dict[str, Any]:
        return await self._post("/ajax/get-registers", {"key": key, **extra})

    async def get_device_info(self) -> DeviceInfo:
        data = await self.get_registers(KEY_SYSTEM_CONFIG, full=1, timeZoneOffset=0)
        if data.get("result") is False:
            raise RogerCommandError("System config not available")
        return DeviceInfo.from_payload(data)

    async def get_status(self) -> dict[str, Any]:
        data = await self.get_registers(KEY_STATUS)
        if not data.get("result", False):
            raise RogerCommandError("Status not available (control unit asleep?)")
        return data

    async def get_gate_status(self, leaf: int = 1) -> GateStatus:
        return GateStatus.from_payload(await self.get_status(), leaf)

    @property
    def has_pin(self) -> bool:
        return self.pin is not None

    async def _get_admin(self, key: str) -> dict[str, Any]:
        """Read an admin register; logs in (once) when the session expired."""
        if not self.has_pin:
            raise RogerAuthError("PIN required for admin data")
        data = await self.get_registers(key)
        if data.get("result") is False:
            await self.login()
            data = await self.get_registers(key)
            if data.get("result") is False:
                raise RogerCommandError(f"Admin register {key} not available")
        return data

    async def get_io(self) -> IOState:
        return IOState.from_payload(await self._get_admin(KEY_IO))

    async def get_events(self) -> list[LogEvent]:
        return parse_events(await self._get_admin(KEY_EVENTS))

    async def get_runtime(self) -> dict[str, float | None]:
        return parse_runtime(await self._get_admin(KEY_RUNTIME))

    async def is_logged_in(self) -> bool:
        return bool((await self._post("/ajax/login")).get("logged"))

    async def login(self) -> None:
        data = await self._post(
            "/ajax/login", {"pin": self.pin or EMPTY_PIN, "pwd": DEFAULT_PWD}
        )
        if not data.get("logged"):
            raise RogerAuthError(f"Login failed (error {data.get('error')})")

    async def send_command(self, command: GateCommand) -> None:
        form = {"key": KEY_COMMAND, "index": COMMAND_INDEX, "value": int(command)}
        data = await self._post("/ajax/set-register", form)
        if data.get("result"):
            return
        # Possibly not logged in – log in once and retry.
        if self.pin is not None:
            await self.login()
            data = await self._post("/ajax/set-register", form)
            if data.get("result"):
                return
        raise RogerCommandError(f"Command {command.name} refused: {data}")
