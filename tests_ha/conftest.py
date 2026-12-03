"""Home Assistant tests for roger_bconnect (needs pytest-homeassistant-custom-component).

Run: pytest tests_ha
"""

from __future__ import annotations

import pytest

from custom_components.roger_bconnect.api import (
    DeviceInfo,
    GateAction,
    GateCommand,
    GateStatus,
    IOState,
    LogEvent,
    RogerAuthError,
)

SERIAL = "0000000000000001"


class FakeGate:
    """In-memory gate: OPEN/CLOSE move one position step per status read, STOP halts."""

    def __init__(self, pin: str | None = None) -> None:
        self.host = "gate.local"
        self.pin = pin
        self.action = GateAction.OPEN
        self.pos = 0
        self.commands: list[GateCommand] = []
        self.events: list[LogEvent] = [self._event(10, 6, 7)]
        self.ft1_active = False
        self.serial = SERIAL

    # -- helpers
    @staticmethod
    def _event(seq: int, type_: int, value: int, status: int = 4) -> LogEvent:
        return LogEvent(seq=seq, type=type_, value=value, status=status, commands=0, safety=0)

    def add_event(self, type_: int, value: int, status: int = 4) -> None:
        seq = max(e.seq for e in self.events) + 1
        self.events.insert(0, self._event(seq, type_, value, status))

    # -- client API used by the integration
    @property
    def has_pin(self) -> bool:
        return self.pin is not None

    async def get_device_info(self) -> DeviceInfo:
        return DeviceInfo(model="B70/1DCHP", serial=self.serial, module_fw="0.72.033",
                          control_unit_fw="P3.00", alarm_state=0, maneuvers=1304)

    async def get_gate_status(self, leaf: int = 1) -> GateStatus:
        if self.action == GateAction.CLOSING:
            self.pos = min(self.pos + 1, 15)
            if self.pos == 15:
                self.action = GateAction.CLOSED
        elif self.action == GateAction.OPENING:
            self.pos = max(self.pos - 1, 0)
            if self.pos == 0:
                self.action = GateAction.OPEN
        return GateStatus.from_payload({
            "actionMot1": int(self.action), "posMot1": self.pos,
            "unknownPosMot1": False, "powerStatus": 0,
        })

    async def send_command(self, command: GateCommand) -> None:
        self.commands.append(command)
        if command == GateCommand.OPEN:
            self.action = GateAction.OPENING
        elif command == GateCommand.CLOSE:
            self.action = GateAction.CLOSING
        elif command == GateCommand.STOP and self.action in (GateAction.OPENING, GateAction.CLOSING):
            self.action = (GateAction.STOPPED_OPENING if self.action == GateAction.OPENING
                           else GateAction.STOPPED_CLOSING)

    async def login(self) -> None:
        if self.pin != "1111":
            raise RogerAuthError("bad pin")

    async def get_io(self) -> IOState:
        if not self.has_pin:
            raise RogerAuthError("PIN required")
        return IOState.from_payload({
            "count": 0, "alarms": [[254, 0, 0, ""]],
            "cmdIO": [[25, 0, 0, 0, 0, 0, 0, 0, 2, "AP", 0, 0]],
            "securityIO": [
                [17, 0, 0, 0, 0, 0, 0, 0, 2, "ST", 0, 1, 0],
                [13, 1, 2, 40, 0, 0, 0, 0, 3, "FT1", int(self.ft1_active), 1, 3],
                [12, 1, 2, 43, 0, 0, 0, 0, 3, "FT2", 1, 0, 3],
                [0, 1, 0, 0, 0, 0, 0, 0, 2, "FA", 2, 1, 0],  # engaged (gate open)
                [0, 1, 0, 0, 0, 0, 0, 0, 2, "FC", 0, 1, 0],
            ],
        })

    async def get_events(self) -> list[LogEvent]:
        return sorted(self.events, key=lambda e: e.seq, reverse=True)

    async def get_runtime(self) -> dict:
        return {"AMP": 2.5, "RPM": 1200.0}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def fast_move(monkeypatch):
    import custom_components.roger_bconnect.coordinator as coord

    monkeypatch.setattr(coord, "MOVE_POLL_SECONDS", 0.01)
    monkeypatch.setattr(coord, "MOVE_START_GRACE_SECONDS", 0)
