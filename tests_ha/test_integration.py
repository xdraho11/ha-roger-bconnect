"""Integration tests running inside Home Assistant with a simulated gate."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.roger_bconnect.api import GateCommand
from custom_components.roger_bconnect.const import CONF_PIN, DOMAIN, EVENT_TYPE

from .conftest import SERIAL, FakeGate

COVER = "cover.roger_b70_1dchp"


async def setup(hass: HomeAssistant, pin: str | None = None) -> FakeGate:
    gate = FakeGate(pin)
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Roger B70/1DCHP",
                            data={CONF_HOST: "gate.local", CONF_PIN: pin})
    entry.add_to_hass(hass)
    with patch("custom_components.roger_bconnect.RogerBConnectClient", return_value=gate):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return gate


def entity_ids(hass: HomeAssistant) -> set[str]:
    return set(hass.states.async_entity_ids())


async def test_without_pin_only_control_entities(hass: HomeAssistant) -> None:
    await setup(hass)
    ids = entity_ids(hass)
    assert COVER in ids
    assert "binary_sensor.roger_b70_1dchp_alarm" in ids
    assert not any("photocell" in i or "last_event" in i or "last_command" in i for i in ids)
    state = hass.states.get(COVER)
    assert state.state == "open"
    assert state.attributes["current_position"] == 100
    assert state.attributes["supported_features"] & 4  # SET_POSITION


async def test_with_pin_admin_entities(hass: HomeAssistant) -> None:
    await setup(hass, pin="1111")
    ids = entity_ids(hass)
    assert "binary_sensor.roger_b70_1dchp_photocell_ft1" in ids
    assert "binary_sensor.roger_b70_1dchp_photocell_ft2" not in ids  # disabled input
    assert "binary_sensor.roger_b70_1dchp_open_limit_switch" not in ids  # n/a input
    assert hass.states.get("sensor.roger_b70_1dchp_last_event").state == "Safety activation: FCA1"
    assert hass.states.get("sensor.roger_b70_1dchp_manoeuvres").state == "1304"


async def test_open_close_stop_services(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    await hass.services.async_call("cover", "close_cover", {"entity_id": COVER}, blocking=True)
    await hass.services.async_call("cover", "stop_cover", {"entity_id": COVER}, blocking=True)
    assert gate.commands == [GateCommand.CLOSE, GateCommand.STOP]


async def test_set_position_intermediate_stops_at_target(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 80}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    # 80 % open -> raw 3
    assert gate.commands == [GateCommand.CLOSE, GateCommand.STOP]
    assert gate.pos == 3
    assert hass.states.get(COVER).attributes["current_position"] == 80


async def test_set_position_full_close_runs_to_limit(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 0}, blocking=True)
    await hass.async_block_till_done()
    assert gate.commands == [GateCommand.CLOSE]  # no STOP


async def test_set_position_noop_when_already_open(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 100}, blocking=True)
    assert gate.commands == []


async def test_new_log_entry_fires_event(hass: HomeAssistant) -> None:
    gate = await setup(hass, pin="1111")
    events = async_capture_events(hass, EVENT_TYPE)
    gate.add_event(type_=1, value=7, status=2)  # radio RX1 while opening
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    coordinator._events_updated = None
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert len(events) == 1
    data = events[0].data
    assert data["text"] == "Radio command: RX1"
    assert data["source"] == "radio"
    assert data["entity_id"] == COVER
    assert data["device_id"]
    last_cmd = hass.states.get("sensor.roger_b70_1dchp_last_command")
    assert last_cmd.state == "Radio command: RX1"
    assert last_cmd.attributes["source"] == "radio"


async def test_config_flow_pin_optional(hass: HomeAssistant) -> None:
    gate = FakeGate()
    with patch("custom_components.roger_bconnect.config_flow.RogerBConnectClient", return_value=gate), \
         patch("custom_components.roger_bconnect.RogerBConnectClient", return_value=gate):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "gate.local"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: "gate.local", CONF_PIN: None}


async def test_config_flow_bad_pin(hass: HomeAssistant) -> None:
    gate = FakeGate(pin="9999")
    with patch("custom_components.roger_bconnect.config_flow.RogerBConnectClient", return_value=gate):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "gate.local", CONF_PIN: "9999"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_manual_stop_cancels_position_move(hass: HomeAssistant, monkeypatch) -> None:
    import custom_components.roger_bconnect.coordinator as coord

    monkeypatch.setattr(coord, "MOVE_POLL_SECONDS", 5)  # keep the move task waiting
    gate = await setup(hass)
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 50}, blocking=True)
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert coordinator._move_task is not None
    await hass.services.async_call("cover", "stop_cover", {"entity_id": COVER}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator._move_task is None
    assert gate.commands == [GateCommand.CLOSE, GateCommand.STOP]  # only the manual STOP


async def test_move_aborts_when_gate_reverses(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    original = gate.get_gate_status

    async def reversing_status(leaf=1):
        st = await original(leaf)
        if gate.pos >= 2 and gate.action.name == "CLOSING":
            gate.action = type(gate.action).OPENING  # photocell -> reopen
        return st

    gate.get_gate_status = reversing_status
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 20}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert gate.commands == [GateCommand.CLOSE]  # no STOP sent after reversal
